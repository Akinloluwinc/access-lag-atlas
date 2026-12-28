"""Build the Biologics slice (data/biologics/) from archived primary feeds & national registers.

Products (4 WHO PQ Biotherapeutics / Biosimilars):
  - trastuzumab       (HER2+ breast/gastric cancer mAb; FDA 1998-09-25, WHO PQ 2019-12-18)
  - rituximab         (CD20 lymphoma/CLL mAb; FDA 1997-11-26, WHO PQ 2020-05-25)
  - insulin_glargine  (Long-acting basal insulin analogue; FDA 2000-04-20, WHO PQ 2023-05-05)
  - tocilizumab       (Anti-IL-6R mAb, COVID-19/inflammatory; EMA 2009-01-16, WHO PQ 2022-02-10)

Extracts:
  - M1 from archived Drugs@FDA (`drugsfda.zip`) and EMA (`ema_medicines.xlsx`)
  - M2 from archived WHO PQ Medicines (`who_pq_medicines.csv`, Product Type == Biotherapeutic Product)
  - M3 across ALL archived national regulatory registers (ZWE, TZA, UGA, RWA, NGA, KEN, ETH, ZAF, BWA, BRA)
    strictly excluding ADCs (Kadcyla, Enhertu), pertuzumab combos (Phesgo), hyaluronidase SC combos,
    and GLP-1 insulin combos (Soliqua/Suliqua)
  - M4/M5 marked not_applicable (Global Fund PQR does not procure oncology/diabetes biologics)
  - M6 from archived curated primary sources in `data/biologics/reference/extra_milestones.csv`

Usage: uv run --no-project --with openpyxl python3 scripts/build_biologics.py
"""
from __future__ import annotations

import collections
import csv
import datetime as dt
import io
import json
import pathlib
import re
import sys
import zipfile

import openpyxl

REPO = pathlib.Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

import check_registers
import in_force_registers
import registers_ken_eth_sen as newreg
import registers_wave1 as w1reg
import registers_wave2 as w2reg
import registers_wave3a as w3areg
from atlas.registry import load_countries, load_products
from med_products import RAW as MED_RAW, REGISTERS, latest_snapshot, read_csv, write_csv

BIO = REPO / "data" / "biologics"
MS_FIELDS = [
    "product_id", "iso3", "milestone_code", "date", "date_precision",
    "status", "source_id", "evidence", "confidence", "notes",
]
MEX_REFERENCE = "mex_cofepris_reference_biologics_2020_02"
CAV_FIELDS = ["product_id", "iso3", "milestone_code", "caveat", "segments", "reason"]
SRC_FIELDS = ["source_id", "publisher", "title", "url", "retrieved_on", "access_method", "archived_copy", "notes"]


def classify_biologic(text: str, form: str = "") -> str | None:
    """Strictly match single-agent IV/basal biologic presentations, rejecting ADCs and combos."""
    blob = f"{text} {form}".lower()
    # Trastuzumab (exclude ADCs emtansine/deruxtecan/duocarmazine, pertuzumab combos, hyaluronidase SC)
    if "trastuzumab" in blob or "herceptin" in blob or "ontruzant" in blob or "ogivri" in blob or "herzuma" in blob or "kanjinti" in blob or "trazimera" in blob:
        if any(x in blob for x in ("emtansine", "deruxtecan", "duocarmazine", "kadcyla", "enhertu", "pertuzumab", "phesgo", "hyaluronidase", "hylecta")):
            return None
        return "trastuzumab"
    # Rituximab (exclude hyaluronidase SC combos)
    if "rituximab" in blob or "mabthera" in blob or "rituxan" in blob or "truxima" in blob or "rixathon" in blob or "ruxience" in blob:
        if any(x in blob for x in ("hyaluronidase", "hycela")):
            return None
        return "rituximab"
    # Insulin glargine (exclude GLP-1 fixed-ratio combos)
    if "glargine" in blob or "lantus" in blob or "basaglar" in blob or "abasaglar" in blob or "semglee" in blob or "toujeo" in blob:
        if any(x in blob for x in ("lixisenatide", "soliqua", "suliqua", "liraglutide")):
            return None
        return "insulin_glargine"
    # Tocilizumab
    if "tocilizumab" in blob or "actemra" in blob or "roactemra" in blob or "tyenne" in blob or "tofidence" in blob:
        return "tocilizumab"
    return None


