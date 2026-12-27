#!/usr/bin/env python3
"""Empirical Phase 2 Country Expansion Feasibility Probe.

Scans ALREADY-ARCHIVED bulk feeds on disk (`WHO Vaccine Introductions`, `Global Fund PQR`,
`WHO CRP Registered Products` across both sheets, `WHO Global TB Notifications`, and
`Gavi 2026 Eligibility`) to score 25 candidate Phase 2 countries (scaling 13 -> 38 countries)
on immediate zero-scrape bulk coverage vs. NRA M3 register readiness.

Run via: uv run --no-project --with openpyxl python3 scripts/probe_phase2_feasibility.py
"""
from __future__ import annotations

import collections
import csv
import gzip
import json
import pathlib
import re
from typing import Any

import openpyxl

REPO = pathlib.Path(__file__).resolve().parent.parent

CANDIDATES: list[dict[str, str]] = [
    # Wave 1 — High-priority African expansion (7 countries -> 20 African countries total)
    {"iso3": "ZAF", "name": "South Africa", "who_region": "AFRO", "wave": "Wave 1 (Africa Priority)", "nra": "SAHPRA", "nra_url": "https://www.sahpra.org.za/registered-health-products/", "m3_readiness": "High (searchable public SAHPRA portal)"},
    {"iso3": "MWI", "name": "Malawi", "who_region": "AFRO", "wave": "Wave 1 (Africa Priority)", "nra": "PMRA", "nra_url": "https://www.pmra.mw/", "m3_readiness": "High (PMRA register + WHO CRP)"},
    {"iso3": "CIV", "name": "Côte d'Ivoire", "who_region": "AFRO", "wave": "Wave 1 (Africa Priority)", "nra": "AIRP", "nra_url": "https://www.airp.ci/", "m3_readiness": "Medium (PDF register + WHO CRP)"},
    {"iso3": "CMR", "name": "Cameroon", "who_region": "AFRO", "wave": "Wave 1 (Africa Priority)", "nra": "DPML", "nra_url": "https://www.dpml.cm/", "m3_readiness": "Medium (PDF register + WHO CRP)"},
    {"iso3": "BWA", "name": "Botswana", "who_region": "AFRO", "wave": "Wave 1 (Africa Priority)", "nra": "BOMRA", "nra_url": "https://www.bomra.co.bw/", "m3_readiness": "High (BOMRA public register + WHO CRP)"},
    {"iso3": "NAM", "name": "Namibia", "who_region": "AFRO", "wave": "Wave 1 (Africa Priority)", "nra": "NMRC", "nra_url": "https://www.nmrc.com.na/", "m3_readiness": "High (NMRC register + WHO CRP)"},
    {"iso3": "SWZ", "name": "Eswatini", "who_region": "AFRO", "wave": "Wave 1 (Africa Priority)", "nra": "MoH / Eswatini", "nra_url": "", "m3_readiness": "Medium (WHO CRP + Lenacapavir day-1 launch)"},
    # Wave 2 — High-burden Asia & Global South manufacturing/demand anchors (6 countries)
    {"iso3": "IND", "name": "India", "who_region": "SEARO", "wave": "Wave 2 (Asia Anchors)", "nra": "CDSCO", "nra_url": "https://cdsco.gov.in/", "m3_readiness": "High (Form 28D/New Drugs + NRA of record)"},
    {"iso3": "IDN", "name": "Indonesia", "who_region": "SEARO", "wave": "Wave 2 (Asia Anchors)", "nra": "BPOM", "nra_url": "https://cekbpom.pom.go.id/", "m3_readiness": "High (dated BPOM portal)"},
    {"iso3": "PHL", "name": "Philippines", "who_region": "WPRO", "wave": "Wave 2 (Asia Anchors)", "nra": "FDA Philippines", "nra_url": "https://verification.fda.gov.ph/", "m3_readiness": "High (dated FDA verification portal)"},
    {"iso3": "BGD", "name": "Bangladesh", "who_region": "SEARO", "wave": "Wave 2 (Asia Anchors)", "nra": "DGDA", "nra_url": "https://dgdagov.info/", "m3_readiness": "High (searchable DGDA portal + WHO CRP)"},
    {"iso3": "PAK", "name": "Pakistan", "who_region": "EMRO", "wave": "Wave 2 (Asia Anchors)", "nra": "DRAP", "nra_url": "https://www.dra.gov.pk/", "m3_readiness": "Medium (DRAP lists + WHO CRP)"},
    {"iso3": "VNM", "name": "Viet Nam", "who_region": "WPRO", "wave": "Wave 2 (Asia Anchors)", "nra": "DAV", "nra_url": "https://dichvucong.dav.gov.vn/", "m3_readiness": "Medium (DAV portal + WHO CRP)"},
    # Wave 3 — Latin America open-register benchmarks (4 countries)
    {"iso3": "BRA", "name": "Brazil", "who_region": "AMRO", "wave": "Wave 3 (LATAM Open NRAs)", "nra": "ANVISA", "nra_url": "https://consultas.anvisa.gov.br/", "m3_readiness": "Very High (gold-standard dated open register)"},
    {"iso3": "COL", "name": "Colombia", "who_region": "AMRO", "wave": "Wave 3 (LATAM Open NRAs)", "nra": "INVIMA", "nra_url": "https://consultaregistro.invima.gov.co/", "m3_readiness": "Very High (dated open register)"},
    {"iso3": "MEX", "name": "Mexico", "who_region": "AMRO", "wave": "Wave 3 (LATAM Open NRAs)", "nra": "COFEPRIS", "nra_url": "https://tramiteselectronicos02.cofepris.gob.mx/", "m3_readiness": "High (dated public register)"},
    {"iso3": "PER", "name": "Peru", "who_region": "AMRO", "wave": "Wave 3 (LATAM Open NRAs)", "nra": "DIGEMID", "nra_url": "https://www.digemid.minsa.gob.pe/", "m3_readiness": "High (dated public register)"},
    # Wave 4 — Francophone/Lusophone & Gavi high-burden Africa depth (8 countries -> 38 total)
    {"iso3": "MLI", "name": "Mali", "who_region": "AFRO", "wave": "Wave 4 (Africa Depth)", "nra": "DPM", "nra_url": "https://www.sante.gov.ml/", "m3_readiness": "Medium (WHO CRP + Gavi/GF bulk)"},
    {"iso3": "BEN", "name": "Benin", "who_region": "AFRO", "wave": "Wave 4 (Africa Depth)", "nra": "ABMed", "nra_url": "https://abmed.bj/", "m3_readiness": "Medium (ABMed register + WHO CRP)"},
    {"iso3": "NER", "name": "Niger", "who_region": "AFRO", "wave": "Wave 4 (Africa Depth)", "nra": "DPH/MT", "nra_url": "", "m3_readiness": "Low-Med (WHO CRP + Gavi/GF bulk)"},
    {"iso3": "TGO", "name": "Togo", "who_region": "AFRO", "wave": "Wave 4 (Africa Depth)", "nra": "DPL", "nra_url": "", "m3_readiness": "Low-Med (WHO CRP + Gavi/GF bulk)"},
    {"iso3": "SLE", "name": "Sierra Leone", "who_region": "AFRO", "wave": "Wave 4 (Africa Depth)", "nra": "PBSL", "nra_url": "https://pbsl.gov.sl/", "m3_readiness": "Medium (PBSL + WHO CRP)"},
    {"iso3": "MDG", "name": "Madagascar", "who_region": "AFRO", "wave": "Wave 4 (Africa Depth)", "nra": "AGMM", "nra_url": "", "m3_readiness": "Low-Med (WHO CRP + Gavi/GF bulk)"},
    {"iso3": "AGO", "name": "Angola", "who_region": "AFRO", "wave": "Wave 4 (Africa Depth)", "nra": "ARMED", "nra_url": "", "m3_readiness": "Low-Med (Gavi/GF bulk + WHO CRP)"},
    {"iso3": "LSO", "name": "Lesotho", "who_region": "AFRO", "wave": "Wave 4 (Africa Depth)", "nra": "MoH / Lesotho", "nra_url": "", "m3_readiness": "Low-Med (GF/TB/PrEP + Gavi bulk)"},
]

