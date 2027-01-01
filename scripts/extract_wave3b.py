"""Deterministic extractor for Wave 3B (THA, NPL, KHM, LKA) from newly archived 2026-12-29 primary sources.

Preserves all 33 existing countries byte-for-byte in slice/extracted CSVs while adding THA, NPL, KHM, and LKA
strictly through declarative inputs (sources/manifest.csv, data/extracted/*, data/reference/*, data/overrides/*,
data/<modality>/reference/extra_*).

Every archived file under sources/.../2026-12-29/ is hashed and logged into sources/manifest.csv FIRST.
No archived raw bytes are ever committed to git.
"""
from __future__ import annotations

import collections
import csv
import datetime as dt
import gzip
import hashlib
import pathlib
import re
import statistics
import sys

import openpyxl

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

import build_m4_m5 as m45
import registers_wave3b as w3b
from build_diagnostics import _parse_gf_date, _parse_num, classify_gf_dx
from build_med_prices import FAR, MIN_GROUP, iso_date, number, presentation, unit_of
from med_products import classify as classify_med

WAVE_ISOS = ("THA", "NPL", "KHM", "LKA")
ISO_BY_NAME = {"Thailand": "THA", "Nepal": "NPL", "Cambodia": "KHM", "Sri Lanka": "LKA"}
DATE_TAG = "2026-12-29"
SRC_TAG = "2026_12_29"

MANIFEST_FIELDS = ["path", "url", "retrieved_at_utc", "http_status", "bytes", "sha256", "content_type"]
MS_FIELDS = ["product_id", "iso3", "milestone_code", "date", "date_precision", "status", "source_id", "evidence", "confidence", "notes"]
CAV_FIELDS = ["product_id", "iso3", "milestone_code", "caveat", "segments", "reason"]

