"""Read each country's malaria treatment policy, year by year, from WHO's World Malaria Reports.

Every edition from 2016 has an upright annex table "Antimalarial drug policy, <year>" (the
year before the edition) with one row per country:
    Country   uncomplicated unconfirmed   uncomplicated confirmed   severe   pregnancy   P. vivax
for example
    Nigeria   AL; AS+AQ   AL; AS-PYR; AS+AQ   AS   SP(IPT)   NA
AS is artesunate (in the severe-malaria column it means the injection), QN quinine,
AS-PYR or AS-PY pyronaridine-artesunate, AL artemether-lumefantrine.

Reads sources/medicines/<date>/who_wmr_<edition>_drug_policy_annex.pdf (the annex
pages, saved by scripts/fetch_medicine_sources.py) and writes
data/medicines/extracted/wmr_drug_policy_by_year.csv, one row per policy year and
country of the medicines slice:
    policy_year, edition, iso3, row            the words printed on the country's row; words
                                               from the wrapped lines of its cells follow "//"
    artesunate_severe, pyronaridine_artesunate "yes" or "no"; empty when the row is
                                               missing or holds no medicines
build_medicines.py turns that into first-use dates for pyronaridine-artesunate and,
where the 2013 and 2014 country profiles have none, for injectable artesunate.

The two flags do not depend on which column a word is in: "AS" on its own is only
ever printed for severe malaria, and pyronaridine-artesunate only for uncomplicated
malaria. That matters because some editions leave empty cells blank, which shifts
the columns of a plain-text row. A cell can wrap over two lines, so a row is read
as every word between the midpoints to the country rows above and below it.

The 2015 edition (policy in 2014) prints the table sideways and is not read; the
2014 report's country profiles cover that year (scripts/extract_wmr_policy.py).

Usage: python3 scripts/extract_wmr_drug_policy.py
"""
from __future__ import annotations

import collections
import re

import pdfplumber

from med_products import EXTRACTED, RAW, countries, latest_snapshot, write_csv

EDITIONS = [str(year) for year in range(2016, 2026)]
# Row titles that differ from the slice's country names (or changed across editions).
TITLES: dict[str, list[str]] = {
    "TZA": ["Mainland"],
    "COD": ["Democratic Republic of the Congo"],
    "CIV": ["Côte d'Ivoire", "Côte d’Ivoire", "Cote d'Ivoire"],
    "SWZ": ["Eswatini", "Swaziland"],
}
EMPTY = {"-", "–", "—", "NA"}
PYRONARIDINE = {"AS-PYR", "AS-PY", "AS+PYR", "AS+PY"}


def page_rows(page, titles: list[str]) -> dict[str, list[str]]:
    """Map each wanted row title on the page to the words printed on its row."""
    words = [w for w in page.extract_words() if w["upright"]]
    lines: dict[int, list[dict]] = {}
    for word in words:
        lines.setdefault(round(word["top"]), []).append(word)
    if not lines:
        return {}
    # Country names share one left edge, the commonest on the page ("Mainland" is indented
    # under it); the second line of a wrapped cell starts further right.
    edge = collections.Counter(round(w["x0"]) for w in words).most_common(1)[0][0]
    starts = sorted(top for top, line in lines.items() if edge - 2 <= min(w["x0"] for w in line) <= edge + 12)
    out = {}
    for position, top in enumerate(starts):
        line = sorted(lines[top], key=lambda w: w["x0"])
        text = " ".join(w["text"] for w in line)
        for title in titles:
            if text == title or text.startswith(title + " "):
                above = starts[position - 1] if position else top - 30
                below = starts[position + 1] if position + 1 < len(starts) else top + 30
                name_end = line[len(title.split()) - 1]["x1"]
                band = [w for w in words if (above + top) / 2 < w["top"] <= (top + below) / 2 and w["x0"] > name_end]
                band.sort(key=lambda w: w["x0"])
                first = [w["text"] for w in band if round(w["top"]) == top]
                wrapped = [w["text"] for w in band if round(w["top"]) != top]
                out[title] = first + (["//", *wrapped] if wrapped else [])
    return out


def main() -> int:
    snap = latest_snapshot(RAW)
    wanted = {c["iso3"]: TITLES.get(c["iso3"], [c["name"]]) for c in countries()}
    all_titles = [t for ts in wanted.values() for t in ts]
    rows = []
    for edition in EDITIONS:
        found: dict[str, list[str]] = {}
        with pdfplumber.open(snap / f"who_wmr_{edition}_drug_policy_annex.pdf") as pdf:
            for page in pdf.pages:
                if "ncomplicated" not in (page.extract_text() or ""):
                    continue  # the page after the annex
                for title, parts in page_rows(page, all_titles).items():
                    found.setdefault(title, parts)
        matched_ctry = 0
        for iso, titles in wanted.items():
            parts = next((found[t] for t in titles if t in found), [])
            if parts:
                matched_ctry += 1
            names = {t for part in parts for t in re.split(r"[;,]", part) if t} - {"//"}
            has_policy = bool(names - EMPTY)
            rows.append({
                "policy_year": str(int(edition) - 1), "edition": edition, "iso3": iso, "row": " ".join(parts),
                "artesunate_severe": ("yes" if "AS" in names else "no") if has_policy else "",
                "pyronaridine_artesunate": ("yes" if names & PYRONARIDINE else "no") if has_policy else "",
            })
        print(f"World Malaria Report {edition} (policy in {int(edition) - 1}): row read for {matched_ctry} of {len(wanted)} countries")
    write_csv(EXTRACTED / "wmr_drug_policy_by_year.csv", list(rows[0]), rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
