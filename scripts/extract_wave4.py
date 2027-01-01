#!/usr/bin/env python3
"""Deterministic Wave 4 extractor: 6 priority products across all 42 countries.

Products added (30 -> 36 products, 36 x 42 = 1,512 pairs):
  Medicines (4):
    - lzd          (Linezolid 600 mg film-coated tablet; TB; M1=M2 2016-07-11 WHO PQ TB299 per DEC-2027-01-01-02)
    - sof          (Sofosbuvir 400 mg single-agent film-coated tablet; Hepatitis C; FDCs excluded)
    - carbetocin   (Heat-stable carbetocin 100 mcg/mL injection; Maternal Health; WHO PQ RH095; Pabal/Duratocin excluded)
    - cefiderocol  (Cefiderocol 1 g powder for infusion; AMR; WHO PQ MR001)
  Biologics (1):
    - semaglutide  (Semaglutide SC injection for type 2 diabetes; Ozempic & T2D biosimilars; Wegovy & Rybelsus excluded)
  Diagnostics (1):
    - bioline_hiv_syphilis_duo (Bioline HIV/Syphilis Duo; HIV & Syphilis; WHO PQ IVD 0179-012-00)

Strictly idempotent: strips prior rows for the 6 Wave 4 product_ids before
re-emitting sorted rows, preserving all 30 existing products byte-for-byte.

Run via:
  uv run --no-project --with openpyxl python3 scripts/extract_wave4.py
"""
from __future__ import annotations

import collections
import csv
import datetime as dt
import gzip
import hashlib
import html
import io
import json
import pathlib
import re
import statistics
import sys
import zipfile

import openpyxl

REPO = pathlib.Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts.build_med_prices import price_line

SOURCES = REPO / "sources"
MANIFEST = SOURCES / "manifest.csv"
MED_REF = REPO / "data" / "medicines" / "reference"
MED_PRICES = REPO / "data" / "medicines" / "prices"
MED_ANALYSIS = REPO / "data" / "medicines" / "analysis"
BIO_REF = REPO / "data" / "biologics" / "reference"
DX_REF = REPO / "data" / "diagnostics" / "reference"
DX_PRICES = REPO / "data" / "diagnostics" / "prices"

WAVE4_MED = {"lzd", "sof", "carbetocin", "cefiderocol"}
WAVE4_BIO = {"semaglutide"}
WAVE4_DX = {"bioline_hiv_syphilis_duo"}

GF_BOUND = (
    "The Global Fund file shows only orders it financed; another buyer (the United States programme, "
    "the government or a donation) may have ordered or delivered earlier."
)
FAR = 4.0
MIN_GROUP = 5
TB_ROLLOUT_PATIENTS = 10

MS_FIELDS = [
    "product_id", "iso3", "milestone_code", "date", "date_precision",
    "status", "source_id", "evidence", "confidence", "notes",
]
CAV_FIELDS = ["product_id", "iso3", "milestone_code", "caveat", "segments", "reason"]
MED_SRC_FIELDS = ["source_id", "publisher", "title", "url", "retrieved_on", "access_method", "archived_copy"]
MOD_SRC_FIELDS = MED_SRC_FIELDS + ["notes"]