# Exact URLs for every newly downloaded file under sources/.../2026-12-29/
WB_ISOS = "GHA;NGA;RWA;TZA;UGA;ZWE;KEN;ETH;MOZ;SEN;ZMB;BFA;COD;ZAF;MWI;CIV;CMR;BWA;NAM;SWZ;IND;IDN;PHL;BGD;PAK;VNM;BRA;PER;COL;MEX;ARG;EGY;MAR;THA;NPL;KHM;LKA"
URL_MAP = {
    f"sources/context/{DATE_TAG}/wb_countries.json": (f"https://api.worldbank.org/v2/country/{WB_ISOS}?format=json&per_page=100", "application/json;charset=utf-8"),
    f"sources/context/{DATE_TAG}/wb_population.json": (f"https://api.worldbank.org/v2/country/{WB_ISOS}/indicator/SP.POP.TOTL?format=json&mrv=3&per_page=250", "application/json;charset=utf-8"),
    f"sources/context/{DATE_TAG}/wb_gni_pc.json": (f"https://api.worldbank.org/v2/country/{WB_ISOS}/indicator/NY.GNP.PCAP.CD?format=json&mrv=3&per_page=250", "application/json;charset=utf-8"),
    f"sources/context/{DATE_TAG}/wb_birth_cohort_u5.json": (f"https://api.worldbank.org/v2/country/{WB_ISOS}/indicator/SP.POP.0014.TO?format=json&mrv=3&per_page=250", "application/json;charset=utf-8"),
    f"sources/context/{DATE_TAG}/gavi_eligibility_2026.html": ("https://www.gavi.org/types-support/sustainability/eligibility", "text/html; charset=utf-8"),
    f"sources/who_intro/{DATE_TAG}/vaccine-introduction-data.xlsx": ("https://srhdpeuwpubsa-geecgzbpd5h0fueu.z01.azurefd.net/whdh/WIISE/export/vaccine-introduction-data.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    f"sources/unicef_gavi/{DATE_TAG}/index.html": ("https://www.unicef.org/supply/documents/gavi-shipment-reports", "text/html; charset=utf-8"),
    f"sources/medicines/{DATE_TAG}/gf_pqr_transactions.csv.gz": ("https://insights.theglobalfund.org/t/Public/views/PriceQualityReportingTransactionSummary/TransactionSummary.csv", "text/csv (stored gzip-compressed)"),
    f"sources/medicines/{DATE_TAG}/who_crp_registered_products.xlsx": ("https://cdn.who.int/media/docs/default-source/medicines/regulatory-updates/fpi/pq-crp-registered-products.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    f"sources/medicines/{DATE_TAG}/who_tb_notifications.csv": ("https://extranet.who.int/tme/generateCSV.asp?ds=notifications", "text/csv; charset=utf-8"),
    f"sources/medicines/{DATE_TAG}/who_wmr_2014.pdf": ("https://iris.who.int/server/api/core/bitstreams/f6e1b68e-fa1a-43b6-b7ff-c1aa4bb3cc16/content", "application/pdf"),
    f"sources/medicines/{DATE_TAG}/who_wmr_2016.pdf": ("https://iris.who.int/server/api/core/bitstreams/98afe23b-bdf4-4a72-aef1-7edf95610662/content", "application/pdf"),
    f"sources/medicines/{DATE_TAG}/who_wmr_2017.pdf": ("https://iris.who.int/server/api/core/bitstreams/b4ed5b7e-13db-4d05-8b81-0835c50ec276/content", "application/pdf"),
    f"sources/medicines/{DATE_TAG}/who_wmr_2018.pdf": ("https://iris.who.int/server/api/core/bitstreams/c34e8c3c-8b10-498e-9414-bc68f3662889/content", "application/pdf"),
    f"sources/medicines/{DATE_TAG}/who_wmr_2019.pdf": ("https://iris.who.int/server/api/core/bitstreams/40d72fab-aa6a-4dd8-af3f-4fc1d3a71981/content", "application/pdf"),
    f"sources/medicines/{DATE_TAG}/who_wmr_2020.pdf": ("https://iris.who.int/server/api/core/bitstreams/962919a2-6c47-41d8-83e7-ab7fe7812d69/content", "application/pdf"),
    f"sources/medicines/{DATE_TAG}/who_wmr_2021.pdf": ("https://iris.who.int/server/api/core/bitstreams/82894e5c-5343-49c9-82ca-d497c3890744/content", "application/pdf"),
    f"sources/medicines/{DATE_TAG}/who_wmr_2022.pdf": ("https://iris.who.int/server/api/core/bitstreams/e739203d-5747-46d0-bf6c-ca272978d20c/content", "application/pdf"),
    f"sources/medicines/{DATE_TAG}/who_wmr_2023.pdf": ("https://iris.who.int/server/api/core/bitstreams/5a85508d-27c0-4fab-97d0-08e0ab468ad8/content", "application/pdf"),
    f"sources/medicines/{DATE_TAG}/who_wmr_2024.pdf": ("https://iris.who.int/server/api/core/bitstreams/6cd14c66-a2d6-408e-8f4c-7dbed9c46ae8/content", "application/pdf"),
    f"sources/medicines/{DATE_TAG}/who_wmr_2025.pdf": ("https://iris.who.int/server/api/core/bitstreams/be20b8dc-cbfa-42a6-ad17-7679ceb75360/content", "application/pdf"),
    f"sources/biologics/{DATE_TAG}/who_wla_crp_registered.xlsx": ("https://cdn.who.int/media/docs/default-source/medicines/regulatory-updates/fpi/wla-crp-registered-products.xlsx?sfvrsn=316083a7_8", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    f"sources/diagnostics/{DATE_TAG}/who_crp_ivd_registered.xlsx": ("https://cdn.who.int/media/docs/default-source/medicines/regulatory-updates/fpi/pq-crp-ivds-registered-products.xlsx?sfvrsn=230163ee_3", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    f"sources/diagnostics/{DATE_TAG}/who_tb_labs.csv": ("https://extranet.who.int/tme/generateCSV.asp?ds=labs", "text/csv; charset=utf-8"),
    f"sources/registers/THA/{DATE_TAG}/ckan_package_list.json": ("https://catalog.fda.moph.go.th/api/3/action/package_list", "application/json"),
    f"sources/registers/THA/{DATE_TAG}/vaccine_spc-name_0.xlsx": ("https://catalog.fda.moph.go.th/dataset/2136d98f-017a-47b9-9f12-ded4ae0fae66/resource/aecb9ffc-d092-4ce9-9da9-f2c023d3dade/download/-summary-product-characteristic.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    f"sources/registers/NPL/{DATE_TAG}/dams_login.html": ("https://dams.dda.gov.np/login", "text/html; charset=utf-8"),
    f"sources/registers/NPL/{DATE_TAG}/dams_search_pharmacy.html": ("https://dams.dda.gov.np/manLogin/searchPharmacy", "text/html; charset=utf-8"),
    f"sources/registers/KHM/{DATE_TAG}/ddf_reg_bureaus.html": ("https://ddfcambodia.com/home/index.php/category/drug-registration-bureaus/", "text/html; charset=utf-8"),
    f"sources/registers/KHM/{DATE_TAG}/ddf_reg_km.html": ("https://ddfcambodia.com/home/index.php/category/drug-regulation-bureau-km/", "text/html; charset=utf-8"),
    f"sources/registers/KHM/{DATE_TAG}/ddf_eml.html": ("https://ddfcambodia.com/home/index.php/category/essential-drug-bureau/", "text/html; charset=utf-8"),
    f"sources/registers/LKA/{DATE_TAG}/nmra_home.html": ("https://www.nmra.gov.lk/", "text/html; charset=utf-8"),
    f"sources/registers/LKA/{DATE_TAG}/nmra_medicines.html": ("https://www.nmra.gov.lk/pages/medicines", "text/html; charset=utf-8"),
    f"sources/registers/LKA/{DATE_TAG}/nmra_medical-devices.html": ("https://www.nmra.gov.lk/pages/medical-devices", "text/html; charset=utf-8"),
    f"sources/registers/LKA/{DATE_TAG}/nmra_valid_registrations_16_12_2026.xls": ("https://cdn.prod.website-files.com/666d0695ca3ba7fa496a5068/6b249c6612fc2c5e88828510_MEDICINE%20VALID%20REGISTRATIONS%2016.12.2026.xls", "application/vnd.ms-excel"),
    f"sources/registers/LKA/{DATE_TAG}/nmra_registered_medical_devices_2026_11_27.pdf": ("https://cdn.prod.website-files.com/666d0695ca3ba7fa496a5068/6b18da5353e0cf85cd4657e7_REGISTERED%20MEDICAL%20DEVICES%20LIST%20AS%20AT%2027.11.2026.pdf", "application/pdf"),
    f"sources/web/{DATE_TAG}/pmc12924373_tha_trastuzumab.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC12924373&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc12470743_tha_rota.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC12470743&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc13101206_tha_rota2.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC13101206&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc13465434_tha_hpv.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC13465434&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc11892266_hpv_vaccines.xml": ("https://www.ebi.ac.uk/europepmc/webservices/rest/PMC11892266/fullTextXML", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc12714872_china_vax_aid.xml": ("https://www.ebi.ac.uk/europepmc/webservices/rest/PMC12714872/fullTextXML", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc12846638_npl_pcv10.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC12846638&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc13660929_npl_rota.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC13660929&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc12851488_npl_tcv.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC12851488&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc12037331_khm_pcv13.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC12037331&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc13432866_lka_hpv4.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC13432866&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc5930902_khm_pcv13.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC5930902&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc13121850_npl_imm.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC13121850&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc12211446_lka_hpv.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC12211446&retmode=xml", "application/xml"),
}


def read_csv(path: pathlib.Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: pathlib.Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})


def upsert_rows(path: pathlib.Path, fields: list[str], new_rows: list[dict], key_fn) -> int:
    existing = read_csv(path) if path.exists() else []
    new_keys = {key_fn(r) for r in new_rows}
    kept = [r for r in existing if key_fn(r) not in new_keys]
    combined = kept + new_rows
    write_csv(path, fields, combined)
    return len(new_rows)


def update_manifest() -> int:
    mpath = REPO / "sources" / "manifest.csv"
    existing = read_csv(mpath)
    by_path = {r["path"]: r for r in existing}
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    added = 0
    for rel, (url, ct) in sorted(URL_MAP.items()):
        p = REPO / rel
        if not p.exists():
            continue
        raw = p.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        rec = {
            "path": rel,
            "url": url,
            "retrieved_at_utc": by_path[rel]["retrieved_at_utc"] if rel in by_path else now,
            "http_status": "200",
            "bytes": str(len(raw)),
            "sha256": sha,
            "content_type": ct,
        }
        if rel not in by_path:
            added += 1
        by_path[rel] = rec
    rows = sorted(by_path.values(), key=lambda r: r["path"])
    write_csv(mpath, MANIFEST_FIELDS, rows)
    return added


def update_sources_tables() -> None:
    # 1. data/sources.csv
    v_path = REPO / "data" / "sources.csv"
    v_fields = list(read_csv(v_path)[0].keys())
    v_new = [
        {
            "source_id": "tha_fda_vaccine_spc_2026_12_29",
            "publisher": "Thai Food and Drug Administration (Open Data CKAN)",
            "title": "Summary Product Characteristic — Registered Human Vaccines in Thailand (vaccine_spc-name_0.xlsx)",
            "url": "https://catalog.fda.moph.go.th/dataset/vaccine_spc-name",
            "retrieved_on": DATE_TAG,
            "access_method": "CKAN API direct XLSX download (strict TLS)",
            "archived_copy": f"sources/registers/THA/{DATE_TAG}/vaccine_spc-name_0.xlsx",
        },
        {
            "source_id": "lka_nmra_valid_reg_2026_12_29",
            "publisher": "National Medicines Regulatory Authority (Sri Lanka)",
            "title": "Medicine Valid Registrations as at 16.12.2026 (current 5-year licence cycles; evidence only)",
            "url": "https://www.nmra.gov.lk/pages/medicines",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct XLS download from NMRA website (strict TLS)",
            "archived_copy": f"sources/registers/LKA/{DATE_TAG}/nmra_valid_registrations_16_12_2026.xls",
        },
        {
            "source_id": "pmc12846638_npl_pcv10",
            "publisher": "Vaccines (Basel) 2026, PMC12846638",
            "title": "Non-Vaccine Serotype Replacement and Subdominant Persistence of Vaccine Types in Nepalese Infants Following PCV10",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC12846638/",
            "retrieved_on": DATE_TAG,
            "access_method": "NCBI E-utilities full-text PMC XML",
            "archived_copy": f"sources/web/{DATE_TAG}/pmc12846638_npl_pcv10.xml",
        },
        {
            "source_id": "pmc13121850_npl_imm",
            "publisher": "PMC13121850 (2026)",
            "title": "Geographic and Temporal Variations in Immunization Coverage in Nepal: An Ecological Time-Trend Analysis",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC13121850/",
            "retrieved_on": DATE_TAG,
            "access_method": "NCBI E-utilities full-text PMC XML",
            "archived_copy": f"sources/web/{DATE_TAG}/pmc13121850_npl_imm.xml",
        },
        {
            "source_id": "pmc12851488_npl_tcv",
            "publisher": "PLoS Neglected Tropical Diseases (2026), PMC12851488",
            "title": "Impact of the COVID-19 pandemic and typhoid conjugate vaccine introduction on typhoid fever in Nepal",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC12851488/",
            "retrieved_on": DATE_TAG,
            "access_method": "NCBI E-utilities full-text PMC XML",
            "archived_copy": f"sources/web/{DATE_TAG}/pmc12851488_npl_tcv.xml",
        },
        {
            "source_id": "pmc5930902_khm_pcv13",
            "publisher": "American Journal of Tropical Medicine and Hygiene (2018), PMC5930902",
            "title": "Serotype Distribution of Clinical Streptococcus pneumoniae Isolates before the Introduction of the 13-Valent Pneumococcal Conjugate Vaccine in Cambodia",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC5930902/",
            "retrieved_on": DATE_TAG,
            "access_method": "NCBI E-utilities full-text PMC XML",
            "archived_copy": f"sources/web/{DATE_TAG}/pmc5930902_khm_pcv13.xml",
        },
        {
            "source_id": "pmc12211446_lka_hpv",
            "publisher": "PMC12211446 (2025)",
            "title": "Prevalence and attributes of cervicovaginal human papillomavirus infection among a 35-year-age-cohort of ever-married women in Sri Lanka",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC12211446/",
            "retrieved_on": DATE_TAG,
            "access_method": "NCBI E-utilities full-text PMC XML",
            "archived_copy": f"sources/web/{DATE_TAG}/pmc12211446_lka_hpv.xml",
        },
    ]
    upsert_rows(v_path, v_fields, v_new, lambda r: r["source_id"])

    # 2. data/medicines/reference/extra_sources.csv
    ms_path = REPO / "data/medicines/reference/extra_sources.csv"
    ms_fields = list(read_csv(ms_path)[0].keys())
    ms_new = [
        {
            "source_id": f"med_who_crp_{SRC_TAG}",
            "publisher": "WHO",
            "title": "List of products registered by national regulators through the collaborative registration procedure (snapshot 2026-12-29)",
            "url": "https://cdn.who.int/media/docs/default-source/medicines/regulatory-updates/fpi/pq-crp-registered-products.xlsx",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct XLSX download (strict TLS)",
            "archived_copy": f"sources/medicines/{DATE_TAG}/who_crp_registered_products.xlsx",
        },
        {
            "source_id": f"med_gf_pqr_{SRC_TAG}",
            "publisher": "The Global Fund",
            "title": "Price & Quality Reporting, transaction summary (full export, snapshot 2026-12-29)",
            "url": "https://insights.theglobalfund.org/t/Public/views/PriceQualityReportingTransactionSummary/TransactionSummary.csv",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct CSV download (strict TLS, stored gzip-compressed)",
            "archived_copy": f"sources/medicines/{DATE_TAG}/gf_pqr_transactions.csv.gz",
        },
        {
            "source_id": f"med_who_tb_{SRC_TAG}",
            "publisher": "WHO",
            "title": "Global tuberculosis database, case notifications (CSV, snapshot 2026-12-29)",
            "url": "https://extranet.who.int/tme/generateCSV.asp?ds=notifications",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct CSV download (strict TLS)",
            "archived_copy": f"sources/medicines/{DATE_TAG}/who_tb_notifications.csv",
        },
        {
            "source_id": "lka_nmra_valid_reg_2026_12_29",
            "publisher": "National Medicines Regulatory Authority (Sri Lanka)",
            "title": "Medicine Valid Registrations as at 16.12.2026 (current 5-year licence cycles; evidence only)",
            "url": "https://www.nmra.gov.lk/pages/medicines",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct XLS download (strict TLS)",
            "archived_copy": f"sources/registers/LKA/{DATE_TAG}/nmra_valid_registrations_16_12_2026.xls",
        },
    ]
    upsert_rows(ms_path, ms_fields, ms_new, lambda r: r["source_id"])

    # 3. data/diagnostics/reference/extra_sources.csv
    ds_path = REPO / "data/diagnostics/reference/extra_sources.csv"
    ds_fields = list(read_csv(ds_path)[0].keys())
    ds_new = [
        {
            "source_id": f"dx_who_tb_labs_{SRC_TAG}",
            "publisher": "WHO Global TB Programme",
            "title": "WHO Global TB Laboratories Dataset (lab_xpert / xpert, snapshot 2026-12-29)",
            "url": "https://extranet.who.int/tme/generateCSV.asp?ds=labs",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct CSV download (strict TLS)",
            "archived_copy": f"sources/diagnostics/{DATE_TAG}/who_tb_labs.csv",
            "notes": "Wave 3B diagnostic GeneXpert rollout extraction (THA, NPL, KHM, LKA).",
        },
        {
            "source_id": f"dx_who_crp_ivd_{SRC_TAG}",
            "publisher": "WHO Regulation and Prequalification",
            "title": "WHO PQ IVDs Registered Through WHO CRP (snapshot 2026-12-29)",
            "url": "https://cdn.who.int/media/docs/default-source/medicines/regulatory-updates/fpi/pq-crp-ivds-registered-products.xlsx?sfvrsn=230163ee_3",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct XLSX download (strict TLS)",
            "archived_copy": f"sources/diagnostics/{DATE_TAG}/who_crp_ivd_registered.xlsx",
            "notes": "Checked for Wave 3B (THA, NPL, KHM, LKA); no Cepheid/OraQuick hits.",
        },
        {
            "source_id": f"dx_gf_pqr_{SRC_TAG}",
            "publisher": "The Global Fund",
            "title": "Global Fund PQR Diagnostic Transactions (snapshot 2026-12-29)",
            "url": "https://insights.theglobalfund.org/t/Public/views/PriceQualityReportingTransactionSummary/TransactionSummary.csv",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct CSV download (strict TLS, stored gzip-compressed)",
            "archived_copy": f"sources/medicines/{DATE_TAG}/gf_pqr_transactions.csv.gz",
            "notes": "Wave 3B diagnostic PO/delivery dates and unit prices (all M4/M5 carry upper_bound).",
        },
    ]
    upsert_rows(ds_path, ds_fields, ds_new, lambda r: r["source_id"])

    # 4. data/biologics/reference/extra_sources.csv
    bs_path = REPO / "data/biologics/reference/extra_sources.csv"
    bs_fields = list(read_csv(bs_path)[0].keys())
    bs_new = [
        {
            "source_id": f"bio_who_wla_crp_{SRC_TAG}",
            "publisher": "WHO Regulation and Prequalification",
            "title": "WHO WLA-CRP Registered Products (snapshot 2026-12-29)",
            "url": "https://cdn.who.int/media/docs/default-source/medicines/regulatory-updates/fpi/wla-crp-registered-products.xlsx?sfvrsn=316083a7_8",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct XLSX download (strict TLS)",
            "archived_copy": f"sources/biologics/{DATE_TAG}/who_wla_crp_registered.xlsx",
            "notes": "Checked for Wave 3B biologics (THA, NPL, KHM, LKA); no tracked biologic hits.",
        },
        {
            "source_id": "pmc12924373_tha_trastuzumab",
            "publisher": "BMC Health Services Research (2026), PMC12924373",
            "title": "Cost-utility and budget impact analysis of biosimilar trastuzumab for early-stage HER2-positive breast cancer in Thailand",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC12924373/",
            "retrieved_on": DATE_TAG,
            "access_method": "NCBI E-utilities full-text PMC XML",
            "archived_copy": f"sources/web/{DATE_TAG}/pmc12924373_tha_trastuzumab.xml",
            "notes": "Documents addition of trastuzumab to Thailand's National List of Essential Medicines (NLEM) in 2014 (m6_scope=policy_adoption).",
        },
        {
            "source_id": "lka_nmra_valid_reg_2026_12_29",
            "publisher": "National Medicines Regulatory Authority (Sri Lanka)",
            "title": "Medicine Valid Registrations as at 16.12.2026 (current 5-year licence cycles; evidence only)",
            "url": "https://www.nmra.gov.lk/pages/medicines",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct XLS download (strict TLS)",
            "archived_copy": f"sources/registers/LKA/{DATE_TAG}/nmra_valid_registrations_16_12_2026.xls",
            "notes": "Current 5-year valid licences only (2021-12-16 to 2026-12-04); never written as M3.",
        },
    ]
    upsert_rows(bs_path, bs_fields, bs_new, lambda r: r["source_id"])


def update_vaccines() -> None:
    products = {r["product_id"]: r for r in read_csv(REPO / "data/products.csv")}
    countries = {iso: name for name, iso in ISO_BY_NAME.items()}
    name_map = {r["product_raw"].strip(): r for r in read_csv(REPO / "data/reference/unicef_product_names.csv")}
    m2 = {r["product_id"]: r["date"] for r in read_csv(REPO / "data/milestones.csv") if r["milestone_code"] == "M2"}
    who_intro_names = m45.WHO_INTRO_NAME
    type_without_label = m45.TYPE_WITHOUT_LABEL

    # 1. WHO intro (using exact build_m4_m5.who_intro logic)
    wb = openpyxl.load_workbook(REPO / f"sources/who_intro/{DATE_TAG}/vaccine-introduction-data.xlsx", read_only=True, data_only=True)
    ws = wb.active
    hdr = None
    intro: dict[tuple[str, str], dict] = {}
    target_vacs = set(who_intro_names.values())
    for raw in ws.iter_rows(values_only=True):
        if not raw or not any(raw):
            continue
        if hdr is None:
            if any(str(x or "").strip() == "ISO_3_CODE" for x in raw):
                hdr = [str(x or "").strip() for x in raw]
            continue
        rec = dict(zip(hdr, raw))
        iso = str(rec.get("ISO_3_CODE") or "").strip()
        desc = str(rec.get("DESCRIPTION") or "").strip()
        if iso not in countries or desc not in target_vacs:
            continue
        yr = rec.get("YEAR")
        if not isinstance(yr, int):
            continue
        val = str(rec.get("INTRO") or "").strip()
        e = intro.setdefault((iso, desc), {"partial": None, "national": None, "last_year": 0})
        e["last_year"] = max(e["last_year"], yr)
        if val == "Yes":
            e["national"] = yr if e["national"] is None else min(e["national"], yr)
        elif val.startswith("Yes"):  # "Yes (P)" partial, "Yes (R)" risk groups, ...
            e["partial"] = yr if e["partial"] is None else min(e["partial"], yr)
    wb.close()

    intro_new = [
        {"iso3": iso, "who_vaccine": desc, "first_year_partial": e["partial"] or "",
         "first_year_national": e["national"] or "", "data_through": e["last_year"]}
        for (iso, desc), e in sorted(intro.items())
    ]
    upsert_rows(
        REPO / "data/extracted/who_intro_pilot.csv",
        ["iso3", "who_vaccine", "first_year_partial", "first_year_national", "data_through"],
        intro_new,
        lambda r: (r["iso3"], r["who_vaccine"]),
    )

    # 2. Vaccine M3 (THA from Thai FDA vaccine_spc-name_0.xlsx with upper_bound; NPL/KHM/LKA honest not_found)
    from check_registers import BRANDS
    tha_entries = w3b.load_tha_vaccines(REPO / f"sources/registers/THA/{DATE_TAG}")
    m3_rows: list[dict] = []
    vax_caveats: list[dict] = []
    for pid in products:
        for iso in WAVE_ISOS:
            if iso == "THA":
                pat = BRANDS[pid]
                hits = []
                for e in tha_entries:
                    blob = f"{e['brand']} {e['ingredients']}"
                    if re.search(pat, blob, re.I):
                        if pid == "rotavac" and re.search(r"5\s*d\b|5\s*drops", blob, re.I):
                            continue
                        if pid == "r21" and not re.search(r"malaria|cyvac|matrix", blob, re.I):
                            continue
                        if e["date"]:
                            hits.append(e)
                hits.sort(key=lambda h: (h["date"], h["registration_no"]))
                if hits:
                    h = hits[0]
                    ev = f"{h['brand']} | {h['registration_no']} | {h['date_shown']} | {h['holder']}"
                    m3_rows.append({
                        "product_id": pid, "iso3": "THA", "milestone_code": "M3",
                        "date": h["date"], "date_precision": "year", "status": "found",
                        "source_id": "tha_fda_vaccine_spc_2026_12_29", "evidence": ev, "confidence": "medium",
                        "notes": f"Earliest of {len(hits)} active entry/entries in Thai FDA vaccine_spc-name_0.xlsx. Year converted from Buddhist Era '/YY' suffix (CE = 1957 + YY); active-only list so row carries upper_bound.",
                    })
                    vax_caveats.append({
                        "product_id": pid, "iso3": "THA", "milestone_code": "M3",
                        "caveat": "upper_bound", "segments": "",
                        "reason": "Thai FDA vaccine_spc-name_0.xlsx lists currently active vaccines only (lapsed earlier registrations could be absent); treated as upper_bound consistent with DEC-2026-12-28-07.",
                    })
                else:
                    m3_rows.append({
                        "product_id": pid, "iso3": "THA", "milestone_code": "M3",
                        "date": "", "date_precision": "", "status": "not_found",
                        "source_id": "tha_fda_vaccine_spc_2026_12_29", "evidence": "", "confidence": "medium",
                        "notes": "Not listed in Thai FDA vaccine_spc-name_0.xlsx (98 active human vaccines, archived 2026-12-29).",
                    })
            elif iso == "LKA":
                m3_rows.append({
                    "product_id": pid, "iso3": "LKA", "milestone_code": "M3",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": "lka_nmra_valid_reg_2026_12_29", "evidence": "", "confidence": "medium",
                    "notes": "Sri Lanka NMRA MEDICINE VALID REGISTRATIONS 16.12.2026.xls shows current 5-year licence cycle dates only (2021-12-16 to 2026-12-04; e.g., GARDASIL NP4221M VAC dated 2022-03-26 despite 2017 Gavi delivery). Never written as M3.",
                })
            else:
                reason = ("Nepal DDA portal (dams.dda.gov.np) requires login and www.dda.gov.np timed out on 2026-12-29."
                          if iso == "NPL" else
                          "Cambodia DDF site publishes EML PDFs only and CamPORS did not resolve on 2026-12-29.")
                m3_rows.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": "vax_register_unavailable_2026_12_22", "evidence": "", "confidence": "low",
                    "notes": reason,
                })
    upsert_rows(REPO / "data/extracted/m3_from_registers.csv", MS_FIELDS, m3_rows, lambda r: (r["product_id"], r["iso3"], r["milestone_code"]))

    # 3. UNICEF Gavi shipments M4/M5 (matching build_m4_m5.py verbatim)
    shipments = read_csv(REPO / "data/extracted/unicef_gavi_shipments.csv")
    pilot_new = []
    brands_seen: dict[tuple[str, str], dict[str, str]] = collections.defaultdict(dict)
    for r in shipments:
        iso = ISO_BY_NAME.get(r["country"].strip())
        if not iso:
            continue
        mp = name_map.get(r["product_raw"].strip())
        if not mp or not r["actual_delivery_date"]:
            continue
        prev = brands_seen[(iso, mp["vaccine_type"])].get(mp["brand_label"], "9999")
        brands_seen[(iso, mp["vaccine_type"])][mp["brand_label"]] = min(prev, r["actual_delivery_date"])
        if mp["product_id"]:
            pilot_new.append({"product_id": mp["product_id"], "iso3": iso, **r})
    pilot_new.sort(key=lambda r: (r["product_id"], r["iso3"], r["actual_delivery_date"], r["report_file"]))
    ship_fields = ["product_id", "iso3"] + list(shipments[0].keys())
    existing_ps = [r for r in read_csv(REPO / "data/extracted/pilot_shipments.csv") if r["iso3"] not in WAVE_ISOS]
    write_csv(REPO / "data/extracted/pilot_shipments.csv", ship_fields, existing_ps + pilot_new)

    by_pair: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for r in pilot_new:
        by_pair[(r["product_id"], r["iso3"])].append(r)
    type_of_product = {**type_without_label, **{m["product_id"]: m["vaccine_type"] for m in name_map.values() if m["product_id"]}}
    m45_rows: list[dict] = []
    for pid in products:
        whole_life_covered = m2.get(pid, "") >= "2016-01-01"
        for iso in WAVE_ISOS:
            cname = countries[iso]
            rows = by_pair.get((pid, iso), [])
            e = intro.get((iso, who_intro_names[pid]), {})
            years = [y for y in (e.get("partial"), e.get("national")) if y]
            intro_note = (f"WHO records {who_intro_names[pid]} in the national programme from {min(years)}"
                          f"{' (partial)' if e.get('partial') and e['partial'] == min(years) and e.get('national') != min(years) else ''}."
                          if years else f"WHO records no introduction of {who_intro_names[pid]} through {e.get('last_year', '?')}.")
            others = {b: d for b, d in brands_seen.get((iso, type_of_product[pid]), {}).items() if b != pid}
            others_note = ("Same vaccine type delivered to the country in the reports: "
                           + ", ".join(f"{b} (from {d})" for b, d in sorted(others.items(), key=lambda x: x[1])) + "."
                           if others else "")
            if not rows:
                why = ("The reports cover the product's whole prequalified life, so it has probably not been delivered through UNICEF with Gavi support (last report: end August 2026)."
                       if whole_life_covered else
                       "The reports start in 2016, so a delivery before 2016 cannot be ruled out. Look in Gavi country documents.")
                note = f"No delivery of this product to {cname} in the UNICEF Gavi shipment reports 2016 to 2026. {why} {others_note} {intro_note}".replace("  ", " ").strip()
                for code in ("M5", "M4"):
                    m45_rows.append({"product_id": pid, "iso3": iso, "milestone_code": code, "date": "", "date_precision": "",
                                     "status": "not_found", "source_id": "unicef_gavi_2016", "evidence": "", "confidence": "low", "notes": note})
                continue
            first = rows[0]
            n_reports = len({r["report_file"] for r in rows})
            seen = f"{len(rows)} delivered shipment line{'s' if len(rows) != 1 else ''} in {n_reports} report{'s' if n_reports != 1 else ''}, {rows[0]['actual_delivery_date']} to {rows[-1]['actual_delivery_date']}."
            years_rows = [r for r in rows if r["gavi_approval_year"]]
            first_year_row = min(years_rows, key=lambda r: (r["gavi_approval_year"], r["actual_delivery_date"])) if years_rows else None
            label = "" if first["date_column_label"].startswith("Actual Delivery") else f" The report labels this date '{first['date_column_label']}'."
            censored = (not whole_life_covered) and first["actual_delivery_date"] < "2017-01-01"
            if censored:
                m45_rows.append({"product_id": pid, "iso3": iso, "milestone_code": "M5", "date": "", "date_precision": "",
                                 "status": "not_found", "source_id": m45.SOURCE_IDS[first["report_file"]],
                                 "evidence": m45.describe(first), "confidence": "low",
                                 "notes": f"First delivery predates the public records, which start in 2016. Earliest visible delivery: {first['actual_delivery_date']}. {seen} {intro_note} Look in Gavi country documents."})
                m45_rows.append({"product_id": pid, "iso3": iso, "milestone_code": "M4", "date": "", "date_precision": "",
                                 "status": "not_found", "source_id": m45.SOURCE_IDS[(first_year_row or first)["report_file"]],
                                 "evidence": m45.describe(first_year_row or first), "confidence": "low",
                                 "notes": f"Gavi approval predates the public shipment records. Earliest approval year visible: {first_year_row['gavi_approval_year'] if first_year_row else 'none'}. {intro_note} Look in Gavi country documents."})
                continue
            intro_before = bool(years) and min(years) < int(first["actual_delivery_date"][:4])
            explained = any(d < first["actual_delivery_date"] for d in others.values())
            if not intro_before:
                earlier = ""
            elif explained:
                earlier = f" WHO dates the introduction of this vaccine type to {min(years)}, before this delivery; another brand was in use first. {others_note}"
            else:
                earlier = f" WHO dates the introduction of this vaccine type to {min(years)}, before this delivery, and no other brand appears earlier in the reports: doses probably reached the country earlier by a route outside these reports. {others_note}"
            if whole_life_covered:
                conf = "medium" if intro_before and not explained else "high"
                cav = "The reports cover the product's whole prequalified life."
            else:
                conf = "medium"
                cav = f"Earliest delivery in the public records, which start in 2016; the product is absent from the 2016 report for {cname}. An earlier delivery, such as a demonstration project or campaign, cannot be ruled out."
            since = name_map[first["product_raw"].strip()].get("certain_before") or ""
            if since and first["actual_delivery_date"] >= since:
                conf = "medium"
                cav += f" The brand is probable, not certain: from {since} the report's label '{first['product_raw']}' fits more than one prequalified product."
            m45_rows.append({"product_id": pid, "iso3": iso, "milestone_code": "M5", "date": first["actual_delivery_date"],
                             "date_precision": "day", "status": "found", "source_id": m45.SOURCE_IDS[first["report_file"]],
                             "evidence": m45.describe(first), "confidence": conf, "notes": f"{cav}{label} {seen} {intro_note}{earlier}".strip()})
            if first_year_row:
                m45_rows.append({"product_id": pid, "iso3": iso, "milestone_code": "M4", "date": first_year_row["gavi_approval_year"],
                                 "date_precision": "year", "status": "found", "source_id": m45.SOURCE_IDS[first_year_row["report_file"]],
                                 "evidence": m45.describe(first_year_row), "confidence": "medium",
                                 "notes": f"Earliest Gavi approval year attached to a delivered shipment of this product (upper bound per DEC-2026-12-12-04). {intro_note}"})
                # Do NOT attach M4 caveat to typbar_tcv NPL (overridden to not_found via vaccines_milestones.csv)
                if not (pid == "typbar_tcv" and iso == "NPL"):
                    vax_caveats.append({
                        "product_id": pid, "iso3": iso, "milestone_code": "M4",
                        "caveat": "upper_bound", "segments": "",
                        "reason": "Gavi allocation year read from a UNICEF shipment line rather than the Gavi decision letter (DEC-2026-12-12-04).",
                    })
            else:
                m45_rows.append({"product_id": pid, "iso3": iso, "milestone_code": "M4", "date": "", "date_precision": "",
                                 "status": "not_found", "source_id": m45.SOURCE_IDS[first["report_file"]],
                                 "evidence": m45.describe(first), "confidence": "low",
                                 "notes": f"Delivered shipment lines carry no Gavi approval year. {intro_note}"})
    upsert_rows(REPO / "data/extracted/m4_m5_from_shipments.csv", MS_FIELDS, m45_rows, lambda r: (r["product_id"], r["iso3"], r["milestone_code"]))

    # 4. Curated M6 events (4 verified first introductions; NPL typbar_tcv overridden as TyphiBEV other_brand)
    ev_path = REPO / "data/reference/m6_events.csv"
    ev_fields = list(read_csv(ev_path)[0].keys())
    ev_new = [
        {
            "iso3": "NPL", "product_id": "synflorix", "event": "first_introduction", "date": "2015", "date_precision": "year",
            "source_id": "pmc12846638_npl_pcv10",
            "evidence": "This is therefore a key concern in Nepal, which introduced the 10-valent PCV (PCV10) into its national immunization program in 2015",
            "confidence": "high", "brand_basis": "PCV10 named; Synflorix was the only WHO-PQ PCV10 in 2015 (also confirmed by UNICEF Gavi PCV10-2 shipments)",
            "notes": "Routine national infant immunization introduction of Synflorix (PCV10) in Nepal in 2015.",
        },
        {
            "iso3": "NPL", "product_id": "rotarix", "event": "first_introduction", "date": "2020-07", "date_precision": "month",
            "source_id": "pmc13121850_npl_imm",
            "evidence": "the rotavirus vaccine was introduced into Nepal's National Immunization Program in July 2020.",
            "confidence": "high", "brand_basis": "UNICEF Gavi shipments confirm Rotarix (Rota vaccine, liq-mono, 1 ds strips of 5; first delivery 2020-06-16)",
            "notes": "Routine national introduction of Rotarix in Nepal in July 2020.",
        },
        {
            "iso3": "KHM", "product_id": "prevenar13", "event": "first_introduction", "date": "2015-01", "date_precision": "month",
            "source_id": "pmc5930902_khm_pcv13",
            "evidence": "Childhood vaccination with the 13-valent pneumococcal conjugate vaccine (PCV13) was introduced in Cambodia in January 2015.",
            "confidence": "high", "brand_basis": "PCV13 named; Prevenar 13 was the only PCV13 in 2015 (also confirmed by UNICEF Gavi PCV13-1 shipments)",
            "notes": "Routine national introduction of Prevenar 13 in Cambodia in January 2015.",
        },
        {
            "iso3": "LKA", "product_id": "gardasil4", "event": "first_introduction", "date": "2017-07", "date_precision": "month",
            "source_id": "pmc12211446_lka_hpv",
            "evidence": "HPV vaccination was initiated into the National Immunization Schedule Sri Lanka, in July/2017.",
            "confidence": "high", "brand_basis": "Article specifies 'the present quadrivalent HPV vaccine in Sri Lanka'; UNICEF Gavi delivered 'HPV vaccine 4-valent, 1 dose' from 2017-09-25",
            "notes": "School-based national introduction of Gardasil 4 in Sri Lanka in July 2017 (grade 6 girls).",
        },
    ]
    upsert_rows(ev_path, ev_fields, ev_new, lambda r: (r["product_id"], r["iso3"]))

    # 5. Append vaccine caveats
    cav_path = REPO / "data/reference/milestone_caveats.csv"
    upsert_rows(cav_path, CAV_FIELDS, vax_caveats, lambda r: (r["product_id"], r["iso3"], r["milestone_code"], r["caveat"]))


def update_medicines() -> None:
    med_prods = [r["product_id"] for r in read_csv(REPO / "data/medicines/products.csv")]
    med_ms = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in read_csv(REPO / "data/medicines/milestones.csv")}
    floors = {}
    for pid in med_prods:
        ds = [med_ms[(pid, "", c)]["date"] for c in ("M1", "M2") if (pid, "", c) in med_ms and med_ms[(pid, "", c)]["date"]]
        floors[pid] = min(ds) if ds else ""

    # 1. WHO PQ CRP M3
    wb = openpyxl.load_workbook(REPO / f"sources/medicines/{DATE_TAG}/who_crp_registered_products.xlsx", read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    crp_hits: dict[tuple[str, str], list[tuple[str, str]]] = collections.defaultdict(list)
    for idx, row in enumerate(ws.iter_rows(values_only=True), 1):
        if not row or len(row) < 7:
            continue
        country = str(row[4] or "").strip()
        iso = ISO_BY_NAME.get(country)
        if not iso:
            continue
        prod_text = str(row[2] or "").strip()
        pid, basis = classify_med(prod_text)
        if not pid:
            continue
        raw_dt = row[6]
        if isinstance(raw_dt, (dt.datetime, dt.date)):
            d = raw_dt.strftime("%Y-%m-%d")
            raw_s = d
        else:
            raw_s = str(raw_dt or "").strip()
            m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", raw_s)
            if not m:
                continue
            a, b, yr = int(m.group(1)), int(m.group(2)), int(m.group(3))
            padded = len(m.group(1)) == 2 and len(m.group(2)) == 2
            if a > 12:
                day, month = a, b
            elif b > 12:
                month, day = a, b
            elif padded:
                day, month = a, b
            else:
                month, day = a, b
            d = f"{yr:04d}-{month:02d}-{day:02d}"
        who_no = str(row[0] or "").strip()
        holder = str(row[3] or "").strip()
        reg_no = str(row[7] or "").strip() if len(row) > 7 else ""
        ev = f"{who_no} {prod_text} | {holder} | registered {raw_s} | {reg_no} | sheet '{wb.sheetnames[0]}' row {idx}"
        crp_hits[(pid, iso)].append((d, ev))
    wb.close()

    # 2. Global Fund PQR (M4/M5 + prices)
    pqr_gz = REPO / f"sources/medicines/{DATE_TAG}/gf_pqr_transactions.csv.gz"
    found_tx: dict[str, dict | None] = {}
    with gzip.open(pqr_gz, "rt", encoding="utf-8-sig", errors="replace", newline="") as fh:
        for r in csv.DictReader(fh):
            pk = r["Primary Key"]
            if pk not in found_tx:
                strength, _, form = r["Description "].partition("|")
                pid, basis = classify_med(r["Product"], strength.strip(), form.strip())
                found_tx[pk] = None if not pid else {
                    "product_id": pid, "iso3": ISO_BY_NAME.get(r["Country/Teritorry"].strip(), ""),
                    "country": r["Country/Teritorry"].strip(), "transaction": pk, "match_basis": basis,
                    "product": r["Product"].strip(), "description": r["Description "].strip(),
                    "presentation": presentation(r["Description "]), "pack": r["Product Pack"].strip(),
                    "units_per_pack": r["Nb of Suom in Pack"].strip(),
                    "manufacturer": r["Manufacturer  "].strip(),
                    "supplier": r["Supplier/Agent/Manufacturer/Intermediatry  "].strip(),
                    "grant": r["Grant Name"].strip(),
                    "purchase_order_date": iso_date(r["Purchase Order Date"]),
                    "scheduled_delivery_date": iso_date(r.get("Scheduled Delivery Date", "")),
                    "actual_delivery_date": iso_date(r["Actual Delivery Date"]),
                    "freight": r["Freight Cost "].strip(),
                    "invoice_currency": r["Invoice Currency Name"].strip(),
                    "status": r["Status"].strip(), "measures": {},
                }
            if found_tx[pk] is not None:
                found_tx[pk]["measures"][r["Measure Names"]] = r["Measure Values"]

    all_tx = []
    for t in found_tx.values():
        if t is None:
            continue
        m = t.pop("measures")
        packs, pack_price, total = (number(m.get(k, "")) for k in ("Pack quantity", "Product pack (USD)", "Total Product Cost (USD)"))
        per_pack = number(t["units_per_pack"])
        usable = bool(packs and pack_price and per_pack and packs > 0 and pack_price > 0 and per_pack > 0)
        t.update(
            packs=m.get("Pack quantity", "").replace(",", ""),
            pack_price_usd=m.get("Product pack (USD)", "").replace(",", ""),
            total_cost_usd=m.get("Total Product Cost (USD)", "").replace(",", ""),
            unit=unit_of(t["presentation"].partition("|")[2]),
            unit_price_usd=round(pack_price / per_pack, 5) if usable else "",
            units=int(round(packs * per_pack)) if usable else "",
            flag="" if usable else "no_price",
        )
        if usable and total and abs(packs * pack_price - total) > max(1.0, 0.02 * total):
            t["flag"] = "total_does_not_match"
        if t["actual_delivery_date"] and floors.get(t["product_id"]) and t["actual_delivery_date"] < floors[t["product_id"]] and not t["flag"]:
            t["flag"] = "before_first_approval"
        all_tx.append(t)

    # Worldwide medians for price ratio / far_from_typical outlier flagging (DEC-2026-12-22-02)
    world_grp: dict[tuple[str, str, str], list[dict]] = collections.defaultdict(list)
    for t in all_tx:
        if t["actual_delivery_date"]:
            world_grp[(t["product_id"], t["presentation"], t["actual_delivery_date"][:4])].append(t)
    world_meds: dict[tuple[str, str, str], float] = {}
    first_world_year: dict[tuple[str, str], str] = {}
    for key, grp in world_grp.items():
        usable = [t["unit_price_usd"] for t in grp if not t["flag"]]
        if len(usable) >= MIN_GROUP:
            mid = statistics.median(usable)
            for t in grp:
                if not t["flag"] and not (mid / FAR <= t["unit_price_usd"] <= mid * FAR):
                    t["flag"] = "far_from_typical"
        clean = [t["unit_price_usd"] for t in grp if not t["flag"]]
        if clean:
            world_meds[key] = round(statistics.median(clean), 5)
            pp = (key[0], key[1])
            first_world_year[pp] = min(first_world_year.get(pp, "9999"), key[2])

    wave_tx = [t for t in all_tx if t["iso3"] in WAVE_ISOS]
    wave_tx.sort(key=lambda t: (t["product_id"], t["iso3"], t["actual_delivery_date"] or "9", int(t["transaction"])))

    # Append gf_matched_transactions.csv (Wave 3B only)
    gf_m_fields = ["iso3", "product_id", "match_basis", "transaction", "product", "description", "manufacturer", "grant", "purchase_order_date", "scheduled_delivery_date", "actual_delivery_date", "status"]
    gf_m_new = [{f: t.get(f, "") for f in gf_m_fields} for t in wave_tx]
    upsert_rows(REPO / "data/medicines/extracted/gf_matched_transactions.csv", gf_m_fields, gf_m_new, lambda r: (r["iso3"], r["transaction"]))

    # Append transactions.csv (Wave 3B only)
    tx_fields = ["product_id", "iso3", "transaction", "presentation", "pack", "units_per_pack", "unit", "packs", "pack_price_usd", "unit_price_usd", "total_cost_usd", "units", "purchase_order_date", "actual_delivery_date", "manufacturer", "supplier", "grant", "freight", "invoice_currency", "status", "flag"]
    upsert_rows(REPO / "data/medicines/prices/transactions.csv", tx_fields, wave_tx, lambda r: (r["iso3"], r["transaction"]))

    # Append prices/by_year.csv (Wave 3B only)
    by_yr_grp: dict[tuple[str, str, str, str], list[dict]] = collections.defaultdict(list)
    for t in wave_tx:
        if t["actual_delivery_date"]:
            by_yr_grp[(t["product_id"], t["iso3"], t["presentation"], t["actual_delivery_date"][:4])].append(t)
    by_yr_new = []
    for (pid, iso, pres, yr), grp in sorted(by_yr_grp.items()):
        good = [t for t in grp if not t["flag"]]
        wmed = world_meds.get((pid, pres, yr))
        med = round(statistics.median(t["unit_price_usd"] for t in good), 5) if good else ""
        tot_u = sum(t["units"] for t in good) if good else ""
        vwap = round(sum(t["unit_price_usd"] * t["units"] for t in good) / tot_u, 5) if good and tot_u else ""
        by_yr_new.append({
            "product_id": pid, "iso3": iso, "presentation": pres, "year": yr,
            "unit": grp[0]["unit"], "transactions": len(grp), "flagged": len(grp) - len(good),
            "units": tot_u, "median_unit_price_usd": med,
            "lowest_unit_price_usd": min(t["unit_price_usd"] for t in good) if good else "",
            "highest_unit_price_usd": max(t["unit_price_usd"] for t in good) if good else "",
            "volume_weighted_unit_price_usd": vwap,
            "worldwide_median_unit_price_usd": wmed or "",
            "ratio_to_worldwide_median": round(med / wmed, 2) if med != "" and wmed else "",
        })
    by_yr_fields = ["product_id", "iso3", "presentation", "year", "unit", "transactions", "flagged", "units", "median_unit_price_usd", "lowest_unit_price_usd", "highest_unit_price_usd", "volume_weighted_unit_price_usd", "worldwide_median_unit_price_usd", "ratio_to_worldwide_median"]
    upsert_rows(REPO / "data/medicines/prices/by_year.csv", by_yr_fields, by_yr_new, lambda r: (r["product_id"], r["iso3"], r["presentation"], r["year"]))

    # Append analysis/lag_prices.csv (Wave 3B only; lag columns filled automatically by atlas build -> refresh_lags)
    course = {r["product_id"]: float(r["units_per_person"]) for r in read_csv(REPO / "data/medicines/reference/price_units.csv") if r.get("units_per_person")}
    course_basis = {r["product_id"]: r["basis"] for r in read_csv(REPO / "data/medicines/reference/price_units.csv") if r.get("units_per_person")}
    lp_fields = list(read_csv(REPO / "data/medicines/analysis/lag_prices.csv")[0].keys())
    lp_new = []
    for pid in med_prods:
        for iso in WAVE_ISOS:
            good_del = sorted([t for t in wave_tx if t["product_id"] == pid and t["iso3"] == iso and t["actual_delivery_date"] and not t["flag"]], key=lambda x: x["actual_delivery_date"])
            if not good_del:
                lp_new.append({f: "" for f in lp_fields} | {"product_id": pid, "iso3": iso, "price_note": "No Global Fund PQR delivery recorded."})
                continue
            d0 = good_del[0]["actual_delivery_date"]
            first_rows = [t for t in good_del if t["actual_delivery_date"] == d0]
            pres = first_rows[0]["presentation"]
            unit = first_rows[0]["unit"]
            p0 = round(statistics.median(t["unit_price_usd"] for t in first_rows), 5)
            wmed0 = world_meds.get((pid, pres, d0[:4]))
            fy = first_world_year.get((pid, pres), "")
            wmed_fy = world_meds.get((pid, pres, fy)) if fy else None
            same_pres = [t for t in good_del if t["presentation"] == pres]
            ly = max(t["actual_delivery_date"][:4] for t in same_pres)
            p_last = round(statistics.median(t["unit_price_usd"] for t in same_pres if t["actual_delivery_date"][:4] == ly), 5)
            cpp_u = course.get(pid)
            lp_new.append({
                "product_id": pid, "iso3": iso,
                "first_delivery_in_dataset": d0, "first_global_fund_delivery": d0,
                "presentation": pres, "unit": unit, "pack": first_rows[0]["pack"],
                "manufacturer": first_rows[0]["manufacturer"], "transactions_in_first_delivery": len(first_rows),
                "unit_price_first_delivery_usd": p0, "worldwide_median_that_year_usd": wmed0 or "",
                "ratio_to_worldwide_median": round(p0 / wmed0, 2) if wmed0 else "",
                "first_year_anywhere": fy, "worldwide_median_first_year_usd": wmed_fy or "",
                "price_change_since_first_year_pct": round((p0 / wmed_fy - 1) * 100, 1) if wmed_fy else "",
                "latest_year": ly, "latest_unit_price_usd": p_last,
                "price_change_first_to_latest_pct": round((p_last / p0 - 1) * 100, 1) if p0 else "",
                "cost_per_person_first_delivery_usd": round(p0 * cpp_u, 2) if cpp_u else "",
                "cost_per_person_latest_usd": round(p_last * cpp_u, 2) if cpp_u else "",
                "cost_per_person_basis": course_basis.get(pid, "") if cpp_u else "",
                "price_note": "Nominal USD per unit from Global Fund PQR delivery (freight status in transactions.csv).",
            })
    upsert_rows(REPO / "data/medicines/analysis/lag_prices.csv", lp_fields, lp_new, lambda r: (r["product_id"], r["iso3"]))

    # 3. WHO TB notifications (DEC-2026-12-28-08: >= 10 patients started for national_programme)
    tb_raw = list(csv.DictReader((REPO / f"sources/medicines/{DATE_TAG}/who_tb_notifications.csv").open(encoding="utf-8-sig")))
    TB_VARS = {
        "bdq": ("mdrxdr_bdq", "bedaquiline"),
        "dlm": ("mdrxdr_dlm", "delamanid (the question counts expanded access and compassionate use too)"),
        "pa": ("mdrxdr_bpalm", "the all-oral BPaLM or BPaL regimen, which contains pretomanid"),
    }
    TB_THRESHOLD = 10
    tb_by: dict[tuple[str, str], list[tuple[int, str, str]]] = collections.defaultdict(list)
    for r in tb_raw:
        if r["iso3"] not in WAVE_ISOS:
            continue
        yr = int(r["year"])
        for pid, (var, _) in TB_VARS.items():
            used = (r.get(f"{var}_used") or "").strip()
            tx = (r.get(f"{var}_tx") or "").strip()
            if used or tx:
                tb_by[(pid, r["iso3"])].append((yr, used, tx))

    # 4. Curated WMR policy adoption (verified from archived WMR 2013, 2014, 2016, 2018, 2019, 2020 PDFs).
    # The last value is the reason for an upper_bound caveat, or "" for none.
    listed_before = "Already recommended in this WMR edition (or prior edition not checked); policy adoption may be earlier."
    wmr_map = {
        ("as_inj", "THA"): ("2018", "med_who_wmr_2019", "WMR 2019 p.161 (policy 2018): Thailand - DHA-PPQ | AS | - | CQ+PQ (2017 WMR 2018 p.145 was QN+D; switch to AS in 2018).",
                            "WHO's World Malaria Report 2013 (p.215 and p.235) lists AS; QN with the adoption year 2004. The 2014 report and the tables for 2015 to 2017 list QN+D. So artesunate was in the policy before, and was back by 2018 at the latest."),
        ("pyras", "THA"): ("2019", "med_who_wmr_2020", "WMR 2020 p.211 (policy 2019): Thailand - DHA-PPQ; AS-PYR | AS | - | CQ+PQ (2018 WMR 2019 p.161 was DHA-PPQ only; clean addition of AS-PYR in 2019).", ""),
        ("as_inj", "KHM"): ("2015", "med_who_wmr_2016", "WMR 2016 p.135 (policy 2015): Cambodia - AS+MQ; DHA-PPQ+PQ | AM; AS; QN | - | DHA-PPQ (WMR 2014 p.201 was AM; QN; WMR 2015 not archived).", listed_before),
        ("as_inj", "NPL"): ("2013", "med_who_wmr_2014", "WMR 2014 p.201 (policy 2013): Nepal | CQ | AL+PQ | AS; QN | - | CQ+PQ(14d) (adoption year blank on p.142).", listed_before),
        ("as_inj", "LKA"): ("2018", "med_who_wmr_2019", "WMR 2019 p.161 (policy 2018): Sri Lanka - AL+PQ | AS | - | CQ+PQ (WMR 2016 p.135, policy 2015, was QN).",
                            "WHO's tables for 2016 and 2017 have no row for Sri Lanka, so artesunate was adopted by 2018 at the latest, possibly in 2016."),
    }

    med_extra_ms: list[dict] = []
    med_extra_cav: list[dict] = []
    gf_bound = "The Global Fund file shows only orders it financed; another buyer (the United States programme, the government or a donation) may have ordered or delivered earlier."
    for pid in med_prods:
        floor = floors[pid]
        for iso in WAVE_ISOS:
            # M3
            chits = sorted(crp_hits.get((pid, iso), []), key=lambda x: x[0])
            if chits:
                d, ev = chits[0]
                med_extra_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "date": d, "date_precision": "day", "status": "found",
                    "source_id": f"med_who_crp_{SRC_TAG}", "evidence": ev, "confidence": "medium",
                    "notes": f"Registration through WHO's collaborative procedure ({len(chits)} entr{'y' if len(chits)==1 else 'ies'} in sheet). General Thai FDA drug search returned HTTP 403; carries upper_bound caveat.",
                })
                med_extra_cav.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "caveat": "upper_bound", "segments": "",
                    "reason": "Earliest registration made through WHO's collaborative procedure; a version registered outside that procedure could be earlier.",
                })
            else:
                if iso == "THA":
                    sid, note = f"med_who_crp_{SRC_TAG}", "Thai FDA pertento drug search returned HTTP 403 Forbidden (never bypassed); not listed in WHO CRP."
                elif iso == "LKA":
                    sid, note = "lka_nmra_valid_reg_2026_12_29", "Sri Lanka NMRA MEDICINE VALID REGISTRATIONS 16.12.2026.xls shows current 5-year licence cycle dates only (never written as M3); not listed in WHO CRP."
                elif iso == "NPL":
                    sid, note = f"med_who_crp_{SRC_TAG}", "Nepal DDA portal (dams.dda.gov.np) requires login and www.dda.gov.np timed out; not listed in WHO CRP."
                else:
                    sid, note = f"med_who_crp_{SRC_TAG}", "Cambodia DDF publishes EML PDFs only and CamPORS did not resolve; not listed in WHO CRP."
                med_extra_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": sid, "evidence": "", "confidence": "medium", "notes": note,
                })

            # M4 & M5 (Global Fund PQR)
            mine_gf = [t for t in wave_tx if t["product_id"] == pid and t["iso3"] == iso]
            ok_gf = [t for t in mine_gf if not (floor and t["actual_delivery_date"] and t["actual_delivery_date"] < floor)]
            orders = sorted(((t["purchase_order_date"], t) for t in ok_gf if t["purchase_order_date"] and (not floor or t["purchase_order_date"] >= floor)), key=lambda x: (x[0], int(x[1]["transaction"])))
            dels = sorted(((t["actual_delivery_date"], t) for t in ok_gf if t["actual_delivery_date"]), key=lambda x: (x[0], int(x[1]["transaction"])))
            for code, items, label in (("M4", orders, "purchase order"), ("M5", dels, "delivery")):
                if not items:
                    med_extra_ms.append({
                        "product_id": pid, "iso3": iso, "milestone_code": code,
                        "date": "", "date_precision": "", "status": "not_found",
                        "source_id": f"med_gf_pqr_{SRC_TAG}", "evidence": "", "confidence": "medium",
                        "notes": f"No Global Fund-financed {label} of this product reported for {iso} in PQR snapshot {DATE_TAG}.",
                    })
                else:
                    d0, t0 = items[0]
                    ev = f"{t0['product']} {t0['description']} | {t0['manufacturer']} | grant {t0['grant']} | ordered {t0['purchase_order_date']} | delivered {t0['actual_delivery_date']} | transaction {t0['transaction']}"
                    med_extra_ms.append({
                        "product_id": pid, "iso3": iso, "milestone_code": code,
                        "date": d0, "date_precision": "day", "status": "found",
                        "source_id": f"med_gf_pqr_{SRC_TAG}", "evidence": ev, "confidence": "medium",
                        "notes": f"Earliest of {len(items)} Global Fund-financed {label}s reported (upper bound).",
                    })
                    med_extra_cav.append({
                        "product_id": pid, "iso3": iso, "milestone_code": code,
                        "caveat": "upper_bound", "segments": "", "reason": gf_bound,
                    })

            # M6 (WHO TB notifications or WMR policy)
            if pid in TB_VARS:
                mine_tb = sorted(tb_by.get((pid, iso), []))
                var, label = TB_VARS[pid]
                counts = {y: int(tx) for y, u, tx in mine_tb if tx.isdigit() and int(tx) > 0}
                enough = [y for y in sorted(counts) if counts[y] >= TB_THRESHOLD]
                # As in build_medicines.py: a "yes" counts unless WHO's file gives 0 patients for that year.
                started = [y for y, u, tx in mine_tb if (tx.isdigit() and int(tx) > 0) or (u == "1" and tx != "0")]
                if enough:
                    first = enough[0]
                    ev = f"WHO TB {var}: " + " ".join(
                        f"{y}:{'yes' if u=='1' else 'no' if u=='0' else 'unknown'}" + (f" ({tx} started)" if tx else "")
                        for y, u, tx in mine_tb
                    )
                    med_extra_ms.append({
                        "product_id": pid, "iso3": iso, "milestone_code": "M6",
                        "date": str(first), "date_precision": "year", "status": "found",
                        "source_id": f"med_who_tb_{SRC_TAG}", "evidence": ev, "confidence": "high",
                        "notes": f"First year in which the national TB programme told WHO that at least {TB_THRESHOLD} patients had been started on {label} (DEC-2026-12-28-08).",
                    })
                    # Check upper_bound conditions per DEC-2026-12-28-08
                    earlier_yes_no_num = [y for y, u, tx in mine_tb if y < first and u == "1" and not tx]
                    below = sorted(y for y, u, tx in mine_tb if y < first and (u == "0" or (tx.isdigit() and int(tx) < TB_THRESHOLD)))
                    reasons = []
                    if earlier_yes_no_num:
                        reasons.append(f"WHO records 'yes' with no patient count in {earlier_yes_no_num[0]}, before {first}.")
                    if not below:
                        reasons.append(f"{first} is the first year with a number in WHO's file, so {TB_THRESHOLD} patients could have been reached earlier.")
                    else:
                        gap = [y for y in range(below[-1] + 1, first) if not any(yy == y for yy, _, _ in mine_tb)]
                        if gap:
                            reasons.append(f"No answer for {gap}: the last year known below {TB_THRESHOLD} patients is {below[-1]}, and the first at or above is {first}.")
                    if reasons:
                        med_extra_cav.append({
                            "product_id": pid, "iso3": iso, "milestone_code": "M6",
                            "caveat": "upper_bound", "segments": "", "reason": " ".join(reasons),
                        })
                elif started:
                    first = started[0]
                    ev = f"WHO TB {var}: " + " ".join(
                        f"{y}:{'yes' if u=='1' else 'no' if u=='0' else 'unknown'}" + (f" ({tx} started)" if tx else "")
                        for y, u, tx in mine_tb
                    )
                    med_extra_ms.append({
                        "product_id": pid, "iso3": iso, "milestone_code": "M6",
                        "date": str(first), "date_precision": "year", "status": "found",
                        "source_id": f"med_who_tb_{SRC_TAG}", "evidence": ev, "confidence": "medium",
                        "notes": f"Early start (< {TB_THRESHOLD} patients in every reported year; m6_scope=ministry_pilot per DEC-2026-12-28-08)." if counts else
                                 f"First year in which the national TB programme told WHO that patients had been started on {label}. "
                                 f"WHO's file gives no number of patients, so it counts as an early start under the programme, not a national rollout (DEC-2026-12-28-08).",
                    })
                    none_yet = {y: "'no'" if u == "0" else "answer of 0 patients" for y, u, tx in mine_tb if y < first and (u == "0" or tx == "0")}
                    last = max(none_yet, default=0)
                    if last < first - 1:
                        gap = f"{last + 1}" if last + 2 == first else f"{last + 1} to {first - 1}"
                        med_extra_cav.append({
                            "product_id": pid, "iso3": iso, "milestone_code": "M6",
                            "caveat": "upper_bound", "segments": "",
                            "reason": f"No answer for {gap}: the last {none_yet[last]} is for {last}, so the first patients could have been started as early as {last + 1}."
                            if none_yet else f"{first} is the first year with an answer to WHO's question, so patients could have been started earlier.",
                        })
                else:
                    ev = f"WHO TB {var}: " + " ".join(
                        f"{y}:{'yes' if u=='1' else 'no' if u=='0' else 'unknown'}" + (f" ({tx} started)" if tx else "")
                        for y, u, tx in mine_tb
                    ) if mine_tb else ""
                    med_extra_ms.append({
                        "product_id": pid, "iso3": iso, "milestone_code": "M6",
                        "date": "", "date_precision": "", "status": "not_found",
                        "source_id": f"med_who_tb_{SRC_TAG}", "evidence": ev, "confidence": "medium",
                        "notes": f"No reported year with >=1 patient started on {label} in WHO TB notifications (DEC-2026-12-28-02/08).",
                    })
            elif (pid, iso) in wmr_map:
                yr, sid, ev, bound_reason = wmr_map[(pid, iso)]
                med_extra_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M6",
                    "date": yr, "date_precision": "year", "status": "found",
                    "source_id": sid, "evidence": ev, "confidence": "medium",
                    "notes": "Antimalarial drug policy adoption year from WHO World Malaria Report Annex (m6_scope=policy_adoption).",
                })
                if bound_reason:
                    med_extra_cav.append({
                        "product_id": pid, "iso3": iso, "milestone_code": "M6",
                        "caveat": "upper_bound", "segments": "",
                        "reason": bound_reason,
                    })
            else:
                med_extra_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M6",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": "", "evidence": "", "confidence": "low",
                    "notes": "No date found in the archived WHO TB/WMR bulk feeds searched.",
                })

    upsert_rows(REPO / "data/medicines/reference/extra_milestones.csv", MS_FIELDS, med_extra_ms, lambda r: (r["product_id"], r["iso3"], r["milestone_code"]))
    upsert_rows(REPO / "data/medicines/reference/extra_caveats.csv", CAV_FIELDS, med_extra_cav, lambda r: (r["product_id"], r["iso3"], r["milestone_code"], r["caveat"]))


