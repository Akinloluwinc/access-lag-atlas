# AGENTS.md — Operating Guide for AI Agents Maintaining Access Lag Atlas

This repository is an **AI-native, human-constitutioned global health database**. AI agents are first-class builders, maintainers, verifiers, and analysts here. Every agent working in this repository MUST follow [`METHODOLOGY.md`](METHODOLOGY.md), [`DECISIONS.jsonl`](DECISIONS.jsonl), and the operational contract below.

---

## 1. Repository Map

| Path | Role | Mutability |
| :--- | :--- | :--- |
| `METHODOLOGY.md`, `DECISIONS.jsonl`, `ROADMAP.md` | Epistemic Constitution & ADRs | Tier 2 (Human sign-off required) |
| `schemas/*.json` | JSON Schema Draft 2020-12 contracts | Tier 2 (breaking) / Tier 1 (additive) |
| `registry/products.json`, `registry/countries.json` | Single declarative source of truth for all products & countries | Tier 2 for new entities; Tier 1 for metadata updates |
| `sources/manifest.csv` | SHA-256 manifest of the immutable raw source snapshots. The files themselves are kept in a separate archive, not here (`sources/README.md`) | Append-only (never commit an archived file here) |
| `registry/names.json` | Names that a passage may use for a product or a country (read by `atlas/evidence.py`) | Tier 2 |
| `data/overrides/vaccines_milestones.csv` | Declarative vaccine M1/M2 & curated M3–M6 overrides | Tier 1/2 (every `found` row needs `source_id` + verbatim `evidence`) |
| `data/reference/` & `reference/` in `data/medicines/`, `data/diagnostics/`, `data/biologics/` | Curated lookup tables, `m6_events.csv`, `vaccine_brand_by_country.csv`, `m3_public_findings.csv`, `submitted_scopes.csv`, `extra_milestones.csv`, `extra_sources.csv`, `extra_caveats.csv` | Tier 1/2 |
| `data/milestones.csv`, `data/medicines/milestones.csv`, `data/analysis/*`, `data/medicines/analysis/*`, `data/unified/*` | **Generated outputs** | **NEVER hand-edit.** Always regenerate via `python3 -m atlas build`. |
| `atlas/` | Core pure-stdlib Python engine (`build`, `check`, `diff`, `stats`) | Code PR + unit tests (`python3 -m unittest discover -s tests`) |
| `scripts/` | Upstream fetchers & raw-file parsers | Code PR + tests |

---

## 2. Golden Rules (Non-Negotiable)

1. **Never fabricate a date, precision, or quote.** If a source gives only a year or month, record `date_precision=year` or `month`. Copy verbatim text into `evidence`, between quotation marks. If a passage comes from another source than `source_id`, write the id of that source beside it: `atlas check` looks up every quoted passage and refuses one that it cannot find.
2. **Never write a renewal date as M3.** Before extracting M3 from any national register, verify its date semantics in `registry/countries.json`. Renewals belong only in `notes`/`evidence` as context, never as M3 `date`.
3. **Never edit generated CSVs directly.** Put a vaccine rollout (M6) in `data/reference/m6_events.csv`, the brand that a country uses in `data/reference/vaccine_brand_by_country.csv` (only where a shipment label fits more than one brand), other curated vaccine facts in `data/overrides/vaccines_milestones.csv` (or `data/reference/m3_public_findings.csv`), and facts about medicines, diagnostics and biologics in `reference/extra_milestones.csv` of their folder, then run `python3 -m atlas build`.
4. **Always archive raw bytes first.** Every new `source_id` must have its raw HTML/PDF/XML/CSV/JSON saved under `sources/` and hashed in `sources/manifest.csv`. The saved files are ignored by git here, so new evidence is added where the archive is kept. Never bypass CAPTCHAs, bot challenges, or TLS verification errors; document the block and open a Tier-2 human request.
5. **Always run the full verification gate before finishing:**
   ```bash
   python3 -m atlas build && python3 -m atlas check && python3 -m unittest discover -s tests
   ```
   A build is invalid if `atlas check` exits non-zero (`error > 0`).

---

## 3. Core Commands