# Files archived on 2026-12-31 for Wave 4 (logged idempotently into sources/manifest.csv)
NEW_MANIFEST_FILES = [
    ("sources/medicines/2026-12-31/who_pq_medicines.csv", "https://extranet.who.int/prequal/medicines/prequalified/finished-pharmaceutical-products/export?page&_format=csv", "text/csv; charset=UTF-8"),
    ("sources/medicines/2026-12-31/drugsfda.zip", "https://www.fda.gov/media/89850/download", "application/zip"),
    ("sources/medicines/2026-12-31/ema_medicines.xlsx", "https://www.ema.europa.eu/en/documents/report/medicines-output-medicines-report_en.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ("sources/diagnostics/2026-12-31/who_pq_ivd.csv", "https://extranet.who.int/prequal/vitro-diagnostics/prequalified/in-vitro-diagnostics/export?page&_format=csv", "text/csv; charset=UTF-8"),
    ("sources/registers/BRA/2026-12-31/anvisa_medicamentos.csv.gz", "https://dados.anvisa.gov.br/dados/DADOS_ABERTOS_MEDICAMENTOS.csv", "application/gzip"),
    ("sources/registers/BRA/2026-12-31/anvisa_produtos_saude.csv.gz", "https://dados.anvisa.gov.br/dados/TA_PRODUTO_SAUDE_SITE.csv", "application/gzip"),
    ("sources/web/2026-12-31/pmc11194164.xml", "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=11194164&retmode=xml", "application/xml"),
    ("sources/web/2026-12-31/pmc11583826.xml", "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=11583826&retmode=xml", "application/xml"),
    ("sources/web/2026-12-31/pmc12964639.xml", "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=12964639&retmode=xml", "application/xml"),
    ("sources/web/2026-12-31/who_pq_rh095_carbetocin.html", "https://extranet.who.int/prequal/medicines/rh095", "text/html"),
    ("sources/web/2026-12-31/who_pq_mr001_cefiderocol.html", "https://extranet.who.int/prequal/medicines/mr001", "text/html"),
    ("sources/web/2026-12-31/who_pq_tb299_linezolid.html", "https://extranet.who.int/prequal/medicines/tb299", "text/html"),
    ("sources/web/2026-12-31/who_pq_hp001_sofosbuvir.html", "https://extranet.who.int/prequal/medicines/hp001", "text/html"),
    ("sources/web/2026-12-31/who_semaglutide_2026.html", "https://extranet.who.int/prequal/medicines/bt-dm008", "text/html"),
]

# Source records (shared IDs keep identical archived_copy across slices)
WAVE4_SOURCES = [
    {
        "source_id": "med_who_pq_2026_12_31",
        "publisher": "WHO",
        "title": "Prequalified finished pharmaceutical products (CSV export, snapshot 2026-12-31)",
        "url": "https://extranet.who.int/prequal/medicines/prequalified/finished-pharmaceutical-products/export?page&_format=csv",
        "retrieved_on": "2026-12-31",
        "access_method": "Direct CSV download (strict TLS)",
        "archived_copy": "sources/medicines/2026-12-31/who_pq_medicines.csv",
        "notes": "Wave 4 WHO PQ snapshot covering TB299 (lzd), HP001 (sof), RH095 (carbetocin), MR001 (cefiderocol), and BT-DM008..014 (semaglutide).",
    },
    {
        "source_id": "med_fda_2026_12_31",
        "publisher": "US Food and Drug Administration",
        "title": "Drugs@FDA data files (snapshot 2026-12-31)",
        "url": "https://www.fda.gov/media/89850/download",
        "retrieved_on": "2026-12-31",
        "access_method": "Direct ZIP download (strict TLS)",
        "archived_copy": "sources/medicines/2026-12-31/drugsfda.zip",
        "notes": "Wave 4 FDA original approvals for Zyvox (NDA 021130), Sovaldi (NDA 204671), Fetroja (NDA 209445), and Ozempic (NDA 209637).",
    },
    {
        "source_id": "med_ema_2026_12_31",
        "publisher": "European Medicines Agency",
        "title": "Medicines data table (snapshot 2026-12-31)",
        "url": "https://www.ema.europa.eu/en/documents/report/medicines-output-medicines-report_en.xlsx",
        "retrieved_on": "2026-12-31",
        "access_method": "Direct XLSX download (strict TLS)",
        "archived_copy": "sources/medicines/2026-12-31/ema_medicines.xlsx",
        "notes": "Cross-check for EMA marketing authorisations (Sovaldi, Fetcroja, Ozempic; confirms zero standalone EMA TB authorisation for linezolid).",
    },
    {
        "source_id": "dx_who_pq_ivd_2026_12_31",
        "publisher": "WHO Prequalification of In Vitro Diagnostics",
        "title": "WHO List of Prequalified In Vitro Diagnostic Products (CSV export, snapshot 2026-12-31)",
        "url": "https://extranet.who.int/prequal/vitro-diagnostics/prequalified/in-vitro-diagnostics/export?page&_format=csv",
        "retrieved_on": "2026-12-31",
        "access_method": "Direct CSV download (strict TLS)",
        "archived_copy": "sources/diagnostics/2026-12-31/who_pq_ivd.csv",
        "notes": "Wave 4 WHO PQ IVD listing for Bioline HIV/Syphilis Duo (0179-012-00, prequalification year 2015).",
    },
    {
        "source_id": "bra_anvisa_meds_2026_12_31",
        "publisher": "ANVISA (Agência Nacional de Vigilância Sanitária, Brazil)",
        "title": "Dados Abertos — Medicamentos Registrados (snapshot 2026-12-31)",
        "url": "https://dados.anvisa.gov.br/dados/DADOS_ABERTOS_MEDICAMENTOS.csv",
        "retrieved_on": "2026-12-31",
        "access_method": "Direct CSV download (strict TLS, stored gzip-compressed)",
        "archived_copy": "sources/registers/BRA/2026-12-31/anvisa_medicamentos.csv.gz",
        "notes": "Brazil first-registration dates (DATA_FINALIZACAO_PROCESSO) for Wave 4 medicines and semaglutide (Ozempic, Biológico).",
    },
    {
        "source_id": "bra_anvisa_ivd_2026_12_31",
        "publisher": "ANVISA (Agência Nacional de Vigilância Sanitária, Brazil)",
        "title": "Dados Abertos — Produtos para Saúde / IVDs (snapshot 2026-12-31)",
        "url": "https://dados.anvisa.gov.br/dados/TA_PRODUTO_SAUDE_SITE.csv",
        "retrieved_on": "2026-12-31",
        "access_method": "Direct CSV download (strict TLS, stored gzip-compressed)",
        "archived_copy": "sources/registers/BRA/2026-12-31/anvisa_produtos_saude.csv.gz",
        "notes": "Brazil IVD registration for Bioline HIV/Syphilis Duo (10071770852, 2015-05-25).",
    },
    {
        "source_id": "pmc11194164_carbetocin_m1",
        "publisher": "The Lancet Global Health / PubMed Central (PMC11194164)",
        "title": "Maternal health medicine landscape noting Swissmedic MAGHP approval of heat-stable carbetocin (May 2020)",
        "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC11194164/",
        "retrieved_on": "2026-12-31",
        "access_method": "NCBI E-utilities full-text PMC XML (strict TLS)",
        "archived_copy": "sources/web/2026-12-31/pmc11194164.xml",
        "notes": "Documents May 2020 Swissmedic MAGHP approval of heat-stable carbetocin alongside April 2015 EU approval (Pabal, C-section).",
    },
    {
        "source_id": "pmc11583826_rushwan_carbetocin",
        "publisher": "International Journal of Maternal and Child Health and AIDS / PubMed Central (PMC11583826)",
        "title": "Rushwan S et al. (2024). Integrating Heat-Stable Carbetocin and Tranexamic Acid for Prevention and Management of Postpartum Hemorrhage in Sub-Saharan Africa: A Five-Country Pilot Implementation Study",
        "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC11583826/",
        "retrieved_on": "2026-12-31",
        "access_method": "NCBI E-utilities full-text PMC XML (strict TLS)",
        "archived_copy": "sources/web/2026-12-31/pmc11583826.xml",
        "notes": "Documents 2022 ministry-supported pilot implementation of heat-stable carbetocin in Burkina Faso, Ethiopia, Ghana, Sierra Leone, and Uganda.",
    },
    {
        "source_id": "pmc12964639_bioline_duo_pq",
        "publisher": "BMC Infectious Diseases / PubMed Central (PMC12964639)",
        "title": "Diagnostic performance evaluation of the Abbott Bioline HIV/Syphilis Duo rapid test (2026)",
        "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC12964639/",
        "retrieved_on": "2026-12-31",
        "access_method": "NCBI E-utilities full-text PMC XML (strict TLS)",
        "archived_copy": "sources/web/2026-12-31/pmc12964639.xml",
        "notes": "Documents November 2015 WHO prequalification of Bioline HIV/Syphilis Duo (0179-012-00).",
    },
    {
        "source_id": "bio_who_wla_crp_2026_12_29",
        "publisher": "WHO Regulation and Prequalification",
        "title": "WHO WLA-CRP Registered Products (snapshot 2026-12-29)",
        "url": "https://cdn.who.int/media/docs/default-source/medicines/regulatory-updates/fpi/wla-crp-registered-products.xlsx?sfvrsn=316083a7_8",
        "retrieved_on": "2026-12-29",
        "access_method": "Direct XLSX download (strict TLS)",
        "archived_copy": "sources/biologics/2026-12-29/who_wla_crp_registered.xlsx",
        "notes": "Lists tracked African countries with CARBETOCIN FERRING 100 mcg/mL (Swissmedic reference authority; Dec 2025 sheet omits registration dates).",
    },
    # Uganda's register as the vaccines cite it: the saved PDF. med_register_uga names our table made from it.
    {
        "source_id": "nda_uga_register_2024_04",
        "publisher": "National Drug Authority, Uganda",
        "title": "National Drug Register of Uganda, Human Medicines, April 2024 (PDF)",
        "url": "https://www.nda.or.ug/human-medicines/",
        "retrieved_on": "2026-12-10",
        "access_method": (
            "copy downloaded by the project owner in a browser; the file name's numeric prefix suggests a document-sharing site, "
            "so the NDA original is not confirmed. Agrees with the 2022-02 edition on the year for 2,632 of 2,696 shared numbers"
        ),
        "archived_copy": "sources/registers/UGA/2024-04/",
        "notes": "",
    },
    # Existing national register sources mirrored into biologics/reference/extra_sources.csv for semaglutide
    {
        "source_id": "med_register_zaf",
        "publisher": "South African Health Products Regulatory Authority (SAHPRA)",
        "title": "SAHPRA Registered Health Products portal (snapshot 2026-12-22)",
        "url": "https://medapps.sahpra.org.za:6006/",
        "retrieved_on": "2026-12-22",
        "access_method": "JSON API snapshot",
        "archived_copy": "sources/registers/ZAF/2026-12-22/",
        "notes": "SAHPRA first-registration dates (lapsed_dropped=false).",
    },
    {
        "source_id": "med_register_bwa",
        "publisher": "Botswana Medicines Regulatory Authority (BOMRA)",
        "title": "BOMRA BRIMS Human Medicines register (snapshot 2026-12-22)",
        "url": "https://brims.bomra.co.bw/#/public/human-medicines",
        "retrieved_on": "2026-12-22",
        "access_method": "JSON API snapshot",
        "archived_copy": "sources/registers/BWA/2026-12-22/",
        "notes": "BOMRA BRIMS human medicines register (lapsed_dropped=false; day kept when registration_date year agrees with BOT<YY>).",
    },
    {
        "source_id": "med_register_ken",
        "publisher": "Pharmacy and Poisons Board (Kenya)",
        "title": "PPB Retention / Registered Products register (snapshot 2026-12-19)",
        "url": "https://products.pharmacyboardkenya.org/ppb_admin/pages/public_view_retention_products.php",
        "retrieved_on": "2026-12-19",
        "access_method": "HTML snapshot",
        "archived_copy": "sources/registers/KEN/2026-12-19/registered_products_start00000.html",
        "notes": "PPB active-only register (floor_year=2022, lapsed_dropped=true -> upper_bound).",
    },
    {
        "source_id": "med_register_tza",
        "publisher": "Tanzania Medicines and Medical Devices Authority (TMDA)",
        "title": "TMDA Registered Human Medicines register (snapshot 2026-12-10)",
        "url": "https://imis2.tmda.go.tz/portal/#/public/registered-medicines",
        "retrieved_on": "2026-12-10",
        "access_method": "JSON API snapshot",
        "archived_copy": "sources/registers/TZA/2026-12-10/registered_medicines_skip00000.json",
        "notes": "TMDA active-only register (lapsed_dropped=true per DEC-2026-12-28-07; year from certificate number when issue date is renewal).",
    },
    {
        "source_id": "med_register_zwe",
        "publisher": "Medicines Control Authority of Zimbabwe (MCAZ)",
        "title": "MCAZ Online Register of Human Medicines (snapshot 2026-12-10)",
        "url": "https://onlineservices.mcaz.co.zw/onlineregister/",
        "retrieved_on": "2026-12-10",
        "access_method": "JSON snapshot",
        "archived_copy": "sources/registers/ZWE/2026-12-10/human_medicines.json",
        "notes": "MCAZ active-only register (lapsed_dropped=true per DEC-2026-12-28-07 -> upper_bound).",
    },
]

# Forensically verified national-register M3 findings across archived snapshots
# Tuple: (date, precision, source_id, evidence, confidence, upper_bound_reason_or_empty, notes)
# Note: No quotation marks around structured pipe-delimited register summaries so atlas check's
# quote checker only checks literal quoted passages.
MEX_NOTE = (
    "COFEPRIS annual issued-registration PDF (EXPEDIDOS 2001-2026; renewals/prórrogas live in separate files). "
    "Issue date derived from 5-year Vigencia (Art. 376 LGS) where vig_year - reg_year == 5."
)
MEX_STRENGTH = "The entry does not state everything the product definition needs (strength unstated)."

NATIONAL_REGISTER_MED_M3: dict[tuple[str, str], tuple[str, str, str, str, str, str, str]] = {
    # --- Linezolid 600 mg film-coated tablet (lzd) ---
    ("lzd", "ZAF"): (
        "2002-02-08", "day", "med_register_zaf",
        "SAHPRA 35/20.1.1/0310 | ZYVOXID 600 mg | EACH TABLET CONTAINS LINEZOLID 600,0 mg | Pfizer Laboratories (Pty) Ltd | Date Registered 2002/02/08 (Registered)",
        "high", "",
        "First linezolid 600 mg tablet registration in SAHPRA (lapsed_dropped=false). Precedes WHO PQ TB299 M1 (2016-07-11) because Zyvoxid was first registered for other bacterial infections (negative M1->M3 lag preserved per METHODOLOGY Axiom 6).",
    ),
    ("lzd", "UGA"): (
        "2004", "year", "nda_uga_register_2024_04",
        "Uganda NDA NDA/MAL/HDP/0510 | LIZOLID-600 | LINEZOLID 600MG | ORAL SOLID ORDINARY TABLETS | registration_date 2004 (1 July placeholder; year only)",
        "medium",
        "Uganda NDA register lists only licences in force (DEC-2026-12-28-07), so an earlier lapsed registration cannot be excluded.",
        "Earliest linezolid 600 mg tablet in Uganda NDA April 2024 register (1 July placeholder -> year precision; upper_bound per DEC-2026-12-28-07).",
    ),
    ("lzd", "BWA"): (
        "2012-09-17", "day", "med_register_bwa",
        "BOMRA BOT1202199A | ZYVOXID | LINEZOLID 600MG TABLETS | PFIZER LABORATORIES | registration_date 2012-09-17 (matches BOT12 prefix)",
        "high", "",
        "Earliest linezolid 600 mg tablet in BOMRA BRIMS (lapsed_dropped=false; registration_date agrees with BOT12 prefix). Precedes WHO PQ TB299 M1 (2016-07-11).",
    ),
    ("lzd", "ZWE"): (
        "2016-01-06", "day", "med_register_zwe",
        "MCAZ 2016/7.2.5/5149 | ZOLID | LINEZOLID 600 MG | TABLET; ORAL | HETERO LABS LTD | Date_Registered 2016-01-06",
        "high",
        "Zimbabwe MCAZ register lists only licences in force (DEC-2026-12-28-07), so an earlier lapsed registration cannot be excluded.",
        "Earliest linezolid 600 mg tablet in MCAZ (earlier than WHO CRP 2017-10-11; upper_bound per DEC-2026-12-28-07).",
    ),
    ("lzd", "TZA"): (
        "2021", "year", "med_register_tza",
        "TMDA TAN 21 HM 0048 | BACTOLID | Tablet, Film-coated 600 mg | Hetero Labs Limited Unit-V | year in certificate number; certificate_issue_date 2025-12-23",
        "medium",
        "Tanzania TMDA register lists only licences in force (DEC-2026-12-28-07), so an earlier lapsed registration cannot be excluded.",
        "First-registration year taken from TAN 21 HM 0048 (certificate_issue_date 2025-12-23 is a renewal, never written as M3); upper_bound per DEC-2026-12-28-07.",
    ),
    ("lzd", "KEN"): (
        "2025-10-21", "day", "med_register_ken",
        "Kenya PPB H2025/CTD12267/26049 | LINAZA 600 | Linezolid Coated Tablet | NATIONAL PHARMACY LTD | registered 2025 October 21",
        "medium",
        "Kenya PPB retention register starts in 2022 and lists only licences in force (floor_year=2022), so earlier registrations cannot be excluded.",
        "Earliest linezolid 600 mg tablet in PPB snapshot (IV infusion LINAZA INJECTION excluded; upper_bound due to 2022 floor).",
    ),
    ("lzd", "ETH"): (
        "2026-10-15", "day", "med_register_eth",
        "Ethiopia EFDA 12396/NMR/2024 | ZOLID | Linezolid - 600 mg - FILM COATED TABLET | registration_date 2026-10-15",
        "medium",
        "Ethiopia EFDA register starts in late 2021 and lists only licences in force (floor_year=2021), so earlier registrations cannot be excluded.",
        "Earliest NMR (new marketing registration) for linezolid 600 mg tablet in EFDA; 08836/VAR/2023 Lizomac 600 (variation) and IV Linestar excluded.",
    ),

    ("lzd", "MEX"): (
        "2014-12-15", "day", "med_register_mex",
        "REDULTRIN | Linezolid | tablet | 435M2014 | Vigencia 15-dic-2019 (5-yr term -> issued 2014-12-15) [Alop_ticos_2014.pdf p.7] | Ultra Laboratorios, S.A. de C.V.",
        "medium",
        "COFEPRIS's yearly lists begin in 2001 and already name linezolid that year (ZYVOXAM suspension, 152M2001), so a tablet of the original brand may have been registered before the lists begin.",
        f"Earliest linezolid tablet in the lists. {MEX_NOTE} {MEX_STRENGTH}",
    ),

    # --- Sofosbuvir 400 mg single-agent tablet (sof) ---
    ("sof", "MEX"): (
        "2015-12-16", "day", "med_register_mex",
        "SOVALDI | Sofosbuvir | tablet | 536M2015 | Vigencia 16-dic-2020 (5-yr term -> issued 2015-12-16) [Alop_ticos_2015.pdf p.9] | Gilead Sciences Ireland UC",
        "medium", "",
        f"{MEX_NOTE} {MEX_STRENGTH}",
    ),
    ("sof", "ZWE"): (
        "2017-03-22", "day", "med_register_zwe",
        "MCAZ 2017/7.13/5328 | MYHEP | SOFOSBUVIR 400MG | TABLET, COATED; ORAL | MYLAN LABORATORIES LTD | Date_Registered 2017-03-22",
        "high",
        "Zimbabwe MCAZ register lists only licences in force (DEC-2026-12-28-07), so an earlier lapsed registration cannot be excluded.",
        "Earliest single-agent sofosbuvir 400 mg tablet in MCAZ (earlier than WHO CRP 2018-12-17; MYHEP ALL and MYHEP DVIR FDCs excluded).",
    ),
    ("sof", "UGA"): (
        "2017", "year", "nda_uga_register_2024_04",
        "Uganda NDA NDA/MAL/HDP/8133 | MYHEP | SOFOSBUVIR 400MG | ORAL SOLID ORDINARY FILM- COATED TABLETS | MYLAN LABORATORIES LIMITED | registration_date 2017 (1 July placeholder; year only)",
        "medium",
        "Uganda NDA register lists only licences in force (DEC-2026-12-28-07), so an earlier lapsed registration cannot be excluded.",
        "Earliest single-agent sofosbuvir 400 mg tablet in Uganda NDA register (EPCLUSA and MYHEP DVIR FDCs excluded; 1 July placeholder -> year precision).",
    ),
    ("sof", "MLI"): (
        "2017", "year", "mli_dpm_nomenclature_2026_12_30",
        "Mali DPM Nomenclature_2024.csv | SSB 400 mg comprime, boite de 28 | Sofosbuvir | LABORATOIRE PHARMA 5 MAROC | visa 2017-000325 (valid 13/03/2027)",
        "medium",
        "Mali DPM Nomenclature_2024.csv has sparse years and a 2011 floor; earlier lapsed registrations may be absent (DEC-2026-12-28-07).",
        "Earliest single-agent sofosbuvir 400 mg tablet in Mali DPM Nomenclature_2024.csv (SOFO-VEL FDC excluded; visa year with upper_bound).",
    ),
    ("sof", "BWA"): (
        "2018-05-30", "day", "med_register_bwa",
        "BOMRA BOT1803381A | MYHEP | SOFOSBUVIR 400MG TABLET | MYLAN LABORATORIES LIMITED | registration_date 2018-05-30 (matches BOT18 prefix)",
        "high", "",
        "Earliest single-agent sofosbuvir 400 mg tablet in BOMRA BRIMS (lapsed_dropped=false; exact day matches BOT18 prefix and WHO CRP HP001; MYHEP ALL FDC excluded).",
    ),
    ("sof", "TZA"): (
        "2021", "year", "med_register_tza",
        "TMDA TAN 21 HM 0096 | Myhep | Tablets 400 mg | Mylan Laboratories Limited | year in certificate number; certificate_issue_date 2026-03-28",
        "medium",
        "Tanzania TMDA register lists only licences in force (DEC-2026-12-28-07), so an earlier lapsed registration cannot be excluded.",
        "First-registration year taken from TAN 21 HM 0096 (certificate_issue_date 2026-03-28 is a 5-year renewal; MyHep ALL and MyHep DVIR FDCs excluded).",
    ),
    ("sof", "RWA"): (
        "2023-05-12", "day", "med_register_rwa",
        "Rwanda FDA Rwanda FDA-HMP-MA-0228 | MYHEP 400 | Sofosbuvir, 400mg Film-coated tablets | MYLAN LABORATORIES LIMITED | registered 12/05/2023",
        "medium",
        "Rwanda FDA register starts in April 2021 (floor_year=2021), so earlier registrations before 2021 cannot be excluded.",
        "Earliest single-agent sofosbuvir 400 mg tablet in Rwanda FDA register (EPCLUSA, MYHEP ALL, and LISOF FDCs excluded).",
    ),

    # --- Heat-stable carbetocin 100 mcg/mL (carbetocin; WHO PQ RH095 / Carbetocin Ferring ONLY) ---
    ("carbetocin", "TZA"): (
        "2020", "year", "med_register_tza",
        "TMDA TAN 20 HM 0601 | carbetocin Ferring | Solution for Intramuscular Injection | Ferring Pharmaceuticals (China) Co., Limited | year in certificate number; certificate_issue_date 2025-11-18",
        "medium",
        "Tanzania TMDA register lists only licences in force (DEC-2026-12-28-07), so an earlier lapsed registration cannot be excluded.",
        "Heat-stable WHO PQ RH095 Carbetocin Ferring (Ferring China site); first-registration year taken from TAN 20 HM 0601 (2025-11-18 is 5-year renewal). TZ 20 H 0094 PABAL RTS excluded.",
    ),
    ("carbetocin", "UGA"): (
        "2021-10-05", "day", "nda_uga_register_2024_04",
        "Uganda NDA NDA/MAL/HDP/9769 | CARBETOCIN FERRING, 100 ug/ML | FERRING INTERNATIONAL CENTER SA | M/S STERIL-GENE LIFE SCIENCES (P) LTD India | registration_date 2021-10-05",
        "medium",
        "Uganda NDA register lists only licences in force (DEC-2026-12-28-07), so an earlier lapsed registration cannot be excluded.",
        "Heat-stable WHO PQ RH095 Carbetocin Ferring (Steril-Gene India site); NDA/MAL/HDP/7611 PABAL (2017) excluded. Date from the April 2024 edition; the February 2022 edition prints 11 October 2021 for the same number.",
    ),
    ("carbetocin", "SLE"): (
        "2021-05-20", "day", "sle_pbsl_regprods_2026_12_30",
        "301 Carbetocin Ferring Carbetocin 100mcg/ml Ferring Pharmaceuticals (China) Co., Ltd. No. 6 Hui Ling Lu (Ferring Road), National Health Technology Park, Zhongshan City, Guangdong Province, People’s Republic of FPC-21-05-FP-IN-S-A-021 20th May, 2021",
        "high",
        "Sierra Leone PBSL allopathics PDF covers 2021-2022 only (floor_year=2021); earlier registrations may have existed.",
        "Heat-stable WHO PQ RH095 Carbetocin Ferring (Ferring China site), PBSL allopathics PDF p.46 (floor_year=2021 -> upper_bound).",
    ),
    ("carbetocin", "KEN"): (
        "2022-11-09", "day", "med_register_ken",
        "Kenya PPB H2022/CTD8553/18655 | Carbetocin Ferring | Solution For Injection | China | FERRING INTERNATIONAL CENTER SA | registered 2022 November 09",
        "medium",
        "Kenya PPB retention register starts in 2022 and lists only licences in force (floor_year=2022), so earlier registrations cannot be excluded.",
        "Heat-stable WHO PQ RH095 Carbetocin Ferring (China site; upper_bound due to 2022 floor).",
    ),
    ("carbetocin", "RWA"): (
        "2022-12-21", "day", "med_register_rwa",
        "Rwanda FDA Rwanda FDA-HBP-MA-007 | CARBETOCIN FERRING | CARBETOCIN 100MICROGRAMS/ML | FERRING PHARMACEUTICALS (CHINA) Co., Ltd / FERRING INTERNATIONAL CENTER SA | registered 21/12/2022",
        "high",
        "Rwanda FDA register starts in April 2021 (floor_year=2021), so earlier registrations before 2021 cannot be excluded.",
        "Heat-stable WHO PQ RH095 Carbetocin Ferring (Ferring China site; upper_bound due to 2021 floor vs May 2020 global M1).",
    ),
    ("carbetocin", "MLI"): (
        "2024", "year", "mli_dpm_nomenclature_2026_12_30",
        "Mali DPM Nomenclature_2024.csv | CARBETOCIN FERRING 100 ug/mL, solution injectable | FERRING INTERNATIONAL CENTER S.A. Suisse | FERRING PHARMACEUTICALS (China) / STERIL-GENE LIFE SCIENCES India | visa 2024-0001302",
        "medium",
        "Mali DPM Nomenclature_2024.csv has sparse years and a 2011 floor; earlier lapsed registrations may be absent (DEC-2026-12-28-07).",
        "Heat-stable WHO PQ RH095 Carbetocin Ferring (Ferring China / Steril-Gene India sites); visa year with upper_bound.",
    ),
    ("carbetocin", "ZWE"): (
        "2026-07-13", "day", "med_register_zwe",
        "MCAZ 2026/21.1.2/7476 | CARBETOCIN FERRING | CARBETOCIN 100MCG/ML | SOLUTION; INJECTION | FERRING PHARMACEUTICALS | Date_Registered 2026-07-13",
        "high",
        "Zimbabwe MCAZ register lists only licences in force (DEC-2026-12-28-07), so an earlier lapsed registration cannot be excluded.",
        "Heat-stable WHO PQ RH095 Carbetocin Ferring in MCAZ (upper_bound per DEC-2026-12-28-07).",
    ),
    ("carbetocin", "BWA"): (
        "2026-08-06", "day", "med_register_bwa",
        "BOMRA BOT2600190 | CARBETOCIN FERRING | Carbetocin 100 micrograms/ml Solution for injection | FERRING INTERNATIONAL CENTER SA / FERRING PHARMACEUTICAL (CHINA) CO., LTD | registration_date 2026-08-06",
        "high", "",
        "Heat-stable WHO PQ RH095 Carbetocin Ferring (Ferring China site) in BOMRA BRIMS (lapsed_dropped=false; registration_date agrees with BOT26 prefix).",
    ),
}

# Forensically verified national-register M3 findings for semaglutide (diabetes SC injection ONLY; Wegovy & Rybelsus excluded)
NATIONAL_REGISTER_BIO_M3: dict[str, tuple[str, str, str, str, str, str, str]] = {
    "ZAF": (
        "2020-07-07", "day", "med_register_zaf",
        "SAHPRA 53/21.13/0497 | OZEMPIC | EACH 1,0 ml SOLUTION CONTAINS SEMAGLUTIDE 1,34 mg | Novo Nordisk (Pty) Ltd | Date Registered 2020/07/07 (Registered)",
        "high", "",
        "First type-2 diabetes injectable semaglutide (Ozempic) in SAHPRA (lapsed_dropped=false); oral Rybelsus (2024-09-03) and weight-loss Wegovy (2025-02-11) excluded.",
    ),
    "MEX": (
        "2019-07-03", "day", "mex_cofepris_register_2026_12_28",
        "OZEMPIC | Semaglutida | solution | 096M2019 | Vigencia 03-jul-2024 (5-yr term -> issued 2019-07-03) [Alop_ticos_2019.pdf p.3] | Novo Nordisk A/S",
        "high", "",
        f"First diabetes injectable semaglutide in the lists; oral Rybelsus (135M2021) and weight-loss Wegovy (006M2023, 283M2026) excluded. {MEX_NOTE}",
    ),
    "KEN": (
        "2024-03-04", "day", "med_register_ken",
        "Kenya PPB H2024/CTD10866/24476 | Reglutide Solution For Injection | Semaglutide Injection | Beximco Pharmaceuticals Limited | registered 2024 March 04",
        "medium",
        "Kenya PPB retention register starts in 2022 and lists only licences in force (floor_year=2022), so earlier registrations cannot be excluded.",
        "Earliest injectable diabetes semaglutide (Reglutide SC pen) in Kenya PPB snapshot (followed by Truglyx 0.25/0.5/1 mg in April-May 2026; upper_bound due to 2022 floor).",
    ),
    "TZA": (
        "2025", "year", "med_register_tza",
        "TMDA TAN 25 HM 0360 | Semalog 0.25 | Solution for injection 0.25 | Incepta Pharmaceuticals Ltd | number year 2025 (certificate_issue_date 2026-08-14)",
        "medium",
        "Tanzania TMDA register lists only licences in force (DEC-2026-12-28-07), so an earlier lapsed registration cannot be excluded.",
        "Earliest injectable diabetes semaglutide in TMDA (number year 2025; weight-loss 2.4 mg/3.2 mg ROLMODL excluded; upper_bound per DEC-2026-12-28-07).",
    ),
    "ZWE": (
        "2026-04-21", "day", "med_register_zwe",
        "MCAZ 2026/17.14/7398 | OZEMPIC | SEMAGLUTIDE 1.34mg/ml 0.25mg | SOLUTION; INJECTION | NOVO NORDISK A/S | Date_Registered 2026-04-21",
        "high",
        "Zimbabwe MCAZ register lists only licences in force (DEC-2026-12-28-07), so an earlier lapsed registration cannot be excluded.",
        "First diabetes injectable semaglutide (Ozempic; 7398-7401) in MCAZ; weight-loss Wegovy (2026-01-09) strictly excluded per DEC-2026-12-31-01.",
    ),
    "BWA": (
        "2026-11-06", "day", "med_register_bwa",
        "BOMRA BOT2600317 | OZEMPIC 0.25MG | Semaglutide 1.34 mg/ml Injection | NOVO NORDISK A/S | registration_date 2026-11-06 (Biotherapeutics)",
        "high", "",
        "First diabetes injectable semaglutide (Ozempic 0.25/0.5/1/2 mg, BOT2600315-318) in BOMRA BRIMS (lapsed_dropped=false); weight-loss Wegovy excluded.",
    ),
}

# Rollouts from sources that the older products already use
CURATED_MED_M6: dict[tuple[str, str], dict[str, str]] = {
    ("lzd", "ZMB"): {
        "date": "2024", "date_precision": "year", "source_id": "med_web_bmc_2026_zambia", "confidence": "medium",
        "evidence": "'In 2024, the country also initiated the rollout of the 6-month bedaquiline, pretomanid and linezolid regimen, with or without moxifloxacin (BPaL/BPaLM)'. WHO TB database, mdrxdr_bpalm_used by year: 2022:no 2023:no",
        "notes": "Year the national TB programme began rolling out the regimen that contains linezolid 600 mg, from a 2026 article by the national reference laboratory, as for pretomanid (m6_scope=national_programme). Marked upper_bound because linezolid was used in MDR-TB regimens prior to BPaLM.",
        "reason": "Derived from the rollout of the BPaL/BPaLM regimen; linezolid was used in individualized MDR-TB regimens prior to BPaLM.",
    },
    ("sof", "BRA"): {
        "date": "2015-06-23", "date_precision": "day", "source_id": "bra_conitec_2026_12_27", "confidence": "high",
        "evidence": "Brazil (CONITEC SUS) Row 1049: 2015 | Sofosbuvir | Nº 164 | Incorporar | Nº 29/2015 | 2015-06-23 | Hepatite viral C crônica",
        "notes": "Official Brazilian Ministry of Health / CONITEC SUS incorporation ordinance (Nº 29/2015, published 2015-06-23, for chronic hepatitis C; m6_scope=policy_adoption).",
        "reason": "",
    },
}
M6_NOT_FOUND_NOTES: dict[tuple[str, str], tuple[str, str]] = {
    ("carbetocin", "BRA"): (
        "bra_conitec_2026_12_27",
        "CONITEC decided against carbetocin for preventing postpartum haemorrhage (Nº 1053, Não incorporar, SECTICS/MS nº 87/2025, 2025-11-03), so the public system has not adopted it.",
    ),
    ("semaglutide", "BRA"): (
        "bra_conitec_2026_12_27",
        "CONITEC's only decision on semaglutide is about obesity without diabetes (Nº 1033, Não incorporar, SECTICS/MS nº 65/2025, 2025-09-16); none on diabetes was found.",
    ),
}

# Forensic exclusion notes for countries where non-qualifying register entries exist
EXCLUDED_REGISTER_NOTES: dict[tuple[str, str], tuple[str, str]] = {
    ("carbetocin", "BRA"): (
        "bra_anvisa_meds_2026_12_31",
        "ANVISA lists refrigerated originator DURATOCIN (128760012, 2003-12-24) plus later Ferring entries (128760024, 2021-08-09; 128760025, 2025-08-18) without a heat-stable label; excluded to avoid conflating formulations.",
    ),
    ("carbetocin", "ETH"): (
        "med_register_eth",
        "Ethiopia EFDA lists 09027/NMR/2021 PABAL (2022-05-31, caesarean-only Pabal formulation) and 10392/VAR/2026 Carbetocin Ferring (variation VAR, not an initial NMR); excluded from M3.",
    ),
    ("carbetocin", "NGA"): (
        "med_register_nga",
        "Nigeria NAFDAC lists B4-9085 Pabal Injection (caesarean-only Pabal formulation and 4-digit renewal-cycle number); excluded from M3.",
    ),
    ("carbetocin", "ZAF"): (
        "med_register_zaf",
        "South Africa SAHPRA lists 42/19/0383 PABAL (2013-06-20, caesarean-only Pabal formulation); no heat-stable Carbetocin Ferring entry found.",
    ),
    ("sof", "ETH"): (
        "med_register_eth",
        "Ethiopia EFDA lists 10365/REN/2026 MYHEP and 10037/REN/2026 NUCLEOBUVIR as renewals (REN, never written as M3) plus FDCs (EPCLUSA, MYHEP ALL, MYHEP DVIR); no qualifying initial NMR found.",
    ),
    ("sof", "NGA"): (
        "med_register_nga",
        "Nigeria NAFDAC lists B4-8329 MyHep Tablets under a 4-digit renewal-cycle number (never written as M3) plus FDCs; not listed in WHO CRP.",
    ),
    ("sof", "ZAF"): (
        "med_register_zaf",
        "South Africa SAHPRA lists only sofosbuvir fixed-dose combinations (HARVONI 2020-01-09, EPCLUSA 2020-01-09); no single-agent sofosbuvir 400 mg tablet found.",
    ),
    ("lzd", "MLI"): (
        "mli_dpm_nomenclature_2026_12_30",
        "Mali DPM Nomenclature_2024.csv lists only LINEZOLID DENK 2 mg/mL IV infusion (visa 2020--001231); no 600 mg film-coated tablet found.",
    ),
    ("bioline_hiv_syphilis_duo", "NGA"): (
        "dx_who_crp_ivd_2026_12_29",
        "Nigeria NAFDAC lists SD Bioline HIV/Syphilis Duo under 4-digit renewal-cycle number 03-3522 (approval_date 2022-05-27; 4-digit numbers are renewals, never written as M3); not in WHO PQ CRP IVD.",
    ),
}


# Registers saved as a whole and searched for every product of this wave, and the source each one is cited by.
# Uganda's is the April 2024 edition.
SEARCHED_REGISTERS = {
    "BRA": "bra_anvisa_meds_2026_12_31", "BWA": "med_register_bwa", "ETH": "med_register_eth", "KEN": "med_register_ken",
    "MEX": "med_register_mex", "NGA": "med_register_nga", "RWA": "med_register_rwa", "TZA": "med_register_tza",
    "UGA": "nda_uga_register_2024_04", "ZAF": "med_register_zaf", "ZWE": "med_register_zwe",
}
# These answer only to a search by name, and the saved answers are for the Atlas's older products.
NOT_SEARCHED_YET = {"BEN", "CMR", "MAR", "SEN"}
NO_WHO_CRP = "Not in WHO's collaborative-procedure list either."
UNDETERMINED = "May be unregistered, registered outside that procedure, or used under a waiver; not determined."
REGISTER_LIMITS = {
    "AGO": "Angola ARMED SPA API returns HTTP 401 Unauthorized without a bearer token (never bypassed).",
    "KHM": "Cambodia DDF publishes EML PDFs only and CamPORS did not resolve.",
    "LKA": "Sri Lanka NMRA MEDICINE VALID REGISTRATIONS 16.12.2026.xls shows current licence-cycle dates only (never written as M3).",
    "MLI": "Not listed in Mali DPM Nomenclature_2024.csv.",
    "NER": "Niger ANRP Nomenclature-2024.pdf (74.2 MB, 86 pp) is scanned image-only (0 text chars).",
    "NPL": "Nepal DDA portal (dams.dda.gov.np) requires login and www.dda.gov.np timed out.",
    "SLE": "Not listed in PBSL allopathics PDF (2021-2022 snapshot).",
    "THA": "Thai FDA pertento drug search returned HTTP 403 Forbidden (never bypassed).",
}
LIMIT_SOURCES = {"LKA": "lka_nmra_valid_reg_2026_12_29", "MLI": "mli_dpm_nomenclature_2026_12_30", "SLE": "sle_pbsl_regprods_2026_12_30"}
IN_LISTS_WITHOUT_FIRST_DATE = {
    ("lzd", "LKA"): "It lists 600 mg tablets of six makers.",
    ("semaglutide", "LKA"): "It lists semaglutide as tablets only.",
    ("carbetocin", "BFA"): "Burkina Faso's own list has 2 entries for Carbetocin Ferring (licence year 2023), which shows current licences only.",
    ("carbetocin", "MEX"): "COFEPRIS's yearly lists name carbetocin of other makers only (GETTING 078M2015, FACTOINA 273M2015, KALONICE 350M2016, BELTROXIL 371M2023), without a heat-stable label.",
}


def missing_m3(pid: str, iso: str, who_list: str) -> tuple[str, str]:
    """Source and note for a registration that was not found: what was searched in this country, and what was not."""
    extra = IN_LISTS_WITHOUT_FIRST_DATE.get((pid, iso), "")
    if iso in REGISTER_LIMITS:
        parts = [REGISTER_LIMITS[iso], extra, NO_WHO_CRP]
        return LIMIT_SOURCES.get(iso, who_list), " ".join(p for p in parts if p)
    if iso in SEARCHED_REGISTERS:
        where = ("Not in the April 2024 edition of Uganda's register; later registrations cannot be seen."
                 if iso == "UGA" else "No dated entry in the saved national register.")
        source = SEARCHED_REGISTERS[iso]
    elif iso in NOT_SEARCHED_YET:
        where, source = "The national register answers only to searches by name, and it has not been searched for this product yet.", who_list
    else:
        where, source = "No national register could be read for this country.", who_list
    if iso == "BFA" and not extra:
        extra = "Not in Burkina Faso's own product list either."
    return source, " ".join(p for p in (where, NO_WHO_CRP, extra, UNDETERMINED) if p)


def read_csv(path: pathlib.Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: pathlib.Path, fields: list[str], rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def update_manifest() -> int:
    rows = read_csv(MANIFEST)
    fields = ["path", "url", "retrieved_at_utc", "http_status", "bytes", "sha256", "content_type"]
    by_path = {r["path"]: r for r in rows}
    added = 0
    for rel, url, ctype in NEW_MANIFEST_FILES:
        full = REPO / rel
        if not full.is_file():
            raise FileNotFoundError(f"Missing required Wave 4 archived file: {full}")
        digest = sha256_file(full)
        size = str(full.stat().st_size)
        if rel not in by_path:
            rows.append({
                "path": rel,
                "url": url,
                "retrieved_at_utc": "2026-12-31T00:00:00Z",
                "http_status": "200",
                "bytes": size,
                "sha256": digest,
                "content_type": ctype,
            })
            by_path[rel] = rows[-1]
            added += 1
    write_csv(MANIFEST, fields, rows)
    return added


def xml_plain(path: pathlib.Path) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw)))


