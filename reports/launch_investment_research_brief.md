# Access Lag Atlas (`v1.3.1`): Launch Investment & Research Brief

## Measuring Where Time Disappears Between Global Approval and Patient Access Across Africa, Asia & Latin America

**Release:** `v1.3.1` · **Generated:** `2027-01-02` · **Data License:** `CC-BY-4.0` · **Code License:** `MIT`  
**Canonical Portal:** https://accesslagatlas.org · **Repository:** https://github.com/Akinloluwinc/access-lag-atlas  
**Reproducibility:** *The tables and headline lag figures in this brief are computed from `dist/atlas.sqlite` by `python3 -m atlas brief`. Interpretation and recommendations are written by hand.*

---

## Executive Summary

Global health capital allocation often optimizes for regulatory approval (`M1`) while treating downstream country access (`M6`) as an unmeasured black box. **Access Lag Atlas `v1.3.1`** closes that gap with a byte-provenance-verified database spanning **36 essential health products** (12 vaccines, 14 HIV/TB/malaria medicines, 5 in vitro diagnostics, 5 WHO-prequalified biologics) across **42 countries** in Africa, Asia, and Latin America (**1512 product-country pairs**), built from **6120 milestones** (1707 `found`, **100.0% tied to a source file saved with its SHA-256** across 369 primary sources) and **1837 annual unit price observations**.

Five core findings stand out for global health investors, multilateral procurers, manufacturers, and researchers:

1. **Most of the measured vaccine lag falls after WHO prequalification.** Completed vaccine introductions (`n=111` clean; `10` lower-bounded excluded) took a median of **88.7..96.2 mo** from first approval (`M1 → M6`), **79%–81%** of it after WHO PQ. Counting the `95` country and vaccine-type combinations still waiting raises the estimated median to **150.8..160.3 mo** (**142.1..148.1 mo** without meningococcal A). National medicine rollouts (`n=66` clean; `56` bounded excluded) took **40.6..52.6 mo**; for medicines the share after WHO PQ is smaller, **2%–12%** across all rollout scopes (`n=90`). WHO-prequalified biologics took **15.2..20.4 mo** from approval to national registration (`n=21` clean, in only 5 countries with usable registers). Diagnostics in national TB laboratory programmes took **32.1..45.0 mo** (`n=25` clean; `22` bounded excluded). HIV self-testing pilots (`n=4` clean, 36.0..60.0 mo) are reported separately (`DEC-2026-12-28-05`).
2. **Recent launches have been faster, but unevenly.** Clean 2025-approved medicine rollouts (`Lenacapavir injection` for HIV PrEP, `n=11` clean) reached national programme launch in **10.0 mo** (fastest: **5.5 months** in Eswatini), compared with **72.1..84.1 mo** for national rollouts of the 2012 medicine cohort (`n=24`). The lenacapavir figure counts only countries that have already launched. `R21/Matrix-M` has no clean median: all `11` computed country pairs carry `lower_bound` caveats (due to an `upper_bound` on CDSCO India `M1`) and `22` remain `open`.
3. **Rollout definitions (`m6_scope`) materially shift observed lags.** Under ratified rule `DEC-2026-12-22-03`, national programme rollouts, ministry pilots, guideline policy adoption years, and clinic research networks are strictly separated. Mixing medicine `national_programme` (`40.6..52.6 mo`, `n=66`) with `policy_adoption` (`79.0..85.5 mo`, `n=10`) or `ministry_pilot` (`44.2..52.6 mo`, `n=20`) distorts cross-disease comparisons.
4. **What a register's date means differs from one regulator to the next.** Across `313` found `M3` registrations across all 4 modalities, `national_standard` medicine registrations show a clean `PQ → M3` median of `3.6 mo` (`n=49`), whereas all `53` `who_crp` registrations carry mandatory `upper_bound` caveats (`≤ 42.2 mo`) because an earlier non-CRP national filing cannot be excluded. Several public registers show the date of the current licence cycle (for example Nigeria's Greenbook, Ghana's three-year cycle and renewed entries in Botswana's register); the Atlas does not read those dates as first registrations. Other registers list only licences in force (Uganda, Zimbabwe, Tanzania, Kenya, Ethiopia), so an earlier registration that lapsed cannot be seen, and their dates are latest-possible dates (`DEC-2026-12-28-07`).
5. **Generic entry and market shaping drive 50%–99% nominal price collapses.** Global Fund nominal USD median prices fell sharply for Dolutegravir 50 mg and Bedaquiline while UNICEF Gavi awarded vaccine prices show competitive entry across PCV (`Pneumosil` vs `Prevenar 13`), rotavirus (`Rotavac` vs `Rotarix`), malaria (`R21` vs `Mosquirix`), typhoid (`Typbar-TCV`), and Global Fund diagnostic procurement (`Xpert` cartridges & `OraQuick HIV Self-Test`).

