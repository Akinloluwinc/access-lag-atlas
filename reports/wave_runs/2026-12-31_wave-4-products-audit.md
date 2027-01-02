# Wave Run Report: `wave-4-products-audit` (2026-12-31, updated 2027-01-01)

- **Repository:** `https://github.com/Akinloluwinc/access-lag-atlas`
- **Branch:** `wave/wave-4-products-audit` (merged with `origin/main` at `afe2db7`; **not merged into `main`**)
- **Autonomy Tier:** **Tier 2** (`ESCALATE_TIER2` — explicit human PR approval required)
- **Decisions:** `DEC-2027-01-01-02` (`status: "ratified"` — Linezolid 600 mg M1 clock starts on `2016-07-11` at WHO PQ `TB299` for TB) and `DEC-2026-12-31-01` (`status: "ratified"` — Wave 4 six-product expansion across all `42` countries)
- **Scope:** Execute Day 5 of `docs/EXPANSION_QUEUE.json`: add **6 priority products** across TB, Hepatitis C, Maternal Health, AMR, Diabetes/NCD, and HIV/Syphilis diagnostics across all **42 countries** (**30 → 36 products × 42 countries = 1,512 pairs**, **6,120 milestones**, **1,689 `found`**) and complete the end-to-end verification and cross-wave readiness audit.

> Sections 1 to 5 describe the wave as it was uploaded (commit `7ef2ece`). Section 6 lists what an independent check changed before the merge. Where they differ, section 6 is right.

## 1. Six Wave 4 Products Added (30 → 36 Products × 42 Countries; +164 `found` Milestones)