ALIASES: dict[str, list[str]] = {
    "CIV": ["côte d'ivoire", "cote d'ivoire", "ivory coast", "cote d`ivoire"],
    "VNM": ["viet nam", "vietnam"],
    "SWZ": ["eswatini", "swaziland"],
    "CMR": ["cameroon", "cameroun"],
    "NER": ["niger"],
    "BEN": ["benin", "bénin"],
    "PER": ["peru", "perú"],
    "MEX": ["mexico", "méxico"],
}

VAX_CLASSES = {
    "PCV": ("pneumococcal",),
    "Rota": ("rotavirus",),
    "HPV": ("hpv", "papillomavirus"),
    "Malaria": ("malaria",),
    "TCV": ("typhoid conjugate",),
    "Men": ("meningococcal",),
}

MED_KEYWORDS = {
    "DTG": ("dolutegravir",),
    "BDQ": ("bedaquiline",),
    "DLM": ("delamanid",),
    "PA": ("pretomanid",),
    "AS_inj": ("artesunate",),
    "PyrAS": ("pyronaridine",),
    "CAB_LA": ("cabotegravir",),
    "LEN": ("lenacapavir",),
}


def _match_country_name(raw_name: str, iso3: str, canonical: str) -> bool:
    s = raw_name.strip().lower()
    if not s:
        return False
    keys = ALIASES.get(iso3, [canonical.lower()])
    for k in keys:
        # Avoid matching 'nigeria' when looking for 'niger'
        if k == "niger":
            if re.search(r"\bniger\b", s) and "nigeria" not in s:
                return True
        elif re.search(r"\b" + re.escape(k) + r"\b", s) or s == k:
            return True
    return False


