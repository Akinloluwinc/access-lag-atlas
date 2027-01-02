"""Unified deterministic build engine for Access Lag Atlas.

1. Works out each vaccine's rollout role from data/reference/m6_events.csv, then rebuilds
   data/milestones.csv from data/extracted/* + data/overrides/vaccines_milestones.csv.
2. Lays curated dates (reference/extra_*.csv) over the medicine, diagnostic and biologic
   tables, then recomputes vaccine and medicine lags and the lag columns of the price tables.
3. Compiles canonical multi-modality tables under data/unified/:
   - products.csv
   - countries.csv
   - sources.csv
   - milestones.csv
   - caveats.csv
   - lags.csv
   - lag_summary.csv
   - prices_annual.csv
   - lag_prices.csv
   - findings.csv
   - build_manifest.json
"""
from __future__ import annotations

import calendar
import collections
import datetime as dt
import hashlib
import html
import json
import pathlib
import re
import statistics
import sys
from typing import Any

from atlas import ARCHIVE_INCLUDED, BIO, DATA, DX, MED, REPO, SOURCES, UNIFIED, __version__
from atlas.registry import load_countries, load_products
from atlas.vaccines import MILESTONE_FIELDS, build_vaccine_milestones, read_csv, write_csv

DAYS_PER_MONTH = 365.25 / 12
CONFIDENCE_RANK = {"high": 3, "medium": 2, "low": 1, "": 0}

VACCINE_SEGMENTS = [
    ("A", "M1", "M2", "core"),
    ("B", "M2", "M3", "core"),
    ("C", "M2", "M4", "core"),
    ("D", "M4", "M5", "core"),
    ("E", "M5", "M6", "core"),
    ("Total", "M1", "M6", "core"),
    ("PQ_to_rollout", "M2", "M6", "supplementary"),
    ("reg_to_rollout", "M3", "M6", "supplementary"),
    ("to_first_doses", "M1", "M5", "supplementary"),
    ("PQ_to_first_doses", "M2", "M5", "supplementary"),
]

MEDICINE_SEGMENTS = [
    ("A", "M1", "M2", "core"),
    ("B", "M2", "M3", "core"),
    ("C", "M2", "M4", "core"),
    ("D", "M4", "M5", "core"),
    ("E", "M5", "M6", "core"),
    ("Total", "M1", "M6", "core"),
    ("approval_to_registration", "M1", "M3", "headline"),
    ("approval_to_delivery", "M1", "M5", "headline"),
    ("registration_to_delivery", "M3", "M5", "headline"),
]


def interval(date_str: str, precision: str) -> tuple[dt.date, dt.date]:
    parts = [int(p) for p in date_str.split("-")]
    if precision == "day":
        d = dt.date(*parts)
        return d, d
    if precision == "month":
        y, m = parts[:2]
        return dt.date(y, m, 1), dt.date(y, m, calendar.monthrange(y, m)[1])
    if precision == "year":
        return dt.date(parts[0], 1, 1), dt.date(parts[0], 12, 31)
    raise ValueError(f"Unknown precision {precision!r} for date {date_str!r}")


def months(days: int) -> float:
    return round(days / DAYS_PER_MONTH, 1)


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def load_manifest_hashes() -> dict[str, str]:
    manifest = SOURCES / "manifest.csv"
    if not manifest.exists():
        return {}
    out: dict[str, str] = {}
    for row in read_csv(manifest):
        if row.get("path") and row.get("sha256"):
            out[row["path"]] = row["sha256"]
    return out


def archived_as(copy: str, manifest_hashes: dict[str, str]) -> str:
    """Return `archived_file`, `archived_dir` or `missing` for an `archived_copy` path.

    Where the archive is not included, being listed in the manifest is enough.
    """
    full = REPO / copy
    listed = {} if ARCHIVE_INCLUDED else manifest_hashes
    if full.is_file() or copy in listed:
        return "archived_file"
    if full.is_dir() or any(path.startswith(copy.rstrip("/") + "/") for path in listed):
        return "archived_dir"
    return "missing"


def load_submitted_scopes() -> dict[tuple[str, str, str, str], dict[str, str]]:
    """Rollout scope or regulatory pathway given with a submitted date, by product, country, milestone and source."""
    path = DATA / "reference" / "submitted_scopes.csv"
    rows = read_csv(path) if path.exists() else []
    return {(r["product_id"], r["iso3"], r["milestone_code"], r["source_id"]): r for r in rows}


# A national TB programme rollout needs this many patients started in a year (DEC-2026-12-28-08).
# scripts/build_medicines.py dates the rollout by the same number.
TB_ROLLOUT_PATIENTS = 10


def classify_m6_scope(modality: str, row: dict[str, str]) -> str:
    if row["milestone_code"] != "M6" or row["status"] != "found":
        return ""
    pid, iso, sid = row["product_id"], row["iso3"], row["source_id"]
    if modality == "vaccine":
        if (pid, iso) in {("mosquirix", "GHA"), ("mosquirix", "KEN"), ("mosquirix", "MWI")}:
            return "ministry_pilot"
        return "national_programme"
    if modality in ("diagnostic", "biologic"):
        if sid.startswith("bra_conitec_"):
            return "policy_adoption"
        return "national_programme"
    # Medicine M6 scopes (explicit taxonomy per DEC-2026-12-22-03)
    if sid in {"med_web_romo_2022", "med_web_bmjgh_2025_west_africa"}:
        return "clinic_network_sample"
    if sid.startswith("med_who_tb_"):
        # DEC-2026-12-28-08: a year with at least 10 patients makes a rollout. Fewer, or a "yes" without a number, is an
        # early start.
        started = [int(n) for n in re.findall(r"\((\d+) started\)", row.get("evidence", ""))]
        if max(started, default=0) < TB_ROLLOUT_PATIENTS:
            return "ministry_pilot"
    if sid.startswith(("med_who_wmr", "bra_conitec_")) or (pid, iso) in {("as_inj", "COD"), ("pyras", "GHA"), ("sof", "RWA"), ("sof", "THA")}:
        return "policy_adoption"
    if (pid, iso) in {
        ("dtg50", "NGA"),
        ("dtg50", "UGA"),
        ("dtg50", "KEN"),
        ("dtg_ped", "ZWE"),
        ("cab_la", "RWA"),
        ("cab_la", "MOZ"),
        ("pyras", "BFA"),
        ("sof", "IDN"),
        ("sof", "KHM"),
    } or sid == "pmc11583826_rushwan_carbetocin":
        return "ministry_pilot"
    return "national_programme"


