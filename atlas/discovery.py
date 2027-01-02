"""Machine-discovery & API specification generators for Access Lag Atlas.

Generates deterministic, always-current distribution metadata under dist/:
  - dist/llms.txt       Concise AI-agent discovery map & epistemic contract
  - dist/llms-full.txt  Complete machine-readable reference manual (tables, views, ADRs, medians)
  - dist/openapi.json   OpenAPI 3.1.0 specification for REST + Streamable HTTP MCP endpoints
"""
from __future__ import annotations

import hashlib
import json
import pathlib
from typing import Any

from atlas import (
    CANONICAL_URL,
    CONTACT_EMAIL,
    DATA_LICENSE,
    DATASET_VERSION,
    DIST,
    DOI,
    REPO_URL,
    __version__,
)
from atlas.contracts import OUTPUTS, citation
from atlas.query import EPISTEMIC_NOTICE, AtlasClient
from atlas.words import BOUND_WORDS


def left_out(summary: dict[str, Any]) -> str:
    """How many lags carry a caveat and are left out of a median, by kind: '56 with a caveat, left out (39 at most, ...)'."""
    kinds = summary.get("bound_breakdown") or {}
    order = [b for b in ("upper_bound", "lower_bound", "unknown_bound", "excluded") if kinds.get(b)]
    detail = ", ".join(f"{kinds[b]} {BOUND_WORDS[b]}" for b in order)
    return f"{summary['bounded_or_excluded_count']} with a caveat, left out" + (f" ({detail})" if detail else "")


