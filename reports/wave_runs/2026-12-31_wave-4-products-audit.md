# Wave Run Report: `wave-4-products-audit` (2026-12-31)

- **Repository:** `https://github.com/Akinloluwinc/access-lag-atlas`
- **Branch:** `wave/wave-4-products-audit` (branched from `main` at `236c497`; **not merged into `main`**)
- **Autonomy Tier:** **Tier 2** (`ESCALATE_TIER2` — explicit human PR approval required)
- **Proposed ADR:** `DEC-2026-12-31-01` (`status: "proposed"`, appended to `DECISIONS.jsonl`)
- **Scope:** Execute Day 5 of `docs/EXPANSION_QUEUE.json`: add **6 high-impact priority products** across TB, Hepatitis C, Maternal Health, AMR, Diabetes/NCD, and HIV/Syphilis diagnostics (**30 → 36 products × 37 countries = 1,332 pairs**, **5,400 milestones**, **1,475 `found`**) and run the full end-to-end verification and cross-wave readiness audit.
- **Note on prior wave branches:** `wave/wave-2b-gaps`, `wave/wave-3a-latam-mena`, and `wave/wave-3b-asia` were merged into `main` prior to this run; `wave/wave-3c-africa` (`49de097`, 42 countries) remains unmerged on its own branch, and `feat/wayback-archival-scan` (`6e9bf4b`) also remains unmerged. Wave 4 branched cleanly from `main` (`37` countries) per operating instructions.

## 1. Six Wave 4 Products Added (30 → 36 Products; +130 `found` Milestones)

