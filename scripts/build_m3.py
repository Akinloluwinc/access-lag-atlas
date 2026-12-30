"""Derive national registration (M3) rows from the six national registers, in
the milestones.csv layout.

Inputs
  data/extracted/register_pilot_vaccines.csv   from check_registers.py (run that first)
  data/checks/register_check.csv               what each register's date means
  data/checks/gha_register_searches.csv        which names were searched in Ghana's register
  sources/registers/NGA/<snapshot>/announcements/nafdac_r21_press_briefing.html
  data/products.csv, data/milestones.csv (read only)

Output
  data/extracted/m3_from_registers.csv         one row per pilot vaccine and country

M3 is the FIRST national registration. A register entry only gives that date
if check_registers.py judged its date to be a first registration:

  found, high     Rwanda, for a vaccine that WHO prequalified after Rwanda FDA
                  began registering (2021): it cannot have been approved under
                  the earlier system
  found, medium   Rwanda, older vaccines: first registration by Rwanda FDA, but
                  an earlier approval, before the authority existed, cannot be
                  ruled out
                  Nigeria, six-digit numbers: the date the number was first
                  issued, but the product may have held an earlier number
                  Nigeria, R21: date of NAFDAC's own announcement; the product
                  is not in the Greenbook
  not_found       not listed, or listed only with the date of its current
                  five-year licence (Nigeria, four-digit numbers). A renewal
                  date is never written as M3: it would turn into a false lag.
                  It is kept in the evidence and notes as an upper bound, the
                  way a delivery that predates the shipment records is handled

Zimbabwe, Tanzania and Uganda show the first registration itself (their rows
for the first eight vaccines were typed from the registers before this script
covered them; it reproduces those dates and writes the rows of any product
added since):

  found, high     Zimbabwe: Date Registered, when its year equals the year in
                  the registration number. Tanzania: the certificate date, when
                  its year equals the year in the certificate number (the first
                  licence cycle). Uganda: the registration date, when the two
                  editions held agree on it
  found, medium   Tanzania, renewed products: only the year, read from the
                  certificate number. Uganda: a date that rests on one edition,
                  or on which the editions differ (the earlier one is used)
  not_found       not listed

Ghana's register gives no M3 date at all. It shows no registration number and
drops a product when its registration expires, so a date in it cannot be shown
to be the first registration; every Ghana row from the register is not_found,
with what the register shows kept in the evidence. A product is only called
"not listed" if its name was actually searched (gha_register_searches.csv).
Ghana's R21 date comes from FDA Ghana's evaluation report, added separately.

With --apply the rows are also appended to data/milestones.csv. Existing lines
are kept byte for byte; a product, country and milestone that already has a
row there is skipped, never overwritten.

Usage: python3 scripts/build_m3.py [--apply]
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import html
import io
import pathlib
import re

REPO = pathlib.Path(__file__).resolve().parent.parent
EXTRACTED = REPO / "data" / "extracted"
REGISTERS = REPO / "sources" / "registers"
MILESTONE_FIELDS = ["product_id", "iso3", "milestone_code", "date", "date_precision", "status",
                    "source_id", "evidence", "confidence", "notes"]
RWANDA_FDA_FIRST_YEAR = 2021  # earliest registration date in the register; the authority was set up in 2018

SOURCES = {
    "NGA": {"publisher": "NAFDAC (Nigeria)", "title": "NAFDAC Greenbook: registered product database",
            "url": "https://greenbook.nafdac.gov.ng/", "prefix": "nafdac_greenbook"},
    "RWA": {"publisher": "Rwanda Food and Drugs Authority", "title": "List of registered pharmaceutical products",
            "url": "https://monitoring.rwandafda.gov.rw/register/hmdr/", "prefix": "rwanda_fda_register"},
    "GHA": {"publisher": "Food and Drugs Authority, Ghana",
            "title": "Products register: search results and detail views for the pilot vaccine names",
            "url": "https://verifypermit.fdaghana.gov.gh/publicsearch", "prefix": "fda_ghana_register",
            "access_method": "pages printed to PDF by the project owner in a browser (the site's certificate had "
                             "expired, so scripts did not read it); read by scripts/extract_gha_register.py"},
}
# Registers that show the first registration itself.
DATED = {
    "ZWE": {"prefix": "mcaz_register", "label": "Date Registered"},
    "TZA": {"prefix": "tmda_register", "label": "certificate_issue_date"},
    "UGA": {"prefix": "nda_uga_register", "label": "REGISTRATION DATE"},
}
ORDER = ["ZWE", "TZA", "UGA", "NGA", "RWA", "GHA"]
BRIEFING = {"file": "announcements/nafdac_r21_press_briefing.html", "product_id": "r21", "iso3": "NGA",
            "url": "https://nafdac.gov.ng/?p=7742", "publisher": "NAFDAC (Nigeria)",
            "title": "Press briefing by the Director-General on the regulatory approval of R21 malaria vaccine"}


def read_csv(path: pathlib.Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def source_id(iso: str, snapshot: str) -> str:
    return f"{SOURCES[iso]['prefix']}_{snapshot.replace('-', '_')}"


def describe(entry: dict, field: str) -> str:
    parts = [entry["brand"], entry["registration_no"], f"{field} {entry['date_field']}",
             f"expiry {entry['expiry']}" if entry["expiry"] else "", entry["holder"],
             f"manufacturer {entry['manufacturer']}" if entry["manufacturer"] else ""]
    return " | ".join(p for p in parts if p)


def read_briefing(snapshot_dir: pathlib.Path) -> dict | None:
    """Release date and approval sentence from NAFDAC's R21 press briefing, read from the saved page."""
    path = snapshot_dir / BRIEFING["file"]
    if not path.exists():
        return None
    page = path.read_text(encoding="utf-8", errors="replace")
    released = re.search(r"Released:</span>\s*<time>([^<]+)</time>", page)
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))
    sentence = re.search(r"is granting registration approval for R21 Malaria Vaccine[^.]*\. Ltd\. \(SIIPL\)", text)
    if not released or not sentence:
        return None
    date = dt.datetime.strptime(released.group(1).strip(), "%B %d, %Y").date().isoformat()
    return {"date": date, "quote": sentence.group(0), "released": released.group(1).strip()}


