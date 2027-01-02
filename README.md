<!-- mcp-name: io.github.Akinloluwinc/access-lag-atlas -->

# Access Lag Atlas

An open database, with a quoted source passage for every date found, measuring **access lags** (from first approval through WHO prequalification, national registration, financing, procurement/delivery, and country rollout) and **price trajectories** for **36 essential vaccines, medicines, diagnostics, and biologics across 42 countries in Africa, Asia, and Latin America** (`1,512` product-country pairs).

Every lag is deterministically computed from primary-source milestones (`M1–M6`) with exact precision intervals (`day`/`month`/`year`), formal bound propagation (`upper_bound`, `lower_bound`, `unknown_bound`, `excluded`), explicit rollout scopes (`m6_scope`), regulatory pathways (`regulatory_pathway`), and SHA-256-archived source files. The archived files belong to their publishers and are not in this repository; [`sources/manifest.csv`](sources/manifest.csv) lists each one with its address, retrieval time and SHA-256.

- **Live Web Atlas & Epistemic API:** https://accesslagatlas.org (Netlify origin: https://access-lag-atlas.netlify.app · REST `/v1/*`, Streamable HTTP MCP `/mcp`, `/llms.txt`, `/openapi.json`)
- **PyPI (`lag-atlas`):** https://pypi.org/project/lag-atlas/ (`pip install lag-atlas` · `uvx lag-atlas mcp` · `uvx --from lag-atlas lag-atlas-mcp`)
- **Hugging Face Datasets:** https://huggingface.co/datasets/akinloluwa/lag-atlas (`12` Parquet + `12` CSV tables, Croissant 1.0, Frictionless DataPackage)
- **Project contact:** [hello@accesslagatlas.org](mailto:hello@accesslagatlas.org)
- **Author:** Olaoluwa Akinloluwa ([ORCID iD 0000-0002-8825-2629](https://orcid.org/0000-0002-8825-2629)), with the Access Lag Atlas Contributors.
- **DOI:** [10.5281/zenodo.25713537](https://doi.org/10.5281/zenodo.25713537) for all versions. [Zenodo](https://zenodo.org/records/25713537) keeps a copy of each release since `v1.2.1` and gives it its own DOI.
- **Release:** `v1.3.1` ([`CHANGELOG.md`](CHANGELOG.md)) · **Data License:** [CC-BY-4.0](LICENSE-DATA) · **Code License:** [MIT](LICENSE) · **Citation:** [`CITATION.cff`](CITATION.cff) / [`codemeta.json`](codemeta.json) / [`.zenodo.json`](.zenodo.json)
- **Corpus (2 January 2027):** `36` products (`12` vaccines, `14` medicines, `5` IVD diagnostics, `5` biologics) × `42` countries (`25` AFRO, `6` SEARO, `3` WPRO, `3` EMRO, `5` PAHO = `1,512` pairs) · `6,120` milestones (`1,707` found) · `369` primary sources · `14,112` lag rows (`4,079` computed) · `1,837` annual price observations. Six products (linezolid, sofosbuvir, heat-stable carbetocin, cefiderocol, semaglutide and the Bioline HIV/Syphilis Duo test), nine countries (Thailand, Nepal, Cambodia, Sri Lanka, Angola, Benin, Mali, Niger and Sierra Leone), the newer lenacapavir dates and the corrected vaccine dates came after release `v1.3.1`; PyPI, Hugging Face and Zenodo get them with the next release.
- **Coverage (2 January 2027):** the grid is `1,512` product-country pairs, and most of it is still empty. `771` pairs have at least one dated country milestone (`M3`–`M6`), and `144` have both a registration date (`M3`) and a rollout date (`M6`). `728` of the `1,637` dated country milestones (`44%`) are Global Fund order and delivery records, which are latest-possible dates and stay out of the clean medians. Every median below is over the pairs that have the dates it needs, and says how many.
- **Headline Clean Unbounded Medians (2 January 2027):**
  - **Vaccines (`Total M1 → M6`, completed first introductions, `n=111` clean):** `88.7..96.2` months (range `9.1..238.3` mo). Another `95` country and vaccine-type combinations are still waiting. Counting them gives an estimated median of `150.8..160.3` months, or `142.1..148.1` without meningococcal A. Rotarix in Mexico and Brazil is left out, because both countries registered it before the European approval that starts its clock (`DEC-2026-12-28-09`).
  - **Medicines (`Total M1 → M6`, national programmes, `n=66` clean; `56` bounded excluded):** `40.6..52.6` months (range `5.0..120.8` mo). A TB medicine's rollout is the first year with at least 10 patients started (`DEC-2026-12-28-08`). Pilots and policy-adoption years are reported separately.
  - **Diagnostics (`Total M1 → M6`, national TB lab programmes, `n=25` clean; `22` upper-bounded excluded):** `32.1..45.0` months (`Xpert MTB/RIF` `n=22` clean `44.1..57.0` mo anchored to `2009-04` CE-IVD M1 under `DEC-2026-12-28-06`, and 20 months shorter if timed from WHO's endorsement in December 2010; `Xpert MTB/RIF Ultra` `n=3` clean `15.0..17.0` mo). HIV self-testing `ministry_pilot` rollouts (`OraQuick`, `n=4` clean `36.0..60.0` mo + `3` bounded) are reported separately (`DEC-2026-12-28-05`).
  - **Biologics (`Approval → Registration M1 → M3`, `n=21` clean across `5` countries; `24` upper-bounded excluded):** `15.2..20.4` months (`1.3..1.7` years; range `-0.5..206.2` mo; WHO PQ lagged `9–23` years). Dates from the Uganda, Zimbabwe and Tanzania registers are latest-possible dates in every modality, because those registers list only licences in force (`DEC-2026-12-28-07`). Biologic `Total M1 → M6` `national_programme` has no clean median (`8` bounded, `DEC-2026-12-28-10`); `policy_adoption` (`n=7` clean `142.2..143.1` mo + `2` bounded) is reported separately (`DEC-2026-12-28-04`).

---

## Quick Start (Zero External Dependencies)

```bash
# 1. Pure deterministic rebuild of vaccine milestones, slice lags, and data/unified/
python3 -m atlas build

# 2. Compile the distribution files and the website into dist/
#    (SQLite, Web App, JSONL, CSV, Frictionless, Croissant 1.0, OpenAPI 3.1, llms.txt, bundle)
python3 -m atlas compile
# Or include DuckDB + ZSTD Parquet tables via uv:
uv run --no-project --with duckdb python3 -m atlas compile

# 3. Full multi-modality quality check (schemas, grids, recorded SHA-256, lags, prices, parity)
python3 -m atlas check

# 4. Corpus summary & PR impact diff
python3 -m atlas stats
python3 -m atlas diff --markdown

# 5. Generate reproducible 8–10 page Launch Investment & Research Brief (Markdown + print HTML)
python3 -m atlas brief

# 6. Run the automated tests and the project's scripted self-checks
#    (20-question MCP query check, fire drills, 8-check consistency audit)
python3 -m unittest discover -s tests -v
python3 benchmarks/agent_eval_20q.py
python3 benchmarks/fire_drills.py
python3 benchmarks/red_team_audit.py
```

---

## Interactive Web Atlas & Citation Engine

Launch the full zero-build static web explorer locally (served directly from compiled `dist/` with zero manually typed statistics):

```bash
python3 -m atlas serve --host 127.0.0.1 --port 8787
# Open http://127.0.0.1:8787
```

- **Overview and step-by-step lag chart (`/`, `/waterfall`)** — Key figures, interactive M1→M6 chart of where the time goes across all 4 modalities with date-precision interval caps, segment drilldown, and a clickable 36 × 42 Access Lag Heatmap.
- **Cohorts & Regulatory Pathways (`/cohorts`)** — Cohort Acceleration curves (M1 approval year vs. Total lag), `national_standard` vs. `who_crp` pathway breakdown, and `m6_scope` harmonization panel.
- **Price vs. Lag Explorer (`/prices`)** — Nominal annual unit price trajectories (original USD/EUR, never FX-converted) and price-vs-lag scatter colored by Gavi transition tier.
- **Product and country pages (`/products/{id}`, `/countries/{iso3}`)** — 42-country M1→M6 timelines; every lag is shown with its label (no caveat, at most, at least, not counted) and the reason beside it, what each national register's dates mean, and World Bank/Gavi context. No country medians: no country has enough lags without a caveat.
- **One product in one country (`/products/{id}/{iso3}/`)** — A plain page for each of the pairs with a dated country step: the headline lag with its label and reason, the rollout type, every dated step with its quoted source. Readable without JavaScript; the same answer as `/v1/pairs/{product}/{country}` and the MCP tool `get_pair`.
- **Guide, About, Data and Method (`/guide/`, `/about/`, `/data/`, `/methodology/`)** — How to read and quote a figure in plain language, who makes the Atlas and what has and has not been reviewed, every download in one place, and the method as a plain page.
- **Source drawer** — Opens from any date, bar, grid cell, or scatter point with the verbatim quote, the SHA-256 of the saved source file where one is recorded, the caveat in words, and citations (APA, Lancet/Nature, BibTeX).
- **Browser DuckDB-WASM SQL Lab (`/sql`)** — Executes real SQL against all 12 compiled Parquet tables + 6 epistemic SQL views directly in the browser (with automatic read-only `/mcp` fallback and CSV/JSON export).
- **1-Click "Connect AI Agent" Bar** — Ready-to-copy Streamable HTTP MCP, Local Stdio MCP, DuckDB Parquet CLI, REST, and Python SDK snippets.

---

## Query and distribution layer

### 1. MCP Server (Stdio & Streamable HTTP)

Every MCP tool returns each lag with its label (no caveat, at most, at least, not counted), a one-sentence reading and the rollout type. Medians never pool bounded or excluded lags and are given for one segment only; a country median is withheld below 10 lags without a caveat; date-precision intervals `[low, high]` are preserved; and every found date quotes its source passage. The server speaks MCP `2026-07-28` (`server/discover`) and still answers `2025-03-26` and `2024-11-05` clients.

```bash
# Stdio MCP server (Claude Desktop, Cursor, Antigravity, MCP Inspector)
python3 -m atlas mcp

# Local read-only REST API (/v1/*) + Streamable HTTP MCP (/mcp) + /llms.txt + /openapi.json
python3 -m atlas serve --host 127.0.0.1 --port 8787
```

Example MCP client configuration:

```json
{
  "mcpServers": {
    "access-lag-atlas": {
      "command": "python3",
      "args": ["-m", "atlas", "mcp"],
      "cwd": "/path/to/access-lag-atlas"
    }
  }
}
```

**10 MCP tools:** `get_methodology`, `get_pair` (one product in one country, by name or id), `query_lags`, `get_bottleneck_breakdown`, `get_product_dossier`, `get_country_dossier`, `get_price_vs_lag`, `trace_provenance`, `format_citation`, `run_sql` (read-only `SELECT`/`WITH`, up to 5 seconds and 500 rows).  
**6 MCP Resources:** `atlas://methodology`, `atlas://decisions`, `atlas://manifest`, `atlas://llms.txt`, `atlas://llms-full.txt`, `atlas://openapi.json`.

### 2. Python SDK (`AtlasClient`) & Research Notebooks

```python
from atlas import AtlasClient

with AtlasClient() as client:
    vax = client.query_lags(modality="vaccine", segment="Total", role="first_introduction")
    print(vax["summary"]["median_low_months"], vax["summary"]["median_high_months"])
    prov = client.trace_provenance("len_inj", "M6", "KEN")
    print(prov["milestone"]["date"], prov["milestone"]["source_sha256"])
```

Reproducible notebooks under [`notebooks/`](notebooks/):
- [`notebooks/01_headline_findings.ipynb`](notebooks/01_headline_findings.ipynb) — Replicating headline medians, `m6_scope` splits, and SHA-256 provenance audits.
- [`notebooks/02_bottleneck_attribution.ipynb`](notebooks/02_bottleneck_attribution.ipynb) — Segment waterfall, share after WHO PQ, M1 approval cohorts, and `who_crp` vs. `national_standard` pathways.
- [`notebooks/03_price_vs_lag_analysis.ipynb`](notebooks/03_price_vs_lag_analysis.ipynb) — Global Fund & UNICEF price trajectories joined with access lags and World Bank/Gavi investment context.

### 3. Columnar Analytics (DuckDB / Parquet / SQLite) & Edge Deployment

Query `dist/parquet/*.parquet` or `dist/atlas.duckdb` directly with 6 built-in epistemic views (`v_clean_lags`, `v_bounded_or_excluded_lags`, `v_open_lags`, `v_milestone_provenance`, `v_price_vs_lag`, `v_regulatory_pathways`):

```sql
SELECT modality, COUNT(*) AS clean_n,
       ROUND_EVEN(MEDIAN(lag_low_months), 1) AS med_lo,
       ROUND_EVEN(MEDIAN(lag_high_months), 1) AS med_hi
FROM 'dist/parquet/lags.parquet'
WHERE status = 'computed' AND (bound IS NULL OR bound = '')
  AND segment = 'Total' AND (modality != 'vaccine' OR role = 'first_introduction')
  AND (modality NOT IN ('medicine', 'diagnostic', 'biologic') OR m6_scope = 'national_programme')
GROUP BY modality;
```

Zero-ops Cloudflare Edge Worker scaffold in [`deploy/cloudflare-worker/`](deploy/cloudflare-worker/README.md) serves `/v1/*`, `POST /mcp`, `/llms.txt`, `/openapi.json`, and direct static Parquet/DuckDB/SQLite downloads from `dist/`.

### 4. Scripted Query Check of the MCP Interface

[`benchmarks/agent_eval_20q.py`](benchmarks/agent_eval_20q.py) sends **20 fixed investor, scholar, and policy questions** as tool calls over Streamable HTTP MCP and grades the answers with assertions. No AI model is run: it tests what the interface returns to an agent, not how an agent uses it. It checks clean-vs-bounded separation (`R21` lower-bound trap, `gardasil4/NGA` & `rotarix/RWA` exclusions, `Global Fund M5` upper-bounds), `m6_scope` & `regulatory_pathway` splits, original-currency price fidelity, SQL injection guards, and that every sampled date traces to a recorded source file and SHA-256 (see [`benchmarks/eval_report.md`](benchmarks/eval_report.md)).

---

## Autonomous Agent Operating System (Watcher Fleet, Adversarial Verifier & Public Intake)

Designed under [`AGENTS.md`](AGENTS.md) and `DEC-2026-12-22-05` so AI agents execute routine monitoring, extraction, verification, and public evidence intake while humans govern the Epistemic Constitution:

- **Watcher Fleet (`python3 -m atlas watch`)** — Compares the sources in [`registry/watchers.json`](registry/watchers.json) with their archived copies and reports what changed, with the entries that name a product of the Atlas first. It needs the archived files, so it runs where they are kept and not in this repository. Each source is compared only with the file downloaded from the same address, and an archived copy that does not match its page is flagged. It covers 24 of the 51 declared sources; the report lists the other 27 to look at by hand. It never edits the archive or the dataset, strictly verifies TLS and never bypasses CAPTCHAs or bot gates.
- **5-Gate Adversarial Verifier & Tiered Autonomy CI (`python3 -m atlas verify`)** — Runs on every PR via [`.github/workflows/pr-verify.yml`](.github/workflows/pr-verify.yml), auditing Quote Fidelity (SHA-256 + verbatim substring match), Renewal-Date Traps, Ceremony/Future-Pledge Traps, Bound Honesty, and Median Regressions, leaving to a person what it cannot check (every PDF, for example), posting an `atlas diff` impact scorecard and the autonomy tier of the change. Every pull request in this repository is merged by a person. A new date always goes to a person here, because the quote check needs the archived file: send new evidence through the form below.
- **Public "Submit Primary Evidence" Intake Agent (`python3 -m atlas intake`)** — Structured GitHub Issue Form ([`.github/ISSUE_TEMPLATE/submit_primary_evidence.yml`](.github/ISSUE_TEMPLATE/submit_primary_evidence.yml), linked from every Provenance Drawer in the Web Atlas). A maintainer archives the source, compares the passage with it using `atlas intake`, and adds the date to the Atlas. [`docs/EVIDENCE_INTAKE.md`](docs/EVIDENCE_INTAKE.md) says what is checked.
- **Autonomous Fire Drills** — [`benchmarks/fire_drills.py`](benchmarks/fire_drills.py) is a scripted test of both the happy-path Tier 0/Tier 1 pipeline and the trap defences / Tier 2 escalation in isolated sandboxes (see [`benchmarks/fire_drill_report.md`](benchmarks/fire_drill_report.md)).

---

## Launch Brief, Self-Checks & Public Distribution (`v1.3.1`)

- **Reproducible Launch Investment & Research Brief (`python3 -m atlas brief`):** [`reports/launch_investment_research_brief.md`](reports/launch_investment_research_brief.md) and print-ready [`reports/launch_investment_research_brief.html`](reports/launch_investment_research_brief.html) — every figure is computed from `dist/atlas.sqlite` when the brief is generated; none is typed by hand.
- **Automated self-checks, and no outside review yet:** [`audit/red_team_audit_report.md`](audit/red_team_audit_report.md) (`8/8` scripted consistency checks) and [`benchmarks/eval_report.md`](benchmarks/eval_report.md) (`20/20` scripted MCP queries) are tests the project runs on its own data. They show the release is consistent with its own rules. No reviewer outside the project has audited the Atlas yet; [`audit/red_team_protocol.md`](audit/red_team_protocol.md) is the protocol for reviewers who want to.
- **Academic Archival & Multi-Registry Distribution:**
  - **GitHub + Zenodo DOI:** [`.github/workflows/release-v1.yml`](.github/workflows/release-v1.yml) + [`.zenodo.json`](.zenodo.json) + [`CITATION.cff`](CITATION.cff) + [`codemeta.json`](codemeta.json).
  - **Hugging Face Datasets:** [`distribution/huggingface/README.md`](distribution/huggingface/README.md) + [`scripts/publish_hf.py`](scripts/publish_hf.py) + [`.github/workflows/sync-huggingface.yml`](.github/workflows/sync-huggingface.yml) (12 Parquet configs + Croissant 1.0).
  - **Custom Domain & HF Setup Guide:** [`docs/DOMAIN_AND_HF_SETUP.md`](docs/DOMAIN_AND_HF_SETUP.md).
  - **MCP Registries:** [`distribution/mcp-registry/server.json`](distribution/mcp-registry/server.json) (Streamable HTTP + Stdio `lag-atlas-mcp`).

---

## Constitution, Roadmap & Governance

- [`ROADMAP.md`](ROADMAP.md) — 6-week sprint to v1.0 (DuckDB/Parquet, MCP server, interactive web Atlas, autonomous agent loop, Zenodo DOI) and 12-month scaling plan.
- [`METHODOLOGY.md`](METHODOLOGY.md) — Epistemic Constitution: M1–M6 rules, `m6_scope`, `regulatory_pathway`, interval/bound algebra, price rules, and QC invariants.
- [`DECISIONS.jsonl`](DECISIONS.jsonl) — Append-only machine-readable ledger of methodological and governance decisions (33 ratified).
- [`AGENTS.md`](AGENTS.md) — Operating contract and tiered autonomy matrix for AI agents maintaining and expanding the Atlas.

## Repository Layout

- `registry/` — Single declarative source of truth: [`registry/products.json`](registry/products.json) (36 products across 4 modalities) and [`registry/countries.json`](registry/countries.json) (42 countries across Africa, Asia, and Latin America).
- `schemas/` — JSON Schema Draft 2020-12 contracts for registries, `DECISIONS.jsonl`, and all unified tables.
- `data/unified/` — **Compiled multi-modality tables** generated by `python3 -m atlas build`: `products.csv`, `countries.csv`, `sources.csv`, `milestones.csv`, `caveats.csv`, `lags.csv`, `lag_summary.csv`, `prices_annual.csv`, `lag_prices.csv`, `findings.csv`, `context_country.csv`, and `build_manifest.json`.
- `web/` — Source files for the Interactive Web Atlas (`index.html`, `styles.css`, `js/epistemic.js`, `js/charts.js`, `js/sql_lab.js`, `js/app.js`), automatically synced into `dist/` during `python3 -m atlas compile`.
- `dist/` — **Compiled distribution files + deployable static site** generated by `python3 -m atlas compile`: `index.html`, `styles.css`, `js/*.js`, `atlas.sqlite`, `atlas.duckdb`, `parquet/*.parquet`, `csv/*.csv`, `jsonl/*.jsonl`, `atlas_bundle.json`, `datapackage.json`, `croissant.json`, `openapi.json`, `llms.txt`, `llms-full.txt`, and `release_manifest.json`.
- `atlas/` — Pure-stdlib core build, QC, compiler, epistemic query SDK (`AtlasClient`), discovery generator, and MCP/REST server.
- `deploy/cloudflare-worker/` — Edge REST + Streamable HTTP MCP Worker serving directly from `dist/`.
- `notebooks/` & `benchmarks/` — Reproducible Jupyter notebooks and 20-question AI Agent epistemic evaluation suite.
- `data/`, `data/medicines/`, `data/diagnostics/`, & `data/biologics/` — Underlying 4-modality slices across 42 countries (`12` vaccines, `14` medicines, `5` diagnostics, `5` biologics; see [`data/medicines/README.md`](data/medicines/README.md) and [`PRICES.md`](PRICES.md)).
- `sources/manifest.csv` — Every archived source file with its address, retrieval time and SHA-256. The files themselves are not in this repository (see [`sources/README.md`](sources/README.md)).
- `scripts/` — Upstream fetchers and raw-file parsers (see [`scripts/README.md`](scripts/README.md)).
- `data/checks/` — Generated QC outputs: `atlas_qc.csv`, `atlas_qc_summary.json`, `medicines_qc.csv`, `pilot_qc.csv`.