def classify_regulatory_pathway(modality: str, row: dict[str, str]) -> str:
    if row["milestone_code"] != "M3" or row["status"] != "found":
        return ""
    pid, iso, sid = row["product_id"], row["iso3"], row["source_id"]
    if sid.startswith(("med_who_crp", "who_wla_crp", "bio_who_wla_crp", "who_crp_ivd", "dx_who_crp_ivd")):
        return "who_crp"
    if (pid, iso) in {("mosquirix", "GHA"), ("r21", "GHA"), ("mosquirix", "MWI")}:
        return "special_or_emergency_auth"
    if (pid, iso, sid) in {("gardasil4", "NGA", "nmj_2015_nga_hpv"), ("sof", "PAK", "med_web_pmc5407611_pakistan_sof")}:
        return "secondary_unverified"
    return "national_standard"


def _overlay_slice_extras(slice_dir: pathlib.Path) -> None:
    """Lay reference/extra_milestones.csv, extra_sources.csv and extra_caveats.csv over a slice's generated tables."""
    replaced: set[tuple[str, str, str]] = set()
    ms_path = slice_dir / "milestones.csv"
    extra_ms = slice_dir / "reference" / "extra_milestones.csv"
    if ms_path.exists() and extra_ms.exists():
        rows = read_csv(ms_path)
        fields = list(rows[0]) if rows else MILESTONE_FIELDS
        idx_map = {(r["product_id"], r["iso3"], r["milestone_code"]): i for i, r in enumerate(rows)}
        for ext in read_csv(extra_ms):
            key = (ext["product_id"], ext["iso3"], ext["milestone_code"])
            replaced.add(key)
            clean_row = {f: ext.get(f, "") for f in fields}
            if key in idx_map:
                rows[idx_map[key]] = clean_row
            else:
                idx_map[key] = len(rows)
                rows.append(clean_row)
        write_csv(ms_path, fields, rows)

    src_path = slice_dir / "sources.csv"
    extra_src = slice_dir / "reference" / "extra_sources.csv"
    if src_path.exists() and extra_src.exists():
        srows = read_csv(src_path)
        known = {r["source_id"] for r in srows}
        new = [r for r in read_csv(extra_src) if r["source_id"] not in known]
        if new:
            write_csv(src_path, list(srows[0]), srows + new)

    # A caveat describes one date, so a replaced date loses the caveats of the date before it.
    cav_path = slice_dir / "milestone_caveats.csv"
    extra_cav = slice_dir / "reference" / "extra_caveats.csv"
    extras = read_csv(extra_cav) if extra_cav.exists() else []
    if cav_path.exists() and (extras or replaced):
        def cell(r: dict[str, str]) -> tuple[str, str, str]:
            return r["product_id"], r["iso3"], r["milestone_code"]

        listed = {(*cell(r), r["caveat"]) for r in extras}
        crows = read_csv(cav_path)
        cfields = list(crows[0]) if crows else ["product_id", "iso3", "milestone_code", "caveat", "segments", "reason"]
        kept = [r for r in crows if cell(r) not in replaced and (*cell(r), r["caveat"]) not in listed]
        write_csv(cav_path, cfields, kept + extras)


