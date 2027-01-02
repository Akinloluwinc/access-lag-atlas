# Changelog

All notable releases and epistemic milestones of **Access Lag Atlas** are documented here. Methodological and governance rulings are recorded permanently in [`DECISIONS.jsonl`](DECISIONS.jsonl).

## [Unreleased]

- **The website and the API hand over a lag only with its label.** No dates or figures change.
  - **Website:** every lag is shown with its label (no caveat, at most, at least, not counted) and the reason beside it, and the same words are in the page source. Country medians and the card for the shortest launch are gone: from first approval to rollout, no country has 10 lags without a caveat in one product group, and a country's lags are for different products. Each product in a country with a dated country step has its own page (`/products/<id>/<iso3>/`). New plain pages: `/guide/` (how to read and quote a figure), `/about/`, `/data/` (every download) and `/methodology/`. The layout works on a phone.
  - **Preview builds:** a build whose dates differ from the archived release says on every page, in the citation, in the API and in `llms.txt` that it is a preview and is not archived. `ARCHIVED_RELEASE` in `atlas/__init__.py` names the archived release and is set at each release.
  - **API and MCP:** the new tool `get_pair` and `/v1/pairs/{product}/{country}` answer for one product in one country, with the label, the reason, the rollout type, every dated step and its source. Names are accepted (`bedaquiline`, `Kenya`); a name that is not in the Atlas is an error with suggestions. `query_lags` gives a median for one segment only, counts first introductions for vaccines unless a role is given, and returns bounded lags with their labels (`include_bounded` is now `true` by default). A country median is withheld below 10 lags without a caveat, in `query_lags`, `get_bottleneck_breakdown` and `get_country_dossier`. `run_sql` warns when a query pools different steps, ignores `bound`, or ranks countries.
  - **MCP protocol:** the server speaks `2026-07-28` (`server/discover`, version and header checks) and still answers clients of `2025-03-26` and `2024-11-05`. The hosted server takes its tool descriptions from the same file as the local one.
  - **Wording:** "provenance-verified", "AI-native", "anti-hallucination" and "each tied to a SHA-256" are gone from the website, `llms.txt`, the API description and the README. The site says that every found date quotes its source, that 9 in 10 name one saved file with its SHA-256 and the rest a register saved as a folder of files (checksums in `sources/manifest.csv`), that the saved files are not public, and that nobody outside the project has reviewed the figures.
- **Corrections after an independent check of the site.** No dates or figures change.
  - **Rollout types:** a national programme is described as the first use in the national programme, not as use across the country. For bedaquiline, delamanid and pretomanid, "ministry pilot" is explained as fewer than 10 patients a year reported to WHO, which is what the record means.
  - **Medians:** a product's card counts the same lags as the overview (first introductions for a vaccine, national programmes for a medicine or a diagnostic). Under 5 lags the chart and the tables show the count and no median. The guide no longer says that rollout types are never pooled: the vaccine headline counts first introductions, a few of which were ministry pilots, and says so.
  - **Countries:** the pages give the real count of lags without a caveat per country and product group in place of "a handful". The API gives no median for a country unless a modality is named.
  - **Names:** a two-letter country code is read from the ISO table (`ZA` is South Africa, `NE` is Niger) and an unknown code is an error. The start of a name no longer answers for a product or a country: it only feeds "Did you mean".
  - **Small things:** "not counted" and "direction unknown" are shown once, as a label; the start page gives the figure that counts waiting countries beside the vaccine median without JavaScript; `llms.txt` splits lags with a caveat by kind; the About page says that nothing goes public before the author has approved it.
  - **One answer to one question:** `/v1/products/{id}` and `/v1/lags` give the same median for a product. Without a rollout type, a rollout median of medicines, diagnostics or biologics counts national programmes only, as the headline does, and says so. The hosted API returns rows in the same order as the local server, so a `limit` cuts the same rows. A misspelt `segment`, `modality`, `role` or `m6_scope` is an error that lists the valid values, where it used to be an empty answer.
  - **Notices and citation:** notices say "8 at least, 2 not counted" where they carried program text. The citation of a preview names the website first and says that the DOI holds the archived release.
- **Hepatitis C: when public programmes began to use sofosbuvir, in eight countries (`DEC-2027-01-02-01`).** The dates come from open articles and a page of WHO, each saved with its SHA-256.
  - National programmes: Egypt (October 2014), Brazil (October 2015, instead of the decision to adopt it on 23 June 2015), Pakistan (2016) and Ghana (2023).
  - Pilots run with the health ministry: Cambodia (2016, in Phnom Penh) and Indonesia (July 2017, in seven provinces).
  - Decisions: Rwanda (June 2015, in the national guidelines) and Thailand (2018, on the national list of medicines). Their sources do not say when the first patient was treated.
  - India, Viet Nam and Colombia stay open. Their notes say what the saved sources show.
- **Two more registrations of sofosbuvir:** Benin (2016), from its own register, and Pakistan (November 2014). Only an article gives Pakistan's, so it stays out of the figures until the regulator's records confirm it.
- **The registers of Benin, Cameroon, Morocco and Senegal have been searched for the five new medicines.** Morocco lists linezolid, sofosbuvir and semaglutide, and Senegal lists sofosbuvir and heat-stable carbetocin. Neither says since when, so these five records stay open.
- **Bioline HIV/Syphilis Duo:** WHO prequalified it on 28 October 2015, by its own product page. The Atlas had November 2015, from an article.
- **A second source beside three dates of November and December 2026:** lenacapavir in Botswana (rollout) and Morocco (first doses), and Prevenar 13 in Viet Nam (rollout). The dates stay as they were.
- **Figures that move with these dates:** dated milestones, `1,698` → `1,707`; medicines, approval to registration, `18.3` (`n=42`) → `19.1` months (`n=43`); medicines, WHO PQ to registration, `4.3..5.0` (`n=48`) → `3.6` months (`n=49`); medicines, policy adoption, `82.1..94.9` (`n=9`) → `79.0..85.5` months (`n=10`); medicines, share of the lag after WHO PQ, all rollout scopes, `6%..28%` (`n=83`) → `2%..12%` (`n=90`), because in five of the eight countries sofosbuvir's date lies before WHO's prequalification of 20 July 2017. Medicines in national programmes stay at `40.6..52.6` months (`n=62` → `n=66`), ministry pilots at `44.2..52.6` (`n=18` → `n=20`).
- **Six products added in all 42 countries (`DEC-2026-12-31-01`).** The Atlas now covers `36` products × `42` countries (`1,512` pairs), with `170` more dated milestones (`1,528` → `1,698`) and `240` more annual prices (`1,597` → `1,837`).
  - **Linezolid 600 mg (TB).** Its clock starts on 11 July 2016, when WHO prequalified the first linezolid tablet as a TB medicine (`DEC-2027-01-01-02`, ratified), because no stringent regulator has approved it for TB by itself. Countries registered it for other infections from 2000 on and bought it for TB treatment from 2013 on. Those dates are shown as they are, and lags counted from the clock stay out of the clean medians, as for injectable artesunate. `17` registrations, `28` first orders and first deliveries from the Global Fund, and `21` rollouts, each read from the start of the BPaLM regimen that contains it.
  - **Sofosbuvir 400 mg (hepatitis C),** as a single medicine, without the fixed combinations. US approval on 6 December 2013, WHO prequalification on 20 July 2017. `12` registrations, `4` first orders and first deliveries from the Global Fund, and Brazil's decision to adopt it on 23 June 2015.
  - **Heat-stable carbetocin (bleeding after birth).** Swiss approval for global health products in May 2020, WHO prequalification on 4 July 2022. `8` registrations of the heat-stable product; Pabal and the refrigerated Duratocin are left out. Five countries ran a pilot in 2022.
  - **Cefiderocol 1 g (resistant infections).** US approval on 14 November 2019, WHO prequalification on 22 February 2024. No registration was found in any of the 42 countries.
  - **Semaglutide injection (type 2 diabetes),** without Wegovy and without the tablets. US approval on 5 December 2017, WHO prequalification on 14 December 2026. `7` registrations.
  - **Bioline HIV/Syphilis Duo (rapid test).** WHO prequalification on 28 October 2015. `11` first orders and first deliveries from the Global Fund, and Brazil's registration of 25 May 2015.