def ghana_searches(snapshot: str) -> dict[str, list[str]]:
    """Per pilot product, the search terms that were tried in Ghana's register for it."""
    from check_registers import BRANDS
    path = REPO / "data" / "checks" / "gha_register_searches.csv"
    terms = sorted({r["search_term"] for r in read_csv(path) if r["snapshot"] == snapshot}) if path.exists() else []
    # a term counts for a product if it matches the product's brand pattern, or the pattern's words match it
    extra = {"menafrivac": r"meningococcal a", "r21": r"malaria", "mosquirix": r"malaria"}
    out = {}
    for pid, pattern in BRANDS.items():
        out[pid] = [t for t in terms if re.search(pattern, t, re.I) or (pid in extra and re.fullmatch(extra[pid], t, re.I))]
    return out


def uga_editions() -> dict[str, dict[str, dict]]:
    """{edition: {registration number: row}} for every Uganda edition read by extract_uga_register.py."""
    out = {}
    for path in sorted(EXTRACTED.glob("uga_register_*.csv")):
        out[path.stem.replace("uga_register_", "")] = {r["reg_no"]: r for r in read_csv(path)}
    return out


def rows_dated(iso: str, products: list[dict], entries: list[dict], check: dict) -> list[dict]:
    """M3 rows for a register whose date, or registration number, gives the first registration."""
    from check_registers import is_product
    snapshot, label = check["snapshot"], DATED[iso]["label"]
    sid = f"{DATED[iso]['prefix']}_{snapshot.replace('-', '_')}"
    editions = uga_editions() if iso == "UGA" else {}
    older = [e for e in editions if e != snapshot]
    by_product = collections.defaultdict(list)
    for e in entries:
        by_product[e["product_id"]].append(e)
    out = []
    for p in products:
        pid = p["product_id"]
        row = {"product_id": pid, "iso3": iso, "milestone_code": "M3", "date": "", "date_precision": "",
               "status": "not_found", "source_id": sid, "evidence": "", "confidence": "medium", "notes": ""}
        # year of first registration: from the number where it carries one, otherwise from the date
        listed = sorted(by_product.get(pid, []), key=lambda e: (e["number_year"] or e["date_field"][:4], e["date_field"]))
        if not listed:
            if iso == "UGA":
                gone = [(ed, r) for ed in sorted(older, reverse=True) for r in editions[ed].values()
                        if is_product(pid, {"brand": r["name"], "holder": r["license_holder"], "manufacturer": r["manufacturer"]})]
                dated = [(ed, r) for ed, r in gone if len(r["registration_date"]) == 10]
                if dated:
                    # registered once, no longer listed: the first registration still happened
                    ed, r = min(dated, key=lambda x: x[1]["registration_date"])
                    row.update(date=r["registration_date"], date_precision="day", status="found",
                               source_id=f"{DATED[iso]['prefix']}_{ed.replace('-', '_')}",
                               evidence=f"{r['name']} | {r['reg_no']} | {r['license_holder']} | {label} "
                                        f"{r['registration_date_raw']} ({ed} edition)")
                    row["notes"] = (f"Listed in the {ed} edition but not in the {snapshot} edition, so the registration "
                                    "lapsed or was withdrawn in between and the date rests on one edition.")
                elif gone:
                    row["notes"] = (f"Not in the {snapshot} edition, but an earlier edition lists it without a full date: "
                                    + "; ".join(f"{r['name']} {r['reg_no']} ({ed} edition)" for ed, r in gone) + ".")
                else:
                    row["notes"] = (f"Not listed in the {' or '.join(older + [snapshot])} editions of the register. May be "
                                    "unregistered or used under a waiver; not yet determined. The newest edition held is "
                                    f"{snapshot}, so a later registration would not show.")
            else:
                row["notes"] = (f"Not listed in the register snapshot of {snapshot}. May be unregistered, lapsed, or used "
                                "under a waiver; not yet determined.")
            out.append(row)
            continue
        first, others = listed[0], listed[1:]
        name = " | ".join(x for x in (first["brand"], first["generic"]) if x)
        brand_note = ("" if re.search(re.escape(p["brand_name"]).replace("\\-", "[ -]?"), first["brand"], re.I) else
                      f" The register does not print the brand name {p['brand_name']}; the entry is matched on the "
                      f"generic name and the holder ({first['holder']}).")
        also = ("" if not others else " Other entries: " + "; ".join(
            f"{e['brand']} {e['registration_no']} ({e['number_year'] or e['date_field']})" if iso == "TZA" and
            e["number_year"] != e["date_field"][:4] else f"{e['brand']} {e['registration_no']} {e['date_field']}"
            for e in others) + ".")
        if iso == "UGA":
            raw = {ed: rows[first["registration_no"]] for ed, rows in editions.items() if first["registration_no"] in rows}
            dates = {ed: r["registration_date"] for ed, r in raw.items() if r["registration_date"]}
            date = min(dates.values(), key=lambda d: d[:4])if len({d[:4] for d in dates.values()}) > 1 else dates[snapshot]
            year_only = len(date) == 4
            printed = "; ".join(f"{raw[ed]['registration_date_raw']} ({ed} edition)" for ed in sorted(dates, reverse=True))
            row.update(date=date, date_precision="year" if year_only else "day", status="found",
                       evidence=f"{name} | {first['registration_no']} | {first['holder']} | {label} {printed}")
            placeholder = "1 July is the register's placeholder for records where only the year is known. " if year_only else ""
            if len(dates) == 1:
                row["notes"] = (f"{placeholder}Not in the {' or '.join(older)} edition, so the date rests on one edition.")
            elif len(set(dates.values())) == 1:
                row["confidence"] = "high"
                row["notes"] = f"{placeholder}Both editions agree."
            elif len({d[:4] for d in dates.values()}) == 1:
                row["notes"] = (f"{placeholder}The editions agree on the year but print different days; the {snapshot} "
                                "edition is used. Across the register its dates run a few days before the older "
                                "edition's, which fits a decision date against a certificate date.")
            else:
                row["notes"] = (f"{placeholder}Conflict: the editions give different years for the same number. The "
                                "earlier year is used because the method takes the first registration.")
        elif first["number_year"] and first["date_field"][:4] == first["number_year"]:
            row.update(date=first["date_field"], date_precision="day", status="found", confidence="high",
                       evidence=f"{name} | {first['registration_no']} | {label} {first['date_field']} | {first['holder']}")
            row["notes"] = ("" if iso == "ZWE" else
                            "Issue year matches the registration number year, so this is the first registration.")
        elif first["number_year"]:
            row.update(date=first["number_year"], date_precision="year", status="found",
                       evidence=f"{name} | {first['registration_no']} | {label} {first['date_field']} | {first['holder']}")
            row["notes"] = ("Year read from the registration number. The date shown is the current licence cycle.")
        else:
            row["evidence"] = f"{name} | {first['registration_no']} | {label} {first['date_field']} | {first['holder']}"
            row["notes"] = ("Listed, but the registration number carries no year, so the date cannot be shown to be the "
                            "first registration.")
        row["notes"] = (row["notes"] + brand_note + also).strip()
        out.append(row)
    return out