| `product_id` | Modality | Area | Display Name | M1 (First Approval) | M2 (WHO PQ) | Found Total | Breakdown |
| :--- | :--- | :--- | :--- | :--- | :--- | ---: | :--- |
| `lzd` | `medicine` | `TB` | Linezolid 600 mg | `2000-04-18` (FDA `Zyvox`, `NDA 021130`, clean) | `2016-07-11` (`TB299`, day) | 81 | M1:1, M2:1, M3:12 (11 WHO CRP `upper_bound` + `BRA` `2000-06-06`), M4:24, M5:24 (`upper_bound`), M6:19 (`WHO TB mdrxdr_bpalm_used/tx` aligned with `extract_wave3b.py` `5e941d2`: `15` ≥10 + `2` no-count `"yes"` `LKA`/`ZWE` `national_programme` + `2` <10 `BFA`/`COL` `ministry_pilot`, all `upper_bound`) |
| `sof` | `medicine` | `Hepatitis C` | Sofosbuvir 400 mg | `2013-12-06` (FDA `Sovaldi`, `NDA 204671`, clean) | `2017-07-20` (`HP001`, day) | 17 | M1:1, M2:1, M3:7 (6 WHO CRP `upper_bound` + `BRA` `2015-03-30`), M4:4, M5:4 (`upper_bound`) |
| `carbetocin` | `medicine` | `Maternal Health` | Heat-stable carbetocin | `2020-05` (Swissmedic MAGHP, `upper_bound`, `pmc11194164`) | `2022-07-04` (`RH095`, day) | 6 | M1:1, M2:1, M6:4 (`BFA`/`ETH`/`GHA`/`UGA`, `2022`, `ministry_pilot`, `pmc11583826`) |
| `cefiderocol` | `medicine` | `AMR` | Cefiderocol 1 g | `2019-11-14` (FDA `Fetroja`, `NDA 209445`, clean) | `2024-02-22` (`MR001`, day) | 2 | M1:1, M2:1 (WHO's first AMR prequalification; access-gap sentinel with 0 CRP/GF/ANVISA entries) |
| `semaglutide` | `biologic` | `Diabetes` | Semaglutide | `2017-12-05` (FDA `Ozempic`, `NDA 209637`, clean) | `2026-12-14` (`BT-DM008`, day) | 3 | M1:1, M2:1, M3:1 (`BRA` `2018-08-06`, `OZEMPIC` `117660036`, `Biológico`, clean) |
| `bioline_hiv_syphilis_duo` | `diagnostic` | `HIV & Syphilis` | Bioline HIV/Syphilis Duo | `2015-11` (WHO PQ `0179-012-00`, `upper_bound`, `pmc12964639`) | `2015` (`0179-012-00`, year) | 21 | M1:1, M2:1, M3:1 (`BRA` `2015-05-25`, `10071770852`, clean), M4:9, M5:9 (`upper_bound`) |

### Key Forensic & Scope Decisions

1. **`semaglutide` modality classification (`biologic`):** WHO lists injectable semaglutide under biotherapeutic series `BT-DM008..014` (right after `insulin_glargine` `BT-DM005..007`) and Brazil ANVISA classifies `OZEMPIC` as `Biológico` (`117660036`), while WHO's CSV export prints `Product Type = 'Finished Pharmaceutical Product'`. Placed under `biologic` and documented in `DEC-2026-12-31-01`; oral `Rybelsus` is strictly excluded.
2. **Heat-stable `carbetocin` vs. refrigerated `Duratocin` & EU MRP `Pabal`:** M1 anchored to Swissmedic MAGHP (`2020-05`, all births, `store <=30 C`, `pmc11194164`) with mandatory `upper_bound` noting April 2015 EU MRP approval of room-temperature-stable `Pabal` (caesarean section only). Brazil ANVISA's refrigerated originator `DURATOCIN` (`128760012`, `2003-12-24`) and later unlabelled entries (`128760024`/`128760025`) are excluded (`BRA` M3 = `not_found`). WHO WLA-CRP Dec 2025 lists 7 tracked African countries (`BFA`, `CIV`, `CMR`, `GHA`, `MWI`, `SEN`, `ZMB`) without registration dates — recorded honestly as `not_found` evidence rather than inventing dates.
3. **`bioline_hiv_syphilis_duo` M1 bound honesty & strict GF PQR matching:** Anchored M1 to November 2015 WHO PQ (`pmc12964639`) with mandatory `upper_bound` because pre-PQ approvals (including Brazil ANVISA `2015-05-25`) preceded WHO PQ. GF PQR extraction strictly requires `"bioline"`, `"syphilis"`, and `"duo"` (`9` tracked countries with both M4/M5 and annual prices; `6` broader single/non-Duo rows excluded).
4. **Linezolid (`lzd`) M6 bound honesty & `extract_wave3b.py` (`5e941d2`) parity:** Extracted from WHO TB `mdrxdr_bpalm_used`/`mdrxdr_bpalm_tx` using the exact `extract_wave3b.py` (`5e941d2`) rules (`15` countries ≥10 patients + `2` `"yes"` without patient count `LKA`/`ZWE` as `national_programme` + `2` `<10` early starts `BFA`/`COL` as `ministry_pilot`, plus explicit WHO TB evidence on all `18` `not_found` rows), with every `found` row carrying `upper_bound` because linezolid was used in individualized MDR-TB regimens prior to BPaLM.
5. **Single-agent `sof` purity:** Excluded `sofosbuvir-ledipasvir` and `sofosbuvir-daclatasvir` combinations in Rwanda (`pmc13884276`) and WHO CRP from single-agent `sof` 400 mg tablets.
6. **Global Fund PQR unit price series added (+220 annual rows, `1,403 → 1,623`):**
   - `lzd` (`Linezolid 600 mg`): `13` worldwide + `163` country-year rows (`2014–2026`; peak `$6.9000` → low `$0.1600`/tablet, `-98%`).
   - `sof` (`Sofosbuvir 400 mg`): `6` worldwide + `5` country-year rows (`2019–2025`; peak `$0.9286` → low `$0.4821`/tablet, `-48%`).
   - `bioline_hiv_syphilis_duo`: `10` worldwide + `23` country-year rows (`9` priced countries).

## 2. Sources Archived (Local Archive + SHA-256 in `sources/manifest.csv`)

14 raw primary files archived locally under gitignored `sources/` (`+14` rows in `sources/manifest.csv`, strict TLS; zero archived binaries committed):

- **Global regulatory bulk feeds (`2026-12-31`):** `sources/medicines/2026-12-31/{who_pq_medicines.csv, drugsfda.zip, ema_medicines.xlsx}`, `sources/diagnostics/2026-12-31/who_pq_ivd.csv`.
- **Brazil ANVISA open data (`2026-12-31`):** `sources/registers/BRA/2026-12-31/{anvisa_medicamentos.csv.gz, anvisa_produtos_saude.csv.gz}`.
- **WHO PQ product pages (`2026-12-31`):** `sources/web/2026-12-31/{who_pq_rh095_carbetocin.html, who_pq_mr001_cefiderocol.html, who_pq_tb299_linezolid.html, who_pq_hp001_sofosbuvir.html, who_semaglutide_2026.html}`.
- **Open-access PubMed Central XMLs (`2026-12-31`):** `sources/web/2026-12-31/{pmc11194164.xml, pmc11583826.xml, pmc12964639.xml}`.
- **Reused archived `2026-12-29` feeds:** `gf_pqr_transactions.csv.gz`, `who_crp_registered_products.xlsx`, `who_tb_notifications.csv`, `who_wla_crp_registered.xlsx`, `who_crp_ivd_registered.xlsx`.

### Blocked / TLS-Limited Endpoints Documented Honestly (Never Bypassed)

- `ferring.com` returned a TLS protocol version error (`TLSV1_ALERT_PROTOCOL_VERSION`); skipped without disabling TLS verification and corroborated via `pmc11194164.xml` and WHO PQ `RH095`.
- `swissmedic.ch` news path returned HTTP `404`.
- `extranet.who.int/prequal/vitro-diagnostics/...` detail slug returned HTTP `404`; bulk CSV export (`who_pq_ivd.csv`) and `pmc12964639.xml` succeeded cleanly.
- Europe PMC REST API returned transient HTTP `503`; NCBI E-utilities PMC XML (`eutils.ncbi.nlm.nih.gov`) succeeded cleanly.

## 3. Full Verification, Audit & Readiness Results

| Gate / Script | Result |
| :--- | :--- |
| `scripts/extract_wave4.py` | **PASS** — idempotent (`+0` manifest rows on rerun); `med=600 (106 found, 93 caveats)`, `bio=150 (3 found)`, `dx=150 (21 found, 19 caveats)`, `gf_tx med=790 dx=142` |
| `python3 -m atlas build` | **PASS** — `36` products, `37` countries, `5,400` milestones (`1,475` found), `12,432` lags (`3,544` computed), `1,623` annual prices, `208` findings |
| `uv run --no-project --with duckdb python3 -m atlas compile` | **PASS** — `51` dist artifacts (`atlas.sqlite` `6,623,232 B`, DuckDB + 12 Parquets) |
| `python3 -m atlas brief` | **PASS** — regenerated brief (`35,418` chars, Markdown + HTML) |
| `python3 -m atlas check` | **PASS** — **`0` errors**, `668` reviews, `91` notes (`exit 0`; `244` older archived files & `28` quote checks live outside this checkout) |
| `python3 -m unittest discover -s tests` | **PASS** — `Ran 70 tests — OK (skipped=3)` (includes `test_wave4_priority_products_and_bounds` and full `lzd` coverage in `test_who_tb_answers_are_read_alike_in_every_country`) |
| `python3 -m atlas verify --markdown` | **Tier 2 (`ESCALATE_TIER2`)** — `renewal_trap`: PASS, `ceremony_rollout_trap`: PASS, `bound_honesty`: PASS, `median_regression`: PASS, `quote_fidelity`: **REVIEW** (`.zip`/`.xlsx`/`.csv.gz` machine-review notes only; `0` constitutional violations after fixing verbatim `pmc11583826.xml` quote!) |
| `python3 benchmarks/agent_eval_20q.py` | **PASS** — **`20/20` (`100.0%`)**, bounded/excluded separation PASS, provenance SHA-256 PASS |
| `python3 benchmarks/fire_drills.py` | **PASS** — **`2/2` Fire Drills PASSED** (`FIRE_DRILL_1` Tier 0/1 pipeline; `FIRE_DRILL_2` renewal/ceremony/fabricated-quote/Tier-2 escalation defences) |
| `python3 benchmarks/red_team_audit.py` | **PASS** — **`8/8` automated consistency checks PASSED** (`RT-01`–`RT-08`; `264` M3, `377` M6, `1,623` prices, `51` dist artifacts) |
| `python3 scripts/publish_hf.py --dry-run` | **PASS** — `29` staged files (`12` Parquet + `12` CSV + Croissant 1.0 + DataPackage + LICENSE + README + manifest; `5,147,768 B`), SHA-256 parity verified |
| PII scan (`git diff` across added text/scripts) | **PASS** — `0` personal emails found |

*(Note: `scripts/build_medicines.py` was not re-run globally because prior gitignored `sources/` snapshots for the 10 existing medicines reside in the separate private archive, not this checkout. All 600 Wave 4 medicine rows were added via `data/medicines/reference/extra_milestones.csv`, `extra_sources.csv`, and `extra_caveats.csv` and overlaid deterministically by `python3 -m atlas build`, keeping the 30 existing products byte-for-byte unchanged.)*

## 4. `atlas diff` Median Impact Summary

- **Headline Findings:** `+9` added, `-0` removed, `30` shifted:
  - `biologic` `approval_to_registration_M1_to_M3` (`all biologics, 37 countries`): `pairs` `16 → 17`; median **`12.6..16.9 → 11.7..13.4` mo** (`semaglutide` `BRA` `OZEMPIC` = `8.0` mo).
  - `biologic` `A_M1_to_M2` (`all biologics, 37 countries`): `pairs` `148 → 185`; median `262.4 → 254.8` mo (`semaglutide` FDA `2017-12-05` → WHO PQ `2026-12-14` = ~9.0 yr).
  - `medicine` `approval_to_registration_M1_to_M3` (`all medicines, 37 countries`): `pairs` `33 → 35`; median `19.1 → 17.2` mo (`bounded_or_excluded`: `85 → 102`).
  - `medicine` `A_M1_to_M2` (`all medicines, 37 countries`): `pairs` `296 → 407`; median `14.8 → 24.0` mo (`bounded_or_excluded`: `37 → 74` from `carbetocin` `M1` `upper_bound`).
  - `medicine` `total_M1_to_M6` (`national_programme`): clean median **unchanged** (`n=56`, `40.6..52.6` mo); `bounded_or_excluded`: `38 → 55` (`lzd` BPaLM `upper_bound`).
  - `medicine` `total_M1_to_M6` (`ministry_pilot`): `bounded_or_excluded`: `6 → 12` (`carbetocin` 2022 4-country pilot + `lzd` `BFA`/`COL` `<10` BPaLM starts).
  - `diagnostic` `A_M1_to_M2`, `approval_to_delivery_M1_to_M5`, `approval_to_registration_M1_to_M3`: clean medians unchanged; `bounded_or_excluded` incremented strictly by `bioline_hiv_syphilis_duo` (`+37`, `+9`, `+1`).
  - **Vaccine** clean headline medians unchanged (`n=90`, `84.5..93.0` mo; `133` open waits).

## 5. Consolidated 5-Wave Expansion Readiness Summary (`docs/EXPANSION_QUEUE.json`)

| Wave | Branch | Tier | Status | Scope |
| :--- | :--- | :---: | :--- | :--- |
| `wave-2b-gaps` | `wave/wave-2b-gaps` | 1 | Merged on `main` | Deepened Asia/LatAm registers, Xpert CE-IVD M1 (`DEC-2026-12-28-06`), biologics M6 |
| `wave-3a-latam-mena` | `wave/wave-3a-latam-mena` | 2 | Merged on `main` | `28 → 33` countries (`COL`, `MEX`, `ARG`, `EGY`, `MAR`), COFEPRIS PDFs (`DEC-2026-12-28-01`) |
| `wave-3b-asia` | `wave/wave-3b-asia` | 2 | Merged on `main` (PR #9) | `33 → 37` countries (`THA`, `NPL`, `KHM`, `LKA`), Thai FDA vaccines & LKA NMRA forensics (`DEC-2026-12-29-01`, `proposed`) |
| `wave-3c-africa` | `wave/wave-3c-africa` | 2 | Unmerged branch (`49de097`) | `37 → 42` countries (`AGO`, `BEN`, `MLI`, `NER`, `SLE`), ABMed/DPM/PBSL forensics |
| `wave-4-products-audit` | `wave/wave-4-products-audit` | 2 | **Ready for human PR review** | `30 → 36` products (`lzd`, `sof`, `carbetocin`, `cefiderocol`, `semaglutide`, `bioline_hiv_syphilis_duo`), 100% QC/tests/eval/fire drills/red-team/HF dry-run PASS (`DEC-2026-12-31-01`, `proposed`) |

### Recommended Next Human Review Actions

1. Review and ratify/merge PRs in order: `wave/wave-3c-africa` (countries `37 → 42`, rebasing/merging Wave 4 products cleanly across the 5 new countries) and `wave/wave-4-products-audit` (`DEC-2026-12-31-01`, products `30 → 36`).
2. Consider ratifying `DEC-2026-12-29-01` (Wave 3B) and `DEC-2026-12-31-01` (Wave 4) and bumping `DATASET_VERSION` to `1.4.0` prior to cutting the next GitHub/Zenodo/PyPI/Hugging Face release.
3. Optional follow-up: sync the 14 newly archived `2026-12-31` primary source files into the private master archive alongside the existing 244 files, and run `scripts/extract_wave4.py` once `wave-3c-africa` merges so the 5 West/Central African countries get full `lzd`/`sof`/`carbetocin`/`cefiderocol`/`semaglutide`/`bioline_hiv_syphilis_duo` rows automatically.