- **Figures that move with the six products:** medicines, approval to registration, `17.5` (`n=39`) → `18.3` months (`n=42`); medicines, approval to WHO prequalification, `14.8` (`n=336`) → `19.7` months (`n=420`); medicines, policy adoption, `88.1..101.0` (`n=8`) → `82.1..94.9` months (`n=9`); biologics, approval to registration, `13.4..20.4` (`n=17`) → `15.2..20.4` months (`n=21`); biologics, approval to WHO prequalification, `262.4` (`n=168`) → `254.8` months (`n=210`); medicines, share of the lag after WHO PQ, all rollout scopes, `9%..31%` (`n=82`) → `6%..28%` (`n=83`). The headline medians from approval to rollout stay as they were: vaccines `88.7..96.2` (`n=111`), medicines in national programmes `40.6..52.6` (`n=62`), tests in national TB laboratory programmes `32.1..45.0` (`n=25`).
- **Lenacapavir in Botswana, Morocco and Zimbabwe,** from three news articles, each saved with its SHA-256.
  - Botswana: rollout in December 2026, in five districts first. The first doses were there by 1 December 2026 at the latest.
  - Morocco: first doses in November 2026, for a pilot in Marrakech and Agadir. No report of a first injection was found by 1 January 2027, so its rollout stays open.
  - Zimbabwe: first delivery in February 2026 instead of 19 February at the latest.
- **Figures that move with these dates:** lenacapavir in national programmes, `9.6` (`n=10`) → `10.0` months (`n=11`); medicines, share of the lag after WHO PQ, all rollout scopes, `6%..28%` (`n=81`) → `9%..31%` (`n=82`). Medicines, approval to first delivery, stay at `9.1` months (`n=10` → `n=12`), and medicines in national programmes at `40.6..52.6` (`n=61` → `n=62`).
- **The monthly source check shows what concerns the Atlas.** New and removed entries that name one of its products come first in the report, with the product beside them. An entry that differs only in capitals, accents or punctuation, or whose accented letters the site has garbled, no longer counts as a change. The registers of Tanzania, Nigeria and South Africa are compared entry by entry, not only by their total.
- **Typhoid vaccine: eight dates belonged to another brand and are gone (`DEC-2027-01-01-01`).** UNICEF's shipment reports call every typhoid conjugate vaccine `TCV-5`, which is Typbar-TCV or, from December 2020, TYPHIBEV. Take on Typhoid now names the brand of each country. Malawi, Burkina Faso and Bangladesh use TYPHIBEV, as Nepal does, so their deliveries and rollouts no longer count for Typbar-TCV. Kenya, Niger, Pakistan and Zimbabwe do use Typbar-TCV. The brands stand in a new table, `data/reference/vaccine_brand_by_country.csv`, each with a quote and a saved source.
- **Five vaccine rollouts that WHO's introduction data do not have yet:** Typbar-TCV in Niger (24 November 2025), Rotarix in Cambodia (10 December 2025), Gardasil in India (28 February 2026), Pneumosil in Thailand (6 November 2026) and Prevenar 13 in Viet Nam (December 2026, in ten provinces and cities first). Bangladesh, which started with TYPHIBEV in October 2025, no longer counts as waiting for a typhoid vaccine.
- **Three first deliveries are latest-possible dates now:** Pneumosil in Nigeria, R21 in Kenya and Typbar-TCV in Niger. UNICEF's reports list no deliveries between 11 September and 31 December 2025, so a product first seen in 2026 may have arrived earlier. The rollout years of Nigeria and Kenya that were read from those deliveries carry the same caveat.
- **Figures that move with these dates:** vaccines, completed first introductions, `84.8..96.2` (`n=108`) → `88.7..96.2` months (`n=111`); vaccines, counting countries still waiting, `160.3..162.8` → `150.8..160.3` (`101` → `95` waiting); vaccines, WHO PQ to rollout, `57.3..61.2` (`n=118`) → `60.8..62.9` (`n=121`); vaccines, approval to first delivery, `109.3..121.3` (`n=49`) → `127.2` (`n=48`); R21, WHO PQ to rollout, `12.5..15.4` (`n=11`) → `11.9..13.9` (`n=10`).
- **Lenacapavir: 20 dates in twelve countries are new or more exact,** taken from ministries, WHO, the Global Fund, the Clinton Health Access Initiative and national newspapers, each saved with its SHA-256.
  - First rollout dates: Benin (23 December 2026), Malawi (1 July 2026 at the latest), South Africa (5 June 2026) and Thailand (November 2026, a `ministry_pilot`).
  - The day or month of the rollout instead of a latest-possible date or a month: Nigeria (24 March 2026), Zimbabwe (February 2026), Uganda (17 April 2026) and Mozambique (22 April 2026).
  - First deliveries: Zambia and Eswatini (November 2025), Zimbabwe (19 February 2026 at the latest), Uganda (24 February 2026), Nigeria (10 March 2026), South Africa (2 April 2026), Thailand (November 2026 at the latest) and Benin (23 December 2026 at the latest).
  - Registrations: Brazil (12 January 2026), and latest-possible dates for Zambia, Malawi and Namibia.
- **Two more registrations from Brazil's own register:** long-acting cabotegravir (Apretude, 5 June 2023) and paediatric dolutegravir (Tivicay PD, 19 July 2021).
- **Figures that move with these dates:** lenacapavir in national programmes, `8.9..9.4` (`n=6`) → `9.6` months (`n=10`); medicines, approval to registration, `22.0` (`n=36`) → `17.5` (`n=39`); medicines, approval to first delivery, `12.9..13.4` (`n=6`) → `9.1` (`n=10`). Medicines in national programmes stay at `40.6..52.6` months (`n=57` → `n=61`), ministry pilots at `44.2..52.6` (`n=17` → `n=18`).
- **The research brief counts only national programmes in its lenacapavir figure.** Thailand's pilot would otherwise have been counted with them.
- **`atlas check` looks up every quoted passage of every record in the saved source,** `288` in all. Until now it did so for `28`. `atlas verify` compares the same passages, and no longer refuses a record for the Atlas's own words beside a quote.
- **Angola, Benin, Mali, Niger and Sierra Leone (`DEC-2026-12-30-01`):** the Atlas now covers `42` countries, with `171` more dates found.
- **Figures that move with these five countries:** vaccines, completed first introductions, `84.5..93.0` (`n=90`) → `84.8..96.2` months (`n=108`); vaccines, counting countries still waiting, `162.8..172.3` → `160.3..162.8` (`92` → `101` waiting); Xpert MTB/RIF `32.1..45.0` (`n=17`) → `44.1..57.0` (`n=22`); biologics, approval to registration, `12.6..16.9` (`n=16`) → `13.4..20.4` (`n=17`). Medicines in national programmes stay at `40.6..52.6` months (`n=54` → `n=57`), ministry pilots at `44.2..52.6` (`n=15` → `n=17`).
- **Prices at first delivery follow one rule in every country.** Four were off in the nine countries added since `1.3.1`: pyronaridine-artesunate in Benin, dolutegravir 50 mg in Sierra Leone, and injectable artesunate in Mali and Nepal.
- **Nine quotes corrected to the exact words of their sources;** no date changes. Lenacapavir: delivery in Nigeria, Zimbabwe, Uganda and Mozambique, rollout in Nigeria and Zimbabwe. Vaccines: Prevenar 13 in Senegal and Mali, Gardasil 4 in Burkina Faso.
- **Thailand, Nepal, Cambodia and Sri Lanka (`DEC-2026-12-29-01`):** the Atlas now covers `37` countries.
- **Five records of these countries corrected** against WHO's files:
  - MenAfriVac in Thailand: WHO lists a meningococcal vaccine for risk groups, "Yes (R)", from 2005 to 2025. The pair is `brand_unknown` instead of `not_introduced`, as in Argentina and Brazil, and no longer counts as waiting.
  - Injectable artesunate in Sri Lanka: in the national policy by 2018 at the latest. It was `not_found`.
  - Injectable artesunate in Thailand: 2018 is a latest-possible date, because WHO's 2013 report already listed the medicine.
  - Delamanid in Sri Lanka: 2017 is a latest-possible date, because WHO's file has no answer for 2016.
  - Pretomanid in Sri Lanka: 2023, from a "yes" with no number of patients, as in Zimbabwe. It was `not_found`.
