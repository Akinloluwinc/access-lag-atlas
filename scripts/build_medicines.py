"""Build milestones M1 to M5 for the medicines slice from the raw public files.

A product is a medicine in one formulation from any maker (data/medicines/
products.csv); each milestone is the first time ANY version reached it.

  M1  first stringent approval     earliest of an FDA approval, an FDA tentative
                                   approval and an EMA marketing authorisation
                                   (Drugs@FDA files, EMA medicines table)
  M2  WHO prequalification         earlier of the first WHO prequalification and the
                                   first FDA tentative approval; both are kept in the
                                   evidence (WHO prequalified medicines list, Drugs@FDA)
  M3  first national registration  earliest dated entry in the national register saved
                                   for the vaccine pilot (Zimbabwe, Tanzania, Uganda,
                                   Rwanda, Nigeria), in the registers of Kenya and
                                   Ethiopia, or in WHO's list of registrations made
                                   through the collaborative procedure
  M4  first purchase order         earliest purchase order date in the Global Fund's
  M5  first delivery               transaction file, and earliest actual delivery date

What a date means differs by source, exactly as in the vaccine pilot, and the
script writes that down instead of smoothing it over:

  * Zimbabwe, Tanzania, Uganda: first registration (Tanzania to the year only).
  * Rwanda: first registration by Rwanda FDA, whose register starts in 2021. For a
    medicine first approved anywhere before 2021 the date is a latest-possible date.
  * Nigeria: only six-digit NAFDAC numbers carry the date the number was issued; it
    is a latest-possible date. Four-digit numbers show the current licence and are
    never written as M3.
  * Kenya and Ethiopia: registers of licences in force (five years), so a version
    registered earlier and since lapsed cannot be seen. Kenya's number carries the
    year it was issued; Ethiopia's says whether the entry is a new registration, a
    renewal or a variation, and only new registrations are used. Both are
    latest-possible dates unless the medicine was first approved anywhere after
    the register's earliest date. See scripts/registers_ken_eth_sen.py.
  * Senegal: the regulator's list gives authorisation numbers and some renewal
    dates, no first-authorisation date. It is quoted as evidence, never as M3.
  * WHO's collaborative-procedure list: a real registration date, but only for
    registrations made through that procedure, so also a latest-possible date
    unless a register confirms nothing came earlier.
  * Global Fund file: orders the Global Fund financed. Another buyer may have
    delivered earlier, so M4 and M5 are latest-possible dates.

Latest-possible dates are listed in data/medicines/milestone_caveats.csv
(upper_bound), which compute_med_lags.py reads.

Curated dates that no bulk file holds go in data/medicines/reference/
extra_milestones.csv; a row there replaces the generated row for the same
product, country and milestone.

Outputs (all regenerated on every run)
  data/medicines/extracted/who_pq_matches.csv, fda_matches.csv, ema_matches.csv
  data/medicines/extracted/register_matches.csv   every register entry matched to a product
  data/medicines/extracted/crp_matches.csv        every WHO-list registration matched
  data/medicines/extracted/bfa_matches.csv        Burkina Faso list entries (evidence only)
  data/medicines/extracted/sen_matches.csv        Senegal list entries (evidence only)
  data/medicines/extracted/gf_matched_transactions.csv, gf_first_dates.csv
  data/medicines/milestones.csv, milestone_caveats.csv, sources.csv

Usage: python3 scripts/build_medicines.py
"""
from __future__ import annotations

import collections
import csv
import datetime as dt
import gzip
import html
import io
import json
import re
import zipfile

import openpyxl

import check_registers
import in_force_registers
import registers_ken_eth_sen as newreg
import registers_wave1 as w1reg
import registers_wave2 as w2reg
import registers_wave3a as w3areg
from med_products import (EXTRACTED, MED, MILESTONE_FIELDS, REGISTERS, REPO, classify, countries,
                          full_snapshot, latest_snapshot, products, read_csv, write_csv)

csv.field_size_limit(10 ** 8)
MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}
RWANDA_FDA_FIRST_YEAR = 2021
UGANDA_EDITION = "2024-04"
GF_BOUND = ("The Global Fund file shows only orders it financed; another buyer (the United States programme, "
            "the government or a donation) may have ordered or delivered earlier.")


# ---------------------------------------------------------------- regulators (M1, M2)