def parse_gf_date(raw: str) -> str:
    s = (raw or "").strip().split()[0]
    if not s:
        return ""
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return ""


def parse_num(raw: str) -> float | None:
    s = (raw or "").strip().replace(",", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_crp_date(raw: object) -> str:
    if isinstance(raw, (dt.datetime, dt.date)):
        return raw.strftime("%Y-%m-%d")
    s = str(raw or "").strip()
    if not s or "blank" in s.lower():
        return ""
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", s)
    if not m:
        return s[:10] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s[:10]) else ""
    a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if a > 12:
        day, month = a, b
    elif b > 12:
        month, day = a, b
    else:
        day, month = a, b
    return f"{y:04d}-{month:02d}-{day:02d}"


def extract_fda_orig(appl_no: str, product_filter) -> tuple[str, str]:
    with zipfile.ZipFile(SOURCES / "medicines" / "2026-12-31" / "drugsfda.zip") as z:
        subs = collections.defaultdict(list)
        with z.open("Submissions.txt") as f:
            for s in csv.DictReader(io.TextIOWrapper(f, encoding="latin-1"), delimiter="\t"):
                if s["ApplNo"] == appl_no and s["SubmissionType"] == "ORIG" and s["SubmissionStatus"] in ("AP", "TA"):
                    subs[s["ApplNo"]].append((s["SubmissionStatusDate"][:10], s["SubmissionStatus"]))
        with z.open("Products.txt") as f:
            for p in csv.DictReader(io.TextIOWrapper(f, encoding="latin-1"), delimiter="\t"):
                if p["ApplNo"] == appl_no and product_filter(p) and subs[appl_no]:
                    d, st = sorted(subs[appl_no])[0]
                    ev = f"FDA ORIG {st} {d}: ApplNo {appl_no} {p['DrugName']} ({p['ActiveIngredient']} {p['Form']} {p['Strength']})"
                    return d, ev
    raise RuntimeError(f"FDA ApplNo {appl_no} not found")