def extract_m1(snap: pathlib.Path) -> dict[str, dict[str, str]]:
    """Earliest stringent approval from archived Drugs@FDA and EMA tables."""
    cands: dict[str, list[tuple[str, str, str, str]]] = collections.defaultdict(list)

    # Drugs@FDA
    with zipfile.ZipFile(snap / "drugsfda.zip") as z:
        prods: dict[str, tuple[str, str, str]] = {}
        with z.open("Products.txt") as f:
            for r in csv.DictReader(io.TextIOWrapper(f, encoding="latin-1"), delimiter="\t"):
                pid = classify_biologic(f"{r.get('DrugName','')} {r.get('ActiveIngredient','')}", r.get("Form", ""))
                if pid and r["ApplNo"] not in prods:
                    prods[r["ApplNo"]] = (pid, r.get("DrugName", ""), f"{r.get('ActiveIngredient','')} {r.get('Form','')} {r.get('Strength','')}".strip())
        with z.open("Submissions.txt") as f:
            for r in csv.DictReader(io.TextIOWrapper(f, encoding="latin-1"), delimiter="\t"):
                if r["ApplNo"] in prods and r.get("SubmissionType") == "ORIG" and r.get("SubmissionStatus") == "AP":
                    d = (r.get("SubmissionStatusDate") or "")[:10]
                    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
                        pid, dname, desc = prods[r["ApplNo"]]
                        cands[pid].append((d, "med_fda_2026_12_12", f"FDA ORIG AP {d}: ApplNo {r['ApplNo']} {dname} ({desc})", "US FDA original approval from Drugs@FDA."))

    # EMA
    wb = openpyxl.load_workbook(snap / "ema_medicines.xlsx", read_only=True, data_only=True)
    ws = wb.active
    hdr = None
    for row in ws.iter_rows(values_only=True):
        if not row:
            continue
        if hdr is None and any(str(x or "").strip() == "Name of medicine" for x in row):
            hdr = [str(x or "").strip() for x in row]
            continue
        if hdr is None:
            continue
        rec = dict(zip(hdr, row))
        if str(rec.get("Category", "")) != "Human":
            continue
        pid = classify_biologic(f"{rec.get('Name of medicine','')} {rec.get('Active substance','')} {rec.get('International non-proprietary name (INN) / common name','')}")
        if not pid:
            continue
        raw_dt = str(rec.get("Marketing authorisation date") or "").strip()[:10]
        m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", raw_dt)
        iso = f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else (raw_dt if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_dt) else "")
        if iso:
            cands[pid].append((iso, "med_ema_2026_12_12", f"EMA Marketing authorisation {iso}: {rec.get('Name of medicine')} ({rec.get('EMA product number')}, {rec.get('Active substance')})", "EMA human marketing authorisation."))

    out: dict[str, dict[str, str]] = {}
    for pid, items in cands.items():
        items.sort(key=lambda x: x[0])
        d, sid, ev, note = items[0]
        out[pid] = {
            "product_id": pid, "iso3": "", "milestone_code": "M1",
            "date": d, "date_precision": "day", "status": "found",
            "source_id": sid, "evidence": ev, "confidence": "high", "notes": note,
        }
    return out


def extract_m2(snap: pathlib.Path) -> dict[str, dict[str, str]]:
    """Earliest WHO PQ Biotherapeutic listing from archived who_pq_medicines.csv."""
    cands: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    with (snap / "who_pq_medicines.csv").open(encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f):
            if "biotherap" not in (r.get("Product Type") or "").lower():
                continue
            pid = classify_biologic(r.get("INN, Dosage Form and Strength", ""))
            if not pid:
                continue
            raw_d = re.sub(r"\s+", " ", (r.get("Date of Prequalification") or "").strip())
            try:
                iso = dt.datetime.strptime(raw_d, "%d %b, %Y").strftime("%Y-%m-%d")
            except ValueError:
                continue
            ev = f"WHO PQ {iso}: {r['WHO Reference Number']} {r['INN, Dosage Form and Strength']} ({r['Applicant']}; {r['Basis of Listing']})"
            cands[pid].append((iso, ev))

    out: dict[str, dict[str, str]] = {}
    for pid, items in cands.items():
        items.sort(key=lambda x: x[0])
        d, ev = items[0]
        out[pid] = {
            "product_id": pid, "iso3": "", "milestone_code": "M2",
            "date": d, "date_precision": "day", "status": "found",
            "source_id": "med_who_pq_2026_12_12", "evidence": ev, "confidence": "high",
            "notes": f"Earliest WHO prequalified biotherapeutic product ({len(items)} prequalified presentations listed).",
        }
    return out


