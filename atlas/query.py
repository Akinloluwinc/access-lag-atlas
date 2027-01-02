"""Epistemic query engine and Python SDK (`AtlasClient`) for Access Lag Atlas.

Zero-dependency pure-stdlib engine over dist/atlas.sqlite. Powers the MCP server,
REST API, evaluation benchmark, and Python researcher SDK.

Every analytical response returns an epistemic envelope:
  - Clean unbounded summary statistics NEVER silently pool bounded/excluded lags
  - Interval uncertainty [lag_low_months, lag_high_months] preserved everywhere
  - Explicit counts of excluded/bounded/open rows + small-n & mixed-m6_scope warnings
  - Byte-level SHA-256 provenance and build-aware citations
"""
from __future__ import annotations

import collections
import hashlib
import json
import datetime as dt
import pathlib
import re
import sqlite3
import statistics
import threading
from typing import Any

from atlas import (
    __version__,
    ARCHIVED_RELEASE,
    CANONICAL_URL,
    CITATION_AUTHORS,
    DATA_LICENSE,
    DATASET_VERSION,
    DIST,
    DOI,
    RELEASE_DATE,
    REPO_URL,
)
from atlas.cache import resolve_db_path
from atlas.words import (
    BOUND_WORDS,
    CAVEAT_WORDS,
    FILTER_VALUES,
    GENERIC_NAME_WORDS,
    ISO2,
    PRECISION_WORDS,
    SCOPE_WORDS,
    SEGMENT_WORDS,
    STEP_WORDS,
    lag_sentence,
    lag_words,
    plain,
    scope_explained,
)

EPISTEMIC_NOTICE = (
    "Clean medians use ONLY computed lags with no bound (bound == ''). "
    "Dates preserve source precision (day/month/year) as [low, high] month intervals; "
    "bounded, excluded, and open lags are counted separately and never silently pooled."
)


# Limits on one run_sql query. The tool can be public, so no query may hold the server.
# SQLite can only be stopped between two rows, so the length limits keep the work on one row short.
SQL_TIME_LIMIT_S = 5.0
SQL_MAX_VALUE_BYTES = 100_000
SQL_MAX_LIKE_PATTERN = 1_000
SQL_MAX_RESULT_BYTES = 2_000_000
SQL_MAX_MEDIAN_VALUES = 1_000_000


class _SqlMedian:
    """MEDIAN for SQLite, which has none, so a published query gives the same answer here as in DuckDB."""

    def __init__(self) -> None:
        self.values: list[float] = []

    def step(self, value: float | None) -> None:
        if len(self.values) >= SQL_MAX_MEDIAN_VALUES:
            raise ValueError("Too many values for MEDIAN")
        if value is not None:
            self.values.append(value)

    def finalize(self) -> float | None:
        return statistics.median(self.values) if self.values else None


def _sql_round_even(value: float | None, digits: int) -> float | None:
    """ROUND_EVEN as DuckDB has it: 91.25 becomes 91.2, and 18.05 (IEEE-754) matches round(x, digits) -> 18.1."""
    if value is None:
        return None
    return round(value, int(digits))


# A median for one country is given only when it rests on this many clean lags of one modality.
MIN_COUNTRY_PAIRS = 10

HOW_TO_QUOTE = (
    "Name the step the lag runs to, keep its label (no caveat, at most, at least, not counted), "
    "and name the rollout type (national programme, ministry pilot, adopted policy, clinic network sample). "
    "A rollout is a programme event: it does not show that any one person could get the product."
)


class UnknownName(KeyError):
    """A product or country that the Atlas does not hold. Reads as a sentence, not as a quoted key."""

    def __str__(self) -> str:
        return str(self.args[0])


def _norm(text: Any) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).split())


def _resolve(query: Any, rows: list[dict[str, Any]], id_field: str, name_fields: tuple[str, ...], what: str, listing: str,
             codes: dict[str, str] | None = None, whole_words: bool = False) -> str:
    """The id that a code or a name stands for. The same rule is in netlify/functions/api.mts.

    An answer is given only for an exact id, a code in `codes`, an exact name or, with `whole_words`, whole words of
    one name of which at least one names the product. The beginning of a word is never enough: it only feeds
    "Did you mean", because a near match would answer for another country or product without a word.
    """
    q = _norm(query)
    if not q:
        raise UnknownName(f"Missing {what}.")
    for r in rows:
        if _norm(r[id_field]) == q:
            return str(r[id_field])
    if codes and q.upper() in codes:
        return codes[q.upper()]
    named = [r for r in rows if any(_norm(r.get(f)) == q for f in name_fields)]
    words = q.split()
    if not named and whole_words and any(w not in GENERIC_NAME_WORDS and not w.isdigit() for w in words):
        named = [r for r in rows if all(w in _norm(r.get(name_fields[0])).split() for w in words)]
    if len(named) == 1:
        return str(named[0][id_field])
    if named:
        options = ", ".join(f"{r[id_field]} ({r.get(name_fields[0])})" for r in named)
        raise UnknownName(f"{str(query)!r} fits more than one {what}: {options}. Pass one of these ids.")
    # A code of two letters that is not in the table is another country's: no guess.
    stems = [] if len(q) <= 2 else [w[:3] for w in words if len(w) >= 3]
    near = [r for r in rows
            if any(t.startswith(s) for s in stems for t in (_norm(r[id_field]) + " " + _norm(r.get(name_fields[0]))).split())]
    hint = ("Did you mean " + ", ".join(f"{r[id_field]} ({r.get(name_fields[0])})" for r in near[:5]) + "? ") if near else ""
    raise UnknownName(f"The Atlas has no {what} {str(query)!r}. {hint}The full list is at {listing}.")


def _labelled(row: dict[str, Any]) -> dict[str, Any]:
    """A lag row with its figure in words beside the numbers, so the caveat travels with the figure."""
    words = lag_words(row)
    item = dict(row)
    item["interval_months"] = [row.get("lag_low_months"), row.get("lag_high_months")]
    item["label"] = words["label"]
    item["reading"] = lag_sentence(row)
    item["rollout_type"] = SCOPE_WORDS.get(row.get("m6_scope") or "", "")
    return item


def _sql_warnings(sql: str) -> list[str]:
    """Warn where a query is likely to average figures that must not be averaged together."""
    low = " ".join(sql.lower().split())
    out: list[str] = []
    if not re.search(r"\b(?:from|join) lags\b", low):
        return out
    averages = bool(re.search(r"\b(?:avg|median|sum|min|max)\s*\(", low))
    if "bound" not in low:
        out.append(
            "This query reads the lags table without looking at `bound`. The table holds lags marked at most "
            "(upper_bound), at least (lower_bound), direction unknown (unknown_bound) and not counted (excluded). "
            "For a median use v_clean_lags, or add status = 'computed' AND bound = ''."
        )
    if averages and "segment" not in low:
        out.append(
            "This query aggregates lags without choosing a `segment`. Each pair has one row per step, so the "
            "result mixes different steps. Add segment = 'Total' for first approval to rollout."
        )
    if averages and re.search(r"group by[^;]*\b(?:iso3|country_name|name)\b", low):
        out.append(
            f"This query aggregates lags by country. A country's lags are for different products, few of them carry no caveat, and the "
            f"products differ between countries, so these figures cannot rank countries. The API withholds a "
            f"country median below {MIN_COUNTRY_PAIRS} clean lags."
        )
    return out


def _median_round(vals: list[float]) -> float | None:
    return round(statistics.median(vals), 1) if vals else None


