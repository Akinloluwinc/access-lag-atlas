"""Pure deterministic builder for the vaccine slice.

Rebuilds vaccine milestones from immutable script extracts
(data/extracted/m3_from_registers.csv, m4_m5_from_shipments.csv,
m6_from_intro.csv) overlaid with declarative curated records in
data/overrides/vaccines_milestones.csv.
"""
from __future__ import annotations

import csv
import pathlib
from typing import Any

from atlas import DATA, OVERRIDES

MILESTONE_FIELDS = [
    "product_id",
    "iso3",
    "milestone_code",
    "date",
    "date_precision",
    "status",
    "source_id",
    "evidence",
    "confidence",
    "notes",
]

OVERRIDE_FIELDS = MILESTONE_FIELDS + ["override_kind", "decision_id"]

EXTRACT_FILES = (
    DATA / "extracted" / "m3_from_registers.csv",
    DATA / "extracted" / "m4_m5_from_shipments.csv",
    DATA / "extracted" / "m6_from_intro.csv",
)

OVERRIDES_PATH = OVERRIDES / "vaccines_milestones.csv"


def read_csv(path: pathlib.Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: pathlib.Path, fields: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fields})


def classify_override(row: dict[str, str], extracted: dict[str, str] | None) -> tuple[str, str]:
    code = row["milestone_code"]
    notes = row.get("notes", "")
    if code == "M1":
        return "global_m1", "DEC-2026-12-12-02" if row["product_id"] in {
            "menafrivac", "r21", "pneumosil", "rotavac", "typbar_tcv"
        } else ""
    if code == "M2":
        return "global_m2", "DEC-2026-12-10-01"
    if "Before the 11 December 2026 rule change" in notes:
        return "first_doses_rule_2026_12_11", "DEC-2026-12-11-01"
    if "Public-source search," in notes:
        return "m3_public_finding", ""
    if extracted is not None:
        core_diff = any(
            row[f] != extracted[f]
            for f in ("date", "date_precision", "status", "source_id")
        )
        if core_diff:
            return "curated_override", ""
        return "curated_note_or_evidence", ""
    return "curated_override", ""


def export_overrides_from_current() -> list[dict[str, str]]:
    """Extract declarative overrides from the current authoritative data/milestones.csv."""
    extracted: dict[tuple[str, str, str], dict[str, str]] = {}
    for path in EXTRACT_FILES:
        for row in read_csv(path):
            extracted[(row["product_id"], row["iso3"], row["milestone_code"])] = row

    overrides: list[dict[str, str]] = []
    for row in read_csv(DATA / "milestones.csv"):
        key = (row["product_id"], row["iso3"], row["milestone_code"])
        ext = extracted.get(key)
        if ext is None or any(row[f] != ext[f] for f in MILESTONE_FIELDS):
            kind, dec = classify_override(row, ext)
            out_row = {f: row[f] for f in MILESTONE_FIELDS}
            out_row["override_kind"] = kind
            out_row["decision_id"] = dec
            overrides.append(out_row)

    write_csv(OVERRIDES_PATH, OVERRIDE_FIELDS, overrides)
    return overrides


def build_vaccine_milestones(
    products_order: list[str] | None = None,
    countries_order: list[str] | None = None,
    overrides_path: pathlib.Path | None = None,
) -> list[dict[str, str]]:
    """Pure function: data/extracted/* + data/overrides/vaccines_milestones.csv -> full milestone grid."""
    if products_order is None:
        products_order = [r["product_id"] for r in read_csv(DATA / "products.csv")]
    if countries_order is None:
        countries_order = [r["iso3"] for r in read_csv(DATA / "countries.csv")]

    by_key: dict[tuple[str, str, str], dict[str, str]] = {}
    for path in EXTRACT_FILES:
        for row in read_csv(path):
            key = (row["product_id"], row["iso3"], row["milestone_code"])
            by_key[key] = {f: row[f] for f in MILESTONE_FIELDS}

    ov_path = overrides_path or OVERRIDES_PATH
    for row in read_csv(ov_path):
        key = (row["product_id"], row["iso3"], row["milestone_code"])
        by_key[key] = {f: row[f] for f in MILESTONE_FIELDS}

    # Canonical deterministic ordering: global M1, global M2, then per-product per-country M3..M6
    # (exact key set verified against existing data/milestones.csv).
    ordered: list[dict[str, str]] = []
    for code in ("M1", "M2"):
        for pid in products_order:
            key = (pid, "", code)
            if key in by_key:
                ordered.append(by_key[key])
    for pid in products_order:
        for iso3 in countries_order:
            for code in ("M3", "M4", "M5", "M6"):
                key = (pid, iso3, code)
                if key in by_key:
                    ordered.append(by_key[key])
    return ordered