def scan_registers() -> dict[tuple[str, str], list[dict[str, str]]]:
    """Scan all archived national regulatory registers for single-agent biologic entries."""
    hits: dict[tuple[str, str], list[dict[str, str]]] = collections.defaultdict(list)

    def add(iso: str, sid: str, text: str, form: str, brand: str, reg_no: str, holder: str, date: str, prec: str, kind: str, shown: str):
        pid = classify_biologic(text, form)
        if not pid:
            return
        hits[(pid, iso)].append({
            "source_id": sid, "brand": brand, "reg_no": reg_no, "holder": holder,
            "date": date, "date_precision": prec, "date_kind": kind, "date_shown": shown,
        })

    # ZWE MCAZ
    snap = latest_snapshot(REGISTERS / "ZWE")
    for r in json.loads((snap / "human_medicines.json").read_text(encoding="utf-8"))["Data"]:
        d = (r.get("Date_Registered") or "")[:10]
        add("ZWE", "mcaz_register_2026_12_10", f"{r.get('Generic_Name') or ''} {r.get('Trade_Name') or ''}",
            r.get("Forms") or "", (r.get("Trade_Name") or "").strip(), (r.get("Registration_No") or "").strip(),
            (r.get("PrincipalName") or "").strip(), d, "day" if d else "", "first_registration" if d else "none",
            f"Date Registered {d}")

    # TZA TMDA
    snap = latest_snapshot(REGISTERS / "TZA")
    for path in sorted(snap.glob("registered_medicines_skip*.json")):
        for r in json.loads(path.read_text(encoding="utf-8"))["data"]:
            number = re.sub(r"\s+", " ", r.get("certificate_no") or "").strip()
            m = re.match(r"(?:TAN|TZ)\s*(\d\d)", number)
            year = check_registers.century(m.group(1)) if m else ""
            text = " ".join(str(r.get(k) or "") for k in ("generic_name", "brand_name", "active_ingredient"))
            issued = (r.get("certificate_issue_date") or "")[:10]
            exact = bool(year) and issued[:4] == year
            add("TZA", "tmda_register_2026_12_10", text, r.get("dosage_form") or "", (r.get("brand_name") or "").strip(),
                number, (r.get("registrant") or "").strip(), issued if exact else year,
                "day" if exact else ("year" if year else ""), "first_registration" if year else "none",
                f"certificate_issue_date {issued}" if exact else f"year {year} in certificate number")

    # UGA NDA
    uga_csv = REPO / "data" / "extracted" / "uga_register_2024-04.csv"
    if uga_csv.exists():
        for r in read_csv(uga_csv):
            add("UGA", "nda_uga_register_2024_04", f"{r['generic']} {r['name']}", r["dosage_form"], r["name"],
                r["reg_no"], r["license_holder"], r["registration_date"], r["date_precision"],
                "first_registration" if r["registration_date"] else "none", f"Date of registration {r['registration_date_raw']}")

    # RWA FDA
    snap = latest_snapshot(REGISTERS / "RWA")
    page = (snap / "human_medicines_register.html").read_text(encoding="utf-8")
    for m in re.finditer(r'<tr class="hm-reg-row[^"]*"(.*?)>\s*<td', page, re.S):
        a = {k: check_registers.clean(v) for k, v in re.findall(r'data-([a-z-]+)="([^"]*)"', m.group(1))}
        d = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", a.get("regdate", ""))
        iso_d = f"{d.group(3)}-{d.group(2)}-{d.group(1)}" if d else ""
        ren = bool(re.search(r"-R\d+$", re.sub(r"\s+", "", a.get("regno", "")).upper()))
        add("RWA", "rwanda_fda_register_2026_12_10", f"{a.get('generic','')} {a.get('brand','')}", a.get("form", ""),
            a.get("brand", ""), a.get("regno", ""), a.get("mah", ""), iso_d, "day" if iso_d else "",
            "renewal" if ren else ("first_by_rwanda_fda" if iso_d else "none"), f"Reg. Date {a.get('regdate','')}")

    # NGA NAFDAC (six-digit first-issue numbers only; reject current_licence renewals)
    snap = latest_snapshot(REGISTERS / "NGA")
    judged = check_registers.load_nga(snap)
    raw = [r for path in sorted(snap.glob("register_products_start*.json"))
           for r in json.loads(path.read_text(encoding="utf-8"))["data"]]
    for r, j in zip(raw, judged):
        text = " ".join(check_registers.clean(str(x or "")) for x in (r.get("ingredient_name"), r.get("product_name"), r.get("composition")))
        kind = "number_issue" if j["date_is"].startswith("first issue") else "current_licence"
        add("NGA", "nafdac_greenbook_2026_12_10", text, r.get("form_name") or "", j["brand"], j["registration_no"],
            j["holder"], j["date_field"], "day" if j["date_field"] else "", kind, f"approval_date {j['date_field']}; {j['date_is']}")

    # KEN PPB
    snap = latest_snapshot(REGISTERS / "KEN")
    for r in newreg.load_ken(snap):
        shown = r["date_note"] if r["date_precision"] == "day" else f"year {r['date']} from registration number"
        add("KEN", "med_register_ken", f"{r['inn']} {r['trade_name']} {r['found_by_search']}", r["form"],
            r["trade_name"], r["registration_no"], r["holder"], r["date"], r["date_precision"], r["date_kind"], shown)

    # ETH EFDA (new_registration & variation only; reject renewal)
    snap = latest_snapshot(REGISTERS / "ETH")
    for r in newreg.load_eth(snap):
        d = r["licence_began"] if r["date_kind"] == "variation" else r["approval_date"]
        add("ETH", "med_register_eth", r["name"], r["form"], r["brand"], r["registration_no"], r["holder"],
            d, "day" if d else "", r["date_kind"], f"Approval Date {r['approval_date']}")

    # Wave 1: ZAF SAHPRA, BWA BOMRA
    for iso, sid, loader in (
        ("ZAF", "sahpra_zaf_register_2026_12_22", w1reg.load_zaf),
        ("BWA", "bomra_bwa_register_2026_12_22", w1reg.load_bwa),
    ):
        snap = latest_snapshot(REGISTERS / iso)
        for r in loader(snap):
            add(iso, sid, f"{r['ingredients']} {r['brand']}", r["form"], r["brand"], r["registration_no"],
                r["holder"], r["date"], r["date_precision"], r["date_kind"], r["date_shown"])

    # Wave 2: BRA ANVISA
    snap = latest_snapshot(REGISTERS / "BRA")
    for r in w2reg.load_bra(snap):
        add("BRA", "bra_anvisa_meds_2026_12_23", f"{r['ingredients']} {r['brand']}", r["form"], r["brand"],
            r["registration_no"], r["holder"], r["date"], r["date_precision"], r["date_kind"], r["date_shown"])

    # Wave 3A: MEX COFEPRIS (2001-2026 newly issued registrations)
    if (REGISTERS / "MEX").exists():
        for r in w3areg.load_mex():
            add("MEX", "mex_cofepris_register_2026_12_28", f"{r['ingredients']} {r['brand']}", r["form"], r["brand"],
                r["registration_no"], r["holder"], r["date"], r["date_precision"], r["date_kind"], r["date_shown"])
        # The yearly lists start in 2001. This one names the original brands, also those registered before.
        for r in w3areg.load_mex_reference():
            add("MEX", MEX_REFERENCE, f"{r['ingredients']} {r['brand']}", r["form"], r["brand"],
                r["registration_no"], r["holder"], r["date"], r["date_precision"], r["date_kind"], r["date_shown"])

    return hits


