# Access Lag Atlas: AI-First, Agent-Scaled Roadmap

> **Strategic Thesis:** Over ten days, `Lag-Atlas` already established something rare in global health data: **byte-level provenance, interval-based lag math, formal bound propagation, and zero hand-typed lags** across 22 products, 13 African countries, 202 pairs, 852 milestones, and 279 SHA-256-hashed raw source files. This roadmap turns that epistemic rigor into an **AI-native, citable global database in 6 weeks**—designed from day one so AI agents perform 95% of future ingestion, verification, and expansion, while humans govern methodology and edge cases in 1–2 hours/week.

---

## 1. Design Principles (What Makes This Citable & Agent-Safe)

1. **Pure-Function Builds (Zero Manual Edits to Generated Tables):** Generated tables (`milestones`, `lags`, `prices`, `findings`, `data/unified/*`) are never hand-edited. Every manual or agent-curated fact lives in a small, auditable override file (`data/overrides/` or `data/medicines/reference/`) with a mandatory `source_id`, archived raw file, and verbatim evidence quote checked programmatically on every build.
2. **Anti-Hallucination Epistemic Payloads:** Every machine-readable response (DuckDB views, REST API, MCP server) returns not just a number, but a structured epistemic envelope: `lag_low_months`, `lag_high_months`, `bound`, `confidence`, `m6_scope`, `caveats[]`, `source_sha256`, `verbatim_evidence`, and a pinned version citation.
3. **Separation of Parsing from Judgment:** Deterministic Python handles bulk feeds, interval math, and QC invariants; AI agents handle upstream watching, unstructured extraction, new regulator onboarding, and adversarial peer review against `METHODOLOGY.md`.
4. **Human at the Constitution, Agents on the Treadmill:** Humans write and amend `METHODOLOGY.md` and `DECISIONS.jsonl` and approve rare Tier-2 calls; agents run scheduled refresh, extraction, verification, and release pipelines.

---

## 2. 6-Week Launch Sprint to Ready-to-Use Atlas v1.0

*(Fast-track cutline: Weeks 1–4 ship **v0.9 Public Beta** with unified database + MCP server + interactive web explorer; Weeks 5–6 add the autonomous agent operating system, external audit, and Zenodo v1.0 launch.)*

### Week 1: Unify the Core Schema, Pure-Build Engine & Epistemic Constitution
- **Unified Multi-Modality Schema (`schemas/*.json`):** Canonical schema covering `products`, `countries`, `milestones`, `caveats`, `sources`, `lags`, `prices_annual`, `lag_prices`, `findings`, and `decisions`, adding `modality`, `entity_granularity`, `m6_scope`, and `regulatory_pathway`.
- **Pure-Build Migration for Vaccines (`data/overrides/vaccines_milestones.csv`):** Replace hybrid hand-edited `data/milestones.csv` with a deterministic build from `data/extracted/*` + declarative overrides, reproducing 100% of current vaccine rows and lags.
- **Declarative Product & Country Registries (`registry/products.json`, `registry/countries.json`):** Replace hard-coded Python dictionaries across 5 scripts so onboarding a product or country edits declarative config rather than monoliths.
- **Unified CLI & Full QC Gate (`python3 -m atlas build|check|diff`):** Generalize `check_pilot.py` to cover both vaccines and medicines plus the unified compiled layer (`data/unified/`), including schema validation, SHA-256 manifest checks, quote verification, price sanity checks, and independent lag recomputation.
- **Epistemic Constitution:** `METHODOLOGY.md`, `DECISIONS.jsonl`, and `AGENTS.md`.
- **Exit Gate:** `python3 -m atlas build && python3 -m atlas check` passes with **0 errors** and 0.0-month / $0.00 numerical drift from baseline outputs.

### Week 2: Close High-Value v1.0 Data Gaps & Lock the Citation-Grade Corpus
- Complete hand-researched M6 dates for the 5 medicines in Kenya, Ethiopia, and Senegal, and integrate all 13 countries across vaccines and medicines (22 products × 13 countries = 286 pairs).
- Fetch UNICEF's Typhoid price file (Typbar-TCV) and close/document the ~10 remaining unarchived web sources.
- Populate `regulatory_pathway` on M3 (`national_standard`, `who_crp`, `special_or_emergency_auth`, `regional_joint_review`, `unknown`) and add a strictly separated `context_country_disease.csv` (Gavi eligibility, World Bank income, target cohort).
- **Exit Gate:** v1.0 corpus frozen at 286 pairs, >95% archived byte provenance on `found` dates, 0 QC errors.

