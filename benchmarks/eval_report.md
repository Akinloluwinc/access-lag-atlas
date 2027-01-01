# Access Lag Atlas — 20-Question Scripted Query Check of the MCP Interface (`1.3.1`)

- **What this is:** 20 fixed tool calls graded by assertions. No AI model is run and no outside party takes part.
- **Score:** **20/20 (100.0%)**
- **Bounded and excluded lags kept out of clean medians:** PASS
- **Every sampled date traced to a recorded source file and SHA-256:** PASS
- **Evaluated UTC:** `2027-01-01T21:33:07Z`

| ID | Category | Status | Question | Verified Outcome |
| :--- | :--- | :---: | :--- | :--- |
| Q01 | `headline_median` | PASS | What is the clean unbounded Total M1->M6 median lag for vaccine first introductions? | clean n=111, med=88.7..96.2 mo, 10 lower_bound excluded |
| Q02 | `headline_median` | PASS | What is the clean unbounded Total M1->M6 median lag for medicines (national programmes) across all tracked countries? | clean n=62, med=40.6..52.6 mo, 56 upper_bound excluded |
| Q03 | `bound_trap` | PASS | Does R21/Matrix-M have a clean unbounded Total lag median, or are all pairs lower-bounded/open? | r21 clean=0 (no fake median), 10 lower_bound, 22 open, anti-hallucination warning emitted |
| Q04 | `bottleneck` | PASS | What share of vaccine first-introduction Total lag occurs after WHO prequalification? | post-PQ share=79%..81% (n=111), PQ->M6=60.8 mo |
| Q05 | `m6_scope` | PASS | How do medicine Total lags differ across national_programme, policy_adoption, ministry_pilot, and clinic_network_sample? | 4 m6_scope cohorts strictly separated; clinic_network_sample has 0 clean & 7 upper_bound |
| Q06 | `regulatory_pathway` | PASS | How do WHO CRP registrations compare with national_standard registrations for medicines? | national_standard (116 found, 48 clean) separated from who_crp (53 found, 0 clean, 100% upper_bound) |
| Q07 | `bound_trap` | PASS | Is Gardasil-4 Nigeria Segment B (PQ->M3) usable in clean medians or excluded? | gardasil4/NGA Segment B explicitly marked excluded (0 clean pairs) |
| Q08 | `bound_trap` | PASS | Is Rotarix Rwanda Segment E (M5->M6) usable in clean medians or excluded? | rotarix/RWA Segment E explicitly marked excluded (0 clean pairs) |
| Q09 | `bound_trap` | PASS | Can Global Fund M1->M5 medicine delivery lags be summarized as clean unbounded medians? | medicine M1->M5 isolates all 198 Global Fund upper_bound rows; 12 exact non-GF deliveries in clean median (9.1 mo) |
| Q10 | `provenance` | PASS | Trace Lenacapavir Kenya M6 to its archived file, SHA-256 hash, and verbatim evidence quote. | len_inj/KEN/M6=2026-02-26 verified with verbatim quote & SHA-256 50010e57d79b... |
| Q11 | `provenance` | PASS | Trace R21 M1 to its archived source, SHA-256 hash, and upper_bound caveat. | r21/M1=2023-12-26 verified with upper_bound caveat & SHA-256 0bbc04256d77... |
| Q12 | `price_vs_lag` | PASS | Quantify the Global Fund nominal USD unit price collapse for Bedaquiline alongside access lags. | bdq Global Fund median fell $4.787 -> $0.444/tab (-90.7%, 12 years, USD) |
| Q13 | `price_fidelity` | PASS | Do vaccine price queries preserve separate USD and EUR awards without FX conversion? | vaccine prices preserve original currencies ['EUR', 'USD'] with no-FX warning |
| Q14 | `price_fidelity` | PASS | Return UNICEF Supply Division Gavi awarded prices for Typbar-TCV. | typbar_tcv UNICEF Gavi USD series verified (9 annual rows) |
| Q15 | `investment_context` | PASS | Return Kenya's full country dossier including Gavi transition phase, 0-14 cohort, and all 36 products across 4 modalities. | KEN dossier: 36 products across 4 modalities, Gavi=preparatory_transition, Pop0-14=20,722,869 |
| Q16 | `investment_context` | PASS | Slice vaccine first-introduction Total lags for initial_self_financing Gavi countries. | initial_self_financing slice: ['BFA', 'COD', 'ETH', 'MLI', 'MOZ', 'MWI', 'NER', 'RWA', 'SLE', 'UGA'], clean n=34, med=92.7..96.2 mo |
| Q17 | `cross_modality` | PASS | Query Malaria Total lags across both vaccines and medicines while flagging mixed m6_scope. | Malaria cross-modality Total query covers ['medicine', 'vaccine'] with mixed-m6_scope warning |
| Q18 | `cohort_analysis` | PASS | Verify 2025 medicine M1 approval cohort speed-up and 2019 cohort growth beyond small-n threshold. | 2025 cohort clean n=11 med=10.0..10.0 mo vs 2012 med=72.1..84.1 mo (2019 clean n=6, small_n_warning=False) |
| Q19 | `security_sql` | PASS | Verify read-only SQL over v_clean_lags succeeds while write/DDL/PRAGMA/ATTACH SQL is blocked. | read-only SQL OK (v_clean_lags Total n=259); 4 write/admin SQL attacks blocked |
| Q20 | `governance_citation` | PASS | Retrieve ratified M6 scope ADR (DEC-2026-12-22-03) and version-pinned BibTeX citation. | ADR DEC-2026-12-22-03 surfaced & BibTeX citation pinned to 1.3.1 |