def who_pq(snap) -> list[dict]:
    out = []
    with (snap / "who_pq_medicines.csv").open(newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            text = r["INN, Dosage Form and Strength"]
            pid, basis = classify(text)
            if not pid:
                continue
            m = re.match(r"\s*(\d{1,2})\s+([A-Za-z]{3})[a-z]*,?\s+(\d{4})", r["Date of Prequalification"] or "")
            date = f"{m.group(3)}-{MONTHS[m.group(2).title()]:02d}-{int(m.group(1)):02d}" if m else ""
            out.append({"product_id": pid, "match_basis": basis, "who_reference": r["WHO Reference Number"],
                        "description": text, "applicant": r["Applicant"], "basis_of_listing": r["Basis of Listing"],
                        "date_of_prequalification": date})
    return sorted(out, key=lambda r: (r["product_id"], r["date_of_prequalification"] or "9", r["who_reference"]))


def fda(snap) -> list[dict]:
    z = zipfile.ZipFile(snap / "drugsfda.zip")

    def table(name: str) -> list[dict]:
        return list(csv.DictReader(io.TextIOWrapper(z.open(name), encoding="latin-1"), delimiter="\t"))
    apps = {a["ApplNo"]: a for a in table("Applications.txt")}
    orig = collections.defaultdict(list)
    for s in table("Submissions.txt"):
        if s["SubmissionType"] == "ORIG" and s["SubmissionStatus"] in ("AP", "TA"):
            orig[s["ApplNo"]].append((s["SubmissionStatusDate"][:10], s["SubmissionStatus"]))
    out, seen = [], set()
    for p in table("Products.txt"):
        # strict: the FDA files always give strength and form, so an entry that only half fits is another product
        pid, basis = classify(p["ActiveIngredient"], p["Strength"], p["Form"], strict=True)
        if not pid or (pid, p["ApplNo"]) in seen or not orig.get(p["ApplNo"]):
            continue
        seen.add((pid, p["ApplNo"]))
        date, status = min(orig[p["ApplNo"]])
        app = apps.get(p["ApplNo"], {})
        out.append({"product_id": pid, "application": f"{app.get('ApplType', '')} {p['ApplNo']}".strip(),
                    "drug_name": p["DrugName"], "sponsor": app.get("SponsorName", ""),
                    "active_ingredient": p["ActiveIngredient"], "form": p["Form"], "strength": p["Strength"],
                    "status": {"AP": "approval", "TA": "tentative approval"}[status], "date": date})
    return sorted(out, key=lambda r: (r["product_id"], r["date"], r["application"]))


def ema(snap) -> list[dict]:
    names = collections.defaultdict(list)
    for r in read_csv(MED / "reference" / "ema_names.csv"):
        names[r["ema_medicine_name"]].append(r["product_id"])
    wb = openpyxl.load_workbook(snap / "ema_medicines.xlsx", read_only=True, data_only=True)
    rows = list(wb.worksheets[0].iter_rows(values_only=True))
    head = next(i for i, r in enumerate(rows) if r and r[0] == "Category")
    cols = {str(c): i for i, c in enumerate(rows[head]) if c}
    out, seen = [], set()
    for r in rows[head + 1:]:
        name = str(r[cols["Name of medicine"]] or "").strip()
        for pid in names.get(name, []):
            raw = r[cols["Marketing authorisation date"]]
            if isinstance(raw, (dt.datetime, dt.date)):
                date = raw.strftime("%Y-%m-%d")
            else:
                m = re.match(r"(\d{2})/(\d{2})/(\d{4})", str(raw or ""))
                date = f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""
            seen.add(name)
            out.append({"product_id": pid, "medicine": name, "ema_number": r[cols["EMA product number"]],
                        "active_substance": r[cols["Active substance"]], "status": r[cols["Medicine status"]],
                        "marketing_authorisation_date": date})
    missing = set(names) - seen
    if missing:
        raise SystemExit(f"ema_names.csv names not found in the EMA table: {sorted(missing)}")
    return sorted(out, key=lambda r: (r["product_id"], r["marketing_authorisation_date"]))


# ---------------------------------------------------------------- national registers (M3)

def register_entries() -> tuple[list[dict], dict[str, str]]:
    """Every entry of the seven saved registers that is one of the ten products, and for the
    registers that show only licences in force (Kenya, Ethiopia) the earliest date they show."""
    out = []
    first_shown = {}

    def add(iso, snap, text, strength, form, brand, number, holder, date, precision, kind, shown):
        pid, basis = classify(text, strength or "", form or "")
        if pid:
            out.append({"iso3": iso, "product_id": pid, "match_basis": basis, "snapshot": snap,
                        "brand": brand, "ingredients": text, "strength": strength or "", "form": form or "",
                        "registration_no": number, "holder": holder, "date": date, "date_precision": precision,
                        "date_kind": kind, "date_shown": shown})

    snap = latest_snapshot(REGISTERS / "ZWE")
    for r in json.loads((snap / "human_medicines.json").read_text(encoding="utf-8"))["Data"]:
        date = (r.get("Date_Registered") or "")[:10]
        add("ZWE", snap.name, f"{r.get('Generic_Name') or ''} {r.get('Trade_Name') or ''}", r.get("Strength"), r.get("Forms"),
            (r.get("Trade_Name") or "").strip(), (r.get("Registration_No") or "").strip(),
            (r.get("PrincipalName") or "").strip(), date, "day" if date else "", "first_registration" if date else "none",
            f"Date Registered {date}")

    snap = latest_snapshot(REGISTERS / "TZA")
    for path in sorted(snap.glob("registered_medicines_skip*.json")):
        for r in json.loads(path.read_text(encoding="utf-8"))["data"]:
            number = re.sub(r"\s+", " ", r.get("certificate_no") or "").strip()
            m = re.match(r"(?:TAN|TZ)\s*(\d\d)", number)
            year = check_registers.century(m.group(1)) if m else ""
            text = " ".join(str(r.get(k) or "") for k in ("generic_name", "brand_name", "active_ingredient"))
            issued = (r.get("certificate_issue_date") or "")[:10]
            # the issue date is the current licence; it is the first registration only when its year
            # is the year in the certificate number (the rule used for the vaccine pilot)
            exact = bool(year) and issued[:4] == year
            add("TZA", snap.name, text, str(r.get("product_strength") or ""), r.get("dosage_form"),
                (r.get("brand_name") or "").strip(), number, (r.get("registrant") or "").strip(),
                issued if exact else year, "day" if exact else ("year" if year else ""),
                "first_registration" if year else "none",
                f"certificate_issue_date {issued}, same year as the certificate number" if exact
                else f"year in certificate number; certificate_issue_date {issued}")

    for r in read_csv(REPO / "data" / "extracted" / f"uga_register_{UGANDA_EDITION}.csv"):
        add("UGA", UGANDA_EDITION, f"{r['generic']} {r['name']}", r["strength"], r["dosage_form"], r["name"], r["reg_no"],
            r["license_holder"], r["registration_date"], r["date_precision"],
            "first_registration" if r["registration_date"] else "none", f"Date of registration {r['registration_date_raw']}")

    snap = latest_snapshot(REGISTERS / "RWA")
    page = (snap / "human_medicines_register.html").read_text(encoding="utf-8")
    for m in re.finditer(r'<tr class="hm-reg-row[^"]*"(.*?)>\s*<td', page, re.S):
        a = {k: check_registers.clean(v) for k, v in re.findall(r'data-([a-z-]+)="([^"]*)"', m.group(1))}
        d = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", a.get("regdate", ""))
        date = f"{d.group(3)}-{d.group(2)}-{d.group(1)}" if d else ""
        renewal = bool(re.search(r"-R\d+$", re.sub(r"\s+", "", a.get("regno", "")).upper()))
        add("RWA", snap.name, f"{a.get('generic', '')} {a.get('brand', '')}", a.get("strength"), a.get("form"),
            a.get("brand", ""), a.get("regno", ""), a.get("mah", ""), date, "day" if date else "",
            "renewal" if renewal else ("first_by_rwanda_fda" if date else "none"), f"Reg. Date {a.get('regdate', '')}")

    snap = latest_snapshot(REGISTERS / "NGA")
    judged = check_registers.load_nga(snap)  # same order as the raw rows; adds what each date means
    raw = [r for path in sorted(snap.glob("register_products_start*.json"))
           for r in json.loads(path.read_text(encoding="utf-8"))["data"]]
    if len(raw) != len(judged):
        raise SystemExit("Nigeria: raw rows and judged rows differ in number")
    for r, j in zip(raw, judged):
        if check_registers.clean(r.get("NAFDAC")) != j["registration_no"]:
            raise SystemExit("Nigeria: raw rows and judged rows are out of step")
        text = " ".join(check_registers.clean(str(x or "")) for x in
                        (r.get("ingredient_name"), r.get("product_name"), r.get("composition")))
        kind = "number_issue" if j["date_is"].startswith("first issue") else "current_licence"
        add("NGA", snap.name, text, r.get("strength"), r.get("form_name"), j["brand"], j["registration_no"], j["holder"],
            j["date_field"], "day" if j["date_field"] else "", kind, f"approval_date {j['date_field']}; {j['date_is']}")

    snap = latest_snapshot(REGISTERS / "KEN")
    rows = newreg.load_ken(snap)
    first_shown["KEN"] = newreg.ken_first_date_shown(rows)
    for r in rows:
        # the list cuts long names, so the ingredient words whose search found the entry are added
        add("KEN", snap.name, f"{r['inn']} {r['trade_name']} {r['found_by_search']}", "", r["form"], r["trade_name"],
            r["registration_no"], r["holder"], r["date"], r["date_precision"], r["date_kind"], r["date_note"])

    snap = latest_snapshot(REGISTERS / "ETH")
    rows = newreg.load_eth(snap)
    first_shown["ETH"] = newreg.eth_first_date_shown(rows)
    for r in rows:
        shown = f"Approval Date {r['approval_date']}, expiry {r['expiry']}; " + {
            "new_registration": "the number marks a new registration",
            "renewal": "the number marks a renewal",
            "variation": f"the number marks a variation; the licence being varied began {r['licence_began']}",
        }.get(r["date_kind"], "kind of entry not stated")
        # a variation is dated by the day the licence it varies began, the earliest day that licence is known to exist
        date = r["licence_began"] if r["date_kind"] == "variation" else r["approval_date"]
        add("ETH", snap.name, r["name"], "", r["form"], r["brand"], r["registration_no"], r["holder"],
            date, "day" if date else "", r["date_kind"], shown)

    for iso, loader in (("ZAF", w1reg.load_zaf), ("BWA", w1reg.load_bwa), ("CMR", w1reg.load_cmr), ("BRA", w2reg.load_bra), ("MEX", w3areg.load_mex)):
        if (REGISTERS / iso).exists():
            snap = latest_snapshot(REGISTERS / iso)
            for r in loader(snap):
                add(iso, snap.name, f"{r['ingredients']} {r['brand']}".strip(), r["strength"], r["form"], r["brand"],
                    r["registration_no"], r["holder"], r["date"], r["date_precision"], r["date_kind"], r["date_shown"])
    return out, first_shown


def crp_date(raw, in_sheet: str) -> tuple[str, str]:
    """ISO date and a note. The list writes dates two ways: zero-padded DD/MM/YYYY up to 2023 and
    M/D/YYYY (mostly unpadded) from 2024. Where day and month are both 12 or less the order is
    taken from the style, and the note says so."""
    if isinstance(raw, (dt.datetime, dt.date)):
        return raw.strftime("%Y-%m-%d"), ""
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", str(raw or "").strip())
    if not m:
        return "", ""
    a, b, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    padded = len(m.group(1)) == 2 and len(m.group(2)) == 2
    if a > 12:
        day, month, note = a, b, ""
    elif b > 12:
        day, month, note = b, a, ""
    elif padded and year <= 2023 and in_sheet == "main":
        day, month, note = a, b, "day and month both 12 or less; read as DD/MM, the list's style up to 2023"
    else:
        day, month, note = b, a, "day and month both 12 or less; read as MM/DD, the list's style from 2024"
    try:
        return dt.date(year, month, day).isoformat(), note
    except ValueError:
        return "", ""


def crp(snap, prequalified: dict[str, str]) -> list[dict]:
    """prequalified: WHO number -> prequalification date. The procedure is only open to prequalified
    products, so a registration dated before its own product's prequalification is an error in the
    list; it is kept in the output with a flag and never used as a date."""
    names = {c["who_name"]: c["iso3"] for c in countries()}
    wb = openpyxl.load_workbook(snap / "who_crp_registered_products.xlsx", read_only=True, data_only=True)
    out = []
    for index, ws in enumerate(wb.worksheets):
        rows = list(ws.iter_rows(values_only=True))
        head = next(i for i, r in enumerate(rows) if r and any("egistration date" in str(x or "") for x in r))
        labels = [str(x or "").strip() for x in rows[head]]

        def col(*needles: str) -> int:
            return next(i for i, label in enumerate(labels) if any(n in label for n in needles))
        c_id, c_prod = col("WHO PQ number", "WHO Product ID: WHO Product ID"), col("Product", "Generic Name")
        if labels[c_prod].startswith("WHO Product ID"):
            c_prod = col("Generic Name")
        c_holder, c_country = col("holder", "Applicant"), col("Country")
        c_date, c_no = col("Registration date"), col("Registration number", "National Registration Number")
        for line, r in enumerate(rows[head + 1:], head + 2):
            if not r or not r[c_id] or not r[c_country]:
                continue
            iso = names.get(str(r[c_country]).strip())
            pid, basis = classify(str(r[c_prod] or ""))
            if not iso or not pid:
                continue
            date, note = crp_date(r[c_date], "main" if index == 0 else "later")
            number = str(r[c_id]).strip()
            pq_date = prequalified.get(number, "")
            flag = "before_prequalification" if date and pq_date and date < pq_date else ""
            out.append({"iso3": iso, "product_id": pid, "match_basis": basis, "sheet": ws.title, "row": line,
                        "who_number": number, "product": str(r[c_prod]).strip(),
                        "holder": str(r[c_holder] or "").strip(), "date_as_written": str(r[c_date] or "").strip(),
                        "date": date, "date_note": note, "registration_no": str(r[c_no] or "").strip(),
                        "prequalified_on": pq_date, "flag": flag})
    return sorted(out, key=lambda r: (r["iso3"], r["product_id"], r["date"] or "9", r["who_number"]))


def bfa(snap) -> list[dict]:
    """Burkina Faso's list: licence number and expiry only, so it is evidence, never an M3 date."""
    page = gzip.decompress((snap / "bfa_products.html.gz").read_bytes()).decode("utf-8", errors="replace")
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        cells = [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", c)).split()) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < 7:
            continue
        number, name, inn, form, maker, licence, expiry = cells[:7]
        pid, basis = classify(f"{inn} {name}", "", form)
        if not pid:
            continue
        year = licence[len(number):len(number) + 4] if licence.startswith(number) else ""
        out.append({"iso3": "BFA", "product_id": pid, "match_basis": basis, "list_number": number, "name": name,
                    "ingredients": inn, "form": form, "manufacturer": maker, "licence_number": licence,
                    "year_in_licence_number": year if re.fullmatch(r"(19|20)\d\d", year) else "",
                    "expiry": expiry[:10]})
    return sorted(out, key=lambda r: (r["product_id"], r["licence_number"]))


def sen() -> list[dict]:
    """Senegal's list: authorisation number and, for some entries, the last renewal. Evidence, never an M3 date."""
    snap = latest_snapshot(REGISTERS / "SEN")
    out = []
    for r in newreg.load_sen(snap):
        pid, basis = classify(f"{r['dci']} {r['name']}", r["strength"], f"{r['form']} {r['route']}")
        if pid:
            out.append({"iso3": "SEN", "product_id": pid, "match_basis": basis, "snapshot": snap.name, **r})
    return sorted(out, key=lambda r: (r["product_id"], r["amm_number"].zfill(8), r["name"]))


# ---------------------------------------------------------------- Global Fund (M4, M5)

def gf(snap) -> tuple[list[dict], str]:
    names = {c["global_fund_name"]: c["iso3"] for c in countries()}

    def iso_date(value: str) -> str:
        m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", value or "")
        return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}" if m else ""
    out, seen, newest = [], set(), ""
    with gzip.open(snap / "gf_pqr_transactions.csv.gz", "rt", encoding="utf-8-sig", errors="replace", newline="") as fh:
        for r in csv.DictReader(fh):
            key = r["Primary Key"]
            if key in seen:
                continue  # the export repeats each transaction once per measure
            seen.add(key)
            delivered = iso_date(r["Actual Delivery Date"])
            newest = max(newest, delivered)
            iso = names.get(r["Country/Teritorry"])
            if not iso:
                continue
            strength, _, form = r["Description "].partition("|")
            pid, basis = classify(r["Product"], strength.strip(), form.strip())
            if pid:
                out.append({"iso3": iso, "product_id": pid, "match_basis": basis, "transaction": key,
                            "product": r["Product"], "description": r["Description "].strip(),
                            "manufacturer": r["Manufacturer  "].strip(), "grant": r["Grant Name"],
                            "purchase_order_date": iso_date(r["Purchase Order Date"]),
                            "scheduled_delivery_date": iso_date(r["Scheduled Delivery Date"]),
                            "actual_delivery_date": delivered, "status": r["Status"]})
    return sorted(out, key=lambda r: (r["iso3"], r["product_id"], r["actual_delivery_date"] or "9", r["transaction"])), newest


# ---------------------------------------------------------------- milestones

# A national TB programme rollout needs this many patients started in a year (DEC-2026-12-28-08).
TB_ROLLOUT_PATIENTS = 10

TB_USE = {
    "bdq": ("mdrxdr_bdq", "bedaquiline"),
    "dlm": ("mdrxdr_dlm", "delamanid (the question counts expanded access and compassionate use too)"),
    "pa": ("mdrxdr_bpalm", "the all-oral BPaLM or BPaL regimen, which contains pretomanid"),
}


def tb_use(snap, isos: list[str]) -> list[dict]:
    """Each country's yearly answer to WHO on whether patients had been started on the medicine."""
    path = snap / "who_tb_notifications.csv"
    if not path.exists():
        return []
    out = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for r in csv.DictReader(handle):
            if r["iso3"] not in isos:
                continue
            for pid, (var, _) in TB_USE.items():
                used, started = r.get(var + "_used", "").strip(), r.get(var + "_tx", "").strip()
                if used or started:
                    out.append({"product_id": pid, "iso3": r["iso3"], "year": r["year"], "variable": var,
                                "used_by_end_of_year": used, "patients_started": started})
    return out


def main() -> int:
    snap = full_snapshot()
    tag = snap.name.replace("-", "_")
    prods, ctrs = products(), countries()
    rows: list[dict] = []
    caveats: list[dict] = []

    def put(pid, iso, code, date="", precision="", status="not_found", source="", evidence="", confidence="", notes=""):
        rows.append(dict(zip(MILESTONE_FIELDS, [pid, iso, code, date, precision, status, source, evidence, confidence, notes])))

    def bound(pid, iso, code, reason):
        caveats.append({"product_id": pid, "iso3": iso, "milestone_code": code, "caveat": "upper_bound",
                        "segments": "", "reason": reason})

    pq_rows, fda_rows, ema_rows = who_pq(snap), fda(snap), ema(snap)
    write_csv(EXTRACTED / "who_pq_matches.csv", list(pq_rows[0]), pq_rows)
    write_csv(EXTRACTED / "fda_matches.csv", list(fda_rows[0]), fda_rows)
    write_csv(EXTRACTED / "ema_matches.csv", list(ema_rows[0]), ema_rows)

    m1, m2 = {}, {}
    for p in prods:
        pid = p["product_id"]
        cands = [(r["date"], "med_fda_" + tag, f"FDA {r['status']} {r['date']}: {r['application']} {r['drug_name']} "
                  f"({r['sponsor']}), {r['strength']}, {r['form']}") for r in fda_rows if r["product_id"] == pid]
        cands += [(r["marketing_authorisation_date"], "med_ema_" + tag,
                   f"EMA marketing authorisation {r['marketing_authorisation_date']}: {r['medicine']} ({r['ema_number']})")
                  for r in ema_rows if r["product_id"] == pid and r["marketing_authorisation_date"]]
        cands.sort()
        if cands:
            date, source, evidence = cands[0]
            others = "; ".join(e for _, _, e in cands[1:4])
            m1[pid] = date
            put(pid, "", "M1", date, "day", "found", source, evidence, "high",
                ("Earliest of the FDA and EMA dates found. Next: " + others) if others else "Only stringent date found in the FDA and EMA files.")
        else:
            put(pid, "", "M1", notes="No approval, tentative approval or authorisation of this formulation in the FDA or EMA files.")

        pq_dated = [r for r in pq_rows if r["product_id"] == pid and r["date_of_prequalification"]]
        pq_undated = [r for r in pq_rows if r["product_id"] == pid and not r["date_of_prequalification"]]
        tentative = [r for r in fda_rows if r["product_id"] == pid and r["status"] == "tentative approval"]
        options = []
        if pq_dated:
            r = pq_dated[0]
            options.append((r["date_of_prequalification"], "med_who_pq_" + tag,
                            f"WHO prequalification {r['date_of_prequalification']}: {r['who_reference']} {r['description']} "
                            f"({r['applicant']}; {r['basis_of_listing']})"))
        if tentative:
            r = tentative[0]
            options.append((r["date"], "med_fda_" + tag, f"FDA tentative approval {r['date']}: {r['application']} ({r['sponsor']})"))
        options.sort()
        listed = f" WHO also lists {len(pq_undated)} version(s) on the strength of another authority's approval, without a date." if pq_undated else ""
        if options:
            date, source, evidence = options[0]
            m2[pid] = date
            put(pid, "", "M2", date, "day", "found", source, evidence, "high",
                ("Earlier of the two routes. Other route: " + options[1][2] + "." if len(options) > 1
                 else "Only one of the two routes (WHO prequalification, FDA tentative approval) has a date.") + listed)
        else:
            put(pid, "", "M2", source="med_who_pq_" + tag, confidence="medium",
                notes="No dated WHO prequalification and no FDA tentative approval." + listed)

    reg, first_shown = register_entries()
    crp_rows = crp(snap, {r["who_reference"]: r["date_of_prequalification"] for r in pq_rows})
    bfa_rows = bfa(snap)
    sen_rows = sen()
    reg_fields = ["iso3", "product_id", "match_basis", "snapshot", "brand", "ingredients", "strength", "form",
                  "registration_no", "holder", "date", "date_precision", "date_kind", "date_shown"]
    write_csv(EXTRACTED / "register_matches.csv", reg_fields,
              sorted(reg, key=lambda r: (r["iso3"], r["product_id"], r["date"] or "9", r["registration_no"])))
    write_csv(EXTRACTED / "crp_matches.csv", list(crp_rows[0]), crp_rows)
    write_csv(EXTRACTED / "bfa_matches.csv", list(bfa_rows[0]), bfa_rows)
    sen_fields = ["iso3", "product_id", "match_basis", "snapshot", "amm_number", "name", "dci", "laboratory", "strength",
                  "form", "route", "last_renewal", "last_renewal_as_written", "found_by"]
    write_csv(EXTRACTED / "sen_matches.csv", sen_fields, sen_rows)
    register_source = {"ZWE": "med_register_zwe", "TZA": "med_register_tza", "UGA": "med_register_uga",
                       "RWA": "med_register_rwa", "NGA": "med_register_nga", "KEN": "med_register_ken",
                       "ETH": "med_register_eth", "ZAF": "med_register_zaf", "BWA": "med_register_bwa",
                       "CMR": "med_register_cmr", "BRA": "med_register_bra", "MEX": "med_register_mex"}
    usable = {"first_registration", "first_by_rwanda_fda", "number_issue", "new_registration"}
    in_force = {"KEN": "Kenya's register lists only registrations in force (five years; its earliest date is {first}), so a "
                       "version registered earlier and since lapsed, or not yet renewed, cannot be seen.",
                "ETH": "Ethiopia's register lists only licences in force (five years; its earliest date is {first}), so a "
                       "version registered earlier and since lapsed or renewed cannot be dated, and a new-registration "
                       "number can stay on a licence that has been re-issued."}

    for p in prods:
        pid = p["product_id"]
        for c in ctrs:
            iso = c["iso3"]
            mine = [r for r in reg if r["iso3"] == iso and r["product_id"] == pid]
            cands = []
            for r in mine:
                if r["date_kind"] in usable and r["date"]:
                    cands.append((r["date"], "register", r))
            for r in crp_rows:
                if r["iso3"] == iso and r["product_id"] == pid and r["date"] and not r["flag"]:
                    cands.append((r["date"], "crp", r))
            # a year sorts as its first day, so that an exact date later in the same year does not beat it;
            # on the same date a register entry comes before WHO's list, and a full match before a partial one
            cands.sort(key=lambda x: (x[0] if len(x[0]) > 4 else x[0] + "-01-01", x[1] != "register",
                                      x[2]["match_basis"] != "full"))
            seen_note = ""
            if iso == "BFA":
                listed = [r for r in bfa_rows if r["product_id"] == pid]
                if listed:
                    years = sorted({r["year_in_licence_number"] for r in listed if r["year_in_licence_number"]})
                    seen_note = (f" Burkina Faso's own list has {len(listed)} entr{'y' if len(listed) == 1 else 'ies'} for it "
                                 f"(licence years {', '.join(years) or 'not readable'}), which shows current licences only.")
                else:
                    seen_note = " Not in Burkina Faso's own product list either."
            if iso == "SEN":
                listed = [r for r in sen_rows if r["product_id"] == pid]
                if listed:
                    renewals = sorted(r["last_renewal"] for r in listed if r["last_renewal"])
                    seen_note = (f" Senegal's own list of authorised medicines has {len(listed)} entr{'y' if len(listed) == 1 else 'ies'} "
                                 f"for it (authorisation number{'' if len(listed) == 1 else 's'} "
                                 f"{', '.join(r['amm_number'] for r in listed[:6])}{' and more' if len(listed) > 6 else ''}; "
                                 + (f"last renewals from {renewals[0]}" if renewals else "no renewal date given")
                                 + "), which shows that it is authorised but not since when.")
                else:
                    seen_note = " Not in Senegal's own list of authorised medicines either."
            licences = [r for r in mine if r["date_kind"] in ("current_licence", "renewal", "variation")]
            if licences:
                first = min(r["date"] for r in licences if r["date"]) if any(r["date"] for r in licences) else ""
                seen_note += (f" The register also has {len(licences)} entr{'y' if len(licences) == 1 else 'ies'} showing only a current "
                              f"licence or renewal (earliest {first}), which cannot date the first registration.")
            if not cands:
                if iso in register_source:
                    where = {"UGA": "Not in the April 2024 edition of Uganda's register; later registrations cannot be seen.",
                             }.get(iso, "No dated entry in the saved national register.")
                elif iso == "SEN":
                    where = "Senegal's own list gives no first-authorisation date."
                else:
                    where = "No national register could be read for this country."
                put(pid, iso, "M3", source=register_source.get(iso, "med_who_crp_" + tag), confidence="medium",
                    notes=f"{where} Not in WHO's collaborative-procedure list either.{seen_note} May be unregistered, "
                          "registered outside that procedure, or used under a waiver; not determined.")
                continue
            date, kind, r = cands[0]
            precision = "day" if len(date) > 4 else "year"
            n_reg, n_crp = sum(k == "register" for _, k, _ in cands), sum(k == "crp" for _, k, _ in cands)
            also = f" {n_reg} dated register entr{'y' if n_reg == 1 else 'ies'} and {n_crp} in WHO's list in all."
            if kind == "register":
                evidence = (f"{r['brand'] or r['ingredients'][:60]} | {r['strength']} | {r['form']} | {r['registration_no']} | "
                            f"{r['date_shown']} | {r['holder']}")
                source, confidence, note = register_source[iso], "high", ""
                if iso == "TZA" and precision == "year":
                    confidence, note = "medium", "Year read from the certificate number."
                elif iso == "TZA":
                    note = "Issue year matches the certificate number's year, so this is the first registration."
                elif iso in ("BWA", "CMR") and precision == "year":
                    confidence, note = "medium", "Year read from the registration/AMM number (the shown date reflects a renewal)."
                elif iso in ("BWA", "CMR"):
                    note = "Date aligns with the registration/AMM number year, so this is the first registration."
                elif iso == "ZAF":
                    note = "First registration Date Registered from SAHPRA register (retains canceled/old entries; separate Renewal Date field)."
                elif iso == "MEX":
                    note = ("COFEPRIS annual issued-registration PDF (EXPEDIDOS 2001-2026; renewals/prórrogas live in separate files). "
                            "Issue date derived from 5-year Vigencia (Art. 376 LGS) where vig_year - reg_year == 5.")
                elif iso == "UGA" and precision == "year":
                    confidence, note = "medium", "The register prints the year only."
                elif iso == "RWA":
                    if m1.get(pid, "0")[:4] < str(RWANDA_FDA_FIRST_YEAR):
                        confidence, note = "medium", "First registration by Rwanda FDA."
                        bound(pid, iso, "M3", "Registration by Rwanda FDA, whose register starts in 2021; the medicine was approved "
                                              "elsewhere before that, so an earlier approval in Rwanda cannot be ruled out.")
                    else:
                        note = "First registration by Rwanda FDA; the medicine was first approved anywhere after its register began."
                elif iso in ("KEN", "ETH"):
                    if iso == "KEN":
                        note = ("First registration: the number carries no renewal suffix." if precision == "day" else
                                "Year the registration number was issued; the approval itself can fall in the following year.")
                    else:
                        note = "Approval of a new registration."
                    started = min(d for d in (m1.get(pid), m2.get(pid)) if d) if (m1.get(pid) or m2.get(pid)) else "0"
                    if started < first_shown[iso]:
                        confidence = "medium"
                        bound(pid, iso, "M3", in_force[iso].format(first=first_shown[iso]))
                    else:
                        if precision == "year":
                            confidence = "medium"
                        note += (" The medicine was first approved anywhere after the register's earliest date, so no earlier "
                                 "registration can have lapsed.")
                elif iso == "NGA":
                    confidence, note = "medium", "Date the current NAFDAC number was issued."
                    bound(pid, iso, "M3", "Date the current NAFDAC number was issued; an earlier registration under an older number "
                                          "or holder cannot be ruled out (the Greenbook shows current licences only).")
                if iso in in_force_registers.REASONS:
                    note += in_force_registers.NOTE
                    bound(pid, iso, "M3", in_force_registers.REASONS[iso])
                if r["match_basis"] != "full":
                    confidence = "medium"
                    note += f" The entry does not state everything the product definition needs ({r['match_basis'].replace('_', ' ')})."
            else:
                evidence = (f"{r['who_number']} {r['product']} | {r['holder']} | registered {r['date_as_written']} | "
                            f"{r['registration_no']} | sheet '{r['sheet']}' row {r['row']}")
                source, confidence = "med_who_crp_" + tag, "medium"
                note = "Registration through WHO's collaborative procedure." + (f" Date: {r['date_note']}." if r["date_note"] else "")
                if iso in ("ZWE", "TZA", "UGA", "KEN", "ETH", "ZAF", "BWA", "CMR", "MEX") and n_reg:
                    note += " Earlier than every dated entry in the national register; worth a look."
                bound(pid, iso, "M3", "Earliest registration made through WHO's collaborative procedure; a version registered "
                                      "outside that procedure could be earlier.")
            put(pid, iso, "M3", date, precision, "found", source, evidence, confidence, (note + also + seen_note).strip())

    gf_rows, gf_through = gf(snap)
    write_csv(EXTRACTED / "gf_matched_transactions.csv", list(gf_rows[0]), gf_rows)
    firsts = []
    for p in prods:
        pid = p["product_id"]
        floor = min(d for d in (m1.get(pid), m2.get(pid)) if d) if (m1.get(pid) or m2.get(pid)) else ""
        for c in ctrs:
            iso = c["iso3"]
            mine = [r for r in gf_rows if r["iso3"] == iso and r["product_id"] == pid]
            too_early = [r for r in mine if floor and r["actual_delivery_date"] and r["actual_delivery_date"] < floor]
            ok = [r for r in mine if r not in too_early]
            orders = sorted((r["purchase_order_date"], r["transaction"]) for r in ok if r["purchase_order_date"] and (not floor or r["purchase_order_date"] >= floor))
            deliveries = sorted((r["actual_delivery_date"], r["transaction"]) for r in ok if r["actual_delivery_date"])
            by_key = {r["transaction"]: r for r in mine}
            firsts.append({"product_id": pid, "iso3": iso, "transactions": len(mine),
                           "first_purchase_order": orders[0][0] if orders else "", "first_delivery": deliveries[0][0] if deliveries else "",
                           "left_out_before_first_approval": len(too_early)})
            dropped = (f" {len(too_early)} transaction(s) dated before the medicine's first approval or prequalification "
                       f"({floor}) were left out as entry errors.") if too_early else ""
            for code, found, label in (("M4", orders, "purchase order"), ("M5", deliveries, "delivery")):
                if not found:
                    put(pid, iso, code, source="med_gf_pqr_" + tag, confidence="medium",
                        notes=f"No Global Fund-financed {label} of this product reported for this country "
                              f"(file covers deliveries to {gf_through}).{dropped} Purchases by other funders are not in the file.")
                    continue
                date, key = found[0]
                r = by_key[key]
                put(pid, iso, code, date, "day", "found", "med_gf_pqr_" + tag,
                    f"{r['product']} {r['description']} | {r['manufacturer']} | grant {r['grant']} | ordered {r['purchase_order_date']} | "
                    f"delivered {r['actual_delivery_date']} | transaction {key}", "medium",
                    f"Earliest of {len(found)} Global Fund-financed {label}s reported.{dropped}")
                bound(pid, iso, code, GF_BOUND)
    write_csv(EXTRACTED / "gf_first_dates.csv", list(firsts[0]), firsts)

    wmr_path = EXTRACTED / "wmr_severe_malaria_policy.csv"
    wmr = {(r["edition"], r["iso3"]): r for r in read_csv(wmr_path)} if wmr_path.exists() else {}
    policy_path = EXTRACTED / "wmr_drug_policy_by_year.csv"
    policy: dict[str, list[dict]] = collections.defaultdict(list)
    for r in read_csv(policy_path) if policy_path.exists() else []:
        policy[r["iso3"]].append(r)

    def policy_first(iso: str, flag: str, label: str, what: str) -> bool:
        """M6 from WHO's yearly policy table: the first year from which the medicine is listed in every later year."""
        years = sorted(policy.get(iso, []), key=lambda r: r["policy_year"])
        stated = [r for r in years if r[flag]]
        if not stated:
            return False
        answers = ", ".join(f"{r['policy_year']} {r[flag] or 'no entry'}" for r in years)
        last = stated[-1]
        start = None
        for r in reversed(stated):
            if r[flag] != "yes":
                break
            start = r
        if start is None:
            put(pid, iso, "M6", source=f"med_who_wmr_{last['edition']}", confidence="medium",
                evidence=f"WHO antimalarial drug policy tables, {label} listed by year: {answers}. {last['policy_year']} row: {last['row']}",
                notes=f"WHO's yearly policy table does not list {label} for the country up to {last['policy_year']}. "
                      "The table can lag behind a country's own guideline, so this is not proof that the medicine is not used.")
            return True
        year = start["policy_year"]
        put(pid, iso, "M6", year, "year", "found", f"med_who_wmr_{start['edition']}",
            f"Antimalarial drug policy, {year} (World Malaria Report {start['edition']}): {start['row']}. Listed by year: {answers}",
            "medium", f"First year from which WHO's yearly policy table lists {label} {what}. "
                      "A policy date, so first use in health facilities may be later.")
        earlier = [r["policy_year"] for r in stated if r[flag] == "yes" and r["policy_year"] < year]
        previous = [r for r in years if r["policy_year"] < year]
        if earlier:
            bound(pid, iso, "M6", f"Also listed for {', '.join(earlier)} but not for the year after, and in every year from {year}: "
                                  f"adopted by {year} at the latest, possibly in {earlier[0]}.")
        elif previous and not previous[-1][flag]:
            bound(pid, iso, "M6", f"The {previous[-1]['policy_year']} table has no entry for the country, so the medicine could have "
                                  f"been adopted in {previous[-1]['policy_year']}.")
        elif not previous:
            bound(pid, iso, "M6", f"{year} is the first table read, so the medicine could have been adopted earlier.")
        return True

    tb_rows = tb_use(snap, [c["iso3"] for c in ctrs])
    if tb_rows:
        write_csv(EXTRACTED / "tb_first_use.csv", list(tb_rows[0]), tb_rows)
    for p in prods:
        pid = p["product_id"]
        for c in ctrs:
            iso = c["iso3"]
            if pid == "as_inj" and wmr:
                now, before = wmr.get(("2014", iso), {}), wmr.get(("2013", iso), {})
                source = "med_who_wmr_2014"
                listed = "AS" in now.get("medicines", "").split("; ")
                evidence = (f"World Malaria Report 2014, country profile ({now.get('profile_title')}, page {now.get('page')}): "
                            f"Treatment of severe malaria {now.get('medicines')}, year adopted {now.get('year_adopted') or 'not given'}")
                if before.get("medicines"):
                    evidence += f". 2013 report (page {before['page']}): {before['medicines']}"
                if not listed and policy_first(iso, "artesunate_severe", "artesunate", "for severe malaria"):
                    pass  # not in the 2014 profile; dated from the later yearly tables
                elif not listed:
                    put(pid, iso, "M6", source=source, evidence=evidence, confidence="medium",
                        notes="Artesunate is not among the medicines the country reported to WHO for severe malaria in the "
                              "2014 report. Any later adoption is not in the reports read (later editions have no profiles).")
                elif now["year_adopted"]:
                    put(pid, iso, "M6", now["year_adopted"], "year", "found", source, evidence, "medium",
                        "Year the country told WHO it adopted its severe-malaria policy that includes artesunate. "
                        "A policy date, so first use in hospitals may be later.")
                else:
                    put(pid, iso, "M6", "2014", "year", "found", source, evidence, "medium",
                        "Artesunate is in the country's severe-malaria policy in the 2014 report, with no year given"
                        + (", and was not in the 2013 report." if before.get("medicines") and "AS" not in before["medicines"].split("; ") else "."))
                    bound(pid, iso, "M6", "The 2014 report lists the policy without a year; it was adopted by 2014 at the latest.")
                continue
            if pid == "pyras" and policy_first(iso, "pyronaridine_artesunate", "pyronaridine-artesunate", "for uncomplicated malaria"):
                continue
            if pid not in TB_USE:
                put(pid, iso, "M6", notes="No date found in the sources searched. Needs the country's treatment guideline or programme launch record.")
                continue
            var, label = TB_USE[pid]
            mine = sorted((int(r["year"]), r["used_by_end_of_year"], r["patients_started"]) for r in tb_rows
                          if r["product_id"] == pid and r["iso3"] == iso)
            answers = " ".join(f"{y}:{'yes' if u == '1' else 'no' if u == '0' else 'unknown' if u == '3' else '-'}"
                               f"{'(' + t + ' started)' if t else ''}" for y, u, t in mine)
            # "Yes" with 0 patients (Argentina, bedaquiline, 2014 and 2015) means that nobody had been started yet.
            yes = [y for y, u, t in mine if (t.isdigit() and int(t) > 0) or (u == "1" and t != "0")]
            none_yet = {y: "'no'" if u == "0" else "answer of 0 patients" for y, u, t in mine if u == "0" or t == "0"}
            asked = [y for y, u, t in mine if u in ("0", "1")]
            source = "med_who_tb_" + tag
            if not mine:
                put(pid, iso, "M6", source=source, confidence="medium", notes="The country gave WHO no answer on this medicine.")
                continue
            if not yes and not asked:
                put(pid, iso, "M6", source=source, evidence=f"{var}_used by year: {answers}", confidence="medium",
                    notes=f"The country's answers to WHO on {label} do not say whether any patient had been started.")
                continue
            if not yes:
                put(pid, iso, "M6", source=source, evidence=f"{var}_used by year: {answers}", confidence="medium",
                    notes=f"The programme told WHO that no patient had been started on {label} by the end of {max(asked)}, "
                          f"the last year with an answer. Any later start is not in the file.")
                continue
            # DEC-2026-12-28-08: a national rollout is the first year with at least TB_ROLLOUT_PATIENTS patients started.
            counts = {y: int(t) for y, u, t in mine if t.isdigit()}
            enough = [y for y in sorted(counts) if counts[y] >= TB_ROLLOUT_PATIENTS]
            if not enough:
                # Fewer than the threshold in every year with a number, or a 'yes' with no number at all: an early start, not
                # a rollout (atlas.build gives it the scope ministry_pilot).
                first = yes[0]
                before = [y for y in none_yet if y < first]
                reason = (f"No year in the file reaches {TB_ROLLOUT_PATIENTS} patients, so this is" if any(counts.values())
                          else "WHO's file gives no number of patients, so it counts as")
                put(pid, iso, "M6", str(first), "year", "found", source, f"{var}_used by year: {answers}", "medium",
                    f"First year in which the national TB programme told WHO that patients had been started on {label}. "
                    f"{reason} an early start under the programme, not a national rollout (DEC-2026-12-28-08).")
                if not before:
                    bound(pid, iso, "M6", f"{first} is the first year with an answer to WHO's question, so patients could have been started earlier.")
                elif before[-1] < first - 1:
                    gap = f"{before[-1] + 1}" if before[-1] + 2 == first else f"{before[-1] + 1} to {first - 1}"
                    bound(pid, iso, "M6", f"No answer for {gap}: the last {none_yet[before[-1]]} is for {before[-1]}, so the first patients could have "
                                          f"been started as early as {before[-1] + 1}.")
                continue
            first = enough[0]
            earlier = [f"{y} ({counts[y]})" for y in sorted(counts) if y < first and counts[y] > 0]
            put(pid, iso, "M6", str(first), "year", "found", source, f"{var}_used by year: {answers}", "medium",
                f"First year in which the national TB programme told WHO that at least {TB_ROLLOUT_PATIENTS} patients had been "
                f"started on {label} (DEC-2026-12-28-08)."
                + (f" Fewer were started before: {', '.join(earlier)}." if earlier else ""))
            # A year shows that the threshold was not yet reached if the answer was 'no' or a number below it.
            below = sorted(y for y, u, t in mine if y < first and (u == "0" or (t.isdigit() and int(t) < TB_ROLLOUT_PATIENTS)))
            unnumbered = sorted(y for y, u, t in mine if y < first and u == "1" and not t)
            reasons = []
            if unnumbered:
                reasons.append(f"The programme answered 'yes' for {', '.join(map(str, unnumbered))} without a number, so "
                               f"{TB_ROLLOUT_PATIENTS} patients could have been reached then.")
            if not below:
                reasons.append(f"{first} is the first year with a number in answer to WHO's question, so {TB_ROLLOUT_PATIENTS} "
                               f"patients could have been reached earlier.")
            elif below[-1] < first - 1 and not (unnumbered and unnumbered[-1] > below[-1]):
                gap = f"{below[-1] + 1}" if below[-1] + 2 == first else f"{below[-1] + 1} to {first - 1}"
                reasons.append(f"No answer for {gap}: the last year known to be below {TB_ROLLOUT_PATIENTS} patients is {below[-1]}, "
                               f"so the threshold could have been reached as early as {below[-1] + 1}.")
            if reasons:
                bound(pid, iso, "M6", " ".join(reasons))

    extra_path = MED / "reference" / "extra_milestones.csv"
    extra = read_csv(extra_path) if extra_path.exists() else []
    keys = {(r["product_id"], r["iso3"], r["milestone_code"]) for r in extra}
    rows = [r for r in rows if (r["product_id"], r["iso3"], r["milestone_code"]) not in keys] + extra
    caveats = [c for c in caveats if (c["product_id"], c["iso3"], c["milestone_code"]) not in keys]
    order = {p["product_id"]: i for i, p in enumerate(prods)}
    corder = {"": -1, **{c["iso3"]: i for i, c in enumerate(ctrs)}}
    rows.sort(key=lambda r: (r["milestone_code"], order[r["product_id"]], corder[r["iso3"]]))
    write_csv(MED / "milestones.csv", MILESTONE_FIELDS, rows)
    caveat_extra = MED / "reference" / "extra_caveats.csv"
    caveats += read_csv(caveat_extra) if caveat_extra.exists() else []
    write_csv(MED / "milestone_caveats.csv", ["product_id", "iso3", "milestone_code", "caveat", "segments", "reason"], caveats)

    write_sources(snap, tag)
    counts = collections.Counter((r["milestone_code"], r["status"]) for r in rows)
    pairs = len(prods) * len(ctrs)
    print(f"{len(rows)} milestone rows for {len(prods)} products and {pairs} product-country pairs")
    for code in ("M1", "M2", "M3", "M4", "M5", "M6"):
        total = len(prods) if code in ("M1", "M2") else pairs
        print(f"  {code}: found {counts[(code, 'found')]} of {total}")
    print(f"  {len(caveats)} dates marked as latest-possible; Global Fund file runs to {gf_through}")
    return 0


def write_sources(snap, tag: str) -> None:
    manifest = {r["path"]: r for r in read_csv(REPO / "sources" / "manifest.csv")}
    rel = snap.relative_to(REPO).as_posix()

    def row(source_id, publisher, title, path, method="downloaded by scripts/fetch_medicine_sources.py"):
        m = manifest.get(path, {})
        return {"source_id": source_id, "publisher": publisher, "title": title, "url": m.get("url", ""),
                "retrieved_on": m.get("retrieved_at_utc", "")[:10], "access_method": method, "archived_copy": path}
    reg = "saved for the vaccine pilot by scripts/fetch_registers.py"
    out = [
        row("med_who_pq_" + tag, "WHO", "Prequalified finished pharmaceutical products (CSV export)", f"{rel}/who_pq_medicines.csv"),
        row("med_fda_" + tag, "US Food and Drug Administration", "Drugs@FDA data files", f"{rel}/drugsfda.zip"),
        row("med_ema_" + tag, "European Medicines Agency", "Medicines data table", f"{rel}/ema_medicines.xlsx"),
        row("med_ema_pyramax_news", "European Medicines Agency",
            "European Medicines Agency recommends new anti-malaria treatment for use outside the European Union",
            f"{rel}/web/ema_pyramax_news.html"),
        row("med_who_crp_" + tag, "WHO", "List of products registered by national regulators through the collaborative registration procedure",
            f"{rel}/who_crp_registered_products.xlsx"),
        row("med_gf_pqr_" + tag, "The Global Fund", "Price & Quality Reporting, transaction summary (full export)",
            f"{rel}/gf_pqr_transactions.csv.gz"),
        row("med_who_tb_" + tag, "WHO", "Global tuberculosis database, case notifications (CSV)", f"{rel}/who_tb_notifications.csv"),
        row("med_who_wmr_2014", "WHO", "World malaria report 2014 (country profiles)", f"{rel}/who_wmr_2014.pdf"),
        row("med_who_wmr_2013", "WHO", "World malaria report 2013 (country profiles)", f"{rel}/who_wmr_2013.pdf"),
        *[row(f"med_who_wmr_{edition}", "WHO", f"World malaria report {edition} (annex: antimalarial drug policy, {edition - 1})",
              f"{rel}/who_wmr_{edition}_drug_policy_annex.pdf") for edition in range(2016, 2026)],
        row("med_bfa_list_" + tag, "Agence nationale de regulation pharmaceutique (Burkina Faso)",
            "Nomenclature des produits de sante", f"{rel}/bfa_products.html.gz"),
    ]
    for iso, publisher, title, file in (
            ("KEN", "Pharmacy and Poisons Board (Kenya)", "Public view of registered products (retention register)",
             "registered_products_start00000.html"),
            ("ETH", "Ethiopian Food and Drug Authority", "eRIS public list of registered products, product type Medicine",
             "registered_medicines_start00000.json"),
            ("SEN", "Agence senegalaise de Reglementation pharmaceutique", "Medicaments titulaires d'une AMM (search results)",
             "amm_q_dolutegravir_page001.html.gz")):
        s = latest_snapshot(REGISTERS / iso)
        r = row("med_sen_list" if iso == "SEN" else f"med_register_{iso.lower()}", publisher, title,
                f"{s.relative_to(REPO).as_posix()}/{file}", "downloaded by scripts/fetch_registers.py")
        r["url"] = {"KEN": "https://products.pharmacyboardkenya.org/ppb_admin/pages/public_view_retention_products.php",
                    "ETH": "https://eris.efda.gov.et/", "SEN": "https://arp.sn/bases-de-donnees/medicaments-autorises"}[iso]
        out.append(r)
    for iso, title, file in (("ZWE", "Medicines Control Authority of Zimbabwe online register, human medicines", "human_medicines.json"),
                             ("TZA", "Tanzania TMDA registered medicines", "registered_medicines_skip00000.json"),
                             ("RWA", "Rwanda FDA register of human medicinal products", "human_medicines_register.html"),
                             ("NGA", "NAFDAC Greenbook", "register_products_start00000.json")):
        s = latest_snapshot(REGISTERS / iso)
        out.append(row(f"med_register_{iso.lower()}", title.split(" online")[0].split(" registered")[0].split(" register")[0], title,
                       f"{s.relative_to(REPO).as_posix()}/{file}", reg))
    for iso, publisher, title, url in (
            ("ZAF", "SAHPRA (South Africa)", "SAHPRA Registered Health Products database",
             "https://medapps.sahpra.org.za:6006/"),
            ("BWA", "BOMRA (Botswana)", "BOMRA BRIMS Registered Human Medicines database",
             "https://brims.bomra.co.bw/#/public/human-medicines"),
            ("CMR", "DPML (Cameroon)", "DPML Repertoire des medicaments homologues (AMM)",
             "https://www.dpml.cm/repertoireDesAmm/index.php"),
            ("BRA", "ANVISA (Brazil)", "ANVISA Open Data — Medicamentos Registrados (DADOS_ABERTOS_MEDICAMENTOS.csv)",
             "https://dados.anvisa.gov.br/dados/DADOS_ABERTOS_MEDICAMENTOS.csv"),
            ("MEX", "COFEPRIS (Mexico)", "Registros Sanitarios de Medicamentos Alopáticos Expedidos (2001-2026 PDFs) & Vacunas.pdf",
             "https://www.gob.mx/cofepris/documentos/registros-sanitarios-medicamentos")):
        if (REGISTERS / iso).exists():
            s = latest_snapshot(REGISTERS / iso)
            r = row(f"med_register_{iso.lower()}", publisher, title,
                    f"{s.relative_to(REPO).as_posix()}/", "downloaded via public register API/endpoint")
            r["url"] = url
            r["retrieved_on"] = s.name
            out.append(r)
    out.append({"source_id": "med_register_uga", "publisher": "National Drug Authority (Uganda)",
                "title": "National Drug Register of Uganda, human medicines, April 2024", "url": "", "retrieved_on": "2026-12-10",
                "access_method": "PDF supplied by the owner; read by scripts/extract_uga_register.py",
                "archived_copy": f"data/extracted/uga_register_{UGANDA_EDITION}.csv"})
    extra = MED / "reference" / "extra_sources.csv"
    for r in read_csv(extra) if extra.exists() else []:
        m = manifest.get(r["archived_copy"], {})
        r["retrieved_on"] = m.get("retrieved_at_utc", "")[:10] or r["retrieved_on"]
        out.append(r)
    write_csv(MED / "sources.csv", list(out[0]), out)


if __name__ == "__main__":
    raise SystemExit(main())