def _headline_scope(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Leave out medicine, diagnostic, and biologic pilots, policy years, and clinic samples, and say so.

    Medicine (DEC-2026-12-25-01), biologic (DEC-2026-12-28-04), and diagnostic (DEC-2026-12-28-05)
    medians count national programmes only. Pairs with no rollout date carry no m6_scope and stay,
    so they are still counted as missing.
    """
    def counts(r: dict[str, Any]) -> bool:
        return r["modality"] not in ("medicine", "diagnostic", "biologic") or (r["m6_scope"] or "national_programme") == "national_programme"

    left_out = dict(collections.Counter(r["m6_scope"] for r in rows if not counts(r)))
    if not left_out:
        return rows, []
    mods = sorted({r["modality"] for r in rows if not counts(r)})
    adr_map = {"medicine": "DEC-2026-12-25-01", "biologic": "DEC-2026-12-28-04", "diagnostic": "DEC-2026-12-28-05"}
    label = "/".join(m.capitalize() if i == 0 else m for i, m in enumerate(mods))
    adr = ", ".join(adr_map[m] for m in mods)
    return [r for r in rows if counts(r)], [
        f"{label} rollouts count national programmes only ({adr}); lags with another m6_scope are left out ({left_out})."
    ]


def _counted(counts: dict[str, int], names: dict[str, str]) -> str:
    """Counts by kind in words, in a fixed order: '39 at most, 17 direction unknown'. The same in netlify/functions/api.mts."""
    return ", ".join(f"{counts[k]} {names.get(k, plain(k))}" for k in sorted(counts))


# The segments that end at rollout, where the rollout type decides what a lag measures.
ROLLOUT_SEGMENTS = ("Total", "E", "PQ_to_rollout", "reg_to_rollout")


def check_filter(name: str, value: Any) -> None:
    """Refuse a filter value that no row can have. The same rule is in netlify/functions/api.mts."""
    if value and str(value) not in FILTER_VALUES[name]:
        raise ValueError(f"Unknown {name} {str(value)!r}. Use one of: {', '.join(FILTER_VALUES[name])}.")


def _summarize_lags(rows: list[dict[str, Any]]) -> tuple[dict[str, Any], list[str]]:
    computed = [r for r in rows if r["status"] == "computed"]
    clean = [r for r in computed if not (r.get("bound") or "")]
    bounded = [r for r in computed if (r.get("bound") or "")]
    open_rows = [r for r in rows if r["status"] == "open"]
    missing_rows = [r for r in rows if r["status"].startswith("missing_")]
    other_brand = [r for r in rows if r["status"] == "excluded_other_brand"]

    bound_counts = dict(collections.Counter(r["bound"] for r in bounded))
    scope_counts = dict(collections.Counter(r["m6_scope"] for r in computed if r.get("m6_scope")))
    neg_clean = [r for r in clean if "negative" in (r.get("flags") or "")]

    lows = [float(r["lag_low_months"]) for r in clean if r["lag_low_months"] is not None]
    highs = [float(r["lag_high_months"]) for r in clean if r["lag_high_months"] is not None]

    warnings: list[str] = []
    if len(clean) == 0 and len(bounded) > 0:
        warnings.append(f"All {len(bounded)} lag(s) carry a caveat ({_counted(bound_counts, BOUND_WORDS)}), so there is no median.")
    elif 0 < len(clean) < 5:
        warnings.append(f"Small sample size: clean median rests on only n={len(clean)} unbounded pair(s).")
    if len(bounded) > 0:
        warnings.append(f"{len(bounded)} lag(s) carry a caveat ({_counted(bound_counts, BOUND_WORDS)}) and are left out of the median.")
    if len(open_rows) > 0:
        warnings.append(
            f"{len(open_rows)} pair(s) are still waiting: the country had not introduced the vaccine type when the latest WHO data ended."
        )
    if len(scope_counts) > 1:
        warnings.append(
            f"The rollouts here are of more than one type ({_counted(scope_counts, SCOPE_WORDS)}); pass m6_scope to compare like with like."
        )
    elif scope_counts and "national_programme" not in scope_counts:
        warnings.append(f"Every rollout here is of the type {SCOPE_WORDS.get(next(iter(scope_counts)), plain(next(iter(scope_counts))))}, not a national programme.")
    if neg_clean:
        warnings.append(
            f"{len(neg_clean)} clean lag(s) are negative (real system findings such as pre-PQ rollout or pre-registration delivery)."
        )

    summary = {
        "total_rows_matched": len(rows),
        "computed_pairs": len(computed),
        "clean_pairs": len(clean),
        "median_low_months": _median_round(lows),
        "median_high_months": _median_round(highs),
        "shortest_low_months": min(lows) if lows else None,
        "longest_high_months": max(highs) if highs else None,
        "negative_clean_count": len(neg_clean),
        "bounded_or_excluded_count": len(bounded),
        "bound_breakdown": bound_counts,
        "open_count": len(open_rows),
        "missing_count": len(missing_rows),
        "excluded_other_brand_count": len(other_brand),
        "m6_scope_breakdown": scope_counts,
    }
    return summary, warnings


def _withhold_country_median(summary: dict[str, Any], warnings: list[str], force: bool = False) -> bool:
    """A median for one country rests on too few comparable lags to be a finding. Withhold it below the floor.

    `force` withholds it whatever the count: lags of different modalities in one country are not comparable.
    """
    if not force and summary.get("pairs_in_median", summary["clean_pairs"]) >= MIN_COUNTRY_PAIRS:
        return False
    summary["median_low_months"] = summary["median_high_months"] = None
    summary["median_withheld"] = True
    warnings[:] = [w for w in warnings if not w.startswith("Small sample size")]
    return True


COUNTRY_MEDIAN_NOTE = (
    f"A median for one country is given only where it rests on at least {MIN_COUNTRY_PAIRS} clean lags of one "
    "modality, and only when a modality is given. Read each product's lag with its label instead, and do not rank countries."
)


def _one_like_for_like_median(
    rows: list[dict[str, Any]], summary: dict[str, Any], warnings: list[str], segment: str | None, role: str | None,
    m6_scope: str | None = None,
) -> list[str]:
    """Give a median only for lags that measure the same thing. Returns the warnings to put first.

    Without a segment the rows cover different steps, so no median is given. Vaccine lags of more than one
    role (first introductions, switches, additions) are not pooled: the median counts first introductions.
    Rollouts of medicines, diagnostics and biologics of more than one type are not pooled either: the median
    counts national programmes. These are the bases of the headline figures, so one question has one answer.
    """
    first: list[str] = []
    clean = [r for r in rows if r["status"] == "computed" and not (r.get("bound") or "")]
    if not segment:
        by_segment = []
        for seg in sorted({r["segment"] for r in rows}):
            s, _ = _summarize_lags([r for r in rows if r["segment"] == seg])
            by_segment.append({
                "segment": seg,
                "from_to": SEGMENT_WORDS.get(seg, plain(seg)),
                "clean_pairs": s["clean_pairs"],
                "median_low_months": s["median_low_months"],
                "median_high_months": s["median_high_months"],
                "bounded_or_excluded_count": s["bounded_or_excluded_count"],
            })
        for field in ("median_low_months", "median_high_months", "shortest_low_months", "longest_high_months"):
            summary[field] = None
        summary["median_by_segment"] = by_segment
        summary["median_basis"] = "none: no segment was given"
        warnings[:] = [w for w in warnings if not w.startswith("Small sample size")]
        first.append(
            "No segment was given, so no median is returned: the rows cover different steps, and a median across "
            "them has no meaning. Pass segment=Total for first approval to rollout, or read summary.median_by_segment. "
            "For one product in one country use get_pair (/v1/pairs/{product}/{country})."
        )
        return first
    basis = f"lags with no caveat, segment {segment}"
    kept = clean
    roles = collections.Counter(r["role"] for r in clean if r["modality"] == "vaccine")
    if not role and len(roles) > 1 and roles.get("first_introduction"):
        kept = [r for r in kept if r["modality"] != "vaccine" or r["role"] == "first_introduction"]
        basis += "; vaccines: first introductions only"
        first.append(
            f"The vaccine lags here are of more than one kind ({_counted(roles, {})}). The median counts the "
            f"{roles['first_introduction']} first introductions only; pass role to choose another kind."
        )
    elif role:
        basis += f", role {role}"
    scopes = collections.Counter(r["m6_scope"] for r in clean if r["modality"] != "vaccine" and r.get("m6_scope"))
    if segment in ROLLOUT_SEGMENTS and not m6_scope and len(scopes) > 1 and scopes.get("national_programme"):
        kept = [r for r in kept if r["modality"] == "vaccine" or r["m6_scope"] == "national_programme"]
        basis += "; medicines, diagnostics and biologics: national programmes only"
        first.append(
            f"The rollouts here are of more than one type ({_counted(scopes, SCOPE_WORDS)}). The median counts the "
            f"{scopes['national_programme']} national programmes only; pass m6_scope to choose another type."
        )
        warnings[:] = [w for w in warnings if not w.startswith("The rollouts here are of more than one type")]
    elif m6_scope:
        basis += f", rollout type {m6_scope}"
    if len(kept) != len(clean):
        lows = [float(r["lag_low_months"]) for r in kept if r["lag_low_months"] is not None]
        highs = [float(r["lag_high_months"]) for r in kept if r["lag_high_months"] is not None]
        summary["median_low_months"] = _median_round(lows)
        summary["median_high_months"] = _median_round(highs)
        summary["shortest_low_months"] = min(lows) if lows else None
        summary["longest_high_months"] = max(highs) if highs else None
    summary["pairs_in_median"] = len(kept)
    summary["median_basis"] = basis
    if len({r["modality"] for r in clean}) > 1:
        first.append("The lags here are of more than one modality; pass modality for a figure that compares like with like.")
    if summary["excluded_other_brand_count"]:
        first.append(
            f"{summary['excluded_other_brand_count']} lag(s) have no figure because the country uses another "
            "brand of the same vaccine type. This is not missing data."
        )
    if summary["missing_count"]:
        first.append(
            f"{summary['missing_count']} lag(s) have no figure because no public source was found for one of the two "
            "dates. A date that was not found is not evidence that the step did not happen."
        )
    return first


class AtlasClient:
    """Read-only epistemic client for querying Access Lag Atlas."""

    def __init__(self, db_path: pathlib.Path | str | None = None, auto_download: bool = True) -> None:
        self.db_path = resolve_db_path(db_path, auto_download=auto_download)
        if not self.db_path.exists():
            raise FileNotFoundError(
                f"Compiled database not found at {self.db_path}. Run `python3 -m atlas compile` first."
            )

        # Only link a local database to a bundle when its bytes match the sibling manifest.
        # release_match: "archived" (the data of the archived release), "preview" (newer data under the same
        # version label) or "unverified" (a database file without its manifest).
        self.build = {"doi_scope": "concept", "release_match": "unverified", "engine_version": __version__}
        hasher = hashlib.sha256()
        with self.db_path.open("rb") as database:
            for chunk in iter(lambda: database.read(1024 * 1024), b""):
                hasher.update(chunk)
        digest = hasher.hexdigest()
        self.build["sqlite_sha256"] = digest
        try:
            manifest = json.loads(self.db_path.with_name("release_manifest.json").read_text(encoding="utf8"))
            artifacts = manifest["artifacts"]
            if artifacts["atlas.sqlite"]["sha256"] == digest and manifest["dataset_version"] == DATASET_VERSION:
                self.build.update(bundle_sha256=artifacts["atlas_bundle.json"]["sha256"],
                                  built_at_utc=manifest["built_at_utc"])
                if manifest.get("release_match") in ("archived", "preview"):
                    self.build["release_match"] = manifest["release_match"]
        except (OSError, ValueError, KeyError, TypeError):
            pass  # Standalone SQLite files may have no matching manifest.

    def close(self) -> None:
        """No persistent connection is held open; provided for API symmetry."""
        return None

    def __enter__(self) -> AtlasClient:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def list_products(self, modality: str | None = None) -> dict[str, Any]:
        check_filter("modality", modality)
        if modality:
            rows = self._fetchall(
                "SELECT * FROM products WHERE modality = ? ORDER BY modality, product_id",
                (modality,),
            )
        else:
            rows = self._fetchall("SELECT * FROM products ORDER BY modality, product_id")
        return self._envelope(
            {"tool": "list_products", "modality": modality},
            {"count": len(rows), "products": rows},
            cite_context=f"products(modality={modality})",
        )

    def list_countries(self) -> dict[str, Any]:
        rows = self._fetchall(
            """
            SELECT c.*, ctx.world_bank_income_group, ctx.gni_per_capita_usd,
                   ctx.population_total, ctx.population_0_14,
                   ctx.gavi_eligible, ctx.gavi_transition_phase,
                   ctx.global_fund_tracked_deliveries, ctx.who_region
            FROM countries c
            LEFT JOIN context_country ctx ON ctx.iso3 = c.iso3
            ORDER BY c.iso3
            """
        )
        return self._envelope(
            {"tool": "list_countries"},
            {"count": len(rows), "countries": rows},
            cite_context="countries",
        )

    def resolve_product(self, product: Any) -> str:
        """A product id from an id or a name ('bdq', 'Bedaquiline', 'lenacapavir')."""
        rows = self._fetchall("SELECT product_id, display_name FROM products ORDER BY product_id")
        return _resolve(product, rows, "product_id", ("display_name",), "product", "/v1/products", whole_words=True)

    def resolve_country(self, country: Any) -> str:
        """An ISO3 code from a three-letter or two-letter code or a name ('KEN', 'ke', 'Kenya')."""
        rows = self._fetchall("SELECT iso3, name, who_name, global_fund_name, unicef_name FROM countries ORDER BY iso3")
        return _resolve(country, rows, "iso3", ("name", "who_name", "global_fund_name", "unicef_name"), "country",
                        "/v1/countries", codes=ISO2)

    def list_findings(
        self,
        modality: str | None = None,
        figure: str | None = None,
    ) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if modality:
            clauses.append("modality = ?")
            params.append(modality)
        if figure:
            clauses.append("figure = ?")
            params.append(figure)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = self._fetchall(
            f'SELECT * FROM findings {where} ORDER BY modality, figure, "group"',
            tuple(params),
        )
        return self._envelope(
            {"tool": "list_findings", "modality": modality, "figure": figure},
            {"count": len(rows), "findings": rows},
            cite_context=f"findings(modality={modality}, figure={figure})",
        )

    def _connect(self) -> sqlite3.Connection:
        uri = f"file:{self.db_path.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def _fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def _fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(sql, params).fetchone()
            return dict(row) if row is not None else None

    def format_citation(self, style: str = "all", context: str | None = None) -> dict[str, Any]:
        today_str = dt.date.today().isoformat()
        year = RELEASE_DATE[:4]
        doi_url = f"https://doi.org/{DOI}"
        ctx_suffix = f" [Query: {context}]" if context else ""
        # Two builds can carry the same version, so the build date stands beside it.
        # A database file without its manifest has no known build date.
        day = self.build.get("built_at_utc", "")[:10]
        built = f", built {day}" if day else ""
        note = f"Built {day}; " if day else ""
        # A preview build has data that no archive holds, so it may not pass as the version whose label it carries.
        preview = bool(day) and self.build.get("release_match") == "preview"
        label = f"preview after version {DATASET_VERSION}, built {day}, not archived"
        # Where to find it. The DOI holds the archived release, so a preview names the website first and says what the DOI holds.
        archived = f"archived release {ARCHIVED_RELEASE['version']}: {doi_url}"
        where = f"Zenodo. {doi_url}"
        if preview:
            year = day[:4]
            note = f"{label[0].upper()}{label[1:]}; the DOI holds archived release {ARCHIVED_RELEASE['version']}; "
            where = f"{CANONICAL_URL}. A{archived[1:]}"
        cites = {
            **self.build,
            "dataset_version": DATASET_VERSION,
            "license": DATA_LICENSE,
            "accessed": today_str,
            "doi": DOI,
            "inline": f"Access Lag Atlas ({label if preview else DATASET_VERSION + built}){ctx_suffix}",
            "apa": (
                f"{CITATION_AUTHORS['apa']}. ({year}). Access Lag Atlas "
                f"({label[0].upper() + label[1:] if preview else 'Version ' + DATASET_VERSION + built}) "
                f"[Data set]. {where} ({'' if preview else f'Website: {CANONICAL_URL}; '}Repository: {REPO_URL}; License: {DATA_LICENSE}).{ctx_suffix}"
            ),
            "lancet_nature": (
                f"Access Lag Atlas, {label if preview else 'version ' + DATASET_VERSION + built} "
                f"({year}; {f'{CANONICAL_URL}; {archived}' if preview else doi_url}; accessed {today_str}).{ctx_suffix}"
            ),
            "investment_memo_footnote": (
                f"Source: Access Lag Atlas{', ' + label if preview else ' ' + DATASET_VERSION + built} "
                f"({DATA_LICENSE}, {f'{CANONICAL_URL}; {archived}' if preview else doi_url}){ctx_suffix}. "
                f"Medians use only lags with no caveat; each figure is a range set by the precision of its dates."
            ),
            "bibtex": (
                f"@dataset{{access_lag_atlas_{DATASET_VERSION.replace('.', '_').replace('-', '_')},\n"
                f"  title     = {{Access Lag Atlas}},\n"
                f"  author    = {{{CITATION_AUTHORS['bibtex']}}},\n"
                f"  version   = {{{DATASET_VERSION}{f' (preview built {day}, not archived)' if preview else ''}}},\n"
                f"  year      = {{{year}}},\n"
                + ("" if preview else f"  publisher = {{Zenodo}},\n") +
                f"  doi       = {{{DOI}}},\n"
                f"  url       = {{{CANONICAL_URL}}},\n"
                f"  note      = {{{note}Repository: {REPO_URL}; License: {DATA_LICENSE}{ctx_suffix}}}\n"
                f"}}"
            ),
        }
        if style != "all" and style in cites:
            return {
                "dataset_version": DATASET_VERSION,
                "style": style,
                "citation": cites[style],
            }
        return cites

    def _envelope(
        self,
        query: dict[str, Any],
        payload: dict[str, Any],
        warnings: list[str] | None = None,
        cite_context: str | None = None,
    ) -> dict[str, Any]:
        if query.get("tool") == "query_lags":
            cite_context = json.dumps(query, sort_keys=True)
        return {
            "dataset_version": DATASET_VERSION,
            "license": DATA_LICENSE,
            "epistemic_notice": EPISTEMIC_NOTICE,
            "warnings": warnings or [],
            "query": query,
            **payload,
            "citation": self.format_citation("all", context=cite_context),
        }

    # ------------------------------------------------------------------
    # Tool 1: get_methodology
    # ------------------------------------------------------------------
    def get_methodology(self, topic: str | None = None) -> dict[str, Any]:
        decisions = self._fetchall("SELECT * FROM decisions ORDER BY date, decision_id")
        if topic:
            t = topic.lower()
            decisions = [
                d for d in decisions
                if t in (d["scope"] + " " + d["title"] + " " + d["rule"]).lower()
            ]
        sections = {
            "milestones": {
                "M1": "First stringent regulatory approval (FDA/EMA/FAMHP), WHO NRA of record (CDSCO India), or WHO global endorsement/PQ where no stringent approval existed at introduction; indication-specific for HIV PrEP injectables.",
                "M2": "Earliest WHO prequalification effective date (vaccines, IVD diagnostics, biotherapeutics) or earlier of WHO PQ and FDA tentative approval (medicines); not_applicable where adopted via WHO policy endorsement before PQ listing (xpert_mtb_rif).",
                "M3": "First national regulatory registration (or special/emergency authorisation) across national medicine/IVD registers or WHO CRP. Renewal dates are NEVER written as M3.",
                "M4": "Gavi funding decision paying for first doses (vaccines; not_applicable if donated) or first Global Fund purchase order (medicines & diagnostics, always upper_bound; not_applicable for biologics).",
                "M5": "First doses/units delivered in country (demo/pilot/campaign/programme; trials excluded). Global Fund medicine & diagnostic deliveries carry upper_bound; not_applicable for biologics.",
                "M6": "First country rollout/use (including WHO TB lab_xpert operational sites for diagnostics), explicitly tagged by m6_scope.",
            },
            "m6_scope_vocabulary": {
                "national_programme": "Routine national rollout, national switch/addition, national TB programme patient starts, or WHO TB lab_xpert diagnostic rollout.",
                "ministry_pilot": "Sub-national pilot or early-adopter sites run with the Ministry of Health / national programme.",
                "policy_adoption": "National treatment guideline/policy adoption year (WHO WMR), where clinic use may follow later.",
                "clinic_network_sample": "Earliest use observed in research-network clinics (IeDEA), low confidence with upper_bound.",
            },
            "regulatory_pathway_vocabulary": {
                "national_standard": "Routine marketing authorisation in national register or NRA announcement.",
                "who_crp": "WHO Collaborative Registration Procedure (upper_bound unless national register confirms no earlier registration).",
                "special_or_emergency_auth": "Conditional, pilot, or emergency authorisation (e.g., MVIP or Ghana R21 conditional approval).",
                "regional_joint_review": "Regional harmonization pathway (AMA, EAC, ZAZIBONA, ECOWAS).",
                "secondary_unverified": "Secondary literature without primary NRA record (low confidence, excluded from clean figures).",
            },
            "bound_algebra": {
                "rule": "exclude -> excluded; upper_bound on both A and B -> unknown_bound; upper_bound on B only -> upper_bound (at most); upper_bound on A only -> lower_bound (at least); neither -> clean ('').",
                "interval_formula": "lag_low = round((b0 - a1).days / 30.4375, 1); lag_high = round((b1 - a0).days / 30.4375, 1).",
                "quoting_rule": "Headline medians MUST use only clean (bound == '') rows; always report intervals and bounded/excluded counts.",
            },
            "price_rules": {
                "medicines_and_diagnostics": "Global Fund PQR unit price = pack_price_usd / units_per_pack (per tablet/vial/cartridge/test), grouped by delivery year; >4x or <0.25x yearly worldwide median (n>=5) flagged far_from_typical and excluded from stats.",
                "vaccines": "UNICEF Supply Division Gavi FCA price per dose in original currency (USD/EUR, unconverted); forecast years excluded; donated first doses unpriced.",
                "biologics": "No global pooled donor procurement feed (Global Fund/Gavi) covers oncology/diabetes biologics.",
            },
        }
        return self._envelope(
            {"tool": "get_methodology", "topic": topic},
            {
                "methodology": sections,
                "ratified_decisions": [d for d in decisions if d["status"] == "ratified"],
                "proposed_decisions": [d for d in decisions if d["status"] == "proposed"],
            },
            cite_context="Methodology & ADRs",
        )

    # ------------------------------------------------------------------
    # Tool 2: query_lags
    # ------------------------------------------------------------------
    def query_lags(
        self,
        product_id: str | None = None,
        iso3: str | None = None,
        modality: str | None = None,
        segment: str | None = None,
        role: str | None = None,
        m6_scope: str | None = None,
        therapeutic_area: str | None = None,
        gavi_transition_phase: str | None = None,
        include_bounded: bool = True,
        include_open: bool = False,
        include_rows: bool = True,
        limit: int = 100,
    ) -> dict[str, Any]:
        for name, value in (("modality", modality), ("segment", segment), ("role", role), ("m6_scope", m6_scope)):
            check_filter(name, value)
        clauses: list[str] = []
        params: list[Any] = []
        if product_id:
            product_id = self.resolve_product(product_id)
            clauses.append("l.product_id = ?")
            params.append(product_id)
        if iso3:
            iso3 = self.resolve_country(iso3)
            clauses.append("l.iso3 = ?")
            params.append(iso3)
        if modality:
            clauses.append("l.modality = ?")
            params.append(modality)
        if segment:
            clauses.append("l.segment = ?")
            params.append(segment)
        if role:
            clauses.append("l.role = ?")
            params.append(role)
        if m6_scope:
            clauses.append("l.m6_scope = ?")
            params.append(m6_scope)
        if therapeutic_area:
            clauses.append("LOWER(p.therapeutic_area) = LOWER(?)")
            params.append(therapeutic_area)
        if gavi_transition_phase:
            clauses.append("ctx.gavi_transition_phase = ?")
            params.append(gavi_transition_phase)

        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"""
            SELECT l.*, p.display_name, p.therapeutic_area, c.name AS country_name,
                   ctx.world_bank_income_group, ctx.gavi_transition_phase
            FROM lags l
            JOIN products p ON p.product_id = l.product_id
            JOIN countries c ON c.iso3 = l.iso3
            LEFT JOIN context_country ctx ON ctx.iso3 = l.iso3
            {where}
            ORDER BY l.modality, l.product_id, l.iso3, l.segment
        """
        all_rows = self._fetchall(sql, tuple(params))
        summary, warnings = _summarize_lags(all_rows)
        first = _one_like_for_like_median(all_rows, summary, warnings, segment, role, m6_scope)
        if iso3 and not product_id and segment and _withhold_country_median(summary, warnings, force=not modality):
            summary["median_basis"] = (f"none: fewer than {MIN_COUNTRY_PAIRS} clean lags in this country" if modality
                                       else "none: no modality was given for a country")
            first.append(COUNTRY_MEDIAN_NOTE)
        warnings = first + warnings
        if role == "first_introduction":
            # Waiting pairs carry role 'not_introduced', so the role filter hides them.
            kept = [(c, v) for c, v in zip(clauses, params) if c not in ("l.role = ?", "l.m6_scope = ?")]
            open_where = " AND ".join(["l.role = 'not_introduced'", "l.status = 'open'", *(c for c, _ in kept)])
            summary["not_introduced_count"] = self._fetchone(
                f"""
                SELECT COUNT(DISTINCT l.product_id || '|' || l.iso3) AS n
                FROM lags l
                JOIN products p ON p.product_id = l.product_id
                LEFT JOIN context_country ctx ON ctx.iso3 = l.iso3
                WHERE {open_where}
                """,
                tuple(v for _, v in kept),
            )["n"]
            if summary["not_introduced_count"]:
                warnings.append(
                    f"{summary['not_introduced_count']} product-country pair(s) have not introduced the vaccine type yet; "
                    "the median covers completed introductions only and understates the typical wait."
                )

        # Filter returned row list according to include_bounded / include_open while ALWAYS keeping full summary counts
        filtered: list[dict[str, Any]] = []
        for r in all_rows:
            st = r["status"]
            bd = r.get("bound") or ""
            if st == "computed" and not bd:
                keep = True
            elif st == "computed" and bd:
                keep = include_bounded
            elif st == "open":
                keep = include_open
            else:
                keep = False
            if keep:
                filtered.append(_labelled(r))

        returned = filtered[:limit] if include_rows else []
        truncated = include_rows and len(filtered) > limit
        if truncated:
            warnings.append(f"Row list truncated to limit={limit} of {len(filtered)} matching display rows (summary reflects all rows).")

        return self._envelope(
            {
                "tool": "query_lags",
                "product_id": product_id,
                "iso3": iso3,
                "modality": modality,
                "segment": segment,
                "role": role,
                "m6_scope": m6_scope,
                "therapeutic_area": therapeutic_area,
                "gavi_transition_phase": gavi_transition_phase,
                "include_bounded": include_bounded,
                "include_open": include_open,
                "include_rows": include_rows,
                "limit": limit,
            },
            {
                "summary": summary,
                "returned_rows": len(returned),
                "truncated": truncated,
                "results": returned,
            },
            warnings=warnings,
        )

    # ------------------------------------------------------------------
    # Tool 3: get_bottleneck_breakdown
    # ------------------------------------------------------------------
    def get_bottleneck_breakdown(
        self,
        modality: str | None = None,
        group_by: str = "segment",
        product_id: str | None = None,
        iso3: str | None = None,
        role: str | None = None,
        m6_scope: str | None = None,
    ) -> dict[str, Any]:
        for name, value in (("modality", modality), ("role", role), ("m6_scope", m6_scope)):
            check_filter(name, value)
        warnings: list[str] = []

        if group_by == "regulatory_pathway":
            clauses = ["m.milestone_code = 'M3'", "m.status = 'found'"]
            params: list[Any] = []
            if modality:
                clauses.append("m.modality = ?")
                params.append(modality)
            if product_id:
                clauses.append("m.product_id = ?")
                params.append(product_id)
            if iso3:
                clauses.append("m.iso3 = ?")
                params.append(iso3.upper())
            rows = self._fetchall(
                f"""
                SELECT m.modality, m.regulatory_pathway, m.product_id, m.iso3,
                       lb.lag_low_months AS pq_to_reg_low, lb.lag_high_months AS pq_to_reg_high, lb.bound AS pq_to_reg_bound, lb.status AS pq_to_reg_status,
                       la.lag_low_months AS app_to_reg_low, la.lag_high_months AS app_to_reg_high, la.bound AS app_to_reg_bound, la.status AS app_to_reg_status
                FROM milestones m
                LEFT JOIN lags lb ON lb.product_id = m.product_id AND lb.iso3 = m.iso3 AND lb.segment = 'B'
                LEFT JOIN lags la ON la.product_id = m.product_id AND la.iso3 = m.iso3 AND la.segment = 'approval_to_registration'
                WHERE {' AND '.join(clauses)}
                """,
                tuple(params),
            )
            groups: dict[tuple[str, str], list[dict[str, Any]]] = collections.defaultdict(list)
            for r in rows:
                groups[(r["modality"], r["regulatory_pathway"])].append(r)
            breakdown = []
            for (mod, path), grp in sorted(groups.items()):
                clean_b = [r for r in grp if r["pq_to_reg_status"] == "computed" and not (r["pq_to_reg_bound"] or "")]
                ub_b = [r for r in grp if r["pq_to_reg_status"] == "computed" and r["pq_to_reg_bound"] == "upper_bound"]
                clean_a = [r for r in grp if r["app_to_reg_status"] == "computed" and not (r["app_to_reg_bound"] or "")]
                ub_a = [r for r in grp if r["app_to_reg_status"] == "computed" and r["app_to_reg_bound"] == "upper_bound"]
                breakdown.append({
                    "modality": mod,
                    "regulatory_pathway": path,
                    "found_registrations": len(grp),
                    "pq_to_reg_clean_pairs": len(clean_b),
                    "pq_to_reg_clean_median_low": _median_round([r["pq_to_reg_low"] for r in clean_b]),
                    "pq_to_reg_clean_median_high": _median_round([r["pq_to_reg_high"] for r in clean_b]),
                    "pq_to_reg_upper_bound_pairs": len(ub_b),
                    "pq_to_reg_upper_bound_median_low": _median_round([r["pq_to_reg_low"] for r in ub_b]),
                    "approval_to_reg_clean_pairs": len(clean_a),
                    "approval_to_reg_clean_median_low": _median_round([r["app_to_reg_low"] for r in clean_a]),
                    "approval_to_reg_clean_median_high": _median_round([r["app_to_reg_high"] for r in clean_a]),
                    "approval_to_reg_upper_bound_pairs": len(ub_a),
                    "approval_to_reg_upper_bound_median_low": _median_round([r["app_to_reg_low"] for r in ub_a]),
                })
            warnings.append(
                "WHO CRP registrations carry upper_bound caveats because an earlier non-CRP registration cannot be excluded; "
                "upper-bound medians are reported separately from clean medians."
            )
            return self._envelope(
                {"tool": "get_bottleneck_breakdown", "modality": modality, "group_by": group_by},
                {"breakdown": breakdown},
                warnings=warnings,
                cite_context=f"bottleneck(group_by=regulatory_pathway, modality={modality})",
            )

        clauses = []
        params = []
        if modality:
            clauses.append("l.modality = ?")
            params.append(modality)
        if product_id:
            clauses.append("l.product_id = ?")
            params.append(product_id)
        if iso3:
            clauses.append("l.iso3 = ?")
            params.append(iso3.upper())
        if role:
            clauses.append("l.role = ?")
            params.append(role)
        elif modality == "vaccine" and group_by in ("segment", "cohort"):
            clauses.append("l.role = 'first_introduction'")
            warnings.append("Defaulted vaccine bottleneck filter to role='first_introduction' (pass role=None or explicit role to include switches/additions).")
        if m6_scope:
            clauses.append("l.m6_scope = ?")
            params.append(m6_scope)

        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = self._fetchall(
            f"""
            SELECT l.*, p.display_name, p.therapeutic_area, c.name AS country_name,
                   m1.date AS m1_date
            FROM lags l
            JOIN products p ON p.product_id = l.product_id
            JOIN countries c ON c.iso3 = l.iso3
            LEFT JOIN milestones m1 ON m1.product_id = l.product_id AND m1.iso3 = '' AND m1.milestone_code = 'M1'
            {where}
            """,
            tuple(params),
        )

        # Group according to group_by
        key_fn = {
            "segment": lambda r: (r["modality"], r["segment"]),
            "product": lambda r: (r["modality"], f"{r['product_id']} ({r['display_name']})"),
            "country": lambda r: (r["modality"], f"{r['iso3']} ({r['country_name']})"),
            "cohort": lambda r: (r["modality"], (r["m1_date"] or "unknown")[:4]),
            "m6_scope": lambda r: (r["modality"], r["m6_scope"] or "not_m6_segment"),
        }.get(group_by)
        if key_fn is None:
            raise ValueError(f"Unsupported group_by={group_by!r}. Use segment, product, country, cohort, m6_scope, or regulatory_pathway.")

        # When grouping by product/country/cohort/m6_scope, anchor to Total (M1->M6) unless segment is group_by
        if group_by == "segment":
            target_rows = rows
        elif group_by == "m6_scope":
            target_rows = [r for r in rows if r["segment"] == "Total" and (r.get("m6_scope") or "")]
        else:
            target_rows = [r for r in rows if r["segment"] == "Total"]
        if group_by in ("segment", "country", "cohort") and not (m6_scope or product_id):
            target_rows, scope_w = _headline_scope(target_rows)
            warnings.extend(scope_w)
        elif not m6_scope and group_by != "m6_scope" and _headline_scope(target_rows)[1]:
            warnings.append(
                "Medicine/diagnostic/biologic medians here count every m6_scope, not national programmes only (DEC-2026-12-25-01, DEC-2026-12-28-04, DEC-2026-12-28-05); filter by m6_scope to compare with the headline."
            )
        grouped: dict[tuple[str, str], list[dict[str, Any]]] = collections.defaultdict(list)
        for r in target_rows:
            grouped[key_fn(r)].append(r)

        # Compute share of Total lag after WHO PQ (1 - A/Total) per modality
        pair_segs: dict[tuple[str, str, str], dict[str, dict[str, Any]]] = collections.defaultdict(dict)
        for r in rows:
            pair_segs[(r["modality"], r["product_id"], r["iso3"])][r["segment"]] = r
        post_pq_shares: dict[str, dict[str, Any]] = {}
        for mod in ("vaccine", "medicine", "diagnostic", "biologic"):
            s_lo, s_hi = [], []
            for (m, _, _), segs in pair_segs.items():
                if m != mod:
                    continue
                t, a = segs.get("Total"), segs.get("A")
                if (
                    t and a and t["status"] == "computed" and a["status"] == "computed"
                    and not (t["bound"] or "") and not (a["bound"] or "")
                    and t["lag_low_months"] and t["lag_low_months"] > 0
                    and t["lag_high_months"] and t["lag_high_months"] > 0
                ):
                    s_lo.append(1.0 - float(a["lag_high_months"]) / float(t["lag_low_months"]))
                    s_hi.append(1.0 - float(a["lag_low_months"]) / float(t["lag_high_months"]))
            if s_lo:
                post_pq_shares[mod] = {
                    "pairs": len(s_lo),
                    "median_share_after_pq_low": round(statistics.median(s_lo), 2),
                    "median_share_after_pq_high": round(statistics.median(s_hi), 2),
                }

        breakdown = []
        for (mod, grp_label), grp_rows in sorted(grouped.items()):
            s, _ = _summarize_lags(grp_rows)
            breakdown.append({
                "modality": mod,
                "group": grp_label,
                "clean_pairs": s["clean_pairs"],
                "small_n_warning": 0 < s["clean_pairs"] < 5,
                "median_low_months": s["median_low_months"],
                "median_high_months": s["median_high_months"],
                "shortest_low_months": s["shortest_low_months"],
                "longest_high_months": s["longest_high_months"],
                "negative_clean_count": s["negative_clean_count"],
                "bounded_or_excluded_count": s["bounded_or_excluded_count"],
                "bound_breakdown": s["bound_breakdown"],
                "open_count": s["open_count"],
            })

        if group_by == "country":
            withheld = 0
            for b in breakdown:
                b["median_withheld"] = b["clean_pairs"] < MIN_COUNTRY_PAIRS
                if b["median_withheld"]:
                    withheld += 1
                    b["median_low_months"] = b["median_high_months"] = None
            warnings.append(
                f"A country median is given only where it rests on at least {MIN_COUNTRY_PAIRS} clean lags of one "
                f"modality; {withheld} of {len(breakdown)} groups have fewer, so theirs is withheld. The products "
                "differ between countries, so do not rank countries by these figures."
            )

        return self._envelope(
            {
                "tool": "get_bottleneck_breakdown",
                "modality": modality,
                "group_by": group_by,
                "product_id": product_id,
                "iso3": iso3,
                "role": role,
                "m6_scope": m6_scope,
            },
            {
                "share_of_total_after_pq": post_pq_shares,
                "breakdown": breakdown,
            },
            warnings=warnings,
            cite_context=f"bottleneck(group_by={group_by}, modality={modality})",
        )

    # ------------------------------------------------------------------
    # Tool 4: get_product_dossier
    # ------------------------------------------------------------------
    def get_product_dossier(self, product_id: str) -> dict[str, Any]:
        product_id = self.resolve_product(product_id)
        product = self._fetchone("SELECT * FROM products WHERE product_id = ?", (product_id,))

        global_ms = self._fetchall(
            """
            SELECT * FROM v_milestone_provenance
            WHERE product_id = ? AND iso3 = ''
            ORDER BY milestone_code
            """,
            (product_id,),
        )
        country_ms = self._fetchall(
            """
            SELECT * FROM milestones
            WHERE product_id = ? AND iso3 != ''
            ORDER BY iso3, milestone_code
            """,
            (product_id,),
        )
        total_lags = self._fetchall(
            """
            SELECT l.*, c.name AS country_name
            FROM lags l JOIN countries c ON c.iso3 = l.iso3
            WHERE l.product_id = ? AND l.segment = 'Total'
            ORDER BY l.iso3
            """,
            (product_id,),
        )
        prices = self._fetchall(
            "SELECT * FROM lag_prices WHERE product_id = ? ORDER BY iso3",
            (product_id,),
        )
        annual_prices = self._fetchall(
            "SELECT * FROM prices_annual WHERE product_id = ? AND scope != 'global_fund_country' ORDER BY year, presentation",
            (product_id,),
        )

        summary, warnings = _summarize_lags(total_lags)
        # The same basis as query_lags, so the two give one median for one product.
        warnings = _one_like_for_like_median(total_lags, summary, warnings, "Total", None) + warnings
        by_country: dict[str, dict[str, Any]] = {}
        for m in country_ms:
            entry = by_country.setdefault(m["iso3"], {"iso3": m["iso3"], "role": m["role"], "milestones": {}})
            entry["milestones"][m["milestone_code"]] = {
                "date": m["date"],
                "date_precision": m["date_precision"],
                "status": m["status"],
                "confidence": m["confidence"],
                "m6_scope": m["m6_scope"],
                "regulatory_pathway": m["regulatory_pathway"],
                "source_id": m["source_id"],
            }
        lag_by_iso = {r["iso3"]: r for r in total_lags}
        price_by_iso = {r["iso3"]: r for r in prices}
        timeline = []
        for iso, entry in sorted(by_country.items()):
            lg = lag_by_iso.get(iso, {})
            pr = price_by_iso.get(iso, {})
            timeline.append({
                "iso3": iso,
                "country_name": lg.get("country_name", ""),
                "role": entry["role"],
                "milestones": entry["milestones"],
                "total_lag": {
                    "interval_months": [lg.get("lag_low_months"), lg.get("lag_high_months")],
                    "status": lg.get("status", ""),
                    "bound": lg.get("bound", ""),
                    "caveats": lg.get("caveats", ""),
                    "label": lag_words(lg or None)["label"],
                    "reading": lag_sentence(lg or None),
                },
                "pricing": {
                    "first_delivery_price_low": pr.get("first_delivery_price_low"),
                    "first_delivery_price_high": pr.get("first_delivery_price_high"),
                    "first_delivery_currency": pr.get("first_delivery_currency", ""),
                    "latest_year": pr.get("latest_year"),
                    "latest_price_low": pr.get("latest_price_low"),
                    "latest_price_high": pr.get("latest_price_high"),
                    "latest_currency": pr.get("latest_currency", ""),
                    "cost_per_person_first_usd": pr.get("cost_per_person_first_usd"),
                    "cost_per_person_latest_usd": pr.get("cost_per_person_latest_usd"),
                },
            })

        return self._envelope(
            {"tool": "get_product_dossier", "product_id": product_id},
            {
                "product": product,
                "global_milestones": global_ms,
                "total_lag_summary": summary,
                "country_timelines": timeline,
                "reference_annual_prices": annual_prices,
            },
            warnings=warnings,
            cite_context=f"product_dossier({product_id})",
        )

    # ------------------------------------------------------------------
    # Tool 5: get_country_dossier
    # ------------------------------------------------------------------
    def get_country_dossier(self, iso3: str) -> dict[str, Any]:
        iso = self.resolve_country(iso3)
        country = self._fetchone("SELECT * FROM countries WHERE iso3 = ?", (iso,))
        context = self._fetchone("SELECT * FROM context_country WHERE iso3 = ?", (iso,))
        total_lags = self._fetchall(
            """
            SELECT l.*, p.display_name, p.therapeutic_area
            FROM lags l JOIN products p ON p.product_id = l.product_id
            WHERE l.iso3 = ? AND l.segment = 'Total'
            ORDER BY l.modality, l.product_id
            """,
            (iso,),
        )
        m3_rows = self._fetchall(
            "SELECT product_id, date, date_precision, status, regulatory_pathway, confidence FROM milestones WHERE iso3 = ? AND milestone_code = 'M3'",
            (iso,),
        )
        m3_map = {r["product_id"]: r for r in m3_rows}
        prices = {r["product_id"]: r for r in self._fetchall("SELECT * FROM lag_prices WHERE iso3 = ?", (iso,))}

        bio_reg_lags = self._fetchall(
            """
            SELECT l.*, p.display_name, p.therapeutic_area
            FROM lags l JOIN products p ON p.product_id = l.product_id
            WHERE l.iso3 = ? AND l.modality = 'biologic' AND l.segment = 'approval_to_registration'
            ORDER BY l.product_id
            """,
            (iso,),
        )
        vax_summary, vax_w = _summarize_lags([r for r in total_lags if r["modality"] == "vaccine" and r["role"] == "first_introduction"])
        med_lags, scope_w = _headline_scope([r for r in total_lags if r["modality"] == "medicine"])
        med_summary, med_w = _summarize_lags(med_lags)
        dx_summary, dx_w = _summarize_lags([r for r in total_lags if r["modality"] == "diagnostic"])
        bio_summary, bio_w = _summarize_lags(bio_reg_lags)
        withheld = [_withhold_country_median(x, w) for x, w in
                    ((vax_summary, vax_w), (med_summary, med_w), (dx_summary, dx_w), (bio_summary, bio_w))]
        warnings = (
            [f"[vaccine] {w}" for w in vax_w]
            + [f"[medicine] {w}" for w in scope_w + med_w]
            + [f"[diagnostic] {w}" for w in dx_w]
            + [f"[biologic] {w}" for w in bio_w]
        )
        if any(withheld):
            warnings.insert(0, COUNTRY_MEDIAN_NOTE)

        products_view = []
        for r in total_lags:
            pid = r["product_id"]
            pr = prices.get(pid, {})
            products_view.append({
                "product_id": pid,
                "display_name": r["display_name"],
                "modality": r["modality"],
                "therapeutic_area": r["therapeutic_area"],
                "role": r["role"],
                "m6_scope": r["m6_scope"],
                "m3": m3_map.get(pid, {}),
                "total_lag_months": [r["lag_low_months"], r["lag_high_months"]],
                "total_lag_status": r["status"],
                "total_lag_bound": r["bound"],
                "total_lag_label": lag_words(r)["label"],
                "total_lag_reading": lag_sentence(r),
                "first_delivery_price_low": pr.get("first_delivery_price_low"),
                "first_delivery_currency": pr.get("first_delivery_currency", ""),
                "latest_price_low": pr.get("latest_price_low"),
                "latest_currency": pr.get("latest_currency", ""),
            })

        return self._envelope(
            {"tool": "get_country_dossier", "iso3": iso},
            {
                "country": country,
                "investment_context": context,
                "vaccine_first_intro_summary": vax_summary,
                "medicine_total_lag_summary": med_summary,
                "diagnostic_total_lag_summary": dx_summary,
                "biologic_registration_lag_summary": bio_summary,
                "products": products_view,
            },
            warnings=warnings,
            cite_context=f"country_dossier({iso})",
        )

    # ------------------------------------------------------------------
    # Tool 6: get_price_vs_lag
    # ------------------------------------------------------------------
    def get_price_vs_lag(
        self,
        product_id: str | None = None,
        iso3: str | None = None,
        modality: str | None = None,
    ) -> dict[str, Any]:
        check_filter("modality", modality)
        clauses: list[str] = []
        params: list[Any] = []
        if product_id:
            clauses.append("lp.product_id = ?")
            params.append(product_id)
        if iso3:
            clauses.append("lp.iso3 = ?")
            params.append(iso3.upper())
        if modality:
            clauses.append("lp.modality = ?")
            params.append(modality)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = self._fetchall(
            f"""
            SELECT lp.*, p.display_name, p.therapeutic_area,
                   ctx.country_name, ctx.world_bank_income_group, ctx.gavi_transition_phase
            FROM lag_prices lp
            JOIN products p ON p.product_id = lp.product_id
            LEFT JOIN context_country ctx ON ctx.iso3 = lp.iso3
            {where}
            ORDER BY lp.modality, lp.product_id, lp.iso3
            """,
            tuple(params),
        )
        annual_clauses, annual_params = [], []
        if product_id:
            annual_clauses.append("product_id = ?")
            annual_params.append(product_id)
        if modality:
            annual_clauses.append("modality = ?")
            annual_params.append(modality)
        if iso3:
            annual_clauses.append("(iso3 = ? OR iso3 = '')")
            annual_params.append(iso3.upper())
        awhere = ("WHERE " + " AND ".join(annual_clauses)) if annual_clauses else ""
        annual = self._fetchall(
            f"SELECT * FROM prices_annual {awhere} ORDER BY product_id, scope, year",
            tuple(annual_params),
        )
        warnings = [
            "Prices are nominal in original published currency (USD or EUR; never FX-converted).",
            "Medicine prices reflect Global Fund PQR deliveries only (other funders may have supplied earlier); vaccine prices are UNICEF Gavi FCA awards (donated first doses carry no price).",
        ]
        return self._envelope(
            {"tool": "get_price_vs_lag", "product_id": product_id, "iso3": iso3, "modality": modality},
            {
                "priced_pairs": sum(1 for r in rows if r["first_delivery_price_low"] is not None),
                "total_pairs": len(rows),
                "pair_lag_prices": rows,
                "annual_price_series": annual,
            },
            warnings=warnings,
            cite_context=f"price_vs_lag(product={product_id}, iso3={iso3}, modality={modality})",
        )

    # ------------------------------------------------------------------
    # Tool 7: trace_provenance
    # ------------------------------------------------------------------
    def get_pair(self, product: str, country: str) -> dict[str, Any]:
        """One product in one country: the headline lag with its label, reason and rollout type, and every dated step."""
        pid = self.resolve_product(product)
        iso = self.resolve_country(country)
        p = self._fetchone("SELECT product_id, display_name, modality, therapeutic_area FROM products WHERE product_id = ?", (pid,))
        c = self._fetchone("SELECT iso3, name FROM countries WHERE iso3 = ?", (iso,))
        lags = self._fetchall("SELECT * FROM lags WHERE product_id = ? AND iso3 = ? ORDER BY segment", (pid, iso))
        if not lags:
            raise UnknownName(f"{p['display_name']} is not tracked in {c['name']}.")
        milestones = {
            m["milestone_code"]: m for m in self._fetchall(
                "SELECT * FROM v_milestone_provenance WHERE product_id = ? AND iso3 IN ('', ?) ORDER BY milestone_code",
                (pid, iso),
            )
        }
        caveats: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
        for cav in self._fetchall(
            "SELECT milestone_code, caveat, segments, reason FROM caveats WHERE product_id = ? AND iso3 IN ('', ?) "
            "ORDER BY milestone_code, caveat, segments",
            (pid, iso),
        ):
            caveats[cav["milestone_code"]].append({
                "caveat": cav["caveat"], "meaning": CAVEAT_WORDS.get(cav["caveat"], plain(cav["caveat"])),
                "segments": cav["segments"], "reason": cav["reason"],
            })
        steps = []
        for code in ("M1", "M2", "M3", "M4", "M5", "M6"):
            m = milestones.get(code)
            if m is None:
                steps.append({"milestone_code": code, "step": STEP_WORDS[code], "status": "no_record"})
                continue
            steps.append({
                "milestone_code": code,
                "step": STEP_WORDS[code],
                "status": m["status"],
                "date": m["date"] or None,
                "date_precision": m["date_precision"] or None,
                "precision_in_words": PRECISION_WORDS.get(m["date_precision"] or "", ""),
                "confidence": m["confidence"] or None,
                "rollout_type": SCOPE_WORDS.get(m["m6_scope"] or "", "") if code == "M6" else "",
                "caveats": caveats.get(code, []),
                "evidence": m["evidence"] or None,
                "source_id": m["source_id"] or None,
                "source_url": m.get("source_url") or None,
                "source_sha256": m.get("source_sha256") or None,
                "notes": m["notes"] or None,
            })
        by_segment = {r["segment"]: r for r in lags}
        segment = "approval_to_registration" if p["modality"] == "biologic" else "Total"
        head_row = by_segment.get(segment)
        words = lag_words(head_row)
        scope = (milestones.get("M6") or {}).get("m6_scope") or ""
        headline = {
            "segment": segment,
            "from_to": SEGMENT_WORDS.get(segment, plain(segment)),
            "figure": words["figure"],
            "label": words["label"],
            "kind": words["kind"],
            "reason": words["reason"],
            "reading": lag_sentence(head_row),
            "status": head_row["status"] if head_row else "no_record",
            "bound": (head_row or {}).get("bound") or "",
            "interval_months": [head_row["lag_low_months"], head_row["lag_high_months"]] if head_row else [None, None],
            "rollout_type": SCOPE_WORDS.get(scope, ""),
            "rollout_type_explained": scope_explained(scope, pid),
        }
        warnings = []
        if headline["kind"] in ("bounded", "excluded", "weak", "open"):
            warnings.append(f"The headline figure carries the label '{headline['label']}'. Do not quote it without the label and its reason.")
        if headline["kind"] == "none":
            warnings.append("There is no headline figure for this pair. A date that was not found is not evidence that the step did not happen.")
        if scope and scope != "national_programme":
            warnings.append(f"The rollout on record is a {SCOPE_WORDS.get(scope, plain(scope))}, not a national programme.")
        if segment != "Total":
            warnings.append("Biologics have no national-programme rollout figure in the Atlas; the headline runs from first approval to national registration.")
        return self._envelope(
            {"tool": "get_pair", "product_id": pid, "iso3": iso},
            {
                "product": p,
                "country": c,
                "headline": headline,
                "how_to_quote": HOW_TO_QUOTE,
                "steps": steps,
                "lags": [_labelled(r) | {"from_to": SEGMENT_WORDS.get(r["segment"], plain(r["segment"]))} for r in lags],
                "page": f"{CANONICAL_URL.rstrip('/')}/products/{pid}/{iso.lower()}/",
            },
            warnings=warnings,
            cite_context=f"pair({pid}/{iso})",
        )

    def trace_provenance(
        self,
        product_id: str,
        milestone_code: str,
        iso3: str = "",
    ) -> dict[str, Any]:
        code = milestone_code.upper()
        iso = "" if code in ("M1", "M2") else iso3.upper()
        row = self._fetchone(
            """
            SELECT * FROM v_milestone_provenance
            WHERE product_id = ? AND iso3 = ? AND milestone_code = ?
            """,
            (product_id, iso, code),
        )
        if row is None:
            raise KeyError(f"No milestone found for ({product_id!r}, {iso!r}, {code!r}).")
        caveats = self._fetchall(
            """
            SELECT caveat, segments, reason FROM caveats
            WHERE product_id = ? AND iso3 = ? AND milestone_code = ?
            """,
            (product_id, iso, code),
        )
        warnings = []
        if row["status"] == "found" and not row.get("source_sha256") and row.get("archive_status") != "archived_dir":
            warnings.append("Source has no file-level SHA-256 digest (directory or unarchived reference).")
        if caveats:
            warnings.append(f"This milestone carries {len(caveats)} formal caveat(s): {[c['caveat'] for c in caveats]}.")
        return self._envelope(
            {"tool": "trace_provenance", "product_id": product_id, "iso3": iso, "milestone_code": code},
            {
                "milestone": row,
                "caveats": caveats,
            },
            warnings=warnings,
            cite_context=f"provenance({product_id}/{iso or 'global'}/{code})",
        )

    # ------------------------------------------------------------------
    # Safe Read-Only SQL (for researchers & power-user agents)
    # ------------------------------------------------------------------
    def run_sql(self, sql: str, limit: int = 200) -> dict[str, Any]:
        cleaned = sql.strip().rstrip(";")
        if not re.match(r"^(?:SELECT|WITH)\b", cleaned, re.I):
            raise ValueError("Only read-only SELECT / WITH queries are permitted.")
        if re.search(r"\b(?:INSERT|UPDATE|DELETE|DROP|ALTER|ATTACH|PRAGMA|CREATE|REPLACE)\b", cleaned, re.I):
            raise ValueError("Write or administrative SQL keywords are not permitted.")
        rows: list[dict[str, Any]] = []
        truncated = False
        size = 0
        conn = self._connect()
        timer = threading.Timer(SQL_TIME_LIMIT_S, conn.interrupt)
        timer.start()
        try:
            conn.create_aggregate("median", 1, _SqlMedian)
            conn.create_function("round_even", 2, _sql_round_even, deterministic=True)
            if hasattr(conn, "setlimit"):  # Python 3.11 and later
                conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, SQL_MAX_VALUE_BYTES)
                conn.setlimit(sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, SQL_MAX_LIKE_PATTERN)
            for row in conn.execute(cleaned):
                if len(rows) >= limit:
                    truncated = True
                    break
                size += sum(len(v) for v in row if isinstance(v, (str, bytes)))
                if size > SQL_MAX_RESULT_BYTES:
                    raise ValueError(f"The result is larger than {SQL_MAX_RESULT_BYTES // 1_000_000} MB. Select fewer rows or columns.")
                rows.append(dict(row))
        except sqlite3.Error as exc:
            if str(exc) == "interrupted":
                raise ValueError(
                    f"The query was stopped after {SQL_TIME_LIMIT_S:g} seconds. Filter the rows or join fewer tables."
                ) from exc
            raise ValueError(f"SQL error: {exc}") from exc
        finally:
            timer.cancel()
            conn.close()
        warnings = _sql_warnings(cleaned) + ([f"Result set truncated to limit={limit} rows."] if truncated else [])
        return self._envelope(
            {"tool": "run_sql", "sql": cleaned, "limit": limit},
            {"row_count": len(rows), "truncated": truncated, "results": rows},
            warnings=warnings,
            cite_context="custom SQL query",
        )