| Corpus Dimension | Verified v1.3.1 Metric | Epistemic Safeguard |
| :--- | :--- | :--- |
| Tracked Products × Countries | **36 × 42 = 1512 pairs** | Locked in `registry/products.json` & `registry/countries.json` (`DEC-2026-12-22-04`, `06`, `07`) |
| Milestones (`found` / total) | **1707 / 6120** (`100.0%` archived bytes) | Each `found` milestone names a source whose SHA-256 is in `sources/manifest.csv`; the saved files are kept outside this repository |
| Primary Sources Archived | **367 / 369** | Address, retrieval time and SHA-256 of every file in `sources/manifest.csv` |
| Pairs with any country-level date | **771 / 1512** | The other pairs have only global dates (`M1`, `M2`) or none |
| Pairs with both registration (`M3`) and rollout (`M6`) | **144 / 1512** | Needed to split a lag at national registration |
| Country-level dates from Global Fund orders and deliveries | **728 / 1637** (`44%`) | Latest-possible dates (`upper_bound`): other buyers may have supplied earlier |
| Computed Lag Rows / Total | **4079 / 14112** | Formal bound algebra separates clean vs. bounded/excluded/open |
| Annual Price Series | **1837** annual rows | Original nominal currency (USD/EUR, zero FX conversion; `DEC-2026-12-22-02`) |
| Ratified Decisions (ADRs) | **33** ratified records | Append-only governance constitution in `DECISIONS.jsonl` |

---

## 1. Headline Cross-Modality Access Lags (`M1 → M6`) & `m6_scope` Harmonization

Access Lag Atlas enforces two non-negotiable statistical rules: (1) **precision intervals `[lag_low_months, lag_high_months]`** are computed directly from exact source date granularity (`day`, `month`, `year`) rather than imputed midpoints, and (2) **clean headline medians include ONLY unbounded computed lags (`bound == ''`)** while reporting bounded, excluded, and open counts explicitly beside every estimate.

### 1.1 Modality Headline Summary (Total `M1 → M6`)

| Modality & Cohort | Clean Unbounded `n` | Clean Median Interval | Range (`min..max`) | Bounded / Excluded | Open Lags | Post-PQ Share |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Vaccines (completed first introductions)** | `111` | **88.7..96.2 mo** | `9.1..238.3 mo` | `10` (`{'lower_bound': 8, 'excluded': 2}`) | `131` | `79%..81%` (`n=111`) |
| **Medicines (national programmes, 42 countries)** | `66` | **40.6..52.6 mo** | `5.0..120.8 mo` | `56` (`{'upper_bound': 39, 'unknown_bound': 17}`) | `0` | `2%..12%` (all rollout scopes, `n=90`) |
| **Diagnostics (national TB laboratory programmes)** | `25` | **32.1..45.0 mo** | `-2.9..117.0 mo` | `22` (`{'upper_bound': 22}`) | `0` | `n/a` |
| **Biologics (Approval → Reg M1 → M3, 5 countries)** | `21` | **15.2..20.4 mo** | `-0.5..206.2 mo` | `24` (`{'upper_bound': 24}`) | `0` | `13–23 yr M1 → M2 PQ` |

**Counting countries still waiting.** The vaccine median above covers completed introductions only. `95` country and vaccine-type combinations have no introduction yet. A Kaplan-Meier estimate that counts them gives **150.8..160.3 mo**, or **142.1..148.1 mo** without meningococcal A, whose vaccine was made for the African meningitis belt. Both assume every listed country intends to introduce the vaccine.

**Diagnostics count national programmes only.** Diagnostics in national TB laboratory programmes took **32.1..45.0 mo** (`n=25` clean; `22` bounded excluded). HIV self-testing pilots (`n=4` clean, 36.0..60.0 mo) are reported separately (`DEC-2026-12-28-05`). The bounded lags are left out because their rollout date is only a latest-possible date, in most cases because WHO's laboratory file has no Xpert figures before 2011, so a first year of 2011 may hide an earlier start. Xpert MTB/RIF is timed from its European CE-IVD marking in April 2009 (`DEC-2026-12-28-06`); timed from WHO's endorsement in December 2010 instead, each of its lags would be 20 months shorter.

### 1.2 Decomposition by Rollout Scope (`m6_scope` — `DEC-2026-12-22-03`)

Because primary public sources document country adoption at different operational thresholds, pooling them silently creates apples-to-oranges distortion. Separating `m6_scope` keeps guideline adoption years, pilots and national rollouts apart, and isolates research-clinic samples (`clinic_network_sample`, which are 100% `upper_bound`).

| Modality | `m6_scope` | Clean `n` | Clean Median | Bounded / Excluded | Operational Definition |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `vaccine` | `ministry_pilot` | `3` | **45.2 mo** | `0` (`{}`) | Sub-national pilot or early-adopter sites run with the Ministry of Health |
| `vaccine` | `national_programme` | `131` | **84.3..96.7 mo** | `14` (`{'excluded': 2, 'lower_bound': 10, 'unknown_bound': 1, 'upper_bound': 1}`) | Routine national rollout, national switch/addition, or national TB programme patient starts |
| `medicine` | `clinic_network_sample` | `0` | **—** | `7` (`{'upper_bound': 7}`) | Earliest use observed in research-network clinics (IeDEA); low confidence + upper_bound |
| `medicine` | `ministry_pilot` | `20` | **44.2..52.6 mo** | `15` (`{'lower_bound': 5, 'unknown_bound': 4, 'upper_bound': 6}`) | Sub-national pilot or early-adopter sites run with the Ministry of Health |
| `medicine` | `national_programme` | `66` | **40.6..52.6 mo** | `56` (`{'unknown_bound': 17, 'upper_bound': 39}`) | Routine national rollout, national switch/addition, or national TB programme patient starts |
| `medicine` | `policy_adoption` | `10` | **79.0..85.5 mo** | `39` (`{'lower_bound': 20, 'unknown_bound': 18, 'upper_bound': 1}`) | National guideline, formulary or reimbursement decision (for example a WHO malaria policy year); use in clinics may lag |
| `diagnostic` | `ministry_pilot` | `4` | **36.0..60.0 mo** | `3` (`{'upper_bound': 3}`) | Sub-national pilot or early-adopter sites run with the Ministry of Health |
| `diagnostic` | `national_programme` | `25` | **32.1..45.0 mo** | `22` (`{'upper_bound': 22}`) | Routine national rollout, national switch/addition, or national TB programme patient starts |
| `biologic` | `national_programme` | `0` | **—** | `8` (`{'upper_bound': 8}`) | Routine national rollout, national switch/addition, or national TB programme patient starts |
| `biologic` | `policy_adoption` | `7` | **142.2..143.1 mo** | `2` (`{'upper_bound': 2}`) | National guideline, formulary or reimbursement decision (for example a WHO malaria policy year); use in clinics may lag |