def extract_who_pq(ref_no: str) -> tuple[str, str]:
    with (SOURCES / "medicines" / "2026-12-31" / "who_pq_medicines.csv").open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["WHO Reference Number"].strip() == ref_no:
                raw_d = re.sub(r"\s+", " ", (r["Date of Prequalification"] or "").strip())
                iso = dt.datetime.strptime(raw_d, "%d %b, %Y").strftime("%Y-%m-%d")
                ev = f"WHO PQ {iso}: {ref_no} {r['INN, Dosage Form and Strength']} ({r['Applicant']}; {r['Basis of Listing']})"
                return iso, ev
    raise RuntimeError(f"WHO PQ {ref_no} not found")


def extract_who_crp_med(countries: list[dict]) -> dict[tuple[str, str], dict[str, str]]:
    who_to_iso = {c["who_name"]: c["iso3"] for c in countries}
    who_to_iso.update({
        "United Republic of Tanzania": "TZA",
        "Tanzania": "TZA",
        "Côte d'Ivoire": "CIV",
        "Cote d'Ivoire": "CIV",
        "Democratic Republic of the Congo": "COD",
        "DR Congo": "COD",
        "Viet Nam": "VNM",
        "Vietnam": "VNM",
    })
    wb = openpyxl.load_workbook(SOURCES / "medicines" / "2026-12-29" / "who_crp_registered_products.xlsx", read_only=True, data_only=True)
    cands: dict[tuple[str, str], list[tuple[str, str]]] = collections.defaultdict(list)
    for sn in wb.sheetnames:
        ws = wb[sn]
        for row in ws.iter_rows(values_only=True):
            if not row or len(row) < 8:
                continue
            if sn.startswith("Registrations as at"):
                pq_no, _, prod, holder, ctry, _, reg_dt, reg_no = row[:8]
            else:
                if len(row) < 9:
                    continue
                _, pq_no, prod, _, holder, ctry, _, reg_dt, reg_no = row[:9]
            pl = str(prod or "").lower()
            pid = None
            if "linezolid" in pl and "600" in pl and "tablet" in pl and "dispers" not in pl:
                pid = "lzd"
            elif "sofosbuvir" in pl and not any(x in pl for x in ("velpatasvir", "daclatasvir", "ledipasvir")) and "400" in pl:
                pid = "sof"
            if not pid:
                continue
            iso = who_to_iso.get(str(ctry or "").strip(), "")
            if not iso:
                continue
            d_iso = parse_crp_date(reg_dt)
            if not d_iso:
                continue
            ev = f"WHO CRP {pq_no} | {prod} | {ctry} | {d_iso} | {reg_no}"
            cands[(pid, iso)].append((d_iso, ev))
    wb.close()
    out: dict[tuple[str, str], dict[str, str]] = {}
    for key, items in cands.items():
        items.sort(key=lambda x: x[0])
        d_iso, ev = items[0]
        out[key] = {"date": d_iso, "evidence": ev}
    return out