def main() -> int:
    # 1. WHO Vaccine Introductions (already on disk) — distinct target vaccine classes introduced (out of 6)
    intro_snap = sorted(p for p in (REPO / "sources" / "who_intro").iterdir() if p.is_dir())[-1]
    wb_intro = openpyxl.load_workbook(intro_snap / "vaccine-introduction-data.xlsx", read_only=True, data_only=True)
    ws = wb_intro.active
    hdr = [str(c or "").strip() for c in next(ws.iter_rows(values_only=True))]
    iso_i, desc_i, intro_i = hdr.index("ISO_3_CODE"), hdr.index("DESCRIPTION"), hdr.index("INTRO")
    who_vax_classes: dict[str, set[str]] = collections.defaultdict(set)
    for row in ws.iter_rows(values_only=True):
        if len(row) <= max(iso_i, desc_i, intro_i):
            continue
        iso = str(row[iso_i] or "").strip().upper()
        desc = str(row[desc_i] or "").lower()
        val = str(row[intro_i] or "").strip().lower()
        if val.startswith("yes"):
            for cls_name, kws in VAX_CLASSES.items():
                if any(kw in desc for kw in kws):
                    who_vax_classes[iso].add(cls_name)

    # 2. Global Fund PQR (already on disk) — Note upstream typo 'Country/Teritorry'
    med_snap = sorted(p for p in (REPO / "sources" / "medicines").iterdir() if p.is_dir())[-1]
    gf_orders_by_country: dict[str, set[str]] = collections.defaultdict(set)
    gf_meds_by_country: dict[str, set[str]] = collections.defaultdict(set)
    with gzip.open(med_snap / "gf_pqr_transactions.csv.gz", "rt", encoding="utf-8-sig", errors="replace") as fh:
        for r in csv.DictReader(fh):
            c = (r.get("Country/Teritorry") or r.get("Country/Territory") or r.get("Country") or "").strip()
            pk = (r.get("Primary Key") or "").strip()
            prod = f"{r.get('Product') or ''} {r.get('Description ') or ''}".lower()
            if not c or not pk:
                continue
            gf_orders_by_country[c].add(pk)
            for med_tag, kws in MED_KEYWORDS.items():
                if any(kw in prod for kw in kws):
                    if med_tag == "AS_inj" and "inject" not in prod and "vial" not in prod and "ampoule" not in prod and "powder" not in prod:
                        continue
                    gf_meds_by_country[c].add(med_tag)

    # 3. WHO CRP Registrations Excel (already on disk) — BOTH sheets!
    wb_crp = openpyxl.load_workbook(med_snap / "who_crp_registered_products.xlsx", read_only=True, data_only=True)
    crp_rows_by_country: collections.Counter[str] = collections.Counter()
    crp_meds_by_country: dict[str, set[str]] = collections.defaultdict(set)
    for sheet_name in wb_crp.sheetnames:
        ws_crp = wb_crp[sheet_name]
        ctry_col = None
        prod_col = None
        for row in ws_crp.iter_rows(values_only=True):
            cells = [str(x or "").strip() for x in row]
            lower = [x.lower() for x in cells]
            if ctry_col is None:
                if any("country" in h for h in lower):
                    ctry_col = next(i for i, h in enumerate(lower) if "country" in h)
                    prod_col = next((i for i, h in enumerate(lower) if "product" in h or "generic" in h), None)
                continue
            if len(cells) <= ctry_col:
                continue
            c = cells[ctry_col]
            if not c:
                continue
            crp_rows_by_country[c] += 1
            prod = cells[prod_col].lower() if prod_col is not None and prod_col < len(cells) else ""
            for med_tag, kws in MED_KEYWORDS.items():
                if any(kw in prod for kw in kws):
                    crp_meds_by_country[c].add(med_tag)

    # 4. WHO Global TB Notifications (already on disk) — Bedaquiline reporting years & first year
    tb_bdq_years: dict[str, list[int]] = collections.defaultdict(list)
    with (med_snap / "who_tb_notifications.csv").open(encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            iso = (r.get("iso3") or "").strip().upper()
            yr = r.get("year") or ""
            if (r.get("mdrxdr_bdq_used") == "1" or (r.get("mdrxdr_bdq_tx") or "").isdigit()) and yr.isdigit():
                tb_bdq_years[iso].append(int(yr))

    # 5. Gavi 2026 Eligibility HTML (already on disk)
    ctx_snap = sorted(p for p in (REPO / "sources" / "context").iterdir() if p.is_dir())[-1]
    gavi_html = (ctx_snap / "gavi_eligibility_2026.html").read_text(encoding="utf-8", errors="replace").lower()

    results: list[dict[str, Any]] = []
    print(f"{'ISO':3} | {'Country':14} | {'Wave':24} | {'Vax(6)':6} | {'GF_POs':6} | {'GF_Med':6} | {'CRP':4} | {'CRP_M':5} | {'BDQ_1st':7} | {'Gavi':4} | NRA")
    print("-" * 124)
    for c in CANDIDATES:
        iso = c["iso3"]
        vax_set = sorted(who_vax_classes[iso])

        gf_pks: set[str] = set()
        gf_meds: set[str] = set()
        for raw_c, pks in gf_orders_by_country.items():
            if _match_country_name(raw_c, iso, c["name"]):
                gf_pks.update(pks)
                gf_meds.update(gf_meds_by_country[raw_c])

        crp_n = 0
        crp_meds: set[str] = set()
        for raw_c, cnt in crp_rows_by_country.items():
            if _match_country_name(raw_c, iso, c["name"]):
                crp_n += cnt
                crp_meds.update(crp_meds_by_country[raw_c])

        bdq_yrs = sorted(set(tb_bdq_years[iso]))
        bdq_first = bdq_yrs[0] if bdq_yrs else None

        gavi_keys = ALIASES.get(iso, [c["name"].lower()])
        in_gavi = any(
            (re.search(r"\bniger\b", gavi_html) and True) if k == "niger" else (k in gavi_html)
            for k in gavi_keys
        )
        # Note: refine Niger check vs Nigeria in Gavi HTML (check >niger< or exact word)
        if iso == "NER":
            in_gavi = bool(re.search(r">\s*niger\s*<", gavi_html))
        elif iso == "IND":
            in_gavi = bool(re.search(r">\s*india\s*<", gavi_html))
        else:
            in_gavi = any(bool(re.search(r">\s*" + re.escape(k) + r"\s*<", gavi_html)) for k in gavi_keys)

        row = {
            **c,
            "archived_who_vax_classes": vax_set,
            "archived_who_vax_class_count": len(vax_set),
            "archived_gf_pqr_orders": len(gf_pks),
            "archived_gf_pqr_target_meds": sorted(gf_meds),
            "archived_who_crp_rows": crp_n,
            "archived_who_crp_target_meds": sorted(crp_meds),
            "archived_who_tb_bdq_first_year": bdq_first,
            "archived_who_tb_bdq_years": len(bdq_yrs),
            "gavi_eligible_2026_page": in_gavi,
        }
        results.append(row)
        print(
            f"{iso:3} | {c['name']:14} | {c['wave']:24} | {len(vax_set):2d}/6   | {len(gf_pks):6d} | {len(gf_meds):2d}/8   | {crp_n:4d} | {len(crp_meds):2d}/8  | {str(bdq_first or '-'):7} | {'Yes' if in_gavi else 'No ':4} | {c['nra']}"
        )

    out_path = REPO / "registry" / "phase2_candidates.json"
    out_path.write_text(
        json.dumps(
            {
                "schema_version": "1.1",
                "baseline_countries": 13,
                "candidate_countries": len(results),
                "projected_total_countries": 13 + len(results),
                "candidates": results,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"\nWrote empirical Phase 2 candidate matrix to {out_path.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