---

## 2. Bottleneck Attribution: Where Time Disappears Across `M1 → M6`

Decomposing total access lag into sequential pipeline segments reveals where targeted capital or policy interventions yield the largest month-for-month acceleration.

### 2.1 Vaccine First-Introduction Pipeline Waterfall

| Segment | Milestones | Clean `n` | Clean Median | Range (`min..max`) | Bounded / Excluded | Open |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `A` | M1 → M2 (WHO PQ) | `113` | **11.2 mo** | `5.9..83.7 mo` | `8` | `0` |
| `B` | M2 → M3 (National Reg) | `19` | **-4.3 mo** | `-50.5..47.0 mo` | `16` | `0` |
| `C` | M2 → M4 (WHO PQ→Funding/PO) | `2` | **31.6..32.6 mo** | `10.3..54.0 mo` | `44` | `0` |
| `D` | M4 → M5 (Delivery) | `0` | **—** | — | `44` | `0` |
| `E` | M5 → M6 (Rollout) | `41` | **1.6..4.6 mo** | `-28.9..51.1 mo` | `10` | `0` |
| `PQ_to_first_doses` | M2 → M5 (First Doses) | `41` | **86.7 mo** | `5.8..220.3 mo` | `10` | `0` |
| `PQ_to_rollout` | M2 → M6 (Post-PQ Total) | `121` | **60.8..62.9 mo** | `-38.7..227.1 mo` | `0` | `0` |
| `Total` | M1 → M6 (End-to-End) | `111` | **88.7..96.2 mo** | `9.1..238.3 mo` | `10` | `0` |
| `reg_to_rollout` | M3 → M6 (Post-Reg Total) | `19` | **11.2..18.3 mo** | `-14.7..154.8 mo` | `16` | `0` |
| `to_first_doses` | M1 → M5 (First Doses) | `33` | **134.9..135.6 mo** | `33.1..231.6 mo` | `18` | `0` |

### 2.2 Essential Medicines Pipeline Waterfall (42 Countries)

| Segment | Milestones | Clean `n` | Clean Median | Range (`min..max`) | Bounded / Excluded |
| :--- | :--- | :---: | :---: | :---: | :---: |
| `A` | M1 → M2 (WHO PQ) | `420` | **19.7 mo** | `0.0..130.6 mo` | `126` |
| `B` | M2 → M3 (National Reg) | `49` | **3.6 mo** | `-193.1..157.2 mo` | `116` |
| `C` | M2 → M4 (WHO PQ→Funding/PO) | `0` | **—** | — | `237` |
| `D` | M4 → M5 (Delivery) | `0` | **—** | — | `244` |
| `E` | M5 → M6 (Rollout) | `9` | **0.5..1.0 mo** | `-0.9..13.9 mo` | `77` |
| `Total` | M1 → M6 (End-to-End) | `66` | **40.6..52.6 mo** | `5.0..120.8 mo` | `56` |
| `approval_to_delivery` | M1 → M5 (Approval→Deliv) | `12` | **9.1 mo** | `4.5..36.4 mo` | `251` |
| `approval_to_registration` | M1 → M3 (Approval→Reg) | `43` | **19.1 mo** | `2.3..143.7 mo` | `128` |
| `registration_to_delivery` | M3 → M5 (Reg→Deliv) | `4` | **8.1 mo** | `1.0..32.8 mo` | `99` |

`E` and `Total` count national programmes only (`DEC-2026-12-25-01`); section 1.2 shows the other scopes.

> **Analytical Takeaway:** For completed vaccine introductions, first approval to WHO prequalification (`Segment A`) has a median of `11.2 mo`; **79%–81%** of the total falls after WHO PQ (`PQ_to_rollout` median `60.8..62.9 mo`, `n=121`). For medicines, Global Fund deliveries sometimes come before national registration, which gives negative `registration_to_delivery` lags. `approval_to_delivery` has `251` bounded rows and only `12` clean first deliveries.

---

## 3. Lags by Approval-Year Cohort and Two Recent Launches

Grouping products by the year of first approval (`M1`) shows whether later products arrived sooner. The vaccine cohorts do not show a steady shortening, and a recent cohort holds only the countries that have already introduced the product, so its median will rise as slower countries follow. Medicine cohorts count national programmes only (`DEC-2026-12-25-01`).

### 3.1 Clean Total Lag by `M1` Approval Year Cohort