def extract_wla_crp_carbetocin(countries: list[dict]) -> set[str]:
    who_to_iso = {c["who_name"]: c["iso3"] for c in countries}
    who_to_iso.update({"Côte d'Ivoire": "CIV", "Cote d'Ivoire": "CIV"})
    wb = openpyxl.load_workbook(SOURCES / "biologics" / "2026-12-29" / "who_wla_crp_registered.xlsx", read_only=True, data_only=True)
    isos: set[str] = set()
    ws = wb[wb.sheetnames[0]]
    for row in ws.iter_rows(values_only=True):
        if row and len(row) >= 5 and "carbetocin" in str(row[2] or "").lower():
            iso = who_to_iso.get(str(row[4] or "").strip(), "")
            if iso:
                isos.add(iso)
    wb.close()
    return isos


def extract_anvisa_meds() -> dict[str, tuple[str, str]]:
    cands: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    with gzip.open(SOURCES / "registers" / "BRA" / "2026-12-31" / "anvisa_medicamentos.csv.gz", "rt", encoding="latin-1", errors="replace") as f:
        for r in csv.DictReader(f, delimiter=";"):
            prin = (r.get("PRINCIPIO_ATIVO") or "").strip().lower()
            nome = (r.get("NOME_PRODUTO") or "").strip()
            nl = nome.lower()
            reg = (r.get("NUMERO_REGISTRO_PRODUTO") or "").strip()
            raw_d = (r.get("DATA_FINALIZACAO_PROCESSO") or "").strip()
            m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", raw_d)
            if not m:
                continue
            d_iso = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
            pid = None
            if prin == "linezolida":
                pid = "lzd"
            elif prin == "sofosbuvir":
                pid = "sof"
            elif prin == "cefiderocol" or "cefiderocol" in prin:
                pid = "cefiderocol"
            elif prin == "semaglutida" and nl == "ozempic":
                # Strictly diabetes SC injection only (exclude oral Rybelsus and weight-loss Wegovy)
                pid = "semaglutide"
            if pid:
                ev = f"ANVISA {reg} {nome} ({prin}) | {r.get('CATEGORIA_REGULATORIA','')} | DATA_FINALIZACAO_PROCESSO {raw_d}"
                cands[pid].append((d_iso, ev))
    out: dict[str, tuple[str, str]] = {}
    for pid, items in cands.items():
        items.sort(key=lambda x: x[0])
        out[pid] = items[0]
    return out


def extract_anvisa_ivd_duo() -> tuple[str, str]:
    hits = []
    with gzip.open(SOURCES / "registers" / "BRA" / "2026-12-31" / "anvisa_produtos_saude.csv.gz", "rt", encoding="latin-1", errors="replace") as f:
        for r in csv.DictReader(f, delimiter=";"):
            nome = (r.get("NOME_COMERCIAL") or "").strip()
            if "bioline" in nome.lower() and "syphilis" in nome.lower():
                raw_d = (r.get("DT_PUB_REGISTRO_CADASTRO") or "").strip()
                m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", raw_d)
                if m:
                    d_iso = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
                    ev = f"ANVISA IVD {r.get('NUMERO_REGISTRO_CADASTRO')} {nome} | {r.get('NOME_TECNICO')} | DT_PUB_REGISTRO_CADASTRO {raw_d}"
                    hits.append((d_iso, ev))
    hits.sort()
    return hits[0]


def extract_gf_pqr(countries: list[dict], med_floors: dict[str, str]):
    gf_to_iso = {c["global_fund_name"]: c["iso3"] for c in countries}
    tx_map: dict[str, dict | None] = {}
    with gzip.open(SOURCES / "medicines" / "2026-12-29" / "gf_pqr_transactions.csv.gz", "rt", encoding="utf-8-sig", errors="replace", newline="") as f:
        for r in csv.DictReader(f):
            pk = r.get("Primary Key") or ""
            if pk not in tx_map:
                prod = (r.get("Product") or "").strip()
                desc = (r.get("Description ") or "").strip()
                dl = desc.lower()
                pid = None
                mod = None
                if prod == "Linezolid" and "600" in dl and "tab" in dl:
                    pid, mod = "lzd", "medicine"
                elif prod == "Sofosbuvir" and "400" in dl and "tab" in dl:
                    pid, mod = "sof", "medicine"
                elif "bioline" in dl and "syphilis" in dl and "duo" in dl:
                    pid, mod = "bioline_hiv_syphilis_duo", "diagnostic"
                if not pid:
                    tx_map[pk] = None
                    continue
                strength, _, form = desc.partition("|")
                form_clean = re.sub(r"\s+", " ", form).strip(" .").lower()
                form_clean = {"tab": "tablet", "dispers tab": "dispersible tablet"}.get(form_clean, form_clean)
                pres = f"{strength.strip()} | {form_clean}" if mod == "medicine" else "Bioline HIV/Syphilis Duo rapid test"
                del_d = parse_gf_date(r.get("Actual Delivery Date", ""))
                tx_map[pk] = {
                    "product_id": pid,
                    "modality": mod,
                    "country": (r.get("Country/Teritorry") or "").strip(),
                    "iso3": gf_to_iso.get((r.get("Country/Teritorry") or "").strip(), ""),
                    "transaction": pk,
                    "desc": desc,
                    "presentation": pres,
                    "pack": (r.get("Product Pack") or "").strip(),
                    "units_per_pack": (r.get("Nb of Suom in Pack") or "").strip(),
                    "manufacturer": (r.get("Manufacturer  ") or "").strip(),
                    "supplier": (r.get("Supplier/Agent/Manufacturer/Intermediatry  ") or "").strip(),
                    "grant": (r.get("Grant Name") or "").strip(),
                    "po_date": parse_gf_date(r.get("Purchase Order Date", "")),
                    "del_date": del_d,
                    "actual_delivery_date": del_d,
                    "po_no": (r.get("Purchase Order Number") or "").strip(),
                    "freight": (r.get("Freight Cost ") or "").strip(),
                    "invoice_currency": (r.get("Invoice Currency Name") or "").strip(),
                    "status": (r.get("Status") or "").strip(),
                    "measures": {},
                }
            rec = tx_map[pk]
            if rec is not None:
                rec["measures"][(r.get("Measure Names") or "").strip()] = (r.get("Measure Values") or "").strip()

    med_txs, dx_txs = [], []
    for rec in tx_map.values():
        if rec is None:
            continue
        m = rec.pop("measures")
        packs = parse_num(m.get("Pack quantity", ""))
        pack_usd = parse_num(m.get("Product pack (USD)", ""))
        total_usd = parse_num(m.get("Total Product Cost (USD)", ""))
        per_pack = parse_num(rec["units_per_pack"])
        usable = bool(packs and pack_usd and per_pack and packs > 0 and pack_usd > 0 and per_pack > 0)
        unit = "tablet" if rec["modality"] == "medicine" else "test"
        rec["unit"] = unit
        rec["packs"] = m.get("Pack quantity", "").replace(",", "")
        rec["pack_price_usd"] = m.get("Product pack (USD)", "").replace(",", "")
        rec["total_cost_usd"] = m.get("Total Product Cost (USD)", "").replace(",", "")
        rec["unit_price_usd"] = round(pack_usd / per_pack, 5) if usable else ""
        rec["units"] = int(round(packs * per_pack)) if usable else ""
        rec["flag"] = "" if usable else "no_price"
        if usable and total_usd and abs(packs * pack_usd - total_usd) > max(1.0, 0.02 * total_usd):
            rec["flag"] = "total_does_not_match"
        # METHODOLOGY 5.1 & scripts/build_med_prices.py: flag deliveries before min(M1, M2)
        floor = med_floors.get(rec["product_id"], "")
        if rec["del_date"] and floor and rec["del_date"] < floor and not rec["flag"]:
            rec["flag"] = "before_first_approval"
        (med_txs if rec["modality"] == "medicine" else dx_txs).append(rec)

    # Outlier rule DEC-2026-12-22-02: >4x or <0.25x worldwide yearly median (groups n >= 5)
    for txs in (med_txs, dx_txs):
        by_grp = collections.defaultdict(list)
        for t in txs:
            if not t["flag"] and t["del_date"]:
                by_grp[(t["product_id"], t["presentation"], t["del_date"][:4])].append(t)
        for grp in by_grp.values():
            if len(grp) >= MIN_GROUP:
                med_val = statistics.median(t["unit_price_usd"] for t in grp)
                for t in grp:
                    if t["unit_price_usd"] > FAR * med_val or t["unit_price_usd"] < med_val / FAR:
                        t["flag"] = "far_from_typical"
    return med_txs, dx_txs


def extract_tb_bpalm(countries: list[dict]) -> dict[str, dict[str, str]]:
    """Read WHO TB mdrxdr_bpalm_used / mdrxdr_bpalm_tx identically to scripts/extract_wave3b.py (PR #16)."""
    isos = {c["iso3"] for c in countries}
    by_iso: dict[str, list[tuple[int, str, str]]] = collections.defaultdict(list)
    with (SOURCES / "medicines" / "2026-12-29" / "who_tb_notifications.csv").open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            iso = r["iso3"]
            if iso not in isos:
                continue
            tx = (r.get("mdrxdr_bpalm_tx") or "").strip()
            used = (r.get("mdrxdr_bpalm_used") or "").strip()
            if used or tx:
                by_iso[iso].append((int(r["year"]), used, tx))
    out: dict[str, dict[str, str]] = {}
    for iso, rows in by_iso.items():
        rows.sort()
        ev = "WHO TB mdrxdr_bpalm_used: " + " ".join(
            f"{y}:{'yes' if u == '1' else 'no' if u == '0' else 'unknown'}" + (f" ({tx} started)" if tx else "")
            for y, u, tx in rows
        )
        counts = {y: int(tx) for y, u, tx in rows if tx.isdigit() and int(tx) > 0}
        enough = [y for y in sorted(counts) if counts[y] >= TB_ROLLOUT_PATIENTS]
        started = [y for y, u, tx in rows if (tx.isdigit() and int(tx) > 0) or (u == "1" and tx != "0")]
        if enough:
            first = enough[0]
            reasons = [
                f"Derived from first year with >={TB_ROLLOUT_PATIENTS} BPaLM starts (DEC-2026-12-28-08); "
                f"linezolid was used in individualized MDR-TB regimens prior to BPaLM."
            ]
            if any(u == "1" and not tx for y, u, tx in rows if y < first):
                reasons.append("An earlier year has yes without a patient count.")
            below = {y: ("no" if u == "0" else f"{tx} patients") for y, u, tx in rows if y < first and (u == "0" or (tx.isdigit() and int(tx) < TB_ROLLOUT_PATIENTS))}
            last = max(below, default=0)
            if last < first - 1:
                gap = f"{last + 1}" if last + 2 == first else f"{last + 1} to {first - 1}"
                reasons.append(
                    f"No answer for {gap}: the last {below[last]} is for {last}."
                    if below else f"{first} is the first year with an answer to WHO's question."
                )
            out[iso] = {
                "status": "found",
                "date": str(first),
                "evidence": ev,
                "notes": (
                    f"First year national TB programme reported >={TB_ROLLOUT_PATIENTS} patients started on BPaLM "
                    f"(containing linezolid 600 mg; {counts[first]} started in {first}; m6_scope=national_programme). "
                    f"Marked upper_bound because linezolid was used in MDR-TB regimens prior to BPaLM."
                ),
                "reason": " ".join(reasons),
            }
        elif started:
            first = started[0]
            reasons = [
                "Derived from WHO TB BPaLM reporting (DEC-2026-12-28-02/08); "
                "linezolid was used in individualized MDR-TB regimens prior to BPaLM."
            ]
            none_yet = {y: "no" if u == "0" else "answer of 0 patients" for y, u, tx in rows if y < first and (u == "0" or tx == "0")}
            last = max(none_yet, default=0)
            if last < first - 1:
                gap = f"{last + 1}" if last + 2 == first else f"{last + 1} to {first - 1}"
                reasons.append(
                    f"No answer for {gap}: the last {none_yet[last]} is for {last}, so the first patients could have been started as early as {last + 1}."
                    if none_yet else f"{first} is the first year with an answer to WHO's question, so patients could have been started earlier."
                )
            out[iso] = {
                "status": "found",
                "date": str(first),
                "evidence": ev,
                "notes": (
                    f"Early BPaLM start (< {TB_ROLLOUT_PATIENTS} patients in every reported year; m6_scope=ministry_pilot per DEC-2026-12-28-08). "
                    f"Marked upper_bound because linezolid was used in MDR-TB regimens prior to BPaLM."
                    if counts else
                    "First year in which the national TB programme told WHO that patients had been started on BPaLM (containing linezolid 600 mg). "
                    "WHO's file gives no number of patients, so it counts as an early start under the programme, not a national rollout (DEC-2026-12-28-08). "
                    "Marked upper_bound because linezolid was used in MDR-TB regimens prior to BPaLM."
                ),
                "reason": " ".join(reasons),
            }
        else:
            out[iso] = {
                "status": "not_found",
                "date": "",
                "evidence": ev,
                "notes": "No reported year with >=1 patient started on BPaLM in WHO TB notifications (DEC-2026-12-28-02/08).",
                "reason": "",
            }
    return out


