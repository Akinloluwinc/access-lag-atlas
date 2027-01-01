"""Build programme introduction (M6) rows for every pilot pair.

WHO's introduction data say when a country added a vaccine type (PCV,
rotavirus, HPV, ...) to its programme, not which brand it used. This script
joins four things to get a date per product and country:

  data/reference/m6_events.csv          curated launch events, one per product and
                                        country that was actually used: the date from a
                                        WHO, Gavi, UNICEF or journal source, and how the
                                        brand is known (named in the source, or inferred)
  data/extracted/who_intro_pilot.csv    first partial and national introduction year per
                                        country and vaccine type (from build_m4_m5.py)
  data/extracted/unicef_gavi_shipments.csv
                                        which brands each country received, 2016 on
  data/reference/vaccine_brand_by_country.csv
                                        the brand a country uses, from a source that names it,
                                        where the shipment label fits more than one brand

Every pair gets one of seven roles:

  first_introduction  the product the country introduced the vaccine type with
  switch              a later replacement of another brand (for example Rwanda's
                      PCV7 to PCV13 in 2011)
  addition            a second brand used alongside the first (Ghana's R21 next to
                      Mosquirix)
  other_brand         the country uses another brand of the type, which m6_events.csv,
                      vaccine_brand_by_country.csv or the shipment reports name (status
                      not_applicable)
  brand_unknown       the country introduced the vaccine type, but no brand is recorded there:
                      m6_events.csv has none, and the shipment reports, which cover only
                      supplies through Gavi, list none (status not_found)
  not_introduced      no introduction of the vaccine type, neither reported to WHO through
                      the last year of WHO data nor listed in m6_events.csv (status
                      not_applicable; the lag is still open)
  not_needed          not introduced either, but the country does not need the vaccine, for a
                      reason given in data/reference/vaccine_not_needed.csv, so it is not
                      waiting for it (status not_applicable)

Outputs
  data/extracted/m6_from_intro.csv      one row per pair in the milestones.csv layout
  data/extracted/m6_roles.csv           role of every pair, for the lag script

With --apply the rows are appended to data/milestones.csv; a product, country
and milestone that already has a row there is skipped, never overwritten.

`python3 -m atlas build` runs build() first, so a new event in m6_events.csv
updates the country's role and the M6 date without running this script by hand.

Usage: python3 scripts/build_m6.py [--apply]
"""
from __future__ import annotations

import argparse
import calendar
import collections
import re
import sys

from build_m4_m5 import (EXTRACTED, MILESTONE_FIELDS, REPO, WHO_INTRO_NAME, WHO_NAME_OF_TYPE, append_to_milestones,
                         delivered_brand, named_brands, read_csv, write_csv)

EVENTS = REPO / "data" / "reference" / "m6_events.csv"
NOT_NEEDED = REPO / "data" / "reference" / "vaccine_not_needed.csv"
ROLES_FOUND = {"first_introduction", "switch", "addition"}
TYPE_LABEL = {
    "PCV (Pneumococcal conjugate vaccine)": "pneumococcal conjugate vaccine",
    "Rotavirus vaccine": "rotavirus vaccine",
    "HPV (Human papillomavirus) vaccine": "HPV vaccine",
    "Meningococcal meningitis vaccines (any strain)": "meningococcal vaccine",
    "Malaria vaccine": "malaria vaccine",
    "Typhoid conjugate vaccine": "typhoid conjugate vaccine",
}
DATE_FORMAT = {"day": r"\d{4}-\d{2}-\d{2}", "month": r"\d{4}-\d{2}", "year": r"\d{4}"}


def brands_received(countries: dict, brand_names: dict, named: dict) -> dict:
    """{(iso3, WHO vaccine name): {brand: first delivery date}} from every delivered shipment line."""
    labels = {r["product_raw"].strip(): r for r in read_csv(REPO / "data" / "reference" / "unicef_product_names.csv")}
    iso = {r["unicef_name"]: r["iso3"] for r in read_csv(REPO / "data" / "reference" / "unicef_country_names.csv")}
    out: dict = collections.defaultdict(dict)
    for r in read_csv(EXTRACTED / "unicef_gavi_shipments.csv"):
        c, n, d = iso.get(r["country"].strip()), labels.get(r["product_raw"].strip()), r["actual_delivery_date"]
        if c not in countries or not n or not d:
            continue
        pid, label = delivered_brand(n, c, d, named)
        brand = brand_names.get(pid, label)
        key = (c, WHO_NAME_OF_TYPE[n["vaccine_type"]])
        out[key][brand] = min(out[key].get(brand, d), d)
    return out


def spoken_date(date: str) -> str:
    """'2025-10-12' -> '12 October 2025'; a month or a year keeps its precision."""
    parts = date.split("-")
    month = calendar.month_name[int(parts[1])] if len(parts) > 1 else ""
    return " ".join(x for x in (str(int(parts[2])) if len(parts) > 2 else "", month, parts[0]) if x)