| Modality | M1 Cohort Year | Clean `n` | Clean Median | Range (`min..max`) | Bounded / Excluded | Open |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `vaccine` | `2006` | `54` | **108.4..114.0 mo** | `34.3..238.3 mo` | `2` | `0` |
| `vaccine` | `2009` | `40` | **46.8..48.5 mo** | `9.1..204.7 mo` | `0` | `0` |
| `vaccine` | `2013` | `4` *(small-n)* | **113.3..125.8 mo** | `70.0..154.7 mo` | `0` | `0` |
| `vaccine` | `2014` | `4` *(small-n)* | **71.5..87.3 mo** | `14.0..108.0 mo` | `0` | `0` |
| `vaccine` | `2015` | `8` | **101.3..102.2 mo** | `45.0..113.3 mo` | `0` | `0` |
| `vaccine` | `2018` | `1` *(small-n)* | **94.2..95.2 mo** | `94.2..95.2 mo` | `0` | `0` |
| `vaccine` | `2023` | `0` | **—** | — | `8` | `0` |
| `medicine` | `2010` | `0` | **—** | — | `0` | `0` |
| `medicine` | `2012` | `24` | **72.1..84.1 mo** | `12.1..108.1 mo` | `17` | `0` |
| `medicine` | `2013` | `4` *(small-n)* | **23.3..29.8 mo** | `9.8..120.8 mo` | `0` | `0` |
| `medicine` | `2014` | `5` | **44.2..56.1 mo** | `44.2..56.1 mo` | `8` | `0` |
| `medicine` | `2016` | `0` | **—** | — | `17` | `0` |
| `medicine` | `2017` | `6` | **14.0..16.4 mo** | `5.0..23.9 mo` | `1` | `0` |
| `medicine` | `2019` | `6` | **40.6..52.6 mo** | `40.6..64.6 mo` | `11` | `0` |
| `medicine` | `2020` | `4` *(small-n)* | **12.7..19.6 mo** | `6.7..30.6 mo` | `0` | `0` |
| `medicine` | `2021` | `6` | **26.4..34.8 mo** | `24.4..38.3 mo` | `1` | `0` |
| `medicine` | `2025` | `11` | **10.0 mo** | `5.5..18.4 mo` | `1` | `0` |

### 3.2 Spread of Clean Lags (`M1 → M6`)

Single product and country pairs are not ranked here. A pair's lag depends on which brand a country chose, on how precisely its dates are known and on what its sources happen to record, so the shortest and longest pairs say little about a country. The table gives the spread per group; every pair is in `lags.csv` with its caveats.

| Modality | Clean `n` | Shortest | Longest |
| :--- | :---: | :---: | :---: |
| Vaccines (completed first introductions) | `111` | `9.1 mo` | `238.3 mo` |
| Medicines (national programmes) | `66` | `5.0 mo` | `120.8 mo` |
| Diagnostics (national TB laboratory programmes) | `25` | `-2.9 mo` | `117.0 mo` |

A lag whose lower end is below zero is not a rollout before approval. It comes from a date known only to the year. Where a country registered a product before the approval the clock starts from, the pair is kept out of these figures: Rotarix was registered in Mexico in 2004 and in Brazil in 2005, before its European approval in February 2006 (`DEC-2026-12-28-09`).

### 3.3 Contrasting Modern Launches: Lenacapavir (`len_inj`) vs. R21/Matrix-M (`r21`)

- **Lenacapavir injection (`len_inj`, HIV PrEP, M1 `2025-06-18`):** Achieves a clean national-programme Total median of **10.0 mo** across `n=11` African countries (`1` upper-bounded), from `5.5` to `18.4` mo. These launches coincided with parallel regulatory review, early voluntary licensing and coordinated PEPFAR/Global Fund supply; the Atlas measures the timing and does not show which of these caused it.
- **R21/Matrix-M (`r21`, Malaria vaccine, M1 CDSCO India `2023-12-26`):** Demonstrates why Access Lag Atlas never fabricates clean averages. Because the earliest publicly verifiable CDSCO Form 28D/28DA manufacturing licence date (`2023-12-26`) may post-date an earlier new-drug permission, `r21` `M1` carries an `upper_bound` caveat — which propagates formally into **`lower_bound`** (`≥`) on all `11` computed country rollouts, while `22` tracked countries remain `open`. Investors see the exact `≥` lower bounds per country without polluting clean vaccine medians.

---

## 4. National Regulatory Pathways (`M3`) & Register Forensics

National registration (`M3`) is the milestone most easily misread, because many public registers show the date of the **current licence cycle** and not the first marketing authorisation (`METHODOLOGY.md` §3). Access Lag Atlas audits each regulator's register semantics before recording `M3` and tags every found registration with its `regulatory_pathway`.