- **Figures that move with them:** vaccines, counting countries still waiting, `172.3..173.3` → `162.8..172.3` months (`93` → `92` waiting); medicines, ministry pilots, `44.2..54.4` (`n=14`) → `44.2..56.1` (`n=13`); medicines, share of the lag after WHO PQ, all rollout scopes, `2%..15%` → `6%..28%` (`n=71`). Medicines in national programmes stay at `40.6..52.6` months, with one more pair (`n=56`).
- **TB medicines: a "yes" without a number of patients is an early start (`DEC-2026-12-28-08`).** Pretomanid in Zimbabwe and Sri Lanka, both 2023, now count as `ministry_pilot`, because WHO's file does not say that 10 patients were started. Medicines in national programmes stay at `40.6..52.6` months (`n=56` → `n=54`); ministry pilots go from `44.2..56.1` (`n=13`) to `44.2..52.6` (`n=15`).
- **Scripts:** a dated source folder that holds only some of the files is no longer read as the newest complete one.
- **Medicine price summary:** `data/medicines/analysis/price_summary.csv` still described `33` countries. It now covers every country in `lag_prices.csv`, and `atlas build` renews it.
- **Citations** copied from the website, the API or Python give the build date beside the version, because two builds can carry the same version number. Zenodo and the DOI stay in their own BibTeX fields.

## [1.3.1] — 2026-12-28

A corrective release. It fixes figures and claims in `v1.3.0` that did not match the data or the sources, corrects two dates, and applies four method decisions taken in review (`DEC-2026-12-28-07` to `DEC-2026-12-28-10`). The method decisions move several headline medians; the table below gives each one before and after.

### The Atlas in this release
- **Coverage:** `30` products in `33` countries (`990` product-country pairs), `4,020` milestones (`1,237` found, from `268` sources), `9,306` lag rows (`2,860` computed), `1,252` annual prices, and `27` ratified ADRs. One source and four ADRs are new.
- **Headline medians:** changed by the method decisions, as follows. Months, clean pairs only.

| Figure | `v1.3.0` | `v1.3.1` | Why |
| :--- | :---: | :---: | :--- |
| Vaccines, approval to rollout (`M1 → M6`), completed first introductions | `84.2..92.7` (`n=88`) | `84.5..93.0` (`n=86`) | Rotarix in Mexico and Brazil set aside |
| Vaccines, counting countries still waiting | `150.8..156.0` | `150.8..160.3` | same |
| Vaccines, counting waiting, without meningococcal A | `138.0..142.1` | `138.8..148.1` | same |
| Vaccines, WHO PQ to registration (`M2 → M3`) | `3.1..7.4` (`n=27`) | `-8.1..-4.6` (`n=17`) | Uganda, Zimbabwe and Tanzania register dates are latest-possible |
| Vaccines, registration to rollout (`M3 → M6`) | `11.2..17.7` (`n=27`) | `11.2..18.3` (`n=17`) | same |
| Vaccines, pairs with every date from approval to rollout, `M1 → M6` | `73.2..77.8` (`n=24`) | `72.2..74.1` (`n=13`) | same |
| Medicines, national programmes (`M1 → M6`) | `24.9..36.1` (`n=50`; `49` bounded) | `40.6..52.6` (`n=51`; `37` bounded) | TB rollout needs 10 patients in a year |
| Medicines, ministry pilots (`M1 → M6`) | `46.6..47.6` (`n=6`) | `44.2..56.1` (`n=13`) | TB starts below 10 patients are counted here |
| Medicines, all rollout scopes (`M1 → M6`) | `37.4..38.3` (`n=63`) | `44.2..52.6` (`n=71`) | same two |
| Medicines, approval to registration (`M1 → M3`) | `21.1..22.8` (`n=56`) | `19.1` (`n=33`) | register dates in the three countries |
| Medicines, WHO PQ to registration (`M2 → M3`) | `3.6..6.4` (`n=59`) | `6.4` (`n=35`) | same |
| Medicines, share of the lag after WHO PQ, all rollout scopes | `9%..34%` (`n=58`) | `9%..31%` (`n=66`) | TB threshold and the paediatric dolutegravir date |
| Diagnostics, national TB laboratory programmes (`M1 → M6`) | `32.1..45.0` (`n=19`) | `32.1..45.0` (`n=18`) | Xpert MTB/RIF Ultra in Botswana is latest-possible |
| Xpert MTB/RIF Ultra (`M1 → M6`) | `18.1..25.5` (`n=4`) | `15.0..17.0` (`n=3`) | same |
| Biologics, approval to registration (`M1 → M3`) | `56.4..68.4` (`n=25`, `7` countries) | `12.6..16.9` (`n=16`, `4` countries) | register dates in the three countries |
| Biologics, national programmes (`M1 → M6`) | `193.2..205.1` (`n=3`) | no clean median (`8` bounded) | the three rollout years are latest-possible |

The share of the vaccine lag that falls after WHO prequalification is unchanged (`77%..79%`). `51` of the `191` rows in `findings.csv` change; `atlas diff` lists them.

### Method decisions applied
- **Registers that list only licences in force (`DEC-2026-12-28-07`).** Every registration date read from the registers of Uganda, Zimbabwe and Tanzania is now a latest-possible date (`upper_bound`), as dates from Kenya's and Ethiopia's registers already were: `22%` of the registration numbers in Uganda's February 2022 edition are gone from the April 2024 edition, and every entry in the other two registers on 10 December 2026 is a current licence. `58` registration dates that were clean are now bounded (`26` medicines, `23` vaccines, `9` biologics), and Rotarix in Uganda is excluded as below. `registry/countries.json` says so, and `scripts/check_in_force_registers.py` recomputes the counts from the saved registers.
- **Rotarix in Uganda (`DEC-2026-12-28-07`).** The two editions of Uganda's register give 2009 and 2013 for the same registration number. The date is marked `exclude` until the National Drug Authority's records settle it.
- **TB medicines: rollout needs 10 patients in a year (`DEC-2026-12-28-08`).** For bedaquiline, delamanid and pretomanid, rollout is the first year a national programme told WHO that at least 10 patients were started. One patient used to be enough: Kenya's bedaquiline rollout moves from 2015 (one patient) to 2017. `25` of the `75` TB rollout dates move later, and `11` pairs that never reach 10 patients keep their date but count as `ministry_pilot`.
- **Rotarix in Mexico and Brazil (`DEC-2026-12-28-09`).** Both countries registered Rotarix before the European approval that starts its clock, so their approval-to-rollout lags (`-1.7..10.3` months) did not measure a wait. The clock is unchanged; the two pairs are kept out of the clean median.
- **Rollout years from coverage starts, regimen changes and study periods (`DEC-2026-12-28-10`).** Trastuzumab in Indonesia (2010), rituximab in Indonesia and Botswana (2014) and Xpert MTB/RIF Ultra in Botswana (2019) are now latest-possible dates. The three biologic rows were the whole biologic national-programme figure, so that figure is no longer quoted.
- **Xpert MTB/RIF clock.** The clock still starts at the April 2009 CE-IVD marking (`DEC-2026-12-28-06`). The README, the brief and the methodology now give beside it the figure timed from WHO's endorsement in December 2010, which is 20 months shorter.