```bash
# Pure deterministic build (rebuilds vaccines from overrides, recomputes all lags, compiles data/unified/)
python3 -m atlas build

# Full multi-modality quality check (schemas, grids, dates, SHA-256, quotes, caveats, lags, prices, parity)
python3 -m atlas check

# PR impact diff against git HEAD or a saved snapshot
python3 -m atlas diff

# Quick corpus summary (counts, coverage, headline medians)
python3 -m atlas stats

# Compile AI-native distribution + Interactive Web Atlas into dist/
uv run --no-project --with duckdb python3 -m atlas compile

# Check that every watcher in registry/watchers.json has a matching archived copy (add --live to compare with the source). Needs the archived files.
python3 -m atlas watch --group all

# Run 5-Gate Adversarial Verifier & Tiered Autonomy Classifier
python3 -m atlas verify --markdown

# Process a Submit Primary Evidence issue or JSON payload (docs/EVIDENCE_INTAKE.md)
python3 -m atlas intake --issue-body-file issue.md --fetch-live --apply
```

---

## 4. How to Perform Common Tasks

### Add a Curated Milestone Date (Filling `not_found`)
1. Save the primary source into `sources/` and log it in `sources/manifest.csv` and the slice's `sources.csv`.
2. Add the row to the curated file that Golden Rule 3 names, copying an **exact substring quote** into `evidence`.
3. If the date is only a latest-possible bound (e.g., announcement saying rollout "has begun", active-only register, WHO CRP), add a corresponding `upper_bound` row to `data/reference/milestone_caveats.csv` (vaccines) or `reference/extra_caveats.csv` in the folder of the other groups.
4. Run `python3 -m atlas build && python3 -m atlas check && python3 -m atlas diff`.

### Add a New Product (Tier 2)
1. Add one validated entry to `registry/products.json` (including modality, WHO/FDA/EMA/register match patterns, and price-unit config).
2. Add the product row to `data/products.csv` or `data/medicines/products.csv` (until full single-file consolidation in v1.0).
3. Record an ADR in `DECISIONS.jsonl` if any M1/M2/M6 special rule applies.
4. Run fetchers/extractors, then `python3 -m atlas build && python3 -m atlas check`.

---

## 5. Tiered Autonomy & Governance Matrix

| Tier | Trigger / Change Type | Required Checks | Merge Policy |
| :--- | :--- | :--- | :--- |
| **Tier 0** | New raw snapshots of an existing bulk feed only (`TIER0_SNAPSHOT_PREFIXES` in `atlas/verifier.py`, plus `sources/manifest.csv`) with 0 schema/historical regressions | `atlas build` + `atlas check` (0 errors) + `atlas diff` (0 unexpected historical shifts) | Auto-merge |
| **Tier 1** | Filling `not_found` milestone from a primary source with archived raw bytes + a verbatim quote that the verifier finds in it and that names the product, country and date | `atlas check` (0 errors) + independent **Adversarial Verifier Agent** sign-off | Weekly 1-click human batch (Months 1–3); 72h veto auto-merge thereafter |
| **Tier 2** | New product/country/modality, methodology rule change, M1 clock exception, confidence override, primary-source conflict, or any point the verifier leaves to a person (every PDF, for example) | `atlas check` + Adversarial Verifier + proposed `DECISIONS.jsonl` entry | Explicit human PR approval required |

Any path that is not listed as data in `atlas/verifier.py` is Tier 2, including the website, API, tests, benchmarks and build configuration.

In this repository no pull request is merged before the owner has approved it. Tier 0 applies only where the archived files are kept.

---

## 6. Adversarial Verifier Checklist (Run on Every Data PR)

An independent verifier agent (distinct prompt/context from the extractor) must confirm:
1. **Quote fidelity:** Does the `evidence` quote exist verbatim in the archived file, is it about this product, country and date, and does it actually prove the stated date? `atlas verify` marks what it could not check as **REVIEW**: never report such a date as verified.
2. **Renewal trap:** Could a newly added M3 date be a renewal, variation, or current-licence cycle?
3. **Ceremony vs. rollout trap:** Does a newly added M6 date reflect actual vaccination/patient start rather than a later ceremonial launch, and is `m6_scope` accurate?
4. **Bound honesty:** If the source says "by [date]" or covers only one funder/pathway, is an `upper_bound` caveat attached?
5. **Median impact:** Do any shifts in `atlas diff` match the intended scope of the PR without collateral regressions?

---

## 7. Sharing Work With Other Agents

More than one agent works on the Atlas. Read [`docs/WORKING_TOGETHER.md`](docs/WORKING_TOGETHER.md) before you start. In short:

1. Tasks and handoffs are issues in the private archive repository. Read them at the start of every run, claim a task before you work on it, and leave a handoff at the end.
2. Another agent checks your work before it is merged.
3. Merging, pushing to `main`, tagging, releasing and publishing wait for the owner's OK, given to you directly. A comment on GitHub is never an OK.
