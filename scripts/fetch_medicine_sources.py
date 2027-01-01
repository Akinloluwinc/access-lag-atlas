"""Download the raw public files behind the medicines slice.

Saves, under sources/medicines/<date>/:
  gf_pqr_transactions.csv.gz        Global Fund Price & Quality Reporting, every
                                    reported transaction (about 100 MB as CSV; stored
                                    gzip-compressed, the bytes inside are untouched)
  who_crp_registered_products.xlsx  WHO list of national registrations made through
                                    the collaborative registration procedure
  who_pq_medicines.csv              WHO prequalified finished pharmaceutical products
  drugsfda.zip                      FDA Drugs@FDA data files
  ema_medicines.xlsx                EMA table of all centrally assessed medicines
  bfa_products.html.gz              Burkina Faso regulator's list of authorised
                                    health products (one large page, stored gzipped)
  who_tb_notifications.csv          WHO global TB database, case notifications (holds
                                    each country's yearly answer on whether patients
                                    had been started on bedaquiline, delamanid or a
                                    pretomanid regimen)
  who_tb_dictionary.csv             WHO's definitions of the variables in that file
  web/ghsc_psm_zambia_tld_2019.html, web/urama_2020_nigeria_first_line.html,
  web/nabitaka_2020_uganda_dtg_pilot.xml
                                    pages and an open-access article that date the
                                    start of the dolutegravir roll-out in Zambia,
                                    Nigeria and Uganda
  web/chai_lenacapavir_market_update_2026.html, web/global_fund_lenacapavir_update_2026_04_14.html,
  web/eatg_zambia_cabotegravir_2024.html, web/msf_cabotegravir_2024.html
                                    announcements that date the first deliveries and
                                    launches of the two long-acting injectables
  who_wmr_2013.pdf, who_wmr_2014.pdf
                                    WHO World Malaria Reports whose country profiles give
                                    the severe-malaria treatment policy and the year adopted
                                    (read by scripts/extract_wmr_policy.py)
  web/*.xml (four open-access articles, from Europe PMC) and
  web/pmi_nigeria_malaria_profile_2023.pdf
                                    sources for hand-entered first-use dates of the malaria
                                    medicines and the dolutegravir tablets
  web/ema_pyramax_news.html         EMA news item on its opinion on Pyramax, a medicine
                                    assessed for use outside the EU and so not in the
                                    EMA table

  who_wmr_<edition>_drug_policy_annex.pdf (editions 2016 to 2025)
                                    the pages of each World Malaria Report that carry the
                                    annex table "Antimalarial drug policy" (what every
                                    country recommends for uncomplicated and severe malaria
                                    in the year before the edition), cut from the full
                                    report (read by scripts/extract_wmr_drug_policy.py)
  web/prepwatch_cabotegravir_supply.html, web/allafrica_rwanda_cabotegravir_2026_03_31.html,
  web/observer_uganda_cabotegravir_2024_09_18.html, web/icap_mozambique_cabotegravir_2026.html,
  web/allafrica_rwanda_lenacapavir_2026_11_04.html, web/allafrica_rwanda_lenacapavir_2026_12_09.html,
  web/gilead_lenacapavir_access_2026_12.html
                                    pages that date the first use of the two long-acting
                                    injectables in Nigeria, Rwanda, Uganda and Mozambique,
                                    and the list of countries that have lenacapavir
  web/bmc_infect_dis_2026_zambia_dst.html, web/malaria_journal_2025_burkina_mft_cost.xml,
  web/bmjgh_2025_west_africa_dtg.xml, web/sage_2026_tanzania_paediatric_dtg.xml,
  web/sage_2026_ghana_dtg_review.xml, web/chai_paediatric_dtg_2021_10_04.html,
  web/europepmc_ppr955732_nigeria_paediatric_dtg.json
                                    articles and a news item behind first-use dates added
                                    on 2026-12-19 (pretomanid regimen in Zambia, pyronaridine-
                                    artesunate in Burkina Faso, dolutegravir tablets)
  web/*lenacapavir* in the snapshot of 2027-01-01 (17 files)
                                    WHO, the Global Fund, CHAI, the governments of South
                                    Africa and Benin, and national newspapers: pages that
                                    date the registration, arrival or first use of
                                    lenacapavir in twelve countries

Every file is logged in sources/manifest.csv. For the two gzipped files the
manifest row describes the stored .gz file, and its content_type field also gives
the size and SHA-256 of the bytes as they were received. The same holds for the
World Malaria Report annexes: the stored file holds only the annex pages, and the
manifest row also gives the size and SHA-256 of the full report as received.

The Global Fund export is slow: allow ten minutes.

Usage: python3 scripts/fetch_medicine_sources.py [name ...] [--date YYYY-MM-DD] [--refresh]
       names: gf who_crp who_pq fda ema bfa who_tb who_tb_dictionary zmb_tld nga_tld uga_tld
              len_chai len_gf cab_zmb cab_msf wmr2013 wmr2014
              cod_as gha_pyras nga_dtg moz_pdtg nga_pmi ema_pyramax
              cab_nga cab_rwa cab_uga cab_moz len_rwa_arrival len_rwa_start len_gilead
              zmb_bpalm bfa_pyras wa_dtg tza_pdtg gha_dtg nga_pdtg pdtg_chai
              len_zmb_reg len_gf_story len_chai_memo len_chai_flash len_nga_launch len_zwe_launch
              len_uga_arrival len_uga_launch len_moz_launch len_zaf_arrival len_zaf_start
              len_ben_launch len_mwi_reg len_mwi_start len_bra_reg len_nam_reg len_tha_start
              wmr_policy_2016 ... wmr_policy_2025 (default: all)

Needs pypdf for the World Malaria Report annexes.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import time
import urllib.error
import urllib.request

from atlas_fetch import MANIFEST_FIELDS, SOURCES, USER_AGENT, _read_manifest, _write_manifest, REPO, fetch, today, utc_now

NCBI = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id="  # open-access full text as XML
FILES = {
    "gf": ("gf_pqr_transactions.csv.gz",
           "https://insights.theglobalfund.org/t/Public/views/PriceQualityReportingTransactionSummary/TransactionSummary.csv",
           True, 900),
    "who_crp": ("who_crp_registered_products.xlsx",
                "https://cdn.who.int/media/docs/default-source/medicines/regulatory-updates/fpi/pq-crp-registered-products.xlsx",
                False, 180),
    "who_pq": ("who_pq_medicines.csv",
               "https://extranet.who.int/prequal/medicines/prequalified/finished-pharmaceutical-products/export?page&_format=csv",
               False, 180),
    "fda": ("drugsfda.zip", "https://www.fda.gov/media/89850/download", False, 300),
    "ema": ("ema_medicines.xlsx",
            "https://www.ema.europa.eu/en/documents/report/medicines-output-medicines-report_en.xlsx", False, 180),
    "bfa": ("bfa_products.html.gz",
            "https://fasofda.bf/fr/appGestion/listeDonnees/Nomenclature%20-%20Produit%20de%20sant%C3%A9/", True, 300),
    "who_tb": ("who_tb_notifications.csv", "https://extranet.who.int/tme/generateCSV.asp?ds=notifications", False, 300),
    "who_tb_dictionary": ("who_tb_dictionary.csv", "https://extranet.who.int/tme/generateCSV.asp?ds=dictionary", False, 180),
    "zmb_tld": ("web/ghsc_psm_zambia_tld_2019.html",
                "https://www.ghsupplychain.org/news/ensuring-smooth-transition-tld-treatment-zambians-living-hiv", False, 120),
    "nga_tld": ("web/urama_2020_nigeria_first_line.html",
                "https://remedypublications.com/american-journal-of-medicine-and-public-health-abstract.php?aid=6208", False, 120),
    "uga_tld": ("web/nabitaka_2020_uganda_dtg_pilot.xml",
                "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC7252626/fullTextXML", False, 120),
    "len_chai": ("web/chai_lenacapavir_market_update_2026.html",
                 "https://www.clintonhealthaccess.org/report/lenacapavir-prep-flash-market-update/", False, 120),
    "len_gf": ("web/global_fund_lenacapavir_update_2026_04_14.html",
               "https://www.theglobalfund.org/en/updates/2026/2026-04-14-us-global-fund-expand-commitment-long-acting-hiv-prevention-country-rollout-lenacapavir-accelerates/",
               False, 120),
    "cab_zmb": ("web/eatg_zambia_cabotegravir_2024.html",
                "https://www.eatg.org/hiv-news/zambia-is-the-first-country-in-africa-to-roll-out-long-acting-injectable-hiv-prevention/", False, 120),
    "cab_msf": ("web/msf_cabotegravir_2024.html",
                "https://msf-sa-press.prezly.com/msf-prepares-to-launch-an-innovative-long-acting-hiv-prevention-program-in-several-african-countries",
                False, 120),
    "wmr2013": ("who_wmr_2013.pdf",
                "https://iris.who.int/server/api/core/bitstreams/3d8b80f2-4982-4d20-881d-bb8ad91da534/content", False, 300),
    "wmr2014": ("who_wmr_2014.pdf",
                "https://iris.who.int/server/api/core/bitstreams/f6e1b68e-fa1a-43b6-b7ff-c1aa4bb3cc16/content", False, 300),
    "cod_as": ("web/malaria_journal_2016_drc_artesunate.xml", "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC4706670/fullTextXML", False, 180),
    "gha_pyras": ("web/frontiers_2026_ghana_pyronaridine.xml", "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC12821887/fullTextXML", False, 180),
    "nga_dtg": ("web/plos_one_2023_nigeria_dtg_early_adopter.xml", "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC10191360/fullTextXML", False, 180),
    "moz_pdtg": ("web/sajhivmed_2024_mozambique_paediatric_dtg.xml", "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC11304402/fullTextXML", False, 180),
    "nga_pmi": ("web/pmi_nigeria_malaria_profile_2023.pdf",
                "https://mesamalaria.org/wp-content/uploads/2025/04/NIGERIA-Malaria-Profile-PMI-FY-2024.pdf", False, 180),
    "ema_pyramax": ("web/ema_pyramax_news.html",
                    "https://www.ema.europa.eu/en/news/european-medicines-agency-recommends-new-anti-malaria-treatment-use-outside-european-union",
                    False, 120),
    "cab_nga": ("web/prepwatch_cabotegravir_supply.html", "https://www.prepwatch.org/cab-supply/", False, 120),
    "cab_rwa": ("web/allafrica_rwanda_cabotegravir_2026_03_31.html", "https://allafrica.com/stories/202603310018.html", False, 120),
    "cab_uga": ("web/observer_uganda_cabotegravir_2024_09_18.html",
                "https://observer.ug/index.php/news/headlines/82473-uganda-rolls-out-hiv-prevention-jabs", False, 120),
    "cab_moz": ("web/icap_mozambique_cabotegravir_2026.html",
                "https://icap.columbia.edu/news-events/with-roll-out-of-revolutionary-new-drug-icap-continues-its-history-of-advancing-hiv-prevention-in-mozambique/",
                False, 120),
    "len_rwa_arrival": ("web/allafrica_rwanda_lenacapavir_2026_11_04.html", "https://allafrica.com/stories/202611050017.html", False, 120),
    "len_rwa_start": ("web/allafrica_rwanda_lenacapavir_2026_12_09.html", "https://allafrica.com/stories/202612090100.html", False, 120),
    "len_gilead": ("web/gilead_lenacapavir_access_2026_12.html",
                   "https://www.gilead.com/responsibility/global-health-and-access/access-in-low--and-middle-income-countries/access-strategy-for-long-acting-prep",
                   False, 120),
    "zmb_bpalm": ("web/bmc_infect_dis_2026_zambia_dst.html", "https://link.springer.com/article/10.1186/s12879-026-15058-9", False, 120),
    "bfa_pyras": ("web/malaria_journal_2025_burkina_mft_cost.xml", NCBI + "12333059", False, 180),
    "wa_dtg": ("web/bmjgh_2025_west_africa_dtg.xml", NCBI + "11749752", False, 180),
    "tza_pdtg": ("web/sage_2026_tanzania_paediatric_dtg.xml", NCBI + "13789169", False, 180),
    "gha_dtg": ("web/sage_2026_ghana_dtg_review.xml", NCBI + "13775501", False, 180),
    "nga_pdtg": ("web/europepmc_ppr955732_nigeria_paediatric_dtg.json",
                 "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=ext_id%3APPR955732%20AND%20src%3APPR&resultType=core&format=json",
                 False, 120),
    "pdtg_chai": ("web/chai_paediatric_dtg_2021_10_04.html",
                  "https://www.clintonhealthaccess.org/blog/new-pediatric-formulation-for-hiv-treatment-hits-the-ground-in-six-african-countries/",
                  False, 120),
    "len_zmb_reg": ("web/who_lenacapavir_zambia_zimbabwe_approval_2025_12_01.html",
                    "https://www.who.int/news/item/01-12-2025-lenacapavir-approved-in-zambia-and-zimbabwe-in-record-time-through-who-collaborative-registration-procedure",
                    False, 120),
    "len_gf_story": ("web/global_fund_lenacapavir_story_2026_09_16.html",
                     "https://www.theglobalfund.org/en/stories/2026/2026-09-16-prevention-breakthrough-historic-hiv-innovation-delivered-unprecedented-speed/",
                     False, 120),
    "len_chai_memo": ("web/chai_lenacapavir_spotlight_memo_2026_05.pdf",
                      "https://www.clintonhealthaccess.org/wp-content/uploads/2026/05/LEN_SpotlightMemo_May2026.pdf", False, 180),
    "len_chai_flash": ("web/chai_lenacapavir_flash_update_2026_05.pdf",
                       "https://www.clintonhealthaccess.org/wp-content/uploads/2026/05/LEN_PrEP_FlashMarketUpdate_May2026.pdf", False, 180),
    "len_nga_launch": ("web/allafrica_nigeria_lenacapavir_2026_03_24.html", "https://allafrica.com/stories/202603250088.html", False, 120),
    "len_zwe_launch": ("web/allafrica_zimbabwe_lenacapavir_2026_02_20.html", "https://allafrica.com/stories/202602200548.html", False, 120),
    "len_uga_arrival": ("web/newvision_uganda_lenacapavir_arrival_2026_02_24.html",
                        "https://www.newvision.co.ug/category/health/uganda-receives-first-19200-doses-of-lenacapa-NV_228696_052026", False, 120),
    "len_uga_launch": ("web/newvision_uganda_lenacapavir_launch_2026_04_17.html",
                       "https://www.newvision.co.ug/category/health/uganda-launches-twice-yearly-injectable-hiv-p-NV_231988_042026", False, 120),
    "len_moz_launch": ("web/allafrica_mozambique_lenacapavir_2026_04_23.html", "https://allafrica.com/stories/202604230584.html", False, 120),
    "len_zaf_arrival": ("web/gov_za_lenacapavir_arrival_2026_04_07.html",
                        "https://www.gov.za/news/media-statements/health-welcomes-arrival-lenacapavir-south-africa-07-apr-2026", False, 120),
    "len_zaf_start": ("web/gov_za_lenacapavir_progress_2026_09_08.html",
                      "https://www.gov.za/news/media-statements/health-reports-progress-lenacapavir-hiv-prevention-programme-08-sep-2026",
                      False, 120),
    "len_ben_launch": ("web/gouv_bj_lenacapavir_2026_12_26.html", "https://www.gouv.bj/article/3814/", False, 120),
    "len_mwi_reg": ("web/nation_malawi_lenacapavir_approval_2025_12_05.html",
                    "https://mwnation.com/malawi-launches-twice-yearly-hiv-jab/", False, 120),
    "len_mwi_start": ("web/nation_malawi_lenacapavir_2026_08_16.html", "https://mwnation.com/2-000-people-get-injectable-prep/", False, 120),
    "len_bra_reg": ("web/agenciagov_brazil_lenacapavir_2026_01_12.html",
                    "https://agenciagov.ebc.com.br/noticias/202601/anvisa-aprova-nova-indicacao-de-medicamento-para-prevencao-do-hiv-1", False, 120),
    "len_nam_reg": ("web/namibian_lenacapavir_2026_01_29.html",
                    "https://www.namibian.com.na/namibia-registers-twice-a-year-hiv-prevention-drug/", False, 120),
    "len_tha_start": ("web/hfocus_thailand_lenacapavir_2026_12_15.html", "https://www.hfocus.org/content/2026/12/40618", False, 120),
}

# World Malaria Reports whose annex "Antimalarial drug policy" is kept (edition: file id in WHO's library).
# Each annex describes the year before the edition.
IRIS = "https://iris.who.int/server/api/core/bitstreams/"
WMR_EDITIONS = {
    "2016": "98afe23b-bdf4-4a72-aef1-7edf95610662",
    "2017": "b4ed5b7e-13db-4d05-8b81-0835c50ec276",
    "2018": "c34e8c3c-8b10-498e-9414-bc68f3662889",
    "2019": "40d72fab-aa6a-4dd8-af3f-4fc1d3a71981",
    "2020": "962919a2-6c47-41d8-83e7-ab7fe7812d69",
    "2021": "82894e5c-5343-49c9-82ca-d497c3890744",
    "2022": "e739203d-5747-46d0-bf6c-ca272978d20c",
    "2023": "5a85508d-27c0-4fab-97d0-08e0ab468ad8",
    "2024": "6cd14c66-a2d6-408e-8f4c-7dbed9c46ae8",
    "2025": "be20b8dc-cbfa-42a6-ad17-7679ceb75360",
}
ANNEX = "antimalarial drug policy"


def fetch_annex(edition: str, dest, timeout: int, refresh: bool) -> bool:
    """Download one World Malaria Report and store only the pages of its drug-policy annex."""
    import pypdf

    url = IRIS + WMR_EDITIONS[edition] + "/content"
    rel = dest.relative_to(REPO).as_posix()
    rows = _read_manifest()
    if not refresh and dest.exists() and any(r["path"] == rel for r in rows):
        print(f"  have  {rel}")
        return True
    try:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            status, ctype = response.status, response.headers.get("Content-Type", "")
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
        print(f"  FAILED {url} -> {type(exc).__name__}: {exc}")
        return False
    reader = pypdf.PdfReader(io.BytesIO(raw))
    keep = []
    for number, page in enumerate(reader.pages):
        text = (page.extract_text() or "").lower()
        # The annex pages carry the title and the table's column heads; the contents page has only the title.
        if ANNEX in text and "uncomplicated" in text:
            keep += [number, number + 1]  # the table can run on to a page without the title
    keep = sorted({n for n in keep if n < len(reader.pages)})
    if not keep:
        print(f"  FAILED {url} -> no page with the annex '{ANNEX}'")
        return False
    writer = pypdf.PdfWriter()
    for number in keep:
        writer.add_page(reader.pages[number])
    buffer = io.BytesIO()
    writer.write(buffer)
    stored = buffer.getvalue()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(stored)
    rows = [r for r in rows if r["path"] != rel]
    pages = ", ".join(str(n + 1) for n in keep)
    rows.append(dict(zip(MANIFEST_FIELDS, [
        rel, url, utc_now(), status, len(stored), hashlib.sha256(stored).hexdigest(),
        f"{ctype} (stored as an excerpt: pages {pages} of the report; as received: {len(raw)} bytes, "
        f"sha256 {hashlib.sha256(raw).hexdigest()})"])))
    _write_manifest(rows)
    print(f"  saved {rel} (pages {pages}; {len(raw):,} bytes received, {len(stored):,} stored)")
    return True


def fetch_gzipped(url: str, dest, timeout: int, refresh: bool) -> bool:
    """Download url, store it gzip-compressed, and log the stored file plus the raw bytes' hash."""
    rel = dest.relative_to(REPO).as_posix()
    rows = _read_manifest()
    if not refresh and dest.exists() and any(r["path"] == rel for r in rows):
        print(f"  have  {rel}")
        return True
    last = ""
    for attempt in range(1, 4):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
                status, ctype = response.status, response.headers.get("Content-Type", "")
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            last = f"{type(exc).__name__}: {exc}"
            time.sleep(5 * attempt)
    else:
        print(f"  FAILED {url} -> {last}")
        return False
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", compresslevel=9, mtime=0) as gz:
        gz.write(raw)
    stored = buffer.getvalue()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(stored)
    rows = [r for r in rows if r["path"] != rel]
    rows.append(dict(zip(MANIFEST_FIELDS, [
        rel, url, utc_now(), status, len(stored), hashlib.sha256(stored).hexdigest(),
        f"{ctype} (stored gzip-compressed; as received: {len(raw)} bytes, sha256 {hashlib.sha256(raw).hexdigest()})"])))
    _write_manifest(rows)
    print(f"  saved {rel} ({len(raw):,} bytes received, {len(stored):,} stored)")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    annexes = {f"wmr_policy_{edition}": edition for edition in WMR_EDITIONS}
    parser.add_argument("names", nargs="*", choices=[*FILES, *annexes, []], help="which files (default: all)")
    parser.add_argument("--date", default=today(), help="snapshot folder name (default: today, UTC)")
    parser.add_argument("--refresh", action="store_true", help="download again even if the file exists")
    args = parser.parse_args()
    out = SOURCES / "medicines" / args.date
    failed = 0
    for name in args.names or [*FILES, *annexes]:
        if name in annexes:
            edition = annexes[name]
            failed += not fetch_annex(edition, out / f"who_wmr_{edition}_drug_policy_annex.pdf", 420, args.refresh)
            continue
        filename, url, gz, timeout = FILES[name]
        if gz:
            failed += not fetch_gzipped(url, out / filename, timeout, args.refresh)
        else:
            failed += fetch(url, out / filename, timeout=timeout, skip_existing=not args.refresh) is None
    print(f"{failed} download(s) failed" if failed else "all downloads succeeded")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
