"""Read the severe-malaria treatment policy from the country profiles in WHO's World Malaria Reports.

The 2013 and 2014 editions print, for every country, a line such as
    Treatment of severe malaria   AS; AM; QN   2011
(medicines recommended, and the year the country says it adopted that policy).
AS is artesunate, AM artemether, QN quinine. Later editions dropped the profiles
from the report.

Reads sources/medicines/<date>/who_wmr_2013.pdf and who_wmr_2014.pdf and writes
data/medicines/extracted/wmr_severe_malaria_policy.csv, one row per edition and
country of the medicines slice. build_medicines.py turns that into M6 for
injectable artesunate.

Usage: python3 scripts/extract_wmr_policy.py      (about two minutes)
"""
from __future__ import annotations

import re

import pdfplumber

from med_products import EXTRACTED, RAW, countries, latest_snapshot, write_csv

EDITIONS = {"2013": "who_wmr_2013.pdf", "2014": "who_wmr_2014.pdf"}
# Profile titles that differ from the slice's country names (or changed across editions).
TITLES: dict[str, list[str]] = {
    "TZA": ["United Republic of Tanzania (Mainland)"],
    "COD": ["Democratic Republic of the Congo"],
    "CIV": ["Côte d'Ivoire", "Côte d’Ivoire", "Cote d'Ivoire"],
    "SWZ": ["Swaziland", "Eswatini"],
}
LINE = re.compile(r"Treatment of severe malaria\s+([A-Z+; ]+?)\s+(\d{4}|–|-)(?:\s|$)")


def main() -> int:
    snap = latest_snapshot(RAW)
    wanted = {c["iso3"]: TITLES.get(c["iso3"], [c["name"]]) for c in countries()}
    rows = []
    for edition, filename in EDITIONS.items():
        found = {}
        with pdfplumber.open(snap / filename) as pdf:
            for number, page in enumerate(pdf.pages, 1):
                text = page.extract_text() or ""
                match = LINE.search(text)
                if not match:
                    continue
                lines = [line.strip() for line in text.split("\n")]
                for iso, titles in wanted.items():
                    if iso in found:
                        continue
                    matched_title = next((t for t in titles if t in lines), None)
                    if matched_title:
                        year = match.group(2)
                        found[iso] = {"edition": edition, "iso3": iso, "page": number, "profile_title": matched_title,
                                      "medicines": re.sub(r"\s*;\s*", "; ", match.group(1).strip()),
                                      "year_adopted": year if year.isdigit() else ""}
        for iso in wanted:
            rows.append(found.get(iso) or {"edition": edition, "iso3": iso, "page": "", "profile_title": "",
                                           "medicines": "", "year_adopted": ""})
        print(f"World Malaria Report {edition}: profile read for {len(found)} of {len(wanted)} countries")
    write_csv(EXTRACTED / "wmr_severe_malaria_policy.csv", list(rows[0]), rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
