# Access Lag Atlas — Methodology & Epistemic Constitution

**Version:** `1.3.1` (ratified 2026-12-23; headline counting rules ratified 2026-12-25; rules for vaccine roles, first use, Mexican registration numbers, biologic/diagnostic `m6_scope` separation, Xpert MTB/RIF April 2009 CE-IVD M1, registers that list only licences in force, the 10-patient threshold for TB medicines, registrations before the clock start, and rollout years from secondary sources ratified 2026-12-28; `DEC-2026-12-23-01`, `DEC-2026-12-25-01`, `DEC-2026-12-28-02`, `DEC-2026-12-28-03`, `DEC-2026-12-28-04`, `DEC-2026-12-28-05`, `DEC-2026-12-28-06`, `DEC-2026-12-28-07`, `DEC-2026-12-28-08`, `DEC-2026-12-28-09`, `DEC-2026-12-28-10`)  
**Scope:** Canonical rules governing milestone dating, precision intervals, caveat/bound algebra, pricing, quality checks, and citation across all modalities in the Access Lag Atlas.  
**Normative Ledger:** Every rule exception or policy decision is logged as an append-only JSON record in [`DECISIONS.jsonl`](DECISIONS.jsonl).

---

## 1. Core Epistemic Axioms

1. **Public, Verifiable Sources Only:** Every recorded date, price, or absence claim rests on a publicly retrievable source registered in `sources.csv` and archived unmodified, with its SHA-256 digest in `sources/manifest.csv`. The archived files are not in this repository (see [`sources/README.md`](sources/README.md)).
2. **Never Type Lags by Hand:** Only raw milestone dates (M1–M6) and prices are curated or extracted. Every lag, summary median, share, and price comparison is deterministically computed by code (`python3 -m atlas build`).
3. **Never Fabricate Precision:** Dates keep their exact source precision: `day` (`YYYY-MM-DD`), `month` (`YYYY-MM`), or `year` (`YYYY`). A month spans its first to last calendar day; a year spans 1 January to 31 December. Every lag is therefore an interval `[lag_low_months, lag_high_months]`, where `1 month = 365.25 / 12 = 30.4375 days`.
4. **Never Smooth Over Bounds:** A date that is accurate as printed but only establishes the *latest possible* time an event happened (e.g., a WHO Collaborative Registration date, a current-licence register starting in 2021, a Global Fund order when PEPFAR may have delivered earlier, or an announcement date saying delivery "has arrived") is kept intact in `milestones.csv` and formally flagged in `caveats.csv` (`upper_bound`).
5. **Absence of Evidence ≠ Evidence of Absence:** `not_found` means public records were searched and no qualifying date was found; `not_applicable` means the milestone does not apply (e.g., M4 when doses were donated, or M6 when a country introduced a competing vaccine brand). Every `not_found` row must explain what was searched in `notes`.
6. **Out-of-Order Milestones Are System Findings, Not Errors:** Negative lags (e.g., country rollout before WHO prequalification for Mosquirix or R21, or delivery under waiver before national registration) are preserved verbatim and flagged `negative` in `lags.csv` and `review` in QC, never suppressed.
7. **Pure-Function Reproducibility:** Generated tables (`data/milestones.csv`, `data/medicines/milestones.csv`, `data/unified/*`, `*/analysis/*`) are never edited directly. Manual/agent-curated facts live strictly in declarative override files (`data/overrides/`, `data/reference/`, `data/medicines/reference/`) with mandatory verbatim `evidence`.

---

## 2. Entity Model & Multi-Modality Rules

The unified Atlas tracks health products across modalities with explicit `modality` and `entity_granularity`:

| Modality | Entity Granularity | Definition of a Product | Milestone Rule |
| :--- | :--- | :--- | :--- |
| `vaccine` | `brand_presentation` | One specific vaccine brand across its WHO-prequalified presentations (e.g., `prevenar13`, `rotavac`, `r21`). | Tracks brand-level approval, PQ, registration, procurement, and introduction/switch. |
| `medicine` | `inn_formulation` | One medicine in a defined active-ingredient, strength, and dosage-form specification from **any** manufacturer (e.g., `dtg50`, `tld`, `bdq`). | Each milestone is the earliest date **any** qualifying version reached it. |
| `diagnostic` | `brand_presentation` | One specific in vitro diagnostic assay/kit specification (e.g., `xpert_mtb_rif`, `xpert_mtb_ultra`, `xpert_mtb_xdr`, `oraquick_hiv_st`). | Activated by `DEC-2026-12-23-01`. M1 is WHO endorsement/recommendation for Xpert tests, US FDA approval for OraQuick, or WHO PQ for the Bioline HIV/Syphilis Duo; tracks WHO PQ IVD (`M2`), national IVD registration (`M3`), Global Fund PQR order/delivery (`M4`/`M5`), and operational laboratory rollout (`M6`). The Xpert MTB/RIF `M1` is its European CE-IVD marking of April 2009 (`DEC-2026-12-28-06`); timed from WHO's endorsement in December 2010, each of its lags would be 20 months shorter, and the two figures are quoted together (`DEC-2026-12-28-10`). |
| `biologic` | `inn_formulation` | One single-agent biotherapeutic / biosimilar molecule (e.g., `trastuzumab`, `rituximab`, `insulin_glargine`, `tocilizumab`), strictly excluding antibody-drug conjugates (ADCs) and fixed-ratio multi-agent combinations. | Activated by `DEC-2026-12-23-01`. M1 is first FDA or EMA approval; tracks WHO PQ Biotherapeutic listing (`M2`) and earliest verified first national registration (`M3`; `M4`/`M5` are `not_applicable` where no global pooled donor feed exists). Few rollout dates (`M6`) are recorded and no national-programme one is clean (`DEC-2026-12-28-10`), so the headline is `M1 → M3`. |

---

## 3. Milestone Definitions (M1–M6)