def generate_llms_txt(client: AtlasClient) -> str:
    products = client.list_products()["products"]
    countries = client.list_countries()["countries"]
    vax_total = client.query_lags(modality="vaccine", segment="Total", role="first_introduction", include_rows=False)["summary"]
    med_total = client.query_lags(modality="medicine", segment="Total", m6_scope="national_programme", include_rows=False)["summary"]
    waiting = {
        r["group"]: r
        for r in client.run_sql("SELECT * FROM findings WHERE figure = 'total_M1_to_M6_counting_waiting'")["results"]
    }
    wait_all = waiting["all vaccine types"]
    wait_no_mena = waiting["all vaccine types except meningococcal A"]
    dx_total = client.query_lags(modality="diagnostic", segment="Total", m6_scope="national_programme", include_rows=False)["summary"]
    bio = client.query_lags(modality="biologic", segment="approval_to_registration")
    bio_reg = bio["summary"]
    bio_countries = len({r["iso3"] for r in bio["results"]})
    bio_total = client.query_lags(modality="biologic", segment="Total", m6_scope="national_programme", include_rows=False)["summary"]
    if dx_total["clean_pairs"]:
        dx_text = (
            f"national programmes only, n={dx_total['clean_pairs']} clean; {left_out(dx_total)}: "
            f"{dx_total['median_low_months']}..{dx_total['median_high_months']} months (pilots and policy adoption reported separately per DEC-2026-12-28-05)"
        )
    else:
        dx_text = f"no clean median; all {dx_total['bounded_or_excluded_count']} Xpert MTB/RIF lags are bounded. Do not quote a diagnostics median or compare it with other modalities"
    bio_tot_text = (
        f" Biologics Total M1->M6 (national programmes only, n={bio_total['clean_pairs']} clean; {left_out(bio_total)}): "
        f"{bio_total['median_low_months']}..{bio_total['median_high_months']} months (policy adoption reported separately per DEC-2026-12-28-04)."
        if bio_total["clean_pairs"]
        else ""
    )
    ms_count = client.run_sql("SELECT COUNT(*) AS n, SUM(CASE WHEN status='found' THEN 1 ELSE 0 END) AS f FROM milestones")["results"][0]
    hashed = client.run_sql(
        "SELECT COUNT(*) AS n FROM milestones m JOIN sources s ON s.source_id = m.source_id "
        "WHERE m.status = 'found' AND COALESCE(s.sha256, '') <> ''")["results"][0]["n"]
    from atlas import ARCHIVED_RELEASE, release_match
    if release_match() == "preview":
        build_line = (
            f"- Build: PREVIEW after release {ARCHIVED_RELEASE['version']}. This build is not archived and can change. "
            f"The DOI, PyPI and Hugging Face hold release {ARCHIVED_RELEASE['version']} "
            f"({ARCHIVED_RELEASE['products']} products, {ARCHIVED_RELEASE['countries']} countries), whose figures differ. "
            "Cite a figure from this build with its build date and the words 'preview, not archived'."
        )
    else:
        build_line = f"- Build: release {DATASET_VERSION}, the version held by the DOI, PyPI and Hugging Face."
    src_count = client.run_sql("SELECT COUNT(*) AS n FROM sources")["results"][0]["n"]
    lag_count = client.run_sql("SELECT COUNT(*) AS n, SUM(CASE WHEN status='computed' THEN 1 ELSE 0 END) AS c FROM lags")["results"][0]

    vax_n = sum(1 for p in products if p["modality"] == "vaccine")
    med_n = sum(1 for p in products if p["modality"] == "medicine")
    dx_n = sum(1 for p in products if p["modality"] == "diagnostic")
    bio_n = sum(1 for p in products if p["modality"] == "biologic")

    return f"""# Access Lag Atlas ({DATASET_VERSION})

> Open database of how long essential health products take to go from first stringent approval to WHO prequalification, national registration, financing, first delivery and programme rollout (steps M1-M6), with unit prices, for {len(products)} essential products ({vax_n} vaccines, {med_n} medicines, {dx_n} diagnostics, {bio_n} biologics) across {len(countries)} countries in Africa, Asia, and Latin America ({len(products) * len(countries)} product-country pairs). Every date that was found quotes the passage it was read from. The figures have had automated checks only: no outside review yet.

- Canonical URL: {CANONICAL_URL}
{build_line}
- Project contact: {CONTACT_EMAIL}
- Repository: {REPO_URL}
- DOI (all versions): https://doi.org/{DOI}
- Data License: {DATA_LICENSE} (Code: MIT)
- Corpus Coverage: {ms_count['n']} milestones ({ms_count['f']} found; each quotes its source passage; {hashed} name one saved file with its SHA-256, and the other {ms_count['f'] - hashed} name a register saved as a folder of files whose checksums are in sources/manifest.csv; the saved files are not published), {src_count} primary sources, {lag_count['n']} lag rows ({lag_count['c']} computed).
- Headline Clean Unbounded Lags:
  - Vaccines Total M1->M6 (first introductions, n={vax_total['clean_pairs']} clean; {left_out(vax_total)}): {vax_total['median_low_months']}..{vax_total['median_high_months']} months (range {vax_total['shortest_low_months']}..{vax_total['longest_high_months']} mo). Completed introductions only.
  - Vaccines counting the {wait_all['waiting']} country and vaccine-type combinations still waiting (Kaplan-Meier estimate): {wait_all['median_low_months']}..{wait_all['median_high_months']} months; {wait_no_mena['median_low_months']}..{wait_no_mena['median_high_months']} without meningococcal A. Quote this beside the clean median.
  - Medicines Total M1->M6 (national programmes only, {len(countries)} countries, n={med_total['clean_pairs']} clean; {left_out(med_total)}): {med_total['median_low_months']}..{med_total['median_high_months']} months (range {med_total['shortest_low_months']}..{med_total['longest_high_months']} mo).
  - Diagnostics Total M1->M6 (national programmes only): {dx_text}.
  - Biologics Approval->Registration M1->M3 (n={bio_reg['clean_pairs']} clean, in {bio_countries} countries only; {left_out(bio_reg)}): {bio_reg['median_low_months']}..{bio_reg['median_high_months']} months (range {bio_reg['shortest_low_months']}..{bio_reg['longest_high_months']} mo).{bio_tot_text}

## Rules for quoting a figure

When you report a lag, do three things: **name the step it runs to** (registration, first delivery, rollout), **keep its label** (no caveat, at most, at least, not counted) and **name the rollout type** (national programme, ministry pilot, adopted policy, clinic network sample). A rollout is a programme event; it does not show that any one person could get the product. For one product in one country, call `get_pair` (`/v1/pairs/{{product}}/{{country}}`, names or ids) or read its page (`/products/{{product_id}}/{{iso3}}/`): the answer carries the label, the reason and the sources. Do not rank countries: no country has enough lags without a caveat for a median.

1. **Never pool bounded or excluded lags into clean medians.** Use `v_clean_lags` (`status='computed' AND bound=''`) or the epistemic MCP/REST tools. Always report `bounded_or_excluded_count` alongside any clean median.
2. **Always preserve date-precision intervals.** Dates carry explicit `date_precision` (`day`, `month`, `year`); quote `[lag_low_months, lag_high_months]` rather than collapsing to a single midpoint.
3. **Never treat a renewal date as M3.** National registration dates are verified against register forensics (`countries.register_date_meaning`).
4. **Always distinguish `m6_scope`.** Rollout milestones are explicitly tagged as `national_programme`, `ministry_pilot`, `policy_adoption`, or `clinic_network_sample` (DEC-2026-12-22-03).
5. **Never convert or average mixed currencies.** Prices are nominal in original published currency (USD or EUR). Global Fund medicine prices reflect Global Fund deliveries only; donated vaccine doses carry no price.
6. **Cite every date to its archived source.** Use `trace_provenance` or `v_milestone_provenance` to retrieve verbatim `evidence`, `source_id`, `source_url`, and `source_sha256`.

## Agent & Machine Access Endpoints

- [Full Machine Manual]({CANONICAL_URL}/llms-full.txt): Complete schema, M1-M6 definitions, bound algebra, all ratified ADRs, product/country registries, and SQL examples.
- [OpenAPI 3.1 Specification]({CANONICAL_URL}/openapi.json): Read-only REST API (`/v1/*`) + Streamable HTTP MCP (`/mcp`).
- [Streamable HTTP MCP Endpoint]({CANONICAL_URL}/mcp): JSON-RPC 2.0 MCP server with 10 tools and 6 resources (protocol 2026-07-28 with `server/discover`; 2025-03-26 and 2024-11-05 clients are still answered).
- [One product in one country]({CANONICAL_URL}/v1/pairs/bdq/KEN): `/v1/pairs/{{product}}/{{country}}` returns the lag with its label, reason, rollout type, every dated step and its source. The same as a page: {CANONICAL_URL}/products/bdq/ken/
- [How to read the figures]({CANONICAL_URL}/guide/): plain-language guide. [Method]({CANONICAL_URL}/methodology/). [Downloads]({CANONICAL_URL}/data/).
- [Frictionless Data Package]({CANONICAL_URL}/datapackage.json): Typed CSV table metadata with SHA-256 hashes.
- [MLCommons Croissant 1.0 JSON-LD]({CANONICAL_URL}/croissant.json): Standardized dataset descriptor for ML/AI registries.
- [Compiled SQLite Database]({CANONICAL_URL}/atlas.sqlite): Zero-dependency relational database with 6 epistemic SQL views.
- [Compiled DuckDB Database]({CANONICAL_URL}/atlas.duckdb): Analytical columnar database with matching views.
- [Parquet Tables]({CANONICAL_URL}/parquet/lags.parquet): ZSTD-compressed columnar Parquet files for every table.
- [Release SHA-256 Manifest]({CANONICAL_URL}/release_manifest.json): Cryptographic verification hashes for all release artifacts.

## Quick Local & Remote Usage

- **Local MCP (Stdio):** `python3 -m atlas mcp` (or `lag-atlas-mcp` after `pip install -e .`)
- **Local HTTP + REST + MCP Server:** `python3 -m atlas serve --port 8787`
- **Python SDK:** `from atlas import AtlasClient; client = AtlasClient(); client.query_lags(modality="vaccine", segment="Total", role="first_introduction")`
- **DuckDB Zero-Download Query:**
  `duckdb -c "SELECT modality, COUNT(*) AS n, ROUND_EVEN(MEDIAN(lag_low_months), 1) AS med_lo, ROUND_EVEN(MEDIAN(lag_high_months), 1) AS med_hi FROM 'dist/parquet/lags.parquet' WHERE status='computed' AND (bound IS NULL OR bound='') AND segment='Total' AND (modality != 'vaccine' OR role = 'first_introduction') AND (modality NOT IN ('medicine', 'diagnostic', 'biologic') OR m6_scope = 'national_programme') GROUP BY modality;"`

## Core MCP Tools

- `get_pair`: One product in one country: the headline lag with its label, reason and rollout type, every dated step with its source, and a citation. Accepts names or ids. Start here for a question about one product in one country.
- `get_methodology`: Epistemic rules, M1-M6 definitions, vocabularies, bound algebra, and ratified ADRs.
- `query_lags`: Filtered lag intervals, each with its label and a one-sentence reading. A median is given for one segment only, over lags with no caveat; bounded, excluded and open rows are counted beside it.
- `get_bottleneck_breakdown`: Bottleneck attribution by `segment`, `product`, `country`, `cohort`, `m6_scope`, or `regulatory_pathway`.
- `get_product_dossier`: End-to-end M1-M6 timeline, clean lag summary, and price trajectory for one product.
- `get_country_dossier`: Country regulatory profile, World Bank/Gavi investment context, and all 36 product timelines across 4 modalities.
- `get_price_vs_lag`: Annual UNICEF/Global Fund unit prices joined with headline access lags.
- `trace_provenance`: Exact verbatim quote, archived file path, and SHA-256 digest for any `(product_id, milestone_code, iso3)`.
- `format_citation`: Build-aware APA, Lancet/Nature, BibTeX, inline, and investment-memo citations.
- `run_sql`: Safe read-only `SELECT`/`WITH` SQL against all 12 tables and 6 epistemic views, for up to 5 seconds and 500 rows.
"""