def build() -> tuple[list[dict], list[dict], list[str]]:
    """Write m6_from_intro.csv and m6_roles.csv; return their rows and any warnings."""
    products = {r["product_id"]: r for r in read_csv(REPO / "data" / "products.csv")}
    countries = {r["iso3"]: r for r in read_csv(REPO / "data" / "countries.csv")}
    brand = {pid: r["brand_name"] for pid, r in products.items()}
    sources = {r["source_id"] for r in read_csv(REPO / "data" / "sources.csv")}
    intro = {(r["iso3"], r["who_vaccine"]): r for r in read_csv(EXTRACTED / "who_intro_pilot.csv")}
    named = named_brands()
    received = brands_received(countries, brand, named)
    approved = {r["product_id"]: r["date"][:4] for r in read_csv(REPO / "data" / "milestones.csv")
                if r["milestone_code"] == "M1" and r["status"] == "found"}
    not_needed = {(r["iso3"], r["who_vaccine"]): r for r in read_csv(NOT_NEEDED)}

    events, problems = {}, []
    for e in read_csv(EVENTS):
        key = (e["product_id"], e["iso3"])
        if e["product_id"] not in products or e["iso3"] not in countries:
            problems.append(f"{key}: not a pilot pair")
        if e["event"] not in ROLES_FOUND:
            problems.append(f"{key}: unknown event {e['event']!r}")
        if not re.fullmatch(DATE_FORMAT.get(e["date_precision"], "x"), e["date"]):
            problems.append(f"{key}: date {e['date']!r} does not match precision {e['date_precision']!r}")
        if e["source_id"] not in sources:
            problems.append(f"{key}: source {e['source_id']!r} is not in data/sources.csv")
        if key in events:
            problems.append(f"{key}: more than one event")
        events[key] = e
    if problems:
        raise SystemExit("m6_events.csv problems:\n  " + "\n  ".join(problems))
    with_event = {(iso3, WHO_INTRO_NAME[pid]) for pid, iso3 in events}
    for key, r in named.items():
        if key[0] not in countries or key[1] not in TYPE_LABEL or r["source_id"] not in sources or not r["evidence"]:
            problems.append(f"{key}: unknown country, vaccine or source, or no evidence")
        if r["product_id"] and brand.get(r["product_id"]) != r["brand"]:
            problems.append(f"{key}: {r['brand']!r} is not the brand name of {r['product_id']!r}")
        if not r["product_id"] and not re.fullmatch(DATE_FORMAT.get(r["date_precision"], "x"), r["introduced"]):
            problems.append(f"{key}: no date for the introduction of {r['brand']}")
        firsts = {pid for (pid, iso3), e in events.items()
                  if (iso3, WHO_INTRO_NAME[pid]) == key and e["event"] == "first_introduction"}
        if firsts - {r["product_id"]}:
            problems.append(f"{key}: m6_events.csv has the introduction with {sorted(firsts)}, not with {r['brand']}")
    if problems:
        raise SystemExit("vaccine_brand_by_country.csv problems:\n  " + "\n  ".join(problems))
    for key, r in not_needed.items():
        w = intro.get(key, {})
        if key[0] not in countries or key[1] not in TYPE_LABEL or r["source_id"] not in sources:
            problems.append(f"{key}: unknown country, vaccine or source")
        if key in with_event or key in named or w.get("first_year_partial") or w.get("first_year_national"):
            problems.append(f"{key}: the country has introduced this vaccine, so remove the row")
    if problems:
        raise SystemExit("vaccine_not_needed.csv problems:\n  " + "\n  ".join(problems))

    rows, roles, warnings = [], [], []
    for pid in products:
        who_name = WHO_INTRO_NAME[pid]
        label = TYPE_LABEL[who_name]
        for iso3, country in countries.items():
            w = intro.get((iso3, who_name), {})
            partial, national = w.get("first_year_partial", ""), w.get("first_year_national", "")
            through = w.get("data_through", "")
            first_year = min((int(y) for y in (partial, national) if y), default=None)
            who_text = (f"WHO introduction data for {iso3} {who_name}: first partial year {partial or 'none'}, "
                        f"first national year {national or 'none'}, data through {through or 'unknown'}.")
            firsts = [(ev["date"], brand[p]) for (p, c), ev in events.items()
                      if c == iso3 and WHO_INTRO_NAME[p] == who_name and ev["event"] == "first_introduction"]
            got = received.get((iso3, who_name), {})
            got_text = ", ".join(f"{b} (first {d})" for b, d in sorted(got.items(), key=lambda kv: kv[1])) or "none"
            row = {"product_id": pid, "iso3": iso3, "milestone_code": "M6"}
            e = events.get((pid, iso3))
            country_brand = named.get((iso3, who_name))
            if e:
                role = e["event"]
                row.update(date=e["date"], date_precision=e["date_precision"], status="found",
                           source_id=e["source_id"], evidence=e["evidence"], confidence=e["confidence"],
                           notes=" ".join(x for x in (
                               {"first_introduction": f"First introduction of {label} in {country['name']}.",
                                "switch": f"Switch to {brand[pid]}, not the first {label} in {country['name']}.",
                                "addition": f"{brand[pid]} added alongside another {label} brand."}[role],
                               e["notes"], f"Brand: {e['brand_basis']}.", who_text) if x))
                year = int(e["date"][:4])
                if role == "first_introduction" and first_year and abs(year - first_year) > 1:
                    warnings.append(f"{pid} {iso3}: event year {year}, WHO first year {first_year}")
                if role == "first_introduction" and not first_year:
                    warnings.append(f"{pid} {iso3}: first introduction but WHO reports none")
            elif (iso3, who_name) in not_needed:
                role = "not_needed"
                why = not_needed[(iso3, who_name)]
                row.update(date="", date_precision="", status="not_applicable", source_id=why["source_id"],
                           evidence=why["evidence"], confidence="medium",
                           notes=f"Not needed: {why['reason']} So {country['name']} does not count as waiting "
                                 f"for a {label}.")
            elif country_brand and not country_brand["product_id"]:
                role = "other_brand"
                row.update(date="", date_precision="", status="not_applicable", source_id=country_brand["source_id"],
                           evidence=country_brand["evidence"], confidence=country_brand["confidence"],
                           notes=" ".join(x for x in (
                               f"Other brand: {country['name']} introduced {label} with {country_brand['brand']}, not "
                               f"{brand[pid]} ({spoken_date(country_brand['introduced'])}).",
                               country_brand["notes"], who_text) if x))
            elif first_year is None and not firsts:
                role = "not_introduced"
                extra = ""
                if brand[pid] in got:
                    extra = (f" {brand[pid]} was delivered once or more (first {got[brand[pid]]}), "
                             f"outside a routine introduction.")
                row.update(date="", date_precision="", status="not_applicable", source_id="who_intro_raw",
                           evidence=who_text, confidence="medium",
                           notes=f"Not introduced: {country['name']} reported no {label} introduction to WHO "
                                 f"through {through}. The lag is still open.{extra}")
            else:
                intro_brands = [b for _, b in sorted(firsts)]
                intro_year = min(d for d, _ in firsts)[:4] if firsts else first_year
                if brand[pid] in got and first_year:
                    role = "needs_review"
                    row.update(date="", date_precision="", status="not_found", source_id="who_intro_raw",
                               evidence=who_text, confidence="low",
                               notes=f"{brand[pid]} was delivered (first {got[brand[pid]]}) but no introduction "
                                     f"record has been found. Shipments: {got_text}.")
                    warnings.append(f"{pid} {iso3}: delivered but no event; add one to m6_events.csv")
                elif not got and (iso3, who_name) not in with_event:
                    role = "brand_unknown"
                    late = (f" {brand[pid]} was first approved in {approved[pid]}, so it was not the first brand "
                            "there, but the country may use it now." if approved.get(pid, "") > str(intro_year) else "")
                    row.update(date="", date_precision="", status="not_found", source_id="who_intro_raw",
                               evidence=f"{who_text} Brands in the 2016-2026 shipment reports: none.",
                               confidence="low",
                               notes=f"Brand not known: {country['name']} introduced {label} in {intro_year}, but the "
                                     "Atlas has no record of the brand yet. The shipment reports cover only supplies "
                                     f"through Gavi, and list no {label} for {country['name']}.{late}")
                else:
                    role = "other_brand"
                    with_brand = (" with " + " and ".join(intro_brands) if intro_brands else
                                  f" with another brand ({', '.join(sorted(got))} in the shipment reports)" if got
                                  else " with another brand")
                    delivered = (f". {brand[pid]} was delivered once or more (first {got[brand[pid]]}), outside a "
                                 "routine introduction." if brand[pid] in got else
                                 f" and received no {brand[pid]} in the 2016-2026 shipment reports.")
                    row.update(date="", date_precision="", status="not_applicable", source_id="who_intro_raw",
                               evidence=f"{who_text} Brands in the 2016-2026 shipment reports: {got_text}.",
                               confidence="medium",
                               notes=f"Other brand: {country['name']} introduced {label} in {intro_year}{with_brand}{delivered}")
            rows.append(row)
            roles.append({"product_id": pid, "iso3": iso3, "vaccine_type": who_name, "role": role,
                          "m6_date": row["date"], "who_first_year": first_year or "",
                          "who_first_national_year": national, "brands_received_2016_2026": got_text})

    write_csv(EXTRACTED / "m6_from_intro.csv", MILESTONE_FIELDS, rows)
    write_csv(EXTRACTED / "m6_roles.csv", list(roles[0]), roles)
    return rows, roles, warnings


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="append missing rows to data/milestones.csv")
    args = ap.parse_args()

    rows, roles, warnings = build()
    if args.apply:
        added, skipped = append_to_milestones(rows)
        print(f"appended {added} rows to data/milestones.csv ({skipped} already there, left untouched)")
    print(f"{len(rows)} M6 rows written")
    for key, n in sorted(collections.Counter((r["role"]) for r in roles).items()):
        print(f"   {key}: {n}")
    for w in warnings:
        print("warning:", w, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