| Modality | Regulatory Pathway | Found `M3` | `PQ → M3` Clean `n` & Median | `PQ → M3` Upper-Bound `n` & Median | `M1 → M3` Clean `n` & Median |
| :--- | :--- | :---: | :---: | :---: | :---: |
| `biologic` | `national_standard` | `45` | `n=21` (-156.7..-154.6 mo) | `n=24` (≤ `-21.6 mo`) | `n=21` (15.2..20.4 mo) |
| `diagnostic` | `national_standard` | `4` | `n=4` (-25.4..-19.4 mo) | `0` | `n=3` (10.7..14.4 mo) |
| `diagnostic` | `who_crp` | `3` | `0` | `n=3` (≤ `68.2 mo`) | `0` |
| `medicine` | `national_standard` | `117` | `n=49` (3.6 mo) | `n=62` (≤ `8.6 mo`) | `n=43` (19.1 mo) |
| `medicine` | `secondary_unverified` | `1` | `0` | `0` | `0` |
| `medicine` | `who_crp` | `53` | `0` | `n=53` (≤ `42.2 mo`) | `0` |
| `vaccine` | `national_standard` | `86` | `n=32` (8.1..8.6 mo) | `n=26` (≤ `35.1 mo`) | `0` |
| `vaccine` | `secondary_unverified` | `1` | `0` | `0` | `0` |
| `vaccine` | `special_or_emergency_auth` | `3` | `n=3` (-50.0..-49.5 mo) | `0` | `0` |

> **Policy Insight:** Across medicines, `national_standard` registrations with verifiable initial-grant dates take a clean median of **3.6 mo** after WHO PQ (`n=49`), whereas all **53 `who_crp` registrations** carry `upper_bound` caveats (`≤ 42.2` mo post-PQ). Where a register keeps the date of first registration, as Brazil's and South Africa's do, the time to registration can be measured; where it does not, the Atlas can only give a latest-possible date. `PQ → M3` also includes the time before a company applies, so it is not a measure of how long a regulator took.

### 4.1 Related Work on Approval Delays

Wang R, Chen J, Huang Y and Xu M measured the delay from a vaccine's first approval anywhere to each later national approval, for 416 new prophylactic vaccines in 123 countries, territories and areas, using the commercial Pharmaprojects database (Global disparities in regulatory approval of prophylactic vaccines, 2005–2024. *J Glob Health* 2026;16:04145; doi:10.7189/jogh.16.04145). They report a median delay of 213 days overall, 307 days in the WHO African region (55 approvals) and 471 days in low-income countries (9 approvals). Their study covers approval only: it does not follow WHO prequalification, funding, delivery or rollout, which are the steps the Atlas adds for a smaller set of products, from public sources.

The two sets of figures are not like for like. That study counts every new brand, including updated formulations, and its medians cover approvals that took place; it does not say how countries with no approval yet were handled. Its dates rest on manufacturers' voluntary reports, which the authors say may be incomplete for low- and middle-income countries, and a launch date stands in for the approval date in 6.7% of cases. The Atlas reads national registers and regulators' announcements for 12 vaccines chosen for their place in immunisation programmes, and treats a register date as a latest-possible date wherever an earlier registration could be hidden.

---

## 5. Unit Price Trajectories & Affordability Collapse

Under ratified rule `DEC-2026-12-22-02`, all prices remain **nominal in their original published currency** (USD or EUR, never FX-converted), forecast years are excluded, medicine outliers (`>4×` or `<0.25×` yearly worldwide median for `n ≥ 5`) are flagged `far_from_typical` and excluded from stats, and donated first vaccine doses remain unpriced.

### 5.1 Essential Medicines — Global Fund PQR Nominal USD Price Collapse

| Product | Unit | Years Observed | Peak Yearly Median (USD) | Lowest Yearly Median (USD) | Peak-to-Low Drop |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Linezolid 600 mg** (`lzd`) | `tablet` | `2014–2026` (`13y`) | `$6.90` | `$0.1600` | **-97.7%** |
| **Dolutegravir 50 mg** (`dtg50`) | `tablet` | `2016–2026` (`11y`) | `$5.43` | `$0.0297` | **-99.5%** |
| **Bedaquiline** (`bdq`) | `tablet` | `2015–2026` (`12y`) | `$4.79` | `$0.4444` | **-90.7%** |
| **Injectable artesunate** (`as_inj`) | `vial` | `2010–2026` (`17y`) | `$2.85` | `$1.33` | **-53.3%** |
| **Delamanid** (`dlm`) | `tablet` | `2016–2026` (`11y`) | `$2.53` | `$1.77` | **-30.0%** |
| **Pretomanid** (`pa`) | `tablet` | `2021–2026` (`6y`) | `$2.00` | `$1.23` | **-38.5%** |
| **Sofosbuvir 400 mg** (`sof`) | `tablet` | `2019–2025` (`6y`) | `$0.9286` | `$0.4821` | **-48.1%** |
| **Pyronaridine + artesunate** (`pyras`) | `tablet` | `2018–2026` (`9y`) | `$0.2277` | `$0.1930` | **-15.2%** |
| **Tenofovir + lamivudine + dolutegravir** (`tld`) | `tablet` | `2018–2026` (`9y`) | `$0.2000` | `$0.0918` | **-54.1%** |
| **Pyronaridine + artesunate** (`pyras`) | `sachet` | `2022–2026` (`4y`) | `$0.1358` | `$0.1333` | **-1.8%** |
| **Dolutegravir dispersible for children** (`dtg_ped`) | `tablet` | `2021–2026` (`6y`) | `$0.0500` | `$0.0417` | **-16.7%** |

### 5.2 Vaccines — UNICEF Supply Division Gavi FCA Awarded Prices (Original Currency)