| `product_id` | Modality | Area | Display Name | M1 (First Approval) | M2 (WHO PQ) | Found Total | Breakdown |
| :--- | :--- | :--- | :--- | :--- | :--- | ---: | :--- |
| `lzd` | `medicine` | `TB` | Linezolid 600 mg | `2016-07-11` (WHO PQ `TB299` for TB, clean; `DEC-2027-01-01-02`; FDA Zyvox `2000-04-18` in notes) | `2016-07-11` (`TB299`, day) | 94 | M1:1, M2:1, M3:16 (`BRA`/`ZAF`/`BWA` clean; `ETH`/`UGA`/`ZWE` active-only `upper_bound`; `10` WHO CRP `upper_bound`), M4:28, M5:28 (post-`2016-07-11` GF PQR, `upper_bound`), M6:20 (`WHO TB mdrxdr_bpalm_used/tx`: `15` ≥10 `national_programme` + `5` `<10` or no-count `"yes"` `BFA`/`COL`/`LKA`/`SLE`/`ZWE` `ministry_pilot`, all `upper_bound`) |
| `sof` | `medicine` | `Hepatitis C` | Sofosbuvir 400 mg | `2013-12-06` (FDA `Sovaldi`, `NDA 204671`, clean) | `2017-07-20` (`HP001`, day) | 21 | M1:1, M2:1, M3:11 (`BRA`/`BWA` clean; `MLI`/`RWA`/`TZA`/`UGA`/`ZWE` active-only `upper_bound`; `4` WHO CRP `MWI`/`PHL`/`THA`/`ZMB` `upper_bound`), M4:4, M5:4 (`upper_bound`) |
| `carbetocin` | `medicine` | `Maternal Health` | Heat-stable carbetocin | `2020-05` (Swissmedic MAGHP, `upper_bound`, `pmc11194164`) | `2022-07-04` (`RH095`, day) | 14 | M1:1, M2:1, M3:7 (confirmed heat-stable `Carbetocin Ferring` only: `BWA` clean `2026-08-06`; `KEN`/`MLI`/`RWA`/`TZA`/`UGA`/`ZWE` `upper_bound`; `Pabal`/`Duratocin` excluded), M6:5 (`BFA`/`ETH`/`GHA`/`SLE`/`UGA`, `2022`, `ministry_pilot`, `pmc11583826`) |
| `cefiderocol` | `medicine` | `AMR` | Cefiderocol 1 g | `2019-11-14` (FDA `Fetroja`, `NDA 209445`, clean) | `2024-02-22` (`MR001`, day) | 2 | M1:1, M2:1 (WHO's first AMR prequalification; access-gap sentinel with `0` national register, CRP, or GF PQR entries across 42 countries) |
| `semaglutide` | `biologic` | `Diabetes` | Semaglutide | `2017-12-05` (FDA `Ozempic`, `NDA 209637`, clean) | `2026-12-14` (`BT-DM008`, day) | 8 | M1:1, M2:1, M3:6 (type 2 diabetes SC injection only; `Wegovy` and oral `Rybelsus` excluded: `BRA` `2018-08-06`, `ZAF` `2020-07-07`, `BWA` `2026-11-06` clean; `KEN`/`TZA`/`ZWE` `upper_bound`) |
| `bioline_hiv_syphilis_duo` | `diagnostic` | `HIV & Syphilis` | Bioline HIV/Syphilis Duo | `2015-11` (WHO PQ `0179-012-00`, `upper_bound`, `pmc12964639`) | `2015` (`0179-012-00`, year) | 25 | M1:1, M2:1, M3:1 (`BRA` `2015-05-25`, `10071770852`, clean), M4:11, M5:11 (`upper_bound`) |

### Key Forensic & Scope Decisions

1. **Linezolid (`lzd`) TB-specific M1 clock (`DEC-2027-01-01-02`, ratified):** Verified both `sources/medicines/2026-12-31/drugsfda.zip` (`Zyvox` NDA `021130` ORIG `2000-04-18` antibacterial only) and `sources/medicines/2026-12-31/ema_medicines.xlsx` (only `Dovprela` pretomanid combination) contain **zero standalone FDA/EMA TB marketing authorisations** for linezolid. Following `DEC-2026-12-12-02` and `DEC-2026-12-12-03`, `lzd` M1 is set to `2016-07-11` (WHO PQ `TB299`, Hetero Labs), with `Zyvox` `2000-04-18` preserved in notes. Earlier national antibacterial registrations (`BRA` `2000-06-06`, `ZAF` `2002-02-08`, `UGA` `2004`, `BWA` `2012-09-17`, `ZWE` `2016-01-06`) stay verbatim with negative `M1 → M3` lags (`METHODOLOGY.md` Axiom 6), and pre-`2016-07-11` Global Fund deliveries are flagged `before_first_approval` (`METHODOLOGY.md` §5.1) and excluded from M4/M5 and price medians.
2. **Linezolid (`lzd`) M6 alignment with `DEC-2026-12-28-08`:** Extracted from WHO TB `mdrxdr_bpalm_used`/`mdrxdr_bpalm_tx`: `15` countries with ≥10 patients started are tagged `national_programme`, while both `<10` early starts (`BFA`, `COL`, `SLE`) and `"yes"` without a reported patient count (`LKA`, `ZWE`) are tagged `ministry_pilot` (matching `extract_wave3b.py` and `extract_wave3c.py`). Every `lzd` M6 row carries `upper_bound` because linezolid was used in individualized MDR-TB regimens prior to BPaLM.
3. **National-register forensics across all 10 archived registers (`BRA`, `BWA`, `ETH`, `KEN`, `MLI`, `NGA`, `RWA`, `TZA`, `UGA`, `ZAF`, `ZWE`):**
   - `carbetocin`: Only WHO PQ `RH095` heat-stable `Carbetocin Ferring` (Ferring China / Steril-Gene India) is counted (`BWA` clean `2026-08-06`; `KEN`/`MLI`/`RWA`/`TZA`/`UGA`/`ZWE` `upper_bound`). Non-heat-stable/refrigerated `Duratocin` (`BRA`), EU MRP `Pabal` (`ETH`/`NGA`/`ZAF`), variation-only entries (`ETH` `VAR`), and 4-digit renewal-cycle numbers (`NGA` `B4-9085`) are excluded (`not_found`).
   - `sof`: Single-agent 400 mg tablets only; FDCs (`sofosbuvir-ledipasvir`, `sofosbuvir-daclatasvir`, `sofosbuvir-velpatasvir`), renewals (`ETH` `REN`), and 4-digit renewal numbers (`NGA` `B4-8329`) are excluded.
   - `semaglutide`: Type 2 diabetes SC injection (`Ozempic` / WHO PQ `BT-DM008..014`) only; weight-loss `Wegovy` and oral `Rybelsus` are strictly excluded (`BRA`/`ZAF`/`BWA` clean; `KEN`/`TZA`/`ZWE` `upper_bound`).
   - `bioline_hiv_syphilis_duo`: `BRA` ANVISA IVD `2015-05-25` clean; `NGA` `03-3522` excluded as a 4-digit renewal-cycle number; M1 anchored to November 2015 WHO PQ (`pmc12964639`) with `upper_bound`.
4. **Global Fund PQR unit price series added (`+240` annual rows, `1,597 → 1,837`):**
   - `lzd` (`Linezolid 600 mg`): `13` worldwide + `177` country-year rows (`2014–2026`; peak `$5.4800` → low `$0.1600`/tablet, `-97%`, post-M1 `lag_prices.csv` built via shared `scripts/build_med_prices.py:price_line`).
   - `sof` (`Sofosbuvir 400 mg`): `6` worldwide + `5` country-year rows (`2019–2025`; peak `$0.9286` → low `$0.4821`/tablet, `-48%`).
   - `bioline_hiv_syphilis_duo`: `10` worldwide + `29` country-year rows (`11` priced countries).

## 2. Sources Archived (Local Archive + SHA-256 in `sources/manifest.csv`)

14 raw primary files archived locally under gitignored `sources/` (`25.71 MB` total, `14/14` SHA-256 verified against `sources/manifest.csv`; zero archived binaries committed to the public repository):

- **Global regulatory bulk feeds (`2026-12-31`):** `sources/medicines/2026-12-31/{who_pq_medicines.csv, drugsfda.zip, ema_medicines.xlsx}`, `sources/diagnostics/2026-12-31/who_pq_ivd.csv`.
- **Brazil ANVISA open data (`2026-12-31`):** `sources/registers/BRA/2026-12-31/{anvisa_medicamentos.csv.gz, anvisa_produtos_saude.csv.gz}`.
- **WHO PQ product pages (`2026-12-31`):** `sources/web/2026-12-31/{who_pq_rh095_carbetocin.html, who_pq_mr001_cefiderocol.html, who_pq_tb299_linezolid.html, who_pq_hp001_sofosbuvir.html, who_semaglutide_2026.html}`.
- **Open-access PubMed Central XMLs (`2026-12-31`):** `sources/web/2026-12-31/{pmc11194164.xml, pmc11583826.xml, pmc12964639.xml}`.
- **Reused archived feeds:** `gf_pqr_transactions.csv.gz`, `who_crp_registered_products.xlsx`, `who_tb_notifications.csv`, `who_wla_crp_registered.xlsx`, `who_crp_ivd_registered.xlsx`, and the archived national registers (`BWA`, `ETH`, `KEN`, `MLI`, `NGA`, `RWA`, `TZA`, `UGA`, `ZAF`, `ZWE`).

### Blocked / TLS-Limited Endpoints Documented Honestly (Never Bypassed)

- `ferring.com` returned a TLS protocol version error (`TLSV1_ALERT_PROTOCOL_VERSION`); skipped without disabling TLS verification and corroborated via `pmc11194164.xml` and WHO PQ `RH095`.
- `swissmedic.ch` news path returned HTTP `404`.
- `extranet.who.int/prequal/vitro-diagnostics/...` detail slug returned HTTP `404`; bulk CSV export (`who_pq_ivd.csv`) and `pmc12964639.xml` succeeded cleanly.
- Europe PMC REST API returned transient HTTP `503`; NCBI E-utilities PMC XML (`eutils.ncbi.nlm.nih.gov`) succeeded cleanly.

## 3. Full Verification, Audit & Readiness Results

| Gate / Script | Result |
| :--- | :--- |
| `scripts/extract_wave4.py` | **PASS** — idempotent (`+0` manifest rows on rerun); `med=680 (131 found, 113 cav)`, `bio=170 (8 found, 3 cav)`, `dx=170 (25 found, 23 cav)`, `gf_tx med=790 dx=142` |
| `python3 -m atlas build` | **PASS** — `36` products, `42` countries, `6,120` milestones (`1,689` found), `14,112` lags (`4,051` computed), `1,837` annual prices, `218` findings |
| `uv run --no-project --with duckdb python3 -m atlas compile` | **PASS** — `140` dist artifacts (`atlas.sqlite` `7,528,448 B`, DuckDB + 12 Parquets + static pages) |
| `python3 -m atlas brief` | **PASS** — regenerated brief (`36,425` chars, Markdown + HTML) |
| `python3 -m atlas check` | **PASS** — **`0` errors**, `732` reviews, `100` notes (`exit 0`, including strict quote checks on all newly added Wave 4 quotes) |
| `python3 -m unittest discover -s tests` | **PASS** — `Ran 84 tests — OK (skipped=5)` (includes both `test_wave3c_africa_and_ben_mli_sle_registers` and `test_wave4_priority_products_and_bounds`) |
| `node --no-warnings tests/evidence.mjs` | **PASS** — `36` products, `42` countries, `1,512` pairs, `1,689` found, `100%` archived |
| `python3 benchmarks/red_team_audit.py` | **PASS** — **`8/8` automated consistency checks PASSED** (`RT-01`–`RT-08`; `307` M3, `422` M6, `1,837` prices, `140` dist artifacts) |
| `python3 benchmarks/agent_eval_20q.py` | **PASS** — **`20/20` (`100.0%`)**, bounded/excluded separation PASS, provenance SHA-256 PASS |
| `python3 benchmarks/fire_drills.py` | **PASS** — **`2/2` Fire Drills PASSED** (`FIRE_DRILL_1` + `FIRE_DRILL_2`) |
| `python3 scripts/publish_hf.py --dry-run` | **PASS** — `29` staged files (`12` Parquet + `12` CSV + Croissant 1.0 + DataPackage + LICENSE + README + manifest; `5,851,233 B`), SHA-256 parity verified |
| 30-product parity vs `origin/main` (`afe2db7`) | **PASS** — `0` milestone diffs, `0` lag diffs, `0` `lag_prices.csv` diffs across all `30` existing products × `42` countries |
| PII & archive hygiene check | **PASS** — `0` raw `sources/` files staged; `0` personal emails/phone numbers added |

## 4. `atlas diff` Impact Summary vs `origin/main` (`afe2db7`)

- **Milestones:** `+1,020` added (`+164` `found`), `-0` removed, `0` changed.
- **Headline Findings:** `+9` added, `-0` removed, `34` shifted:
  - `biologic` `approval_to_registration_M1_to_M3` (`all biologics, 42 countries`): `pairs` `17 → 20`; median **`13.4..20.4 → 14.3..23.4` mo** (`bounded_or_excluded`: `21 → 24`).
  - `biologic` `A_M1_to_M2` (`all biologics, 42 countries`): `pairs` `168 → 210`; median `262.4 → 254.8` mo (`semaglutide` FDA `2017-12-05` → WHO PQ `2026-12-14`).
  - `medicine` `approval_to_registration_M1_to_M3` (`all medicines, 42 countries`): `pairs` `39 → 44`; median `17.5 → 16.9..17.1` mo (`bounded_or_excluded`: `93 → 122`). Note for reviewer: three clean `lzd` rows (`BRA` `-193.1`, `ZAF` `-173.0`, `BWA` `-45.8` mo) reflect pre-PQ antibacterial registrations kept verbatim under `DEC-2027-01-01-02` and `METHODOLOGY.md` Axiom 6.
  - `medicine` `A_M1_to_M2` (`all medicines, 42 countries`): `pairs` `336 → 462`; median `14.8 → 15.4` mo (`bounded_or_excluded`: `42 → 84` from `carbetocin` `M1` `upper_bound`).
  - `medicine` `total_M1_to_M6` (`national_programme`): clean median **unchanged** (`n=61`, `40.6..52.6` mo); `bounded_or_excluded`: `39 → 55` (`lzd` BPaLM `upper_bound`).
  - `medicine` `total_M1_to_M6` (`ministry_pilot`): clean median **unchanged** (`n=18`, `44.2..52.6` mo); `bounded_or_excluded`: `5 → 15` (`carbetocin` 2022 5-country pilot + `lzd` `BFA`/`COL`/`LKA`/`SLE`/`ZWE` BPaLM `upper_bound`).
  - `diagnostic` clean medians **unchanged** (`n=25`, `32.1..45.0` mo); `bounded_or_excluded` incremented strictly by `bioline_hiv_syphilis_duo` (`A`: `+42`, `M1 → M5`: `+11`, `M1 → M3`: `+1`).
  - **Vaccine** clean headline medians **unchanged** (`n=111`, `88.7..96.2` mo; `95` open country-type waits).

## 5. Consolidated 5-Wave Readiness & Cross-Wave Audit Findings

| Wave | Branch | Tier | Status | Scope |
| :--- | :--- | :---: | :--- | :--- |
| `wave-2b-gaps` | `wave/wave-2b-gaps` | 1 | Merged on `main` | Deepened Asia/LatAm registers, Xpert CE-IVD M1 (`DEC-2026-12-28-06`), biologics M6 |
| `wave-3a-latam-mena` | `wave/wave-3a-latam-mena` | 2 | Merged on `main` | `28 → 33` countries (`COL`, `MEX`, `ARG`, `EGY`, `MAR`), COFEPRIS PDFs (`DEC-2026-12-28-01`) |
| `wave-3b-asia` | `wave/wave-3b-asia` | 2 | Merged on `main` | `33 → 37` countries (`THA`, `NPL`, `KHM`, `LKA`), Thai FDA vaccines & LKA NMRA forensics (`DEC-2026-12-29-01`) |
| `wave-3c-africa` | `wave/wave-3c-africa` | 2 | Merged on `main` | `37 → 42` countries (`AGO`, `BEN`, `MLI`, `NER`, `SLE`), ABMed/DPM/PBSL forensics (`DEC-2026-12-30-01`) |
| `wave-4-products-audit` | `wave/wave-4-products-audit` | 2 | **Ready for review (Draft PR)** | `30 → 36` products across all `42` countries (`lzd`, `sof`, `carbetocin`, `cefiderocol`, `semaglutide`, `bioline_hiv_syphilis_duo`), 100% QC/tests/eval/fire drills/consistency/HF dry-run PASS |

### Cross-Wave Audit Items Logged for Follow-Up (Kept Out of Scope of This PR to Preserve 30-Product Parity)

1. **WMR 2014 `as_inj` `M6` year consistency:** `med_who_wmr_2014` prints 2013 national policy data; `MWI`, `NPL`, `AGO`, `BEN`, `NER`, `SLE` record `2013` (`upper_bound`), whereas `BFA`, `CMR`, `COL`, `GHA`, `MOZ`, `SEN`, `SWZ`, `TZA`, `ZMB` record `2014` (`upper_bound`). Recommend harmonizing those 9 rows to `2013` (`upper_bound`) in a dedicated corrective PR.
2. **Flagged first-delivery prices in `price_summary.csv` and `price_change_*`:** In `scripts/build_med_prices.py` (`price_line` lines `175–199` and `write_summary` lines `242–255`), a flagged first-delivery price (e.g., `dlm` in `MAR`, `$0.03514`, `far_from_typical`) still populates `price_change_first_to_latest_pct` (`+4,939.4%`) and `price_summary.csv` (`first_delivery_price_lowest_usd = 0.03514`). Recommend excluding flagged prices from change percentages and `price_summary.csv` extrema in a small code PR.
3. **Benin ABMed negative-search snapshots:** Six negative-search queries (`rituximab`, `trastuzumab`, `tocilizumab`, `gardasil`, `prevenar`, `bedaquiline`) were not saved as individual archived HTML files during Wave 3C; recommend archiving them on the next ABMed refresh.
4. **Lenacapavir Kenya `M3` source reconciliation:** Kenya PPB register gives `2026-01-19` (`national_standard`), while WHO CRP records `2026-01-09` (`who_crp`, `upper_bound`). Both are primary sources; recommend keeping PPB `2026-01-19` with a cross-reference note to WHO CRP `2026-01-09` (or updating if PPB/CRP discrepancy is resolved).
5. **Proposed ADRs for published waves:** `DEC-2026-12-29-01` (Wave 3B, 37 countries) and `DEC-2026-12-30-01` (Wave 3C, 42 countries) remain `status: "proposed"` in `DECISIONS.jsonl` even though both waves are on `main`; recommend owner ratification alongside `DEC-2026-12-31-01` before cutting `v1.4.0`.

## 6. Corrections after the independent check (1 January 2027)

Every found date, every country price year and every quote of the six products was compared with the saved source files. None of the dates was invented or misread, and the 30 older products are unchanged. These points were changed:

1. **Linezolid's first purchases.** In 12 countries the uploaded version left out the purchases made before 11 July 2016, because linezolid's clock starts on that day, and took a later one as the first. Linezolid had been approved since 18 April 2000, and the Global Fund bought it for TB treatment. The true first purchases stand now:

   | Country | First order | First delivery |
   | :--- | :--- | :--- |
   | Bangladesh | `2013-07-22` (was `2016-09-08`) | `2014-07-26` (was `2016-11-07`) |
   | Côte d'Ivoire | `2015-08-14` (was `2016-11-02`) | `2015-11-20` (was `2017-05-29`) |
   | India | `2014-02-20` (was `2016-08-23`) | `2014-06-06` (was `2016-10-03`) |
   | Indonesia | `2015-01-14` (was `2017-01-10`) | `2015-06-19` (was `2016-10-27`) |
   | Nepal | `2014-09-16` (was `2017-11-27`) | `2015-12-24` (was `2016-09-14`) |
   | Nigeria | `2014-12-12` (was `2016-10-21`) | `2015-05-24` (was `2016-11-04`) |
   | Pakistan | `2014-10-07` (was `2017-07-10`) | `2015-12-06` (was `2017-06-09`) |
   | Philippines | `2016-07-07` (was `2019-04-01`) | unchanged |
   | Tanzania | `2015-03-15` (was `2017-10-02`) | `2015-07-25` (was `2017-12-21`) |
   | Thailand | `2014-09-08` (was `2018-10-24`) | `2015-09-14` (was `2019-02-19`) |
   | Viet Nam | `2015-03-26` (was `2016-11-25`) | `2015-10-02` (was `2017-05-03`) |
   | Zimbabwe | `2015-05-07` (was `2017-05-01`) | `2016-01-18` (was `2017-05-17`) |

   Linezolid's prices count from 18 April 2000 for the same reason (`METHODOLOGY.md` §5.1).
2. **Linezolid's clock carries `upper_bound`,** as injectable artesunate's does, because registrations and purchases came before it. Lags counted from it are shown, negative ones included, and stay out of the clean medians.
3. **Four registrations added.** Mexico's yearly lists had not been searched: linezolid (`2014-12-15`, `upper_bound`, because the lists already name a suspension of 2001), sofosbuvir (`2015-12-16`) and semaglutide (`2019-07-03`). Sierra Leone's register names heat-stable carbetocin (`2021-05-20`, `upper_bound`).
4. **Two rollouts added from sources of older products.** Linezolid in Zambia (`2024`, `national_programme`, `upper_bound`), from the article that dates pretomanid's rollout there. Sofosbuvir in Brazil (`2015-06-23`, `policy_adoption`), from CONITEC's list of decisions; section 7 replaces it.
5. **Notes for missing registrations** now name, country by country, which register was searched and what it can show. The registers of Benin, Cameroon, Morocco and Senegal had not been searched for the six products yet; section 7 has the result.
6. **Number of transactions behind a price:** rows that carry a flag count again, as they do for the older products. 18 price rows change.
7. **Linezolid's rollouts:** section 1 counts `15` national programmes and `5` early starts, with Sierra Leone among the early ones. The data had `16` and `4`. With Zambia there are `17` and `4` (Burkina Faso, Colombia, Sri Lanka, Zimbabwe).
8. **Decision records.** `DEC-2027-01-01-02` holds only what the owner decided: the day on which linezolid's clock starts. The caveat, the purchases before that day and the prices moved to `DEC-2026-12-31-01`. The owner ratified it on 2 January 2027, together with the records of waves 3B and 3C (`DEC-2026-12-29-01` and `DEC-2026-12-30-01`).
9. **GitHub's check of the pull request** had refused seven records, for their wording or their source, not for their dates. Tanzania's three medicines mentioned a renewal in the evidence, Botswana's sofosbuvir named WHO's list there, and Uganda's three medicines cited the table made from the register instead of the saved register itself. The evidence now holds only what the register says, and Uganda's records cite the saved PDF. With the source files at hand, the same check refused five more: the evidence of three records of Kenya and two of Rwanda did not match the words of the saved page.
10. **The saved file behind a registration.** The registers of Tanzania, Kenya and Ethiopia were saved in several parts, and eight records cited only the first part, which does not hold their entry. They now cite the whole saved register. Some records of older products have the same fault.
11. **Definitions.** `METHODOLOGY.md` now says what starts the clock for linezolid, heat-stable carbetocin and the HIV/Syphilis Duo. Linezolid is a Reserve antibiotic in WHO's AWaRe classification, not Watch.

After the corrections: `1,698` dated milestones (`1,689` before), `4,066` computed lags (`4,051`), `766` pairs with a dated country milestone. Registrations (`M3`) of the six: `45` (`41` before). `atlas check` with all source files: `0` errors.

On 2 January 2027 the agent that built the wave compared points 1 to 4 with the saved sources: the first orders and deliveries in the 12 countries, the four registrations, the two rollouts and the caveat on linezolid's clock. All of them match.

## 7. What came in on 2 January 2027 (`DEC-2027-01-02-01`)

1. **The HIV/Syphilis Duo's day.** WHO's product page for `0179-012-00`, saved now, gives 28 October 2015. `M1` (`upper_bound`) and `M2` carry that day instead of November 2015 and the year 2015.
2. **Four registers that answer only to a search by name** were searched for the five medicines on 2 January 2027 (all but the test, which is no medicine), by generic name in English and French and by brand. The 52 answers are saved.
   - Benin: sofosbuvir 400 mg since 2016 (`SOFOS`, `AMM_2016_922`; the year is read from the number). Nothing for the other four.
   - Morocco: linezolid 600 mg, sofosbuvir 400 mg and Ozempic are on its list of medicines, which gives no dates. The records stay open, and their notes name the brands.
   - Senegal: sofosbuvir 400 mg and heat-stable carbetocin are on its list, without the date of the first authorisation. The records stay open.
   - Cameroon: nothing for any of the five.
3. **Sofosbuvir's rollouts,** from twelve open articles and two pages of WHO:

   | Country | Date | `m6_scope` | Source |
   | :--- | :--- | :--- | :--- |
   | Egypt | `2014-10` | `national_programme` | `PMC6189850`, with `PMC8087425` |
   | Brazil | `2015-10` (was `2015-06-23`, `policy_adoption`) | `national_programme` | `PMC5094040` |
   | Pakistan | `2016` | `national_programme` | `PMC8525773` |
   | Ghana | `2023` | `national_programme` | WHO, 28 July 2023, with `PMC10289322` |
   | Cambodia | `2016` | `ministry_pilot` | `PMC7912833` |
   | Indonesia | `2017-07` | `ministry_pilot` | `PMC8360535` |
   | Rwanda | `2015-06` | `policy_adoption` | `PMC5791867` |
   | Thailand | `2018` | `policy_adoption` | `PMC5821370` |

   For India, Viet Nam and Colombia the sources show a programme, an insurance rule and a central purchase, but not when the first patients were treated. Those records stay open, and their notes say so. Cameroon's treatment project was a study, which is not a rollout. For Cambodia and Pakistan the dated sentence speaks of the new medicines (DAAs) without naming sofosbuvir; the notes say that too.
4. **Pakistan's registration of sofosbuvir** (`2014-11`) stands in an article only (`PMC5407611`). It is marked `secondary_unverified` and `exclude`, so no figure counts it.

The owner approved these additions on 2 January 2027. After them: `1,707` dated milestones, `4,079` computed lags, `771` pairs with a dated country milestone, `369` sources. Registrations of the six: `47`.

The agent that built the wave compared these additions with the saved sources on 2 January 2027. All matched, apart from Rwanda's month (it had been August 2015, the ministry's authorisation, instead of June 2015, the national guidelines) and the wording for Cambodia. Both are corrected above.

**Still open:** the starts of national programmes for semaglutide and the HIV/Syphilis Duo have not been searched for.