def update_diagnostics() -> None:
    dx_prods = ["xpert_mtb_rif", "xpert_mtb_ultra", "xpert_mtb_xdr", "oraquick_hiv_st"]
    # 1. WHO TB labs Xpert M6
    by_iso: dict[str, list[tuple[int, int]]] = collections.defaultdict(list)
    with (REPO / f"sources/diagnostics/{DATE_TAG}/who_tb_labs.csv").open(encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f):
            iso = (r.get("iso3") or "").strip()
            if iso not in WAVE_ISOS:
                continue
            yr = (r.get("year") or "").strip()
            if not yr.isdigit():
                continue
            lx = (r.get("lab_xpert") or "").strip()
            xp = (r.get("xpert") or "").strip()
            val = lx if lx.isdigit() and int(lx) > 0 else (xp if xp.isdigit() and int(xp) > 0 else "")
            if val:
                by_iso[iso].append((int(yr), int(val)))
    xpert_m6 = {}
    for iso, pairs in by_iso.items():
        pairs.sort()
        y0 = pairs[0][0]
        col = "lab_xpert" if y0 <= 2014 else "xpert"
        trail = " ".join(f"{y}:{s}" for y, s in pairs[:5])
        xpert_m6[iso] = (str(y0), f"WHO TB labs {col} sites by year: {trail}")

    # 2. Global Fund PQR diagnostic M4/M5 + prices
    pqr_gz = REPO / f"sources/medicines/{DATE_TAG}/gf_pqr_transactions.csv.gz"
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
                "product_id": pid, "country": (r.get("Country/Teritorry") or "").strip(),
                "iso3": ISO_BY_NAME.get((r.get("Country/Teritorry") or "").strip(), ""),
                "desc": (r.get("Description ") or "").strip(), "pack": (r.get("Product Pack") or "").strip(),
                "suom": _parse_num(r.get("Nb of Suom in Pack", "")),
                "po_date": _parse_gf_date(r.get("Purchase Order Date", "")),
                "del_date": _parse_gf_date(r.get("Actual Delivery Date", "")),
                "po_no": (r.get("Purchase Order Number") or "").strip(),
                "pack_qty": None, "pack_usd": None,
            })
            mn = r.get("Measure Names") or ""
            mv = _parse_num(r.get("Measure Values", ""))
            if mn == "Pack quantity":
                tx["pack_qty"] = mv
            elif mn == "Product pack (USD)":
                tx["pack_usd"] = mv

    dx_prices = []
    for tx in txs.values():
        if tx["del_date"] and tx["pack_usd"] and tx["pack_usd"] > 0 and tx["pack_qty"] and tx["pack_qty"] > 0 and tx["suom"] and tx["suom"] > 0:
            unit_usd = tx["pack_usd"] / tx["suom"]
            units = tx["pack_qty"] * tx["suom"]
            dx_prices.append({
                "product_id": tx["product_id"], "iso3": tx["iso3"], "country": tx["country"],
                "year": tx["del_date"][:4], "unit_usd": unit_usd, "units": units, "total_usd": unit_usd * units, "flagged": False,
            })
    by_py: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for pr in dx_prices:
        by_py[(pr["product_id"], pr["year"])].append(pr)
    wmeds: dict[tuple[str, str], float] = {}
    for key, grp in by_py.items():
        if len(grp) >= 5:
            med = statistics.median(x["unit_usd"] for x in grp)
            for x in grp:
                if x["unit_usd"] > 4.0 * med or x["unit_usd"] < 0.25 * med:
                    x["flagged"] = True
        clean = [x for x in grp if not x["flagged"]]
        if clean:
            wmeds[key] = statistics.median(x["unit_usd"] for x in clean)

    unit_label = {
        "xpert_mtb_rif": ("cartridge", "Xpert MTB/RIF cartridge"),
        "xpert_mtb_ultra": ("cartridge", "Xpert MTB/RIF Ultra cartridge"),
        "xpert_mtb_xdr": ("cartridge", "Xpert MTB/XDR cartridge"),
        "oraquick_hiv_st": ("test", "OraQuick HIV Self-Test oral-fluid kit"),
    }
    by_py_iso: dict[tuple[str, str, str], list[dict]] = collections.defaultdict(list)
    for pr in dx_prices:
        if pr["iso3"] in WAVE_ISOS:
            by_py_iso[(pr["product_id"], pr["iso3"], pr["year"])].append(pr)
    dx_by_yr_new = []
    for (pid, iso, yr), grp in sorted(by_py_iso.items()):
        clean = [x for x in grp if not x["flagged"]]
        if not clean:
            continue
        prices = [x["unit_usd"] for x in clean]
        med = statistics.median(prices)
        wmed = wmeds.get((pid, yr))
        tot_u = sum(x["units"] for x in clean)
        vwap = sum(x["total_usd"] for x in clean) / tot_u if tot_u else 0
        u_name, pres = unit_label[pid]
        dx_by_yr_new.append({
            "product_id": pid, "iso3": iso, "year": yr, "presentation": pres, "unit": u_name,
            "lowest_unit_price_usd": f"{min(prices):.4f}", "median_unit_price_usd": f"{med:.4f}",
            "highest_unit_price_usd": f"{max(prices):.4f}", "volume_weighted_unit_price_usd": f"{vwap:.4f}",
            "transactions": str(len(clean)), "flagged": str(sum(1 for x in grp if x["flagged"])),
            "ratio_to_worldwide_median": f"{med / wmed:.2f}" if wmed else "",
        })
    dx_by_yr_fields = ["product_id", "iso3", "year", "presentation", "unit", "lowest_unit_price_usd", "median_unit_price_usd", "highest_unit_price_usd", "volume_weighted_unit_price_usd", "transactions", "flagged", "ratio_to_worldwide_median"]
    upsert_rows(REPO / "data/diagnostics/prices/by_year.csv", dx_by_yr_fields, dx_by_yr_new, lambda r: (r["product_id"], r["iso3"], r["year"]))

    dx_ms: list[dict] = []
    dx_cav: list[dict] = []
    for pid in dx_prods:
        for iso in WAVE_ISOS:
            # M3
            note = ("No assay-specific dated IVD registration found in WHO PQ CRP IVDs or archived national portals."
                    if iso != "LKA" else
                    "Sri Lanka NMRA registered medical devices PDF lists generic Cepheid GeneXpert consumables/reagents with 5-year validity periods only (D-08845-FR, D-09628-FR, D-11673-FR), no assay names or first-registration dates; not in WHO PQ CRP IVDs.")
            dx_ms.append({"product_id": pid, "iso3": iso, "milestone_code": "M3", "date": "", "date_precision": "",
                          "status": "not_found", "source_id": f"dx_who_crp_ivd_{SRC_TAG}", "evidence": "", "confidence": "low", "notes": note})
            # M4 & M5
            mine = [t for t in txs.values() if t["product_id"] == pid and t["iso3"] == iso]
            pos = sorted(((t["po_date"], t) for t in mine if t["po_date"]), key=lambda x: (x[0], x[1]["po_no"]))
            dels = sorted(((t["del_date"], t) for t in mine if t["del_date"]), key=lambda x: (x[0], x[1]["po_no"]))
            for code, items, label in (("M4", pos, "purchase order"), ("M5", dels, "delivery")):
                if not items:
                    dx_ms.append({"product_id": pid, "iso3": iso, "milestone_code": code, "date": "", "date_precision": "",
                                  "status": "not_found", "source_id": f"dx_gf_pqr_{SRC_TAG}", "evidence": "", "confidence": "medium",
                                  "notes": f"No Global Fund PQR diagnostic {label} recorded for {iso}."})
                else:
                    d0, t0 = items[0]
                    ev = f"Global Fund PQR: {t0['country']} | {t0['desc']} | PO {t0['po_no']} ({t0['po_date']}) | delivered {t0['del_date']}"
                    dx_ms.append({"product_id": pid, "iso3": iso, "milestone_code": code, "date": d0, "date_precision": "day",
                                  "status": "found", "source_id": f"dx_gf_pqr_{SRC_TAG}", "evidence": ev, "confidence": "medium",
                                  "notes": f"Earliest Global Fund PQR diagnostic {label} (upper bound)."})
                    dx_cav.append({"product_id": pid, "iso3": iso, "milestone_code": code, "caveat": "upper_bound", "segments": "",
                                   "reason": "Global Fund PQR records Global Fund-financed transactions only; earlier PEPFAR, Unitaid, or domestic procurement may exist."})
            # M6
            if pid == "xpert_mtb_rif" and iso in xpert_m6:
                yr, ev = xpert_m6[iso]
                dx_ms.append({"product_id": pid, "iso3": iso, "milestone_code": "M6", "date": yr, "date_precision": "year",
                              "status": "found", "source_id": f"dx_who_tb_labs_{SRC_TAG}", "evidence": ev, "confidence": "high",
                              "notes": "First year with >=1 operational GeneXpert laboratory site reported to WHO Global TB Laboratories (m6_scope=national_programme)."})
                if yr == "2011":
                    dx_cav.append({"product_id": pid, "iso3": iso, "milestone_code": "M6", "caveat": "upper_bound", "segments": "",
                                   "reason": "2011 is the first year the WHO TB laboratories file has GeneXpert figures, so earlier operational sites cannot be ruled out (DEC-2026-12-25-01)."})
            else:
                dx_ms.append({"product_id": pid, "iso3": iso, "milestone_code": "M6", "date": "", "date_precision": "",
                              "status": "not_found", "source_id": "", "evidence": "", "confidence": "low",
                              "notes": "Country-level public programme rollout date not yet archived from primary national sources."})

    upsert_rows(REPO / "data/diagnostics/reference/extra_milestones.csv", MS_FIELDS, dx_ms, lambda r: (r["product_id"], r["iso3"], r["milestone_code"]))
    upsert_rows(REPO / "data/diagnostics/reference/extra_caveats.csv", CAV_FIELDS, dx_cav, lambda r: (r["product_id"], r["iso3"], r["milestone_code"], r["caveat"]))