| Vaccine | Currency | Years Observed | Lowest Awarded Price / Dose | Highest Awarded Price / Dose |
| :--- | :---: | :---: | :---: | :---: |
| **Gardasil** (`gardasil4`) | `USD` | `2013–2026` | `USD 4.50` | `USD 4.50` |
| **MenAfriVac** (`menafrivac`) | `USD` | `2010–2025` | `USD 0.4260` | `USD 0.9570` |
| **Mosquirix** (`mosquirix`) | `EUR` | `2023–2026` | `EUR 9.30` | `EUR 9.30` |
| **Pneumosil** (`pneumosil`) | `USD` | `2020–2026` | `USD 1.50` | `USD 7.00` |
| **Prevenar 13** (`prevenar13`) | `USD` | `2010–2026` | `USD 2.75` | `USD 7.00` |
| **R21/Matrix-M** (`r21`) | `USD` | `2024–2026` | `USD 2.99` | `USD 3.90` |
| **Rotarix** (`rotarix`) | `EUR` | `2012–2026` | `EUR 1.70` | `EUR 2.05` |
| **RotaTeq** (`rotateq`) | `USD` | `2012–2017` | `USD 3.20` | `USD 5.00` |
| **Rotavac** (`rotavac`) | `USD` | `2019–2026` | `USD 0.5000` | `USD 1.35` |
| **Synflorix** (`synflorix`) | `USD` | `2010–2026` | `USD 2.90` | `USD 7.00` |
| **Typbar-TCV** (`typbar_tcv`) | `USD` | `2018–2026` | `USD 0.9900` | `USD 1.50` |

### 5.3 In Vitro Diagnostics — Global Fund PQR Nominal USD Unit Prices

| Diagnostic | Unit | Years Observed | Peak Yearly Median (USD) | Lowest Yearly Median (USD) | Peak-to-Low Drop |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Xpert MTB/XDR** (`xpert_mtb_xdr`) | `cartridge` | `2020–2026` (`7y`) | `$90.00` | `$14.90` | **-83.4%** |
| **Xpert MTB/RIF** (`xpert_mtb_rif`) | `cartridge` | `2013–2026` (`14y`) | `$9.98` | `$7.97` | **-20.1%** |
| **Xpert MTB/RIF Ultra** (`xpert_mtb_ultra`) | `cartridge` | `2018–2026` (`9y`) | `$9.98` | `$7.97` | **-20.1%** |
| **OraQuick HIV Self-Test** (`oraquick_hiv_st`) | `test` | `2020–2026` (`7y`) | `$3.30` | `$2.00` | **-39.4%** |
| **Bioline HIV/Syphilis Duo** (`bioline_hiv_syphilis_duo`) | `test` | `2016–2025` (`10y`) | `$1.50` | `$1.00` | **-33.3%** |

---

## 6. Country Investment Profiles (42 Markets Across Africa, Asia & Latin America)

Context data (`data/unified/context_country.csv`) combines World Bank 2025 income and population figures, Gavi 2026 co-financing transition phases, Global Fund tracked delivery volumes and what each national register's dates mean. The last two columns count the clean Total lags the Atlas has for each country. Country medians are not shown and countries are not ranked: no country has more than a handful of clean pairs, and which pairs are clean depends on the sources available, not on the country's performance.