def generate_llms_full_txt(client: AtlasClient, table_specs: dict[str, dict[str, str]], table_descriptions: dict[str, str]) -> str:
    meth = client.get_methodology()
    products = client.list_products()["products"]
    countries = client.list_countries()["countries"]
    vax_bn = client.get_bottleneck_breakdown(modality="vaccine", group_by="segment")
    med_bn = client.get_bottleneck_breakdown(modality="medicine", group_by="segment")
    dx_bn = client.get_bottleneck_breakdown(modality="diagnostic", group_by="segment")
    bio_bn = client.get_bottleneck_breakdown(modality="biologic", group_by="segment")
    med_m6 = client.get_bottleneck_breakdown(modality="medicine", group_by="m6_scope")
    med_rp = client.get_bottleneck_breakdown(modality="medicine", group_by="regulatory_pathway")

    lines: list[str] = [
        f"# Access Lag Atlas — Complete Machine Reference ({DATASET_VERSION})",
        "",
        f"Canonical URL: {CANONICAL_URL}",
        f"Project contact: {CONTACT_EMAIL}",
        f"Repository: {REPO_URL}",
        f"DOI (all versions): https://doi.org/{DOI}",
        f"License: {DATA_LICENSE} (data) / MIT (code)",
        f"Epistemic Notice: {EPISTEMIC_NOTICE}",
        "",
        "## 1. Milestone Definitions & Vocabularies",
        "",
    ]
    for sec_name, sec_map in meth["methodology"].items():
        lines.append(f"### {sec_name}")
        for k, v in sec_map.items():
            lines.append(f"- **{k}**: {v}")
        lines.append("")

    lines.append("## 2. Ratified Decisions Ledger (DECISIONS.jsonl)")
    lines.append("")
    for d in meth["ratified_decisions"]:
        lines.append(
            f"- `{d['decision_id']}` ({d['date']}, Tier {d['tier']}, {d['status']}, scope={d['scope']}): "
            f"**{d['title']}** — {d['rule']}"
        )
    for d in meth["proposed_decisions"]:
        lines.append(f"- `{d['decision_id']}` ({d['date']}, {d['status']}, not yet ratified, scope={d['scope']}): **{d['title']}** — {d['rule']}")
    lines.append("")

    lines.append("## 3. Compiled Database Schema (12 Tables & 6 Epistemic Views)")
    lines.append("")
    for tname, cols in table_specs.items():
        col_list = ", ".join(f"`{c}` ({t})" for c, t in cols.items())
        lines.append(f"- **`{tname}`**: {table_descriptions[tname]}")
        lines.append(f"  - Columns: {col_list}")
    lines.append("")
    lines.append("### Pre-Built Epistemic Views (`atlas.sqlite` & `atlas.duckdb`)")
    lines.append("- `v_clean_lags`: Computed lags with `bound == ''` joined with product & country names. Safe for clean medians.")
    lines.append("- `v_bounded_or_excluded_lags`: Computed lags carrying `upper_bound`, `lower_bound`, `unknown_bound`, or `excluded`.")
    lines.append("- `v_open_lags`: Right-censored open lags (product type not yet introduced through latest WHO data).")
    lines.append("- `v_milestone_provenance`: Every milestone joined with `sources` (`source_url`, `archived_copy`, `source_sha256`).")
    lines.append("- `v_price_vs_lag`: `lag_prices` joined with product metadata and World Bank/Gavi `context_country`.")
    lines.append("- `v_regulatory_pathways`: Found M3 registrations tagged by `regulatory_pathway` with PQ-to-registration and Approval-to-registration lags.")
    lines.append("")

    lines.append(f"## 4. Tracked Product Catalog ({len(products)} Products Across 4 Modalities)")
    lines.append("")
    for p in products:
        lines.append(
            f"- `{p['product_id']}` ({p['modality']}, {p['therapeutic_area']}): **{p['display_name']}** "
            f"[{p['entity_granularity']}] — {p['specification']}; NRA of record: {p['nra_of_record'] or 'n/a'}."
        )
    lines.append("")

    lines.append(f"## 5. Tracked Countries & Register Forensics ({len(countries)} Countries Across Africa, Asia & Latin America)")
    lines.append("")
    for c in countries:
        lines.append(
            f"- `{c['iso3']}` (**{c['name']}**): Regulator={c['regulator']}; "
            f"register_date_meaning=`{c['register_date_meaning']}`; lapsed_dropped={c['register_lapsed_dropped']}; "
            f"WB={c.get('world_bank_income_group', '')}; Gavi={c.get('gavi_transition_phase', '')}; "
            f"Pop={c.get('population_total', '')}; Pop 0-14={c.get('population_0_14', '')}."
        )
    lines.append("")

    lines.append("## 6. Live Bottleneck Benchmarks (Clean Unbounded Medians)")
    lines.append("")
    lines.append("### Vaccines (First Introductions)")
    if "vaccine" in vax_bn["share_of_total_after_pq"]:
        sh = vax_bn["share_of_total_after_pq"]["vaccine"]
        lines.append(
            f"- Share of Total lag occurring AFTER WHO PQ (n={sh['pairs']}): "
            f"{int(round(sh['median_share_after_pq_low']*100))}%..{int(round(sh['median_share_after_pq_high']*100))}%"
        )
    for b in vax_bn["breakdown"]:
        lines.append(
            f"- Segment `{b['group']}`: clean n={b['clean_pairs']}, "
            f"median={b['median_low_months']}..{b['median_high_months']} mo, "
            f"bounded/excluded={b['bounded_or_excluded_count']} ({b['bound_breakdown']}), open={b['open_count']}"
        )
    lines.append("")

    lines.append(f"### Medicines ({len(countries)} Countries)")
    if "medicine" in med_bn["share_of_total_after_pq"]:
        sh = med_bn["share_of_total_after_pq"]["medicine"]
        lines.append(
            f"- Share of Total lag occurring AFTER WHO PQ (n={sh['pairs']}): "
            f"{int(round(sh['median_share_after_pq_low']*100))}%..{int(round(sh['median_share_after_pq_high']*100))}%"
        )
    for b in med_bn["breakdown"]:
        lines.append(
            f"- Segment `{b['group']}`: clean n={b['clean_pairs']}, "
            f"median={b['median_low_months']}..{b['median_high_months']} mo, "
            f"bounded/excluded={b['bounded_or_excluded_count']} ({b['bound_breakdown']})"
        )
    lines.append("- `E` and `Total` count national programmes only (DEC-2026-12-25-01); the other scopes are listed by `m6_scope` below.")
    lines.append("")

    def _fmt_med(row: dict[str, Any]) -> str:
        if not row.get("clean_pairs"):
            return "none (no clean pairs)"
        return f"{row['median_low_months']}..{row['median_high_months']} mo"

    lines.append(f"### Diagnostics ({len(countries)} Countries)")
    for b in dx_bn["breakdown"]:
        lines.append(
            f"- Segment `{b['group']}`: clean n={b['clean_pairs']}, "
            f"median={_fmt_med(b)}, "
            f"bounded/excluded={b['bounded_or_excluded_count']} ({b['bound_breakdown']})"
        )
    lines.append("- `E` and `Total` count national programmes only (DEC-2026-12-28-05); pilots and policy adoption are reported separately.")
    lines.append("")

    lines.append(f"### Biologics ({len(countries)} Countries)")
    for b in bio_bn["breakdown"]:
        lines.append(
            f"- Segment `{b['group']}`: clean n={b['clean_pairs']}, "
            f"median={_fmt_med(b)}, "
            f"bounded/excluded={b['bounded_or_excluded_count']} ({b['bound_breakdown']})"
        )
    lines.append("- `E` and `Total` count national programmes only (DEC-2026-12-28-04); policy adoption and pilots are reported separately.")
    lines.append("")

    lines.append("### Medicines Total Lag by `m6_scope`")
    for b in med_m6["breakdown"]:
        lines.append(
            f"- `{b['group']}`: clean n={b['clean_pairs']}, "
            f"median={_fmt_med(b)}, "
            f"bounded/excluded={b['bounded_or_excluded_count']} ({b['bound_breakdown']})"
        )
    lines.append("")

    lines.append("### Medicines Registration Lag by `regulatory_pathway`")
    for b in med_rp["breakdown"]:
        lines.append(
            f"- `{b['regulatory_pathway']}`: found={b['found_registrations']}, "
            f"PQ->reg clean n={b['pq_to_reg_clean_pairs']} (med {b['pq_to_reg_clean_median_low']}..{b['pq_to_reg_clean_median_high']} mo), "
            f"PQ->reg upper_bound n={b['pq_to_reg_upper_bound_pairs']} (med <= {b['pq_to_reg_upper_bound_median_low']} mo)"
        )
    lines.append("")

    lines.append("## 7. Canonical Query Examples")
    lines.append("")
    lines.append("`MEDIAN` and `ROUND_EVEN` work in DuckDB and in the `run_sql` tool; plain SQLite has neither.")
    lines.append("")
    lines.append("```sql")
    lines.append("-- 1. Headline clean Total lags by modality")
    lines.append("SELECT modality, COUNT(*) AS clean_n,")
    lines.append("       ROUND_EVEN(MEDIAN(lag_low_months), 1) AS med_lo,")
    lines.append("       ROUND_EVEN(MEDIAN(lag_high_months), 1) AS med_hi,")
    lines.append("       MIN(lag_low_months) AS min_lo, MAX(lag_high_months) AS max_hi")
    lines.append("FROM v_clean_lags")
    lines.append("WHERE segment = 'Total' AND (modality != 'vaccine' OR role = 'first_introduction')")
    lines.append("  AND (modality NOT IN ('medicine', 'diagnostic', 'biologic') OR m6_scope = 'national_programme')")
    lines.append("GROUP BY modality;")
    lines.append("")
    lines.append("-- 2. Trace the source of the Lenacapavir Kenya rollout date (M6)")
    lines.append("SELECT product_id, iso3, milestone_code, date, m6_scope, evidence, source_url, source_sha256")
    lines.append("FROM v_milestone_provenance")
    lines.append("WHERE product_id = 'len_inj' AND iso3 = 'KEN' AND milestone_code = 'M6';")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def generate_openapi_spec() -> dict[str, Any]:
    def qparam(name: str, desc: str, schema: dict[str, Any], required: bool = False) -> dict[str, Any]:
        return {"name": name, "in": "query", "required": required, "description": desc, "schema": schema}

    def pparam(name: str, desc: str) -> dict[str, Any]:
        return {"name": name, "in": "path", "required": True, "description": desc, "schema": {"type": "string"}}

    too_many = {"description": "More than 100 requests in a minute from one address (production API only)."}
    json_resp = {
        "200": {
            "description": "Epistemic JSON envelope with warnings, provenance, and build-aware citation.",
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/EpistemicEnvelope"}}},
        },
        "400": {"description": "Invalid query parameter.", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}},
        "404": {"description": "Requested product, country, or milestone not found.", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}},
        "429": too_many,
    }

    spec = {
        "openapi": "3.1.0",
        "info": {
            "title": "Access Lag Atlas API",
            "version": DATASET_VERSION,
            "summary": "Read-only REST and Streamable HTTP MCP API for global health access lags and unit prices. Every lag comes with its label, reason and source.",
            "description": EPISTEMIC_NOTICE,
            "license": {"name": DATA_LICENSE, "url": "https://creativecommons.org/licenses/by/4.0/"},
            "contact": {"name": "Access Lag Atlas Contributors", "url": REPO_URL, "email": CONTACT_EMAIL},
        },
        "servers": [
            {"url": CANONICAL_URL, "description": "Production Edge API"},
            {"url": "http://127.0.0.1:8787", "description": "Local `python3 -m atlas serve` instance"},
        ],
        "paths": {
            "/health": {
                "get": {
                    "operationId": "getHealth",
                    "summary": "Service health and active dataset version",
                    "responses": {"200": {"description": "Healthy response", "content": {"application/json": {"schema": {"type": "object"}}}}},
                }
            },
            "/llms.txt": {
                "get": {
                    "operationId": "getLlmsTxt",
                    "summary": "Concise AI-agent discovery file and epistemic contract",
                    "responses": {"200": {"description": "Markdown discovery index", "content": {"text/plain": {"schema": {"type": "string"}}}}},
                }
            },
            "/llms-full.txt": {
                "get": {
                    "operationId": "getLlmsFullTxt",
                    "summary": "Complete machine-readable Atlas reference manual",
                    "responses": {"200": {"description": "Full Markdown reference", "content": {"text/plain": {"schema": {"type": "string"}}}}},
                }
            },
            "/openapi.json": {
                "get": {
                    "operationId": "getOpenApi",
                    "summary": "OpenAPI 3.1.0 specification document",
                    "responses": {"200": {"description": "OpenAPI JSON", "content": {"application/json": {"schema": {"type": "object"}}}}},
                }
            },
            "/mcp": {
                "post": {
                    "operationId": "postMcp",
                    "summary": "Streamable HTTP Model Context Protocol (JSON-RPC 2.0) endpoint",
                    "description": (
                        "Supports server/discover, initialize, ping, tools/list, tools/call, resources/list, and resources/read, "
                        "for protocol 2026-07-28 (version in each request) and for 2025-03-26 (initialize handshake). "
                        "On the production API, SQL in one request may run for 5 seconds in all and a batch may hold 20 messages."
                    ),
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["jsonrpc", "method"],
                                    "properties": {
                                        "jsonrpc": {"type": "string", "const": "2.0"},
                                        "id": {"oneOf": [{"type": "string"}, {"type": "integer"}, {"type": "null"}]},
                                        "method": {"type": "string"},
                                        "params": {"type": "object"},
                                    },
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {"description": "JSON-RPC 2.0 response payload", "content": {"application/json": {"schema": {"type": "object"}}}},
                        "202": {"description": "Notification accepted"},
                        "429": too_many,
                    },
                }
            },
            "/v1/methodology": {
                "get": {
                    "operationId": "getMethodology",
                    "summary": "Epistemic methodology rules, vocabularies, bound algebra, and ratified ADRs",
                    "parameters": [qparam("topic", "Optional keyword filter across DECISIONS.jsonl", {"type": "string"})],
                    "responses": {"200": json_resp["200"]},
                }
            },
            "/v1/lags": {
                "get": {
                    "operationId": "queryLags",
                    "summary": "Lags across products and countries, each row with its label, and a median for one step",
                    "description": (
                        "The median uses only lags with no caveat and is returned only for one segment (Total is first approval "
                        "to rollout); with no segment the answer gives a median per segment. Vaccine medians count first "
                        "introductions unless role is given. A median for one country is withheld below 10 clean lags. "
                        "For one product in one country use /v1/pairs/{product}/{country}."
                    ),
                    "parameters": [
                        qparam("product_id", "Product id or name (e.g., r21, bdq, Bedaquiline, len_inj, xpert_mtb_rif, trastuzumab)", {"type": "string"}),
                        qparam("iso3", "ISO3 code or country name (e.g., KEN, Kenya, NGA, ZAF, IND, BRA)", {"type": "string"}),
                        qparam("modality", "Product modality", {"type": "string", "enum": ["vaccine", "medicine", "diagnostic", "biologic"]}),
                        qparam("segment", "Lag segment (e.g., Total, A, B, C, D, E, PQ_to_rollout, approval_to_registration, approval_to_delivery, registration_to_delivery)", {"type": "string"}),
                        qparam("role", "Country product role", {"type": "string", "enum": ["first_introduction", "switch", "addition", "not_introduced", "not_needed", "other_brand", "brand_unknown", "medicine_country", "diagnostic_country", "biologic_country"]}),
                        qparam("m6_scope", "Explicit M6 rollout scope", {"type": "string", "enum": ["national_programme", "ministry_pilot", "policy_adoption", "clinic_network_sample"]}),
                        qparam("therapeutic_area", "Therapeutic area (e.g., Malaria, HIV, TB, HPV, Pneumococcal, Rotavirus, Typhoid, Oncology, Diabetes)", {"type": "string"}),
                        qparam("gavi_transition_phase", "Gavi transition phase", {"type": "string", "enum": ["initial_self_financing", "preparatory_transition", "accelerated_transition", "not_eligible"]}),
                        qparam("include_bounded", "Return rows marked at most, at least, direction unknown or not counted, each with its label (they never enter the median)", {"type": "boolean", "default": True}),
                        qparam("include_open", "Include open right-censored lags in results list", {"type": "boolean", "default": False}),
                        qparam("include_rows", "Return row-level results alongside summary statistics", {"type": "boolean", "default": True}),
                        qparam("limit", "Maximum rows to return (1-500)", {"type": "integer", "minimum": 1, "maximum": 500, "default": 100}),
                    ],
                    "responses": json_resp,
                }
            },
            "/v1/bottlenecks": {
                "get": {
                    "operationId": "getBottleneckBreakdown",
                    "summary": "Medians of lags with no caveat by step, product, cohort, rollout type or registration route",
                    "description": "group_by=country returns counts but withholds the median of any country with fewer than 10 clean lags. Do not rank countries.",
                    "parameters": [
                        qparam("modality", "Modality filter", {"type": "string", "enum": ["vaccine", "medicine", "diagnostic", "biologic"]}),
                        qparam("group_by", "Grouping dimension", {"type": "string", "enum": ["segment", "product", "country", "cohort", "m6_scope", "regulatory_pathway"], "default": "segment"}),
                        qparam("product_id", "Optional product filter", {"type": "string"}),
                        qparam("iso3", "Optional ISO3 country filter", {"type": "string"}),
                        qparam("role", "Optional role filter", {"type": "string"}),
                        qparam("m6_scope", "Optional M6 scope filter. Without it, medicine medians by segment, country or cohort count national_programme only.", {"type": "string"}),
                    ],
                    "responses": json_resp,
                }
            },
            "/v1/products": {
                "get": {
                    "operationId": "listProducts",
                    "summary": "List all 36 tracked vaccines, medicines, diagnostics, and biologics",
                    "parameters": [qparam("modality", "Optional modality filter", {"type": "string", "enum": ["vaccine", "medicine", "diagnostic", "biologic"]})],
                    "responses": {"200": json_resp["200"]},
                }
            },
            "/v1/products/{product_id}": {
                "get": {
                    "operationId": "getProductDossier",
                    "summary": "Full product dossier (M1-M6 timelines, clean lag summary, and pricing)",
                    "parameters": [pparam("product_id", "Canonical product_id (e.g., r21, bdq, len_inj, xpert_mtb_rif, trastuzumab)")],
                    "responses": json_resp,
                }
            },
            "/v1/countries": {
                "get": {
                    "operationId": "listCountries",
                    "summary": "List all 42 tracked countries with regulator metadata and World Bank/Gavi context",
                    "responses": {"200": json_resp["200"]},
                }
            },
            "/v1/countries/{iso3}": {
                "get": {
                    "operationId": "getCountryDossier",
                    "summary": "Country dossier with register forensics, investment context, and all 36 product lags across 4 modalities",
                    "parameters": [pparam("iso3", "ISO-3166-1 alpha-3 code (e.g., KEN, NGA, ZAF, IND, BRA)")],
                    "responses": json_resp,
                }
            },
            "/v1/prices": {
                "get": {
                    "operationId": "getPriceVsLag",
                    "summary": "Annual unit prices (UNICEF/Global Fund) paired with product-country lags",
                    "parameters": [
                        qparam("product_id", "Optional product_id filter", {"type": "string"}),
                        qparam("iso3", "Optional ISO3 filter", {"type": "string"}),
                        qparam("modality", "Optional modality filter", {"type": "string", "enum": ["vaccine", "medicine", "diagnostic", "biologic"]}),
                    ],
                    "responses": json_resp,
                }
            },
            "/v1/findings": {
                "get": {
                    "operationId": "listFindings",
                    "summary": "Pre-computed reproducible headline findings table",
                    "parameters": [
                        qparam("modality", "Optional modality filter", {"type": "string", "enum": ["vaccine", "medicine", "diagnostic", "biologic"]}),
                        qparam("figure", "Optional figure name filter (e.g., total_M1_to_M6, approval_to_registration_M1_to_M3)", {"type": "string"}),
                    ],
                    "responses": {"200": json_resp["200"]},
                }
            },
            "/v1/pairs/{product}/{country}": {
                "get": {
                    "operationId": "getPair",
                    "summary": "One product in one country: the headline lag with its label, reason and rollout type, every dated step with its source, and a citation",
                    "description": "Start here for a question about one product in one country. Ids or names are accepted (bdq or Bedaquiline, KEN or Kenya).",
                    "parameters": [
                        pparam("product", "Product id or name (e.g., bdq, Bedaquiline, lenacapavir)"),
                        pparam("country", "ISO3 code or country name (e.g., KEN, Kenya)"),
                    ],
                    "responses": json_resp,
                }
            },
            "/v1/provenance/{product_id}/{milestone_code}": {
                "get": {
                    "operationId": "traceProvenance",
                    "summary": "Trace byte-level SHA-256 provenance, verbatim quote, and caveats for a milestone",
                    "parameters": [
                        pparam("product_id", "Canonical product_id"),
                        pparam("milestone_code", "Milestone code (M1, M2, M3, M4, M5, M6)"),
                        qparam("iso3", "Country ISO3 code (required for M3-M6; omitted for global M1/M2)", {"type": "string"}),
                    ],
                    "responses": json_resp,
                }
            },
            "/v1/citation": {
                "get": {
                    "operationId": "formatCitation",
                    "summary": "Generate build-aware scholarly or investment-memo citations",
                    "parameters": [
                        qparam("style", "Citation format", {"type": "string", "enum": ["all", "inline", "apa", "lancet_nature", "investment_memo_footnote", "bibtex"], "default": "all"}),
                        qparam("context", "Optional query context note to embed", {"type": "string"}),
                    ],
                    "responses": {"200": json_resp["200"]},
                }
            },
        },
        "components": {
            "schemas": {
                "EpistemicEnvelope": {
                    "type": "object",
                    "required": ["dataset_version", "license", "epistemic_notice", "warnings", "query", "citation"],
                    "properties": {
                        "dataset_version": {"type": "string"},
                        "license": {"type": "string"},
                        "epistemic_notice": {"type": "string"},
                        "warnings": {"type": "array", "items": {"type": "string"}},
                        "query": {"type": "object"},
                        "citation": {"type": "object"},
                    },
                    "additionalProperties": True,
                },
                "Error": {
                    "type": "object",
                    "required": ["error", "status"],
                    "properties": {
                        "error": {"type": "string"},
                        "status": {"type": "integer"},
                    },
                },
            }
        },
        "x-engine-version": __version__,
    }
    schemas = spec["components"]["schemas"]
    schemas.update(OUTPUTS)
    schemas["EpistemicEnvelope"]["properties"]["citation"] = citation
    schemas["CitationResponse"] = {"oneOf": [citation, {
        "type": "object", "required": ["dataset_version", "style", "citation"],
        "properties": {k: {"type": "string"} for k in ("dataset_version", "style", "citation")},
    }]}
    for path, name in (("/v1/lags", "query_lags"),
                       ("/v1/provenance/{product_id}/{milestone_code}", "trace_provenance"),
                       ("/v1/citation", "CitationResponse")):
        operation = spec["paths"][path]["get"]
        operation["responses"] = {**json_resp, "200": {
            "description": "Structured result with citation context",
            "content": {"application/json": {"schema": {"$ref": f"#/components/schemas/{name}"}}},
        }}
    return spec