def merge_slice_extras(slice_dir_ref: pathlib.Path, drop_pids: set[str], new_ms: list[dict], new_cav: list[dict], src_fields: list[str], src_ids: set[str]) -> None:
    ms_p = slice_dir_ref / "extra_milestones.csv"
    old_ms = [r for r in read_csv(ms_p) if r["product_id"] not in drop_pids]
    write_csv(ms_p, MS_FIELDS, old_ms + new_ms)

    cav_p = slice_dir_ref / "extra_caveats.csv"
    old_cav = [r for r in read_csv(cav_p) if r["product_id"] not in drop_pids]
    write_csv(cav_p, CAV_FIELDS, old_cav + new_cav)

    src_p = slice_dir_ref / "extra_sources.csv"
    old_src = read_csv(src_p)
    known = {r["source_id"] for r in old_src}
    add_src = [{f: s.get(f, "") for f in src_fields} for s in WAVE4_SOURCES if s["source_id"] in src_ids and s["source_id"] not in known]
    if add_src:
        write_csv(src_p, src_fields, old_src + add_src)


def merge_med_prices(med_txs: list[dict], countries: list[dict], ms_lookup: dict[tuple[str, str, str], dict]) -> None:
    # 1. transactions.csv (tracked countries only)
    tx_fields = [
        "product_id", "iso3", "transaction", "presentation", "pack", "units_per_pack", "unit",
        "packs", "pack_price_usd", "unit_price_usd", "total_cost_usd", "units",
        "purchase_order_date", "actual_delivery_date", "manufacturer", "supplier",
        "grant", "freight", "invoice_currency", "status", "flag",
    ]
    old_tx = [r for r in read_csv(MED_PRICES / "transactions.csv") if r["product_id"] not in WAVE4_MED]
    new_tx = []
    for t in med_txs:
        if t["iso3"] and t["del_date"]:
            new_tx.append({
                "product_id": t["product_id"], "iso3": t["iso3"], "transaction": t["transaction"],
                "presentation": t["presentation"], "pack": t["pack"], "units_per_pack": t["units_per_pack"],
                "unit": t["unit"], "packs": t["packs"], "pack_price_usd": t["pack_price_usd"],
                "unit_price_usd": t["unit_price_usd"], "total_cost_usd": t["total_cost_usd"],
                "units": t["units"], "purchase_order_date": t["po_date"], "actual_delivery_date": t["del_date"],
                "manufacturer": t["manufacturer"], "supplier": t["supplier"], "grant": t["grant"],
                "freight": t["freight"], "invoice_currency": t["invoice_currency"], "status": t["status"],
                "flag": t["flag"],
            })
    write_csv(MED_PRICES / "transactions.csv", tx_fields, old_tx + new_tx)

    # 2. reference_by_year.csv (worldwide; excludes flagged including before_first_approval)
    ref_fields = [
        "product_id", "presentation", "year", "unit", "countries", "transactions", "flagged",
        "units", "median_unit_price_usd", "lowest_unit_price_usd", "highest_unit_price_usd",
        "volume_weighted_unit_price_usd",
    ]
    old_ref = [r for r in read_csv(MED_PRICES / "reference_by_year.csv") if r["product_id"] not in WAVE4_MED]
    by_ppy = collections.defaultdict(list)
    for t in med_txs:
        if t["del_date"]:
            by_ppy[(t["product_id"], t["presentation"], t["del_date"][:4])].append(t)
    new_ref = []
    world_meds = {}
    for (pid, pres, yr), grp in sorted(by_ppy.items()):
        good = [t for t in grp if not t["flag"]]
        tot_u = sum(t["units"] for t in good) if good else 0
        med_p = round(statistics.median(t["unit_price_usd"] for t in good), 5) if good else ""
        if med_p != "":
            world_meds[(pid, pres, yr)] = med_p
        new_ref.append({
            "product_id": pid, "presentation": pres, "year": yr, "unit": grp[0]["unit"],
            "countries": len({t["country"] for t in good}), "transactions": len(grp),
            "flagged": len(grp) - len(good), "units": tot_u or "",
            "median_unit_price_usd": med_p,
            "lowest_unit_price_usd": min(t["unit_price_usd"] for t in good) if good else "",
            "highest_unit_price_usd": max(t["unit_price_usd"] for t in good) if good else "",
            "volume_weighted_unit_price_usd": round(sum(t["unit_price_usd"] * t["units"] for t in good) / tot_u, 5) if tot_u else "",
        })
    write_csv(MED_PRICES / "reference_by_year.csv", ref_fields, old_ref + new_ref)

    # 3. by_year.csv (tracked countries)
    by_fields = [
        "product_id", "iso3", "presentation", "year", "unit", "transactions", "flagged",
        "units", "median_unit_price_usd", "lowest_unit_price_usd", "highest_unit_price_usd",
        "volume_weighted_unit_price_usd", "worldwide_median_unit_price_usd", "ratio_to_worldwide_median",
    ]
    old_by = [r for r in read_csv(MED_PRICES / "by_year.csv") if r["product_id"] not in WAVE4_MED]
    by_cpy = collections.defaultdict(list)
    for t in med_txs:
        if t["iso3"] and t["del_date"]:
            by_cpy[(t["product_id"], t["iso3"], t["presentation"], t["del_date"][:4])].append(t)
    new_by = []
    for (pid, iso, pres, yr), grp in sorted(by_cpy.items()):
        good = [t for t in grp if not t["flag"]]
        tot_u = sum(t["units"] for t in good) if good else 0
        med_p = round(statistics.median(t["unit_price_usd"] for t in good), 5) if good else ""
        wmed = world_meds.get((pid, pres, yr), "")
        ratio = round(float(med_p) / float(wmed), 2) if med_p != "" and wmed not in ("", 0) else ""
        new_by.append({
            "product_id": pid, "iso3": iso, "presentation": pres, "year": yr, "unit": grp[0]["unit"],
            "transactions": len(grp), "flagged": len(grp) - len(good), "units": tot_u or "",
            "median_unit_price_usd": med_p,
            "lowest_unit_price_usd": min(t["unit_price_usd"] for t in good) if good else "",
            "highest_unit_price_usd": max(t["unit_price_usd"] for t in good) if good else "",
            "volume_weighted_unit_price_usd": round(sum(t["unit_price_usd"] * t["units"] for t in good) / tot_u, 5) if tot_u else "",
            "worldwide_median_unit_price_usd": wmed, "ratio_to_worldwide_median": ratio,
        })
    write_csv(MED_PRICES / "by_year.csv", by_fields, old_by + new_by)

    # 4. lag_prices.csv using scripts/build_med_prices.py price_line (uniform rule across all countries)
    lp_path = MED_ANALYSIS / "lag_prices.csv"
    old_lp = read_csv(lp_path)
    lp_fields = list(old_lp[0])
    old_lp = [r for r in old_lp if r["product_id"] not in WAVE4_MED]
    per_person = {r["product_id"]: r for r in read_csv(MED_REF / "price_units.csv")}
    new_lp = []
    for pid in ("lzd", "sof", "carbetocin", "cefiderocol"):
        priced = [t for t in med_txs if t["product_id"] == pid and t["del_date"] and t["flag"] != "before_first_approval"]
        for c in countries:
            iso = c["iso3"]
            line = price_line(pid, iso, [t for t in priced if t["iso3"] == iso], world_meds, per_person)
            row = {f: "" for f in lp_fields}
            row.update(line)
            row["first_delivery_in_dataset"] = ms_lookup.get((pid, iso, "M5"), {}).get("date", "")
            new_lp.append(row)
    write_csv(lp_path, lp_fields, old_lp + new_lp)


def merge_dx_prices(dx_txs: list[dict]) -> None:
    ref_fields = [
        "product_id", "year", "presentation", "unit", "lowest_unit_price_usd",
        "median_unit_price_usd", "highest_unit_price_usd", "volume_weighted_unit_price_usd",
        "transactions", "flagged", "countries",
    ]
    old_ref = [r for r in read_csv(DX_PRICES / "reference_by_year.csv") if r["product_id"] not in WAVE4_DX]
    by_py = collections.defaultdict(list)
    for t in dx_txs:
        if t["del_date"]:
            by_py[(t["product_id"], t["del_date"][:4])].append(t)
    new_ref = []
    world_meds = {}
    for (pid, yr), grp in sorted(by_py.items()):
        good = [t for t in grp if not t["flag"]]
        if not good:
            continue
        tot_u = sum(t["units"] for t in good)
        med_p = statistics.median(t["unit_price_usd"] for t in good)
        world_meds[(pid, yr)] = med_p
        new_ref.append({
            "product_id": pid, "year": yr, "presentation": grp[0]["presentation"], "unit": "test",
            "lowest_unit_price_usd": f"{min(t['unit_price_usd'] for t in good):.4f}",
            "median_unit_price_usd": f"{med_p:.4f}",
            "highest_unit_price_usd": f"{max(t['unit_price_usd'] for t in good):.4f}",
            "volume_weighted_unit_price_usd": f"{sum(t['unit_price_usd'] * t['units'] for t in good) / tot_u:.4f}",
            "transactions": len(good), "flagged": len(grp) - len(good),
            "countries": len({t["country"] for t in good}),
        })
    write_csv(DX_PRICES / "reference_by_year.csv", ref_fields, old_ref + new_ref)

    by_fields = [
        "product_id", "iso3", "year", "presentation", "unit", "lowest_unit_price_usd",
        "median_unit_price_usd", "highest_unit_price_usd", "volume_weighted_unit_price_usd",
        "transactions", "flagged", "ratio_to_worldwide_median",
    ]
    old_by = [r for r in read_csv(DX_PRICES / "by_year.csv") if r["product_id"] not in WAVE4_DX]
    by_cpy = collections.defaultdict(list)
    for t in dx_txs:
        if t["iso3"] and t["del_date"]:
            by_cpy[(t["product_id"], t["iso3"], t["del_date"][:4])].append(t)
    new_by = []
    for (pid, iso, yr), grp in sorted(by_cpy.items()):
        good = [t for t in grp if not t["flag"]]
        if not good:
            continue
        tot_u = sum(t["units"] for t in good)
        med_p = statistics.median(t["unit_price_usd"] for t in good)
        wmed = world_meds.get((pid, yr), 0)
        new_by.append({
            "product_id": pid, "iso3": iso, "year": yr, "presentation": grp[0]["presentation"], "unit": "test",
            "lowest_unit_price_usd": f"{min(t['unit_price_usd'] for t in good):.4f}",
            "median_unit_price_usd": f"{med_p:.4f}",
            "highest_unit_price_usd": f"{max(t['unit_price_usd'] for t in good):.4f}",
            "volume_weighted_unit_price_usd": f"{sum(t['unit_price_usd'] * t['units'] for t in good) / tot_u:.4f}",
            "transactions": len(good), "flagged": len(grp) - len(good),
            "ratio_to_worldwide_median": f"{med_p / wmed:.4f}" if wmed else "",
        })
    write_csv(DX_PRICES / "by_year.csv", by_fields, old_by + new_by)


def _date_sort_key(d: str) -> str:
    if len(d) == 4:
        return f"{d}-12-31"
    if len(d) == 7:
        return f"{d}-28"
    return d