### Week 3: AI-Native Query & Distribution Layer (DuckDB, Parquet, API, MCP Server)
- Compile `dist/`: `atlas.duckdb`, `atlas.sqlite`, partitioned `parquet/`, `datapackage.json` (Frictionless), and `croissant.json` (Schema.org/ML Croissant).
- Ship the **Access Lag Atlas MCP Server** (Streamable HTTP on Cloudflare Workers/Netlify + local `uvx`/`stdio`) with anti-hallucination tools: `get_methodology`, `query_lags`, `get_bottleneck_breakdown`, `get_product_dossier`, `get_price_vs_lag`, `trace_provenance`, `format_citation`.
- Publish read-only REST/OpenAPI 3.1 endpoints, `/llms.txt`, `/llms-full.txt`, and thin Python/R quickstart notebooks.
- **Exit Gate:** 20-question AI agent evaluation benchmark passes with 100% provenance traceability and 0 misquoted bounded/excluded lags.

### Week 4: Interactive Web Atlas & Citation Engine
- Static edge-deployed web app built directly from `dist/`: Investor Waterfall (M1–M6), Cohort Acceleration curves, Price-vs-Lag explorer, canonical Product & Country Dossiers (`/products/{id}`, `/countries/{iso3}`).
- Click-to-Verify Provenance Drawer on every date/bar (verbatim quote, SHA-256, bound explanation, 1-click BibTeX/APA/Investment Memo footnote).
- Browser **DuckDB-WASM SQL Explorer** + 1-click **"Connect Your AI Agent"** MCP config bar.
- **Exit Gate:** Public preview live with <1.5s load time and zero manually typed statistics.

### Week 5: Autonomous Agent Operating System
- Scheduled GitHub Actions **Watcher Fleet** (weekly global bulk feeds, monthly NRA registers, dedicated runner for non-standard ports/JS portals) doing SHA-256 change detection.
- **Extractor + Adversarial Verifier CI:** Every PR runs `atlas check` plus an independent adversarial LLM verifier checking `METHODOLOGY.md` compliance (renewal-vs-first-registration traps, ceremony-vs-rollout traps, quote fidelity, median regressions) and posting an `atlas diff` impact table.
- **Tiered Autonomy Governance:** Tier 0 auto-merge (bulk refreshes, 0 regressions), Tier 1 weekly 1-click batch approval for Months 1–3 (then 72-hour auto-merge), Tier 2 explicit human Decision PRs updating `DECISIONS.jsonl`.
- Public **"Submit Primary Evidence"** issue/web intake processed automatically by an intake agent.
- **Exit Gate:** Two end-to-end fire drills pass with zero manual terminal commands.

### Week 6: Public Release v1.0, Academic Credibility & Distribution
- Tag `v1.0.0` (CC-BY-4.0 data, MIT code), auto-mint **Zenodo DOI**, add `CITATION.cff` and `codemeta.json`, mirror to Hugging Face Datasets, and list in MCP registries.
- Publish reproducible 8–10 page **Launch Investment & Research Brief** generated directly from `findings.csv` and `price_summary.csv`.
- Complete 5–10 external domain reviewer red-team audit and publish the 20-question AI Agent Evaluation Report.

---

## 3. Post-Launch Scaling Horizon (Months 2–12+)

- **Phase 2 (Months 2–4) — Horizontal Expansion via Agent Playbooks:** Scale 13 → 35+ LMICs (SAHPRA, ZAMRA, Malawi, Côte d'Ivoire, Cameroon, India, Brazil, Indonesia, Philippines) and 22 → 100+ products across Vaccines, Essential Medicines (including NCDs, maternal health, AMR), **Diagnostics (WHO PQ IVDs)**, and Biologics/mAbs; track AMA and regional joint-review pathways.
- **Phase 3 (Months 4–9) — Decision-Intelligence & Live Watchlist:** Track newly approved M1 products in flight (Quarterly Access Lag Bulletins), join GBD/WHO burden data for "Cost of Delay" (DALYs/cohorts per bottleneck month), and support counterfactual analogue queries via MCP.
- **Phase 4 (Months 9–12+) — "Atlas-in-a-Box" Replication Kit:** Extract the generic epistemic kernel (SHA-256 Archive + Pure Declarative Build + Interval/Bound Engine + Adversarial Verifier + DuckDB/MCP/Zenodo Pipeline) so future human-seeded, agent-run databases can launch in days.