def write_discovery_files(
    sqlite_path: pathlib.Path,
    table_specs: dict[str, dict[str, str]],
    table_descriptions: dict[str, str],
    out_dir: pathlib.Path = DIST,
) -> None:
    client = AtlasClient(sqlite_path)
    raw = (out_dir / "atlas_bundle.json").read_bytes()
    bundle = json.loads(raw)
    identity = {"engine_version": bundle["engine_version"], "dataset_version": bundle["dataset_version"],
                "built_at_utc": bundle["built_at_utc"], "bundle_sha256": hashlib.sha256(raw).hexdigest(),
                "release_match": bundle.get("release_match", "unverified"), "doi_scope": "concept"}
    build_note = "\n\nBuild identity `" + json.dumps(identity) + "`\n"
    spec = generate_openapi_spec()
    spec["x-atlas-build"] = identity
    # The hosted MCP endpoint serves these tool definitions, so it describes the tools as the local server does.
    from atlas.mcp_server import MCP_TOOLS, SERVER_INSTRUCTIONS
    spec["x-mcp"] = {"instructions": SERVER_INSTRUCTIONS,
                     "tools": [{k: v for k, v in tool.items() if k != "outputSchema"} for tool in MCP_TOOLS]}
    (out_dir / "llms.txt").write_text(generate_llms_txt(client) + build_note, encoding="utf-8")
    (out_dir / "llms-full.txt").write_text(
        generate_llms_full_txt(client, table_specs, table_descriptions) + build_note,
        encoding="utf-8",
    )
    (out_dir / "openapi.json").write_text(
        json.dumps(spec, indent=2) + "\n",
        encoding="utf-8",
    )