| Code | Scope | Meaning (Vaccines) | Meaning (Medicines, Diagnostics & Biologics) |
| :--- | :--- | :--- | :--- |
| **M1** | Global (`iso3=""`) | First stringent regulatory approval (FDA/EMA/FAMHP). Where no stringent approval existed at introduction (`authority_of_record`, e.g., MenAfriVac, R21, Pneumosil, Rotavac, Typbar-TCV), earliest approval by the WHO NRA of record (CDSCO India). For EMA Article 58 (`ema_opinion_non_eu`, e.g., Mosquirix), CHMP positive scientific opinion. | **Medicines & Biologics:** Earliest of US FDA approval, US FDA tentative approval, and EMA marketing authorisation (or EMA Article 58 positive opinion, e.g., Pyramax); WHO PQ where no stringent approval existed at adoption (`as_inj`; `DEC-2026-12-12-02`) or none is for the use that the Atlas follows (`lzd`, for TB; `DEC-2027-01-01-02`); Swissmedic's approval for global health products where it came first (`carbetocin`; `DEC-2026-12-31-01`); HIV-prevention approval for dual-indication PrEP injectables (`cab_la`, `len_inj`; `DEC-2026-12-12-03`). **Diagnostics:** Earliest stringent approval (US FDA PMA, e.g., `oraquick_hiv_st`) or WHO global policy endorsement / global launch when adopted prior to stringent filing (`xpert_mtb_rif`, `xpert_mtb_ultra`, `xpert_mtb_xdr`; `DEC-2026-12-23-01`), or WHO PQ with an `upper_bound` caveat where neither was found (`bioline_hiv_syphilis_duo`; `DEC-2026-12-31-01`). |
| **M2** | Global (`iso3=""`) | Earliest WHO prequalification effective date across all listed presentations of the brand. | **Medicines:** Earlier of first WHO prequalification and first US FDA tentative approval (`DEC-2026-12-12-01`). **Diagnostics:** Earliest WHO Prequalification of In Vitro Diagnostics year (`not_applicable` for `xpert_mtb_rif`, adopted via December 2010 WHO endorsement). **Biologics:** Earliest WHO PQ Biotherapeutic listing date (`DEC-2026-12-23-01`). |
| **M3** | Country | First national regulatory registration (or special/emergency authorisation for use, e.g., Ghana MVIP) by the country's NRA. **Renewal dates are never written as M3.** | First national registration of any qualifying version in the national medicine/IVD register (including Brazil ANVISA `DADOS_ABERTOS_MEDICAMENTOS.csv` and `TA_PRODUTO_SAUDE_SITE.csv`, South Africa SAHPRA, Botswana BOMRA, Cameroon DPML, etc.) or WHO Collaborative Registration Procedure (CRP) list. **Renewal dates are never written as M3.** |
| **M4** | Country | Gavi funding decision paying for the first doses (demonstration, pilot, campaign, or national programme; `DEC-2026-12-11-01`). `not_applicable` when first doses were manufacturer-donated. Allocation year from UNICEF shipment PDFs is recorded with an `upper_bound` caveat (`DEC-2026-12-12-04`). | **Medicines & Diagnostics:** Earliest purchase order date financed by the Global Fund in the PQR file (always `upper_bound` because PEPFAR, Unitaid, government, or catalytic funders may have ordered earlier). **Biologics:** `not_applicable` (not covered by Global Fund/Gavi pooled feeds). |
| **M5** | Country | First doses of any kind arriving in country (demonstration, pilot, campaign, or national programme; research/clinical trial supplies excluded; `DEC-2026-12-11-01`). UNICEF's shipment reports list no deliveries between 11 September and 31 December 2025, so a first delivery that they show after that carries an `upper_bound` caveat (`DEC-2027-01-01-01`). | **Medicines & Diagnostics:** Earliest delivery arriving in country (Global Fund PQR actual delivery date, or documented earlier CHAI/Unitaid/PEPFAR/national arrival). Global Fund dates and "has arrived" announcements carry `upper_bound`. **Biologics:** `not_applicable`. |
| **M6** | Country | Programme introduction (national introduction, switch, or addition alongside an existing brand). Earlier demos/pilots stay in Segment E unless the WHO-recorded programme began via pilot (e.g., MVIP). | **Medicines:** First use in the national programme, including ministry-run pilots (`DEC-2026-12-19-01`), the first year a national TB programme told WHO that at least 10 patients had been started on the medicine (`DEC-2026-12-28-08`; for `lzd`, on the BPaLM regimen that contains it, with an `upper_bound` caveat), or WHO WMR policy adoption years. **Diagnostics:** First operational public-programme rollout (e.g., first year with $\ge 1$ operational GeneXpert laboratory site reported to WHO Global TB Laboratories `lab_xpert`). **Biologics:** Curated public-sector national formulary/programme introduction where archived. |

### 3.1 Explicit `m6_scope` Controlled Vocabulary (`DEC-2026-12-22-03`)

To enable rigorous cross-modality comparisons without conflating different types of first use, every `found` M6 row in the unified Atlas carries an explicit `m6_scope`:

- `national_programme`: Routine national rollout, national switch, national addition, or the first year with at least 10 patients started on a TB medicine in the national programme (`DEC-2026-12-28-08`).
- `ministry_pilot`: Sub-national pilot or early-adopter implementation run with the Ministry of Health / national programme (e.g., MVIP Mosquirix in Ghana, CAB-LA in Rwanda/Mozambique, single-tablet DTG early-adopter sites in Nigeria/Uganda, Kaya HD Pyras pilot in Burkina Faso, 13-site pDTG in Zimbabwe), and TB medicine starts that never reach 10 patients in a year, or for which WHO's file gives no number (`DEC-2026-12-28-08`).
- `policy_adoption`: Official national treatment guideline/policy adoption year (e.g., WHO World Malaria Report severe-malaria or uncomplicated-malaria policy tables), where clinic/hospital deployment may follow later.
- `clinic_network_sample`: Earliest documented patient use in a multi-clinic research cohort (e.g., IeDEA HIV clinics), recorded at `low` confidence with an `upper_bound` caveat.

### 3.2 National Register Forensic Classification & `regulatory_pathway`