| Country | Gavi 2026 Transition Phase | WB Income & GNI/Cap | Pop `0–14` | GF Deliveries | Register Semantics | Clean vaccine lags (`n`) | Clean medicine lags, national programmes (`n`) |
| :--- | :--- | :--- | :---: | :---: | :--- | :---: | :---: |
| **Bangladesh** (`BGD`) | `accelerated_transition` | Lower middle income ($2,880) | `48.6M` | `77` | `unavailable` | `1` | `0` |
| **Côte d'Ivoire** (`CIV`) | `accelerated_transition` | Lower middle income ($2,510) | `12.9M` | `78` | `unavailable` | `4` | `2` |
| **Ghana** (`GHA`) | `accelerated_transition` | Lower middle income ($2,310) | `12.2M` | `114` | `current_licence_only` | `5` | `4` |
| **Burkina Faso** (`BFA`) | `initial_self_financing` | Low income ($840) | `9.8M` | `104` | `current_licence_only` | `5` | `1` |
| **DR Congo** (`COD`) | `initial_self_financing` | Low income ($680) | `48.8M` | `143` | `unavailable` | `1` | `1` |
| **Ethiopia** (`ETH`) | `initial_self_financing` | Low income ($1,030) | `50.7M` | `127` | `mixed_new_and_renewal` | `3` | `1` |
| **Malawi** (`MWI`) | `initial_self_financing` | Low income ($620) | `8.7M` | `184` | `unavailable` | `4` | `2` |
| **Mali** (`MLI`) | `initial_self_financing` | Low income ($1,010) | `11.0M` | `52` | `first_registration_year_in_number` | `4` | `1` |
| **Mozambique** (`MOZ`) | `initial_self_financing` | Low income ($540) | `15.1M` | `309` | `unavailable` | `3` | `2` |
| **Niger** (`NER`) | `initial_self_financing` | Low income ($640) | `12.3M` | `54` | `unavailable` | `5` | `1` |
| **Rwanda** (`RWA`) | `initial_self_financing` | Low income ($1,030) | `5.3M` | `22` | `first_registration_since_floor` | `2` | `2` |
| **Sierra Leone** (`SLE`) | `initial_self_financing` | Low income ($870) | `3.3M` | `38` | `first_registration_day` | `4` | `0` |
| **Uganda** (`UGA`) | `initial_self_financing` | Low income ($970) | `21.4M` | `170` | `first_registration_day` | `3` | `4` |
| **Argentina** (`ARG`) | `not_eligible` | Upper middle income ($12,890) | `10.1M` | `0` | `unavailable` | `2` | `1` |
| **Botswana** (`BWA`) | `not_eligible` | Upper middle income ($8,150) | `0.8M` | `0` | `first_registration_year_in_number` | `3` | `3` |
| **Brazil** (`BRA`) | `not_eligible` | Upper middle income ($9,330) | `42.1M` | `0` | `first_registration_day` | `2` | `1` |
| **Colombia** (`COL`) | `not_eligible` | Upper middle income ($6,760) | `10.8M` | `1` | `unavailable` | `3` | `1` |
| **Egypt** (`EGY`) | `not_eligible` | Lower middle income ($3,840) | `37.1M` | `7` | `unavailable` | `0` | `2` |
| **Eswatini** (`SWZ`) | `not_eligible` | Lower middle income ($3,750) | `0.4M` | `8` | `unavailable` | `1` | `3` |
| **India** (`IND`) | `not_eligible` | Lower middle income ($2,490) | `360.3M` | `45` | `unavailable` | `3` | `1` |
| **Indonesia** (`IDN`) | `not_eligible` | Upper middle income ($4,810) | `70.1M` | `59` | `unavailable` | `3` | `2` |
| **Mexico** (`MEX`) | `not_eligible` | Upper middle income ($11,990) | `32.3M` | `0` | `first_registration_since_floor` | `0` | `1` |
| **Morocco** (`MAR`) | `not_eligible` | Lower middle income ($3,790) | `9.8M` | `35` | `unavailable` | `3` | `1` |
| **Namibia** (`NAM`) | `not_eligible` | Lower middle income ($4,310) | `1.1M` | `8` | `unavailable` | `1` | `1` |
| **Peru** (`PER`) | `not_eligible` | Upper middle income ($7,100) | `8.2M` | `8` | `unavailable` | `1` | `0` |
| **Philippines** (`PHL`) | `not_eligible` | Upper middle income ($4,320) | `32.9M` | `75` | `unavailable` | `2` | `1` |
| **South Africa** (`ZAF`) | `not_eligible` | Upper middle income ($6,790) | `16.5M` | `518` | `first_registration_day` | `1` | `1` |
| **Sri Lanka** (`LKA`) | `not_eligible` | Upper middle income ($3,550) | `4.9M` | `13` | `current_licence_only` | `1` | `1` |
| **Thailand** (`THA`) | `not_eligible` | Upper middle income ($7,210) | `10.8M` | `66` | `first_registration_year_in_number` | `1` | `1` |
| **Viet Nam** (`VNM`) | `not_eligible` | Upper middle income ($4,140) | `23.7M` | `48` | `unavailable` | `2` | `0` |
| **Angola** (`AGO`) | `preparatory_transition` | Lower middle income ($2,650) | `16.4M` | `58` | `unavailable` | `2` | `1` |
| **Benin** (`BEN`) | `preparatory_transition` | Lower middle income ($1,640) | `5.9M` | `61` | `first_registration_year_in_number` | `4` | `1` |
| **Cambodia** (`KHM`) | `preparatory_transition` | Lower middle income ($2,390) | `5.2M` | `67` | `unavailable` | `2` | `1` |
| **Cameroon** (`CMR`) | `preparatory_transition` | Lower middle income ($1,680) | `11.8M` | `82` | `first_registration_year_in_number` | `4` | `1` |
| **Kenya** (`KEN`) | `preparatory_transition` | Lower middle income ($2,110) | `20.7M` | `46` | `mixed_new_and_renewal` | `5` | `4` |
| **Nepal** (`NPL`) | `preparatory_transition` | Lower middle income ($1,430) | `8.5M` | `54` | `unavailable` | `2` | `1` |
| **Nigeria** (`NGA`) | `preparatory_transition` | Lower middle income ($2,590) | `94.6M` | `148` | `mixed_new_and_renewal` | `4` | `4` |
| **Pakistan** (`PAK`) | `preparatory_transition` | Lower middle income ($1,450) | `91.7M` | `133` | `unavailable` | `3` | `1` |
| **Senegal** (`SEN`) | `preparatory_transition` | Lower middle income ($1,840) | `7.0M` | `47` | `current_licence_only` | `3` | `1` |
| **Tanzania** (`TZA`) | `preparatory_transition` | Lower middle income ($1,220) | `28.5M` | `144` | `first_registration_year_in_number` | `3` | `1` |
| **Zambia** (`ZMB`) | `preparatory_transition` | Lower middle income ($1,270) | `8.7M` | `121` | `unavailable` | `3` | `5` |
| **Zimbabwe** (`ZWE`) | `preparatory_transition` | Lower middle income ($2,550) | `6.8M` | `177` | `first_registration_day` | `3` | `3` |

---

## 7. Actionable Capital Allocation & Policy Playbook

The five suggestions below are the authors' reading of the figures above. The Atlas measures when each step happened; it does not show what caused a delay or what a given investment would change.

