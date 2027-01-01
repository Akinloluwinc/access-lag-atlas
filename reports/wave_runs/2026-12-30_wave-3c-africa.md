# Wave Run Report: `wave-3c-africa` (2026-12-30)

- **Repository:** `https://github.com/Akinloluwinc/access-lag-atlas`
- **Branch:** `wave/wave-3c-africa` (merged newest `origin/main` `ac3f2f1` — PR #10–#16 including website/citation/SQL export updates, `docs/WORKING_TOGETHER.md`, and `DEC-2026-12-28-08` TB `"yes"`-without-number `ministry_pilot` classification — into `wave/wave-3c-africa`; **not merged into `main`**)
- **Autonomy Tier:** **Tier 2** (`ESCALATE_TIER2` — explicit human PR approval required)
- **Proposed ADR:** `DEC-2026-12-30-01` (`status: "proposed"`, appended to `DECISIONS.jsonl`)
- **Scope:** Expand Access Lag Atlas from **37 → 42 countries** (`AGO`, `BEN`, `MLI`, `NER`, `SLE`; `AFRO`) across all 4 modalities (**30 products × 42 countries = 1,260 pairs**, **5,100 total milestone rows**, **1,516 `found`**).

## 1. Sources Archived (Local Archive + SHA-256 in `sources/manifest.csv`)

Per `sources/README.md`, raw source files stay in the local gitignored `sources/` archive and are **never committed** to `access-lag-atlas`; only their SHA-256 records in `sources/manifest.csv` (**+46 new rows**) are committed:

- **World Bank & Gavi context (42 countries):** `sources/context/2026-12-30/` (`wb_countries.json`, `wb_population.json`, `wb_gni_pc.json`, `wb_birth_cohort_u5.json`, `gavi_eligibility_2026.html`).
  - `AGO`: Lower middle income, `preparatory_transition` (Gavi-eligible), `AFRO`.
  - `BEN`: Lower middle income, `preparatory_transition` (Gavi-eligible), `AFRO`.
  - `MLI`: Low income, `initial_self_financing` (Gavi-eligible), `AFRO`.
  - `NER`: Low income, `initial_self_financing` (Gavi-eligible), `AFRO`.
  - `SLE`: Low income, `initial_self_financing` (Gavi-eligible), `AFRO`.
- **WHO World Malaria Report 2013–2025 verification:** Archived `sources/medicines/2026-12-30/who_wmr_2013.pdf` (`8,888,279` bytes, SHA-256 `a21be64e084cd55072369b2c5cee72ebc4b65172c10208a8b67f96eeb7381fe7`) and verified country profiles and policy annexes across all 11 archived WMR editions (2013, 2014, 2016–2025) for `AGO`, `BEN`, `MLI`, `NER`, `SLE`.
  - WMR 2013 country profiles (`AGO` p.131 `QN 2006`, `BEN` p.136 `QN 2004`, `MLI` p.183 `QN –`, `NER` p.192 `QN 2005`, `SLE` p.205 `AM; QN 2004`) confirm none of the 5 listed `AS` in WMR 2013.
  - WMR 2014 country profiles (`AGO` p.84, `BEN` p.89, `NER` p.144, `SLE` p.157) list `AS` with blank adoption year (`–`) and Annex 2B p.200 (policy 2013) lists `AS` → recorded as `2013` with `upper_bound` (matching `NPL` in `scripts/extract_wave3b.py`).
  - `MLI` listed `QN` through WMR 2019 (policy 2018) and switched cleanly to `AS` in WMR 2020 (policy 2019), remaining `AS` through WMR 2025 → clean `2019` (`policy_adoption`).
  - None of the 5 countries listed `AS-PYR` (`pyras`) in WMR 2016–2025.
- **Global bulk feeds reused from verified 2026-12-29 snapshots** (already hashed in `sources/manifest.csv`): `who_intro`, `gf_pqr_transactions.csv.gz`, `who_crp_registered_products.xlsx`, `who_tb_notifications.csv`, `who_wmr_{2014,2016..2025}.pdf`, `who_wla_crp_registered.xlsx`, `who_crp_ivd_registered.xlsx`, `who_tb_labs.csv`, plus existing parsed `data/extracted/unicef_gavi_shipments.csv` (mapping both `Niger` and `Niger (the)` to `NER`).
- **National regulatory portal snapshots (`sources/registers/<ISO>/2026-12-30/`):**
  - **Benin ABMed (`BEN`):** `abmed_home.html`, `abmed_repertoire.html` (530 pages, live public directory), `abmed_retires.html` (18 pages, 174 withdrawn/suspended rows, 0 tracked hits), plus 11 keyword-search snapshots (`rotarix`, `synflorix`, `menafri`, `pneumosil`, `mosquirix`, `cervarix`, `pyramax`, `acriptega`, `dolutegravir` p1–p2, `glargine`, `artesunate` p3). Forensics across 14 spread-out pages confirm permanent original issue year prefixes (`AMM_/AC_` 2016–2025 `n=82` Spearman `rho=0.9908`, `exp-yr` in `{2,5..12}`, `34/82` expired `<2026` still listed; legacy `/YY` 1999–2015 `n=47` `rho=0.9189`, `26/47` expired still listed; `lapsed_dropped=false`).
  - **Mali DPM (`MLI`):** `dirpharma_home.html`, `dpm_nomenclature.html`, `Nomenclature_2024.csv` (2,758 product rows, Edition Février 2025), `NOMENCLATURE_FEVRIER_2024.pdf` (431 pp). `validity_year - visa_year` is `5y=1,288`, `10y=744`, `15y=307` (`99.2%` exact multiples of 5), proving `N° VISA` keeps original issue year across renewals; sparse years (`2019=32`, `2022=15`, `2023=17`) and 2011 floor require `upper_bound` caveats (`lapsed_dropped=true`, consistent with `DEC-2026-12-28-07`).
  - **Sierra Leone PBSL (`SLE`):** `pbsl_home.html`, `RegisteredProducts.html`, `pb-regprods-biologicals.pdf` (4 pp, 17 PBSL numbers all `2021-11-18`), `pb-regprods-alleopathics.pdf` (47 pp, 223 PBSL numbers `2021–2022` only), `pb-regprods-devices.pdf` (5 pp, 0 Xpert/OraQuick hits), `pb-regprods-chemicals.pdf`. Truncated `floor_year=2021` requires `upper_bound` on all PBSL M3 rows.
  - **Angola ARMED (`AGO`):** `armed_home.html`, `armed_lista.html` (React SPA shell).
  - **Niger ANRP (`NER`):** `anrp_home.html`, `anrp_nomenclature.html`, `Nomenclature-2024.pdf` (74.2 MB, 86 pp scanned image-only).
- **Open-access PMC XMLs & Gavi HTML (`sources/web/2026-12-30/`):** `pmc10140870_rota_switch.xml`, `pmc12390709_ben_rota.xml`, `pmc7414647_ben_pcv13.xml`, `pmc5932871_ago_pcv13.xml`, `pmc6727070_mli_pcv13.xml`, `pmc6761310_ner_pcv13.xml`, `pmc13238436_sle_pcv.xml`, `pmc12197630_ago_rotarix.xml`, `pmc13883846_sle_hpv.xml`, `gavi_2022_sle_hpv.html`.

## 2. Blocked / Unavailable Portals (Documented Honestly, Never Bypassed)

- **Angola ARMED (`AGO`):** `https://www.armed.gov.ao/` is a React SPA backed by `armed-production-server.up.railway.app`, whose medicine endpoints (`/medicamento-aims?page=1`, `/menu/medicamentos`) return **`HTTP 401 Unauthorized {"message":"Não autenticado"}`** without a bearer token. No hardcoded SPA token was extracted or used, and no auth boundary was bypassed.
- **Niger ANRP (`NER`):** ANRP replaced DPH/MT under Decree `2022-539`. `Nomenclature-2024.pdf` (74.2 MB, 86 pp) is a scanned image-only PDF (`0` extractable text characters via `pypdf`), and the wpDataTables web view exposes no CSV/JSON export. Left honestly `not_found`.
- **Mali DPM vaccines/biologics (`MLI`):** `Nomenclature_2024.csv` contains only legacy vaccines (`TYPHIM Vi`, `HEXAXIM`, `STAMARIL`, `VAXIGRIP`, etc.) and no tracked biologics.
- **Sierra Leone PBSL exclusions (`SLE`):** `Herceptin Trastuzumab - 600mg/5ml` (`PBSL-12-22/ALL/0148/ROC`) excluded from IV `trastuzumab` (consistent with `DEC-2026-12-28-01`); `TYPHIBEV` (`PBSL-11-21/VAC/0006/BEL` & `0010/BEL`, Biological E Vi-CRM197) excluded from `typbar_tcv` (Bharat Biotech).

## 3. Milestones Added (`+600` rows vs `main` `236c497`, `0` removed, `0` changed; **171 newly `found`**)

Aligned `scripts/extract_wave3c.py` with the corrected `scripts/extract_wave3b.py` rules (PR #10): WHO intro `val.startswith("Yes")`, WHO TB `started` rule (`(tx.isdigit() and int(tx) > 0) or (u == "1" and tx != "0")` with gap `upper_bound` checks — capturing **`NER` `dlm` `2018`**, a `ministry_pilot` because WHO's file gives no number of patients), WMR `(yr, sid, ev, bound_reason)` tuples, and exact per-snapshot BEN ABMed `source_id`s with verbatim HTML row text:

| Modality | Country | M3 | M4 | M5 | M6 | Notes |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| `vaccine` | `AGO`/`BEN`/`MLI`/`NER`/`SLE` | 6 | 9 | 9 | 19 | **M3:** `BEN` ABMed clean (5: `rotarix` 2018, `synflorix` 2012, `menafrivac` 2012 [`MENAFRIV AC`], `pneumosil` 2020, `mosquirix` 2024); `SLE` PBSL `upper_bound` (1: `rotarix` `2022-04-08`). **M4/M5:** UNICEF Gavi deliveries (`BEN` 3+3 incl. `rotavac` `2019-08-13`; `MLI` 1+1 `r21`; `NER` 3+3 incl. `typbar_tcv` `2026-04-14` probable `TCV-5`; `SLE` 2+2 `gardasil4` & `mosquirix`). **M6:** 11 primary-source events (`AGO`/`BEN`/`MLI`/`NER`/`SLE` `prevenar13` & rotavirus; `SLE` `gardasil4` `2022-10-03` Gavi) + 8 `who_intro_raw` events (`MLI` `gardasil4`/`r21`/`menafrivac`, `BEN` `menafrivac`/`mosquirix`, `NER` `menafrivac`/`mosquirix`, `SLE` `mosquirix`). |
| `medicine` | `AGO`/`BEN`/`MLI`/`NER`/`SLE` | 8 | 32 | 32 | 12 | **M3:** `BEN` ABMed clean (4: `as_inj` 2012, `pyras` 2016, `tld` 2018, `dtg50` 2020); `MLI` DPM `upper_bound` (2: `as_inj` 2017, `tld` 2024); `SLE` PBSL `upper_bound` (2: `as_inj` `2021-11-19`, `dtg50` `2022-04-08`). **M4/M5:** Global Fund PQR (`upper_bound`, 32 pairs incl. `BEN` `pyras`). **M6:** WHO TB (`DEC-2026-12-28-08` & PR #16: `AGO` `bdq` 2019, `BEN` `bdq` 2015 `ministry_pilot`, `MLI` `bdq` 2021, `NER` `bdq` 2021, **`NER` `dlm` 2018 `ministry_pilot`** [`2017:no`, `2018:yes` without count], `SLE` `bdq` 2017 `upper_bound`, `SLE` `pa` 2022 `upper_bound`) + WMR policy (`MLI` `as_inj` 2019 clean; `AGO`/`BEN`/`NER`/`SLE` `as_inj` 2013 `upper_bound`). |
| `diagnostic` | `AGO`/`BEN`/`MLI`/`NER`/`SLE` | 1 | 18 | 18 | 5 | **M3:** `BEN` `oraquick_hiv_st` via WHO PQ IVD CRP (`2026-10-09`, `AMM_2026_23294`, `upper_bound`). **M4/M5:** Global Fund PQR (`upper_bound`, 18 pairs). **M6:** **All 5** `xpert_mtb_rif` starts are clean post-2011 (`AGO` 2014, `BEN` 2012, `MLI` 2014, `NER` 2013, `SLE` 2016). |
| `biologic` | `AGO`/`BEN`/`MLI`/`NER`/`SLE` | 2 | 0 | 0 | 0 | **M3:** `BEN` `insulin_glargine` (`BASALOG 10142/15`, 2015, clean); `SLE` `rituximab` (`Mabthera 500mg/50ml`, `2022-12-15`, `upper_bound`). `Herceptin 600mg/5ml` SC excluded (`DEC-2026-12-28-01`). |

## 4. Verification Gate Results

- `python3 -m atlas build`: **PASS** (`30 products`, `42 countries`, `5,100 milestones`, `1,516 found`, `11,844 lag rows`, `1,597 annual prices`, `209 findings`; auto-renewed `data/medicines/analysis/price_summary.csv` across all 42 countries per PR #12).
- `uv run --no-project --with duckdb python3 -m atlas compile`: **PASS** (`atlas.sqlite` 6,483,968 B, DuckDB + 12 Parquet files, 134 total artifacts incl. 5 new country pages).
- `python3 -m atlas brief`: **PASS** (`launch_investment_research_brief.md` 35,924 chars + HTML).
- `python3 benchmarks/red_team_audit.py`: **8/8 PASS** (renewed `audit/red_team_audit_report.{json,md}`).
- `python3 benchmarks/agent_eval_20q.py`: **20/20 PASS** (`zero_misquoted_bounds=True`, `provenance_100pct=True`; updated Q16 `initial_self_financing` set to include `MLI`, `NER`, `SLE`).
- `node --no-warnings tests/evidence.mjs`: **PASS** (verified 42 countries / 1,260 pairs / 5,100 milestones / 1,516 found / 134 dist artifacts).
- `python3 -m atlas check`: **PASS** (**`0 errors`**, `702 reviews`, `102 notes`; 244 older archived files reside in the separate archive, all Wave 3C local snapshots SHA-256 verified).
- `python3 -m atlas verify --base-ref origin/main --markdown`: **`Tier 2 · ESCALATE_TIER2`** (`quote_fidelity: REVIEW`, `renewal_trap: PASS`, `ceremony_rollout_trap: PASS`, `bound_honesty: PASS`, `median_regression: PASS`; **0 constitutional violations**).
- `python3 -m unittest discover -s tests`: **PASS** (`Ran 77 tests — OK (skipped=5)`), including PR #10–#16 tests and `test_wave3c_africa_and_ben_mli_sle_registers`.
- **37-country parity check vs `origin/main` `ac3f2f1`:** `0` non-`source_sha256` field changes across all 37 older countries and global rows (`source_sha256` updated only on `vax_register_unavailable_2026_12_22` which hashes `registry/countries.json`).
- **PII / Hygiene Audit:** `0` personal emails or phone numbers added; `0` raw files under `sources/` staged (`sources.zip` left untracked and excluded).

## 5. `atlas diff` Median Impact Summary (vs `origin/main` `ac3f2f1`)

- **Milestones:** `+600` added, `-0` removed, `0` data/date/scope/bound changes to the 37 older countries (zero historical regressions).
- **Headline Findings:** `+22` added, `-12` removed (country-group label refresh `37 -> 42`):
  - `biologic` `approval_to_registration_M1_to_M3` (`product: Insulin glargine`): `pairs` `4 → 5`; median `7.6..13.5 → 8.4..20.4` mo (`BEN` `BASALOG` 2015); `Rituximab` bounded `6 → 7` (`SLE` `Mabthera` `2022-12-15`); all biologics `n=16 → 17`, median `12.6..16.9 → 13.4..20.4` mo across 5 countries.
  - `diagnostic` `total_M1_to_M6` (`m6_scope: national_programme`): `pairs` `20 → 25`.
  - `diagnostic` `total_M1_to_M6` (`product: Xpert MTB/RIF`): `pairs` `17 → 22`; median `32.1..45.0 → 44.1..57.0` mo (`AGO`/`MLI` 2014, `BEN` 2012, `NER` 2013, `SLE` 2016 all clean). *Per `DEC-2026-12-28-10`, each Xpert MTB/RIF lag timed from April 2009 CE-IVD would be 20 months shorter if timed from WHO endorsement (Dec 2010).*
  - `medicine` `total_M1_to_M6` (`m6_scope: national_programme`): `pairs` `54 → 57` (median unchanged at `40.6..52.6` mo); bounded `38 → 40`; `ministry_pilot` `pairs` `15 → 17`, median `44.2..52.6` mo (`BEN` `bdq` 2015, `NER` `dlm` 2018); `policy_adoption` `bounded` `34 → 39`.
  - `vaccine` `total_M1_to_M6` (`all first introductions`): `pairs` `90 → 108`; median `84.5..93.0 → 84.8..96.2` mo; counting waiting `162.8..172.3 → 160.3..162.8` mo (`101` waiting).
  - `vaccine` `PQ_to_rollout_M2_to_M6` (`all first introductions`): `pairs` `99 → 118`; median `59.1..61.7 → 57.3..61.2` mo.
  - `vaccine` `E_M5_to_M6` (`all first introductions`): `pairs` `33 → 41`; median `1.8..3.2 → 1.6..4.5` mo.
  - `vaccine` `B_M2_to_M3` (`all first introductions`): `pairs` `17 → 19`; median `-8.1..-4.6 → -4.3..-4.3` mo (`BEN` ABMed clean M3s).
  - `vaccine` `PQ_to_rollout_M2_to_M6` (`product: Mosquirix`): `pairs` `5 → 8`; median `-34.0..-34.0 → 17.6..18.5` mo (`BEN`/`NER`/`SLE` 2024 routine rollouts).

## 6. Repairs After the Check Against the Sources (1 January 2027)

All `171` new dates match the archived sources. These details were corrected before the merge:

- **Prices at first delivery:** the scripts of waves 3B and 3C took the median of everything delivered on the first day and skipped flagged prices. They now call `price_line` in `scripts/build_med_prices.py`, so all 42 countries follow one rule. Four prices changed: pyronaridine-artesunate in Benin (`0.18145` → `0.13578` USD), dolutegravir 50 mg in Sierra Leone (`0.10833` → `0.10572` USD), and injectable artesunate in Mali and Nepal, where the row now shows the true first delivery (`2017-09-29` and `2012-10-31`) with its flagged price. A price change is left blank when only one year has a price.
- **Quote for Prevenar 13 in Mali:** it was only "Mali (March, 2011)" and now gives the whole sentence, which names the vaccine.