def rows_for(iso: str, products: list[dict], entries: list[dict], check: dict, m2: dict) -> list[dict]:
    snapshot, field = check["snapshot"], check["date_field"]
    sid = source_id(iso, snapshot)
    by_product = collections.defaultdict(list)
    for e in entries:
        by_product[e["product_id"]].append(e)
    out = []
    for p in products:
        pid = p["product_id"]
        listed = sorted(by_product.get(pid, []), key=lambda e: e["date_field"])
        firsts = [e for e in listed if e["date_is"].startswith("first ")]
        row = {"product_id": pid, "iso3": iso, "milestone_code": "M3", "date": "", "date_precision": "",
               "status": "not_found", "source_id": sid, "evidence": "", "confidence": "medium", "notes": ""}
        if firsts:
            first, others = firsts[0], [e for e in listed if e is not firsts[0]]
            row.update(date=first["date_field"], date_precision="day", status="found", evidence=describe(first, field))
            also = ("" if not others else " Other entries: " + "; ".join(
                f"{e['brand']} {e['registration_no']} {e['date_field']}" for e in others) + ".")
            if iso == "RWA":
                new_product = m2.get(pid, "")[:4] >= str(RWANDA_FDA_FIRST_YEAR)
                row["confidence"] = "high" if new_product else "medium"
                row["notes"] = (("First registration by Rwanda FDA: the number is of the form issued since June 2025, "
                                 "which starts with the year of the application and has no serial to test against "
                                 "the date; every such entry is dated June 2025 or later and none is marked as a "
                                 "renewal. " if "application year" in first["date_is"] else
                                 "First registration by Rwanda FDA: registration numbers of this form rise with the date, "
                                 "and this date fits the numbers next to it. ") +
                                ("WHO prequalified the product after Rwanda FDA began registering, so it cannot "
                                 "have been approved under the earlier system." if new_product else
                                 f"Rwanda FDA was set up in 2018 and its register starts in {RWANDA_FDA_FIRST_YEAR}. A "
                                 "vaccine used in Rwanda before then came in without a registration in this register, "
                                 "so this date can be later than first delivery and introduction; an earlier approval "
                                 "by the Ministry of Health cannot be ruled out.") + also)
            else:
                brand_note = ("" if re.search(re.escape(p["brand_name"]).replace("\\-", "[ -]?"), first["brand"], re.I) else
                              f" The Greenbook does not print the brand name {p['brand_name']}; the entry is matched "
                              f"on the generic name and the manufacturer ({first['manufacturer'] or 'not shown'}).")
                row["notes"] = ("Date this registration number was first issued: six-digit NAFDAC numbers, issued since "
                                "late 2020, rise with the date, and this date fits the numbers next to it. The "
                                "Greenbook shows only current licences, so an earlier registration under an older "
                                "number or another holder cannot be ruled out; treat as the latest possible date of "
                                "first registration." + brand_note + also)
        elif listed and iso == "GHA":
            row["evidence"] = "; ".join(describe(e, field) for e in listed)
            late = [e for e in listed if e["date_is"].startswith("probably the current")]
            row["notes"] = (f"Registered (valid on {snapshot}), but the date of first registration cannot be told. Ghana's "
                            "register shows no registration number and drops a product when its registration expires, "
                            "so the Registration Date shown may be the current licence and is not used as M3. "
                            + ("The expiry is not a whole licence term after the date, which fits a renewal granted "
                               "late. " if late and len(listed) == 1 else
                               f"For {len(late)} of {len(listed)} entries the expiry is not a whole licence term after "
                               "the date, which fits a renewal granted late. " if late else
                               "The expiry is close to a whole term after the date, which fits a first registration "
                               "and an on-time renewal alike. ")
                            + f"First registration is no later than {listed[0]['date_field']}. FDA Ghana's own records "
                            "would be needed for the original date.")
        elif iso == "GHA":
            tried = ghana_searches(snapshot).get(pid, [])
            if tried:
                row["notes"] = (f"Not listed on {snapshot}: searching the register for "
                                + ", ".join(f'"{t}"' for t in tried) + " found no such product. Ghana's register "
                                "drops a product when its registration expires, so this does not show that it was "
                                "never registered.")
            else:
                row["notes"] = f"Not searched in the register pages saved on {snapshot}; nothing is known from the register."
        elif listed and iso == "RWA":
            row["evidence"] = "; ".join(describe(e, field) for e in listed)
            row["notes"] = ("Listed, but the register does not let the date be read as a first registration ("
                            + "; ".join(sorted({e["date_is"] for e in listed})) + "). First registration by Rwanda FDA "
                            f"is no later than {listed[0]['date_field']}.")
        elif listed:
            newest = listed[-1]
            row["evidence"] = "; ".join(describe(e, field) for e in listed)
            row["notes"] = (f"Registered, but the date of first registration is not public. The Greenbook shows the "
                            f"current five-year licence only (four-digit NAFDAC number, renewed), so the date is not "
                            f"used as M3. First registration is earlier than {listed[0]['date_field']}. "
                            f"NAFDAC's own records would be needed for the original date.")
            if len(listed) > 1:
                row["notes"] += f" {len(listed)} entries; the newest licence starts {newest['date_field']}."
        else:
            row["notes"] = (f"Not listed in the register snapshot of {snapshot}. May be unregistered, lapsed, or used "
                            "under a waiver; not yet determined.")
            if iso == "NGA":
                row["notes"] += " The Greenbook lists only entries whose status is Active or Ongoing Renewal."
        out.append(row)

    if iso == "NGA":
        briefing = read_briefing(REGISTERS / iso / snapshot)
        for row in out:
            if briefing and row["product_id"] == BRIEFING["product_id"] and row["status"] == "not_found" and not row["evidence"]:
                row.update(date=briefing["date"], date_precision="day", status="found",
                           source_id=f"nafdac_r21_briefing_{briefing['date'].replace('-', '_')}",
                           evidence=f"NAFDAC press briefing, released {briefing['released']}: \"NAFDAC ... "
                                    f"{briefing['quote']}\"",
                           confidence="medium",
                           notes="Date NAFDAC released its announcement that it was granting registration approval; "
                                 "the approval decision may be a few days earlier (the briefing reports a joint "
                                 "review session on 14 April). The briefing names Fidson Healthcare Ltd as marketing "
                                 f"authorisation holder. The product is not listed in the Greenbook snapshot of {snapshot}.")
    return out