def main() -> int:
    added_manifest = update_manifest()
    countries = json.loads((REPO / "registry" / "countries.json").read_text(encoding="utf-8"))["countries"]
    isos = [c["iso3"] for c in countries]

    # Global M1 / M2 from live-archived snapshots
    lzd_fda_d, lzd_fda_ev = extract_fda_orig("021130", lambda p: "600MG" in p["Strength"].upper() and "TABLET" in p["Form"].upper())
    sof_m1, sof_m1_ev = extract_fda_orig("204671", lambda p: "400MG" in p["Strength"].upper())
    cef_m1, cef_m1_ev = extract_fda_orig("209445", lambda p: "CEFIDEROCOL" in p["ActiveIngredient"].upper())
    sema_m1, sema_m1_ev = extract_fda_orig("209637", lambda p: "SOLUTION" in p["Form"].upper())

    lzd_m2, lzd_m2_ev = extract_who_pq("TB299")
    sof_m2, sof_m2_ev = extract_who_pq("HP001")
    carb_m2, carb_m2_ev = extract_who_pq("RH095")
    cef_m2, cef_m2_ev = extract_who_pq("MR001")
    sema_m2, sema_m2_ev = extract_who_pq("BT-DM008")

    # Ratified DEC-2027-01-01-02: Linezolid M1 clock starts on 2016-07-11 (WHO PQ TB299)
    lzd_m1 = lzd_m2
    lzd_m1_ev = lzd_m2_ev

    # Verify verbatim PMC quotes directly against archived XMLs
    q_carb_m1 = "Heat-stable carbetocin Purposely developed for postpartum haemorrhage Approved by EMA (April, 2015); approved by Swissmedic under the Marketing Authorisation for Global Health Products procedure (May, 2020)"
    assert q_carb_m1 in xml_plain(SOURCES / "web" / "2026-12-31" / "pmc11194164.xml"), "carbetocin M1 quote mismatch"
    carb_m6_txt = xml_plain(SOURCES / "web" / "2026-12-31" / "pmc11583826.xml")
    m_rush = re.search(
        r"We conducted a mixed methods pilot implementation study in selected facilities across Burkina Faso, Ethiopia, Ghana, Sierra Leone, and Uganda between May and December 2022\. We compared baseline data obtained from patient registers with data collected during implementation on the safe and appropriate use of HSC and TXA",
        carb_m6_txt,
    )
    assert m_rush, "Rushwan 2024 pilot quote mismatch"
    q_carb_pilot = m_rush.group(0)
    q_duo_m1 = "Bioline™ HIV/Syphilis Duo rapid test, developed by Standard Diagnostics (now Abbott), received WHO prequalification in November 2015, becoming the first dual HIV–syphilis point-of-care assay approved for global use"
    assert q_duo_m1 in xml_plain(SOURCES / "web" / "2026-12-31" / "pmc12964639.xml"), "Bioline Duo M1 quote mismatch"

    # Floors for the Global Fund PQR before_first_approval filter: the first approval, min(M1, M2).
    # Linezolid was approved for other infections in 2000 and bought for TB treatment from 2013 on, before its clock
    # starts (DEC-2027-01-01-02). Those purchases are real, so its floor is the first approval for any use.
    med_floors = {
        "lzd": lzd_fda_d,
        "sof": min(sof_m1, sof_m2),
        "carbetocin": "2020-05-01",
        "cefiderocol": min(cef_m1, cef_m2),
        "bioline_hiv_syphilis_duo": "2015-01-01",
    }

    # Extract WHO CRP, WLA-CRP, ANVISA, GF PQR, WHO TB BPaLM
    crp_med = extract_who_crp_med(countries)
    wla_carb = extract_wla_crp_carbetocin(countries)
    anvisa_meds = extract_anvisa_meds()
    duo_bra_d, duo_bra_ev = extract_anvisa_ivd_duo()
    med_txs, dx_txs = extract_gf_pqr(countries, med_floors)
    bpalm = extract_tb_bpalm(countries)

    # First PO (M4) and delivery (M5) per (pid, iso), skipping before_first_approval rows
    gf_first: dict[tuple[str, str], dict[str, str]] = {}
    for t in med_txs + dx_txs:
        if not t["iso3"] or not t["del_date"] or t["flag"] == "before_first_approval":
            continue
        key = (t["product_id"], t["iso3"])
        rec = gf_first.setdefault(key, {"po": "", "po_ev": "", "del": "", "del_ev": ""})
        floor = med_floors.get(t["product_id"], "")
        if t["po_date"] and (not floor or t["po_date"] >= floor) and (not rec["po"] or t["po_date"] < rec["po"]):
            rec["po"] = t["po_date"]
            rec["po_ev"] = f"Global Fund PQR PO {t['po_no']} ({t['po_date']}): {t['country']} | {t['desc']} | {t['pack']}"
        if not rec["del"] or t["del_date"] < rec["del"]:
            rec["del"] = t["del_date"]
            rec["del_ev"] = f"Global Fund PQR delivery {t['del_date']} (PO {t['po_no']}): {t['country']} | {t['desc']} | {t['pack']}"

    # ---------- MEDICINES (4 x (2 + 4*42) = 680 rows) ----------
    med_ms, med_cav = [], []
    med_globals = {
        "lzd": (
            (
                lzd_m1, "day", "med_who_pq_2026_12_31", lzd_m1_ev,
                f"Clock starts on 2016-07-11 (first WHO PQ linezolid 600 mg tablet for TB, TB299) per owner-ratified DEC-2027-01-01-02 (same reasoning as DEC-2026-12-12-02: verified zero standalone FDA/EMA TB marketing authorisations). Earlier US FDA approval for other bacterial infections: {lzd_fda_ev} ({lzd_fda_d}).",
            ),
            (
                lzd_m2, "day", "med_who_pq_2026_12_31", lzd_m2_ev,
                "Earliest WHO prequalified 600 mg linezolid tablet for TB listed in the 2026-12-31 export (TB299, Hetero Labs; note TB297/TB321 also listed).",
            ),
        ),
        "sof": (
            (sof_m1, "day", "med_fda_2026_12_31", sof_m1_ev, "US FDA original approval of Sovaldi 400 mg tablet (NDA 204671)."),
            (sof_m2, "day", "med_who_pq_2026_12_31", sof_m2_ev, "Earliest WHO prequalified 400 mg sofosbuvir tablet (HP001)."),
        ),
        "carbetocin": (
            (
                "2020-05", "month", "pmc11194164_carbetocin_m1", f'"{q_carb_m1}"',
                "Swissmedic MAGHP marketing authorisation for heat-stable carbetocin (all births, store <=30 C). Carries upper_bound noting April 2015 EU MRP approval of room-temperature-stable Pabal (caesarean section only).",
            ),
            (carb_m2, "day", "med_who_pq_2026_12_31", carb_m2_ev, "WHO PQ reproductive health listing for heat-stable carbetocin 100 mcg/mL (RH095; store <=30 C)."),
        ),
        "cefiderocol": (
            (cef_m1, "day", "med_fda_2026_12_31", cef_m1_ev, "US FDA original approval of Fetroja 1 g IV vial (NDA 209445); EMA Fetcroja followed 2020-04-23."),
            (cef_m2, "day", "med_who_pq_2026_12_31", cef_m2_ev, "WHO's first antimicrobial-resistance prequalification (MR001, abridged pathway)."),
        ),
    }
    med_cav.append({
        "product_id": "lzd", "iso3": "", "milestone_code": "M1", "caveat": "upper_bound", "segments": "",
        "reason": "The clock starts at WHO prequalification for TB (11 July 2016) because no stringent approval for TB exists; approval for other infections (18 April 2000) and purchases for TB treatment came earlier, so access could begin before this date.",
    })
    med_cav.append({
        "product_id": "carbetocin", "iso3": "", "milestone_code": "M1", "caveat": "upper_bound", "segments": "",
        "reason": "Swissmedic MAGHP (May 2020) is the first global-health approval for heat-stable carbetocin across all births; EU MRP approval for room-temperature-stable Pabal (caesarean section) occurred in April 2015 (PMC11194164).",
    })
    for pid in ("lzd", "sof", "carbetocin", "cefiderocol"):
        g1, g2 = med_globals[pid]
        for code, g in (("M1", g1), ("M2", g2)):
            med_ms.append({
                "product_id": pid, "iso3": "", "milestone_code": code,
                "date": g[0], "date_precision": g[1], "status": "found",
                "source_id": g[2], "evidence": g[3], "confidence": "high", "notes": g[4],
            })
        for iso in isos:
            # M3: pick earliest qualifying registration across BRA ANVISA, archived national registers, and WHO CRP
            nat = NATIONAL_REGISTER_MED_M3.get((pid, iso))
            crp = crp_med.get((pid, iso))
            if iso == "BRA" and pid in anvisa_meds:
                d_iso, ev = anvisa_meds[pid]
                med_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "date": d_iso, "date_precision": "day", "status": "found",
                    "source_id": "bra_anvisa_meds_2026_12_31", "evidence": ev,
                    "confidence": "high", "notes": "Brazil ANVISA Open Data first registration (DATA_FINALIZACAO_PROCESSO).",
                })
            elif nat and (not crp or _date_sort_key(nat[0]) <= crp["date"]):
                d_iso, prec, sid, ev, conf, ub_reason, note = nat
                med_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "date": d_iso, "date_precision": prec, "status": "found",
                    "source_id": sid, "evidence": ev, "confidence": conf, "notes": note,
                })
                if ub_reason:
                    med_cav.append({
                        "product_id": pid, "iso3": iso, "milestone_code": "M3",
                        "caveat": "upper_bound", "segments": "", "reason": ub_reason,
                    })
            elif crp:
                med_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "date": crp["date"], "date_precision": "day", "status": "found",
                    "source_id": "med_who_crp_2026_12_29", "evidence": crp["evidence"],
                    "confidence": "medium", "notes": "Registered via WHO Collaborative Registration Procedure (upper_bound: earlier non-CRP registration cannot be excluded).",
                })
                med_cav.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3", "caveat": "upper_bound", "segments": "",
                    "reason": "Registered via WHO Collaborative Registration Procedure; an earlier non-CRP national registration cannot be excluded.",
                })
            else:
                if (pid, iso) in EXCLUDED_REGISTER_NOTES:
                    sid, note = EXCLUDED_REGISTER_NOTES[(pid, iso)]
                elif pid == "carbetocin" and iso in wla_carb:
                    sid = "bio_who_wla_crp_2026_12_29"
                    note = "Listed in WHO WLA-CRP Dec 2025 sheet (Swissmedic reference authority) as CARBETOCIN FERRING 100 mcg/mL, but that sheet omits registration dates; kept not_found rather than inventing a date."
                    if (pid, iso) in IN_LISTS_WITHOUT_FIRST_DATE:
                        note += " " + IN_LISTS_WITHOUT_FIRST_DATE[(pid, iso)]
                else:
                    sid, note = missing_m3(pid, iso, "med_who_crp_2026_12_29")
                med_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": sid, "evidence": "", "confidence": "low", "notes": note,
                })

            # M4 & M5
            gf = gf_first.get((pid, iso))
            early = {
                code: " It came before the clock starts on 2016-07-11 (DEC-2027-01-01-02), so a lag counted from there is negative."
                if pid == "lzd" and gf and gf[key] and gf[key] < lzd_m1 else ""
                for code, key in (("M4", "po"), ("M5", "del"))
            }
            if pid in ("carbetocin", "cefiderocol"):
                for code in ("M4", "M5"):
                    med_ms.append({
                        "product_id": pid, "iso3": iso, "milestone_code": code,
                        "date": "", "date_precision": "", "status": "not_applicable",
                        "source_id": "med_gf_pqr_2026_12_29", "evidence": "", "confidence": "high",
                        "notes": f"{pid} is not procured in Global Fund PQR.",
                    })
            elif gf and gf["po"]:
                med_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M4",
                    "date": gf["po"], "date_precision": "day", "status": "found",
                    "source_id": "med_gf_pqr_2026_12_29", "evidence": gf["po_ev"],
                    "confidence": "medium", "notes": "Earliest Global Fund PQR purchase order (upper_bound)." + early["M4"],
                })
                med_cav.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M4", "caveat": "upper_bound", "segments": "",
                    "reason": GF_BOUND,
                })
                med_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M5",
                    "date": gf["del"], "date_precision": "day", "status": "found",
                    "source_id": "med_gf_pqr_2026_12_29", "evidence": gf["del_ev"],
                    "confidence": "medium", "notes": "Earliest Global Fund PQR delivery (upper_bound)." + early["M5"],
                })
                med_cav.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M5", "caveat": "upper_bound", "segments": "",
                    "reason": GF_BOUND,
                })
            elif gf and gf["del"]:
                med_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M4",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": "med_gf_pqr_2026_12_29", "evidence": "", "confidence": "medium",
                    "notes": "No Global Fund PQR purchase order date printed on delivered row.",
                })
                med_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M5",
                    "date": gf["del"], "date_precision": "day", "status": "found",
                    "source_id": "med_gf_pqr_2026_12_29", "evidence": gf["del_ev"],
                    "confidence": "medium", "notes": "Earliest Global Fund PQR delivery (upper_bound)." + early["M5"],
                })
                med_cav.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M5", "caveat": "upper_bound", "segments": "",
                    "reason": GF_BOUND,
                })
            else:
                for code in ("M4", "M5"):
                    med_ms.append({
                        "product_id": pid, "iso3": iso, "milestone_code": code,
                        "date": "", "date_precision": "", "status": "not_found",
                        "source_id": "med_gf_pqr_2026_12_29", "evidence": "", "confidence": "medium",
                        "notes": "No matching Global Fund PQR transaction recorded for this country.",
                    })

            # M6
            if (pid, iso) in CURATED_MED_M6:
                cur = CURATED_MED_M6[(pid, iso)]
                med_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M6",
                    "date": cur["date"], "date_precision": cur["date_precision"], "status": "found",
                    "source_id": cur["source_id"], "evidence": cur["evidence"],
                    "confidence": cur["confidence"], "notes": cur["notes"],
                })
                if cur["reason"]:
                    med_cav.append({
                        "product_id": pid, "iso3": iso, "milestone_code": "M6", "caveat": "upper_bound", "segments": "",
                        "reason": cur["reason"],
                    })
            elif pid == "lzd" and iso in bpalm:
                bp = bpalm[iso]
                if bp["status"] == "found":
                    med_ms.append({
                        "product_id": pid, "iso3": iso, "milestone_code": "M6",
                        "date": bp["date"], "date_precision": "year", "status": "found",
                        "source_id": "med_who_tb_2026_12_29", "evidence": bp["evidence"],
                        "confidence": "medium", "notes": bp["notes"],
                    })
                    med_cav.append({
                        "product_id": pid, "iso3": iso, "milestone_code": "M6", "caveat": "upper_bound", "segments": "",
                        "reason": bp["reason"],
                    })
                else:
                    med_ms.append({
                        "product_id": pid, "iso3": iso, "milestone_code": "M6",
                        "date": "", "date_precision": "", "status": "not_found",
                        "source_id": "med_who_tb_2026_12_29", "evidence": bp["evidence"],
                        "confidence": "medium", "notes": bp["notes"],
                    })
            elif pid == "carbetocin" and iso in {"BFA", "ETH", "GHA", "SLE", "UGA"}:
                med_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M6",
                    "date": "2022", "date_precision": "year", "status": "found",
                    "source_id": "pmc11583826_rushwan_carbetocin", "evidence": f'"{q_carb_pilot}"',
                    "confidence": "medium",
                    "notes": "Ministry-supported 5-country pilot implementation study (May-Dec 2022, Rushwan et al. 2024; m6_scope=ministry_pilot). Year precision used because baseline occupied the first two months.",
                })
            else:
                m6_source, m6_note = M6_NOT_FOUND_NOTES.get(
                    (pid, iso), ("", "Country-level public programme rollout date not yet archived from primary national sources."))
                med_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M6",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": m6_source, "evidence": "", "confidence": "low",
                    "notes": m6_note,
                })

    # ---------- BIOLOGICS (1 x (2 + 4*42) = 170 rows: semaglutide) ----------
    bio_ms, bio_cav = [], []
    bio_ms.append({
        "product_id": "semaglutide", "iso3": "", "milestone_code": "M1",
        "date": sema_m1, "date_precision": "day", "status": "found",
        "source_id": "med_fda_2026_12_31", "evidence": sema_m1_ev,
        "confidence": "high", "notes": "US FDA original approval of Ozempic SC injection for type 2 diabetes (NDA 209637; weight-loss Wegovy and oral Rybelsus excluded).",
    })
    bio_ms.append({
        "product_id": "semaglutide", "iso3": "", "milestone_code": "M2",
        "date": sema_m2, "date_precision": "day", "status": "found",
        "source_id": "med_who_pq_2026_12_31", "evidence": sema_m2_ev,
        "confidence": "high", "notes": "WHO prequalification biotherapeutic diabetes listing BT-DM008..014 (abridged EMA pathway; WHO CSV prints Product Type Finished Pharmaceutical Product).",
    })
    for iso in isos:
        if iso == "BRA" and "semaglutide" in anvisa_meds:
            d_iso, ev = anvisa_meds["semaglutide"]
            bio_ms.append({
                "product_id": "semaglutide", "iso3": iso, "milestone_code": "M3",
                "date": d_iso, "date_precision": "day", "status": "found",
                "source_id": "bra_anvisa_meds_2026_12_31", "evidence": ev,
                "confidence": "high", "notes": "Brazil ANVISA Open Data first registration of Ozempic (Biológico, 117660036; Wegovy and Rybelsus excluded).",
            })
        elif iso in NATIONAL_REGISTER_BIO_M3:
            d_iso, prec, sid, ev, conf, ub_reason, note = NATIONAL_REGISTER_BIO_M3[iso]
            bio_ms.append({
                "product_id": "semaglutide", "iso3": iso, "milestone_code": "M3",
                "date": d_iso, "date_precision": prec, "status": "found",
                "source_id": sid, "evidence": ev, "confidence": conf, "notes": note,
            })
            if ub_reason:
                bio_cav.append({
                    "product_id": "semaglutide", "iso3": iso, "milestone_code": "M3",
                    "caveat": "upper_bound", "segments": "", "reason": ub_reason,
                })
        else:
            bio_ms.append({
                "product_id": "semaglutide", "iso3": iso, "milestone_code": "M3",
                "date": "", "date_precision": "", "status": "not_found",
                "source_id": "bio_who_wla_crp_2026_12_29", "evidence": "", "confidence": "low",
                "notes": missing_m3("semaglutide", iso, "bio_who_wla_crp_2026_12_29")[1],
            })
        for code in ("M4", "M5"):
            bio_ms.append({
                "product_id": "semaglutide", "iso3": iso, "milestone_code": code,
                "date": "", "date_precision": "", "status": "not_applicable",
                "source_id": "", "evidence": "", "confidence": "high",
                "notes": "No global pooled donor feed (Global Fund/Gavi) covers GLP-1 biotherapeutics.",
            })
        m6_source, m6_note = M6_NOT_FOUND_NOTES.get(
            ("semaglutide", iso), ("", "Public-sector national programme rollout date not yet archived."))
        bio_ms.append({
            "product_id": "semaglutide", "iso3": iso, "milestone_code": "M6",
            "date": "", "date_precision": "", "status": "not_found",
            "source_id": m6_source, "evidence": "", "confidence": "low",
            "notes": m6_note,
        })

    # ---------- DIAGNOSTICS (1 x (2 + 4*42) = 170 rows: bioline_hiv_syphilis_duo) ----------
    dx_ms, dx_cav = [], []
    with (SOURCES / "diagnostics" / "2026-12-31" / "who_pq_ivd.csv").open(encoding="utf-8-sig") as f:
        duo_pq_row = next(r for r in csv.DictReader(f) if r.get("WHO Product ID") == "0179-012-00")
    dx_ms.append({
        "product_id": "bioline_hiv_syphilis_duo", "iso3": "", "milestone_code": "M1",
        "date": "2015-11", "date_precision": "month", "status": "found",
        "source_id": "pmc12964639_bioline_duo_pq", "evidence": f'"{q_duo_m1}"',
        "confidence": "medium", "notes": "Anchored to WHO PQ (Nov 2015) with upper_bound because pre-PQ approvals (including Brazil ANVISA 2015-05-25) preceded WHO PQ.",
    })
    dx_cav.append({
        "product_id": "bioline_hiv_syphilis_duo", "iso3": "", "milestone_code": "M1", "caveat": "upper_bound", "segments": "",
        "reason": "WHO PQ (Nov 2015) is a latest-possible global regulatory date; pre-PQ approvals including Brazil ANVISA (2015-05-25) preceded it.",
    })
    dx_ms.append({
        "product_id": "bioline_hiv_syphilis_duo", "iso3": "", "milestone_code": "M2",
        "date": duo_pq_row["Year prequalification"].strip(), "date_precision": "year", "status": "found",
        "source_id": "dx_who_pq_ivd_2026_12_31",
        "evidence": f"{duo_pq_row['WHO Product ID']} | {duo_pq_row['Product name']} | {duo_pq_row['Manufacturer name']} | Year prequalification {duo_pq_row['Year prequalification']}",
        "confidence": "high", "notes": "WHO PQ IVD export (product codes 06FK30, 06FK35, 06FK37; year precision published).",
    })
    for iso in isos:
        if iso == "BRA":
            dx_ms.append({
                "product_id": "bioline_hiv_syphilis_duo", "iso3": iso, "milestone_code": "M3",
                "date": duo_bra_d, "date_precision": "day", "status": "found",
                "source_id": "bra_anvisa_ivd_2026_12_31", "evidence": duo_bra_ev,
                "confidence": "high", "notes": "Brazil ANVISA IVD registration (10071770852; preceded WHO PQ Nov 2015).",
            })
        else:
            sid, note = EXCLUDED_REGISTER_NOTES.get(
                ("bioline_hiv_syphilis_duo", iso),
                ("dx_who_crp_ivd_2026_12_29", "No dated public IVD register archived for this country. Not in WHO's collaborative-procedure list for IVDs either."),
            )
            dx_ms.append({
                "product_id": "bioline_hiv_syphilis_duo", "iso3": iso, "milestone_code": "M3",
                "date": "", "date_precision": "", "status": "not_found",
                "source_id": sid, "evidence": "", "confidence": "low", "notes": note,
            })
        gf = gf_first.get(("bioline_hiv_syphilis_duo", iso))
        if gf and gf["po"]:
            dx_ms.append({
                "product_id": "bioline_hiv_syphilis_duo", "iso3": iso, "milestone_code": "M4",
                "date": gf["po"], "date_precision": "day", "status": "found",
                "source_id": "dx_gf_pqr_2026_12_29", "evidence": gf["po_ev"],
                "confidence": "medium", "notes": "Earliest Global Fund PQR diagnostic purchase order (upper_bound).",
            })
            dx_cav.append({
                "product_id": "bioline_hiv_syphilis_duo", "iso3": iso, "milestone_code": "M4", "caveat": "upper_bound", "segments": "",
                "reason": GF_BOUND,
            })
        else:
            dx_ms.append({
                "product_id": "bioline_hiv_syphilis_duo", "iso3": iso, "milestone_code": "M4",
                "date": "", "date_precision": "", "status": "not_found",
                "source_id": "dx_gf_pqr_2026_12_29", "evidence": "", "confidence": "medium",
                "notes": "No Global Fund PQR diagnostic purchase order recorded for this country.",
            })
        if gf and gf["del"]:
            dx_ms.append({
                "product_id": "bioline_hiv_syphilis_duo", "iso3": iso, "milestone_code": "M5",
                "date": gf["del"], "date_precision": "day", "status": "found",
                "source_id": "dx_gf_pqr_2026_12_29", "evidence": gf["del_ev"],
                "confidence": "medium", "notes": "Earliest Global Fund PQR diagnostic delivery (upper_bound).",
            })
            dx_cav.append({
                "product_id": "bioline_hiv_syphilis_duo", "iso3": iso, "milestone_code": "M5", "caveat": "upper_bound", "segments": "",
                "reason": GF_BOUND,
            })
        else:
            dx_ms.append({
                "product_id": "bioline_hiv_syphilis_duo", "iso3": iso, "milestone_code": "M5",
                "date": "", "date_precision": "", "status": "not_found",
                "source_id": "dx_gf_pqr_2026_12_29", "evidence": "", "confidence": "medium",
                "notes": "No Global Fund PQR diagnostic delivery recorded for this country.",
            })
        dx_ms.append({
            "product_id": "bioline_hiv_syphilis_duo", "iso3": iso, "milestone_code": "M6",
            "date": "", "date_precision": "", "status": "not_found",
            "source_id": "", "evidence": "", "confidence": "low",
            "notes": "Country-level public programme rollout date not yet archived from primary national sources.",
        })

    # Write declarative extras + prices
    med_src_ids = {"med_who_pq_2026_12_31", "med_fda_2026_12_31", "med_ema_2026_12_31", "bra_anvisa_meds_2026_12_31", "pmc11194164_carbetocin_m1", "pmc11583826_rushwan_carbetocin", "bio_who_wla_crp_2026_12_29", "nda_uga_register_2024_04"}
    bio_src_ids = {"med_who_pq_2026_12_31", "med_fda_2026_12_31", "bra_anvisa_meds_2026_12_31", "med_register_zaf", "med_register_bwa", "med_register_ken", "med_register_tza", "med_register_zwe"}
    dx_src_ids = {"dx_who_pq_ivd_2026_12_31", "bra_anvisa_ivd_2026_12_31", "pmc12964639_bioline_duo_pq"}

    merge_slice_extras(MED_REF, WAVE4_MED, med_ms, med_cav, MED_SRC_FIELDS, med_src_ids)
    merge_slice_extras(BIO_REF, WAVE4_BIO, bio_ms, bio_cav, MOD_SRC_FIELDS, bio_src_ids)
    merge_slice_extras(DX_REF, WAVE4_DX, dx_ms, dx_cav, MOD_SRC_FIELDS, dx_src_ids)

    med_ms_lookup = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in med_ms}
    merge_med_prices(med_txs, countries, med_ms_lookup)
    merge_dx_prices(dx_txs)

    print(
        f"Wave 4 extracted (42 countries): +{added_manifest} manifest rows | "
        f"med={len(med_ms)} ({sum(r['status']=='found' for r in med_ms)} found, {len(med_cav)} cav) | "
        f"bio={len(bio_ms)} ({sum(r['status']=='found' for r in bio_ms)} found, {len(bio_cav)} cav) | "
        f"dx={len(dx_ms)} ({sum(r['status']=='found' for r in dx_ms)} found, {len(dx_cav)} cav) | "
        f"gf_tx med={len(med_txs)} dx={len(dx_txs)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
