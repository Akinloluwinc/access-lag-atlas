# Wave Run Report: `wave-3a-latam-mena` (2026-12-28)

- **Repository:** `https://github.com/Akinloluwinc/access-lag-atlas`
- **Figures:** as they were at the end of this run. Some were corrected later; the final ones are in [`CHANGELOG.md`](../../CHANGELOG.md).
- **Branch:** `wave/wave-3a-latam-mena` (branched from `main` at `d20b607`; **not merged into `main`**)
- **Autonomy Tier:** **Tier 2** (`ESCALATE_TIER2` — explicit human PR approval required)
- **Proposed ADR:** `DEC-2026-12-28-01` (`status: "proposed"`, appended to `DECISIONS.jsonl`)
- **Scope:** Expand Access Lag Atlas from **28 → 33 countries** (`COL`, `MEX`, `ARG`, `EGY`, `MAR`; PAHO + EMRO) across all 4 modalities (**30 products × 33 countries = 990 pairs**, **4,020 total milestone rows**).

## 1. Sources Archived (Local Archive + SHA-256 in `sources/manifest.csv`)

Per `sources/README.md`, raw source files stay in the local gitignored `sources/` archive and are **never committed** to `access-lag-atlas`; only their SHA-256 records in `sources/manifest.csv` (+46 rows) are committed:

- **World Bank & Gavi context (33 countries):** `sources/context/2026-12-28/` (`wb_countries.json`, `wb_population.json`, `wb_gni_pc.json`, `wb_birth_cohort_u5.json`, `gavi_eligibility_2026.html`).
- **Mexico COFEPRIS (34 files):** `sources/registers/MEX/2026-12-28/` — index HTML (`cofepris_registros_index.html`), 26 annual `REGISTROS SANITARIOS DE MEDICAMENTOS ALOPÁTICOS EXPEDIDOS` PDFs (`2001–2026`), `Vacunas.pdf`, and 6 vaccine technical sheet PDFs (`087M2009`, `131M2011`, `148M2006`, `373M2004`, `626M2005`, `234M2009`).
- **Morocco AMMPS forensic sample (3 HTML files):** `sources/registers/MAR/2026-12-28/` (`ammps_liste_medicaments_p1.html`, `ammps_liste_medicaments_dolutegravir.html`, `ammps_vaccins_liberes_p1.html`).
- **Argentina ANMAT forensic sample (2 CSV files):** `sources/registers/ARG/2026-12-28/` (`vnm_2018_dec.csv`, `vnm_2018_jun.csv`).
- **Europe PMC full-text XML (2 files):** `sources/web/2026-12-28/pmc12390058_mena_vaccines.xml` (Morocco HPV `Gardasil 4` 2022 confirmation, Table 4) and `sources/web/2026-12-28/pmc12152759_arg_pcv.xml`. *(Note: `PMC12656822` timed out; `PMC13517143` returned HTTP 500.)*

## 2. Milestones Added (`+600` rows, `0` removed, `0` changed; **61 newly `found`**)

| Modality | Country | Milestone | Found | Notes |
| :--- | :--- | :--- | ---: | :--- |
| `vaccine` | `MEX` | `M3` | 6 | `rotarix` (`2004`), `rotateq` (`2005`), `gardasil4` (`2006`), `prevenar13` (`2009`), `synflorix` (`2009`), `gardasil9` (`2022-02-15`) |
| `vaccine` | `MAR` | `M6` | 1 | `gardasil4` (`2022`, `national_programme`, `pmc12390058_mena_vaccines` Table 4) |
| `medicine` | `MEX` | `M3` | 5 | `dtg50` (`2014-10-21`), `bdq` (`2019-01-31`), `dtg_ped` (`2022-07-11`), `cab_la` (`2025-07-03`, `APRETUDE` only), `len_inj` (`2026-09-14`) |
| `medicine` | `COL`/`EGY`/`MAR` | `M4` | 10 | Global Fund PQR PO dates (`upper_bound`): `COL` (1), `EGY` (3), `MAR` (6) |
| `medicine` | `COL`/`EGY`/`MAR` | `M5` | 10 | Global Fund PQR delivery dates (`upper_bound`): `COL` (1), `EGY` (3), `MAR` (6) |
| `medicine` | `ARG`/`COL`/`EGY`/`MAR`/`MEX` | `M6` | 11 | WHO TB notifications (`bdq`, `dlm`, `pa`) & WMR malaria policy (`as_inj` in `COL`/`MEX`); `COL` `pa` (`2023`, 5 started) moved 2019 cohort from `n=4` → `n=5` |
| `diagnostic` | `EGY`/`MAR` | `M4`/`M5` | 10 | Global Fund PQR diagnostic PO & delivery dates (`upper_bound`): `EGY` (3+3), `MAR` (2+2) |
| `diagnostic` | `ARG`/`COL`/`MAR`/`MEX` | `M6` | 4 | WHO TB Labs `lab_xpert`: `COL` (`2011`, `upper_bound`), `MEX` (`2011`, `upper_bound`), `ARG` (`2014`), `MAR` (`2014`) |
| `biologic` | `MEX` | `M3` | 4 | `insulin_glargine` (`2001`, `upper_bound`), `rituximab` (`2010`, `upper_bound`), `trastuzumab` (`2019-11-11`, `upper_bound`), `tocilizumab` (`2009`, **clean**) |