1. **Shift marginal grant and guarantee capital post-WHO-PQ.** For vaccines, 79%–81% of the lag falls *after* `M2` (for medicines, 2%–12%), so pre-positioning country introduction grants, cold-chain readiness, and national procurement bridge financing acts on the longest part of the vaccine lag.
2. **Study the Lenacapavir parallel-access approach.** FDA/EMA review alongside WHO PQ and guidelines, early generic voluntary licensing, and early PEPFAR/Global Fund allocation accompanied national rollouts within 10 months of approval in several African markets (`5.5` mo in Zambia; `8.3` mo in Kenya).
3. **Fund Gavi `preparatory_transition` & `accelerated_transition` co-financing bridges.** `12` tracked countries (`AGO`, `BEN`, `CMR`, `KEN`, `KHM`, `NGA`, `NPL`, `PAK`, `SEN`, `TZA`, `ZMB`, `ZWE`, ~`306M` children ages 0–14) are in `preparatory_transition` alongside `3` in `accelerated_transition` (`BGD`, `CIV`, `GHA`, ~`74M` children ages 0–14). Multi-year volume guarantees and tiered pricing cushions (as demonstrated by `Pneumosil`, `Rotavac`, and `Typbar-TCV` market entry) prevent multi-year financing stalls during transition.
4. **Support registers that keep first-registration dates.** Registers that publish the date of first registration, as Brazil's ANVISA and South Africa's SAHPRA do, make registration timing measurable. The Atlas does not measure what reliance and joint-review routes (AMA, EAC, ZAZIBONA, WHO CRP) save: every `who_crp` date here is a latest-possible date.
5. **Mandate epistemic data standards in AI-assisted investment memos.** Investors using AI agents for diligence should require anti-hallucination MCP/Parquet interfaces that refuse to pool bounded/excluded dates, preserve precision intervals, and link every milestone to an immutable SHA-256 primary archive.

---

## 8. Epistemic Governance, Byte-Provenance Exemplars & Verification Audit

Access Lag Atlas `v1.3.1` is built to be **maintained autonomously by AI agents under a human-ratified constitution** (`METHODOLOGY.md`, `DECISIONS.jsonl`, `AGENTS.md`). Each release runs `python3 -m atlas check` (0 errors), a five-part verifier on changed rows (`quote_fidelity`, `renewal_trap`, `ceremony_rollout_trap`, `bound_honesty`, `median_regression`), 20 scripted queries against the MCP server (`benchmarks/agent_eval_20q.py`), two scripted pipeline drills and eight scripted consistency checks (`benchmarks/red_team_audit.py`). All of these are automated tests of the Atlas against its own rules. No reviewer outside the project has yet audited the data, and corrections are welcome through the evidence form.

### 8.1 Sample Byte-Provenance Audit Trail

| Target Milestone | Date (`precision`) | `m6_scope` / Caveats | Archived SHA-256 (Prefix) | Verbatim Quote Excerpt |
| :--- | :---: | :--- | :---: | :--- |
| `len_inj` / `ZMB` / `M6` | `2025-12-01` (`day`) | `national_programme` / `clean` | `f19ed7f20e116dc4…` | “'Zambia and Eswatini launched on World AIDS Day, Dec. 1, 2025.'…” |
| `len_inj` / `KEN` / `M6` | `2026-02-26` (`day`) | `national_programme` / `clean` | `50010e57d79b7a15…` | “Nairobi, Kenya - 26 February 2026 - Kenya has officially launched Lenacapavir, a groundbreaking long-acting injecta…” |
| `r21` / `GLOBAL` / `M1` | `2023-12-26` (`day`) | `upper_bound` | `0bbc04256d77a633…` | “CDSCO list of manufacturing licences of vaccines in Form 28D/28DA, 2023, S.No. 45: M/s. Serum Institute of India Lt…” |
| `prevenar13` / `MWI` / `M6` | `2011-11-12` (`day`) | `national_programme` / `clean` | `049eda0dc64c6045…` | “PCV13 introduction on 12 November 2011…” |

### 8.2 How to Cite Access Lag Atlas `v1.3.1`

- **Lancet / Nature:** Access Lag Atlas, version 1.3.1, built 2027-01-02 (2026; https://doi.org/10.5281/zenodo.25713537; accessed 2027-01-02). [Query: Launch Investment & Research Brief]
- **APA:** Akinloluwa, O., & Access Lag Atlas Contributors. (2026). Access Lag Atlas (Version 1.3.1, built 2027-01-02) [Data set]. Zenodo. https://doi.org/10.5281/zenodo.25713537 (Website: https://accesslagatlas.org; Repository: https://github.com/Akinloluwinc/access-lag-atlas; License: CC-BY-4.0). [Query: Launch Investment & Research Brief]
- **Investment Memo Footnote:** Source: Access Lag Atlas 1.3.1, built 2027-01-02 (CC-BY-4.0, https://doi.org/10.5281/zenodo.25713537) [Query: Launch Investment & Research Brief]. Clean medians exclude bounded/excluded milestones; intervals preserve source precision.

```bibtex
@dataset{access_lag_atlas_1_3_1,
  title     = {Access Lag Atlas},
  author    = {Akinloluwa, Olaoluwa and {Access Lag Atlas Contributors}},
  version   = {1.3.1},
  year      = {2026},
  publisher = {Zenodo},
  doi       = {10.5281/zenodo.25713537},
  url       = {https://accesslagatlas.org},
  note      = {Built 2027-01-02; Repository: https://github.com/Akinloluwinc/access-lag-atlas; License: CC-BY-4.0 [Query: Launch Investment & Research Brief]}
}
```
