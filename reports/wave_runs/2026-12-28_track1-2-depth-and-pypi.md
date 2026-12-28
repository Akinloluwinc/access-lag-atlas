# Run Report: `track1-2-depth-and-pypi` (2026-12-28)

- **Branch:** `wave/track1-2-depth-and-pypi` (branched from `main` at `6d4db4b` `v1.2.1`; **not merged into `main`**)
- **Autonomy Tier:** **Tier 2** (`ESCALATE_TIER2` — explicit human PR approval required; `0` QC errors, `0` verifier `FAIL` flags, `ceremony_rollout_trap` **PASS** under ratified `DEC-2026-12-28-04`)
- **Ratified ADR:** `DEC-2026-12-28-04` (`biologics:m6_scope` — biologic `Total (M1 → M6)` headline counts `national_programme` only; `policy_adoption` reported separately under `m6_scope: policy_adoption`, mirroring `DEC-2026-12-25-01` for medicines)
- **Scope:**
  1. **Track 1 (Data Depth across Biologics, Diagnostics & Medicines):** Archive 5 primary sources and add **12 newly `found` milestones** (`0` historical overwrites, `0` removals) including the first-ever Biologics `M6` dates (Brazil CONITEC SUS), first clean unbounded Diagnostics `M1 → M6` lags (`Xpert MTB/RIF Ultra` in South Africa NHLS & Brazil RMT-TB), official WHO CRP IVD registrations (`OraQuick HIV Self-Test` in Nigeria & Rwanda), and official WHO WLA-CRP registrations (`Lenacapavir` injection in Mozambique & Uganda).
  2. **Track 2 (PyPI & Official MCP Registry Readiness):** Ship zero-dependency standalone cache (`atlas/cache.py`), CLI/MCP flags (`lag-atlas cache`, `lag-atlas-mcp --db`), warning-free `pyproject.toml`, updated Official MCP Registry manifest (`distribution/mcp-registry/server.json`), automated OIDC PyPI workflow (`.github/workflows/publish-pypi.yml`), and launch guide (`docs/PYPI_AND_MCP_REGISTRY.md`).

---

## 1. Primary Sources Archived (`+5` rows in `sources/manifest.csv`, `480` total)

| `source_id` | Publisher & Document | Archived Path | Bytes |
| :--- | :--- | :--- | ---: |
| `bra_conitec_2026_12_27` | CONITEC / Ministério da Saúde (Brazil) — *Recomendações da CONITEC (`recomendacoesdaconitec_20260615.xlsx`, 1,251 decisions)* | `sources/conitec/2026-12-27/recomendacoesdaconitec_20260615.xlsx` | `126,921` |
| `who_wla_crp_2026_12_28` | WHO Regulation & Prequalification — *SRA/WLA CRP Registered Products (`wla-crp-registered-products.xlsx`)* | `sources/biologics/2026-12-28/who_wla_crp_registered.xlsx` | `30,038` |
| `who_crp_ivd_2026_12_28` | WHO Regulation & Prequalification — *WHO PQ IVDs Registered Through CRP (`pq-crp-ivds-registered-products.xlsx`)* | `sources/diagnostics/2026-12-28/who_crp_ivd_registered.xlsx` | `28,812` |
| `pmc10605857_zaf_nhls_ultra` | *Diagnostics* 13(19): 3044 (2023) — *More Than a Decade of GeneXpert MTB/RIF (Ultra) Testing in South Africa* (NHLS) | `sources/diagnostics/2026-12-28/pmc10605857_zaf_nhls_ultra.xml` | `187,030` |
| `pmc13456686_bra_ultra` | *Rev Bras Enferm* 79 (2026) — *Operationalization of rapid molecular test coverage for tuberculosis* | `sources/diagnostics/2026-12-28/pmc13456686_bra_ultra.xml` | `260,279` |

---

## 2. Newly Found Milestones (`+12` `not_found` → `found`, `0` Overwrites)

| Modality | Product | Country | Code | Date (`precision`) | Scope / Pathway | Caveats | Machine Verifier Status |
| :--- | :--- | :---: | :---: | :---: | :--- | :--- | :--- |
| `diagnostic` | `xpert_mtb_ultra` | `ZAF` | `M6` | `2017` (`year`) | `national_programme` | none | **PASS (machine-verified verbatim XML)** |
| `diagnostic` | `xpert_mtb_ultra` | `BRA` | `M6` | `2019` (`year`) | `national_programme` | none | **PASS (machine-verified verbatim XML)** |
| `diagnostic` | `oraquick_hiv_st` | `NGA` | `M3` | `2023-09-06` (`day`) | `who_crp` | `upper_bound` | `REVIEW` (`.xlsx` source) |
| `diagnostic` | `oraquick_hiv_st` | `RWA` | `M3` | `2020` (`year`) | `who_crp` | `upper_bound` | `REVIEW` (`.xlsx` source; renewal `2025-07-31` on `0541/Rwanda FDA/2020-R1` excluded) |
| `medicine` | `len_inj` | `UGA` | `M3` | `2026-01-05` (`day`) | `who_crp` | `upper_bound` | `REVIEW` (`.xlsx` source) |
| `medicine` | `len_inj` | `MOZ` | `M3` | `2026-01-13` (`day`) | `who_crp` | `upper_bound` | `REVIEW` (`.xlsx` source) |
| `medicine` | `dtg50` | `BRA` | `M6` | `2015-10-29` (`day`) | `policy_adoption` | none | `REVIEW` (`.xlsx` + CONITEC row says `"Dolutegravir sódico"` without `"50 mg"`) |
| `medicine` | `dlm` | `BRA` | `M6` | `2020-08-26` (`day`) | `policy_adoption` | none | `REVIEW` (`.xlsx` source) |
| `medicine` | `pa` | `BRA` | `M6` | `2023-09-22` (`day`) | `policy_adoption` | none | `REVIEW` (`.xlsx` source) |
| `biologic` | `trastuzumab` | `BRA` | `M6` | `2012-07-26` (`day`) | `policy_adoption` | none | `REVIEW` (`.xlsx` source; separated from headline under `DEC-2026-12-28-04`) |
| `biologic` | `rituximab` | `BRA` | `M6` | `2012-09-11` (`day`) | `policy_adoption` | none | `REVIEW` (`.xlsx` source; separated from headline under `DEC-2026-12-28-04`) |
| `biologic` | `tocilizumab` | `BRA` | `M6` | `2012-09-11` (`day`) | `policy_adoption` | none | `REVIEW` (`.xlsx` source; separated from headline under `DEC-2026-12-28-04`) |

