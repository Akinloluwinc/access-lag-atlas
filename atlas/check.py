"""Comprehensive multi-modality quality-control gate (`python3 -m atlas check`).

Validates:
  1. JSON Schemas for registries, DECISIONS.jsonl, and all unified tables
  2. Grid completeness for vaccines (312), medicines (540), and unified (852)
  3. Field rules, ISO date precision, non-future calendar dates, non-empty evidence,
     explicit m6_scope (M6) and regulatory_pathway (M3)
  4. Source resolution, archived_copy existence, and SHA-256 verification against
     sources/manifest.csv
  5. Every quoted passage of every record: it must stand in an archived source that the
     record names (PDF when pdfplumber is installed)
  6. Caveat targets, vaccine roles/events, and delivery alignment (UNICEF & Global Fund)
  7. Chronological milestone order audit across both modalities
  8. Independent lag recalculation across vaccines (720), medicines (1,170),
     and unified (1,890) with 0.0-month drift tolerance
  9. Price sanity checks (positive values, low <= high, donation exclusions, flags)
 10. Pure-build vaccine parity against data/overrides/vaccines_milestones.csv

Writes:
  data/checks/medicines_qc.csv
  data/checks/atlas_qc.csv
  data/checks/atlas_qc_summary.json

Exit code 1 if any severity == "error", else 0.
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import pathlib
import re
from typing import Any

from atlas import BIO, CHECKS, DATA, DX, MED, REPO, SOURCES, UNIFIED
from atlas.build import (
    MEDICINE_SEGMENTS,
    VACCINE_SEGMENTS,
    archived_as,
    interval,
    load_manifest_hashes,
    months,
    sha256_file,
)
from atlas.evidence import holds, quoted_passages
from atlas.registry import load_countries, load_countries_doc, load_products, load_products_doc
from atlas.schema import load_schema, validate_instance, validate_rows
from atlas.vaccines import MILESTONE_FIELDS, build_vaccine_milestones, read_csv, write_csv

STATUSES = {"found", "not_found", "not_applicable"}
PRECISIONS = {"day": r"\d{4}-\d{2}-\d{2}", "month": r"\d{4}-\d{2}", "year": r"\d{4}"}
CONFIDENCES = {"high", "medium", "low"}
ORDER_PAIRS = [
    ("M1", "M2"),
    ("M2", "M3"),
    ("M2", "M4"),
    ("M2", "M5"),
    ("M2", "M6"),
    ("M3", "M5"),
    ("M3", "M6"),
    ("M4", "M5"),
    ("M4", "M6"),
    ("M5", "M6"),
]
USED_ROLES = {"first_introduction", "switch", "addition"}


def check_quotes(rows: list[dict], sources: dict[str, dict], m3_findings: list[dict], add, root: pathlib.Path = REPO) -> collections.Counter:
    """Look up every quoted passage in the archived sources that its record names, and report each one that is in none.

    A record names a source by its id: in `source_id`, in the evidence, or in m3_public_findings.csv for the same
    product and country. Returns how many passages were found, not found, not readable here and not archived here.
    """
    passages, listed = [], collections.defaultdict(list)
    for r in m3_findings:
        listed[r["product_id"], r["iso3"], "M3"].append(r["source_id"])
        if r["check"] == "quote" and r["text"]:
            passages.append(([r["source_id"]], r["text"], "vaccine", r["product_id"], r["iso3"], "M3"))
    for r in rows:
        if r["status"] == "found":
            key = (r["product_id"], r["iso3"], r["milestone_code"])
            named = [r["source_id"], *re.findall(r"\w+", r["evidence"]), *listed[key]]
            passages += [(named, text, r["modality"], *key) for text in quoted_passages(r["evidence"])]

    tally: collections.Counter = collections.Counter()
    for named, text, modality, *key in sorted(passages):
        files = list(dict.fromkeys(sources[s]["archived_copy"] for s in named if s in sources))
        here = [root / f for f in files if (root / f).exists()]
        answers = set()
        for path in here:
            answers.add(holds(path, text))
            if True in answers:  # the other files need no reading: a large PDF takes a while
                break
        if True in answers:
            tally["found"] += 1
        elif len(here) < len(files):
            tally["absent"] += 1
        elif None in answers:
            tally["unread"] += 1
        else:
            tally["missing"] += 1
            add(modality, "quotes", "error", f"quoted passage is not in {' or '.join(files)}: {text[:160]!r}", *key)
    return tally


def _check_medicines(add_med) -> None:
    products = [r["product_id"] for r in read_csv(MED / "products.csv")]
    countries = [r["iso3"] for r in read_csv(MED / "countries.csv")]
    rows = read_csv(MED / "milestones.csv")
    sources = {r["source_id"]: r for r in read_csv(MED / "sources.csv")}
    caveats = read_csv(MED / "milestone_caveats.csv")
    bounded = {(r["product_id"], r["iso3"], r["milestone_code"]) for r in caveats}
    manifest_hashes = load_manifest_hashes()

    # 1. Grid
    seen = collections.Counter((r["product_id"], r["iso3"], r["milestone_code"]) for r in rows)
    expected = {(p, "", m) for p in products for m in ("M1", "M2")} | {
        (p, c, m) for p in products for c in countries for m in ("M3", "M4", "M5", "M6")
    }
    for key in sorted(expected - set(seen)):
        add_med("grid", "error", "row missing", *key)
    for key in sorted(set(seen) - expected):
        add_med("grid", "error", "unexpected row in medicines milestones", *key)
    for key, n in sorted(seen.items()):
        if n > 1:
            add_med("grid", "error", f"{n} duplicate rows", *key)
    ms = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in rows}

    # 2. Fields
    for r in rows:
        key = (r["product_id"], r["iso3"], r["milestone_code"])
        if r["status"] not in STATUSES:
            add_med("fields", "error", f"unknown status {r['status']!r}", *key)
        if r["status"] == "found":
            if r["confidence"] not in CONFIDENCES:
                add_med("fields", "error", f"found row has unknown confidence {r['confidence']!r}", *key)
            pat = PRECISIONS.get(r["date_precision"])
            if not pat or not re.fullmatch(pat, r["date"]):
                add_med("fields", "error", f"date {r['date']!r} mismatches precision {r['date_precision']!r}", *key)
            else:
                try:
                    first, _ = interval(r["date"], r["date_precision"])
                    if first > dt.date.today():
                        add_med("fields", "error", f"date {r['date']} is in the future", *key)
                except ValueError:
                    add_med("fields", "error", f"invalid calendar date {r['date']!r}", *key)
            if not r["evidence"].strip():
                add_med("fields", "error", "found date without evidence", *key)
        else:
            if r["confidence"] not in (CONFIDENCES | {""}):
                add_med("fields", "error", f"unknown confidence {r['confidence']!r}", *key)
            if r["date"] or r["date_precision"]:
                add_med("fields", "error", f"status {r['status']} should not carry date/precision", *key)
            if r["status"] == "not_found" and not r["notes"].strip():
                add_med("fields", "error", "not_found row without explanatory notes", *key)

    # 3. Sources
    no_copy: dict[str, list[str]] = collections.defaultdict(list)
    for r in rows:
        key = (r["product_id"], r["iso3"], r["milestone_code"])
        sid = r["source_id"].strip()
        if not sid:
            if r["status"] == "found":
                add_med("sources", "error", "found row missing source_id", *key)
            continue
        src = sources.get(sid)
        if src is None:
            add_med("sources", "error", f"source_id {sid!r} missing from medicines/sources.csv", *key)
        elif r["status"] == "found" and src["archived_copy"].strip() in ("", "none yet"):
            no_copy[sid].append("/".join(k for k in key if k))
    for sid, src in sources.items():
        copy = src["archived_copy"].strip()
        if copy and copy != "none yet" and archived_as(copy, manifest_hashes) == "missing":
            add_med("sources", "error", f"archived copy {copy} of {sid} missing from disk")
    for sid, keys in sorted(no_copy.items()):
        add_med("sources", "review", f"{sid} has no archived copy yet; carries {len(keys)} found date(s): " + ", ".join(keys))

    # 4. Caveats
    for r in caveats:
        key = (r["product_id"], r["iso3"], r["milestone_code"])
        if key not in ms or ms[key]["status"] != "found":
            add_med("caveats", "error", "caveat targets milestone without found date", *key)

    # 5. Chronological order
    for p in products:
        for c in countries:
            for a, b in ORDER_PAIRS:
                ka = (p, "" if a in ("M1", "M2") else c, a)
                kb = (p, "" if b in ("M1", "M2") else c, b)
                ra, rb = ms.get(ka), ms.get(kb)
                if not ra or not rb or ra["status"] != "found" or rb["status"] != "found":
                    continue
                a0, a1 = interval(ra["date"], ra["date_precision"])
                b0, b1 = interval(rb["date"], rb["date_precision"])
                marks = [f"{m} upper_bound" for m, k in ((a, ka), (b, kb)) if k in bounded]
                tail = f" ({'; '.join(marks)})" if marks else ""
                if b1 < a0:
                    add_med(
                        "order",
                        "review",
                        f"{b} {rb['date']} precedes {a} {ra['date']} by "
                        f"{months((a0 - b1).days)} to {months((a1 - b0).days)} months" + tail,
                        p,
                        c,
                        f"{a}>{b}",
                    )

    # 6. Global Fund order and delivery alignment
    gf_first = {
        (r["product_id"], r["iso3"]): r
        for r in read_csv(MED / "extracted" / "gf_first_dates.csv")
    }
    for (p, c), gf in gf_first.items():
        m4 = ms.get((p, c, "M4"))
        if m4 and m4["status"] == "found" and m4["source_id"].startswith("med_gf_pqr"):
            if m4["date"] != gf["first_purchase_order"]:
                add_med("deliveries", "error", f"M4 {m4['date']} disagrees with gf_first_dates.csv ({gf['first_purchase_order']})", p, c, "M4")
        m5 = ms.get((p, c, "M5"))
        if m5 and m5["status"] == "found" and m5["source_id"].startswith("med_gf_pqr"):
            if m5["date"] != gf["first_delivery"]:
                add_med("deliveries", "error", f"M5 {m5['date']} disagrees with gf_first_dates.csv ({gf['first_delivery']})", p, c, "M5")

    # 7. Independent medicine lag recalculation
    seg_map = {s[0]: (s[1], s[2]) for s in MEDICINE_SEGMENTS}
    med_lags = read_csv(MED / "analysis" / "lags.csv")
    wrong = 0
    for r in med_lags:
        a, b = seg_map[r["segment"]]
        ra = ms.get((r["product_id"], "" if a in ("M1", "M2") else r["iso3"], a))
        rb = ms.get((r["product_id"], "" if b in ("M1", "M2") else r["iso3"], b))
        fa = bool(ra and ra["status"] == "found")
        fb = bool(rb and rb["status"] == "found")
        want = ("", "")
        if fa and fb:
            a0, a1 = interval(ra["date"], ra["date_precision"])
            b0, b1 = interval(rb["date"], rb["date_precision"])
            want = (str(months((b0 - a1).days)), str(months((b1 - a0).days)))
        if (r["lag_low_months"], r["lag_high_months"]) != want:
            wrong += 1
            add_med(
                "lags",
                "error",
                f"medicines lags.csv has {r['lag_low_months']}..{r['lag_high_months']}, expected {want[0]}..{want[1]}",
                r["product_id"],
                r["iso3"],
                r["segment"],
            )
    add_med("lags", "note", f"{len(med_lags) - wrong} of {len(med_lags)} medicines lag rows match independent recalculation")


def _check_modern_slice(
    modality: str,
    slice_dir: pathlib.Path,
    all_sources: dict[str, dict[str, str]],
    add_fn,
) -> None:
    """Validate grid completeness, field rules, sources, caveats, and chronological order for diagnostics/biologics."""
    if not (slice_dir / "milestones.csv").exists():
        add_fn("grid", "error", f"{slice_dir.relative_to(REPO)}/milestones.csv is missing")
        return
    products = [p["product_id"] for p in load_products(modality)]
    countries = [c["iso3"] for c in load_countries(modality)]
    rows = read_csv(slice_dir / "milestones.csv")
    caveats = read_csv(slice_dir / "milestone_caveats.csv") if (slice_dir / "milestone_caveats.csv").exists() else []
    bounded = {(r["product_id"], r["iso3"], r["milestone_code"]) for r in caveats}

    seen = collections.Counter((r["product_id"], r["iso3"], r["milestone_code"]) for r in rows)
    expected = {(p, "", m) for p in products for m in ("M1", "M2")} | {
        (p, c, m) for p in products for c in countries for m in ("M3", "M4", "M5", "M6")
    }
    for key in sorted(expected - set(seen)):
        add_fn("grid", "error", "row missing", *key)
    for key in sorted(set(seen) - expected):
        add_fn("grid", "error", f"unexpected row in {modality} milestones", *key)
    for key, n in sorted(seen.items()):
        if n > 1:
            add_fn("grid", "error", f"{n} duplicate rows", *key)
    ms = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in rows}

    for r in rows:
        key = (r["product_id"], r["iso3"], r["milestone_code"])
        if r["status"] not in STATUSES:
            add_fn("fields", "error", f"unknown status {r['status']!r}", *key)
        if r["status"] == "found":
            if r["confidence"] not in CONFIDENCES:
                add_fn("fields", "error", f"found row has unknown confidence {r['confidence']!r}", *key)
            pat = PRECISIONS.get(r["date_precision"])
            if not pat or not re.fullmatch(pat, r["date"]):
                add_fn("fields", "error", f"date {r['date']!r} mismatches precision {r['date_precision']!r}", *key)
            else:
                try:
                    first, _ = interval(r["date"], r["date_precision"])
                    if first > dt.date.today():
                        add_fn("fields", "error", f"date {r['date']} is in the future", *key)
                except ValueError:
                    add_fn("fields", "error", f"invalid calendar date {r['date']!r}", *key)
            if not r["evidence"].strip():
                add_fn("fields", "error", "found date without evidence", *key)
        else:
            if r["confidence"] not in (CONFIDENCES | {""}):
                add_fn("fields", "error", f"unknown confidence {r['confidence']!r}", *key)
            if r["date"] or r["date_precision"]:
                add_fn("fields", "error", f"status {r['status']} should not carry date/precision", *key)
            if r["status"] == "not_found" and not r["notes"].strip():
                add_fn("fields", "error", "not_found row without explanatory notes", *key)

        sid = r["source_id"].strip()
        if not sid:
            if r["status"] == "found":
                add_fn("sources", "error", "found row missing source_id", *key)
        elif sid not in all_sources:
            add_fn("sources", "error", f"source_id {sid!r} missing from unified sources", *key)

    for r in caveats:
        key = (r["product_id"], r["iso3"], r["milestone_code"])
        if key not in ms or ms[key]["status"] != "found":
            add_fn("caveats", "error", "caveat targets milestone without found date", *key)

    for p in products:
        for c in countries:
            for a, b in ORDER_PAIRS:
                ka = (p, "" if a in ("M1", "M2") else c, a)
                kb = (p, "" if b in ("M1", "M2") else c, b)
                ra, rb = ms.get(ka), ms.get(kb)
                if not ra or not rb or ra["status"] != "found" or rb["status"] != "found":
                    continue
                a0, a1 = interval(ra["date"], ra["date_precision"])
                b0, b1 = interval(rb["date"], rb["date_precision"])
                marks = [f"{m} upper_bound" for m, k in ((a, ka), (b, kb)) if k in bounded]
                tail = f" ({'; '.join(marks)})" if marks else ""
                if b1 < a0:
                    add_fn(
                        "order",
                        "review",
                        f"{b} {rb['date']} precedes {a} {ra['date']} by "
                        f"{months((a0 - b1).days)} to {months((a1 - b0).days)} months" + tail,
                        p,
                        c,
                        f"{a}>{b}",
                    )
    add_fn("grid", "note", f"all {len(rows)} {modality} milestones validated against {len(products)}x{len(countries)} grid")


def run_check(strict_sha: bool = False) -> int:
    findings: list[dict[str, str]] = []
    med_findings: list[dict[str, str]] = []
    not_covered: list[str] = []

    def add(scope: str, check: str, severity: str, detail: str, pid: str = "", iso3: str = "", code: str = "") -> None:
        row = {
            "scope": scope,
            "check": check,
            "severity": severity,
            "product_id": pid,
            "iso3": iso3,
            "milestone_code": code,
            "detail": detail,
        }
        findings.append(row)
        if scope == "medicine":
            med_findings.append({k: row[k] for k in ("check", "severity", "product_id", "iso3", "milestone_code", "detail")})

    # --- 1. JSON Schema validation (registries, DECISIONS.jsonl, unified tables)
    for label, doc, schema_name in (
        ("registry/products.json", load_products_doc(), "registry_products"),
        ("registry/countries.json", load_countries_doc(), "registry_countries"),
    ):
        errs = validate_instance(doc, load_schema(schema_name))
        for e in errs:
            add("schema", "schema", "error", f"{label}: {e}")
        if not errs:
            add("schema", "schema", "note", f"{label} passed schema validation")

    dec_schema = load_schema("decision")
    dec_path = REPO / "DECISIONS.jsonl"
    if not dec_path.exists():
        add("schema", "schema", "error", "DECISIONS.jsonl is missing")
    else:
        dec_ids: set[str] = set()
        dec_errs = 0
        for idx, line in enumerate(dec_path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get("decision_id") in dec_ids:
                add("schema", "schema", "error", f"DECISIONS.jsonl line {idx}: duplicate decision_id {rec['decision_id']}")
                dec_errs += 1
            dec_ids.add(rec.get("decision_id", ""))
            for e in validate_instance(rec, dec_schema, f"line[{idx}]"):
                add("schema", "schema", "error", f"DECISIONS.jsonl: {e}")
                dec_errs += 1
        if dec_errs == 0:
            add("schema", "schema", "note", f"DECISIONS.jsonl ({len(dec_ids)} ADRs) passed schema validation")

    unified_schema_targets = [
        ("products.csv", "products"),
        ("countries.csv", "countries"),
        ("sources.csv", "sources"),
        ("milestones.csv", "milestones"),
        ("caveats.csv", "caveats"),
        ("lags.csv", "lags"),
        ("prices_annual.csv", "prices_annual"),
        ("lag_prices.csv", "lag_prices"),
        ("findings.csv", "findings"),
        ("context_country.csv", "context_country"),
    ]
    for csv_name, schema_name in unified_schema_targets:
        path = UNIFIED / csv_name
        if not path.exists():
            add("unified", "schema", "error", f"data/unified/{csv_name} missing (run `python3 -m atlas build`)")
            continue
        rows = read_csv(path)
        errs = validate_rows(rows, schema_name)
        for e in errs:
            add("unified", "schema", "error", f"data/unified/{csv_name}: {e}")
        if not errs:
            add("unified", "schema", "note", f"data/unified/{csv_name} ({len(rows)} rows) passed schema validation")

    # --- 2. Pure-build vaccine reproducibility check
    rebuilt_vax = build_vaccine_milestones()
    current_vax = read_csv(DATA / "milestones.csv")
    rebuilt_map = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in rebuilt_vax}
    current_map = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in current_vax}
    if set(rebuilt_map) != set(current_map):
        add("vaccine", "pure_build", "error", f"vaccine milestones key set differs from pure rebuild ({len(current_map)} vs {len(rebuilt_map)})")
    else:
        drift = 0
        for key, cur in current_map.items():
            reb = rebuilt_map[key]
            bad = [f for f in MILESTONE_FIELDS if cur[f] != reb[f]]
            if bad:
                drift += 1
                add("vaccine", "pure_build", "error", f"differs from pure rebuild in {', '.join(bad)}", *key)
        if drift == 0:
            add("vaccine", "pure_build", "note", f"all {len(current_map)} vaccine milestones match pure rebuild from data/overrides/vaccines_milestones.csv")

    # --- 3. Legacy vaccine pilot_qc checks (run inline so every vaccine check is surfaced)
    import sys

    scripts_dir = str(REPO / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import check_pilot

    check_pilot.main()
    for r in read_csv(CHECKS / "pilot_qc.csv"):
        add("vaccine", r["check"], r["severity"], r["detail"], r["product_id"], r["iso3"], r["milestone_code"])

    # --- 4. Medicines, Diagnostics, and Biologics slice QC checks
    _check_medicines(lambda chk, sev, det, p="", i="", c="": add("medicine", chk, sev, det, p, i, c))
    all_slice_sources: dict[str, dict[str, str]] = {}
    for sp in (DATA / "sources.csv", MED / "sources.csv", DX / "sources.csv", BIO / "sources.csv"):
        if sp.exists():
            for sr in read_csv(sp):
                all_slice_sources.setdefault(sr["source_id"], sr)
    _check_modern_slice("diagnostic", DX, all_slice_sources, lambda chk, sev, det, p="", i="", c="": add("diagnostic", chk, sev, det, p, i, c))
    _check_modern_slice("biologic", BIO, all_slice_sources, lambda chk, sev, det, p="", i="", c="": add("biologic", chk, sev, det, p, i, c))

    # --- 5. Unified cross-modality integrity, SHA-256 manifest, quotes, lags, prices
    if (UNIFIED / "milestones.csv").exists() and (UNIFIED / "lags.csv").exists():
        u_ms = read_csv(UNIFIED / "milestones.csv")
        u_src = {r["source_id"]: r for r in read_csv(UNIFIED / "sources.csv")}
        u_cav = read_csv(UNIFIED / "caveats.csv")
        u_lags = read_csv(UNIFIED / "lags.csv")

        # Grid parity across all active modality slices
        expected_total = len(current_vax) + len(read_csv(MED / "milestones.csv"))
        if (DX / "milestones.csv").exists():
            expected_total += len(read_csv(DX / "milestones.csv"))
        if (BIO / "milestones.csv").exists():
            expected_total += len(read_csv(BIO / "milestones.csv"))
        if len(u_ms) != expected_total:
            add("unified", "grid", "error", f"unified milestones count {len(u_ms)} does not equal sum of active slices ({expected_total})")

        # Mandatory m6_scope, regulatory_pathway, confidence, and source_id rules on unified rows
        for r in u_ms:
            if r["status"] == "found":
                if r["confidence"] not in CONFIDENCES:
                    add("unified", "fields", "error", f"found row missing valid confidence {r['confidence']!r}", r["product_id"], r["iso3"], r["milestone_code"])
                if not r["source_id"] or r["source_id"] not in u_src:
                    add("unified", "sources", "error", f"found row has missing/unknown source_id {r['source_id']!r}", r["product_id"], r["iso3"], r["milestone_code"])
                if r["milestone_code"] == "M6" and not r["m6_scope"]:
                    add("unified", "fields", "error", "found M6 missing m6_scope", r["product_id"], r["iso3"], "M6")
                if r["milestone_code"] == "M3" and not r["regulatory_pathway"]:
                    add("unified", "fields", "error", "found M3 missing regulatory_pathway", r["product_id"], r["iso3"], "M3")
            elif r["source_id"] and r["source_id"] not in u_src:
                add("unified", "sources", "error", f"unknown source_id {r['source_id']!r}", r["product_id"], r["iso3"], r["milestone_code"])

        # SHA-256 manifest verification on archived files referenced in sources.csv
        manifest_hashes = load_manifest_hashes()
        verified_sha, listed_sha, mismatch_sha = 0, 0, 0
        for sid, src in u_src.items():
            arch = src["archived_copy"]
            if src["archive_status"] == "archived_file":
                if not (REPO / arch).is_file():
                    if archived_as(arch, manifest_hashes) == "archived_file" and src["sha256"] == manifest_hashes[arch]:
                        listed_sha += 1
                    else:
                        mismatch_sha += 1
                        add("unified", "sha256", "error", f"{sid}: {arch} is not on disk, and its sha256 is not confirmed by sources/manifest.csv")
                    continue
                actual = sha256_file(REPO / arch)
                if src["sha256"] != actual:
                    mismatch_sha += 1
                    add("unified", "sha256", "error", f"{sid}: unified sources.csv sha256 does not match disk bytes for {arch}")
                elif arch in manifest_hashes and manifest_hashes[arch] != actual:
                    mismatch_sha += 1
                    add("unified", "sha256", "error", f"{sid}: sources/manifest.csv sha256 does not match disk bytes for {arch}")
                else:
                    verified_sha += 1
                if strict_sha and arch not in manifest_hashes:
                    add("unified", "sha256", "review", f"{sid}: {arch} exists on disk but is absent from sources/manifest.csv")
        add("unified", "sha256", "note", f"{verified_sha} archived source files verified against SHA-256 ({mismatch_sha} mismatches)")
        if listed_sha:
            not_covered.append(f"{listed_sha} archived source files are not in this repository; only their recorded SHA-256 was compared with sources/manifest.csv")
            add("unified", "sha256", "note", not_covered[-1])

        quotes = check_quotes(u_ms, u_src, read_csv(DATA / "reference" / "m3_public_findings.csv"), add)
        add("unified", "quotes", "note", f"programmatic quote checks: {quotes['found']} verified, {quotes['unread']} skipped (file type not readable here), {quotes['missing']} failed")
        if quotes["absent"]:
            not_covered.append(f"{quotes['absent']} quote checks not run: the archived file is not in this repository")
            add("unified", "quotes", "note", not_covered[-1])

        # Independent lag parity & full 4-modality lag recalculation check
        vax_legacy = {(r["product_id"], r["iso3"], r["segment"]): r for r in read_csv(DATA / "analysis" / "lags.csv")}
        med_legacy = {(r["product_id"], r["iso3"], r["segment"]): r for r in read_csv(MED / "analysis" / "lags.csv")}
        u_map = {(r["modality"], r["product_id"], r["iso3"], r["segment"]): r for r in u_lags}
        parity_bad = 0
        for (pid, iso, seg), leg in vax_legacy.items():
            uni = u_map.get(("vaccine", pid, iso, seg))
            if not uni or any(uni[f] != leg[f] for f in ("lag_low_months", "lag_high_months", "status", "bound")):
                parity_bad += 1
                add("unified", "lag_parity", "error", "vaccine lag mismatch with data/analysis/lags.csv", pid, iso, seg)
        for (pid, iso, seg), leg in med_legacy.items():
            uni = u_map.get(("medicine", pid, iso, seg))
            if not uni or any(uni[f] != leg[f] for f in ("lag_low_months", "lag_high_months", "status", "bound")):
                parity_bad += 1
                add("unified", "lag_parity", "error", "medicine lag mismatch with data/medicines/analysis/lags.csv", pid, iso, seg)

        # Independently recompute all diagnostic & biologic intervals and bounds in unified lags.csv
        u_ms_lookup = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in u_ms}
        mod_seg_map = {s[0]: (s[1], s[2]) for s in MEDICINE_SEGMENTS}
        recalc_checked, recalc_bad = 0, 0
        for r in u_lags:
            if r["modality"] not in ("diagnostic", "biologic"):
                continue
            recalc_checked += 1
            a, b = mod_seg_map[r["segment"]]
            ra = u_ms_lookup.get((r["product_id"], "" if a in ("M1", "M2") else r["iso3"], a))
            rb = u_ms_lookup.get((r["product_id"], "" if b in ("M1", "M2") else r["iso3"], b))
            fa = bool(ra and ra["status"] == "found" and ra["date"])
            fb = bool(rb and rb["status"] == "found" and rb["date"])
            want = ("", "")
            if fa and fb:
                a0, a1 = interval(ra["date"], ra["date_precision"])
                b0, b1 = interval(rb["date"], rb["date_precision"])
                want = (str(months((b0 - a1).days)), str(months((b1 - a0).days)))
            if (r["lag_low_months"], r["lag_high_months"]) != want:
                recalc_bad += 1
                add(
                    "unified",
                    "lag_parity",
                    "error",
                    f"{r['modality']} lag has {r['lag_low_months']}..{r['lag_high_months']}, expected {want[0]}..{want[1]}",
                    r["product_id"],
                    r["iso3"],
                    r["segment"],
                )
        add(
            "unified",
            "lag_parity",
            "note",
            f"{len(vax_legacy) + len(med_legacy) - parity_bad} vaccine/medicine lags match slice baselines and "
            f"{recalc_checked - recalc_bad}/{recalc_checked} diagnostic/biologic lags match independent recalculation",
        )

        # Price sanity checks
        u_prices = read_csv(UNIFIED / "prices_annual.csv")
        price_errs = 0
        for r in u_prices:
            lo, hi = r["price_low"], r["price_high"]
            if lo and hi:
                flo, fhi = float(lo), float(hi)
                if flo <= 0 or fhi <= 0 or flo > fhi:
                    price_errs += 1
                    add("unified", "prices", "error", f"invalid price range {lo}..{hi} in {r['year']}", r["product_id"], r["iso3"], "PRICE")
        # Donated vaccine pairs must never carry a first-dose price
        ms_map = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in u_ms}
        for r in read_csv(UNIFIED / "lag_prices.csv"):
            # The headline lag printed beside a price must be the one in lags.csv
            lag = u_map.get((r["modality"], r["product_id"], r["iso3"], r["headline_lag_segment"]), {})
            stale = [f for f, g in (("headline_lag_low_months", "lag_low_months"), ("headline_lag_high_months", "lag_high_months"),
                                    ("headline_lag_bound", "bound"), ("role", "role")) if r[f] != lag.get(g)]
            if stale:
                price_errs += 1
                add("unified", "prices", "error", f"{', '.join(stale)} differ from lags.csv", r["product_id"], r["iso3"], "PRICE")
            if r["modality"] == "vaccine":
                m4 = ms_map.get((r["product_id"], r["iso3"], "M4"), {})
                if m4.get("status") == "not_applicable" and r["first_delivery_price_low"]:
                    price_errs += 1
                    add("unified", "prices", "error", "donated vaccine pair should not have first_delivery_price", r["product_id"], r["iso3"], "PRICE")
        add("unified", "prices", "note", f"{len(u_prices)} annual price rows and donation exclusions checked ({price_errs} errors)")

        # Caveat target check on unified caveats
        for r in u_cav:
            key = (r["product_id"], r["iso3"], r["milestone_code"])
            m = ms_map.get(key)
            if not m or m["status"] != "found":
                add("unified", "caveats", "error", "unified caveat targets non-found milestone", *key)

    # Sort and write QC reports
    sev_order = {"error": 0, "review": 1, "note": 2}
    findings.sort(key=lambda r: (sev_order[r["severity"]], r["scope"], r["check"], r["product_id"], r["iso3"], r["milestone_code"]))
    med_findings.sort(key=lambda r: (sev_order[r["severity"]], r["check"], r["product_id"], r["iso3"], r["milestone_code"]))

    CHECKS.mkdir(parents=True, exist_ok=True)
    write_csv(CHECKS / "medicines_qc.csv", ["check", "severity", "product_id", "iso3", "milestone_code", "detail"], med_findings)
    write_csv(CHECKS / "atlas_qc.csv", ["scope", "check", "severity", "product_id", "iso3", "milestone_code", "detail"], findings)

    counts = collections.Counter(r["severity"] for r in findings)
    by_scope_sev = collections.Counter((r["scope"], r["severity"]) for r in findings)
    all_scopes = ("schema", "vaccine", "medicine", "diagnostic", "biologic", "unified")
    summary = {
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "passed": counts["error"] == 0,
        "totals": {"error": counts["error"], "review": counts["review"], "note": counts["note"]},
        "by_scope": {
            scope: {
                sev: by_scope_sev.get((scope, sev), 0)
                for sev in ("error", "review", "note")
            }
            for scope in all_scopes
        },
    }
    (CHECKS / "atlas_qc_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    print(
        f"Atlas QC complete: {counts['error']} errors, {counts['review']} reviews, {counts['note']} notes "
        f"(reports: data/checks/atlas_qc.csv, data/checks/medicines_qc.csv)"
    )
    for scope in all_scopes:
        s = summary["by_scope"][scope]
        print(f"  {scope:10} error={s['error']}  review={s['review']}  note={s['note']}")
    for gap in not_covered:
        print(f"  Not covered here: {gap}")
    return 1 if counts["error"] > 0 else 0