def main() -> int:
    BIO.mkdir(parents=True, exist_ok=True)
    snap = latest_snapshot(MED_RAW)
    prods = load_products("biologic")
    ctrys = load_countries("biologic")

    m1_map = extract_m1(snap)
    m2_map = extract_m2(snap)
    reg_hits = scan_registers()

    extra_path = BIO / "reference" / "extra_milestones.csv"
    extras = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in read_csv(extra_path)} if extra_path.exists() else {}

    rows: list[dict[str, str]] = []
    caveats: list[dict[str, str]] = []

    for p in prods:
        pid = p["product_id"]
        rows.append(m1_map[pid])
        rows.append(m2_map[pid])

    usable_kinds = {"first_registration", "first_by_rwanda_fda", "new_registration", "number_issue"}
    reg_source_by_iso = {
        "ZWE": "mcaz_register_2026_12_10",
        "TZA": "tmda_register_2026_12_10",
        "UGA": "nda_uga_register_2024_04",
        "RWA": "rwanda_fda_register_2026_12_10",
        "NGA": "nafdac_greenbook_2026_12_10",
        "KEN": "med_register_ken",
        "ETH": "med_register_eth",
        "ZAF": "sahpra_zaf_register_2026_12_22",
        "BWA": "bomra_bwa_register_2026_12_22",
        "BRA": "bra_anvisa_meds_2026_12_23",
        "MEX": "mex_cofepris_register_2026_12_28",
    }

    for p in prods:
        pid = p["product_id"]
        for c in ctrys:
            iso = c["iso3"]
            # M3
            entries = reg_hits.get((pid, iso), [])
            usable = [e for e in entries if e["date"] and e["date_kind"] in usable_kinds]
            # COFEPRIS's yearly lists start in 2001. For an older product, its list of original brands is needed.
            before_lists = iso == "MEX" and m1_map[pid]["date"][:4] < "2001"
            if not before_lists:
                usable = [e for e in usable if e["source_id"] != MEX_REFERENCE]
            if usable:
                usable.sort(key=lambda e: (e["date"], 0 if e["date_precision"] == "day" else 1, e["source_id"] != MEX_REFERENCE))
                best = usable[0]
                ev = f"{best['brand']} | {best['reg_no']} | {best['holder']}" if iso == "KEN" and best["date_precision"] == "year" else f"{best['brand']} | {best['reg_no']} | {best['date_shown']} | {best['holder']}"
                conf = "high" if best["date_precision"] == "day" and best["date_kind"] == "first_registration" else "medium"
                note = f"Earliest of {len(usable)} dated single-agent registration(s) in {c['regulator']}."
                if iso == "KEN" and best["date_precision"] == "year":
                    note += f" Year {best['date']} taken from PPB registration number prefix ({best['reg_no']}); renewal date excluded."
                if iso in {"RWA", "NGA", "KEN", "ETH"}:
                    caveats.append({
                        "product_id": pid, "iso3": iso, "milestone_code": "M3",
                        "caveat": "upper_bound", "segments": "",
                        "reason": f"{c['regulator']} register is active-only or floor-bounded; an earlier lapsed/pre-floor biologic registration cannot be ruled out.",
                    })
                    note += " Treated as upper_bound because register is active-only or floor-bounded."
                elif iso in in_force_registers.REASONS:
                    caveats.append({
                        "product_id": pid, "iso3": iso, "milestone_code": "M3",
                        "caveat": "upper_bound", "segments": "",
                        "reason": in_force_registers.REASONS[iso],
                    })
                    note += in_force_registers.NOTE
                elif before_lists and best["source_id"] == MEX_REFERENCE:
                    note = (f"{best['brand']} is the original brand, and {best['reg_no']} is its first registration: a COFEPRIS number "
                            f"keeps the year in which it was given ({best['date']}). COFEPRIS lists it among its reference biotech medicines.")
                elif before_lists:
                    caveats.append({
                        "product_id": pid, "iso3": iso, "milestone_code": "M3",
                        "caveat": "upper_bound", "segments": "",
                        "reason": "COFEPRIS annual Alopáticos issued-registration PDFs start in 2001 (floor_year=2001); this biologic received global M1 approval before 2001, so an earlier registration in Mexico cannot be ruled out.",
                    })
                    note += " Treated as upper_bound because COFEPRIS PDF archive starts in 2001 while global M1 preceded 2001."
                rows.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "date": best["date"], "date_precision": best["date_precision"], "status": "found",
                    "source_id": best["source_id"], "evidence": ev, "confidence": conf, "notes": note,
                })
            elif entries:
                # Listed only as renewal / current_licence
                e0 = entries[0]
                rows.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": e0["source_id"], "evidence": "", "confidence": "medium",
                    "notes": f"Listed in {c['regulator']} ({len(entries)} entry/entries, e.g. {e0['brand']} {e0['reg_no']}) only as current-cycle/renewal without verifiable first-registration date.",
                })
            else:
                sid = reg_source_by_iso.get(iso, "")
                note = f"Not listed in archived {c['regulator']} snapshot." if sid else f"No machine-readable dated register archived for {c['name']} ({c['regulator']})."
                rows.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": sid, "evidence": "", "confidence": "low" if not sid else "medium", "notes": note,
                })

            # M4 & M5: not_applicable (Global Fund / Gavi do not procure oncology/diabetes biologics)
            for code in ("M4", "M5"):
                rows.append({
                    "product_id": pid, "iso3": iso, "milestone_code": code,
                    "date": "", "date_precision": "", "status": "not_applicable",
                    "source_id": "", "evidence": "", "confidence": "",
                    "notes": "No global pooled donor procurement feed (Global Fund/Gavi) covers oncology/diabetes biologics.",
                })

            # M6
            ext = extras.get((pid, iso, "M6"))
            if ext:
                rows.append({f: ext.get(f, "") for f in MS_FIELDS})
            else:
                rows.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M6",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": "", "evidence": "", "confidence": "low",
                    "notes": "Public-sector national formulary/reimbursement introduction date not yet archived from primary ministry/HTA records.",
                })

    # Write biologics slice files
    sources = [
        {
            "source_id": "bra_anvisa_meds_2026_12_23",
            "publisher": "ANVISA (Agência Nacional de Vigilância Sanitária, Brazil)",
            "title": "Dados Abertos — Medicamentos Registrados (DADOS_ABERTOS_MEDICAMENTOS.csv)",
            "url": "https://dados.anvisa.gov.br/dados/DADOS_ABERTOS_MEDICAMENTOS.csv",
            "retrieved_on": "2026-12-23",
            "access_method": "scripted bulk open-data CSV download (gzipped)",
            "archived_copy": "sources/registers/BRA/2026-12-23/anvisa_medicamentos.csv.gz",
            "notes": "230,420 active and inactive entries; DATA_FINALIZACAO_PROCESSO preserves first registration day.",
        },
        {
            "source_id": "mex_cofepris_register_2026_12_28",
            "publisher": "COFEPRIS (Comisión Federal para la Protección contra Riesgos Sanitarios, Mexico)",
            "title": "Registros Sanitarios de Medicamentos Alopáticos Expedidos (2001-2026 PDFs) & Vacunas.pdf",
            "url": "https://www.gob.mx/cofepris/documentos/registros-sanitarios-medicamentos",
            "retrieved_on": "2026-12-28",
            "access_method": "scripted bulk PDF archive download (parsed via scripts/registers_wave3a.py)",
            "archived_copy": "sources/registers/MEX/2026-12-28/",
            "notes": "Annual PDFs of newly issued registrations (renewals/prórrogas separate); floor_year=2001; Vigencia - 5y day precision where diff==5 (99.8% of 4,415 dated rows).",
        },
        {
            "source_id": MEX_REFERENCE,
            "publisher": "COFEPRIS (Comisión Federal para la Protección contra Riesgos Sanitarios, Mexico)",
            "title": "Listado de Medicamentos Biotecnológicos de Referencia, versión 9 (February 2020)",
            "url": w3areg.REF_URL,
            "retrieved_on": "2026-12-28",
            "access_method": (
                "copy of COFEPRIS's own file saved by the project owner in a browser from the Internet Archive's Wayback Machine "
                f"(capture of 2022-07-08: https://web.archive.org/web/20220708232554/{w3areg.REF_URL}) and uploaded 2026-12-28, because "
                "the original address answered 404 that day. The file's own properties give 12 March 2020 as its date. "
                "Parsed via scripts/registers_wave3a.py."
            ),
            "archived_copy": f"sources/registers/MEX/2026-12-28/{w3areg.REF_PDF}",
            "notes": (
                "69 original biotech medicines with brand, registration number and holder. The number keeps the year in which it was first "
                "given: of the 45 numbers from 2001 to 2016, 44 stand beside the same brand in COFEPRIS's yearly list of that year, and one "
                "(225M2009) is missing from the list of 2009 (DEC-2026-12-28-03)."
            ),
        },
    ]
    write_csv(BIO / "sources.csv", SRC_FIELDS, sources)
    write_csv(BIO / "milestones.csv", MS_FIELDS, rows)
    write_csv(BIO / "milestone_caveats.csv", CAV_FIELDS, caveats)

    found_m3 = sum(1 for r in rows if r["milestone_code"] == "M3" and r["status"] == "found")
    found_m6 = sum(1 for r in rows if r["milestone_code"] == "M6" and r["status"] == "found")
    print(f"Biologics slice built: {len(prods)} products x {len(ctrys)} countries = {len(rows)} milestones (M1=4, M2=4, M3={found_m3}, M6={found_m6}, caveats={len(caveats)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