def register_sources(checks: dict, used: set[str]) -> None:
    """Append the register snapshots to data/sources.csv if they are not there yet (existing lines untouched)."""
    path = REPO / "data" / "sources.csv"
    text = path.read_text(encoding="utf-8")
    header = text.split("\n")[0].split(",")
    have = {r["source_id"] for r in csv.DictReader(text.splitlines())}
    new = []
    for iso, meta in SOURCES.items():
        snap = checks[iso]["snapshot"]
        new.append({"source_id": source_id(iso, snap), "publisher": meta["publisher"], "title": meta["title"],
                    "url": meta["url"], "retrieved_on": snap,
                    "access_method": meta.get("access_method", "script download (scripts/fetch_registers.py)"),
                    "archived_copy": f"sources/registers/{iso}/{snap}/"})
    snap = checks["NGA"]["snapshot"]
    for sid in sorted(used):
        if sid.startswith("nafdac_r21_briefing_"):
            new.append({"source_id": sid, "publisher": BRIEFING["publisher"], "title": BRIEFING["title"],
                        "url": BRIEFING["url"], "retrieved_on": snap,
                        "access_method": "script download (scripts/fetch_registers.py)",
                        "archived_copy": f"sources/registers/NGA/{snap}/{BRIEFING['file']}"})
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
    have = {(r["product_id"], r["iso3"], r["milestone_code"]) for r in csv.DictReader(io.StringIO(text))}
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


