# Scripts

Run from the repository root with Python 3.10+. The download and WHO-check scripts use the standard library only; the two shipment scripts need `pip install -r requirements.txt` (pdfplumber, openpyxl).

After a change to a curated file, `python3 -m atlas build` is enough: it runs `build_m6.py`, `compute_lags.py`, `build_findings.py`, `compute_med_lags.py` and the price joins. The scripts below are for new downloads.

| Order | Script | What it does |
| --- | --- | --- |
| 1 | `fetch_who_pq.py` | Downloads the two raw WHO prequalified-vaccine CSV exports and the WHO product page of every pilot presentation into `sources/who_pq/<date>/`. |
| 1 | `fetch_unicef_gavi.py` | Downloads every UNICEF Supply Division Gavi shipment report PDF (2016 on) into `sources/unicef_gavi/<date>/`. |
| 1 | `fetch_who_intro.py` | Downloads the WHO immunization data portal's vaccine introduction export into `sources/who_intro/<date>/`. |
| 1 | `fetch_registers.py` | Downloads the full medicines registers of Zimbabwe (MCAZ), Tanzania (TMDA), Nigeria (NAFDAC Greenbook) and Rwanda (Rwanda FDA) into `sources/registers/<ISO3>/<date>/`. The Tanzania server is slow; allow 15 minutes. `fetch_registers.py GHA` only reports whether Ghana's register can be read yet. `fetch_registers.py KEN ETH SEN` downloads the lists of Kenya (Pharmacy and Poisons Board), Ethiopia (EFDA eRIS) and Senegal (ARP), which the medicines slice uses; they are not part of the default run. |
| 1 | `extract_uga_register.py` | Reads Uganda's register PDF editions (downloaded by hand, see below) into `data/extracted/uga_register_<edition>.csv` and compares editions in `data/checks/uga_register_editions.csv`. About 90 seconds for both editions. |
| 1 | `extract_gha_register.py` | Reads the pages of Ghana's register that were printed to PDF by hand into `data/extracted/gha_register_<date>.csv` (one row per detail view) and `data/checks/gha_register_searches.csv` (one row per search result, and which searches found nothing). Logs the PDFs in `sources/manifest.csv`. |
| 2 | `check_registers.py` | Works out whether each register's date is the first registration or the current licence cycle, and lists the pilot vaccines found. Writes `data/checks/register_check.csv` and `data/extracted/register_pilot_vaccines.csv`. |
| 2 | `verify_m2.py` | Compares each WHO prequalification date (M2) in `data/milestones.csv` with the raw WHO files and writes `data/checks/m2_verification.csv`. With `--apply` it raises confidence to `high` where the raw files confirm the date and records conflicts in the notes. It never changes a date. `--only PRODUCT_ID ...` limits `--apply` to the products named, so the hand-written decision notes on other rows stay as they are. |
| 2 | `parse_unicef_gavi.py` | Reads every table row of the shipment PDFs into `data/extracted/unicef_gavi_shipments.csv` (all countries and products). |
| 3 | `build_m3.py` | Turns the register entries of all six countries into registration (M3) rows in `data/extracted/m3_from_registers.csv`, in the `milestones.csv` layout. A renewal date is never written as M3. With `--apply` it appends rows that are not yet in `data/milestones.csv`; it never overwrites a row. Run `check_registers.py` first. |
| 3 | `apply_m3_findings.py` | Checks the hand-curated public-source findings on registration in `data/reference/m3_public_findings.csv` (each with the exact words relied on) against the archived copies of their sources, and writes `data/checks/m3_public_findings_check.csv` and `data/checks/m3_bounds.csv` (earliest and latest possible first-registration date per pair, and whether the regulator's records are still needed). With `--apply` it fills an M3 row from a dated finding and adds bounds to the notes of rows that stay `not_found`. Run `fetch_web_sources.py` first. |
| 3 | `build_m4_m5.py` | Derives first delivery (M5) and Gavi approval year (M4) for every pilot pair and writes `data/extracted/m4_m5_from_shipments.csv` in the `milestones.csv` layout, plus `pilot_shipments.csv` and `who_intro_pilot.csv`. With `--apply` it appends rows that are not yet in `data/milestones.csv`; it never overwrites a row. |
| 1 | `fetch_web_sources.py` | Saves an archived copy of every web page or article in `data/sources.csv` that was read through a web reader (`archived_copy` = `none yet`) into `sources/web/<date>/`, and records the path. Run it from the Lag Atlas environment; `--dry-run` lists what it would fetch. |
| 4 | `build_m6.py` | Builds programme introduction (M6) rows for every pilot pair from the curated launch events in `data/reference/m6_events.csv`, WHO introduction years and the brands seen in the shipment reports. Writes `data/extracted/m6_from_intro.csv` and `data/extracted/m6_roles.csv`; with `--apply` it appends rows that are not yet in `data/milestones.csv`. |
| 5 | `compute_lags.py` | Computes lag segments A to E, the total, and four supplementary segments for every pair, keeping each date's precision as a range, and marks lags that `data/reference/milestone_caveats.csv` makes only a bound. Writes `data/analysis/lags.csv` and `data/analysis/lag_summary.csv`. |
| 6 | `check_pilot.py` | Quality check of the whole dataset: the grid of rows, field rules, sources and their archived copies, roles, caveats, milestone order, first deliveries against the shipment extract, launch years against WHO, hand edits against the script outputs, and an independent recalculation of every lag. Writes `data/checks/pilot_qc.csv`; exits with status 1 if anything is an error. Changes nothing. |
| 7 | `build_findings.py` | Writes the tables behind the findings: `data/analysis/pair_lags.csv` (one row per pair, every segment) and `data/analysis/findings.csv` (medians by product and country, the share of the lag after prequalification, registration and first-dose segments). |
| | `atlas_fetch.py` | Shared download helper. Logs every raw file in `sources/manifest.csv` (URL, retrieval time, size, SHA-256). |

Raw files are archived unmodified so every date can be traced to the bytes it was read from. They are not in this repository: a script that reads one needs it at its path in `sources/manifest.csv` (see [`sources/README.md`](../sources/README.md)). `data/reference/unicef_product_names.csv` records how each UNICEF product label is matched to a pilot product, and why.

## Registration dates from other public sources (Nigeria, Ghana)

Search of 12 December 2026 for the first-registration dates that the two registers do not show. Findings are in `data/reference/m3_public_findings.csv`; `apply_m3_findings.py` confirms every quoted text in the saved source before anything is applied.

- Found: Ghana's authorisation of Mosquirix for the malaria vaccine pilot, May 2018 (WHO; GSK's risk management plan says April to May 2018). It is a special authorisation, not a routine registration, and it came four years before WHO prequalification.
- Found at low confidence: Gardasil in Nigeria, 2009, from journal articles that cite no regulatory record (one says 2008). The date is in `milestones.csv` but an `exclude` caveat keeps it out of the lag figures until NAFDAC's records confirm it. Nigeria's 2023 Gavi application shows the current NAFDAC number (issued 10 July 2023) is not the first registration.
- Narrowed only: NAFDAC's list of vaccines registered in 2016-2018 shows older licences for Synflorix (prefilled syringe, A6-0126, December 2017) and Rotarix (A6-0137, June 2017; A6-0136, July 2017), so both were registered by 2017. The Ghana Food and Drugs Board's register of October 2008 (a copy kept by the Portuguese web archive) lists neither Rotarix, RotaTeq nor any HPV vaccine, so their Ghana registrations came after that.
- Nothing found: Prevenar 13, RotaTeq and Mosquirix in Nigeria; Synflorix in Ghana (in none of the Board's 2008, 2011 or 2012 registers, nor in today's).
- Ghana, from two more editions of the Food and Drugs Board's register that the project owner saved by hand from the Wayback Machine (dated 1 March 2011 and January 2012; stored beside the 2008 edition in `sources/web/2026-12-12/`). The editions print a licence expiry date, not a registration date. The script's `term` checks show that licences run three years (each edition's expiries stop three years after it) and that the 1 March 2011 edition stops at licences issued in about November 2010.
  - Rotarix: first listed in January 2012 with a licence to 1 December 2013, so registered in about December 2010 (expiry less three years; the script's `expiry_less_term` check does the subtraction). Medium confidence; on the editions alone, between December 2010 and January 2012.
  - MenAfriVac: first listed in January 2012 with a licence to 1 February 2014, so registered in about February 2011, on the same reasoning.
  - Prevenar 13: first listed in January 2012, but its licence runs to 16 January 2016, which does not fit the three-year term. The M3 row holds the edition (2012-01) with an `upper_bound` caveat; it was registered between about December 2010 and January 2012.
  - RotaTeq and Gardasil: in neither edition, so no valid registration up to January 2012.
- Looked at without result: news archives (web search surfaces only recent coverage), Gavi applications and decision letters (they say whether a vaccine is licensed, not when), journal full texts through Europe PMC, NAFDAC and FDA Ghana websites. The Internet Archive's Wayback Machine cannot be reached from the cloud environment; older editions of both regulators' lists may be there and can be saved by hand in a browser.
- `data/checks/m3_bounds.csv` lists the 13 pairs that still need the regulator's own records: 10 with no first-registration date, and 3 with a date to confirm (Gardasil in Nigeria; Rotarix and MenAfriVac in Ghana).

## Adding a vaccine (four added on 19 December 2026)

Pneumosil, Rotavac, Gardasil 9 and Typbar-TCV were added from the sources the pilot already held. The steps, in order:

1. Add the product to `data/products.csv`, its WHO page addresses to `PRODUCT_PAGES` in `fetch_who_pq.py`, its name on the WHO list to `LIST_NAMES` in `verify_m2.py`, its register spelling to `BRANDS` in `check_registers.py`, and its WHO vaccine type to `WHO_INTRO_NAME` in `build_m4_m5.py`. Map its UNICEF labels in `data/reference/unicef_product_names.csv`.
2. Type the M1 and M2 rows into `data/milestones.csv` with their sources, then run `fetch_who_pq.py --date <snapshot>` and `verify_m2.py --apply --only <product ids>`.
3. Run `check_registers.py`, `build_m3.py --apply`, `build_m4_m5.py --apply`, add any launch or switch to `data/reference/m6_events.csv`, run `build_m6.py --apply`, add bounds to `data/reference/milestone_caveats.csv`, then `fetch_web_sources.py <new source ids>`, `compute_lags.py`, `check_pilot.py` and `build_findings.py`.

What was decided for these four, and why:

- **The typhoid conjugate vaccine is recorded as the brand Typbar-TCV**, like every other pilot product. TYPHIBEV (prequalified 4 December 2020), SKYTyphoid and ZyVac TCV (2024) are other brands. UNICEF's reports name only "TCV" in a 5-dose vial, so a delivery from December 2020 on is Typbar-TCV only probably; the column `certain_before` in `unicef_product_names.csv` holds that date and `build_m4_m5.py` marks a later first delivery as medium. The same column covers the 5-dose 2.5 ml rotavirus vial, which fits Rotavac 5D as well from 18 June 2021. Rotavac 5D is a separate WHO listing and is not counted as Rotavac.
- **M1 where there is no stringent approval** is the approval by the Indian regulator (CDSCO), the WHO authority of record. For Pneumosil that is the export licence of December 2018, on which WHO prequalification rested; the Indian marketing authorisation followed in July 2020. For Rotavac (2014) and Typbar-TCV (2013) only the year is public here; CDSCO's site could not be reached, and one 2023 article gives 2015 for Rotavac. Gardasil 9's M1 is the FDA approval of 10 December 2014.
- **`build_m3.py` now also builds the rows of Zimbabwe, Tanzania and Uganda**, which were typed by hand on 10 December 2026. It reproduces all 24 of those rows (date, precision, status and source). For Uganda it compares the two editions held; a product listed in the older edition only (Rotavac, registered 29 May 2019, gone by April 2024) keeps its registration date at medium confidence.
- **Registers print some products without the brand name.** Tanzania and Uganda list Pneumosil as "Pneumococcal polysaccharide conjugate vaccine" from Serum Institute; `check_registers.py` matches that generic name together with the holder (`GENERIC_BY_MAKER`).
- **Rwanda FDA changed its registration numbers in June 2025** to the form `RWANDA-FDA25/HM/0163/0035`, which starts with the application year and has no serial to test against the date. `check_registers.py` treats such an entry as a first registration by Rwanda FDA (none is marked as a renewal) at medium confidence.
- **Ghana's register was not searched for Pneumosil, Rotavac or Typbar-TCV**: the pages saved by hand on 11 December 2026 cover the first eight vaccines and Gardasil 9 only happens to appear in them. Those three rows are `not_found` with a note saying so, and Rotavac's is the one that matters, since Ghana has used it since 2020.
- **Switches.** Ghana (2020), Tanzania (October 2022) and Zimbabwe (2022) moved from Rotarix to Rotavac, and Nigeria from Synflorix to Pneumosil (2026). Zimbabwe's and Nigeria's switch years are read from the shipment reports because no announcement was found, so segment E is left out for them. Nigeria's rotavirus introduction (22 August 2022) was with Rotavac, and Zimbabwe's typhoid vaccine introduction (24 May 2021) with Typbar-TCV.
- **The WHO product pages of the four vaccines** were downloaded on 19 December 2026 into the existing snapshot folder `sources/who_pq/2026-12-09/product_pages/`, next to the list exports they are checked against; `sources/manifest.csv` holds the true retrieval times.

## Adding or swapping a country

Edit `data/countries.csv` and rerun `build_m4_m5.py`. Rows of a country taken out of the pilot are moved, not deleted, to `data/archive/` (Kenya, Senegal and Ethiopia on 10 December 2026, because none has a public register with dates). The script reads its country list from that file. If UNICEF spells the country differently, add the spelling to `data/reference/unicef_country_names.csv`; the script warns when a country has no line in the reports (for example a country that Gavi does not support).

## Limits to keep in mind

- The public shipment reports start in 2016. A product already being delivered in 2016 gets `not_found` for M5 and M4, with the earliest visible delivery in the notes. Where other sources show the first doses, those rows were edited by hand (see "First doses of any kind" below).
- The reports have no lines for deliveries between September and December 2025.
- The 2017-2022 reports label the date "Actual Shipment End"; the others label it "Actual Delivery Date to Country".
- The Gavi approval year in the reports is the year of the allocation the doses were shipped under. It can differ from the year of the Gavi decision to support the introduction.
- WHO introduction data is per vaccine type and per year, not per brand.

## Programme introduction (M6) notes

- WHO introduction data name the vaccine type, not the brand. `data/reference/m6_events.csv` holds one curated launch event for each product a country actually used, with the source, the exact quote, and how the brand is known: named in the source, or inferred (dose schedule, the only product of that valency, the brands in the shipment reports, the national register).
- Each pair has a role in `data/extracted/m6_roles.csv`: `first_introduction`, `switch` (a later replacement of another brand), `addition` (a second brand used alongside the first), `other_brand` (introduced with a different brand and this one never received; not_applicable) or `not_introduced` (no introduction reported to WHO; not_applicable, lag still open).
- Launch dates come from WHO, Gavi and UNICEF releases and two journal articles, read through a web reader on 10 December 2026. `fetch_web_sources.py` saved raw copies of 31 of the 33 web sources in `sources/web/2026-12-10/`. Still missing: `oxford_r21_ghana` (HTTP 403) and `vaccine_2016_rwa_pcv` (PubMed bot check).
- Rwanda's switch from RotaTeq to Rotarix (2017) is inferred from the shipment reports and marked low confidence.
- M6 stays the national programme introduction, so where a demonstration, pilot or campaign came first, segment E (M5 to M6) covers those years (see "First doses of any kind" below).
- Zimbabwe's Rotarix date is May 2014, when vaccination began nationally (Mujuru et al., Clinical Infectious Diseases 2019). The WHO AFRO release of 19 August 2014 covers the launch ceremony and was used until the quality check of 12 December 2026. Tanzania's date is still the launch (6 December 2012); WHO dates routine use to 2013.
- `compute_lags.py` reads each date as an interval (a day, a month, or a year) and reports the lag as the shortest and longest possible gap. `not_introduced` pairs get open lags up to the end of the WHO data (2025).

## Quality check and findings tables

`check_pilot.py` was first run on 12 December 2026. It found no structural error in the 208 milestone rows and all lags matched an independent recalculation. What it and the reading around it turned up, and what was done:

- Zimbabwe's Rotarix introduction was dated by the launch ceremony, three months after vaccination began. Corrected (see the M6 notes above).
- Seven funding decisions (M4) were allocation years from the shipment reports, not decision dates. Now listed as upper bounds (see below).
- `data/checks/m2_verification.csv` still showed Gardasil's earlier M2 date (22 May 2009); regenerated, it shows the approved 20 May 2009.
- 23 sources had no archived copy. `fetch_web_sources.py` saved 13 on 12 December 2026 (`sources/web/2026-12-12/`), and each date they carry was found again in the saved file. Gavi's document library answers with the PDF itself, so the script now names such a file `.pdf`. Still without a copy: four CDSCO files (connection reset), FDA Ghana's R21 report (the address now answers 404), three PubMed Central articles and one PubMed page (bot check), the Oxford release (403) and the Matooke Republic story (404). Four found dates rest on these: R21's M1, Ghana's R21 registration, Rwanda's PCV13 switch and Zimbabwe's Rotarix introduction.
- `order` rows marked `review` in `pilot_qc.csv` are the out-of-order pairs. They are findings or known bounds, not errors; the findings doc goes through them.
- 43 rows differ from, or are absent from, the script outputs in `data/extracted/`: Zimbabwe's, Tanzania's and Uganda's registrations (typed from the registers before `build_m3.py` existed) and the first-dose edits of 11 December. All but one carry a note saying why; Zimbabwe's Rotarix registration has the register line as its evidence.

`build_findings.py` then writes the tables the findings quote. `compute_lags.py` gained two supplementary segments for it: `to_first_doses` (M1 to M5) and `PQ_to_first_doses` (M2 to M5).

## Dates that are only bounds

Some dates in `milestones.csv` are correct as recorded but are only the latest the event can have happened. `data/reference/milestone_caveats.csv` lists them, one row per milestone, with the reason:

- `upper_bound`: the event happened on or before this date. When it is the later milestone of a segment, the lag is an upper bound; when it is the earlier one, a lower bound; when both are, the bound is unknown.
- `exclude`: leave the segments named in `segments` (separated by `;`; blank means all) out of the figures, for example where a date was inferred from the very milestone it is compared with.

`compute_lags.py` keeps every lag in `lags.csv`, with the result in the `bound` column and the reasons in `caveats`. The medians, shortest and longest in `lag_summary.csv` use only lags without a bound; `bounded_or_excluded` counts the rest. On 12 December 2026 the file held 21 caveats; the four vaccines added on 19 December 2026 brought eight more (five allocation-year Gavi decisions, the NAFDAC number date of Rotavac, and the two switch years inferred from shipments). The first 21:

- Registrations (M3): Nigeria's Gardasil and MenAfriVac (current NAFDAC numbers only), and Rwanda's Rotarix and Gardasil (the register starts in 2021, after both were in use).
- First doses (M5) known only from the day or month vaccination started: Nigeria's MenAfriVac (December 2011 campaign), Ghana's, Tanzania's, Uganda's and Rwanda's Gardasil (demonstrations or Merck donations, 2011 to 2014) and Ghana's Mosquirix (2019 pilot).
- Gavi decisions (M4) known only from the day they were announced: Ghana's and Tanzania's Gardasil demonstrations (4 February 2013).
- Gavi decisions (M4) known only as the approval year printed on the first delivery in the UNICEF reports (added 12 December 2026): Rwanda's and Uganda's Rotarix, Nigeria's Gardasil, Uganda's MenAfriVac, and R21 in Ghana, Nigeria and Uganda. That year belongs to the allocation the doses were shipped under, and the first delivery is the very shipment it is printed on, so segment D (M4 to M5) built from it always comes out within a year of zero; Uganda's Rotarix arrived on 10 December 2017 under a 2018 allocation. With the caveat, C is an upper bound and D a lower bound, and neither enters the medians. Use `PQ_to_first_doses` (M2 to M5) instead; it needs no decision date.
- Rwanda's Rotarix switch year, for segment E only (inferred from the first delivery).
- R21's CDSCO approval (M1): the manufacturing licence of 26 December 2023 is the earliest found; the new drug permission it rests on may be earlier.

## First doses of any kind (M4 and M5)

The owner decided on 11 December 2026 that M5 counts the first doses of any kind: a demonstration, pilot, campaign or the national programme. M4 is the Gavi decision that paid for those doses; where a manufacturer donated them, M4 is `not_applicable`. Supplies for research studies and trials are not counted. `build_m4_m5.py` only appends missing rows, so the hand edits below stay in place. Each edited row keeps its earlier value in the notes ("Before the 11 December 2026 rule change").

- MenAfriVac: Nigeria's first doses were for the December 2011 mass campaign (Gavi-funded; decision date not public, M4 `not_found`). Ghana's 3,329,000 campaign doses arrived on 28 September 2012 (Gavi progress report 2012; decision date not public). Uganda's first delivery, 6 October 2016, came before its first campaign in January 2017; PATH reported in February 2016 that Uganda had not yet run one (UNICEF reports; M4 2016).
- Gardasil: Ghana (November 2013) and Tanzania (May 2014) started with Gavi demonstrations approved by 4 February 2013. Uganda (September 2012, 12 districts) and Rwanda (26 April 2011, national programme) started with doses donated by Merck, so M4 is `not_applicable`. Uganda's 2008-2009 PATH demonstration used Cervarix, so it does not count for Gardasil.
- Mosquirix: Ghana's pilot doses (from 30 April 2019) were donated by GSK, so M4 is `not_applicable`.
- Zimbabwe's Gavi HPV demonstration stated a preference for the bivalent vaccine, and its later deliveries are Cervarix, so nothing changed for Gardasil there. Nigeria had no Gavi HPV demonstration.

## R21's start date (M1)

R21 has no stringent approval, so its clock starts at approval by its WHO authority of record, India's CDSCO. The earliest CDSCO approval found is the vaccine manufacturing licence (Form 28D/28DA) of 26 December 2023, seven days after WHO prequalification, so it is recorded with low confidence and listed as an upper bound. Two CDSCO files may show an earlier new drug permission but could not be opened through the web reader (the site's robots.txt could not be read): the SEC (Vaccine) minutes of 14 December 2023 and the 2023 list of new drugs. Both are in `sources.csv` with `none yet`, so `fetch_web_sources.py` will save them when run from the Lag Atlas environment. The first approval anywhere was Ghana FDA's, on 28 March 2023.

## Register notes

- Zimbabwe: `Date Registered` is the first registration date (its year equals the year in the registration number for 3,110 of 3,155 entries).
- Tanzania: `certificate_issue_date` is the current licence cycle. The year of first registration is carried in the certificate number (for example `TZ12H145` and `TAN 09,180` mean 2012 and 2009), so first registration is known to the year only for renewed products.
- Tanzania's server reports 6,254 entries but returns 6,196 distinct ones; the last page stops short. All 6,196 are saved.
- Uganda: the NDA publishes the register only as PDF editions exported from Excel, behind a browser check that blocks scripts. The project owner downloaded the February 2022 and April 2024 editions by hand on 10 December 2026; they are saved unmodified under `sources/registers/UGA/`. The April 2024 file came by way of a document-sharing site (its file name has a numeric prefix), so its NDA original is not confirmed; it agrees with the 2022 edition on the year for 2,632 of 2,696 shared numbers.
- Uganda's `REGISTRATION DATE` is the first registration date. Uganda's numbers (`NDA/MAL/HDP/0002`) carry no year, so this was tested across editions: a renewal date would move forward between 2022 and 2024, and only 24 of 2,696 shared numbers move to a later year. Where the day differs within a year, the 2024 edition is usually a few days earlier (median 6 days), which fits a decision date against a certificate date.
- In Uganda, 1 July (`7/1/YYYY` in 2022, `01/07/YYYY` in 2024) stands for "year only": it covers 57% of entries, almost all registered in 2017 or earlier; from 2018 the register gives real days. These are kept as the year. The 2022 edition prints dates month first; the 2024 edition mostly day first, with some month first (for example `12/13/2023`). A 2024 date whose day and month are both 12 or less is read day first and flagged in `date_note`. A year before 1960 or after the edition year is left blank and flagged as a probable typo; the only one is `NDA/MAL/HDP/7687` (DI-QUIN), printed as `09/07/1905` in 2024.
- The April 2024 PDF prints the first nine columns on pages 1-724 and pack size plus registration date on pages 725-1448, in the same row order. `extract_uga_register.py` pairs page k with page k + 724 by row height; every pilot vaccine's date was also checked by hand against the page.

- Nigeria: the Greenbook lists 9,185 entries, all with status Active or Ongoing Renewal, so a lapsed product is not there. `approval_date` is the start of the current five-year licence: all but 4 dates fall in the six years to October 2026, although NAFDAC has registered products since the 1990s, and 9,052 entries expire five years after the date. NAFDAC numbers carry no year (`04-1234`, `A4-5678`, `A6-100120`; the part before the hyphen is the product class), so the date was tested against the serial part. For the 6,036 older four-digit numbers the date is barely related to the serial (rank correlation 0.14): these are renewals and the first registration is not shown. For the 3,101 six-digit numbers, issued since late 2020, the date rises with the serial (0.89): the date is the day the number was first issued, as long as it lies within a year of the numbers next to it (3,005 do).
- Nigeria, what that means for M3: a four-digit number gives no M3 date (`not_found`, with the current licence in the evidence as an upper bound). A six-digit number gives the date that number was issued, at medium confidence, because the product may have held an older number or had another holder before. The Greenbook prints MenAfriVac under its generic name ("Meningococcal A Conjugate Vaccine"); the saved detail pages name Serum Institute of India as manufacturer.
- Nigeria, R21: not in the Greenbook. The date comes from NAFDAC's own press briefing, released 17 April 2023 and saved under `sources/registers/NGA/<date>/announcements/`. It is the announcement date; the decision may be a few days earlier.
- Rwanda: the register is one web page, reached from www.rwandafda.gov.rw under Registers, Products & Repositories, Medicine Registers (the address is on `monitoring.rwandafda.gov.rw`). It lists 2,623 entries, including 51 in a grace period after expiry. `Reg. Date` is the first registration by Rwanda FDA: dates start in April 2021 (the authority was set up in 2018), and for the 2,335 numbers of the form `Rwanda FDA-HMP-MA-1234` or `HBP-MA-0123` the date rises with the serial (rank correlation 0.98). 19 numbers end in `-R1`; the register marks these as renewals of older registrations, and none is a pilot vaccine. 268 entries use other number forms that cannot be tested; none is a pilot vaccine either.
- Rwanda, what that means for M3: vaccines that Rwanda used before 2021 came in without an entry in this register, so their date here can be years after first delivery and introduction (Gardasil was registered on 4 May 2026). That is a finding about the system, not an error; such rows are medium confidence because an earlier Ministry of Health approval cannot be ruled out. R21 is high.

## Ghana: register pages saved by hand

Ghana's Food and Drugs Authority publishes its register only as a search page, https://verifypermit.fdaghana.gov.gh/publicsearch. Its security certificate had expired on 10 December 2026, so a verified connection is refused and the scripts do not read it (`python3 scripts/fetch_registers.py GHA` reports when the certificate has been renewed). On 11 December 2026 the project owner searched the register in a browser and printed 21 pages to PDF: the result list for Prevenar 13, Synflorix, Rotarix, RotaTeq, Gardasil, MenAfriVac, "Meningococcal A", Mosquirix, R21, CYVAC and "Malaria", and the detail view of every vaccine found. They are saved unmodified in `sources/registers/GHA/2026-12-11/` (spaces in the file names replaced by underscores) and read by `extract_gha_register.py`.

What the pages show:

- Listed: Prevenar 13 (two entries: single dose, and multi-dose vial), RotaTeq, Gardasil and MenAfriVac. Not listed: Synflorix, Rotarix, Mosquirix and R21. Gardasil 9 and MenFive are listed too but are not pilot vaccines; "Malaria" finds nine diagnostic tests and no vaccine.
- The detail view gives a `Registration Date` and an `Expiry Date` but no registration number, so the serial test used for Nigeria and Rwanda cannot be run. The search page states that a product whose registration has expired is no longer returned, so no date in the register can be older than one licence term.
- All nine dates fall between March 2024 and June 2026, although WHO prequalified the four pilot vaccines between 2008 and 2010 and Ghana has used three of them since 2012 or 2013. Every expiry falls on the first of a month, 3.0 to 5.2 years after the date. For Gardasil (4.7 years), MenAfriVac (4.6) and the Prevenar 13 multi-dose vial (3.9) the gap is not a whole term, which fits a renewal granted after the old licence had run out. For Prevenar 13 single dose and RotaTeq (5.2 and 5.1) it fits a first registration and an on-time renewal alike.
- So Ghana's register gives no M3 date. All seven rows it produces are `not_found`: the four listed vaccines keep their current registration in the evidence as an upper bound, and the three unlisted ones say which searches found nothing. "Not listed" is weaker evidence here than elsewhere, because expired registrations drop out.
- R21 is the exception, from another source: FDA Ghana's evaluation report gives 28 March 2023 as the approval date, as a conditional registration for one year. That fits its absence from the register in December 2026.

To get first-registration dates for Ghana, the original certificates or FDA Ghana's own records are needed. If the register is searched again, the same steps apply: save the result list of each search (also the empty ones) and the detail view of each match, and put the PDFs in `sources/registers/GHA/<yyyy-mm-dd>/`.

## Registers that could not be downloaded (10 December 2026)

| Country | Register | Why |
| --- | --- | --- |
| Uganda | www.nda.or.ug | Every page sits behind a browser check that blocks scripts. Not bypassed; the PDF editions were downloaded by hand instead (see above). |
| Zambia | app.zamra.co.zm:42882 | The register runs on a non-standard network port, which the cloud environment cannot reach. |
| South Africa | medapps.sahpra.org.za:6006 | Same port problem. |
| Ghana | verifypermit.fdaghana.gov.gh | The site's security certificate has expired, so a verified connection is refused. Not bypassed by the scripts; the owner saved the pages by hand on 11 December 2026 (see "Ghana: register pages saved by hand" above). |
| Web archive | web.archive.org | Connections are dropped before any response. |

## Medicines slice

The second slice (ten HIV, TB and malaria medicines in thirteen countries) has its own scripts and its own data folder, so nothing above changes: `fetch_medicine_sources.py`, `med_products.py` (product-matching rule), `test_med_products.py`, `extract_wmr_policy.py` (reads the severe-malaria policy from the country profiles of WHO's 2013 and 2014 World Malaria Reports) and `extract_wmr_drug_policy.py` (reads each country's row in the yearly policy table of the 2016 to 2025 reports; the fetch script keeps only those annex pages and needs `pypdf`); run both before the build when those files change, `build_medicines.py` and `compute_med_lags.py`. How to run them, what each date means and how prequalification counts are in `data/medicines/README.md`. The slice reads the registers saved for the pilot under `sources/registers/` and Uganda's extract in `data/extracted/`. Kenya, Ethiopia and Senegal (added 2026-12-19) are read by `registers_ken_eth_sen.py`, checked by `test_registers_ken_eth_sen.py`; `check_vaccine_registers_ken_eth_sen.py` writes what those three lists show for the pilot's vaccines to `data/checks/vaccine_registers_ken_eth_sen.csv` without touching the pilot's files.
