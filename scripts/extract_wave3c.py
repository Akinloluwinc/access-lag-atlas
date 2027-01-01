"""Deterministic extractor for Wave 3C (AGO, BEN, MLI, NER, SLE) across all 4 modalities.

Preserves all 37 existing countries byte-for-byte in slice/extracted CSVs while adding AGO, BEN,
MLI, NER, and SLE strictly through declarative inputs (sources/manifest.csv, data/extracted/*,
data/reference/*, data/overrides/*, data/<modality>/reference/extra_*).

Every archived file under sources/ is hashed and logged into sources/manifest.csv FIRST.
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
import registers_wave3c as w3c
from build_diagnostics import _parse_gf_date, _parse_num, classify_gf_dx
from build_med_prices import FAR, MIN_GROUP, iso_date, number, presentation, unit_of
from med_products import classify as classify_med

WAVE_ISOS = ("AGO", "BEN", "MLI", "NER", "SLE")
ISO_BY_NAME = {
    "Angola": "AGO",
    "Benin": "BEN",
    "Mali": "MLI",
    "Niger": "NER",
    "Niger (the)": "NER",
    "Sierra Leone": "SLE",
}
DATE_TAG = "2026-12-30"
BULK_TAG = "2026-12-29"
SRC_TAG = "2026_12_29"

MANIFEST_FIELDS = ["path", "url", "retrieved_at_utc", "http_status", "bytes", "sha256", "content_type"]
MS_FIELDS = ["product_id", "iso3", "milestone_code", "date", "date_precision", "status", "source_id", "evidence", "confidence", "notes"]
CAV_FIELDS = ["product_id", "iso3", "milestone_code", "caveat", "segments", "reason"]

WB_ISOS = "GHA;NGA;RWA;TZA;UGA;ZWE;KEN;ETH;MOZ;SEN;ZMB;BFA;COD;ZAF;MWI;CIV;CMR;BWA;NAM;SWZ;IND;IDN;PHL;BGD;PAK;VNM;BRA;PER;COL;MEX;ARG;EGY;MAR;THA;NPL;KHM;LKA;AGO;BEN;MLI;NER;SLE"

URL_MAP = {
    f"sources/context/{DATE_TAG}/wb_countries.json": (f"https://api.worldbank.org/v2/country/{WB_ISOS}?format=json&per_page=100", "application/json;charset=utf-8"),
    f"sources/context/{DATE_TAG}/wb_population.json": (f"https://api.worldbank.org/v2/country/{WB_ISOS}/indicator/SP.POP.TOTL?format=json&mrv=3&per_page=250", "application/json;charset=utf-8"),
    f"sources/context/{DATE_TAG}/wb_gni_pc.json": (f"https://api.worldbank.org/v2/country/{WB_ISOS}/indicator/NY.GNP.PCAP.CD?format=json&mrv=3&per_page=250", "application/json;charset=utf-8"),
    f"sources/context/{DATE_TAG}/wb_birth_cohort_u5.json": (f"https://api.worldbank.org/v2/country/{WB_ISOS}/indicator/SP.POP.0014.TO?format=json&mrv=3&per_page=250", "application/json;charset=utf-8"),
    f"sources/context/{DATE_TAG}/gavi_eligibility_2026.html": ("https://www.gavi.org/types-support/sustainability/eligibility", "text/html; charset=utf-8"),
    # AGO (ARMED SPA — auth-gated 401 API, never bypassed)
    f"sources/registers/AGO/{DATE_TAG}/armed_home.html": ("https://www.armed.gov.ao/", "text/html"),
    f"sources/registers/AGO/{DATE_TAG}/armed_lista.html": ("https://www.armed.gov.ao/lista-de-medicamentos-registados/", "text/html"),
    # BEN (ABMed live register + withdrawn/suspended list + keyword search pages)
    f"sources/registers/BEN/{DATE_TAG}/abmed_home.html": ("https://abmed.bj/", "text/html; charset=UTF-8"),
    f"sources/registers/BEN/{DATE_TAG}/abmed_repertoire.html": ("https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue", "text/html; charset=UTF-8"),
    f"sources/registers/BEN/{DATE_TAG}/abmed_retires.html": ("https://abmed.bj/homologation-produit/repertoire-des-amm-ac-retire-suspendu", "text/html; charset=UTF-8"),
    f"sources/registers/BEN/{DATE_TAG}/abmed_search_rotarix.html": ("https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=rotarix", "text/html; charset=UTF-8"),
    f"sources/registers/BEN/{DATE_TAG}/abmed_search_synflorix.html": ("https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=synflorix", "text/html; charset=UTF-8"),
    f"sources/registers/BEN/{DATE_TAG}/abmed_search_menafri.html": ("https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=menafri", "text/html; charset=UTF-8"),
    f"sources/registers/BEN/{DATE_TAG}/abmed_search_pneumosil.html": ("https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=pneumosil", "text/html; charset=UTF-8"),
    f"sources/registers/BEN/{DATE_TAG}/abmed_search_mosquirix.html": ("https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=mosquirix", "text/html; charset=UTF-8"),
    f"sources/registers/BEN/{DATE_TAG}/abmed_search_cervarix.html": ("https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=cervarix", "text/html; charset=UTF-8"),
    f"sources/registers/BEN/{DATE_TAG}/abmed_search_pyramax.html": ("https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=pyramax", "text/html; charset=UTF-8"),
    f"sources/registers/BEN/{DATE_TAG}/abmed_search_acriptega.html": ("https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=acriptega", "text/html; charset=UTF-8"),
    f"sources/registers/BEN/{DATE_TAG}/abmed_search_dolutegravir.html": ("https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=dolutegravir", "text/html; charset=UTF-8"),
    f"sources/registers/BEN/{DATE_TAG}/abmed_kw_dolutegravir_p2.html": ("https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=dolutegravir&page=2", "text/html; charset=UTF-8"),
    f"sources/registers/BEN/{DATE_TAG}/abmed_search_glargine.html": ("https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=glargine", "text/html; charset=UTF-8"),
    f"sources/registers/BEN/{DATE_TAG}/abmed_kw_artesunate_p3.html": ("https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=artesunate&page=3", "text/html; charset=UTF-8"),
    # MLI (DPM official CSV + PDF)
    f"sources/registers/MLI/{DATE_TAG}/dirpharma_home.html": ("https://www.dirpharma.ml/index.php/fr/", "text/html; charset=utf-8"),
    f"sources/registers/MLI/{DATE_TAG}/dpm_nomenclature.html": ("https://www.dirpharma.ml/index.php/fr/medicaments/nomenclature", "text/html; charset=utf-8"),
    f"sources/registers/MLI/{DATE_TAG}/Nomenclature_2024.csv": ("https://www.dirpharma.ml/images/2026/11/Nomenclature_2024.csv", "text/csv"),
    f"sources/registers/MLI/{DATE_TAG}/NOMENCLATURE_FEVRIER_2024.pdf": ("https://www.dirpharma.ml/docs/NOMENCLATURE_FEVRIER_2024.pdf", "application/pdf"),
    # NER (ANRP scanned PDF + HTML)
    f"sources/registers/NER/{DATE_TAG}/anrp_home.html": ("https://anrp.ne/", "text/html; charset=UTF-8"),
    f"sources/registers/NER/{DATE_TAG}/anrp_nomenclature.html": ("https://anrp.ne/nomenclature_des_medicaments/", "text/html; charset=UTF-8"),
    f"sources/registers/NER/{DATE_TAG}/Nomenclature-2024.pdf": ("https://anrp.ne/wp-content/uploads/2026/07/Nomenclature-2024.pdf", "application/pdf"),
    # SLE (PBSL official PDFs)
    f"sources/registers/SLE/{DATE_TAG}/pbsl_home.html": ("https://www.pharmacyboard.gov.sl/", "text/html"),
    f"sources/registers/SLE/{DATE_TAG}/RegisteredProducts.html": ("https://www.pharmacyboard.gov.sl/RegisteredProducts.html", "text/html"),
    f"sources/registers/SLE/{DATE_TAG}/pb-regprods-biologicals.pdf": ("https://www.pharmacyboard.gov.sl/downloads/products/pb-regprods-biologicals.pdf", "application/pdf"),
    f"sources/registers/SLE/{DATE_TAG}/pb-regprods-alleopathics.pdf": ("https://www.pharmacyboard.gov.sl/downloads/products/pb-regprods-alleopathics.pdf", "application/pdf"),
    f"sources/registers/SLE/{DATE_TAG}/pb-regprods-devices.pdf": ("https://www.pharmacyboard.gov.sl/downloads/products/pb-regprods-devices.pdf", "application/pdf"),
    f"sources/registers/SLE/{DATE_TAG}/pb-regprods-chemicals.pdf": ("https://www.pharmacyboard.gov.sl/downloads/products/pb-regprods-chemicals.pdf", "application/pdf"),
    # Web / PMC / Gavi primary evidence
    f"sources/web/{DATE_TAG}/pmc10140870_rota_switch.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC10140870&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc12390709_ben_rota.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC12390709&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc7414647_ben_pcv13.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC7414647&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc5932871_ago_pcv13.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC5932871&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc6727070_mli_pcv13.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC6727070&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc6761310_ner_pcv13.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC6761310&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc13238436_sle_pcv.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC13238436&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc12197630_ago_rotarix.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC12197630&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/pmc13883846_sle_hpv.xml": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=PMC13883846&retmode=xml", "application/xml"),
    f"sources/web/{DATE_TAG}/gavi_2022_sle_hpv.html": ("https://www.gavi.org/news/media-room/sierra-leone-introduces-hpv-vaccine-protect-girls-cervical-cancer", "text/html; charset=utf-8"),
    # WHO World Malaria Report 2013 (country profiles checked for AGO, BEN, MLI, NER, SLE)
    f"sources/medicines/{DATE_TAG}/who_wmr_2013.pdf": ("https://iris.who.int/server/api/core/bitstreams/3d8b80f2-4982-4d20-881d-bb8ad91da534/content", "application/pdf"),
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
    write_csv(path, fields, kept + new_rows)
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
    write_csv(mpath, MANIFEST_FIELDS, sorted(by_path.values(), key=lambda r: r["path"]))
    return added


def update_sources_tables() -> None:
    # 1. data/sources.csv (vaccines)
    v_path = REPO / "data" / "sources.csv"
    v_fields = list(read_csv(v_path)[0].keys())
    v_new = [
        {
            "source_id": "ben_abmed_register_2026_12_30",
            "publisher": "ABMed (Agence Béninoise du Médicament et des autres produits de Santé)",
            "title": "Répertoire actualisé des produits homologués au Bénin (ABMed keyword snapshots 2026-12-30)",
            "url": "https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct HTML directory queries (strict TLS)",
            "archived_copy": f"sources/registers/BEN/{DATE_TAG}/abmed_repertoire.html",
        },
        *[
            {
                "source_id": f"ben_abmed_{slug}_2026_12_30",
                "publisher": "ABMed (Agence Béninoise du Médicament et des autres produits de Santé)",
                "title": f"ABMed Répertoire des produits homologués — {label} snapshot (2026-12-30)",
                "url": f"https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword={slug}",
                "retrieved_on": DATE_TAG,
                "access_method": "Direct HTML directory query (strict TLS)",
                "archived_copy": f"sources/registers/BEN/{DATE_TAG}/abmed_search_{slug}.html",
            }
            for slug, label in (
                ("rotarix", "rotarix"),
                ("synflorix", "synflorix"),
                ("menafri", "menafrivac"),
                ("pneumosil", "pneumosil"),
                ("mosquirix", "mosquirix"),
            )
        ],
        {
            "source_id": "mli_dpm_nomenclature_2026_12_30",
            "publisher": "Direction de la Pharmacie et du Médicament (Mali)",
            "title": "Nomenclature Nationale 2024 des médicaments autorisés au Mali (Edition Fevrier 2025 CSV)",
            "url": "https://www.dirpharma.ml/images/2026/11/Nomenclature_2024.csv",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct CSV download (strict TLS)",
            "archived_copy": f"sources/registers/MLI/{DATE_TAG}/Nomenclature_2024.csv",
        },
        {
            "source_id": "sle_pbsl_regprods_2026_12_30",
            "publisher": "Pharmacy Board of Sierra Leone (PBSL)",
            "title": "PBSL Products with Marketing Authorization — Allopathics & Biologicals PDFs (2021-2022)",
            "url": "https://www.pharmacyboard.gov.sl/RegisteredProducts.html",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct PDF download (strict TLS)",
            "archived_copy": f"sources/registers/SLE/{DATE_TAG}/pb-regprods-alleopathics.pdf",
        },
        {
            "source_id": "pmc10140870_rota_switch",
            "publisher": "Vaccines (Basel) 2023, PMC10140870",
            "title": "Lessons Learned and Future Perspectives for Rotavirus Vaccines Switch in the WHO African Region",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC10140870/",
            "retrieved_on": DATE_TAG,
            "access_method": "NCBI E-utilities full-text PMC XML",
            "archived_copy": f"sources/web/{DATE_TAG}/pmc10140870_rota_switch.xml",
        },
        {
            "source_id": "pmc12390709_ben_rota",
            "publisher": "PMC12390709 (2025)",
            "title": "Unveiling a Shift in the Rotavirus Strains in Benin",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC12390709/",
            "retrieved_on": DATE_TAG,
            "access_method": "NCBI E-utilities full-text PMC XML",
            "archived_copy": f"sources/web/{DATE_TAG}/pmc12390709_ben_rota.xml",
        },
        {
            "source_id": "pmc7414647_ben_pcv13",
            "publisher": "BMC Public Health (2020), PMC7414647",
            "title": "Introduction of multi-dose PCV 13 vaccine in Benin: from the decision to vaccinators experience",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC7414647/",
            "retrieved_on": DATE_TAG,
            "access_method": "NCBI E-utilities full-text PMC XML",
            "archived_copy": f"sources/web/{DATE_TAG}/pmc7414647_ben_pcv13.xml",
        },
        {
            "source_id": "pmc5932871_ago_pcv13",
            "publisher": "PMC5932871 (2018)",
            "title": "PCV13 introduction and pneumococcal isolates in Angola",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC5932871/",
            "retrieved_on": DATE_TAG,
            "access_method": "NCBI E-utilities full-text PMC XML",
            "archived_copy": f"sources/web/{DATE_TAG}/pmc5932871_ago_pcv13.xml",
        },
        {
            "source_id": "pmc6727070_mli_pcv13",
            "publisher": "The Lancet (2019), PMC6727070",
            "title": "Causes of severe pneumonia requiring hospital admission in children (PERCH study)",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC6727070/",
            "retrieved_on": DATE_TAG,
            "access_method": "NCBI E-utilities full-text PMC XML",
            "archived_copy": f"sources/web/{DATE_TAG}/pmc6727070_mli_pcv13.xml",
        },
        {
            "source_id": "pmc6761310_ner_pcv13",
            "publisher": "Journal of Infectious Diseases (2019), PMC6761310",
            "title": "Pediatric Bacterial Meningitis Surveillance in Niger",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC6761310/",
            "retrieved_on": DATE_TAG,
            "access_method": "NCBI E-utilities full-text PMC XML",
            "archived_copy": f"sources/web/{DATE_TAG}/pmc6761310_ner_pcv13.xml",
        },
        {
            "source_id": "pmc13238436_sle_pcv",
            "publisher": "PMC13238436 (2026)",
            "title": "Early-life carriage and antibiotic resistance of Streptococcus pneumoniae in infants from Sierra Leone",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC13238436/",
            "retrieved_on": DATE_TAG,
            "access_method": "NCBI E-utilities full-text PMC XML",
            "archived_copy": f"sources/web/{DATE_TAG}/pmc13238436_sle_pcv.xml",
        },
        {
            "source_id": "gavi_2022_sle_hpv",
            "publisher": "Gavi, the Vaccine Alliance",
            "title": "Sierra Leone introduces HPV vaccine to protect girls from cervical cancer (3 October 2022)",
            "url": "https://www.gavi.org/news/media-room/sierra-leone-introduces-hpv-vaccine-protect-girls-cervical-cancer",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct HTML download (strict TLS)",
            "archived_copy": f"sources/web/{DATE_TAG}/gavi_2022_sle_hpv.html",
        },
    ]
    upsert_rows(v_path, v_fields, v_new, lambda r: r["source_id"])

    # 2. data/medicines/reference/extra_sources.csv
    ms_path = REPO / "data/medicines/reference/extra_sources.csv"
    ms_fields = list(read_csv(ms_path)[0].keys())
    ms_new = [
        {
            "source_id": "ben_abmed_register_2026_12_30",
            "publisher": "ABMed (Benin)",
            "title": "Répertoire actualisé des produits homologués au Bénin (ABMed, archived 2026-12-30)",
            "url": "https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct HTML directory queries (strict TLS)",
            "archived_copy": f"sources/registers/BEN/{DATE_TAG}/abmed_repertoire.html",
        },
        {
            "source_id": "ben_abmed_artesun_2026_12_30",
            "publisher": "ABMed (Agence Béninoise du Médicament et des autres produits de Santé)",
            "title": "ABMed Répertoire des produits homologués — as_inj snapshot (2026-12-30)",
            "url": "https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=artesunate&page=3",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct HTML directory query (strict TLS)",
            "archived_copy": f"sources/registers/BEN/{DATE_TAG}/abmed_kw_artesunate_p3.html",
        },
        {
            "source_id": "ben_abmed_pyramax_2026_12_30",
            "publisher": "ABMed (Agence Béninoise du Médicament et des autres produits de Santé)",
            "title": "ABMed Répertoire des produits homologués — pyras snapshot (2026-12-30)",
            "url": "https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=pyramax",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct HTML directory query (strict TLS)",
            "archived_copy": f"sources/registers/BEN/{DATE_TAG}/abmed_search_pyramax.html",
        },
        {
            "source_id": "ben_abmed_acriptega_2026_12_30",
            "publisher": "ABMed (Agence Béninoise du Médicament et des autres produits de Santé)",
            "title": "ABMed Répertoire des produits homologués — tld snapshot (2026-12-30)",
            "url": "https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=acriptega",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct HTML directory query (strict TLS)",
            "archived_copy": f"sources/registers/BEN/{DATE_TAG}/abmed_search_acriptega.html",
        },
        {
            "source_id": "ben_abmed_dtg_2026_12_30",
            "publisher": "ABMed (Agence Béninoise du Médicament et des autres produits de Santé)",
            "title": "ABMed Répertoire des produits homologués — dtg50 snapshot (2026-12-30)",
            "url": "https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=dolutegravir",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct HTML directory query (strict TLS)",
            "archived_copy": f"sources/registers/BEN/{DATE_TAG}/abmed_search_dolutegravir.html",
        },
        {
            "source_id": "mli_dpm_nomenclature_2026_12_30",
            "publisher": "DPM (Mali)",
            "title": "Nomenclature Nationale 2024 des médicaments autorisés au Mali (Edition Fevrier 2025 CSV)",
            "url": "https://www.dirpharma.ml/images/2026/11/Nomenclature_2024.csv",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct CSV download (strict TLS)",
            "archived_copy": f"sources/registers/MLI/{DATE_TAG}/Nomenclature_2024.csv",
        },
        {
            "source_id": "sle_pbsl_regprods_2026_12_30",
            "publisher": "Pharmacy Board of Sierra Leone (PBSL)",
            "title": "PBSL Products with Marketing Authorization — Allopathics PDF (2021-2022)",
            "url": "https://www.pharmacyboard.gov.sl/downloads/products/pb-regprods-alleopathics.pdf",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct PDF download (strict TLS)",
            "archived_copy": f"sources/registers/SLE/{DATE_TAG}/pb-regprods-alleopathics.pdf",
        },
    ]
    upsert_rows(ms_path, ms_fields, ms_new, lambda r: r["source_id"])

    # 3. data/diagnostics/reference/extra_sources.csv (reuse dx_who_tb_labs/crp_ivd/gf_pqr 2026_12_29 already logged; add SLE devices)
    ds_path = REPO / "data/diagnostics/reference/extra_sources.csv"
    ds_fields = list(read_csv(ds_path)[0].keys())
    ds_new = [
        {
            "source_id": "sle_pbsl_devices_2026_12_30",
            "publisher": "Pharmacy Board of Sierra Leone (PBSL)",
            "title": "PBSL Registered Medical Devices / IVDs PDF (5 pp, 0 Xpert/OraQuick hits)",
            "url": "https://www.pharmacyboard.gov.sl/downloads/products/pb-regprods-devices.pdf",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct PDF download (strict TLS)",
            "archived_copy": f"sources/registers/SLE/{DATE_TAG}/pb-regprods-devices.pdf",
            "notes": "Checked for Wave 3C (SLE); contains Determine TB LAM Ag, Bioline Oncho, no Xpert/OraQuick.",
        },
    ]
    upsert_rows(ds_path, ds_fields, ds_new, lambda r: r["source_id"])

    # 4. data/biologics/reference/extra_sources.csv
    bs_path = REPO / "data/biologics/reference/extra_sources.csv"
    bs_fields = list(read_csv(bs_path)[0].keys())
    bs_new = [
        {
            "source_id": "ben_abmed_glargine_2026_12_30",
            "publisher": "ABMed (Benin)",
            "title": "Répertoire actualisé des produits homologués au Bénin (glargine search snapshot 2026-12-30)",
            "url": "https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue?keyword=glargine",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct HTML directory query (strict TLS)",
            "archived_copy": f"sources/registers/BEN/{DATE_TAG}/abmed_search_glargine.html",
            "notes": "BASALOG (insulin glargine) 10142/15 and 10144/15; expired rows retained (lapsed_dropped=false).",
        },
        {
            "source_id": "sle_pbsl_regprods_2026_12_30",
            "publisher": "Pharmacy Board of Sierra Leone (PBSL)",
            "title": "PBSL Products with Marketing Authorization — Allopathics PDF (2021-2022)",
            "url": "https://www.pharmacyboard.gov.sl/downloads/products/pb-regprods-alleopathics.pdf",
            "retrieved_on": DATE_TAG,
            "access_method": "Direct PDF download (strict TLS)",
            "archived_copy": f"sources/registers/SLE/{DATE_TAG}/pb-regprods-alleopathics.pdf",
            "notes": "Mabthera 500mg/50ml (rituximab, upper_bound floor_year=2021); excludes Herceptin 600mg/5ml SC per DEC-2026-12-28-01.",
        },
    ]
    upsert_rows(bs_path, bs_fields, bs_new, lambda r: r["source_id"])


def update_vaccines() -> None:
    products = {r["product_id"]: r for r in read_csv(REPO / "data/products.csv")}
    countries = {"AGO": "Angola", "BEN": "Benin", "MLI": "Mali", "NER": "Niger", "SLE": "Sierra Leone"}
    name_map = {r["product_raw"].strip(): r for r in read_csv(REPO / "data/reference/unicef_product_names.csv")}
    m2 = {r["product_id"]: r["date"] for r in read_csv(REPO / "data/milestones.csv") if r["milestone_code"] == "M2"}
    who_intro_names = m45.WHO_INTRO_NAME
    type_without_label = m45.TYPE_WITHOUT_LABEL

    # 1. WHO intro (from archived 2026-12-29 snapshot)
    wb = openpyxl.load_workbook(REPO / f"sources/who_intro/{BULK_TAG}/vaccine-introduction-data.xlsx", read_only=True, data_only=True)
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
        elif val.startswith("Yes"):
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

    # 2. Vaccine M3 (BEN ABMed clean per-snapshot verbatim quotes; MLI DPM 0 hits; SLE PBSL Rotarix upper_bound; AGO/NER unavailable)
    ben_vax_curated = {
        "synflorix": (
            "2012",
            "ben_abmed_synflorix_2026_12_30",
            "SYNFLORIX 1mcg+3mcg+1mcg+1mcg+1mcg+1mcg+1mcg+3mcg+3mcg+1mcg Solution injectable B/1 SEROTYPE 1 + SEROTYPE 4 + SEROTYPE 5 + SEROTYPE 6B... GLAXOSMITHKLINE DUNGARVAN LIMITED Turquie 727325.12 G0006/12 2022-11-30 Voir",
            "Earliest of 2 entry/entries in Benin ABMed register (abmed_search_synflorix.html). Year read from N°AMM (AMM_/AC_ rho=0.9908; legacy /YY rho=0.9189; expired entries retained, lapsed_dropped=false).",
        ),
        "rotarix": (
            "2018",
            "ben_abmed_rotarix_2026_12_30",
            "ROTARIX pas moins de 1000000 DICC50 Liquide en compte-goutte pour administration orale en tube B/50 SOUCHE RIX4414 DE ROTAVIRUS HUMAIN VIVANT ATTENUE GLAXOSMITHKLINE Belgique 62086.33 AMM_2018_3156 2028-02-14 Voir",
            "Earliest of 1 entry/entries in Benin ABMed register (abmed_search_rotarix.html). Year read from N°AMM (AMM_/AC_ rho=0.9908; legacy /YY rho=0.9189; expired entries retained, lapsed_dropped=false).",
        ),
        "menafrivac": (
            "2012",
            "ben_abmed_menafri_2026_12_30",
            "MENAFRIV AC 10mcg/dose Solution injectable Fl/10 doses ANATOXINE TETANIQUE (PROTEINE PORTEUSE) + POLYSACC... SERUM INSTITUTE OF INDIA PVT LTD Inde 7005.62 9240/12 2022-08-31 Voir",
            "Benin ABMed register (abmed_search_menafri.html; printed with space 'MENAFRIV AC'). Year read from legacy N°AMM 9240/12 (legacy /YY rho=0.9189; expired entries retained, lapsed_dropped=false).",
        ),
        "pneumosil": (
            "2020",
            "ben_abmed_pneumosil_2026_12_30",
            "PNEUMOSIL 5 DOSES (2µg+4µg)/dose cible Suspension injectable B/50 x 0,5 mL SACCHARIDE POUR CHAQUE SEROTYPE 1, 5, 6A, 7F, 9V,... SERUM INSTITUTE OF INDIA PVT LTD Inde 22958.95 AMM_2020_9449 2027-11-30 Voir",
            "Earliest of 2 entry/entries in Benin ABMed register (abmed_search_pneumosil.html). Year read from N°AMM (AMM_/AC_ rho=0.9908; legacy /YY rho=0.9189; expired entries retained, lapsed_dropped=false).",
        ),
        "mosquirix": (
            "2024",
            "ben_abmed_mosquirix_2026_12_30",
            "MOSQUIRIX 25mcg/dose Poudre et solvant pour solution injectable en flacon B/50 PORTION DE LA PROTEINE CIRCUMPOROZOÏTE DE PLASMODI... GLAXOSMITHKLINE BIOLOGICALS SA Belgique SANS COÛT AMM_2024_17381 2029-02-28 Voir",
            "Earliest of 1 entry/entries in Benin ABMed register (abmed_search_mosquirix.html). Year read from N°AMM (AMM_/AC_ rho=0.9908; legacy /YY rho=0.9189; expired entries retained, lapsed_dropped=false).",
        ),
    }
    m3_rows: list[dict] = []
    vax_caveats: list[dict] = []
    for pid in products:
        for iso in WAVE_ISOS:
            if iso == "BEN":
                if pid in ben_vax_curated:
                    yr, sid, ev, note = ben_vax_curated[pid]
                    m3_rows.append({
                        "product_id": pid, "iso3": "BEN", "milestone_code": "M3",
                        "date": yr, "date_precision": "year", "status": "found",
                        "source_id": sid, "evidence": ev, "confidence": "medium",
                        "notes": note,
                    })
                else:
                    m3_rows.append({
                        "product_id": pid, "iso3": "BEN", "milestone_code": "M3",
                        "date": "", "date_precision": "", "status": "not_found",
                        "source_id": "ben_abmed_register_2026_12_30", "evidence": "", "confidence": "medium",
                        "notes": "No matching entry returned by ABMed live register keyword searches (2026-12-30).",
                    })
            elif iso == "SLE":
                if pid == "rotarix":
                    m3_rows.append({
                        "product_id": "rotarix", "iso3": "SLE", "milestone_code": "M3",
                        "date": "2022-04-08", "date_precision": "day", "status": "found",
                        "source_id": "sle_pbsl_regprods_2026_12_30",
                        "evidence": "263 Rotarix Vaccine Rotarix R1X4414 Strain (Live Human Attenuated)/106 Median Cell Culture Infective Dose 1 dose contain human rotavirus RIx4414 strain in not less than 106CCID50 Glaxo Smith Kline Biologicals Rixensart, Belgium PBSL-04- 22/VAC/0001/GSK 8th April, 2022",
                        "confidence": "high",
                        "notes": "PBSL pb-regprods-alleopathics.pdf p.41 (2021-2022 snapshot only; carries upper_bound).",
                    })
                    vax_caveats.append({
                        "product_id": "rotarix", "iso3": "SLE", "milestone_code": "M3",
                        "caveat": "upper_bound", "segments": "",
                        "reason": "PBSL registered-products PDFs cover 2021-2022 only (floor_year=2021); Sierra Leone introduced Rotarix in March 2014, so an earlier registration existed.",
                    })
                elif pid == "typbar_tcv":
                    m3_rows.append({
                        "product_id": "typbar_tcv", "iso3": "SLE", "milestone_code": "M3",
                        "date": "", "date_precision": "", "status": "not_found",
                        "source_id": "sle_pbsl_regprods_2026_12_30",
                        "evidence": "006 Typhoid Conjugate Vaccine (Monovalent)- [TYPHIBEV] Typhoid vi Polysaccharide Conjugate - 25µg Biological E. Limited ... PBSL-11-21/VAC/0006/BEL 18th November, 2021",
                        "confidence": "medium",
                        "notes": "PBSL biologicals PDF lists TYPHIBEV (Biological E Vi-CRM197), a separate WHO-PQ product excluded from typbar_tcv (Bharat Biotech).",
                    })
                else:
                    m3_rows.append({
                        "product_id": pid, "iso3": "SLE", "milestone_code": "M3",
                        "date": "", "date_precision": "", "status": "not_found",
                        "source_id": "sle_pbsl_regprods_2026_12_30", "evidence": "", "confidence": "medium",
                        "notes": "Not listed in PBSL pb-regprods-biologicals.pdf or pb-regprods-alleopathics.pdf (2021-2022 snapshot).",
                    })
            elif iso == "MLI":
                m3_rows.append({
                    "product_id": pid, "iso3": "MLI", "milestone_code": "M3",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": "mli_dpm_nomenclature_2026_12_30", "evidence": "", "confidence": "medium",
                    "notes": "Not listed in Mali DPM Nomenclature_2024.csv (2,758 rows; includes only legacy vaccines such as TYPHIM Vi, HEXAXIM, STAMARIL, VAXIGRIP).",
                })
            else:
                reason = (
                    "Angola ARMED SPA API returns HTTP 401 Unauthorized without a bearer token on 2026-12-30 (never bypassed)."
                    if iso == "AGO" else
                    "Niger ANRP Nomenclature-2024.pdf (74.2 MB, 86 pp) is scanned image-only (0 text chars via pypdf) with no CSV export."
                )
                m3_rows.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": "vax_register_unavailable_2026_12_22", "evidence": "", "confidence": "low",
                    "notes": reason,
                })
    upsert_rows(REPO / "data/extracted/m3_from_registers.csv", MS_FIELDS, m3_rows, lambda r: (r["product_id"], r["iso3"], r["milestone_code"]))

    # 3. UNICEF Gavi shipments M4/M5 (matching build_m4_m5.py verbatim; maps both 'Niger' and 'Niger (the)')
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

    # 4. Curated M6 events (11 verified primary-source vaccine introductions across AGO, BEN, MLI, NER, SLE)
    ev_path = REPO / "data/reference/m6_events.csv"
    ev_fields = list(read_csv(ev_path)[0].keys())
    ev_new = [
        {
            "iso3": "AGO", "product_id": "prevenar13", "event": "first_introduction", "date": "2013", "date_precision": "year",
            "source_id": "pmc5932871_ago_pcv13",
            "evidence": "PCV13 was introduced in Angola in 2013 and WHO estimates that the proportion of newborns who received three vaccine doses has risen from 9% in 2013 to 58% in 2015 and 2016",
            "confidence": "high", "brand_basis": "PCV13 named; Prevenar 13 was the only PCV13 in 2013 (confirmed by UNICEF Gavi PCV13-1 shipments)",
            "notes": "Routine national childhood immunization introduction of Prevenar 13 in Angola in 2013.",
        },
        {
            "iso3": "AGO", "product_id": "rotarix", "event": "first_introduction", "date": "2014-04-28", "date_precision": "day",
            "source_id": "pmc10140870_rota_switch",
            "evidence": "Angola 2014-04-28 ROTARIX (RV1)",
            "confidence": "high", "brand_basis": "Named ROTARIX (RV1) in Mwenda et al. Vaccines 2023 Table 1; corroborated by PMC12197630 and UNICEF Gavi RV1-1 shipments",
            "notes": "Routine national introduction of Rotarix in Angola on 28 April 2014.",
        },
        {
            "iso3": "BEN", "product_id": "prevenar13", "event": "first_introduction", "date": "2011", "date_precision": "year",
            "source_id": "pmc7414647_ben_pcv13",
            "evidence": "In 2011, with the support of Gavi, Benin introduced the single-dose vial (SDV) presentation of the 13-valent pneumococcal conjugate vaccine (PCV13 SDV, Pfizer, New York City, USA) into its Expanded Programme on Immunisation",
            "confidence": "high", "brand_basis": "Named Pfizer 13-valent PCV (Prevenar 13); confirmed by UNICEF Gavi PCV13-1 shipments",
            "notes": "Routine EPI introduction of Prevenar 13 (SDV) in Benin in 2011.",
        },
        {
            "iso3": "BEN", "product_id": "rotavac", "event": "first_introduction", "date": "2019-12-01", "date_precision": "day",
            "source_id": "pmc10140870_rota_switch",
            "evidence": "Benin 2019-12-01 ROTAVAC (RV1)",
            "confidence": "high", "brand_basis": "Named ROTAVAC (RV1) in Mwenda et al. Vaccines 2023 Table 1; corroborated by PMC12390709 ('December 2019') and UNICEF Gavi deliveries from 2019-08-13",
            "notes": "Routine EPI introduction of Rotavac in Benin on 1 December 2019 (whole prequalified life covered in UNICEF Gavi reports).",
        },
        {
            "iso3": "MLI", "product_id": "prevenar13", "event": "first_introduction", "date": "2011-03", "date_precision": "month",
            "source_id": "pmc6727070_mli_pcv13",
            "evidence": "Mali (March, 2011)",
            "confidence": "high", "brand_basis": "PCV13 (Prevenar 13) confirmed by UNICEF Gavi PCV13-1/PCV13-4 shipments; PERCH study reports Mali introduced PCV in March 2011",
            "notes": "Routine national PCV13 introduction in Mali in March 2011.",
        },
        {
            "iso3": "MLI", "product_id": "rotateq", "event": "first_introduction", "date": "2014-01-14", "date_precision": "day",
            "source_id": "pmc10140870_rota_switch",
            "evidence": "Mali 2014-01-14 RotaTeq (RV5)",
            "confidence": "high", "brand_basis": "Named RotaTeq (RV5) in Mwenda et al. Vaccines 2023 Table 1; Mali later switched to Rotasiil in January 2020",
            "notes": "Routine national introduction of RotaTeq in Mali on 14 January 2014 (switched to Rotasiil in January 2020).",
        },
        {
            "iso3": "NER", "product_id": "prevenar13", "event": "first_introduction", "date": "2014", "date_precision": "year",
            "source_id": "pmc6761310_ner_pcv13",
            "evidence": "13-valent pneumococcal conjugate vaccine (PCV13) were introduced into the Niger Expanded Programme on Immunization (EPI) in 2008 and 2014, respectively.",
            "confidence": "high", "brand_basis": "PCV13 named; Prevenar 13 was the only PCV13 in 2014 (confirmed by UNICEF Gavi PCV13 shipments)",
            "notes": "Routine EPI introduction of Prevenar 13 in Niger in 2014.",
        },
        {
            "iso3": "NER", "product_id": "rotarix", "event": "first_introduction", "date": "2014-08-05", "date_precision": "day",
            "source_id": "pmc10140870_rota_switch",
            "evidence": "Niger 2014-08-05 ROTARIX (RV1)",
            "confidence": "high", "brand_basis": "Named ROTARIX (RV1) in Mwenda et al. Vaccines 2023 Table 1; confirmed by UNICEF Gavi RV1-1 shipments",
            "notes": "Routine EPI introduction of Rotarix in Niger on 5 August 2014.",
        },
        {
            "iso3": "SLE", "product_id": "prevenar13", "event": "first_introduction", "date": "2011", "date_precision": "year",
            "source_id": "pmc13238436_sle_pcv",
            "evidence": "In Sierra Leone, the 13-valent pneumococcal conjugate vaccine (PCV13; serotypes 1, 3, 4, 5, 6A, 6B, 7F, 9V, 14, 18C, 19A, 19F, and 23F) was introduced in 2011 through the Expanded Program on Immunization (EPI)",
            "confidence": "high", "brand_basis": "PCV13 named; Prevenar 13 was the only PCV13 in 2011 (confirmed by UNICEF Gavi PCV13 shipments)",
            "notes": "Routine EPI introduction of Prevenar 13 in Sierra Leone in 2011.",
        },
        {
            "iso3": "SLE", "product_id": "rotarix", "event": "first_introduction", "date": "2014-03-28", "date_precision": "day",
            "source_id": "pmc10140870_rota_switch",
            "evidence": "Sierra Leone 2014-03-28 ROTARIX (RV1)",
            "confidence": "high", "brand_basis": "Named ROTARIX (RV1) in Mwenda et al. Vaccines 2023 Table 1; confirmed by UNICEF Gavi RV1-1 shipments",
            "notes": "Routine EPI introduction of Rotarix in Sierra Leone on 28 March 2014.",
        },
        {
            "iso3": "SLE", "product_id": "gardasil4", "event": "first_introduction", "date": "2022-10-03", "date_precision": "day",
            "source_id": "gavi_2022_sle_hpv",
            "evidence": "Freetown, Sierra Leone, 3 October 2022 – In a move to protect adolescent girls from cervical cancer, the Government of Sierra Leone today introduced the Human Papilloma Virus (HPV) vaccine to the routine immunisation schedule",
            "confidence": "high", "brand_basis": "UNICEF Gavi HPV shipments to Sierra Leone from 2021-08-10 are HPV4 (Gardasil 4)",
            "notes": "Routine national HPV vaccination launch in Sierra Leone on 3 October 2022 targeting 153,991 10-year-old girls.",
        },
        {
            "iso3": "MLI", "product_id": "gardasil4", "event": "first_introduction", "date": "2024", "date_precision": "year",
            "source_id": "who_intro_raw",
            "evidence": 'WHO vaccine introduction export: Mali, "HPV (Human papillomavirus) vaccine", first year marked "Yes": 2024',
            "confidence": "medium", "brand_basis": "Inferred: every HPV shipment to Mali in UNICEF Gavi reports is HPV4-1 (Gardasil 4)",
            "notes": "Routine national HPV introduction in Mali in 2024 (WHO intro export).",
        },
        {
            "iso3": "BEN", "product_id": "menafrivac", "event": "first_introduction", "date": "2022", "date_precision": "year",
            "source_id": "who_intro_raw",
            "evidence": 'WHO vaccine introduction export: Benin, "Meningococcal meningitis vaccines (any strain)", first year marked "Yes": 2022',
            "confidence": "medium", "brand_basis": "MenAfriVac is the only prequalified meningococcal A conjugate vaccine; routine MenA shipments to Benin start 2020-08-04",
            "notes": "Routine EPI introduction of MenAfriVac in Benin in 2022 (consistent with BFA/GHA/CIV rule for routine MenA).",
        },
        {
            "iso3": "MLI", "product_id": "menafrivac", "event": "first_introduction", "date": "2017", "date_precision": "year",
            "source_id": "who_intro_raw",
            "evidence": 'WHO vaccine introduction export: Mali, "Meningococcal meningitis vaccines (any strain)", first year marked "Yes": 2017',
            "confidence": "medium", "brand_basis": "MenAfriVac is the only prequalified meningococcal A conjugate vaccine; routine MenA shipments to Mali start 2016-07-30",
            "notes": "Routine EPI introduction of MenAfriVac in Mali in 2017 (earlier 2010 mass campaign is not dated as routine M6, consistent with BFA).",
        },
        {
            "iso3": "NER", "product_id": "menafrivac", "event": "first_introduction", "date": "2017", "date_precision": "year",
            "source_id": "who_intro_raw",
            "evidence": 'WHO vaccine introduction export: Niger, "Meningococcal meningitis vaccines (any strain)", first year marked "Yes": 2017',
            "confidence": "medium", "brand_basis": "MenAfriVac is the only prequalified meningococcal A conjugate vaccine; routine MenA shipments to Niger start 2017-06-20",
            "notes": "Routine EPI introduction of MenAfriVac in Niger in 2017 (earlier 2010-2011 mass campaign is not dated as routine M6, consistent with BFA).",
        },
        {
            "iso3": "BEN", "product_id": "mosquirix", "event": "first_introduction", "date": "2024", "date_precision": "year",
            "source_id": "who_intro_raw",
            "evidence": 'WHO vaccine introduction export: Benin, "Malaria vaccine", first partial year marked "Yes (P)": 2024',
            "confidence": "medium", "brand_basis": "Inferred: every malaria vaccine shipment to Benin in 2024-2026 is RTS/AS01 (Mosquirix, first delivered 2024-01-15)",
            "notes": "Phased routine introduction of RTS,S/AS01 (Mosquirix) in Benin in 2024.",
        },
        {
            "iso3": "NER", "product_id": "mosquirix", "event": "first_introduction", "date": "2024", "date_precision": "year",
            "source_id": "who_intro_raw",
            "evidence": 'WHO vaccine introduction export: Niger, "Malaria vaccine", first partial year marked "Yes (P)": 2024',
            "confidence": "medium", "brand_basis": "Inferred: every malaria vaccine shipment to Niger in 2023-2026 is RTS/AS01 (Mosquirix, first delivered 2023-12-06)",
            "notes": "Phased routine introduction of RTS,S/AS01 (Mosquirix) in Niger in 2024.",
        },
        {
            "iso3": "SLE", "product_id": "mosquirix", "event": "first_introduction", "date": "2024", "date_precision": "year",
            "source_id": "who_intro_raw",
            "evidence": 'WHO vaccine introduction export: Sierra Leone, "Malaria vaccine", first partial year marked "Yes (P)": 2024',
            "confidence": "medium", "brand_basis": "Inferred: every malaria vaccine shipment to Sierra Leone in 2023-2026 is RTS/AS01 (Mosquirix, first delivered 2023-12-18)",
            "notes": "Phased routine introduction of RTS,S/AS01 (Mosquirix) in Sierra Leone in 2024.",
        },
        {
            "iso3": "MLI", "product_id": "r21", "event": "first_introduction", "date": "2025", "date_precision": "year",
            "source_id": "who_intro_raw",
            "evidence": 'WHO vaccine introduction export: Mali, "Malaria vaccine", first partial year marked "Yes (P)": 2025',
            "confidence": "medium", "brand_basis": "Inferred: every malaria vaccine shipment to Mali in 2025-2026 is R21/Matrix-M (first delivered 2025-03-13)",
            "notes": "Phased routine hybrid introduction of R21/Matrix-M in Mali in 2025.",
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

    # 1. Global Fund PQR (M4/M5 + prices) from archived 2026-12-29 snapshot
    pqr_gz = REPO / f"sources/medicines/{BULK_TAG}/gf_pqr_transactions.csv.gz"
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

    gf_m_fields = ["iso3", "product_id", "match_basis", "transaction", "product", "description", "manufacturer", "grant", "purchase_order_date", "scheduled_delivery_date", "actual_delivery_date", "status"]
    upsert_rows(REPO / "data/medicines/extracted/gf_matched_transactions.csv", gf_m_fields, [{f: t.get(f, "") for f in gf_m_fields} for t in wave_tx], lambda r: (r["iso3"], r["transaction"]))

    tx_fields = ["product_id", "iso3", "transaction", "presentation", "pack", "units_per_pack", "unit", "packs", "pack_price_usd", "unit_price_usd", "total_cost_usd", "units", "purchase_order_date", "actual_delivery_date", "manufacturer", "supplier", "grant", "freight", "invoice_currency", "status", "flag"]
    upsert_rows(REPO / "data/medicines/prices/transactions.csv", tx_fields, wave_tx, lambda r: (r["iso3"], r["transaction"]))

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

    # 2. Curated medicine M3 from BEN ABMed (clean per-snapshot verbatim quotes), MLI DPM CSV (upper_bound), SLE PBSL PDF (upper_bound)
    m3_curated = {
        ("as_inj", "BEN"): ("2012", "year", "ben_abmed_artesun_2026_12_30", "ARTESUN 60 60mg poudre pour préparation injectable B/1 ARTESUNATE GUILIN PHARMACEUTICAL Co., LTD. Chine 819.94 6677/12 2022-02-28 Voir", False, "Earliest injectable artesunate in Benin ABMed (expired rows retained, legacy /YY rho=0.9189)."),
        ("pyras", "BEN"): ("2016", "year", "ben_abmed_pyramax_2026_12_30", "PYRAMAX 180mg+60mg Comprimé B/90 ARTESUNATE + PYRONARIDINE SHIN POONG PHARMACEUTICAL CO., LTD Corée 23024.09 AMM_2016_129 2026-07-29 Voir", False, "Benin ABMed register (also granules AMM_2016_357, 2016); exp 2026-07-29 confirms renewal kept 2016 issue year."),
        ("tld", "BEN"): ("2018", "year", "ben_abmed_acriptega_2026_12_30", "ACRIPTEGA 50mg+300mg+300mg Comprimé B/30 DOLUTEGRAVIR + LAMIVUDINE + TENOFOVIR MYLAN LABORATORIES LIMITED, Inde 5930 AMM_2018_3730 2027-02-28 Voir", False, "Earliest TLD in Benin ABMed (also Hetero AMM_2018_4008, 2018)."),
        ("dtg50", "BEN"): ("2020", "year", "ben_abmed_dtg_2026_12_30", "DOLUTEGRAVIR 50mg Comprimé pelliculé B/30 DOLUTEGRAVIR STRIDES PHARMA SCIENCE LTD.. Inde 5247.66 AMM_2020_8374 2026-10-31 Voir", False, "Earliest single-agent dolutegravir 50mg in Benin ABMed (also B/90 AMM_2020_8380, 2020)."),
        ("as_inj", "MLI"): ("2017", "year", "mli_dpm_nomenclature_2026_12_30", "ARTEGEN 60 mg poudre pour solution injectable | Artésunate | GENERIC HEALTH CARE PRIVATE LIMITED, INDIA | visa 2017-001909 (valid 30/11/2027)", True, "Earliest injectable artesunate in Mali DPM Nomenclature_2024.csv (lapsed_dropped=true -> upper_bound)."),
        ("tld", "MLI"): ("2024", "year", "mli_dpm_nomenclature_2026_12_30", "DOLUTEGRAVIR (sodium) / LAMIVUDINE / TENOFOVIR DISOPROXIL FUMARATE, 50 mg/300 mg/300 mg, comprimé pelliculé, boîte de 30. | CELLTRION PHARM. INC., Republic of Korea. | visa 2024-0000868 (valid 15/04/2029)", True, "Earliest TLD in Mali DPM Nomenclature_2024.csv (also Aurobindo 2024-0001364; lapsed_dropped=true -> upper_bound)."),
        ("as_inj", "SLE"): ("2021-11-19", "day", "sle_pbsl_regprods_2026_12_30", "220 ARTESUN 30 Artesunate - 30mg Guilin Pharmaceutical Co. Ltd, 43 Qildian Road Ruilin 541004, Guangxi, China PBSL-11-21/ALO/0027/GUI 19th November, 2021", True, "Earliest injectable artesunate in PBSL allopathics PDF (also ARTESUN 60/120 same day; floor_year=2021 -> upper_bound)."),
        ("dtg50", "SLE"): ("2022-04-08", "day", "sle_pbsl_regprods_2026_12_30", "262 Tivicay Dolutegravir Sodium - 50mg Glaxo Operations UK Limted, Ware, SG120DJ, United Kingdom PBSL-04- 22/ALO/0002/GSK 8th April, 2022", True, "PBSL allopathics PDF p.41 (floor_year=2021 -> upper_bound)."),
    }

    # 3. WHO TB notifications (DEC-2026-12-28-08: >=10 patients for national_programme)
    tb_raw = list(csv.DictReader((REPO / f"sources/medicines/{BULK_TAG}/who_tb_notifications.csv").open(encoding="utf-8-sig")))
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

    # 4. Curated WMR policy adoption (verified across archived WMR 2013, 2014, 2016-2025 PDFs).
    # The last value is the reason for an upper_bound caveat, or "" for none (matching extract_wave3b.py).
    listed_no_year = "Already recommended in WMR 2014 (policy 2013) with no adoption year in the country profile; policy adoption may be earlier."
    wmr_map = {
        ("as_inj", "AGO"): ("2013", "med_who_wmr_2014", "WMR 2014 p.200 (policy 2013): Angola AL AL AS; QN SP(IPT) - (country profile p.84 adoption year blank; WMR 2013 p.131 listed QN 2006).", listed_no_year),
        ("as_inj", "BEN"): ("2013", "med_who_wmr_2014", "WMR 2014 p.200 (policy 2013): Benin AL AL AS; QN SP(IPT) - (country profile p.89 adoption year blank; WMR 2013 p.136 listed QN 2004).", listed_no_year),
        ("as_inj", "NER"): ("2013", "med_who_wmr_2014", "WMR 2014 p.200 (policy 2013): Niger AL AL AS; QN SP(IPT) - (country profile p.144 adoption year blank; WMR 2013 p.192 listed QN 2005).", listed_no_year),
        ("as_inj", "SLE"): ("2013", "med_who_wmr_2014", "WMR 2014 p.200 (policy 2013): Sierra Leone AS+AQ AL; AS+AQ AS; AM; QN SP(IPT) - (country profile p.157 adoption year blank; WMR 2013 p.205 listed AM; QN 2004).", listed_no_year),
        ("as_inj", "MLI"): ("2019", "med_who_wmr_2020", "WMR 2020 p.210 (policy 2019): Mali AL AL AS SP(IPT) - (WMR 2013 p.183, 2014 p.135, 2016-2019 all listed QN; clean switch to AS in 2019, kept through WMR 2025).", ""),
    }

    med_extra_ms: list[dict] = []
    med_extra_cav: list[dict] = []
    gf_bound = "The Global Fund file shows only orders it financed; another buyer (the United States programme, the government or a donation) may have ordered or delivered earlier."
    for pid in med_prods:
        floor = floors[pid]
        for iso in WAVE_ISOS:
            # M3
            if (pid, iso) in m3_curated:
                d, prec, sid, ev, is_ub, note = m3_curated[(pid, iso)]
                med_extra_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "date": d, "date_precision": prec, "status": "found",
                    "source_id": sid, "evidence": ev, "confidence": "high" if prec == "day" else "medium",
                    "notes": note,
                })
                if is_ub:
                    reason = (
                        "Mali DPM Nomenclature_2024.csv has sparse years (2019=32, 2022=15, 2023=17) and a 2011 floor; earlier lapsed registrations may be absent (DEC-2026-12-28-07)."
                        if iso == "MLI" else
                        "Sierra Leone PBSL allopathics PDF covers 2021-2022 only (floor_year=2021); earlier registrations may have existed."
                    )
                    med_extra_cav.append({
                        "product_id": pid, "iso3": iso, "milestone_code": "M3",
                        "caveat": "upper_bound", "segments": "", "reason": reason,
                    })
            else:
                if iso == "AGO":
                    sid, note = f"med_who_crp_{SRC_TAG}", "Angola ARMED SPA API returns HTTP 401 Unauthorized without a bearer token (never bypassed); not listed in WHO CRP."
                elif iso == "NER":
                    sid, note = f"med_who_crp_{SRC_TAG}", "Niger ANRP Nomenclature-2024.pdf (74.2 MB, 86 pp) is scanned image-only (0 text chars); not listed in WHO CRP."
                elif iso == "BEN":
                    sid, note = "ben_abmed_register_2026_12_30", "No matching entry in ABMed live register searches; not listed in WHO CRP."
                elif iso == "MLI":
                    sid, note = "mli_dpm_nomenclature_2026_12_30", "Not listed in Mali DPM Nomenclature_2024.csv; not a tracked product in WHO CRP."
                else:
                    sid, note = "sle_pbsl_regprods_2026_12_30", "Not listed in PBSL allopathics PDF (2021-2022 snapshot); not a tracked product in WHO CRP."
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
                        "notes": f"No Global Fund-financed {label} of this product reported for {iso} in PQR snapshot {BULK_TAG}.",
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

            # M6 (WHO TB notifications or WMR policy — matching corrected extract_wave3b.py and build_medicines.py)
            if pid in TB_VARS:
                mine_tb = sorted(tb_by.get((pid, iso), []))
                var, label = TB_VARS[pid]
                counts = {y: int(tx) for y, u, tx in mine_tb if tx.isdigit() and int(tx) > 0}
                enough = [y for y in sorted(counts) if counts[y] >= TB_THRESHOLD]
                # As in build_medicines.py & extract_wave3b.py: a "yes" counts unless WHO's file gives 0 patients for that year.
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
    by_iso: dict[str, list[tuple[int, int]]] = collections.defaultdict(list)
    with (REPO / f"sources/diagnostics/{BULK_TAG}/who_tb_labs.csv").open(encoding="utf-8", errors="replace") as f:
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

    pqr_gz = REPO / f"sources/medicines/{BULK_TAG}/gf_pqr_transactions.csv.gz"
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
            # M3 (WHO PQ IVD CRP hit: BEN oraquick_hiv_st 2026-10-09, AMM_2026_23294)
            if (pid, iso) == ("oraquick_hiv_st", "BEN"):
                dx_ms.append({
                    "product_id": "oraquick_hiv_st", "iso3": "BEN", "milestone_code": "M3",
                    "date": "2026-10-09", "date_precision": "day", "status": "found",
                    "source_id": f"dx_who_crp_ivd_{SRC_TAG}",
                    "evidence": "0159-055-01 | Oraquick HIV Self Test | OraSure Technologies, Inc. | Benin | AFRO | 09/10/2026 | AMM_2026_23294 | sheet 'All product registrations' row 17",
                    "confidence": "medium",
                    "notes": "WHO PQ IVD Collaborative Registration Procedure date (dd/mm/yyyy confirmed across 2026 rows); carries upper_bound caveat.",
                })
                dx_cav.append({
                    "product_id": "oraquick_hiv_st", "iso3": "BEN", "milestone_code": "M3",
                    "caveat": "upper_bound", "segments": "",
                    "reason": "Earliest registration recorded through WHO PQ IVD CRP; an earlier national registration outside CRP cannot be ruled out.",
                })
            else:
                sid = "sle_pbsl_devices_2026_12_30" if iso == "SLE" else f"dx_who_crp_ivd_{SRC_TAG}"
                note = (
                    "Not listed in PBSL pb-regprods-devices.pdf (5 pp, contains Determine TB LAM Ag and Bioline Oncho only) or WHO PQ CRP IVDs."
                    if iso == "SLE" else
                    "No assay-specific dated IVD registration found in WHO PQ CRP IVDs or accessible national portals."
                )
                dx_ms.append({"product_id": pid, "iso3": iso, "milestone_code": "M3", "date": "", "date_precision": "",
                              "status": "not_found", "source_id": sid, "evidence": "", "confidence": "low", "notes": note})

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

            # M6 (all 5 Wave 3C countries have clean post-2011 WHO TB labs xpert_mtb_rif starts!)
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
    bio_cav: list[dict] = []
    for pid in bio_prods:
        for iso in WAVE_ISOS:
            # M3
            if (pid, iso) == ("insulin_glargine", "BEN"):
                bio_ms.append({
                    "product_id": "insulin_glargine", "iso3": "BEN", "milestone_code": "M3",
                    "date": "2015", "date_precision": "year", "status": "found",
                    "source_id": "ben_abmed_glargine_2026_12_30",
                    "evidence": "BASALOG 100UI/mL Solution injectable en flacon B/1x3 mL INSULINE GLARGINE D'ORIGINE ADNR BIOCON Inde 4591.69 10142/15 2020-03-31 Voir",
                    "confidence": "medium",
                    "notes": "Earliest insulin glargine in Benin ABMed register (also B/1x10 mL 10144/15, 2015); expired rows retained (lapsed_dropped=false, floor_year=1999).",
                })
            elif (pid, iso) == ("rituximab", "SLE"):
                bio_ms.append({
                    "product_id": "rituximab", "iso3": "SLE", "milestone_code": "M3",
                    "date": "2022-12-15", "date_precision": "day", "status": "found",
                    "source_id": "sle_pbsl_regprods_2026_12_30",
                    "evidence": "022 Mabthera (1) Rituximab (1) 500mg/50ml Roche Diagnostics GmbH, Mannheim, Germany PBSL-12-22/ALL/0141/ROC 15th December, 2022",
                    "confidence": "high",
                    "notes": "PBSL allopathics PDF p.3 (IV 500mg/50ml); truncated floor_year=2021 -> upper_bound.",
                })
                bio_cav.append({
                    "product_id": "rituximab", "iso3": "SLE", "milestone_code": "M3",
                    "caveat": "upper_bound", "segments": "",
                    "reason": "PBSL allopathics PDF covers 2021-2022 only (floor_year=2021); earlier registrations may have existed.",
                })
            elif (pid, iso) == ("trastuzumab", "SLE"):
                bio_ms.append({
                    "product_id": "trastuzumab", "iso3": "SLE", "milestone_code": "M3",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": "sle_pbsl_regprods_2026_12_30",
                    "evidence": "018 Herceptin Trastuzumab - 600mg/5ml F. Hoffmann-La Roche Ltd, Wurmisweg, Kaiseraugst, Switzerland PBSL-12-22/ALL/0148/ROC 15th December, 2022",
                    "confidence": "medium",
                    "notes": "PBSL lists Herceptin 600mg/5ml SC only, excluded from IV trastuzumab consistent with DEC-2026-12-28-01.",
                })
            else:
                bio_ms.append({
                    "product_id": pid, "iso3": iso, "milestone_code": "M3",
                    "date": "", "date_precision": "", "status": "not_found",
                    "source_id": f"bio_who_wla_crp_{SRC_TAG}", "evidence": "", "confidence": "low",
                    "notes": "No dated single-agent biologic registration in WHO WLA-CRP or accessible public NRA register.",
                })
            # M4 & M5
            for code in ("M4", "M5"):
                bio_ms.append({"product_id": pid, "iso3": iso, "milestone_code": code, "date": "", "date_precision": "",
                               "status": "not_applicable", "source_id": "", "evidence": "", "confidence": "high",
                               "notes": "No global pooled donor procurement feed (Global Fund/Gavi) covers oncology/diabetes biologics."})
            # M6
            bio_ms.append({"product_id": pid, "iso3": iso, "milestone_code": "M6", "date": "", "date_precision": "",
                           "status": "not_found", "source_id": "", "evidence": "", "confidence": "low",
                           "notes": "Public-sector national formulary/reimbursement introduction date not yet archived from primary national sources."})
    upsert_rows(REPO / "data/biologics/reference/extra_milestones.csv", MS_FIELDS, bio_ms, lambda r: (r["product_id"], r["iso3"], r["milestone_code"]))
    if bio_cav:
        cav_path = REPO / "data/biologics/reference/extra_caveats.csv"
        upsert_rows(cav_path, CAV_FIELDS, bio_cav, lambda r: (r["product_id"], r["iso3"], r["milestone_code"], r["caveat"]))


def main() -> int:
    n_manifest = update_manifest()
    print(f"sources/manifest.csv: +{n_manifest} new archived snapshot entries")
    update_sources_tables()
    update_vaccines()
    update_medicines()
    update_diagnostics()
    update_biologics()
    print("Wave 3C extraction complete across all 4 modalities.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