def update_biologics() -> None:
    bio_prods = ["trastuzumab", "rituximab", "insulin_glargine", "tocilizumab"]
    bio_ms: list[dict] = []
    for pid in bio_prods:
        for iso in WAVE_ISOS:
            # M3
            sid = "lka_nmra_valid_reg_2026_12_29" if iso == "LKA" else f"bio_who_wla_crp_{SRC_TAG}"
            note = ("Sri Lanka NMRA MEDICINE VALID REGISTRATIONS 16.12.2026.xls shows current 5-year licence cycle dates only (2021-12-16 to 2026-12-04); never written as M3. Not in WHO WLA-CRP."
                    if iso == "LKA" else
                    "No dated single-agent biologic registration in WHO WLA-CRP or accessible public NRA register.")
            bio_ms.append({"product_id": pid, "iso3": iso, "milestone_code": "M3", "date": "", "date_precision": "",
                           "status": "not_found", "source_id": sid, "evidence": "", "confidence": "low", "notes": note})
            # M4 & M5
            for code in ("M4", "M5"):
                bio_ms.append({"product_id": pid, "iso3": iso, "milestone_code": code, "date": "", "date_precision": "",
                               "status": "not_applicable", "source_id": "", "evidence": "", "confidence": "high",
                               "notes": "No global pooled donor procurement feed (Global Fund/Gavi) covers oncology/diabetes biologics."})
            # M6
            if pid == "trastuzumab" and iso == "THA":
                bio_ms.append({
                    "product_id": "trastuzumab", "iso3": "THA", "milestone_code": "M6",
                    "date": "2014", "date_precision": "year", "status": "found",
                    "source_id": "pmc12924373_tha_trastuzumab",
                    "evidence": "In Thailand, trastuzumab was added to the National List of Essential Medicines (NLEM) in 2014 based on evidence of clinical efficacy and cost-effectiveness in patients with node-positive disease.",
                    "confidence": "high",
                    "notes": "Added to Thailand's National List of Essential Medicines (NLEM) in 2014 for HER2-positive early-stage breast cancer (m6_scope=policy_adoption per DEC-2026-12-28-04).",
                })
            else:
                bio_ms.append({"product_id": pid, "iso3": iso, "milestone_code": "M6", "date": "", "date_precision": "",
                               "status": "not_found", "source_id": "", "evidence": "", "confidence": "low",
                               "notes": "Public-sector national formulary/reimbursement introduction date not yet archived from primary national sources."})
    upsert_rows(REPO / "data/biologics/reference/extra_milestones.csv", MS_FIELDS, bio_ms, lambda r: (r["product_id"], r["iso3"], r["milestone_code"]))


def main() -> int:
    n_manifest = update_manifest()
    print(f"sources/manifest.csv: +{n_manifest} new archived snapshot entries")
    update_sources_tables()
    update_vaccines()
    update_medicines()
    update_diagnostics()
    update_biologics()
    print("Wave 3B extraction complete across all 4 modalities.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