**COFEPRIS Forensic Rule (`scripts/registers_wave3a.py` → `data/extracted/mex_cofepris_2001_2026.csv`):**
- Annual `EXPEDIDOS` PDFs contain newly issued registrations only (renewals/`prórrogas` live in separate files and are never loaded).
- Across **4,415** dated rows (2014–2026), `Vigencia` year minus `M<YYYY>` year equals **5** for **4,406 rows (99.8%)** (`{5: 4406, 6: 6, 10: 1, 4: 1, 0: 1}`, Art. 376 LGS). Day precision (`Vigencia - 5y`) is emitted only when `diff == 5`; otherwise year precision from `M<YYYY>`.
- `floor_year = 2001`: biologics with global M1 < 2001 (`trastuzumab`, `rituximab`, `insulin_glargine`) carry `upper_bound`; `tocilizumab` (EMA 2009-01-16) is clean.
- Exclusions: `VOCABRIA` (`182M2022`, HIV treatment) excluded from `cab_la` PrEP (`DEC-2026-12-12-03`); `HERCEPTIN SC 600` (`514M2015`) excluded from `trastuzumab`.

## 3. Blocked / Undated National Registers (Never Bypassed)

| Country | NRA | Status | Details |
| :--- | :--- | :--- | :--- |
| `COL` | INVIMA | **Blocked (WAF + CAPTCHA)** | `datos.gov.co` Socrata API (`i7cb-raxc`, `vwwf-4ftk`, `y4qt-w6tk`) returned **HTTP 403 Forbidden (nginx WAF)**; `consultaregistro.invima.gov.co/ConsultasCapcha/` is CAPTCHA-gated and timed out; `invima.gov.co/datos-abiertos` returned 404. Recommend human browser export as Tier-2 follow-up. |
| `EGY` | EDA | **Blocked (CAPTCHA)** | `SearchRegDrugs.aspx` returned HTTP 200 with image CAPTCHA (`CImage.aspx` / `ContentPlaceHolder1_txtimgcode`). Never bypassed. |
| `ARG` | ANMAT | **Undated / Timeout** | `datos.salud.gob.ar` CKAN API works (HTTP 200), but published VNM CSVs (archived locally) are 2018 update snapshots lacking registration dates; interactive ANMAT/PAMI portals timed out. |
| `MAR` | AMMPS | **Undated active list** | Live searchable HTML (`liste_marocaine_des_medicaments`) omits both AMM numbers and registration dates; `dispositifs-medicaux` yielded 0 Cepheid/OraQuick hits; `vaccins-liberes` holds lot-release dates only. |

## 4. Verification Gate Results

| Check | Result |
| :--- | :--- |
| `scripts/build_medicines.py` + `compute_med_lags.py` + `build_med_prices.py` | **PASS** — 1,340 milestones, 156/330 priced pairs |
| `scripts/build_m3.py` / `build_m4_m5.py` / `build_m6.py` / `build_vaccine_prices.py` | **PASS** — 396 vaccine pairs, 3,370 Gavi shipment lines, 160 product-year prices |
| `scripts/build_diagnostics.py` / `build_biologics.py` | **PASS** — 536 diagnostic + 536 biologic milestones |
| `python3 -m atlas build` | **PASS** — 30 products, 33 countries, 4,020 milestones (1,181 found), 9,306 lags, 1,252 annual prices, 183 findings |
| `uv run --no-project --with duckdb python3 -m atlas compile` | **PASS** — 51 dist artifacts (`atlas.sqlite`, DuckDB + 12 Parquets) |
| `python3 -m atlas brief` | **PASS** — regenerated launch brief |
| `python3 -m atlas check` | **PASS** — `0` errors (exit 0) |
| `python3 -m unittest discover -s tests` | **PASS** — full suite including `test_no_archived_file_is_committed`, `test_every_watcher_address_has_an_archived_copy_on_record`, live SQL/API tests, and `test_wave3a_latam_mena_and_mexico_cofepris` |
| `python3 -m atlas verify --markdown` | **PASS (all 5 epistemic gates)** — `Tier 2` (`ESCALATE_TIER2`, human PR required) |
| `python3 benchmarks/agent_eval_20q.py` | **PASS** — `20/20` (`zero_misquoted_bounds=True`, `provenance_100pct=True`) |

## 5. `atlas diff` Median Impact Summary

- **Milestones:** `+600` added, `-0` removed, `0` changed (zero historical regressions).
- **Notable median shifts:**
  - `biologic` `approval_to_registration_M1_to_M3` (`tocilizumab`): `pairs` `3 → 4`; median `26.5..26.5 → 13.3..19.0` mo (`trastuzumab`, `rituximab`, `insulin_glargine` bounded count `3 → 4`).
  - `medicine` `total_M1_to_M6` (`m6_scope: national_programme`): `pairs` `46 → 51`; median `24.2 → 24.4` mo (bounded `45 → 48`).
  - `medicine` `total_M1_to_M6` (`bedaquiline`): `pairs` `12 → 16`; median `24.1..36.1 → 42.1..54.1` mo.
  - `medicine` `total_M1_to_M6` (`pretomanid`): `pairs` `4 → 5` (`COL` 2023 moved 2019 cohort past `small_n_warning`).
  - `diagnostic` `total_M1_to_M6` (`xpert_mtb_rif`): `clean_pairs` remains `0` (per `DEC-2026-12-25-01`); bounded `27 → 31` (`lower_bound: 13`, `unknown_bound: 18`).
  - `vaccine` `PQ_to_rollout_M2_to_M6` (all first introductions): `pairs` `81 → 82`; median `62.9..65.2 → 63.6..66.3` mo (`MAR` `gardasil4` 2022).
