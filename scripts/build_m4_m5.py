"""Derive first delivery (M5) and Gavi approval year (M4) for the pilot pairs
from the UNICEF Gavi shipment reports, with WHO introduction years as context.

Inputs
  data/extracted/unicef_gavi_shipments.csv     from parse_unicef_gavi.py
  data/reference/unicef_product_names.csv      UNICEF product label -> product_id
  data/reference/vaccine_brand_by_country.csv  the brand a country uses, where the label fits
                                               more than one
  sources/who_intro/<snapshot>/vaccine-introduction-data.xlsx
  data/products.csv, data/countries.csv, data/milestones.csv (read only)

Outputs
  data/extracted/pilot_shipments.csv           every delivered shipment line of a pilot pair
  data/extracted/who_intro_pilot.csv           first introduction year per country and vaccine
  data/extracted/m4_m5_from_shipments.csv      two rows per pair in the milestones.csv layout,
                                               ready to append to data/milestones.csv

The public shipment reports start in 2016, so a first delivery seen in them
is only the true first delivery if nothing was delivered before 2016:

  found, high     the product was prequalified in 2016 or later, so the reports
                  cover its whole life
  found, medium   an older product whose first visible delivery is in 2017 or
                  later and which is absent from the 2016 report for that
                  country. An earlier delivery cannot be ruled out
  not_found       an older product already being delivered in 2016 (the true
                  first delivery predates the records), or no delivery at all

Where a report's label fits a second prequalified brand from some date on
(column certain_before of the name table, for example a typhoid conjugate
vaccine in a 5-dose vial from December 2020), the brand comes from
data/reference/vaccine_brand_by_country.csv, if a source there names it for the
country. Otherwise a first delivery on or after that date is marked medium and
the note says the brand is probable.

No report covers deliveries between 11 September and 31 December 2025
(REPORT_GAP). A product first seen after that may have arrived earlier, so its
first delivery is marked medium and needs an upper_bound caveat.

Needs openpyxl (see requirements.txt).

With --apply the rows are also appended to data/milestones.csv. Existing lines
are kept byte for byte; a product, country and milestone that already has a
row there is skipped, never overwritten.

Usage: python3 scripts/build_m4_m5.py [--apply]
"""
from __future__ import annotations

import argparse
import collections
import csv
import io
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from atlas.registry import vaccine_types_without_label, vaccine_who_intro_names

EXTRACTED = REPO / "data" / "extracted"
MILESTONE_FIELDS = ["product_id", "iso3", "milestone_code", "date", "date_precision", "status",
                    "source_id", "evidence", "confidence", "notes"]
RECORDS_START_YEAR = 2016
SOURCE_IDS = {
    "Gavi-shipments-2016.pdf": "unicef_gavi_2016",
    "GAVI-all-shipments-2017-2020.pdf": "unicef_gavi_2017_2020",
    "GAVI-all-shipments-2019-2022.pdf": "unicef_gavi_2019_2022",
    "Gavi-shipments-2023.pdf": "unicef_gavi_2023",
    "Gavi-shipments-2024.pdf": "unicef_gavi_2024",
    "Gavi-shipments-January-2025.pdf": "unicef_gavi_2025_01",
    "Gavi-shipments-Aug-2025.pdf": "unicef_gavi_2025_08",
    "Gavi-shipments-April-2026.pdf": "unicef_gavi_2026_04",
    "Gavi-shipments-May-2026.pdf": "unicef_gavi_2026_05",
    "Gavi-shipments-August-2026.pdf": "unicef_gavi_2026_08",
}
# WHO introduction data and unlabelled UNICEF types loaded from registry/products.json.
WHO_INTRO_NAME = vaccine_who_intro_names()
TYPE_WITHOUT_LABEL = vaccine_types_without_label()
# vaccine_type of data/reference/unicef_product_names.csv -> name in WHO's introduction data
WHO_NAME_OF_TYPE = {
    "pcv": "PCV (Pneumococcal conjugate vaccine)",
    "rotavirus": "Rotavirus vaccine",
    "hpv": "HPV (Human papillomavirus) vaccine",
    "meningococcal_a": "Meningococcal meningitis vaccines (any strain)",
    "malaria": "Malaria vaccine",
    "typhoid": "Typhoid conjugate vaccine",
}
BRAND_BY_COUNTRY = REPO / "data" / "reference" / "vaccine_brand_by_country.csv"
# The report of August 2025 ends with deliveries of 10 September 2025; the next one starts in January 2026.
REPORT_GAP = ("2025-09-11", "2025-12-31")


