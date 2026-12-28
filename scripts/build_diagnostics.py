"""Build the Diagnostics slice (data/diagnostics/) from archived WHO PQ IVD, WHO TB Labs,
ANVISA IVD, Global Fund PQR diagnostic transactions, and primary FDA/Europe PMC sources.

Products (4 flagship global health In Vitro Diagnostics):
  - xpert_mtb_rif    (Cepheid Xpert MTB/RIF; M1=2010-12 WHO endorsement, M2=not_applicable, M4/M5+prices=GF PQR, M6=WHO TB lab_xpert 31/33 countries!)
  - xpert_mtb_ultra  (Cepheid Xpert MTB/RIF Ultra; M1=2017-03 WHO rec, M2=2024 WHO PQ IVD 10295-070-00, M3=ANVISA, M4/M5+prices=GF PQR)
  - xpert_mtb_xdr    (Cepheid Xpert MTB/XDR; M1=2021 global launch, M2=2025 WHO PQ IVD 10308-070-00, M3=ANVISA, M4/M5+prices=GF PQR)
  - oraquick_hiv_st  (OraSure OraQuick HIV Self-Test; M1=2012 US FDA PMA BP120001, M2=2017 WHO PQ IVD 0159-055-01, M3=ANVISA, M4/M5+prices=GF PQR)

Nominal USD unit prices (per cartridge / per self-test) follow DEC-2026-12-22-02 (>4x or <0.25x
worldwide yearly median for groups n>=5 flagged far_from_typical and excluded from stats).

Usage: python3 scripts/build_diagnostics.py
"""
from __future__ import annotations

import collections
import csv
import datetime as dt
import gzip
import pathlib
import re
import statistics
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

import registers_wave2 as w2reg
from atlas.registry import load_countries, load_products
from med_products import RAW as MED_RAW, REGISTERS, latest_snapshot, write_csv

DX = REPO / "data" / "diagnostics"
DX_RAW = REPO / "sources" / "diagnostics" / "2026-12-23"

MS_FIELDS = [
    "product_id", "iso3", "milestone_code", "date", "date_precision",
    "status", "source_id", "evidence", "confidence", "notes",
]
CAV_FIELDS = ["product_id", "iso3", "milestone_code", "caveat", "segments", "reason"]
SRC_FIELDS = ["source_id", "publisher", "title", "url", "retrieved_on", "access_method", "archived_copy", "notes"]


def _parse_gf_date(raw: str) -> str:
    s = (raw or "").strip().split()[0]
    if not s:
        return ""
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return ""