### Explicit Human Review Items (`atlas verify`)
1. **Resolved via `DEC-2026-12-28-04`:** Biologic `M6` `policy_adoption` dates are excluded from the `all biologics` `Total (M1 → M6)` headline (`pairs = 0`) and reported separately under `m6_scope: policy_adoption` (`n = 3`, `166.0` mo in Brazil). `ceremony_rollout_trap` now passes cleanly.
2. **Spreadsheet row verification (`.xlsx`):** Confirm the 10 spreadsheet-sourced rows (`bra_conitec_2026_12_27`, `who_wla_crp_2026_12_28`, `who_crp_ivd_2026_12_28`), including confirming that CONITEC Portaria Nº 63/2015 (`Dolutegravir sódico`) covers adult `50 mg` (`dtg50`).
3. **Renewal-trap audit note:** WHO CRP IVD Row 127 for Rwanda lists `0541/Rwanda FDA/2020-R1` with date `31/07/2025`; the `-R1` renewal date was strictly rejected and only year `2020` from the registration prefix was recorded (`upper_bound`).

---

## 3. Standalone PyPI Package & Official MCP Registry Readiness (Track 2)

- **`atlas/cache.py`:** Pure-stdlib verified cache downloader for standalone PyPI / `uvx lag-atlas-mcp` installations. Uses `dist/atlas.sqlite` directly inside repo checkouts (zero network calls); outside a checkout, fetches `atlas.sqlite`, `llms.txt`, `llms-full.txt`, `openapi.json`, and `METHODOLOGY.md` from `https://accesslagatlas.org` and checks SHA-256 against `release_manifest.json` before atomic install.
- **Wheel build & isolated `/tmp` smoke test:** `uv build` produced warning-free `lag_atlas-1.2.1-py3-none-any.whl` (`125 KB`) + `.tar.gz` (`147 KB`). Installing into an isolated venv and running `lag-atlas-mcp` from `/tmp` with zero config downloaded + SHA-256-verified the live database, synthesized all `20` ADRs for `atlas://decisions`, served `atlas://llms.txt` and `atlas://methodology`, and returned live `query_lags` results.
- **Release automation & docs:** Added `.github/workflows/publish-pypi.yml` (OIDC Trusted Publishing + isolated wheel test), updated `distribution/mcp-registry/server.json` (`1.2.1`, 33 countries, 990 pairs, Zenodo DOI `10.5281/zenodo.25713537`), and wrote `docs/PYPI_AND_MCP_REGISTRY.md`.

---

## 4. Verification Gate Summary

| Check | Result |
| :--- | :--- |
| `python3 -m atlas build` | **PASS** — `30` products × `33` countries, `4,020` milestones (`1,193` found), `9,306` lags, `1,252` prices, `185` findings |
| `uv run --no-project --with duckdb python3 -m atlas compile` | **PASS** — `51` `dist/` artifacts (`atlas.sqlite`, DuckDB + 12 Parquets) |
| `python3 -m atlas brief` | **PASS** — regenerated `31,476`-char Launch Brief |
| `python3 -m atlas check` | **PASS** — **`0` errors** across all 6 scopes |
| `python3 -m unittest discover -s tests` | **PASS** — `59/59` OK (`1` skipped) |
| `python3 benchmarks/agent_eval_20q.py` | **PASS** — `20/20` (zero misquoted bounds, 100% provenance) |
| `python3 benchmarks/red_team_audit.py` | **PASS** — `8/8` (`177` active primary sources + `51` `dist/` artifacts verified) |
| `python3 -m atlas verify --markdown` | **PASS (`Tier 2` · `ESCALATE_TIER2`)** — `0` `FAIL` flags; `14` honest human `REVIEW` points |
| `python3 scripts/publish_hf.py --dry-run` | **PASS** — `29` files (`12` Parquet + `12` CSV + Croissant 1.0 + DataPackage + YAML parity) |
| `uv build` + isolated `/tmp` `lag-atlas-mcp` wheel test | **PASS** — `125 KB` pure-stdlib wheel, zero warnings, SHA-256 auto-cache verified live |