Before extracting M3 from any national register, the register must pass a documented forensic test recorded in `registry/countries.json`:
- **Number-year agreement** (e.g., ZWE, TZA, KEN): compare date field year against registration-number year.
- **Cross-edition stability** (e.g., UGA): compare registration dates across two dated editions.
- **Serial-vs-date rank correlation** (e.g., NGA 6-digit numbers `r=0.89`, RWA `r=0.98`): high rank correlation confirms first-issue dates; near-zero correlation (`r=0.14` on NGA 4-digit numbers) exposes renewals.
- **Truncated / active-only registers** (RWA starts 2021; KEN starts 2022; ETH starts late 2021; NGA active only): any date for a product approved globally before the register's start date receives an `upper_bound` caveat unless the product was first approved globally after the register floor (e.g., `len_inj` in KEN and ETH).
- **Registers that list only licences in force** (UGA, ZWE, TZA; `DEC-2026-12-28-07`): these registers show a first-registration date for each entry, but an entry disappears when its licence lapses (22% of the registration numbers in Uganda's February 2022 edition are gone from the April 2024 edition; every entry in Zimbabwe's and Tanzania's registers on 10 December 2026 is a current licence). An earlier registration of the same product can therefore be missing, so every `M3` read from them carries an `upper_bound` caveat in every modality. `scripts/check_in_force_registers.py` recomputes the counts.
- **Editions that disagree** (`DEC-2026-12-28-07`): where two editions of a register give different years for the same registration number (Rotarix in Uganda: 2009 and 2013), the date carries an `exclude` caveat until the regulator's records settle it.
- **Official lists of original brands** (MEX): the yearly COFEPRIS lists start in 2001. For a biologic first approved elsewhere before 2001, COFEPRIS's list of reference biotech medicines gives the registration number of the original brand. The year in that number is the year of first registration (`DEC-2026-12-28-03`), so the date needs no `upper_bound` caveat.

Every `found` M3 row is tagged with `regulatory_pathway`:
- `national_standard`: Routine marketing authorisation recorded in the national register or NRA announcement.
- `who_crp`: Registration granted via WHO Collaborative Registration Procedure (always `upper_bound` unless the national register confirms no earlier registration).
- `special_or_emergency_auth`: Conditional, pilot, or emergency authorisation (e.g., Ghana Mosquirix MVIP May 2018; Ghana R21 conditional approval March 2023).
- `regional_joint_review`: Registration via AMA, EAC, ZAZIBONA, or ECOWAS joint assessment (used as regional tracks expand).
- `secondary_unverified`: Secondary literature claim without primary NRA record (marked `low` confidence and `exclude` caveat until confirmed).

---

## 4. Lag Computation & Bound Algebra

### 4.1 Interval Arithmetic

For milestone $A$ with interval $[a_0, a_1]$ and milestone $B$ with interval $[b_0, b_1]$:

$$\text{lag\_low\_months} = \text{round}\left(\frac{(b_0 - a_1).\text{days}}{30.4375}, 1\right), \quad \text{lag\_high\_months} = \text{round}\left(\frac{(b_1 - a_0).\text{days}}{30.4375}, 1\right)$$

- If `lag_high_months < 0`: flag `negative`.
- Else if `lag_low_months < 0`: flag `order_uncertain`.
- For vaccine pairs with role `not_introduced` where $B = \text{M6}$ and $A$ is `found`: status is `open`, with `lag_low_months` measured from $a_1$ to 31 December of the latest WHO introduction reporting year (`lag_high_months` empty).
- For vaccine pairs with role `other_brand` (the country uses another brand, which a curated event, `data/reference/vaccine_brand_by_country.csv` or a UNICEF Gavi shipment report names): status is `excluded_other_brand`. Where a shipment label fits more than one brand (UNICEF's `TCV-5` is Typbar-TCV or TYPHIBEV), a source that names the country's brand decides which brand the deliveries count for (`DEC-2027-01-01-01`). Without such a source the brand is marked as probable, at medium confidence.
- For vaccine pairs with role `brand_unknown` (the country introduced the vaccine type, but the Atlas has no record of any brand there): M6 is `not_found`, and lags to M6 are missing. A brand that is missing from the shipment reports proves nothing about a country that buys its vaccines without Gavi (`DEC-2026-12-28-02`).
- For vaccine pairs with role `not_needed` (listed in `data/reference/vaccine_not_needed.csv`, for example a malaria vaccine in a country that WHO has certified malaria-free): M6 is `not_applicable`, and the country does not count as waiting (`DEC-2026-12-28-02`).

### 4.2 Segments Computed

| Segment | From → To | Core / Supplementary | Applies To | Interpretation |
| :--- | :--- | :--- | :--- | :--- |
| `A` | M1 → M2 | Core | All | First approval to WHO prequalification (or FDA tentative approval for medicines). |
| `B` | M2 → M3 | Core | All | WHO PQ to national registration. |
| `C` | M2 → M4 | Core | All | WHO PQ to funding decision / first Global Fund order (parallel to B; never added to B). |
| `D` | M4 → M5 | Core | All | Funding decision / order to first delivery in country. |
| `E` | M5 → M6 | Core | All | First delivery to programme rollout / first use. |
| `Total` | M1 → M6 | Core | All | Headline total access lag. |
| `PQ_to_rollout` | M2 → M6 | Supplementary | Vaccines | Post-PQ lag (usable when M1 is bounded, e.g., R21). |
| `reg_to_rollout` | M3 → M6 | Supplementary | Vaccines | Post-registration lag. |
| `to_first_doses` | M1 → M5 | Supplementary | Vaccines | Approval to first doses of any kind. |
| `PQ_to_first_doses` | M2 → M5 | Supplementary | Vaccines | Segments C+D combined without requiring unpublicised M4 date. |
| `approval_to_registration` | M1 → M3 | Headline | Medicines, Diagnostics, Biologics | Approval to national registration (does not pass through M2; `DEC-2026-12-12-01`, `DEC-2026-12-23-01`). |
| `approval_to_delivery` | M1 → M5 | Headline | Medicines, Diagnostics, Biologics | Approval to first delivery. |
| `registration_to_delivery` | M3 → M5 | Headline | Medicines, Diagnostics, Biologics | National registration to first delivery. |

### 4.3 Bound Propagation Rules

When computing a segment from milestone $A$ to milestone $B$:
1. If either $A$ or $B$ carries an `exclude` caveat applying to this segment → `bound = "excluded"`.
2. Else if **both** $A$ and $B$ carry `upper_bound` → `bound = "unknown_bound"`.
3. Else if **$B$** carries `upper_bound` → `bound = "upper_bound"` (true lag is **at most** this value).
4. Else if **$A$** carries `upper_bound` → `bound = "lower_bound"` (true lag is **at least** this value).
5. Else → `bound = ""` (clean, unbounded lag).

### 4.4 Rules for Quoting Summary Statistics (Anti-Hallucination Rule)

- **Headline medians use ONLY clean (`bound == ""`) computed lags.** Bounded and excluded lags are always counted alongside the median (`bounded_or_excluded` or stratified by bound type), never pooled silently into an unbounded median.
- **One rollout scope per headline** (`DEC-2026-12-25-01`). The medicines headline uses `m6_scope=national_programme` only; other scopes are reported separately.
- **Waiting countries are counted** (`DEC-2026-12-25-01`). The vaccine median covers completed first introductions only, so it is quoted with the number of open waits and a Kaplan-Meier median that includes them (`figure = total_M1_to_M6_counting_waiting` in `findings.csv`). The unit is one country and one vaccine type. An open wait is censored at its longest open lag, and an introduction with a `lower_bound` lag is censored at that bound. The estimate assumes every listed country intends to introduce the vaccine; it is given with and without meningococcal A, whose vaccine was made for the African meningitis belt.
- **No clean pair, no median.** Where every lag is bounded, as for biologic national-programme rollouts (`DEC-2026-12-28-10`) and R21/Matrix-M, no median is quoted and the group is not compared with others.
- **A registration before the clock start is set aside** (`DEC-2026-12-28-09`). Where a country registered a product before the approval that starts its clock (Rotarix in Mexico and Brazil), its `Total` lag is `excluded` from the clean median; the clock itself is not moved.
- **A rollout year from a coverage start, a regimen change or a study period is a latest-possible date** (`DEC-2026-12-28-10`) and carries `upper_bound`.
- Every group median reports both `median_low_months` (median of low endpoints) and `median_high_months` (median of high endpoints).
- Downstream AI agents and researchers quoting the Atlas MUST report the interval (when `low != high`), the `bound` status (when non-empty), the `m6_scope` (when comparing across modalities), and the dataset version.

---

## 5. Price Layer Rules (`DEC-2026-12-22-02`)

1. **Medicines & Diagnostics (Global Fund PQR):**
   - `unit_price_usd = pack_price_usd / units_per_pack` (nominal USD of the delivery year per tablet/vial/sachet for medicines and per cartridge/test kit for diagnostics; freight status preserved).
   - Transactions delivered before `min(M1, M2)` are flagged `before_first_approval` and excluded from stats. Linezolid counts from its first approval for any use (18 April 2000), because it was bought for TB treatment before its clock starts (`DEC-2026-12-31-01`).
   - **Outlier rule:** Within each `(product_id, presentation, delivery_year)` worldwide group of size $\ge 5$, any transaction priced $> 4\times$ or $< 0.25\times$ the worldwide median is flagged `far_from_typical`, preserved in `transactions.csv`, and excluded from all medians/means/mins/maxes. Nothing is silently edited.
   - Prices are grouped by **delivery year** to align with M5.
   - **Cost per person** uses standard adult fixed doses in `data/medicines/reference/price_units.csv` (blank for weight-based pediatric/malaria doses).
2. **Vaccines (UNICEF Supply Division):**
   - Published Gavi-segment FCA price per dose in original published currency (`USD` or `EUR`; no FX conversion).
   - Forecast years (`year > file_last_updated[:4]`) are extracted and flagged, never used in analysis.
   - Historical editions fill **only** years no longer printed in the current file.
   - Hand-curated prices from UNICEF market notes (`vaccine_price_extra.csv`) must pass exact quote verification against the archived PDF on every build.
   - Where M4 is `not_applicable` (manufacturer donation), no first-dose price is assigned.

---

## 6. Mandatory Quality-Control Gate (`python3 -m atlas check`)

No release or pull request may merge with any `error` severity finding from `atlas check`. Checks enforced across all 4 modalities (`vaccine`, `medicine`, `diagnostic`, `biologic`) and the unified build:
1. **Schema validation** against `schemas/*.json` for registries, decisions, and unified tables.
2. **Grid completeness** (exact expected global M1–M2 and country M3–M6 rows; no duplicates or orphans).
3. **Field validity** (controlled vocabularies, ISO date regex matching precision, valid non-future calendar dates, non-empty `evidence` on every `found` row, `m6_scope` on every `found` M6).
4. **Source & SHA-256 archive integrity** (every `source_id` resolves; every named `archived_copy` exists on disk or is listed in `sources/manifest.csv`; SHA-256 verifies against the file where it is on disk; missing archives on `found` rows surface as `review`).
5. **Programmatic quote verification** of every passage that the evidence of a record puts between quotation marks: it must stand word for word in an archived source that the record names, where the archived file is on disk.
6. **Caveat & role integrity** (every caveat targets a `found` milestone; vaccine M6 roles match `m6_events.csv`).
7. **Chronological order audit** (flags inverted milestone pairs as `review` for transparency).
8. **Independent lag recomputation** across 100% of vaccine, medicine, diagnostic, biologic, and unified lag rows.
9. **Price sanity checks** (positive values, `low <= high`, donation exclusions, M5 delivery alignment).
10. **Pure-build reproducibility** (in-memory vaccine rebuild from `data/extracted/*` + `data/overrides/vaccines_milestones.csv` matches `data/milestones.csv` 100%).

---

## 7. Citation & Versioning Standard

- **License:** Data under **CC-BY-4.0**; code under **MIT** (`DEC-2026-12-22-01`).
- **Semantic Versioning:** `MAJOR.MINOR.PATCH` — `PATCH` for Tier-0/Tier-1 data additions and typo fixes; `MINOR` for new products/countries/modalities; `MAJOR` for breaking schema or methodology changes.
- **Required Citation Elements:** Dataset version, release date, Zenodo DOI ([`10.5281/zenodo.25713537`](https://doi.org/10.5281/zenodo.25713537) for all versions), exact product/country/segment queried, and whether bounded/pilot rows were included.