### Corrected
- **Launch brief, diagnostics.** The brief said diagnostics had no clean median while its own table gave `36.0..53.0` months over `23` pairs. That table pooled `4` HIV self-testing pilots with national programmes, against `DEC-2026-12-28-05`. The brief now gives the national-programme figure the data and the README already gave, `32.1..45.0` months (`n=19` clean; `19` upper-bounded excluded), and reports the pilots separately.
- **Citation in `DEC-2026-12-28-06`.** The paper behind the April 2009 CE-IVD date for `Xpert MTB/RIF` (PMID `25373876`, PMC `PMC5875728`) is Shinnick TM, Starks AM, Alexander HL, Castro KG. *Expert Rev Mol Diagn* 2015 ([doi:10.1586/14737159.2015.976556](https://doi.org/10.1586/14737159.2015.976556)). The decision named other authors. The quoted sentence and the date are unchanged. The ledger entry was corrected in place because the error was in the citation, not in the decision.
- **`xpert_mtb_ultra` / Bangladesh / `M4`: `2014-06-27` → `2022-10-03`.** The Global Fund file dates two orders (`BGD/IH/24/25158`, `BGD/IH/24/25163`) 27 June 2014, three years before `Xpert MTB/RIF Ultra` existed; their order numbers and their deliveries in November 2024 and March 2025 point to 2024. The first order with a plausible date is `BGD/IH/22/12994` of 3 October 2022. The date is an upper bound, so no clean median used it. Two bounded lag rows change (`C`: `-126.2..-114.2` → `-26.9..-14.9` months; `D`: `109.2` → `10.0` months). The correction is a curated row in `data/diagnostics/reference/extra_milestones.csv`. A scan of all `99,347` transactions in the file found no other implausible order date behind a date in the Atlas.

- **Paediatric dolutegravir (`dtg_ped`) / `M2`: `2021-03-16` → `2020-11-19`.** The milestone is the earlier of WHO prequalification and US FDA tentative approval. The FDA's list of antiretrovirals approved for the PEPFAR programme gives 19 November 2020 for dolutegravir 10 mg tablets for oral suspension (NDA `214521`, Mylan); the Drugs@FDA download the build reads does not carry that application, so the build took the next one (NDA `214566`, 16 March 2021). The FDA list is archived and the date is a curated row in `data/medicines/reference/extra_milestones.csv`. No headline median moves.

### Added
- **Related work cited in the launch brief:** Wang R, Chen J, Huang Y, Xu M. Global disparities in regulatory approval of prophylactic vaccines, 2005–2024. *J Glob Health* 2026;16:04145 ([doi:10.7189/jogh.16.04145](https://doi.org/10.7189/jogh.16.04145)), with what it measures and why its figures and the Atlas's are not like for like.
- **ORCID iD:** the author's ORCID iD, [0000-0002-8825-2629](https://orcid.org/0000-0002-8825-2629), stands beside their name in the website's footer, the README, the Hugging Face card, `CITATION.cff`, `codemeta.json` and `.zenodo.json`. From this release on, Zenodo shows it by itself.

### Claims brought into line with what was done
- **Self-checks are called self-checks.** `benchmarks/red_team_audit.py` and `benchmarks/agent_eval_20q.py` are scripted assertions the project runs on its own data. Their reports and the README described them as an "External Domain Reviewer Red-Team Audit" by "8 personas" and an "AI Agent Evaluation Benchmark". No outside reviewer and no AI model takes part in either. They are now labelled as an automated consistency audit and a scripted query check of the MCP interface, and the README, the brief and [`audit/red_team_protocol.md`](audit/red_team_protocol.md) say that no reviewer outside the project has audited the Atlas yet. File names and JSON keys are unchanged.
- **Coverage is stated.** The README and the brief now say how much of the `990`-pair grid has dates: `544` pairs have at least one dated country milestone, `120` have both registration (`M3`) and rollout (`M6`), and `468` of the `1,179` dated country milestones (`40%`) are Global Fund order and delivery records, which are upper bounds.
- **Provenance wording.** "100% backed by archived SHA-256 bytes" becomes "tied to a source file recorded with its SHA-256". `atlas check` compares recorded hashes and re-reads quotes for `28` registration findings; it does not re-read every quote.
- **Launch brief, countries.** The brief no longer lists the five "fastest" and five "longest" introductions by named country, and no longer gives a median per country, which rested on `1` to `6` pairs each. It gives the spread of clean lags and the number of clean pairs per country, and says countries are not ranked. The negative lower ends (`Rotarix` in Mexico and Brazil, registered before the European approval that starts its clock) are explained where they appear.
- **Launch brief, regulators.** Registers are no longer called "opaque". The brief says what each register's date means, and that the time from WHO prequalification to national registration includes the time before a company applies, so it does not measure how fast a regulator works. The policy suggestions are marked as the authors' reading; the Atlas measures intervals, not causes.
- **Launch brief, cohorts.** The section is no longer headed "Cohort Acceleration": the vaccine cohort table does not show a steady shortening, and recent cohorts hold only the countries that have already introduced.

### Verifier
- **A change of caveats counts as a change.** `atlas verify` compared dates only, so a median moved by a new caveat looked like an unexplained shift in an untouched modality and was refused. It now compares caveats with the base as well. A median shift that follows a caveat change is sent to a person (`caveat_driven_shift`, Tier 2); a shift with no change of dates or caveats behind it is still refused.

### Still open
- CE-IVD marking is kept as the approval that starts the Xpert MTB/RIF clock. Whether a CE-IVD marking of that period counts as a stringent approval is a judgement, which is why the figure timed from WHO's endorsement is given beside it.
- No reviewer outside the project has audited the data yet.

## [1.3.0] — 2026-12-28

Deepens multi-modality rollout coverage (`+44` `not_found` → `found` milestones and `1` M1 upgrade across `34` newly archived open-access PubMed/PMC primary sources), ratifies `DEC-2026-12-28-05` separating diagnostic pilots/policy adoption from national programme headlines, and ratifies `DEC-2026-12-28-06` anchoring `Xpert MTB/RIF` M1 to its April 2009 European CE-IVD marking.

### The Atlas in this release
- **Coverage:** `30` products in `33` countries (`990` product-country pairs), with `4,020` milestones (`1,237` found, `+44`, from `267` sources), `9,306` lag rows (`2,860` computed, `+48`), `1,252` annual prices, and `23` ratified ADRs.
- **Vaccines, first approval to first use (completed first introductions):** `84.2..92.7` months (`n=88` clean, `+13`; range `-1.7..238.3` mo). Another `79` combinations of country and vaccine type are still waiting; counting them gives a Kaplan-Meier median of `150.8..156.0` months (`138.0..142.1` without meningococcal A). Clears `44` of `68` `brand_unknown` pairs (`65%` reduction → `24` remaining) and unlocks country medians for `PHL`, `PER`, `COL`, `MEX`, and `ARG`.
- **Medicines, first approval to first use (national programmes only):** `24.9..36.1` months (`n=50` clean; `49` upper-bounded excluded). Unchanged.
- **Diagnostics, first approval to first use (national programmes only, `DEC-2026-12-28-05` & `DEC-2026-12-28-06`):** `32.1..45.0` months (`n=19` clean, nearly `5x` growth from `n=2`; `19` upper-bounded excluded). Product cohorts reveal clear generational acceleration: `Xpert MTB/RIF` (`2009-04` CE-IVD M1, `n=15` clean, `44.1..57.0` mo; `18` year-2011 rows kept `upper_bound`) vs. `Xpert MTB/RIF Ultra` (`2017-03` M1, `n=4` clean, `18.1..25.5` mo). `OraQuick HIV Self-Test` (`ministry_pilot`: `n=4` clean `36.0..60.0` mo + `3` bounded) is reported separately under `DEC-2026-12-28-05`.
- **Biologics, approval to national registration (`M1 → M3`):** `56.4..68.4` months (`n=25` clean across `7` countries; `11` upper-bounded excluded). **Biologics, first approval to first use (`national_programme` only, `DEC-2026-12-28-04`):** `193.2..205.1` months (`n=3` clean — Indonesia trastuzumab/rituximab and Botswana rituximab `2014`, the first clean Sub-Saharan African biologic national programme lag — plus `5` upper-bounded rows including Botswana trastuzumab `2017` and Mexico insulin glargine `2019-01`); `policy_adoption` (`n=6` clean `137.2..138.1` mo + `2` bounded) is reported separately.

### Sprint 1 — Biologics & Diagnostics M6 Depth (`+20` M6 milestones, `DEC-2026-12-28-05`)
- **Biologics M6 (`+10`):** National programmes in Indonesia (`trastuzumab` `2014-01`, `rituximab` `2014-01`), Mexico (`trastuzumab` `2007`, `rituximab` `2012`, `upper_bound`), and South Africa (`rituximab` `2012`, `upper_bound`), plus `policy_adoption` dates in South Africa (`trastuzumab` `2017-10`, `insulin_glargine` `2017-08`), Brazil (`insulin_glargine` `2019-03`), and Morocco (`trastuzumab` `2008`, `rituximab` `2008`, `upper_bound`).
- **Diagnostics M6 (`+10`):** `Xpert MTB/RIF Ultra` national TB rollouts in Botswana (`2018-09`), Uganda (`2019-07`), and Rwanda (`2020`, `upper_bound`), `Xpert MTB/RIF` in Argentina (`2011`, `upper_bound`) and Morocco (`2011`, `upper_bound`), and `OraQuick HIV Self-Test` `ministry_pilot` rollouts in Malawi (`2015-09`), Zambia (`2015-09`), Zimbabwe (`2015-09`), Viet Nam (`2016-05`), and Eswatini (`2018-01`, `upper_bound`).
- **Diagnostic Headline Rule (`DEC-2026-12-28-05`):** Extends `DEC-2026-12-25-01` (2) and `DEC-2026-12-28-04` to diagnostics so pooled diagnostic headlines count `m6_scope == 'national_programme'` only while reporting `ministry_pilot` and `policy_adoption` in separate groups across Python, Netlify Edge API, Web Atlas, and SQL Lab. Also aligns SQLite `ROUND_EVEN` tie rounding (`18.05 → 18.1`) with DuckDB and Python.

### Sprint 2 — High-ROI Deepening (`+24` M6 milestones, `1` M1 upgrade, `DEC-2026-12-28-06`)
- **Xpert MTB/RIF April 2009 CE-IVD M1 (`DEC-2026-12-28-06`):** Amends `DEC-2026-12-25-01` (1) to update `xpert_mtb_rif` `M1` from `2010-12` (`upper_bound`) to `2009-04` (`month`, clean; archived `PMC5875728` / `PMID 25373876`), unlocking `15` clean post-2011 national TB programme lags while retaining M6 `upper_bound` on all `18` year-2011 rows.
- **Vaccine `brand_unknown` Resolution (`+19` brand events across `8` middle-income countries):** Resolves `13` first introductions (`BRA`/`COL`/`PHL` Synflorix, `ARG`/`MAR` Prevenar 13, `ARG`/`COL`/`MAR`/`MEX`/`PER`/`PHL` Rotarix, `COL` Gardasil, `IDN` Rotavac) and `6` brand switches (`MEX`/`PER`/`PHL` Prevenar 13, `MAR`/`PER` Synflorix, `MEX` RotaTeq) from archived PMC OA literature.
- **Biologics & Diagnostics M6 (`+5`):** Botswana `rituximab` (`2014`, clean `national_programme`), Botswana `trastuzumab` (`2017`, `upper_bound`), Mexico `insulin_glargine` (`2019-01`, `upper_bound`), and `OraQuick HIV Self-Test` `ministry_pilot` rollouts in Kenya (`2017-11`, `upper_bound`) and South Africa (`2018-04`, `upper_bound`).

## [1.2.2] — 2026-12-28

Adds `12` primary-source milestones across biologics, diagnostics, and WHO Collaborative Registration pathways, ratifies `DEC-2026-12-28-04` separating biologic `policy_adoption` from `national_programme` headlines, embeds the Zenodo concept DOI across all citations, and ships zero-dependency standalone PyPI packaging (`lag-atlas`) and Official MCP Registry metadata (`io.github.Akinloluwinc/access-lag-atlas`).

### The Atlas in this release
- **Coverage:** `30` products in `33` countries (`990` product-country pairs), with `4,020` milestones (`1,193` found, `+12`, from `231` sources), `9,306` lag rows (`2,812` computed, `+19`), `1,252` annual prices, and `21` ratified ADRs.
- **Vaccines, first approval to first use (completed first introductions):** `91.7..96.7` months (`n=75`). Unchanged.
- **Medicines, first approval to first use (national programmes only):** `24.9..36.1` months (`n=50`). Unchanged (`+3` Brazil CONITEC `policy_adoption` dates added and reported separately).
- **Diagnostics, first approval to first use (national programmes):** `9.1..22.0` months (`n=2` clean `Xpert MTB/RIF Ultra` lags in South Africa `2017` and Brazil `2019`; small-`n` warning applies; all `31` `Xpert MTB/RIF` lags remain bounded and excluded).
- **Biologics, approval to national registration:** `56.4..68.4` months (`n=25`, in `7` countries). **Biologics, first approval to first use:** `n=0` clean `national_programme` pairs; `policy_adoption` (`n=3`, Brazil CONITEC: `166.0` months) is reported separately under `DEC-2026-12-28-04`.

### Track 1 — Primary-Source Data Depth (`+12` `not_found` → `found` milestones, `0` overwrites)
- **Brazil CONITEC official incorporation ledger (`bra_conitec_2026_12_27`):** `6` `policy_adoption` M6 dates in Brazil — biologics (`trastuzumab` `2012-07-26`, `rituximab` `2012-09-11`, `tocilizumab` `2012-09-11`) and medicines (`dtg50` `2015-10-29`, `dlm` `2020-08-26`, `pa` `2023-09-22`).
- **WHO WLA-CRP (`who_wla_crp_2026_12_28`):** `len_inj` M3 (`who_crp`, mandatory `upper_bound`) in Mozambique (`2026-01-13`) and Uganda (`2026-01-05`).
- **WHO CRP IVD (`who_crp_ivd_2026_12_28`):** `oraquick_hiv_st` M3 (`who_crp`, mandatory `upper_bound`) in Nigeria (`2023-09-06`, Reg `03-7073`) and Rwanda (`2020` year from `0541/Rwanda FDA/2020-R1`; renewal date `2025-07-31` excluded).
- **Xpert MTB/RIF Ultra national rollouts (machine-verified PMC XML):** South Africa NHLS (`2017`, `pmc10605857_zaf_nhls_ultra`) and Brazil SUS (`2019`, `pmc13456686_bra_ultra`).

### Biologic Headline Rule (`DEC-2026-12-28-04`)
- Pooled biologic `Total (M1 → M6)` headlines count `m6_scope == 'national_programme'` only across `atlas/build.py`, `atlas/query.py`, `netlify/functions/api.mts`, `web/js/app.js`, `web/js/sql_lab.js`, and `atlas/verifier.py`, keeping CONITEC `policy_adoption` dates separate so reimbursement recommendations are never pooled with confirmed patient-level national rollouts.

### PyPI Packaging (`lag-atlas`), Official MCP Registry & Citation Fixes
- **Standalone PyPI distribution (`atlas/cache.py`, `pyproject.toml`, `.github/workflows/publish-pypi.yml`):** Pure-Python-stdlib `lag-atlas` package with zero external dependencies, automatic SHA-256-verified cache hydration from `https://accesslagatlas.org`, `lag-atlas cache` / `lag-atlas mcp` / `lag-atlas-mcp` entrypoints, and OIDC Trusted Publishing workflow.
- **Official MCP Registry (`distribution/mcp-registry/server.json`):** Aligned with schema `2025-12-11` under `io.github.Akinloluwinc/access-lag-atlas` (Streamable HTTP `https://accesslagatlas.org/mcp` + PyPI `uvx lag-atlas mcp`) with `<!-- mcp-name: io.github.Akinloluwinc/access-lag-atlas -->` ownership marker in `README.md`.
- **DOI, Authors & Year:** The concept DOI [10.5281/zenodo.25713537](https://doi.org/10.5281/zenodo.25713537), Zenodo-aligned author strings (`Akinloluwa, Olaoluwa` and `Access Lag Atlas Contributors`), and release-date year stand in the README, citation files, dataset descriptions, and every citation returned by the Web Atlas, REST API, and MCP server.

## [1.2.1] — 2026-12-28

Made so that Zenodo can archive the Atlas and give it a DOI. The notes of `1.2.0` opened with the figures for `28` countries, and its citation file gave 23 December 2026 as the release date. This release puts both right. It also corrects three registration dates in Mexico.

### The Atlas in this release
- **Coverage:** `30` products in `33` countries (`990` product-country pairs), with `4,020` milestones (`1,181` found, from `226` sources), `9,306` lag rows (`2,793` computed) and `1,252` annual prices.
- **Vaccines, first approval to first use (completed first introductions):** `91.7..96.7` months (`n=75`). Another `79` combinations of country and vaccine type are still waiting. Counting them gives an estimated median of `162.8..174.8` months, or `148.1..150.8` without meningococcal A.
- **Medicines, first approval to first use (national programmes only):** `24.9..36.1` months (`n=50`).
- **Biologics, approval to national registration:** `56.4..68.4` months (`n=25`, in `7` countries).
- **GeneXpert:** no median, because all `31` lags are bounded.

### Three registration dates in Mexico corrected (`DEC-2026-12-28-03`)
- **Trastuzumab `2000`, rituximab `1998`, insulin glargine `2001`.** The Atlas said "no later than" `2019-11-11`, `2010` and `2001`. COFEPRIS's yearly lists start in 2001, and the first two dates belong to later products by other makers. COFEPRIS's list of reference biotech medicines (version 9, February 2020) gives the original brands with their registration numbers: Herceptin `202M2000`, MabThera `248M98` and Lantus `189M2001`. A number keeps the year in which it was first given.
- **How this was checked.** The list has `45` numbers from 2001 to 2016. `44` of them stand beside the same brand in the yearly list of that year, and one is missing from the list of 2009.
- **The biologics figure moves:** `98.2` → `56.4..68.4` months (`n=22` → `25`, still in `7` countries), because these three lags are now measured. `11` "no later than" lags are left out instead of `14`. No other headline figure changes.

### Corrected descriptions
- **Release date.** `CITATION.cff` and `codemeta.json` give 28 December 2026. A test compares them with the first entry of this file.
- **Citation file.** `CITATION.cff` did not pass the check of its own format, because the preferred citation had the type `dataset`, which that format does not have. The type is now `data`.
- **Diagnostics.** The citation file and the Zenodo description called all four diagnostics WHO-prequalified. WHO endorsed the first GeneXpert test (`xpert_mtb_rif`) and did not prequalify it.
- **Ranges in the brief.** Its table of registration pathways gave only the lower end of each median from approval to registration. It now gives both ends, and so does the breakdown by pathway in the API and the MCP server (`approval_to_reg_clean_median_high`).
- **Source files.** The Zenodo description says that the archived source files are not included, and where they are listed.
- **Decisions.** The README counted `17` decisions, and there are `20`. The header of `METHODOLOGY.md` names the rules ratified on 28 December (`DEC-2026-12-28-02`, `DEC-2026-12-28-03`).

## [1.2.0] — 2026-12-27

_Except under "Five more countries" and "Rules corrected", the figures in this section are for `28` countries. The current figures are under `1.2.1`._

Phase 2 Wave 2 cross-continental expansion (**20 → 28 countries** across Africa, Asia, and Latin America), launch of two new product modalities (**Diagnostics** and **Biologics**, scaling from **22 → 30 products** and **440 → 840 product-country pairs**) under Tier 2 ADR `DEC-2026-12-23-01`, and ratified headline counting rules under Tier 2 ADR `DEC-2026-12-25-01`.

### Ratified Headline Counting Rules (`DEC-2026-12-25-01`)
- **Vaccines (`Total M1 → M6`, completed first introductions):** `91.2..96.7` months (`n=74` clean; `7` lower-bound excluded), always quoted alongside the `67` country and vaccine-type combinations still waiting and a Kaplan-Meier waiting-inclusive estimate of `150.8..156.0` months (`138.0..148.1` without meningococcal A). `query_lags` reports `not_introduced_count` and `findings.csv` includes a `waiting` column.
- **Medicines (`Total M1 → M6`, national programmes only):** `24.2..36.1` months (`n=46` clean; `45` upper-bound excluded); `policy_adoption` and `ministry_pilot` scopes are reported separately. Injectable artesunate (`as_inj`) `M1` carries `upper_bound`.
- **Diagnostics (`Total M1 → M6`, GeneXpert TB):** No clean median quoted while `0` clean pairs remain (`xpert_mtb_rif` `M1` WHO endorsement carries `upper_bound` because European CE-IVD marking came earlier, and `2011` WHO lab first-year dates carry `upper_bound`).
- **Biologics (`Approval → Registration M1 → M3`):** `115.3` months (`9.6` years; `n=21` clean across `6` countries with usable registers; `11` upper-bound excluded).
- Exact tie rounding (`91.2`, matching Python `round(med, 1)`) aligned across Python, Netlify Edge API, Cloudflare Worker, and Web Atlas.

### Corrections of 28 December 2026
- **Pooled medicine figures count national programmes only (`DEC-2026-12-25-01`).** The published SQL and Python examples, SQL Lab, the first notebook, `atlas stats`, the launch brief, the API's country and bottleneck summaries, and the website's waterfall and cohort charts still mixed in pilots and policy years (`33.9..36.4` months, `n=56`). They now give the headline (`24.2..36.1` months, `n=46`). Figures for a single product still count every rollout, with a warning. In the brief, the 2012 medicine cohort changes from `60.1..72.1` to `24.1..36.1` months. No date or lag changed.
- **Published queries round as the headline does.** `ROUND_EVEN` gives `91.2` and `24.2` where `ROUND` gave `91.3` and `24.3`.
- **Limits on `run_sql`.** A query is stopped after 5 seconds, or at 256 MB of memory on the public API, and returns at most 500 rows and 2 MB. A batch may hold 20 messages, and one address may send 100 requests a minute. `run_sql` now has `MEDIAN` and `ROUND_EVEN`.

### Evidence form, 28 December 2026
- **Accepted dates now reach the tables.** A submitted medicine date was lost at the next build, and a first vaccine rollout did not change the status of the country. `atlas build` now makes these tables from the curated files each time. A rollout type or pathway stays as it was submitted (`data/reference/submitted_scopes.csv`).
- **Only what was compared is called verified.** Every PDF goes to a person, and so does a passage that does not name the product, the country or the date. A passage about another product is refused (`atlas/evidence.py`, `registry/names.json`).
- **The form works from the public repository.** The check no longer needs labels. A maintainer starts it for one issue at a time, as [`docs/EVIDENCE_INTAKE.md`](docs/EVIDENCE_INTAKE.md) describes. In the public repository, a new date no longer fails because its source file is kept in the private archive: a person checks it there.
- **Corrected labels in `lag_prices.csv`.** The `26` rows for injectable artesunate still had the bounds from before `DEC-2026-12-25-01`: `17` said the lag was clean where it is a `lower_bound`, and `9` said `upper_bound` where it is an `unknown_bound`. `atlas check` now compares this table with `lags.csv`. No date or lag changed.
- **Three notes repaired.** A missing quotation mark had cut or mixed up the notes of Rotarix in Brazil (`M6`), Prevenar 13 in Malawi (`M6`) and lenacapavir in Kenya (`M5`).

### Five more countries, 28 December 2026 (`DEC-2026-12-28-01`)
- **Added Colombia (`COL`), Mexico (`MEX`), Argentina (`ARG`), Egypt (`EGY`) and Morocco (`MAR`).** The Atlas now covers `33` countries and `990` product-country pairs, with `4,020` milestones (`1,181` found) and `9,306` lag rows (`2,793` computed). The new countries bring `600` milestone rows, of which `61` are found. No earlier date changed.
- **Mexico's registration dates** come from the yearly COFEPRIS lists of newly issued registrations, 2001 to 2026 (`scripts/registers_wave3a.py`). No registration dates could be read for the other four countries: their registers are blocked, need a CAPTCHA, or print no registration date.
- **Headline figures move because more countries are counted, and through the corrections below:**
  - Vaccines, completed first introductions: `91.2..96.7` → `91.7..96.7` months (`n=74` → `75`). Combinations still waiting: `67` → `79`. The estimate that counts them: `150.8..156.0` → `162.8..174.8` months, and without meningococcal A `138.0..148.1` → `148.1..150.8`.
  - Medicines, national programmes: `24.2..36.1` → `24.9..36.1` months (`n=46` → `50`).
  - Biologics, approval to registration: `115.3` → `98.2` months (`n=21` → `22`, in `7` countries).
  - GeneXpert: `27` → `31` lags, all still bounded, so there is still no median.

### Rules corrected, 28 December 2026 (`DEC-2026-12-28-02`)
- **"Other brand" now needs a source.** `68` vaccine pairs in `12` countries said that the country uses another brand, although the Atlas has no record of one. The rule read it from the shipment reports, which cover only supplies through Gavi. These pairs now have the role `brand_unknown` ("brand not known"), and M6 is `not_found`. `35` of them are in the first `28` countries. The lags that do not need M6 are now computed for these pairs (`78` more rows).
- **Malaria-free countries no longer count as waiting for a malaria vaccine.** WHO has certified Morocco (2010), Argentina (2019) and Egypt (2024). They have the role `not_needed`, and [`data/reference/vaccine_not_needed.csv`](data/reference/vaccine_not_needed.csv) holds the reason and the source.
- **Bedaquiline in Argentina: first use `2018`, not `2014`.** The programme answered "yes" for 2014 and 2015, but with 0 patients started. The year is a latest-possible date, because there is no answer for 2016 and 2017.

### Cross-Continental Expansion (Asia & Latin America)
- Added 8 global anchor countries across 4 WHO regions: **India (`IND`)**, **Indonesia (`IDN`)**, **Philippines (`PHL`)**, **Bangladesh (`BGD`)**, **Pakistan (`PAK`)**, **Viet Nam (`VNM`)**, **Brazil (`BRA`)**, and **Peru (`PER`)** (`20` AFRO, `3` SEARO, `2` WPRO, `1` EMRO, `2` PAHO).
- Archived and parsed **Brazil ANVISA** open regulatory registers (`scripts/registers_wave2.py`):
  - `DADOS_ABERTOS_MEDICAMENTOS.csv` (230,420 entries retaining `144,643 Inativo` + `85,777 Ativo` rows with original approval day preserved: `MabThera` `1998-06-29`, `Herceptin` `1999-09-16`, `Lantus` `2000-11-10`, `Rotarix` `2005-07-11`, `Gardasil` `2006-08-28`, `Actemra` `2009-01-19`, `Prevenar 13` `2010-04-19`, `Tivicay` `2014-02-24`, `Apretude` `2023-06-05`, `Deltyba` `2023-07-25`).
  - `TA_PRODUTO_SAUDE_SITE.csv` (117,519 IVD/medical device entries: `Xpert MTB/RIF Ultra` `2018-02-19`, `Xpert MTB/XDR` `2022-03-14`, `OraQuick HIV Self-Test` `2025-05-26`).
- Documented non-bulk Wave 2 NRA portals (`IND` CDSCO, `IDN` BPOM, `PHL` FDA, `BGD` DGDA, `PAK` DRAP, `VNM` DAV, `PER` DIGEMID) honestly as `unavailable` in `registry/countries.json` and added them to `registry/watchers.json` (`37` total targets).

### Two New Product Modalities (`diagnostic` + `biologic`)
- **Diagnostics (`4` IVDs — `scripts/build_diagnostics.py`):** `xpert_mtb_rif`, `xpert_mtb_ultra`, `xpert_mtb_xdr`, `oraquick_hiv_st` backed by WHO PQ IVD CSV (`437` IVDs), WHO Global TB Laboratories (`lab_xpert`, `27/28` countries), Brazil ANVISA IVD register, and Global Fund PQR diagnostic purchase orders, deliveries, and nominal USD unit prices (`250` diagnostic price rows).
  - All `27` `xpert_mtb_rif` country lags carry formal bounds under `DEC-2026-12-25-01` (no clean diagnostics median quoted), while WHO PQ IVD (`M2`) trailed Global Fund deliveries of `Xpert MTB/RIF Ultra` (`2024`) and `Xpert MTB/XDR` (`2025`) by 5–6 years.
- **Biologics (`4` mAbs & insulin analog — `scripts/build_biologics.py`):** `trastuzumab`, `rituximab`, `insulin_glargine`, `tocilizumab` backed by archived Drugs@FDA & EMA M1, WHO PQ Biotherapeutics M2 (`13–23` years after M1), and M3 across all 10 archived national registers (excluding ADCs like `Kadcyla`/`Enhertu` and fixed-dose combinations like `Phesgo` / `Soliqua`).
  - Clean unbounded `Approval → Registration (M1 → M3)` median across `n=21` clean pairs (`11` upper-bounded excluded): **`115.3` months (9.6 years)** (range `0.1` mo [`BRA Actemra`] to `255.2` mo [21.3 years in Sub-Saharan Africa]).

### Platform, Distribution & Automation
- Scaled compiled corpus to **3,420 milestones** (`1,120` found across `220` primary sources), **7,896 lag rows** (`2,527` computed), **1,217 annual price observations**, **173 reproducible findings**, **17 ratified ADRs**, and **37 SHA-256 watcher targets**.
- Upgraded Interactive Web Atlas (`web/`), Python SDK (`AtlasClient`), MCP Server, Netlify Edge API (`9` MCP tools incl. read-only `run_sql`, `6` `atlas://*` resources), Cloudflare Worker, DuckDB-WASM SQL Lab, and Launch Brief to full 4-modality parity.
- Published live at **https://accesslagatlas.org** and **https://huggingface.co/datasets/akinloluwa/lag-atlas** (`29` verified files: `12` Parquet + `12` CSV + MLCommons Croissant 1.0 + Frictionless DataPackage + SHA-256 manifest), and hardened `.github/workflows/evidence-intake.yml` with maintainer-applied `intake:approved` gating and SSRF protection.

## [1.1.0] — 2026-12-22

Phase 2 Wave 1 expansion scaling Access Lag Atlas from **13 → 20 African countries** (**440 product-country pairs**) under Tier 2 ADR `DEC-2026-12-22-07`.

### Geographic Expansion & Live National Register Forensics
- Added 7 priority African markets (`ZAF`, `MWI`, `CIV`, `CMR`, `BWA`, `NAM`, `SWZ`) to both vaccine and medicine slices (`registry/countries.json`, `data/countries.csv`, `data/medicines/countries.csv`).
- Archived and parsed three new live national regulatory registers (`scripts/registers_wave1.py`):
  - **South Africa SAHPRA** (21,510 entries, 1965–2026, Spearman ρ = 0.8968, retains Canceled/Old Medicine, separate Renewal Date; excludes `ROTAVAC 5 DROPS` from `rotavac`).
  - **Botswana BOMRA BRIMS** (5,856 human medicines, 1997–2026; 95.6% `registration_date` / `BOT<YY>` year agreement; renewal-trap guard converts renewed entries like `BOT0801180` to year-only `2008`; excludes `ROTAVAC 5D`).
  - **Cameroon DPML Répertoire des AMM** (retains expired entries; renewal-trap guard converts renewed entries like `Tivicay 1541601` to year-only `2016`).
- Expanded corpus to **1,804 milestones** (`749` found, 100% SHA-256 archived bytes across `204` primary sources), **4,200 lag rows** (`1,641` computed), **807 annual unit price rows**, **133 findings**, **15 ratified ADRs**, and **26 SHA-256 watcher targets** (`registry/watchers.json`).
- Updated 20-country World Bank WDI & Gavi 2026 context (`sources/context/2026-12-22b/`), regenerated `dist/` SQLite/DuckDB/Parquet/Web Atlas/MCP/REST bundle and reproducible Launch Brief, and passed `atlas check` (0 errors), 24/24 unit tests, 20/20 AI agent eval, and 8/8 Red-Team Audit.

## [1.0.0] — 2026-12-22

First public, citation-grade, AI-native release (**CC-BY-4.0** data · **MIT** code).

### Corpus & Epistemic Constitution (Weeks 1–2)
- Locked v1.0 corpus at **22 essential health products** (`12` vaccines, `10` HIV/TB/malaria medicines) × **13 African countries** (`BFA`, `COD`, `ETH`, `GHA`, `KEN`, `MOZ`, `NGA`, `RWA`, `SEN`, `TZA`, `UGA`, `ZMB`, `ZWE`) = **286 product-country pairs**.
- **1,188 milestones** (`552` found, **100% backed by SHA-256 archived raw bytes** across `186` primary sources), **2,730 lag rows** (`1,189` computed), **663 annual unit price observations** (11/12 vaccines priced including Typbar-TCV; nominal USD/EUR without FX conversion), and **119 reproducible findings**.
- Ratified **14 Architecture & Methodological Decisions** in `DECISIONS.jsonl`, declarative registries (`registry/products.json`, `registry/countries.json`), 14 JSON Schema Draft 2020-12 contracts (`schemas/`), pure deterministic builds (`python3 -m atlas build`), and strictly separated World Bank 2025 / Gavi 2026 investment context (`context_country.csv`).

### AI-Native Query & Distribution Layer (Week 3)
- Compiled multi-format distribution under `dist/`: typed `atlas.sqlite`, `atlas.duckdb`, 12 ZSTD `parquet/*.parquet` tables, 6 epistemic SQL views (`v_clean_lags`, `v_bounded_or_excluded_lags`, `v_open_lags`, `v_milestone_provenance`, `v_price_vs_lag`, `v_regulatory_pathways`), Frictionless `datapackage.json`, MLCommons `croissant.json`, OpenAPI 3.1 `openapi.json`, `llms.txt`, and `llms-full.txt`.
- Shipped pure-stdlib Python SDK (`AtlasClient`), Anti-Hallucination MCP Server (Stdio + Streamable HTTP `POST /mcp`, 9 tools, 6 resources), Read-Only REST API (`/v1/*`), zero-ops Cloudflare Worker scaffold (`deploy/cloudflare-worker/`), 3 verified research notebooks (`notebooks/`), and the **20-Question AI Agent Evaluation Benchmark** (`20/20 PASS`).

### Interactive Web Atlas & Citation Engine (Week 4)
- Shipped zero-build static Interactive Web Atlas (`web/` → synced into `dist/`) with **zero manually typed statistics**, 7 interactive views (Overview & Investor Waterfall, 22 × 13 Heatmap, Cohort Acceleration & Regulatory Pathways, Price vs. Lag, Canonical Product & Country Dossiers with 13-country swimlanes, Browser **DuckDB-WASM SQL Lab**, Methodology & ADRs), Click-to-Verify Provenance Drawer with 1-click citations, and 1-click **Connect AI Agent** modal (<60 ms local load).

### Autonomous Agent Operating System (Week 5)
- Shipped 19-target SHA-256 Watcher Fleet (`registry/watchers.json`, `python3 -m atlas watch`), 5-gate Independent Adversarial Verifier & Tiered Autonomy engine (`python3 -m atlas verify`), public **Submit Primary Evidence** Issue Form & Intake Agent (`python3 -m atlas intake`), 6 GitHub Actions workflows (`.github/workflows/`), and **2/2 passing end-to-end autonomous fire drills**.

### Public Release, Academic Credibility & Distribution (Week 6)
- Added dual licenses (`LICENSE` MIT, `LICENSE-DATA` CC-BY-4.0), academic metadata (`CITATION.cff`, `codemeta.json`, `.zenodo.json`), automated tag-release workflow (`.github/workflows/release-v1.yml`), Hugging Face Datasets card (`distribution/huggingface/README.md`), and Model Context Protocol Registry manifest (`distribution/mcp-registry/server.json`).
- Built zero-hardcoded reproducible **Launch Investment & Research Brief** generator (`python3 -m atlas brief` → `reports/launch_investment_research_brief.md` & `.html`).
- Published External Domain Reviewer Red-Team Audit Protocol (`audit/red_team_protocol.md`) and **8-Persona Red-Team Domain Audit Report** (`audit/red_team_audit_report.md`, `8/8 PASS`).