def rebuild_slices() -> None:
    """Rebuild every slice from its curated inputs: roles and dates first, then lags, findings and price joins."""
    scripts_dir = str(REPO / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import build_findings
    import build_m6
    import build_med_prices
    import build_vaccine_prices
    import compute_lags
    import compute_med_lags

    build_m6.build()
    write_csv(DATA / "milestones.csv", MILESTONE_FIELDS, build_vaccine_milestones())
    compute_lags.main()
    build_findings.main()
    build_vaccine_prices.join_lags()
    for slice_dir in (MED, DX, BIO):
        _overlay_slice_extras(slice_dir)
    compute_med_lags.main()
    build_med_prices.refresh_lags()
    build_med_prices.refresh_summary()


def compile_products() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for p in load_products():
        rows.append({
            "product_id": p["product_id"],
            "display_name": p["display_name"],
            "modality": p["modality"],
            "entity_granularity": p["entity_granularity"],
            "therapeutic_area": p["therapeutic_area"],
            "specification": p["specification"],
            "manufacturer": p.get("manufacturer", ""),
            "who_product_ids": ";".join(p.get("who_product_ids", [])),
            "nra_of_record": p.get("nra_of_record", ""),
            "approval_route": p.get("approval_route", ""),
            "definition": p.get("definition", ""),
        })
    fields = list(rows[0])
    write_csv(UNIFIED / "products.csv", fields, rows)
    return rows


def compile_countries() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for c in load_countries():
        reg = c["register"]
        rows.append({
            "iso3": c["iso3"],
            "name": c["name"],
            "in_vaccine_slice": "yes" if "vaccine" in c["active_modalities"] else "no",
            "in_medicine_slice": "yes" if "medicine" in c["active_modalities"] else "no",
            "in_diagnostic_slice": "yes" if "diagnostic" in c["active_modalities"] else "no",
            "in_biologic_slice": "yes" if "biologic" in c["active_modalities"] else "no",
            "regulator": c["regulator"],
            "register_url": reg["url"],
            "register_date_meaning": reg["date_meaning"],
            "register_lapsed_dropped": "yes" if reg["lapsed_dropped"] else "no",
            "who_name": c["who_name"],
            "global_fund_name": c["global_fund_name"],
            "unicef_name": c.get("unicef_name", ""),
            "register_notes": reg["notes"],
        })
    fields = list(rows[0])
    write_csv(UNIFIED / "countries.csv", fields, rows)
    return rows


def compile_sources() -> tuple[list[dict[str, str]], dict[str, dict[str, str]]]:
    manifest_hashes = load_manifest_hashes()
    rows: list[dict[str, str]] = []
    seen_idx: dict[str, int] = {}

    source_files = [
        ("vaccine", DATA / "sources.csv"),
        ("medicine", MED / "sources.csv"),
        ("diagnostic", DX / "sources.csv"),
        ("biologic", BIO / "sources.csv"),
    ]
    for origin, path in source_files:
        if not path.exists():
            continue
        for r in read_csv(path):
            sid = r["source_id"]
            archived = (r.get("archived_copy") or "").strip()
            if sid in seen_idx:
                prev = rows[seen_idx[sid]]
                if prev["archived_copy"] != archived:
                    raise SystemExit(f"Conflicting duplicate source_id across slices: {sid} ({prev['archived_copy']} vs {archived})")
                if prev["modality_origin"] != origin:
                    prev["modality_origin"] = "shared"
                continue
            status = "missing"
            digest = ""
            if archived and archived != "none yet":
                status = archived_as(archived, manifest_hashes)
                if status == "archived_file":
                    digest = manifest_hashes.get(archived) or sha256_file(REPO / archived)
            seen_idx[sid] = len(rows)
            rows.append({
                "source_id": sid,
                "modality_origin": origin,
                "publisher": r["publisher"],
                "title": r["title"],
                "url": r["url"],
                "retrieved_on": r["retrieved_on"],
                "access_method": r["access_method"],
                "archived_copy": archived,
                "archive_status": status,
                "sha256": digest,
            })

    fields = list(rows[0])
    write_csv(UNIFIED / "sources.csv", fields, rows)
    return rows, {r["source_id"]: r for r in rows}


def compile_milestones(sources_map: dict[str, dict[str, str]]) -> list[dict[str, str]]:
    vax_roles = {
        (r["product_id"], r["iso3"]): r["role"]
        for r in read_csv(DATA / "extracted" / "m6_roles.csv")
    }
    submitted = load_submitted_scopes()
    rows: list[dict[str, str]] = []

    slice_specs = [
        ("vaccine", DATA / "milestones.csv"),
        ("medicine", MED / "milestones.csv"),
        ("diagnostic", DX / "milestones.csv"),
        ("biologic", BIO / "milestones.csv"),
    ]
    for modality, path in slice_specs:
        if not path.exists():
            continue
        for r in read_csv(path):
            iso = r["iso3"]
            if not iso:
                role = ""
            elif modality == "vaccine":
                role = vax_roles.get((r["product_id"], iso), "")
            elif modality == "diagnostic":
                role = "diagnostic_country"
            elif modality == "biologic":
                role = "biologic_country"
            else:
                role = "medicine_country"
            src = sources_map.get(r["source_id"], {})
            given = submitted.get((r["product_id"], iso, r["milestone_code"], r["source_id"]), {})
            rows.append({
                "product_id": r["product_id"],
                "modality": modality,
                "iso3": iso,
                "milestone_code": r["milestone_code"],
                "date": r["date"],
                "date_precision": r["date_precision"],
                "status": r["status"],
                "source_id": r["source_id"],
                "evidence": r["evidence"],
                "confidence": r["confidence"],
                "role": role,
                "m6_scope": given.get("m6_scope") or classify_m6_scope(modality, r),
                "regulatory_pathway": given.get("regulatory_pathway") or classify_regulatory_pathway(modality, r),
                "source_sha256": src.get("sha256", ""),
                "notes": r["notes"],
            })

    fields = list(rows[0])
    write_csv(UNIFIED / "milestones.csv", fields, rows)
    return rows


def compile_caveats() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for modality, path in (
        ("vaccine", DATA / "reference" / "milestone_caveats.csv"),
        ("medicine", MED / "milestone_caveats.csv"),
        ("diagnostic", DX / "milestone_caveats.csv"),
        ("biologic", BIO / "milestone_caveats.csv"),
    ):
        if not path.exists():
            continue
        for r in read_csv(path):
            rows.append({
                "product_id": r["product_id"],
                "modality": modality,
                "iso3": r["iso3"],
                "milestone_code": r["milestone_code"],
                "caveat": r["caveat"],
                "segments": r.get("segments", ""),
                "reason": r["reason"],
            })
    fields = list(rows[0])
    write_csv(UNIFIED / "caveats.csv", fields, rows)
    return rows


def compile_lags(
    milestones: list[dict[str, str]],
    caveats_rows: list[dict[str, str]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    ms = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in milestones}
    cav: dict[tuple[str, str, str], list[tuple[str, set[str] | None, str]]] = collections.defaultdict(list)
    for r in caveats_rows:
        segs = {s.strip() for s in r["segments"].split(";") if s.strip()} or None
        cav[(r["product_id"], r["iso3"], r["milestone_code"])].append((r["caveat"], segs, r["reason"]))

    vax_roles = {
        (r["product_id"], r["iso3"]): r["role"]
        for r in read_csv(DATA / "extracted" / "m6_roles.csv")
    }
    who_through = {
        r["iso3"]: int(r["data_through"])
        for r in read_csv(DATA / "extracted" / "who_intro_pilot.csv")
        if r.get("data_through")
    }

    vax_products = [p["product_id"] for p in load_products("vaccine")]
    vax_countries = [c["iso3"] for c in load_countries("vaccine")]
    med_products = [p["product_id"] for p in load_products("medicine")]
    med_countries = [c["iso3"] for c in load_countries("medicine")]
    dx_products = [p["product_id"] for p in load_products("diagnostic")]
    dx_countries = [c["iso3"] for c in load_countries("diagnostic")]
    bio_products = [p["product_id"] for p in load_products("biologic")]
    bio_countries = [c["iso3"] for c in load_countries("biologic")]

    def lookup(pid: str, iso: str, code: str) -> dict[str, str] | None:
        return ms.get((pid, "" if code in ("M1", "M2") else iso, code))

    out: list[dict[str, Any]] = []

    def emit_slice(
        modality: str,
        pids: list[str],
        isos: list[str],
        segments: list[tuple[str, str, str, str]],
    ) -> None:
        for pid in pids:
            for iso in isos:
                if modality == "vaccine":
                    role = vax_roles.get((pid, iso), "unknown")
                elif modality == "diagnostic":
                    role = "diagnostic_country"
                elif modality == "biologic":
                    role = "biologic_country"
                else:
                    role = "medicine_country"
                m6_row = lookup(pid, iso, "M6")
                pair_m6_scope = m6_row["m6_scope"] if m6_row else ""
                for seg, a, b, kind in segments:
                    ra, rb = lookup(pid, iso, a), lookup(pid, iso, b)
                    row: dict[str, Any] = {
                        "product_id": pid,
                        "modality": modality,
                        "iso3": iso,
                        "role": role,
                        "m6_scope": pair_m6_scope if b == "M6" else "",
                        "segment": seg,
                        "kind": kind,
                        "from_code": a,
                        "to_code": b,
                        "from_date": ra["date"] if ra else "",
                        "from_precision": ra["date_precision"] if ra else "",
                        "to_date": rb["date"] if rb else "",
                        "to_precision": rb["date_precision"] if rb else "",
                        "lag_low_months": "",
                        "lag_high_months": "",
                        "status": "",
                        "bound": "",
                        "flags": "",
                        "min_confidence": "",
                        "caveats": "",
                    }
                    found_a = bool(ra and ra["status"] == "found" and ra["date"])
                    found_b = bool(rb and rb["status"] == "found" and rb["date"])
                    if modality == "vaccine" and role == "other_brand":
                        row["status"] = "excluded_other_brand"
                    elif found_a and found_b:
                        a0, a1 = interval(ra["date"], ra["date_precision"])
                        b0, b1 = interval(rb["date"], rb["date_precision"])
                        lo, hi = months((b0 - a1).days), months((b1 - a0).days)
                        flags: list[str] = []
                        if hi < 0:
                            flags.append("negative")
                        elif lo < 0:
                            flags.append("order_uncertain")
                        if modality == "vaccine":
                            if "year" in (ra["date_precision"], rb["date_precision"]):
                                flags.append("year_precision")
                        else:
                            if ra["date_precision"] != "day" or rb["date_precision"] != "day":
                                flags.append("coarse_precision")
                        conf = min(
                            (ra["confidence"], rb["confidence"]),
                            key=lambda c: CONFIDENCE_RANK.get(c, 0),
                        )
                        if modality == "vaccine" and conf == "low":
                            flags.append("low_confidence")
                        applies = {
                            code: [
                                c
                                for c in cav.get((pid, "" if code in ("M1", "M2") else iso, code), [])
                                if c[1] is None or seg in c[1]
                            ]
                            for code in (a, b)
                        }
                        kinds = {code: {c[0] for c in cs} for code, cs in applies.items()}
                        if "exclude" in kinds[a] | kinds[b]:
                            bound = "excluded"
                        elif "upper_bound" in kinds[a] and "upper_bound" in kinds[b]:
                            bound = "unknown_bound"
                        elif "upper_bound" in kinds[b]:
                            bound = "upper_bound"
                        elif "upper_bound" in kinds[a]:
                            bound = "lower_bound"
                        else:
                            bound = ""
                        row.update(
                            lag_low_months=lo,
                            lag_high_months=hi,
                            status="computed",
                            bound=bound,
                            flags=";".join(flags),
                            min_confidence=conf,
                            caveats=" ".join(f"{code}: {c[2]}" for code, cs in applies.items() for c in cs),
                        )
                    elif modality == "vaccine" and found_a and b == "M6" and role == "not_introduced":
                        end_yr = who_through.get(iso) or dt.date.today().year
                        end = dt.date(end_yr, 12, 31)
                        _, a1 = interval(ra["date"], ra["date_precision"])
                        row.update(
                            lag_low_months=months((end - a1).days),
                            status="open",
                            flags=f"not_introduced_through_{end_yr}",
                            min_confidence=ra["confidence"],
                        )
                    else:
                        missing = [c for c, f in ((a, found_a), (b, found_b)) if not f]
                        row["status"] = "missing_" + "_".join(missing)
                    out.append(row)

    emit_slice("vaccine", vax_products, vax_countries, VACCINE_SEGMENTS)
    emit_slice("medicine", med_products, med_countries, MEDICINE_SEGMENTS)
    if dx_products and dx_countries:
        emit_slice("diagnostic", dx_products, dx_countries, MEDICINE_SEGMENTS)
    if bio_products and bio_countries:
        emit_slice("biologic", bio_products, bio_countries, MEDICINE_SEGMENTS)

    fields = list(out[0])
    write_csv(UNIFIED / "lags.csv", fields, out)

    # Unified lag summary grouped by (modality, segment, role)
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = collections.defaultdict(list)
    for r in out:
        if r["status"] == "computed":
            groups[(r["modality"], r["segment"], r["role"])].append(r)

    seg_order = [s[0] for s in VACCINE_SEGMENTS] + [
        s[0] for s in MEDICINE_SEGMENTS if s[0] not in {x[0] for x in VACCINE_SEGMENTS}
    ]
    summary: list[dict[str, Any]] = []
    for (mod, seg, role), rows in sorted(
        groups.items(), key=lambda kv: (kv[0][0], seg_order.index(kv[0][1]), kv[0][2])
    ):
        clean = [r for r in rows if not r["bound"]]
        lows = [float(r["lag_low_months"]) for r in clean]
        highs = [float(r["lag_high_months"]) for r in clean]
        summary.append({
            "modality": mod,
            "segment": seg,
            "role": role,
            "computed_pairs": len(rows),
            "clean_pairs": len(clean),
            "median_low_months": round(statistics.median(lows), 1) if clean else "",
            "median_high_months": round(statistics.median(highs), 1) if clean else "",
            "shortest_low_months": min(lows) if clean else "",
            "longest_high_months": max(highs) if clean else "",
            "negative_clean": sum("negative" in r["flags"] for r in clean),
            "upper_bound_pairs": sum(r["bound"] == "upper_bound" for r in rows),
            "lower_bound_pairs": sum(r["bound"] == "lower_bound" for r in rows),
            "unknown_bound_pairs": sum(r["bound"] == "unknown_bound" for r in rows),
            "excluded_pairs": sum(r["bound"] == "excluded" for r in rows),
        })
    write_csv(UNIFIED / "lag_summary.csv", list(summary[0]), summary)
    return out, summary


def compile_prices(
    milestones: list[dict[str, str]] | None = None,
    lags: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    annual: list[dict[str, str]] = []
    # Vaccines: UNICEF Gavi annual prices
    for r in read_csv(DATA / "analysis" / "vaccine_price_by_year.csv"):
        annual.append({
            "product_id": r["product_id"],
            "modality": "vaccine",
            "scope": "gavi_global_award",
            "iso3": "",
            "year": r["year"],
            "presentation": r["presentation"],
            "unit": "dose",
            "currency": r["currency"],
            "price_low": r["price_low"],
            "price_high": r["price_high"],
            "median_price": r["price_low"] if r["price_low"] == r["price_high"] else "",
            "volume_weighted_price": "",
            "transactions": "",
            "flagged": "",
            "supplier_or_segment": f"{r['supplier']} ({r['market_segment']})" if r["market_segment"] else r["supplier"],
            "source": r["source"],
            "basis": r["basis"],
        })
    # Medicines: Global Fund worldwide reference by year
    for r in read_csv(MED / "prices" / "reference_by_year.csv"):
        annual.append({
            "product_id": r["product_id"],
            "modality": "medicine",
            "scope": "global_fund_worldwide",
            "iso3": "",
            "year": r["year"],
            "presentation": r["presentation"],
            "unit": r["unit"],
            "currency": "USD",
            "price_low": r["lowest_unit_price_usd"],
            "price_high": r["highest_unit_price_usd"],
            "median_price": r["median_unit_price_usd"],
            "volume_weighted_price": r["volume_weighted_unit_price_usd"],
            "transactions": r["transactions"],
            "flagged": r["flagged"],
            "supplier_or_segment": f"Global Fund worldwide ({r['countries']} countries)",
            "source": "med_gf_pqr_2026_12_12",
            "basis": "Global Fund PQR unit price by delivery year",
        })
    # Medicines: Global Fund per-country by year
    for r in read_csv(MED / "prices" / "by_year.csv"):
        annual.append({
            "product_id": r["product_id"],
            "modality": "medicine",
            "scope": "global_fund_country",
            "iso3": r["iso3"],
            "year": r["year"],
            "presentation": r["presentation"],
            "unit": r["unit"],
            "currency": "USD",
            "price_low": r["lowest_unit_price_usd"],
            "price_high": r["highest_unit_price_usd"],
            "median_price": r["median_unit_price_usd"],
            "volume_weighted_price": r["volume_weighted_unit_price_usd"],
            "transactions": r["transactions"],
            "flagged": r["flagged"],
            "supplier_or_segment": f"Global Fund country delivery (ratio to world median: {r['ratio_to_worldwide_median'] or 'n/a'})",
            "source": "med_gf_pqr_2026_12_12",
            "basis": "Global Fund PQR unit price by delivery year",
        })
    # Diagnostics: Global Fund worldwide & per-country annual prices
    dx_ref = DX / "prices" / "reference_by_year.csv"
    if dx_ref.exists():
        for r in read_csv(dx_ref):
            annual.append({
                "product_id": r["product_id"],
                "modality": "diagnostic",
                "scope": "global_fund_worldwide",
                "iso3": "",
                "year": r["year"],
                "presentation": r["presentation"],
                "unit": r["unit"],
                "currency": "USD",
                "price_low": r["lowest_unit_price_usd"],
                "price_high": r["highest_unit_price_usd"],
                "median_price": r["median_unit_price_usd"],
                "volume_weighted_price": r["volume_weighted_unit_price_usd"],
                "transactions": r["transactions"],
                "flagged": r["flagged"],
                "supplier_or_segment": f"Global Fund worldwide ({r['countries']} countries)",
                "source": "med_gf_pqr_2026_12_12",
                "basis": "Global Fund PQR diagnostic unit price by delivery year",
            })
    dx_by_yr = DX / "prices" / "by_year.csv"
    if dx_by_yr.exists():
        for r in read_csv(dx_by_yr):
            annual.append({
                "product_id": r["product_id"],
                "modality": "diagnostic",
                "scope": "global_fund_country",
                "iso3": r["iso3"],
                "year": r["year"],
                "presentation": r["presentation"],
                "unit": r["unit"],
                "currency": "USD",
                "price_low": r["lowest_unit_price_usd"],
                "price_high": r["highest_unit_price_usd"],
                "median_price": r["median_unit_price_usd"],
                "volume_weighted_price": r["volume_weighted_unit_price_usd"],
                "transactions": r["transactions"],
                "flagged": r["flagged"],
                "supplier_or_segment": f"Global Fund country delivery (ratio to world median: {r['ratio_to_worldwide_median'] or 'n/a'})",
                "source": "med_gf_pqr_2026_12_12",
                "basis": "Global Fund PQR diagnostic unit price by delivery year",
            })
    write_csv(UNIFIED / "prices_annual.csv", list(annual[0]), annual)

    # Unified pair-level lag_prices
    pair_prices: list[dict[str, str]] = []
    for r in read_csv(DATA / "analysis" / "pilot_lag_prices.csv"):
        pair_prices.append({
            "product_id": r["product_id"],
            "modality": "vaccine",
            "iso3": r["iso3"],
            "role": r["role"],
            "headline_lag_segment": "Total",
            "headline_lag_low_months": r["approval_to_introduction_months_low"],
            "headline_lag_high_months": r["approval_to_introduction_months_high"],
            "headline_lag_status": r["approval_to_introduction_status"],
            "headline_lag_bound": r["approval_to_introduction_bound"],
            "first_delivery_date": r["first_doses_date"],
            "first_delivery_currency": r["first_doses_currency"],
            "first_delivery_price_low": r["first_doses_price_low"],
            "first_delivery_price_high": r["first_doses_price_high"],
            "unit": "dose",
            "latest_year": r["latest_year"],
            "latest_currency": r["latest_currency"],
            "latest_price_low": r["latest_price_low"],
            "latest_price_high": r["latest_price_high"],
            "cost_per_person_first_usd": "",
            "cost_per_person_latest_usd": "",
            "cost_per_person_basis": "",
            "price_note": r["price_note"],
        })
    for r in read_csv(MED / "analysis" / "lag_prices.csv"):
        has_total = bool(r["approval_to_first_use_months_low"] != "")
        has_price = bool(r["unit_price_first_delivery_usd"] != "")
        has_latest = bool(r["latest_unit_price_usd"] != "")
        pair_prices.append({
            "product_id": r["product_id"],
            "modality": "medicine",
            "iso3": r["iso3"],
            "role": "medicine_country",
            "headline_lag_segment": "Total",
            "headline_lag_low_months": r["approval_to_first_use_months_low"],
            "headline_lag_high_months": r["approval_to_first_use_months_high"],
            "headline_lag_status": "computed" if has_total else "missing_M6",
            "headline_lag_bound": r["approval_to_first_use_bound"],
            "first_delivery_date": r["first_delivery_in_dataset"],
            "first_delivery_currency": "USD" if has_price else "",
            "first_delivery_price_low": r["unit_price_first_delivery_usd"],
            "first_delivery_price_high": r["unit_price_first_delivery_usd"],
            "unit": r["unit"],
            "latest_year": r["latest_year"],
            "latest_currency": "USD" if has_latest else "",
            "latest_price_low": r["latest_unit_price_usd"],
            "latest_price_high": r["latest_unit_price_usd"],
            "cost_per_person_first_usd": r["cost_per_person_first_delivery_usd"],
            "cost_per_person_latest_usd": r["cost_per_person_latest_usd"],
            "cost_per_person_basis": r["cost_per_person_basis"],
            "price_note": r["price_note"],
        })

    # Diagnostics & Biologics pair-level lag_prices (completing every product-country pair)
    ms_rows = milestones if milestones is not None else read_csv(UNIFIED / "milestones.csv")
    lag_rows = lags if lags is not None else read_csv(UNIFIED / "lags.csv")
    ms_lookup = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in ms_rows}
    lag_lookup = {(r["modality"], r["product_id"], r["iso3"], r["segment"]): r for r in lag_rows}

    dx_ctry_prices: dict[tuple[str, str], list[dict[str, str]]] = collections.defaultdict(list)
    if dx_by_yr.exists():
        for r in read_csv(dx_by_yr):
            dx_ctry_prices[(r["product_id"], r["iso3"])].append(r)
        for grp in dx_ctry_prices.values():
            grp.sort(key=lambda x: int(x["year"]))

    dx_default_units = {
        "xpert_mtb_rif": "cartridge",
        "xpert_mtb_ultra": "cartridge",
        "xpert_mtb_xdr": "cartridge",
        "oraquick_hiv_st": "test",
        "bioline_hiv_syphilis_duo": "test",
    }
    for p in load_products("diagnostic"):
        pid = p["product_id"]
        for c in load_countries("diagnostic"):
            iso = c["iso3"]
            tot = lag_lookup.get(("diagnostic", pid, iso, "Total"), {})
            m5 = ms_lookup.get((pid, iso, "M5"), {})
            first_del = m5.get("date", "") if m5.get("status") == "found" else ""
            c_series = dx_ctry_prices.get((pid, iso), [])
            first_row = next((x for x in c_series if first_del and x["year"] == first_del[:4]), c_series[0] if c_series else None)
            latest_row = c_series[-1] if c_series else None
            unit = (first_row or latest_row or {}).get("unit") or dx_default_units.get(pid, "test")
            pair_prices.append({
                "product_id": pid,
                "modality": "diagnostic",
                "iso3": iso,
                "role": "diagnostic_country",
                "headline_lag_segment": "Total",
                "headline_lag_low_months": str(tot.get("lag_low_months", "")),
                "headline_lag_high_months": str(tot.get("lag_high_months", "")),
                "headline_lag_status": str(tot.get("status", "missing_M6")),
                "headline_lag_bound": str(tot.get("bound", "")),
                "first_delivery_date": first_del,
                "first_delivery_currency": "USD" if first_row else "",
                "first_delivery_price_low": first_row["median_unit_price_usd"] if first_row else "",
                "first_delivery_price_high": first_row["median_unit_price_usd"] if first_row else "",
                "unit": unit,
                "latest_year": latest_row["year"] if latest_row else "",
                "latest_currency": "USD" if latest_row else "",
                "latest_price_low": latest_row["median_unit_price_usd"] if latest_row else "",
                "latest_price_high": latest_row["median_unit_price_usd"] if latest_row else "",
                "cost_per_person_first_usd": "",
                "cost_per_person_latest_usd": "",
                "cost_per_person_basis": "",
                "price_note": (
                    "Global Fund PQR diagnostic delivery-year median USD unit price"
                    if first_row
                    else "No delivered Global Fund PQR diagnostic transaction recorded for this country"
                ),
            })

    for p in load_products("biologic"):
        pid = p["product_id"]
        for c in load_countries("biologic"):
            iso = c["iso3"]
            reg = lag_lookup.get(("biologic", pid, iso, "approval_to_registration"), {})
            pair_prices.append({
                "product_id": pid,
                "modality": "biologic",
                "iso3": iso,
                "role": "biologic_country",
                "headline_lag_segment": "approval_to_registration",
                "headline_lag_low_months": str(reg.get("lag_low_months", "")),
                "headline_lag_high_months": str(reg.get("lag_high_months", "")),
                "headline_lag_status": str(reg.get("status", "missing_M3")),
                "headline_lag_bound": str(reg.get("bound", "")),
                "first_delivery_date": "",
                "first_delivery_currency": "",
                "first_delivery_price_low": "",
                "first_delivery_price_high": "",
                "unit": "vial_or_pen",
                "latest_year": "",
                "latest_currency": "",
                "latest_price_low": "",
                "latest_price_high": "",
                "cost_per_person_first_usd": "",
                "cost_per_person_latest_usd": "",
                "cost_per_person_basis": "",
                "price_note": "No global pooled donor procurement feed (Global Fund/Gavi) covers oncology/diabetes biologics",
            })

    write_csv(UNIFIED / "lag_prices.csv", list(pair_prices[0]), pair_prices)
    return annual, pair_prices


def survival_median(events: list[float], censored: list[float]) -> float | None:
    """Kaplan-Meier median: the first time at which at least half are estimated to have introduced."""
    at_risk = len(events) + len(censored)
    surviving = 1.0
    ended: dict[float, list[int]] = collections.defaultdict(lambda: [0, 0])
    for t in events:
        ended[t][0] += 1
    for t in censored:
        ended[t][1] += 1
    for t in sorted(ended):
        introduced, waiting = ended[t]
        surviving *= 1 - introduced / at_risk
        if surviving <= 0.5 + 1e-9:
            return round(t, 1)
        at_risk -= introduced + waiting
    return None


def waiting_inclusive_findings(lags: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Median vaccine wait counting countries still waiting (DEC-2026-12-25-01).

    The unit is one country and one vaccine type. A first introduction ends the wait. Where no brand
    of the type is in use, the wait is censored at its longest open lag, i.e. from the earliest-approved
    tracked brand. Introductions with a lower-bound lag (R21) are censored at that bound.
    """
    types = {p["product_id"]: p["therapeutic_area"] for p in load_products("vaccine")}
    totals = [r for r in lags if r["modality"] == "vaccine" and r["segment"] == "Total"]
    first = [r for r in totals if r["role"] == "first_introduction" and r["status"] == "computed"]
    waits: dict[tuple[str, str], float] = {}
    for r in totals:
        if r["status"] == "open":
            key = (types[r["product_id"]], r["iso3"])
            waits[key] = max(waits.get(key, 0.0), float(r["lag_low_months"]))

    out = []
    for group, left_out in (("all vaccine types", ""), ("all vaccine types except meningococcal A", "Meningococcal A")):
        intro = [r for r in first if types[r["product_id"]] != left_out]
        clean = [r for r in intro if not r["bound"]]
        bounded = [float(r["lag_low_months"]) for r in intro if r["bound"] == "lower_bound"]
        open_waits = [w for (area, _), w in waits.items() if area != left_out]
        medians = [
            survival_median([float(r[end]) for r in clean], open_waits + bounded)
            for end in ("lag_low_months", "lag_high_months")
        ]
        # A wait can end between the two dates of a lag, so the later dates can give the smaller median.
        lo, hi = medians if None in medians else sorted(medians)
        out.append({
            "figure": "total_M1_to_M6_counting_waiting",
            "group": group,
            "pairs": str(len(clean)),
            "median_low_months": "" if lo is None else str(lo),
            "median_high_months": "" if hi is None else str(hi),
            "bounded_or_excluded": str(len(bounded)),
            "waiting": str(len(open_waits)),
            "note": "Kaplan-Meier estimate; one wait per country and vaccine type; assumes every country listed intends to introduce the vaccine, except a malaria vaccine in countries that WHO has certified malaria-free",
        })
    return out


def compile_findings(lags: list[dict[str, Any]]) -> list[dict[str, str]]:
    fields = [
        "modality",
        "figure",
        "group",
        "pairs",
        "median_low_months",
        "median_high_months",
        "shortest_months",
        "longest_months",
        "median_share_low",
        "median_share_high",
        "smallest_share",
        "largest_share",
        "bounded_or_excluded",
        "waiting",
        "which",
        "note",
    ]
    out: list[dict[str, str]] = []

    # 1. Include all vaccine findings verbatim from data/analysis/findings.csv
    for r in read_csv(DATA / "analysis" / "findings.csv"):
        row = {f: r.get(f, "") for f in fields}
        row["modality"] = "vaccine"
        row["bounded_or_excluded"] = ""
        out.append(row)
    for r in waiting_inclusive_findings(lags):
        out.append({**{f: "" for f in fields}, "modality": "vaccine", **r})

    # 2. Compute structured headline findings for medicines (clean unbounded medians + bounded counts)
    med_lags = [r for r in lags if r["modality"] == "medicine"]
    med_names = {p["product_id"]: p["display_name"] for p in load_products("medicine")}
    med_areas = {p["product_id"]: p["therapeutic_area"] for p in load_products("medicine")}
    country_names = {c["iso3"]: c["name"] for c in load_countries("medicine")}

    def add_med(figure: str, group: str, subset: list[dict[str, Any]], note: str = "") -> None:
        computed = [r for r in subset if r["status"] == "computed"]
        clean = [r for r in computed if not r["bound"]]
        bounded_n = len(computed) - len(clean)
        if not group.startswith("m6_scope") and any(r["m6_scope"] not in ("", "national_programme") for r in clean):
            note = "; ".join(filter(None, [note, "includes pilots or policy years, so it is not the headline (DEC-2026-12-25-01)"]))
        row = {f: "" for f in fields}
        row.update(
            modality="medicine",
            figure=figure,
            group=group,
            pairs=str(len(clean)),
            bounded_or_excluded=str(bounded_n),
            note=note,
        )
        if clean:
            lows = [float(r["lag_low_months"]) for r in clean]
            highs = [float(r["lag_high_months"]) for r in clean]
            row.update(
                median_low_months=str(round(statistics.median(lows), 1)),
                median_high_months=str(round(statistics.median(highs), 1)),
                shortest_months=str(min(lows)),
                longest_months=str(max(highs)),
                which="; ".join(f"{r['product_id']} {r['iso3']}" for r in clean),
            )
        out.append(row)

    for seg, label in (
        ("Total", "total_M1_to_M6"),
        ("approval_to_registration", "approval_to_registration_M1_to_M3"),
        ("approval_to_delivery", "approval_to_delivery_M1_to_M5"),
        ("A", "A_M1_to_M2"),
    ):
        seg_rows = [r for r in med_lags if r["segment"] == seg]
        add_med(label, f"all medicines ({len(country_names)} countries)", seg_rows, "Clean unbounded lags only; bounded pairs counted separately")

    total_med = [r for r in med_lags if r["segment"] == "Total"]
    for area in sorted({p["therapeutic_area"] for p in load_products("medicine")}):
        add_med(
            "total_M1_to_M6",
            f"area: {area}",
            [r for r in total_med if med_areas.get(r["product_id"]) == area],
            "Clean unbounded lags only",
        )
    for scope in ("national_programme", "ministry_pilot", "policy_adoption", "clinic_network_sample"):
        add_med(
            "total_M1_to_M6",
            f"m6_scope: {scope}",
            [r for r in total_med if r["m6_scope"] == scope],
            "Grouped by explicit M6 scope (DEC-2026-12-22-03)",
        )
    for pid, name in med_names.items():
        add_med("total_M1_to_M6", f"product: {name}", [r for r in total_med if r["product_id"] == pid])
    for iso, name in country_names.items():
        add_med("total_M1_to_M6", f"country: {name}", [r for r in total_med if r["iso3"] == iso])

    # 3. Structured headline findings for diagnostics & biologics
    for mod, plural in (("diagnostic", "diagnostics"), ("biologic", "biologics")):
        mod_lags = [r for r in lags if r["modality"] == mod]
        if not mod_lags:
            continue
        mod_ctrys = load_countries(mod)
        mod_prods = {p["product_id"]: p["display_name"] for p in load_products(mod)}

        def add_mod(figure: str, group: str, subset: list[dict[str, Any]], note: str = "") -> None:
            computed = [r for r in subset if r["status"] == "computed"]
            clean = [r for r in computed if not r["bound"]]
            bounded_n = len(computed) - len(clean)
            row = {f: "" for f in fields}
            row.update(
                modality=mod, figure=figure, group=group,
                pairs=str(len(clean)), bounded_or_excluded=str(bounded_n), note=note,
            )
            if clean:
                lows = [float(r["lag_low_months"]) for r in clean]
                highs = [float(r["lag_high_months"]) for r in clean]
                row.update(
                    median_low_months=str(round(statistics.median(lows), 1)),
                    median_high_months=str(round(statistics.median(highs), 1)),
                    shortest_months=str(min(lows)),
                    longest_months=str(max(highs)),
                    which="; ".join(f"{r['product_id']} {r['iso3']}" for r in clean),
                )
            out.append(row)

        for seg, label in (
            ("Total", "total_M1_to_M6"),
            ("approval_to_registration", "approval_to_registration_M1_to_M3"),
            ("approval_to_delivery", "approval_to_delivery_M1_to_M5"),
            ("A", "A_M1_to_M2"),
        ):
            sub = [r for r in mod_lags if r["segment"] == seg]
            note = "Clean unbounded lags only; bounded pairs counted separately"
            if seg == "Total":
                # DEC-2026-12-28-04 (biologics) & DEC-2026-12-28-05 (diagnostics): Total headline counts national_programme only
                adr = "DEC-2026-12-28-04" if mod == "biologic" else "DEC-2026-12-28-05"
                sub = [r for r in sub if (r["m6_scope"] or "national_programme") == "national_programme"]
                note = f"Clean unbounded national_programme lags only; pilots and policy_adoption reported separately ({adr})"
            add_mod(label, f"all {plural} ({len(mod_ctrys)} countries)", sub, note)
        mod_total = [r for r in mod_lags if r["segment"] == "Total"]
        scope_adr = "DEC-2026-12-28-04" if mod == "biologic" else "DEC-2026-12-28-05"
        for scope in ("national_programme", "policy_adoption", "ministry_pilot"):
            add_mod(
                "total_M1_to_M6",
                f"m6_scope: {scope}",
                [r for r in mod_total if r["m6_scope"] == scope],
                f"Grouped by explicit M6 scope ({scope_adr})",
            )
        for pid, name in mod_prods.items():
            seg_focus = "approval_to_registration" if mod == "biologic" else "Total"
            fig_focus = "approval_to_registration_M1_to_M3" if mod == "biologic" else "total_M1_to_M6"
            add_mod(fig_focus, f"product: {name}", [r for r in mod_lags if r["product_id"] == pid and r["segment"] == seg_focus])

    write_csv(UNIFIED / "findings.csv", fields, out)
    return out


def compile_context() -> list[dict[str, str]]:
    """Build strictly separated country investment context table from archived World Bank & Gavi snapshots."""
    ctx_root = SOURCES / "context"
    snaps = sorted(p for p in ctx_root.iterdir() if p.is_dir()) if ctx_root.exists() else []
    if not snaps:
        # Without the archived snapshots the table cannot be rebuilt, so the committed one stays as it is.
        committed = UNIFIED / "context_country.csv"
        return read_csv(committed) if committed.exists() else []
    snap = snaps[-1]
    rel = snap.relative_to(REPO).as_posix()

    wb_c = {r["id"]: r for r in json.loads((snap / "wb_countries.json").read_text(encoding="utf-8"))[1]}
    wb_pop = {r["countryiso3code"]: r for r in json.loads((snap / "wb_population.json").read_text(encoding="utf-8"))[1]}
    wb_gni = {r["countryiso3code"]: r for r in json.loads((snap / "wb_gni_pc.json").read_text(encoding="utf-8"))[1]}
    wb_u14 = {r["countryiso3code"]: r for r in json.loads((snap / "wb_birth_cohort_u5.json").read_text(encoding="utf-8"))[1]}

    # Parse Gavi co-financing transition phases directly from the archived HTML
    raw_gavi = (snap / "gavi_eligibility_2026.html").read_text(encoding="utf-8", errors="replace")
    txt_gavi = re.sub(
        r"\s+",
        " ",
        html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw_gavi))),
    )
    m_init = re.search(r"Initial self-financing(.*?)Preparatory transition phase", txt_gavi)
    m_prep = re.search(r"Preparatory transition phase(.*?)Accelerated transition phase", txt_gavi)
    m_accel = re.search(r"Accelerated transition phase(.*?)ELIGIBILITY SINCE", txt_gavi)
    sec_init = m_init.group(1) if m_init else ""
    sec_prep = m_prep.group(1) if m_prep else ""
    sec_accel = m_accel.group(1) if m_accel else ""

    gavi_names = {
        "NGA": "Nigeria",
        "GHA": "Ghana",
        "RWA": "Rwanda",
        "ZWE": "Zimbabwe",
        "TZA": "UR Tanzania",
        "UGA": "Uganda",
        "COD": "Democratic Republic of the Congo",
        "BFA": "Burkina Faso",
        "ZMB": "Zambia",
        "MOZ": "Mozambique",
        "KEN": "Kenya",
        "ETH": "Ethiopia",
        "SEN": "Senegal",
        "ZAF": "South Africa",
        "MWI": "Malawi",
        "CIV": "Côte d'Ivoire",
        "CMR": "Cameroon",
        "BWA": "Botswana",
        "NAM": "Namibia",
        "SWZ": "Eswatini",
        "IND": "India",
        "IDN": "Indonesia",
        "PHL": "Philippines",
        "BGD": "Bangladesh",
        "PAK": "Pakistan",
        "VNM": "Viet Nam",
        "BRA": "Brazil",
        "PER": "Peru",
        "COL": "Colombia",
        "MEX": "Mexico",
        "ARG": "Argentina",
        "EGY": "Egypt",
        "MAR": "Morocco",
        "THA": "Thailand",
        "NPL": "Nepal",
        "KHM": "Cambodia",
        "LKA": "Sri Lanka",
        "AGO": "Angola",
        "BEN": "Benin",
        "MLI": "Mali",
        "NER": "Niger",
        "SLE": "Sierra Leone",
    }
    who_regions = {
        "IND": "SEARO",
        "IDN": "SEARO",
        "BGD": "SEARO",
        "PHL": "WPRO",
        "VNM": "WPRO",
        "PAK": "EMRO",
        "BRA": "PAHO",
        "PER": "PAHO",
        "COL": "PAHO",
        "MEX": "PAHO",
        "ARG": "PAHO",
        "EGY": "EMRO",
        "MAR": "EMRO",
        "THA": "SEARO",
        "NPL": "SEARO",
        "KHM": "WPRO",
        "LKA": "SEARO",
    }

    gf_counts = collections.Counter(
        r["iso3"]
        for r in read_csv(MED / "prices" / "transactions.csv")
        if r.get("iso3") and r.get("actual_delivery_date")
    )

    rows: list[dict[str, str]] = []
    for c in load_countries():
        iso = c["iso3"]
        gname = gavi_names[iso]
        if gname in sec_init:
            phase, elig = "initial_self_financing", "yes"
        elif gname in sec_prep:
            phase, elig = "preparatory_transition", "yes"
        elif gname in sec_accel:
            phase, elig = "accelerated_transition", "yes"
        else:
            phase, elig = "not_eligible", "no"

        pop_val = wb_pop[iso]["value"]
        u14_val = wb_u14[iso]["value"]
        gni_val = wb_gni[iso]["value"]
        rows.append({
            "iso3": iso,
            "country_name": c["name"],
            "world_bank_income_group": wb_c[iso]["incomeLevel"]["value"],
            "gni_per_capita_usd": str(int(round(gni_val))) if gni_val is not None else "",
            "gni_year": str(wb_gni[iso]["date"]),
            "population_total": str(int(round(pop_val))) if pop_val is not None else "",
            "population_0_14": str(int(round(u14_val))) if u14_val is not None else "",
            "population_year": str(wb_pop[iso]["date"]),
            "gavi_eligible": elig,
            "gavi_transition_phase": phase,
            "global_fund_tracked_deliveries": str(gf_counts.get(iso, 0)),
            "who_region": who_regions.get(iso, "AFRO"),
            "context_sources": f"{rel}/wb_countries.json; {rel}/wb_population.json; {rel}/wb_gni_pc.json; {rel}/gavi_eligibility_2026.html",
        })
    write_csv(UNIFIED / "context_country.csv", list(rows[0]), rows)
    return rows


def write_build_manifest(counts: dict[str, int]) -> dict[str, Any]:
    files_meta: dict[str, dict[str, Any]] = {}
    for p in sorted(UNIFIED.glob("*.csv")):
        files_meta[p.name] = {
            "bytes": p.stat().st_size,
            "sha256": sha256_file(p),
        }
    manifest = {
        "atlas_engine_version": __version__,
        "schema_version": "1.0.0",
        "built_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "counts": counts,
        "files": files_meta,
    }
    (UNIFIED / "build_manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def run_build(rebuild_slice_files: bool = True) -> dict[str, Any]:
    UNIFIED.mkdir(parents=True, exist_ok=True)
    if rebuild_slice_files:
        rebuild_slices()

    products = compile_products()
    countries = compile_countries()
    sources, sources_map = compile_sources()
    milestones = compile_milestones(sources_map)
    caveats = compile_caveats()
    lags, lag_summary = compile_lags(milestones, caveats)
    prices_annual, lag_prices = compile_prices(milestones, lags)
    findings = compile_findings(lags)
    context = compile_context()

    counts = {
        "products": len(products),
        "countries": len(countries),
        "sources": len(sources),
        "milestones": len(milestones),
        "milestones_found": sum(r["status"] == "found" for r in milestones),
        "caveats": len(caveats),
        "lags": len(lags),
        "lag_summary": len(lag_summary),
        "prices_annual": len(prices_annual),
        "lag_prices": len(lag_prices),
        "findings": len(findings),
        "context_country": len(context),
    }
    manifest = write_build_manifest(counts)
    print(
        f"Built unified Access Lag Atlas in data/unified/: "
        f"{counts['products']} products, {counts['countries']} countries, "
        f"{counts['milestones']} milestones ({counts['milestones_found']} found), "
        f"{counts['lags']} lag rows, {counts['prices_annual']} annual prices, "
        f"{counts['findings']} findings."
    )
    return manifest