def rows_expanded(iso: str, products: list[dict], kes_rows: list[dict]) -> list[dict]:
    """Build M3 rows for expanded vaccine countries (COD, BFA, ZMB, MOZ, KEN, ETH, SEN)."""
    out = []
    by_pid = collections.defaultdict(list)
    for r in kes_rows:
        if r["iso3"] == iso:
            by_pid[r["product_id"]].append(r)

    source_map = {
        "ETH": "efda_eth_register_2026_12_19",
        "KEN": "ppb_ken_register_2026_12_19",
        "SEN": "arp_sen_register_2026_12_19",
        "BFA": "anrp_bfa_register_2026_12_12",
        "COD": "vax_register_unavailable_2026_12_22",
        "ZMB": "vax_register_unavailable_2026_12_22",
        "MOZ": "vax_register_unavailable_2026_12_22",
        "ZAF": "sahpra_zaf_register_2026_12_22",
        "BWA": "bomra_bwa_register_2026_12_22",
        "CMR": "dpml_cmr_register_2026_12_22",
        "MWI": "vax_register_unavailable_2026_12_22",
        "CIV": "vax_register_unavailable_2026_12_22",
        "NAM": "vax_register_unavailable_2026_12_22",
        "SWZ": "vax_register_unavailable_2026_12_22",
        "IND": "vax_register_unavailable_2026_12_22",
        "IDN": "vax_register_unavailable_2026_12_22",
        "PHL": "vax_register_unavailable_2026_12_22",
        "BGD": "vax_register_unavailable_2026_12_22",
        "PAK": "vax_register_unavailable_2026_12_22",
        "VNM": "vax_register_unavailable_2026_12_22",
        "BRA": "bra_anvisa_meds_2026_12_23",
        "PER": "vax_register_unavailable_2026_12_22",
        "COL": "vax_register_unavailable_2026_12_22",
        "MEX": "mex_cofepris_register_2026_12_28",
        "ARG": "vax_register_unavailable_2026_12_22",
        "EGY": "vax_register_unavailable_2026_12_22",
        "MAR": "vax_register_unavailable_2026_12_22",
        "THA": "tha_fda_vaccine_spc_2026_12_29",
        "NPL": "vax_register_unavailable_2026_12_22",
        "KHM": "vax_register_unavailable_2026_12_22",
        "LKA": "lka_nmra_valid_reg_2026_12_29",
        "AGO": "vax_register_unavailable_2026_12_22",
        "BEN": "ben_abmed_register_2026_12_30",
        "MLI": "mli_dpm_nomenclature_2026_12_30",
        "NER": "vax_register_unavailable_2026_12_22",
        "SLE": "sle_pbsl_regprods_2026_12_30",
    }
    sid = source_map[iso]

    # Wave 1, 2, 3A, 3B & 3C live-archived national registers (ZAF, BWA, CMR, BRA, MEX, THA, BEN, MLI, SLE)
    if iso in ("ZAF", "BWA", "CMR", "BRA", "MEX", "THA", "BEN", "MLI", "SLE"):
        import registers_wave1 as w1reg
        import registers_wave2 as w2reg
        import registers_wave3a as w3areg
        import registers_wave3b as w3breg
        import registers_wave3c as w3creg
        from check_registers import BRANDS
        snaps = sorted(p for p in (REGISTERS / iso).iterdir() if p.is_dir())
        loader = {"ZAF": w1reg.load_zaf, "BWA": w1reg.load_bwa, "CMR": w1reg.load_cmr, "BRA": w2reg.load_bra, "MEX": w3areg.load_mex, "THA": w3breg.load_tha_vaccines, "BEN": w3creg.load_ben, "MLI": w3creg.load_mli, "SLE": w3creg.load_sle}[iso]
        entries = loader(snaps[-1])
        for p in products:
            pid = p["product_id"]
            pat = BRANDS[pid]
            row = {
                "product_id": pid,
                "iso3": iso,
                "milestone_code": "M3",
                "date": "",
                "date_precision": "",
                "status": "not_found",
                "source_id": sid,
                "evidence": "",
                "confidence": "medium",
                "notes": "",
            }
            hits = []
            excluded_5d = []
            for e in entries:
                blob = re.sub(r"\s*,\s*", " ", f"{e['brand']} {e['ingredients']}")
                if re.search(pat, blob, re.I):
                    # Exclude ROTAVAC 5 DROPS / ROTAVAC 5D (separate WHO listing, DEC-2026-12-22-07)
                    if pid == "rotavac" and re.search(r"5\s*d\b|5\s*drops", blob, re.I):
                        excluded_5d.append(e)
                        continue
                    # Avoid matching non-vaccine 'r21' substring in unrelated medicines
                    if pid == "r21" and not re.search(r"malaria|cyvac|matrix", blob, re.I):
                        continue
                    hits.append(e)
            dated = [h for h in hits if h["date"]]
            dated.sort(key=lambda h: (h["date"] if len(h["date"]) > 4 else h["date"] + "-01-01", h["registration_no"]))
            if dated:
                h = dated[0]
                prec = h["date_precision"]
                conf = "high" if prec == "day" else "medium"
                ev = f"{h['brand']} | {h['registration_no']} | {h['date_shown']} | {h['holder']}"
                note = f"Earliest of {len(dated)} dated register entr{'y' if len(dated) == 1 else 'ies'} in {iso} national register."
                if prec == "year":
                    if iso == "MEX":
                        note += " Year read from COFEPRIS registration number M<YYYY> (2001-2013 PDFs and index listing omit Vigencia day)."
                    elif iso == "THA":
                        note += " Year converted from Thai FDA Buddhist Era '/YY' suffix (CE = 1957 + YY); active-only vaccine SPC list so row carries upper_bound."
                    elif iso == "BEN":
                        note += " Year read from ABMed N°AMM (AMM_/AC_ rho=0.9908; legacy /YY rho=0.9189; expired entries retained)."
                    elif iso == "MLI":
                        note += " Year read from DPM N° VISA (99.2% multiples of 5; lapsed_dropped=true so row carries upper_bound)."
                    else:
                        note += " Year read from registration/AMM number because displayed date is a renewal."
                row.update(date=h["date"], date_precision=prec, status="found", evidence=ev, confidence=conf, notes=note)
            elif excluded_5d:
                h = excluded_5d[0]
                row["evidence"] = f"{h['brand']} | {h['registration_no']} | {h['date_shown']} | {h['holder']}"
                row["notes"] = f"{iso} register lists {h['brand']} ({h['registration_no']}), a separate liquid formulation (ROTAVAC 5D) excluded from rotavac per DEC-2026-12-22-07."
            else:
                row["notes"] = f"Not listed in the saved {iso} national register snapshot ({snaps[-1].name})."
            out.append(row)
        return out

    for p in products:
        pid = p["product_id"]
        row = {
            "product_id": pid,
            "iso3": iso,
            "milestone_code": "M3",
            "date": "",
            "date_precision": "",
            "status": "not_found",
            "source_id": sid,
            "evidence": "",
            "confidence": "low",
            "notes": "",
        }
        if iso == "ETH":
            hits = by_pid.get(pid, [])
            # Per methodology, Rotavac 5D is a separate WHO listing and not counted as rotavac
            usable = [
                h for h in hits
                if not (pid == "rotavac" and "5d" in (h.get("name") or "").lower())
            ]
            firm = [h for h in usable if h.get("first_registration")]
            upper = [h for h in usable if h.get("latest_possible_registration")]
            if firm:
                h = min(firm, key=lambda x: x["first_registration"])
                row.update(
                    date=h["first_registration"],
                    date_precision="day",
                    status="found",
                    evidence=f"{h['name']} | {h['registration_no']} | {h['entry_kind']} approved {h['date_shown']} | expiry {h['expiry']} | {h['holder']}",
                    confidence="medium",
                    notes=h["reading"],
                )
            elif upper:
                h = min(upper, key=lambda x: x["latest_possible_registration"])
                row.update(
                    date=h["latest_possible_registration"],
                    date_precision="day",
                    status="found",
                    evidence=f"{h['name']} | {h['registration_no']} | {h['entry_kind']} approved {h['date_shown']} | expiry {h['expiry']} | {h['holder']}",
                    confidence="medium",
                    notes=h["reading"],
                )
            else:
                listed = [h for h in hits if h.get("entry_kind") != "not_listed"]
                if listed:
                    h = listed[0]
                    row["evidence"] = f"{h['name']} | {h['registration_no']} | {h['entry_kind']} approved {h['date_shown']} | {h['holder']}"
                    if pid == "rotavac":
                        row["notes"] = "Ethiopia EFDA lists ROTAVAC 5D (10765/NMR/2023), a separate WHO-prequalified liquid formulation not counted as Rotavac."
                    else:
                        row["notes"] = h["reading"]
                else:
                    row["notes"] = "Not listed on Ethiopia EFDA's eRIS register of licences in force (snapshot 2026-12-19)."
        elif iso in ("KEN", "SEN"):
            hits = by_pid.get(pid, [])
            listed = [h for h in hits if h.get("entry_kind") != "not_listed"]
            if listed:
                h = listed[0]
                row["evidence"] = f"{h['name']} | {h['registration_no']} | {h['holder']}" + (f" | last renewal {h['date_shown']}" if h.get("date_shown") else "")
                row["notes"] = h["reading"]
            else:
                row["notes"] = hits[0]["reading"] if hits else f"Not listed on {iso} register snapshot."
        elif iso == "BFA":
            row["notes"] = "Burkina Faso ANRP list (saved 2026-12-12) shows current licence year and expiry only, never first-registration dates."
        else:
            row["notes"] = f"No machine-readable public national register with first-registration dates archived for {iso} yet."
        out.append(row)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="append the rows to data/milestones.csv")
    args = parser.parse_args()

    products = read_csv(REPO / "data" / "products.csv")
    all_countries = [r["iso3"] for r in read_csv(REPO / "data" / "countries.csv")]
    checks = {r["iso3"]: r for r in read_csv(REPO / "data" / "checks" / "register_check.csv")}
    entries = read_csv(EXTRACTED / "register_pilot_vaccines.csv")
    kes_path = REPO / "data" / "checks" / "vaccine_registers_ken_eth_sen.csv"
    kes_rows = read_csv(kes_path) if kes_path.exists() else []
    m2 = {r["product_id"]: r["date"] for r in read_csv(REPO / "data" / "milestones.csv")
          if r["milestone_code"] == "M2" and r["status"] == "found"}
    missing = [iso for iso in ORDER if iso not in checks]
    if missing:
        raise SystemExit(f"no register check for {', '.join(missing)}; run scripts/check_registers.py first")

    out = []
    for iso in ORDER:
        mine = [e for e in entries if e["iso3"] == iso]
        out += rows_dated(iso, products, mine, checks[iso]) if iso in DATED else rows_for(iso, products, mine, checks[iso], m2)
    extra_order = [iso for iso in all_countries if iso not in ORDER]
    for iso in extra_order:
        out += rows_expanded(iso, products, kes_rows)
    full_order = ORDER + extra_order
    order = [p["product_id"] for p in products]
    out.sort(key=lambda r: (full_order.index(r["iso3"]), order.index(r["product_id"])))
    with (EXTRACTED / "m3_from_registers.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=MILESTONE_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(out)

    register_sources(checks, {r["source_id"] for r in out})
    if args.apply:
        added, skipped = append_to_milestones(out)
        print(f"appended {added} rows to data/milestones.csv ({skipped} already there, left untouched)")

    in_file = {(r["product_id"], r["iso3"]): r for r in read_csv(REPO / "data" / "milestones.csv")
               if r["milestone_code"] == "M3"}
    for r in out:
        kept = in_file.get((r["product_id"], r["iso3"]))
        other = (f"   (milestones.csv has {kept['status']} {kept['date']} from {kept['source_id']})"
                 if kept and (kept["status"], kept["date"], kept["source_id"]) != (r["status"], r["date"], r["source_id"])
                 else "")
        print(f"  {r['iso3']} {r['product_id']:<11} {r['status']:<9} {r['date'] or '-':<10} {r['confidence']}{other}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