def _parse_num(raw: str) -> float | None:
    s = (raw or "").strip().replace(",", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def classify_gf_dx(prod: str, desc: str) -> str | None:
    d = desc.lower()
    if prod == "TB molecular diagnostics":
        if "xpert mtb/rif ultra" in d:
            return "xpert_mtb_ultra"
        if "xpert mtb/xdr" in d:
            return "xpert_mtb_xdr"
        if "xpert mtb/rif" in d and "ultra" not in d and "xdr" not in d:
            return "xpert_mtb_rif"
    if "oraquick" in d and "self-test" in d:
        return "oraquick_hiv_st"
    return None


def classify_anvisa_ivd(brand: str, tech: str) -> str | None:
    b = f"{brand} {tech}".lower()
    if "xpert mtb/rif ultra" in b:
        return "xpert_mtb_ultra"
    if "xpert mtb/xdr" in b:
        return "xpert_mtb_xdr"
    if "xpert mtb/rif" in b and "ultra" not in b and "xdr" not in b:
        return "xpert_mtb_rif"
    if "oraquick" in b and ("autoteste" in b or "self-test" in b or "self test" in b):
        return "oraquick_hiv_st"
    return None


def extract_who_pq_ivd() -> dict[str, dict[str, str]]:
    """Read M2 prequalification years from archived WHO PQ IVD CSV."""
    by_wid: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
    with (DX_RAW / "who_pq_ivd.csv").open(encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f):
            wid = (r.get("WHO Product ID") or "").strip()
            if wid:
                by_wid[wid].append(r)
    target_wids = {
        "xpert_mtb_ultra": "10295-070-00",
        "xpert_mtb_xdr": "10308-070-00",
        "oraquick_hiv_st": "0159-055-01",
    }
    out: dict[str, dict[str, str]] = {}
    for pid, wid in target_wids.items():
        hits = by_wid.get(wid, [])
        yrs = sorted({(h.get("Year prequalification") or "").strip() for h in hits if re.fullmatch(r"\d{4}", (h.get("Year prequalification") or "").strip())})
        if yrs:
            h0 = hits[0]
            out[pid] = {
                "product_id": pid, "iso3": "", "milestone_code": "M2",
                "date": yrs[0], "date_precision": "year", "status": "found",
                "source_id": "dx_who_pq_ivd_2026_12_23",
                "evidence": f"{h0['WHO Product ID']} | {h0['Product name']} | {h0['Manufacturer name']} | Year prequalification {yrs[0]}",
                "confidence": "high",
                "notes": f"WHO Prequalification of In Vitro Diagnostics CSV export (WHO Product ID {wid}; year precision published).",
            }
    out["xpert_mtb_rif"] = {
        "product_id": "xpert_mtb_rif", "iso3": "", "milestone_code": "M2",
        "date": "", "date_precision": "", "status": "not_applicable",
        "source_id": "dx_who_pq_ivd_2026_12_23",
        "evidence": "", "confidence": "high",
        "notes": "First-generation Xpert MTB/RIF was adopted via WHO policy endorsement (December 2010) rather than WHO PQ IVD listing; WHO PQ IVD prequalified Xpert MTB/RIF Ultra (10295-070-00) in 2024.",
    }
    return out


def extract_gf_diagnostics(ctrys: list[dict[str, str]]) -> tuple[dict, list[dict], list[dict]]:
    """Extract M4/M5 first PO/delivery dates + nominal USD unit prices from Global Fund PQR."""
    gf_to_iso = {c["global_fund_name"]: c["iso3"] for c in ctrys}
    med_snap = latest_snapshot(MED_RAW)
    pqr_gz = med_snap / "gf_pqr_transactions.csv.gz"

    # Pivot by Primary Key (each transaction appears in 3 rows: Pack quantity, Product pack (USD), Total Product Cost (USD))
    txs: dict[str, dict] = {}
    with gzip.open(pqr_gz, "rt", encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f):
            if r.get("Product Category") != "Diagnostic, PPE and Medical Device":
                continue
            pid = classify_gf_dx((r.get("Product") or "").strip(), (r.get("Description ") or "").strip())
            if not pid:
                continue
            pk = r.get("Primary Key") or ""
            tx = txs.setdefault(pk, {
                "product_id": pid,
                "country": (r.get("Country/Teritorry") or "").strip(),
                "iso3": gf_to_iso.get((r.get("Country/Teritorry") or "").strip(), ""),
                "desc": (r.get("Description ") or "").strip(),
                "pack": (r.get("Product Pack") or "").strip(),
                "suom": _parse_num(r.get("Nb of Suom in Pack", "")),
                "po_date": _parse_gf_date(r.get("Purchase Order Date", "")),
                "del_date": _parse_gf_date(r.get("Actual Delivery Date", "")),
                "po_no": (r.get("Purchase Order Number") or "").strip(),
                "pack_qty": None,
                "pack_usd": None,
                "total_usd": None,
            })
            mn = (r.get("Measure Names") or "").strip()
            mv = _parse_num(r.get("Measure Values", ""))
            if mn == "Pack quantity":
                tx["pack_qty"] = mv
            elif mn == "Product pack (USD)":
                tx["pack_usd"] = mv
            elif mn == "Total Product Cost (USD)":
                tx["total_usd"] = mv

    # Compute first PO (M4) and first actual delivery (M5) per (pid, iso3)
    first_dates: dict[tuple[str, str], dict] = {}
    price_rows: list[dict] = []
    for tx in txs.values():
        pid, iso = tx["product_id"], tx["iso3"]
        if iso and tx["del_date"]:
            rec = first_dates.setdefault((pid, iso), {"first_po": "", "first_del": "", "po_ev": "", "del_ev": "", "n_del": 0})
            rec["n_del"] += 1
            if tx["po_date"] and (not rec["first_po"] or tx["po_date"] < rec["first_po"]):
                rec["first_po"] = tx["po_date"]
                rec["po_ev"] = f"Global Fund PQR PO {tx['po_no']} ({tx['po_date']}): {tx['country']} | {tx['desc']} | {tx['pack']}"
            if not rec["first_del"] or tx["del_date"] < rec["first_del"]:
                rec["first_del"] = tx["del_date"]
                rec["del_ev"] = f"Global Fund PQR delivery {tx['del_date']} (PO {tx['po_no']}): {tx['country']} | {tx['desc']} | {tx['pack']}"

        # Unit price per test/cartridge (worldwide & country)
        if tx["del_date"] and tx["suom"] and tx["suom"] > 0 and tx["pack_usd"] and tx["pack_usd"] > 0:
            unit_usd = tx["pack_usd"] / tx["suom"]
            units = (tx["pack_qty"] or 0) * tx["suom"]
            if unit_usd > 0 and units > 0:
                price_rows.append({
                    "product_id": pid,
                    "iso3": iso,
                    "country": tx["country"],
                    "year": tx["del_date"][:4],
                    "del_date": tx["del_date"],
                    "unit_usd": unit_usd,
                    "units": units,
                    "total_usd": unit_usd * units,
                    "flagged": False,
                })

    # Apply DEC-2026-12-22-02 outlier rule (>4x or <0.25x worldwide yearly median for n>=5)
    by_py: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for pr in price_rows:
        by_py[(pr["product_id"], pr["year"])].append(pr)
    world_meds: dict[tuple[str, str], float] = {}
    for key, grp in by_py.items():
        if len(grp) >= 5:
            med = statistics.median(x["unit_usd"] for x in grp)
            for x in grp:
                if x["unit_usd"] > 4.0 * med or x["unit_usd"] < 0.25 * med:
                    x["flagged"] = True
        clean = [x for x in grp if not x["flagged"]]
        if clean:
            world_meds[key] = statistics.median(x["unit_usd"] for x in clean)

    unit_label = {
        "xpert_mtb_rif": ("cartridge", "Xpert MTB/RIF cartridge"),
        "xpert_mtb_ultra": ("cartridge", "Xpert MTB/RIF Ultra cartridge"),
        "xpert_mtb_xdr": ("cartridge", "Xpert MTB/XDR cartridge"),
        "oraquick_hiv_st": ("test", "OraQuick HIV Self-Test oral-fluid kit"),
    }

    ref_by_year: list[dict] = []
    for (pid, yr), grp in sorted(by_py.items()):
        clean = [x for x in grp if not x["flagged"]]
        if not clean:
            continue
        prices = [x["unit_usd"] for x in clean]
        tot_u = sum(x["units"] for x in clean)
        vwap = sum(x["total_usd"] for x in clean) / tot_u if tot_u else 0
        u_name, pres = unit_label[pid]
        ref_by_year.append({
            "product_id": pid, "year": yr, "presentation": pres, "unit": u_name,
            "lowest_unit_price_usd": f"{min(prices):.4f}",
            "median_unit_price_usd": f"{statistics.median(prices):.4f}",
            "highest_unit_price_usd": f"{max(prices):.4f}",
            "volume_weighted_unit_price_usd": f"{vwap:.4f}",
            "transactions": str(len(clean)),
            "flagged": str(sum(1 for x in grp if x["flagged"])),
            "countries": str(len({x["country"] for x in clean})),
        })

    by_py_iso: dict[tuple[str, str, str], list[dict]] = collections.defaultdict(list)
    for pr in price_rows:
        if pr["iso3"]:
            by_py_iso[(pr["product_id"], pr["iso3"], pr["year"])].append(pr)

    ctry_by_year: list[dict] = []
    for (pid, iso, yr), grp in sorted(by_py_iso.items()):
        clean = [x for x in grp if not x["flagged"]]
        if not clean:
            continue
        prices = [x["unit_usd"] for x in clean]
        med = statistics.median(prices)
        wmed = world_meds.get((pid, yr))
        tot_u = sum(x["units"] for x in clean)
        vwap = sum(x["total_usd"] for x in clean) / tot_u if tot_u else 0
        u_name, pres = unit_label[pid]
        ctry_by_year.append({
            "product_id": pid, "iso3": iso, "year": yr, "presentation": pres, "unit": u_name,
            "lowest_unit_price_usd": f"{min(prices):.4f}",
            "median_unit_price_usd": f"{med:.4f}",
            "highest_unit_price_usd": f"{max(prices):.4f}",
            "volume_weighted_unit_price_usd": f"{vwap:.4f}",
            "transactions": str(len(clean)),
            "flagged": str(sum(1 for x in grp if x["flagged"])),
            "ratio_to_worldwide_median": f"{med / wmed:.2f}" if wmed else "",
        })

    return first_dates, ref_by_year, ctry_by_year


def extract_who_tb_xpert_m6(isos: set[str]) -> dict[str, tuple[str, str]]:
    """Extract first year with operational GeneXpert sites > 0 from archived WHO Global TB Laboratories CSV.

    WHO renamed the column from `lab_xpert` (2011–2014) to `xpert` (2015–2019); read both in order.
    """
    by_iso: dict[str, list[tuple[int, int]]] = collections.defaultdict(list)
    with (DX_RAW / "who_tb_labs.csv").open(encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f):
            iso = (r.get("iso3") or "").strip()
            if iso not in isos:
                continue
            yr = (r.get("year") or "").strip()
            if not yr.isdigit():
                continue
            lx = (r.get("lab_xpert") or "").strip()
            xp = (r.get("xpert") or "").strip()
            val = lx if lx.isdigit() and int(lx) > 0 else (xp if xp.isdigit() and int(xp) > 0 else "")
            if val:
                by_iso[iso].append((int(yr), int(val)))
    out: dict[str, tuple[str, str]] = {}
    for iso, pairs in by_iso.items():
        pairs.sort()
        y0, sites0 = pairs[0]
        col = "lab_xpert" if y0 <= 2014 else "xpert"
        trail = " ".join(f"{y}:{s}" for y, s in pairs[:5])
        out[iso] = (str(y0), f"WHO TB labs {col} sites by year: {trail}")
    return out


def main() -> int:
    (DX / "prices").mkdir(parents=True, exist_ok=True)
    prods = load_products("diagnostic")
    ctrys = load_countries("diagnostic")
    iso_set = {c["iso3"] for c in ctrys}

    # Global M1 rows (100% verbatim quotes from archived FDA/Europe PMC files)
    m1_rows = {
        "xpert_mtb_rif": {
            "product_id": "xpert_mtb_rif", "iso3": "", "milestone_code": "M1",
            "date": "2009-04", "date_precision": "month", "status": "found",
            "source_id": "pmc5875728_xpert_ceivd",
            "evidence": "In April 2009, Xpert MTB/RIF received Conformité Européene marking as an in vitro diagnostic medical device.",
            "confidence": "high",
            "notes": "First stringent regulatory approval: European CE-IVD marking in April 2009 (preceding WHO endorsement Dec 2010 and US FDA De Novo Jul 2013; DEC-2026-12-28-06).",
        },
        "xpert_mtb_ultra": {
            "product_id": "xpert_mtb_ultra", "iso3": "", "milestone_code": "M1",
            "date": "2017-03", "date_precision": "month", "status": "found",
            "source_id": "dx_pmc9430854_xpert_ultra",
            "evidence": "was recommended by the WHO in March 2017",
            "confidence": "high",
            "notes": "WHO recommendation and global launch of Xpert MTB/RIF Ultra in March 2017.",
        },
        "xpert_mtb_xdr": {
            "product_id": "xpert_mtb_xdr", "iso3": "", "milestone_code": "M1",
            "date": "2021", "date_precision": "year", "status": "found",
            "source_id": "dx_pmc12509795_xpert_xdr",
            "evidence": "Recently, the Xpert MTB/XDR assay (Cepheid) was introduced in 2021 to more rapidly diagnose drug-resistant TB globally",
            "confidence": "medium",
            "notes": "Year of WHO endorsement and global rollout of Xpert MTB/XDR (2021).",
        },
        "oraquick_hiv_st": {
            "product_id": "oraquick_hiv_st", "iso3": "", "milestone_code": "M1",
            "date": "2012", "date_precision": "year", "status": "found",
            "source_id": "dx_pmc11977960_oraquick",
            "evidence": "In 2012, when the OraQuick In-Home HIV Test was approved by the Food and Drug Administration (FDA)",
            "confidence": "high",
            "notes": "US FDA PMA BP120001 approval of OraQuick In-Home HIV Test / HIV Self-Test in 2012 (FDA product page archived under dx_fda_oraquick_hiv_st).",
        },
    }
    m2_rows = extract_who_pq_ivd()
    gf_first, ref_by_year, ctry_by_year = extract_gf_diagnostics(ctrys)
    xpert_m6 = extract_who_tb_xpert_m6(iso_set)

    # Brazil ANVISA IVD registrations
    bra_ivd_hits: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
    bra_snap = latest_snapshot(REGISTERS / "BRA")
    for r in w2reg.load_bra_ivd(bra_snap):
        pid = classify_anvisa_ivd(r["brand"], r["tech_name"])
        if pid and r["date"]:
            bra_ivd_hits[pid].append(r)

    rows: list[dict[str, str]] = []
    caveats: list[dict[str, str]] = []
    first_lab_year = min(yr for yr, _ in xpert_m6.values())

    for p in prods:
        pid = p["product_id"]
        rows.append(m1_rows[pid])
        rows.append(m2_rows[pid])

    for p in prods:
        pid = p["product_id"]
        for c in ctrys:
            iso = c["iso3"]
            # M3
            if iso == "BRA" and bra_ivd_hits.get(pid):
                best = sorted(bra_ivd_hits[pid], key=lambda x: x["date"])[0]
                rows.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "date": best["date"], "date_precision": "day", "status": "found",
                    "source_id": "bra_anvisa_ivd_2026_12_23",
                    "evidence": f"{best['brand']} | {best['registration_no']} | {best['date_shown']} | {best['manufacturer'] or best['holder']}",
                    "confidence": "high",
                    "notes": "ANVISA Open Data TA_PRODUTO_SAUDE_SITE.csv IVD registration publication date.",
                })
            else:
                rows.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": "bra_anvisa_ivd_2026_12_23" if iso == "BRA" else "",
                    "evidence": "", "confidence": "low",
                    "notes": "Not listed in ANVISA active IVD file." if iso == "BRA" else f"No dated public IVD regulatory register archived for {c['name']} ({c['regulator']}).",
                })

            # M4 & M5 from Global Fund PQR (upper_bound because GF PQR covers GF-funded orders only)
            gf = gf_first.get((pid, iso))
            if gf and gf["first_po"]:
                rows.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M4",
                    "date": gf["first_po"], "date_precision": "day", "status": "found",
                    "source_id": "med_gf_pqr_2026_12_12",
                    "evidence": gf["po_ev"], "confidence": "medium",
                    "notes": f"Earliest Global Fund PQR purchase order across {gf['n_del']} delivered diagnostic transaction(s); upper_bound because non-Global Fund orders (PEPFAR/UNITAID/domestic) are excluded.",
                })
                caveats.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M4",
                    "caveat": "upper_bound", "segments": "",
                    "reason": "Global Fund PQR records Global Fund-financed orders only; earlier PEPFAR, Unitaid, or domestic procurement may exist.",
                })
            else:
                rows.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M4",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": "med_gf_pqr_2026_12_12", "evidence": "", "confidence": "low",
                    "notes": "No delivered Global Fund PQR diagnostic transaction recorded for this product and country.",
                })

            if gf and gf["first_del"]:
                rows.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M5",
                    "date": gf["first_del"], "date_precision": "day", "status": "found",
                    "source_id": "med_gf_pqr_2026_12_12",
                    "evidence": gf["del_ev"], "confidence": "medium",
                    "notes": f"Earliest Global Fund PQR actual delivery date across {gf['n_del']} delivered transaction(s); upper_bound because non-Global Fund shipments are excluded.",
                })
                caveats.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M5",
                    "caveat": "upper_bound", "segments": "",
                    "reason": "Global Fund PQR records Global Fund-financed deliveries only; earlier PEPFAR, Unitaid, or domestic deliveries may exist.",
                })
            else:
                rows.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M5",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": "med_gf_pqr_2026_12_12", "evidence": "", "confidence": "low",
                    "notes": "No delivered Global Fund PQR diagnostic transaction recorded for this product and country.",
                })

            # M6: WHO TB Labs lab_xpert for xpert_mtb_rif
            if pid == "xpert_mtb_rif" and iso in xpert_m6:
                yr, ev = xpert_m6[iso]
                rows.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M6",
                    "date": yr, "date_precision": "year", "status": "found",
                    "source_id": "dx_who_tb_labs_2026_12_23",
                    "evidence": ev, "confidence": "high",
                    "notes": "First year national TB programme reported >=1 operational GeneXpert laboratory site to WHO Global TB Programme (m6_scope=national_programme).",
                })
                if yr == first_lab_year:
                    caveats.append({
                        "product_id": pid, "iso3": iso, "milestone_code": "M6",
                        "caveat": "upper_bound", "segments": "",
                        "reason": f"{yr} is the first year with any Xpert figures in the WHO laboratory file, so use may have started earlier.",
                    })
            else:
                rows.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M6",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": "", "evidence": "", "confidence": "low",
                    "notes": "Country-level public programme rollout date not yet archived from primary national sources.",
                })

    sources = [
        {
            "source_id": "dx_who_pq_ivd_2026_12_23",
            "publisher": "WHO Prequalification of In Vitro Diagnostics",
            "title": "WHO List of Prequalified In Vitro Diagnostic Products (CSV export)",
            "url": "https://extranet.who.int/prequal/vitro-diagnostics/prequalified/in-vitro-diagnostics/export?page&_format=csv",
            "retrieved_on": "2026-12-23",
            "access_method": "scripted bulk CSV download",
            "archived_copy": "sources/diagnostics/2026-12-23/who_pq_ivd.csv",
            "notes": "437 prequalified IVD rows with WHO Product ID and prequalification year.",
        },
        {
            "source_id": "dx_who_tb_labs_2026_12_23",
            "publisher": "World Health Organization — Global TB Programme",
            "title": "WHO Global TB Database: Laboratories Dataset (ds=labs)",
            "url": "https://extranet.who.int/tme/generateCSV.asp?ds=labs",
            "retrieved_on": "2026-12-23",
            "access_method": "scripted bulk CSV download",
            "archived_copy": "sources/diagnostics/2026-12-23/who_tb_labs.csv",
            "notes": "Annual national TB laboratory capacity including operational GeneXpert sites (lab_xpert).",
        },
        {
            "source_id": "bra_anvisa_ivd_2026_12_23",
            "publisher": "ANVISA (Agência Nacional de Vigilância Sanitária, Brazil)",
            "title": "Dados Abertos — Produtos para Saúde / IVDs (TA_PRODUTO_SAUDE_SITE.csv)",
            "url": "https://dados.anvisa.gov.br/dados/TA_PRODUTO_SAUDE_SITE.csv",
            "retrieved_on": "2026-12-23",
            "access_method": "scripted bulk open-data CSV download (gzipped)",
            "archived_copy": "sources/registers/BRA/2026-12-23/anvisa_produtos_saude.csv.gz",
            "notes": "117,519 medical device and IVD registrations with publication date DT_PUB_REGISTRO_CADASTRO.",
        },
        {
            "source_id": "dx_pmc3126807_xpert_rif",
            "publisher": "PLoS Medicine / Europe PMC (PMC3126807)",
            "title": "Rapid and accurate detection of Mycobacterium tuberculosis in sputum samples by Cepheid Xpert MTB/RIF",
            "url": "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC3126807/fullTextXML",
            "retrieved_on": "2026-12-23",
            "access_method": "Europe PMC REST API fullTextXML",
            "archived_copy": "sources/diagnostics/2026-12-23/pmc3126807_xpert_rif.xml",
            "notes": "Documents WHO December 2010 endorsement of Xpert MTB/RIF.",
        },
        {
            "source_id": "dx_pmc9430854_xpert_ultra",
            "publisher": "Frontiers in Public Health / Europe PMC (PMC9430854)",
            "title": "The Practical Value of Xpert MTB/RIF Ultra for Diagnosis of Pulmonary Tuberculosis",
            "url": "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC9430854/fullTextXML",
            "retrieved_on": "2026-12-23",
            "access_method": "Europe PMC REST API fullTextXML",
            "archived_copy": "sources/diagnostics/2026-12-23/pmc9430854_xpert_ultra.xml",
            "notes": "Documents WHO March 2017 recommendation of Xpert MTB/RIF Ultra.",
        },
        {
            "source_id": "dx_pmc12509795_xpert_xdr",
            "publisher": "Europe PMC (PMC12509795)",
            "title": "Xpert MTB/XDR global introduction and diagnostic performance",
            "url": "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC12509795/fullTextXML",
            "retrieved_on": "2026-12-23",
            "access_method": "Europe PMC REST API fullTextXML",
            "archived_copy": "sources/diagnostics/2026-12-23/pmc12509795_xpert_xdr_m1.xml",
            "notes": "Documents 2021 global introduction of Cepheid Xpert MTB/XDR.",
        },
        {
            "source_id": "dx_pmc11977960_oraquick",
            "publisher": "Europe PMC (PMC11977960)",
            "title": "Exploring the diagnostic accuracy of an HIV self-test optimized by a digital app",
            "url": "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC11977960/fullTextXML",
            "retrieved_on": "2026-12-23",
            "access_method": "Europe PMC REST API fullTextXML",
            "archived_copy": "sources/diagnostics/2026-12-23/pmc11977960_oraquick.xml",
            "notes": "Documents 2012 US FDA approval of OraQuick In-Home HIV Test.",
        },
        {
            "source_id": "dx_fda_oraquick_hiv_st",
            "publisher": "US Food and Drug Administration (CBER)",
            "title": "Approved Blood Products — OraQuick HIV Self-Test (PMA BP120001)",
            "url": "https://www.fda.gov/vaccines-blood-biologics/approved-blood-products/oraquick-hiv-self-test",
            "retrieved_on": "2026-12-23",
            "access_method": "direct HTTP HTML download",
            "archived_copy": "sources/diagnostics/2026-12-23/fda_oraquick_hiv_st.html",
            "notes": "Official FDA PMA BP120001 listing for OraQuick HIV Self-Test.",
        },
    ]
    write_csv(DX / "sources.csv", SRC_FIELDS, sources)
    write_csv(DX / "milestones.csv", MS_FIELDS, rows)
    write_csv(DX / "milestone_caveats.csv", CAV_FIELDS, caveats)
    if ref_by_year:
        write_csv(DX / "prices" / "reference_by_year.csv", list(ref_by_year[0].keys()), ref_by_year)
    if ctry_by_year:
        write_csv(DX / "prices" / "by_year.csv", list(ctry_by_year[0].keys()), ctry_by_year)

    found_m3 = sum(1 for r in rows if r["milestone_code"] == "M3" and r["status"] == "found")
    found_m5 = sum(1 for r in rows if r["milestone_code"] == "M5" and r["status"] == "found")
    found_m6 = sum(1 for r in rows if r["milestone_code"] == "M6" and r["status"] == "found")
    print(f"Diagnostics slice built: {len(prods)} products x {len(ctrys)} countries = {len(rows)} milestones (M1=4, M2=3, M3={found_m3}, M5={found_m5}, M6={found_m6}, ref_prices={len(ref_by_year)}, ctry_prices={len(ctry_by_year)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
