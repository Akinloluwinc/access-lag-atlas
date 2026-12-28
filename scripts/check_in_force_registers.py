#!/usr/bin/env python3
"""Repeat, from the archived registers, the counts behind scripts/in_force_registers.py (DEC-2026-12-28-07).

Needs the archived files under sources/registers/, so it runs where they are kept.

Usage: python3 scripts/check_in_force_registers.py
"""
from __future__ import annotations

import csv
import json
import pathlib

REPO = pathlib.Path(__file__).resolve().parent.parent
REG = REPO / "sources" / "registers"
SNAPSHOT = "2026-12-10"


def uganda() -> tuple[int, int]:
    def numbers(edition: str) -> set[str]:
        with (REPO / "data" / "extracted" / f"uga_register_{edition}.csv").open(newline="", encoding="utf-8") as fh:
            return {next(iter(row.values())) for row in csv.DictReader(fh)}
    old, new = numbers("2022-02"), numbers("2024-04")
    return len(old), len(old - new)


def zimbabwe() -> tuple[int, int, int]:
    doc = json.loads((REG / "ZWE" / SNAPSHOT / "human_medicines.json").read_text(encoding="utf-8"))
    rows = next(v for v in doc.values() if isinstance(v, list)) if isinstance(doc, dict) else doc
    return len(rows), sum(str(r.get("Expiry_Date") or "9999")[:10] <= SNAPSHOT for r in rows), sum(not r.get("Expiry_Date") for r in rows)


def tanzania() -> tuple[int, int]:
    rows = []
    for path in sorted((REG / "TZA" / SNAPSHOT).glob("registered_medicines_skip*.json")):
        rows += json.loads(path.read_text(encoding="utf-8"))["data"]
    return len(rows), sum(r.get("registration_status") != "Registered/Compliant" for r in rows)


def main() -> int:
    total, gone = uganda()
    print(f"UGA: {gone} of {total} registration numbers in the 2022-02 edition are not in the 2024-04 edition ({100 * gone / total:.0f}%)")
    total, expired, blank = zimbabwe()
    print(f"ZWE: {expired} of {total} entries have an expiry date on or before {SNAPSHOT}; {blank} show no expiry date")
    total, other = tanzania()
    print(f"TZA: {other} of {total} entries have a status other than Registered/Compliant")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