def read_csv(path: pathlib.Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: pathlib.Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def named_brands() -> dict:
    """{(iso3, WHO vaccine name): row} of data/reference/vaccine_brand_by_country.csv."""
    return {(r["iso3"], r["who_vaccine"]): r for r in read_csv(BRAND_BY_COUNTRY)}


def delivered_brand(mapping: dict, iso3: str, delivered: str, named: dict) -> tuple[str, str]:
    """(product_id, brand label) of a delivered line. product_id is empty for a brand outside the Atlas.

    The label decides, unless it fits more than one brand on that day and a source names the country's brand.
    """
    since = mapping.get("certain_before") or ""
    country_brand = named.get((iso3, WHO_NAME_OF_TYPE[mapping["vaccine_type"]]))
    if country_brand and since and delivered >= since:
        return country_brand["product_id"], country_brand["product_id"] or country_brand["brand"]
    return mapping["product_id"], mapping["brand_label"]


def who_intro(countries: dict) -> dict:
    """{(iso3, WHO vaccine name): {"partial": year or None, "national": year or None, "last_year": y}}"""
    import openpyxl

    snapshots = sorted(p for p in (REPO / "sources" / "who_intro").iterdir() if p.is_dir())
    path = snapshots[-1] / "vaccine-introduction-data.xlsx"
    sheet = openpyxl.load_workbook(path, read_only=True)["Data"]
    rows = sheet.iter_rows(values_only=True)
    header = list(next(rows))
    out: dict = {}
    for values in rows:
        r = dict(zip(header, values))
        if r.get("ISO_3_CODE") not in countries or not r.get("DESCRIPTION"):
            continue
        entry = out.setdefault((r["ISO_3_CODE"], r["DESCRIPTION"]),
                               {"partial": None, "national": None, "last_year": 0})
        year, intro = int(r["YEAR"]), str(r["INTRO"] or "")
        entry["last_year"] = max(entry["last_year"], year)
        if intro == "Yes":
            entry["national"] = min(entry["national"] or year, year)
        elif intro.startswith("Yes"):  # "Yes (P)" partial, "Yes (R)" risk groups, ...
            entry["partial"] = min(entry["partial"] or year, year)
    return out


REPORT_TITLES = {
    "Gavi-shipments-2016.pdf": ("Gavi Shipments 2016, all regions", "/supply/media/3141/file/Gavi-shipments-2016.pdf"),
    "GAVI-all-shipments-2017-2020.pdf": ("UNICEF vaccine deliveries 2017-2020 funded by Gavi", "/supply/media/6936/file/GAVI-all-shipments-2017-2020.pdf"),
    "GAVI-all-shipments-2019-2022.pdf": ("UNICEF vaccine deliveries 2019-2022 funded by Gavi (as of 10 Mar 2023)", "/supply/media/16981/file/GAVI-all-shipments-2019-2022.pdf"),
    "Gavi-shipments-2023.pdf": ("Gavi Shipments 2023, vaccines, all regions", "/supply/media/20656/file/Gavi-shipments-2023.pdf"),
    "Gavi-shipments-2024.pdf": ("Gavi Shipments 2024 report, vaccines and devices", "/supply/media/23166/file/Gavi-shipments-2024.pdf"),
    "Gavi-shipments-January-2025.pdf": ("Gavi Shipments 2025 plan (January 2025)", "/supply/media/23171/file/Gavi-shipments-January-2025.pdf"),
    "Gavi-shipments-Aug-2025.pdf": ("Gavi Shipments 2025 plan, as of end August 2025", "/supply/media/24271/file/Gavi-shipments-Aug-2025.pdf"),
    "Gavi-shipments-April-2026.pdf": ("Gavi Shipments 2026 plan, as of end April 2026", "/supply/media/25601/file/Gavi-shipments-April-2026.pdf.pdf"),
    "Gavi-shipments-May-2026.pdf": ("Gavi Shipments 2026 plan, as of end May 2026", "/supply/media/25701/file/Gavi-shipments-May-2026.pdf"),
    "Gavi-shipments-August-2026.pdf": ("Gavi Shipments 2026 plan, as of end August 2026", "/supply/media/26021/file/Gavi-shipments-August-2026.pdf"),
}


def register_sources() -> None:
    """Append the raw files to data/sources.csv if they are not there yet (existing lines untouched)."""
    path = REPO / "data" / "sources.csv"
    text = path.read_text(encoding="utf-8")
    header = text.split("\n")[0].split(",")
    have = {r["source_id"] for r in csv.DictReader(text.splitlines())}
    gavi_dir = sorted(p for p in (REPO / "sources" / "unicef_gavi").iterdir() if any(p.glob("*.pdf")))[-1]
    intro_dir = sorted(p for p in (REPO / "sources" / "who_intro").iterdir() if p.is_dir())[-1]
    new = []
    for name, sid in SOURCE_IDS.items():
        title, link = REPORT_TITLES[name]
        new.append({"source_id": sid, "publisher": "UNICEF Supply Division", "title": title,
                    "url": "https://www.unicef.org" + link, "retrieved_on": gavi_dir.name,
                    "access_method": "direct download (scripts/fetch_unicef_gavi.py)",
                    "archived_copy": (gavi_dir / name).relative_to(REPO).as_posix()})
    new.append({"source_id": "who_intro_raw", "publisher": "WHO", "title": "Immunization data portal: vaccine introduction export",
                "url": "https://immunizationdata.who.int/global?topic=Vaccine-introduction", "retrieved_on": intro_dir.name,
                "access_method": "direct download (scripts/fetch_who_intro.py)",
                "archived_copy": (intro_dir / "vaccine-introduction-data.xlsx").relative_to(REPO).as_posix()})
    lines = ""
    for row in new:
        if row["source_id"] not in have:
            buf = io.StringIO()
            csv.writer(buf, lineterminator="\n").writerow([row.get(h, "") for h in header])
            lines += buf.getvalue()
    if lines:
        path.write_text(text + ("" if text.endswith("\n") else "\n") + lines, encoding="utf-8")


def append_to_milestones(new_rows: list[dict]) -> tuple[int, int]:
    """Append rows whose (product, country, milestone) is not in milestones.csv yet."""
    path = REPO / "data" / "milestones.csv"
    text = path.read_text(encoding="utf-8")  # re-read just before writing
    header = next(csv.reader([text.split("\n")[0]]))
    if header != MILESTONE_FIELDS:
        raise SystemExit(f"milestones.csv columns changed: {header}")
    have = {(r["product_id"], r["iso3"], r["milestone_code"]) for r in csv.DictReader(text.splitlines())}
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    added = 0
    for row in new_rows:
        if (row["product_id"], row["iso3"], row["milestone_code"]) not in have:
            writer.writerow([row[f] for f in MILESTONE_FIELDS])
            added += 1
    if added:
        path.write_text(text + ("" if text.endswith("\n") else "\n") + buf.getvalue(), encoding="utf-8")
    return added, len(new_rows) - added


def describe(row: dict) -> str:
    """One shipment line as it appears in the report, for the evidence field."""
    parts = [row["country"], row["product_raw"], f"approval year {row['gavi_approval_year'] or 'not shown'}",
             row["approval_code"] or "no approval code", row["funding"],
             f"{row['date_column_label']} {row['actual_delivery_date']}", f"{int(row['quantity_doses']):,} doses"
             if row["quantity_doses"] else "doses not shown"]
    return f"{row['report_file']} p.{row['page']}: " + " | ".join(p for p in parts if p)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="append the rows to data/milestones.csv")
    args = parser.parse_args()
    products = {r["product_id"]: r for r in read_csv(REPO / "data" / "products.csv")}
    countries = {r["iso3"]: r["name"] for r in read_csv(REPO / "data" / "countries.csv")}
    # Countries come from data/countries.csv, so adding or swapping a country there is enough.
    # data/reference/unicef_country_names.csv holds the spellings UNICEF uses where they differ.
    iso_by_name = {name: iso for iso, name in countries.items()}
    for r in read_csv(REPO / "data" / "reference" / "unicef_country_names.csv"):
        if r["iso3"] in countries:
            iso_by_name[r["unicef_name"]] = r["iso3"]
    name_map = {r["product_raw"]: r for r in read_csv(REPO / "data" / "reference" / "unicef_product_names.csv")}
    m2 = {r["product_id"]: r["date"] for r in read_csv(REPO / "data" / "milestones.csv")
          if r["milestone_code"] == "M2"}
    shipments = read_csv(EXTRACTED / "unicef_gavi_shipments.csv")
    named = named_brands()
    intro = who_intro(countries)
    in_reports = {iso_by_name[r["country"]] for r in shipments if r["country"] in iso_by_name}
    for iso in countries:
        if iso not in in_reports:
            print(f"WARNING: {countries[iso]} ({iso}) has no line in the shipment reports. Either it is not "
                  "Gavi-supported, or UNICEF spells it differently: add the spelling to "
                  "data/reference/unicef_country_names.csv")

    # --- shipment lines of the pilot countries -----------------------------------
    pilot_rows, unmapped = [], collections.Counter()
    for r in shipments:
        iso = iso_by_name.get(r["country"])
        if not iso:
            continue
        mapping = name_map.get(r["product_raw"])
        if mapping is None:
            unmapped[r["product_raw"]] += 1
            continue
        if not r["actual_delivery_date"]:
            continue
        pid, _ = delivered_brand(mapping, iso, r["actual_delivery_date"], named)
        if pid:
            pilot_rows.append({"product_id": pid, "iso3": iso, **r})
    pilot_rows.sort(key=lambda r: (r["product_id"], r["iso3"], r["actual_delivery_date"], r["report_file"]))
    write_csv(EXTRACTED / "pilot_shipments.csv", ["product_id", "iso3"] + list(shipments[0].keys()), pilot_rows)

    # --- WHO introduction years ---------------------------------------------------
    intro_rows = [{"iso3": iso, "who_vaccine": name, "first_year_partial": e["partial"] or "",
                   "first_year_national": e["national"] or "", "data_through": e["last_year"]}
                  for (iso, name), e in sorted(intro.items()) if name in set(WHO_INTRO_NAME.values())]
    write_csv(EXTRACTED / "who_intro_pilot.csv",
              ["iso3", "who_vaccine", "first_year_partial", "first_year_national", "data_through"], intro_rows)

    # --- M5 and M4 per pair -------------------------------------------------------
    by_pair = collections.defaultdict(list)
    for r in pilot_rows:
        by_pair[(r["product_id"], r["iso3"])].append(r)
    # brands of each vaccine type delivered to each country, for the notes
    type_of_product = {**TYPE_WITHOUT_LABEL,
                       **{m["product_id"]: m["vaccine_type"] for m in name_map.values() if m["product_id"]}}
    brands = collections.defaultdict(dict)  # (iso3, vaccine_type) -> {brand_label: first delivery}
    for r in shipments:
        iso, m = iso_by_name.get(r["country"]), name_map.get(r["product_raw"])
        if iso and m and r["actual_delivery_date"]:
            _, brand = delivered_brand(m, iso, r["actual_delivery_date"], named)
            seen_first = brands[(iso, m["vaccine_type"])].get(brand, "9999")
            brands[(iso, m["vaccine_type"])][brand] = min(seen_first, r["actual_delivery_date"])
    out = []
    for pid in products:
        whole_life_covered = m2.get(pid, "") >= f"{RECORDS_START_YEAR}-01-01"
        for iso, cname in countries.items():
            rows = by_pair.get((pid, iso), [])
            e = intro.get((iso, WHO_INTRO_NAME[pid]), {})
            years = [y for y in (e.get("partial"), e.get("national")) if y]
            intro_note = (f"WHO records {WHO_INTRO_NAME[pid]} in the national programme from {min(years)}"
                          f"{' (partial)' if e.get('partial') and e['partial'] == min(years) and e.get('national') != min(years) else ''}."
                          if years else f"WHO records no introduction of {WHO_INTRO_NAME[pid]} through {e.get('last_year', '?')}.")
            others = {b: d for b, d in brands.get((iso, type_of_product[pid]), {}).items() if b != pid}
            others_note = ("Same vaccine type delivered to the country in the reports: "
                           + ", ".join(f"{b} (from {d})" for b, d in sorted(others.items(), key=lambda x: x[1])) + "."
                           if others else "")
            country_brand = named.get((iso, WHO_INTRO_NAME[pid]))
            if not rows and country_brand and country_brand["product_id"] != pid:
                arrived = others.get(country_brand["product_id"] or country_brand["brand"])
                note = (f"{cname} uses another brand of this vaccine, {country_brand['brand']}. The UNICEF Gavi shipment "
                        "reports give only the type of the vaccine, which fits more than one brand, so their deliveries to "
                        f"{cname}{f' (from {arrived})' if arrived else ''} are not counted for this product. {intro_note}")
                for code in ("M5", "M4"):
                    out.append({"product_id": pid, "iso3": iso, "milestone_code": code, "date": "",
                                "date_precision": "", "status": "not_found", "source_id": country_brand["source_id"],
                                "evidence": country_brand["evidence"], "confidence": country_brand["confidence"],
                                "notes": note})
                continue
            if not rows:
                if whole_life_covered:
                    why = ("The reports cover the product's whole prequalified life, so it has probably not been "
                           "delivered through UNICEF with Gavi support (last report: end August 2026).")
                else:
                    why = ("The reports start in 2016, so a delivery before 2016 cannot be ruled out. "
                           "Look in Gavi country documents.")
                note = f"No delivery of this product to {cname} in the UNICEF Gavi shipment reports 2016 to 2026. {why} {others_note} {intro_note}".replace("  ", " ")
                for code in ("M5", "M4"):
                    out.append({"product_id": pid, "iso3": iso, "milestone_code": code, "date": "",
                                "date_precision": "", "status": "not_found", "source_id": "unicef_gavi_2016",
                                "evidence": "", "confidence": "low", "notes": note})
                continue
            first = rows[0]
            n_reports = len({r["report_file"] for r in rows})
            seen = (f"{len(rows)} delivered shipment line{'s' if len(rows) != 1 else ''} in {n_reports} "
                    f"report{'s' if n_reports != 1 else ''}, {rows[0]['actual_delivery_date']} to {rows[-1]['actual_delivery_date']}.")
            years_rows = [r for r in rows if r["gavi_approval_year"]]
            first_year_row = min(years_rows, key=lambda r: (r["gavi_approval_year"], r["actual_delivery_date"])) if years_rows else None
            label = ("" if first["date_column_label"].startswith("Actual Delivery")
                     else f" The report labels this date '{first['date_column_label']}'.")
            censored = (not whole_life_covered) and first["actual_delivery_date"] < f"{RECORDS_START_YEAR + 1}-01-01"
            if censored:
                note = (f"First delivery predates the public records, which start in 2016. Earliest visible delivery: "
                        f"{first['actual_delivery_date']}. {seen} {intro_note} Look in Gavi country documents.")
                out.append({"product_id": pid, "iso3": iso, "milestone_code": "M5", "date": "", "date_precision": "",
                            "status": "not_found", "source_id": SOURCE_IDS[first["report_file"]],
                            "evidence": describe(first), "confidence": "low", "notes": note})
                m4_note = (f"Gavi approval predates the public shipment records. Earliest approval year visible: "
                           f"{first_year_row['gavi_approval_year'] if first_year_row else 'none'}. {intro_note} "
                           "Look in Gavi country documents.")
                out.append({"product_id": pid, "iso3": iso, "milestone_code": "M4", "date": "", "date_precision": "",
                            "status": "not_found",
                            "source_id": SOURCE_IDS[(first_year_row or first)["report_file"]],
                            "evidence": describe(first_year_row or first), "confidence": "low", "notes": m4_note})
                continue
            intro_before = bool(years) and min(years) < int(first["actual_delivery_date"][:4])
            explained = any(d < first["actual_delivery_date"] for d in others.values())
            if not intro_before:
                earlier = ""
            elif explained:
                earlier = (f" WHO dates the introduction of this vaccine type to {min(years)}, before this delivery; "
                           f"another brand was in use first. {others_note}")
            else:
                earlier = (f" WHO dates the introduction of this vaccine type to {min(years)}, before this delivery, and "
                           "no other brand appears earlier in the reports: doses probably reached the country earlier "
                           f"by a route outside these reports, such as a pilot or a donation. {others_note}")
            if whole_life_covered:
                confidence = "medium" if intro_before and not explained else "high"
                caveat = "The reports cover the product's whole prequalified life."
            else:
                confidence = "medium"
                caveat = ("Earliest delivery in the public records, which start in 2016; the product is absent from "
                          f"the 2016 report for {cname}. An earlier delivery, such as a demonstration project or "
                          "campaign, cannot be ruled out.")
            # A label that fits a second brand from some date on (column certain_before of the name table)
            since = name_map[first["product_raw"]].get("certain_before") or ""
            if since and first["actual_delivery_date"] >= since:
                if country_brand:
                    caveat += (f" The report's label '{first['product_raw']}' fits more than one prequalified product; "
                               f"{country_brand['source_id']} names {country_brand['brand']} for {cname}.")
                else:
                    confidence = "medium"
                    caveat += (f" The brand is probable, not certain: from {since} the report's label "
                               f"'{first['product_raw']}' fits more than one prequalified product. "
                               f"{name_map[first['product_raw']]['basis']}.")
            if first["actual_delivery_date"] > REPORT_GAP[1]:
                confidence = "medium"
                caveat += (" No report covers deliveries between 11 September and 31 December 2025, so the first one "
                           "may have come earlier.")
            out.append({"product_id": pid, "iso3": iso, "milestone_code": "M5",
                        "date": first["actual_delivery_date"], "date_precision": "day", "status": "found",
                        "source_id": SOURCE_IDS[first["report_file"]], "evidence": describe(first),
                        "confidence": confidence,
                        "notes": f"{caveat}{label} {seen} {intro_note}{earlier}".strip()})
            if first_year_row:
                later = int(first_year_row["gavi_approval_year"]) > int(first["actual_delivery_date"][:4])
                m4_note = ("Earliest Gavi approval year attached to a delivered shipment of this product. It is the year "
                           "of the allocation the doses were shipped under, which can be later than the Gavi board "
                           "decision to support the introduction; check against the Gavi decision letter."
                           + (" Here the approval year shown is later than the first delivery, so doses were "
                              "shipped ahead of the allocation year and the funding decision itself is earlier."
                              if later else "") + f" {intro_note}")
                out.append({"product_id": pid, "iso3": iso, "milestone_code": "M4",
                            "date": first_year_row["gavi_approval_year"], "date_precision": "year", "status": "found",
                            "source_id": SOURCE_IDS[first_year_row["report_file"]], "evidence": describe(first_year_row),
                            "confidence": "medium", "notes": m4_note})
            else:
                out.append({"product_id": pid, "iso3": iso, "milestone_code": "M4", "date": "", "date_precision": "",
                            "status": "not_found", "source_id": SOURCE_IDS[first["report_file"]], "evidence": describe(first),
                            "confidence": "low",
                            "notes": f"Delivered shipment lines carry no Gavi approval year. {intro_note}"})
    out.sort(key=lambda r: (r["milestone_code"], list(products).index(r["product_id"]), r["iso3"]))
    write_csv(EXTRACTED / "m4_m5_from_shipments.csv", MILESTONE_FIELDS, out)

    register_sources()
    if args.apply:
        added, skipped = append_to_milestones(out)
        print(f"appended {added} rows to data/milestones.csv ({skipped} already there, left untouched)")

    found = collections.Counter((r["milestone_code"], r["status"], r["confidence"]) for r in out)
    print(f"{len(pilot_rows)} delivered shipment lines for pilot pairs; {len(out)} milestone rows written")
    for key, n in sorted(found.items()):
        print("  ", *key, n)
    if unmapped:
        print("labels in pilot countries that are not in the product name table (other vaccines and devices):")
        print("  ", ", ".join(f"{k} ({v})" for k, v in unmapped.most_common()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
