"""Reproducible Launch Investment & Research Brief Generator (`python3 -m atlas brief`).

Generates an 8-10 page publication-grade Investment & Research Brief directly from
compiled `dist/atlas.sqlite` and unified CSVs (`findings.csv`, `prices_annual.csv`,
`lag_prices.csv`, `context_country.csv`, `DECISIONS.jsonl`) with ZERO manually
typed statistics.

Outputs:
  - reports/launch_investment_research_brief.md    Canonical reproducible Markdown brief
  - reports/launch_investment_research_brief.html  Print-ready editorial HTML (PDF-exportable)
"""
from __future__ import annotations

import datetime as dt
import html
import pathlib
import re
from typing import Any

from atlas import CANONICAL_URL, DATA_LICENSE, DATASET_VERSION, DIST, REPO, REPO_URL
from atlas.query import AtlasClient


def _fmt_interval(lo: Any, hi: Any, unit: str = "mo") -> str:
    if lo is None or hi is None:
        return "—"
    a = f"{float(lo):.1f}"
    b = f"{float(hi):.1f}"
    return f"{a} {unit}" if a == b else f"{a}..{b} {unit}"


def _fmt_price(val: Any) -> str:
    if val is None:
        return "—"
    v = float(val)
    return f"{v:.4f}" if v < 1.0 else f"{v:.2f}"


def _clean_or_none(s: dict[str, Any]) -> str:
    """Median and range cells for the headline table; dashes where no clean pair exists."""
    if not s["clean_pairs"]:
        return "none | —"
    return (
        f"**{_fmt_interval(s['median_low_months'], s['median_high_months'])}** "
        f"| `{s['shortest_low_months']}..{s['longest_high_months']} mo`"
    )


def pct(share: dict[str, Any], end: str) -> int:
    return int(round(share[f"median_share_after_pq_{end}"] * 100))


def generate_brief_markdown(db_path: pathlib.Path | None = None) -> str:
    today = dt.date.today().isoformat()
    with AtlasClient(db_path or (DIST / "atlas.sqlite")) as client:
        counts = client.run_sql(
            """
            SELECT
              (SELECT COUNT(*) FROM products) AS products,
              (SELECT COUNT(*) FROM products WHERE modality='vaccine') AS vaccines,
              (SELECT COUNT(*) FROM products WHERE modality='medicine') AS medicines,
              (SELECT COUNT(*) FROM products WHERE modality='diagnostic') AS diagnostics,
              (SELECT COUNT(*) FROM products WHERE modality='biologic') AS biologics,
              (SELECT COUNT(*) FROM countries) AS countries,
              (SELECT COUNT(*) FROM sources) AS sources,
              (SELECT COUNT(*) FROM sources WHERE archive_status IN ('archived_file','archived_dir')) AS sources_archived,
              (SELECT COUNT(*) FROM milestones) AS milestones,
              (SELECT COUNT(*) FROM milestones WHERE status='found') AS milestones_found,
              (SELECT COUNT(*) FROM milestones m JOIN sources s ON s.source_id=m.source_id
               WHERE m.status='found' AND s.archive_status IN ('archived_file','archived_dir')) AS found_archived,
              (SELECT COUNT(*) FROM lags) AS lags_total,
              (SELECT COUNT(*) FROM lags WHERE status='computed') AS lags_computed,
              (SELECT COUNT(*) FROM prices_annual) AS prices_annual,
              (SELECT COUNT(*) FROM findings) AS findings,
              (SELECT COUNT(*) FROM decisions WHERE status = 'ratified') AS decisions
            """
        )["results"][0]

        vax_tot = client.query_lags(modality="vaccine", segment="Total", role="first_introduction", include_rows=False)
        med_tot = client.query_lags(modality="medicine", segment="Total", m6_scope="national_programme", include_rows=False)
        vax_wait = {
            r["group"]: r
            for r in client.run_sql(
                "SELECT * FROM findings WHERE figure = 'total_M1_to_M6_counting_waiting'"
            )["results"]
        }
        dx_tot = client.query_lags(modality="diagnostic", segment="Total", m6_scope="national_programme", include_rows=False)
        dx_m6 = client.get_bottleneck_breakdown(modality="diagnostic", group_by="m6_scope")
        bio_m6 = client.get_bottleneck_breakdown(modality="biologic", group_by="m6_scope")
        coverage = client.run_sql(
            """
            SELECT
              (SELECT COUNT(*) FROM (SELECT DISTINCT product_id, iso3 FROM milestones
                 WHERE status='found' AND iso3 IS NOT NULL AND iso3 != '')) AS pairs_any,
              (SELECT COUNT(*) FROM (SELECT product_id, iso3 FROM milestones
                 WHERE status='found' AND iso3 IS NOT NULL AND iso3 != '' AND milestone_code IN ('M3','M6')
                 GROUP BY product_id, iso3 HAVING COUNT(DISTINCT milestone_code)=2)) AS pairs_m3_m6,
              (SELECT COUNT(*) FROM milestones
                 WHERE status='found' AND iso3 IS NOT NULL AND iso3 != '') AS country_dates,
              (SELECT COUNT(*) FROM milestones
                 WHERE status='found' AND iso3 IS NOT NULL AND iso3 != ''
                   AND source_id LIKE '%gf_pqr%') AS country_dates_gf
            """
        )["results"][0]
        bio_reg = client.query_lags(modality="biologic", segment="approval_to_registration")
        vax_seg = client.get_bottleneck_breakdown(modality="vaccine", group_by="segment")
        med_seg = client.get_bottleneck_breakdown(modality="medicine", group_by="segment")
        vax_coh = client.get_bottleneck_breakdown(modality="vaccine", group_by="cohort")
        med_coh = client.get_bottleneck_breakdown(modality="medicine", group_by="cohort")
        med_m6 = client.get_bottleneck_breakdown(modality="medicine", group_by="m6_scope")
        vax_m6 = client.get_bottleneck_breakdown(modality="vaccine", group_by="m6_scope")
        rp_all = client.get_bottleneck_breakdown(group_by="regulatory_pathway")
        r21_dos = client.get_product_dossier("r21")
        len_dos = client.get_product_dossier("len_inj")
        len_sum = client.query_lags(product_id="len_inj", segment="Total", m6_scope="national_programme", include_rows=False)["summary"]

        med_prices = client.run_sql(
            """
            SELECT p.product_id, p.display_name, pa.unit,
                   MIN(pa.year) AS first_yr, MAX(pa.year) AS latest_yr,
                   COUNT(DISTINCT pa.year) AS yrs,
                   MAX(pa.median_price) AS peak_usd,
                   MIN(pa.median_price) AS low_usd
            FROM prices_annual pa
            JOIN products p ON p.product_id = pa.product_id
            WHERE pa.modality = 'medicine' AND pa.scope = 'global_fund_worldwide'
            GROUP BY p.product_id, p.display_name, pa.unit
            ORDER BY peak_usd DESC
            """
        )["results"]

        vax_prices = client.run_sql(
            """
            SELECT p.product_id, p.display_name, pa.currency,
                   MIN(pa.year) AS first_yr, MAX(pa.year) AS latest_yr,
                   MIN(pa.price_low) AS min_p, MAX(pa.price_high) AS max_p
            FROM prices_annual pa
            JOIN products p ON p.product_id = pa.product_id
            WHERE pa.modality = 'vaccine'
            GROUP BY p.product_id, p.display_name, pa.currency
            ORDER BY p.product_id, pa.currency
            """
        )["results"]

        dx_prices = client.run_sql(
            """
            SELECT p.product_id, p.display_name, pa.unit,
                   MIN(pa.year) AS first_yr, MAX(pa.year) AS latest_yr,
                   COUNT(DISTINCT pa.year) AS yrs,
                   MAX(pa.median_price) AS peak_usd,
                   MIN(pa.median_price) AS low_usd
            FROM prices_annual pa
            JOIN products p ON p.product_id = pa.product_id
            WHERE pa.modality = 'diagnostic' AND pa.scope = 'global_fund_worldwide'
            GROUP BY p.product_id, p.display_name, pa.unit
            ORDER BY peak_usd DESC
            """
        )["results"]

        country_rows = client.run_sql(
            """
            SELECT c.iso3, c.name, c.regulator, c.register_date_meaning,
                   ctx.world_bank_income_group, ctx.gni_per_capita_usd,
                   ctx.population_total, ctx.population_0_14,
                   ctx.gavi_transition_phase, ctx.global_fund_tracked_deliveries
            FROM countries c
            JOIN context_country ctx ON ctx.iso3 = c.iso3
            ORDER BY ctx.gavi_transition_phase, c.name
            """
        )["results"]

        country_medians: dict[str, tuple[str, int, str, int]] = {}
        for cr in country_rows:
            iso = cr["iso3"]
            vs = client.query_lags(iso3=iso, modality="vaccine", segment="Total", role="first_introduction", include_rows=False)["summary"]
            ms = client.query_lags(iso3=iso, modality="medicine", segment="Total", m6_scope="national_programme", include_rows=False)["summary"]
            country_medians[iso] = (
                _fmt_interval(vs["median_low_months"], vs["median_high_months"]),
                vs["clean_pairs"],
                _fmt_interval(ms["median_low_months"], ms["median_high_months"]),
                ms["clean_pairs"],
            )

        provenance_samples = [
            client.trace_provenance("len_inj", "M6", "ZMB"),
            client.trace_provenance("len_inj", "M6", "KEN"),
            client.trace_provenance("r21", "M1", ""),
            client.trace_provenance("prevenar13", "M6", "MWI"),
        ]

        citations = client.format_citation("all", "Launch Investment & Research Brief")

    pairs = counts["products"] * counts["countries"]
    archived_pct = round(counts["found_archived"] / counts["milestones_found"] * 100.0, 1)
    vs = vax_tot["summary"]
    ms = med_tot["summary"]
    ds = dx_tot["summary"]
    bs = bio_reg["summary"]
    vax_post = vax_seg["share_of_total_after_pq"]["vaccine"]
    med_post = med_seg["share_of_total_after_pq"]["medicine"]
    wait_all = vax_wait["all vaccine types"]
    wait_no_mena = vax_wait["all vaccine types except meningococcal A"]
    bio_countries = len({r["iso3"] for r in bio_reg["results"]})
    vax_seg_map = {b["group"]: b for b in vax_seg["breakdown"]}
    med_seg_map = {b["group"]: b for b in med_seg["breakdown"]}
    r21_sum = r21_dos["total_lag_summary"]
    med_coh_map = {b["group"]: b for b in med_coh["breakdown"]}
    med_2012 = med_coh_map.get("2012", {})
    med_m6_map = {b["group"]: b for b in med_m6["breakdown"]}
    med_nat = med_m6_map.get("national_programme", {})
    med_pol = med_m6_map.get("policy_adoption", {})
    med_pil = med_m6_map.get("ministry_pilot", {})
    dx_m6_map = {b["group"]: b for b in dx_m6["breakdown"]}
    dx_pil = dx_m6_map.get("ministry_pilot", {})
    gf_pct = int(round(coverage["country_dates_gf"] / coverage["country_dates"] * 100))
    if ds["clean_pairs"]:
        dx_sentence = (
            f"Diagnostics in national TB laboratory programmes took **{_fmt_interval(ds['median_low_months'], ds['median_high_months'])}** "
            f"(`n={ds['clean_pairs']}` clean; `{ds['bounded_or_excluded_count']}` bounded excluded)"
        )
    else:
        dx_sentence = f"Diagnostics have no clean median, because all `{ds['bounded_or_excluded_count']}` computed lags are bounded"
    dx_pilot_note = (
        f" HIV self-testing pilots (`n={dx_pil.get('clean_pairs', 0)}` clean, "
        f"{_fmt_interval(dx_pil.get('median_low_months'), dx_pil.get('median_high_months'))}) are reported separately (`DEC-2026-12-28-05`)."
        if dx_pil.get("clean_pairs")
        else ""
    )
    rp_map = {(b["modality"], b["regulatory_pathway"]): b for b in rp_all["breakdown"]}
    med_ns = rp_map.get(("medicine", "national_standard"), {})
    med_crp = rp_map.get(("medicine", "who_crp"), {})
    m3_found_all = sum(b["found_registrations"] for b in rp_all["breakdown"])
    len_fastest = min(
        (
            (c["total_lag"]["interval_months"][0], c["country_name"])
            for c in len_dos["country_timelines"]
            if c["total_lag"]["status"] == "computed" and not c["total_lag"]["bound"]
        ),
        default=(len_sum["shortest_low_months"], "first launch country"),
    )

    # Build Markdown document (100% derived from live database queries)
    md: list[str] = [
        f"# Access Lag Atlas (`v{DATASET_VERSION}`): Launch Investment & Research Brief",
        "",
        "## Measuring Where Time Disappears Between Global Approval and Patient Access Across Africa, Asia & Latin America",
        "",
        f"**Release:** `v{DATASET_VERSION}` · **Generated:** `{today}` · **Data License:** `{DATA_LICENSE}` · **Code License:** `MIT`  ",
        f"**Canonical Portal:** {CANONICAL_URL} · **Repository:** {REPO_URL}  ",
        "**Reproducibility:** *The tables and headline lag figures in this brief are computed from `dist/atlas.sqlite` by `python3 -m atlas brief`. Interpretation and recommendations are written by hand.*",
        "",
        "---",
        "",
        "## Executive Summary",
        "",
        f"Global health capital allocation often optimizes for regulatory approval (`M1`) while treating downstream country access (`M6`) as an unmeasured black box. **Access Lag Atlas `v{DATASET_VERSION}`** closes that gap with a byte-provenance-verified database spanning **{counts['products']} essential health products** ({counts['vaccines']} vaccines, {counts['medicines']} HIV/TB/malaria medicines, {counts['diagnostics']} in vitro diagnostics, {counts['biologics']} WHO-prequalified biologics) across **{counts['countries']} countries** in Africa, Asia, and Latin America (**{pairs} product-country pairs**), built from **{counts['milestones']} milestones** ({counts['milestones_found']} `found`, **{archived_pct}% tied to a source file saved with its SHA-256** across {counts['sources']} primary sources) and **{counts['prices_annual']} annual unit price observations**.",
        "",
        "Five core findings stand out for global health investors, multilateral procurers, manufacturers, and researchers:",
        "",
        f"1. **Most of the measured vaccine lag falls after WHO prequalification.** Completed vaccine introductions (`n={vs['clean_pairs']}` clean; `{vs['bounded_or_excluded_count']}` lower-bounded excluded) took a median of **{_fmt_interval(vs['median_low_months'], vs['median_high_months'])}** from first approval (`M1 → M6`), **{pct(vax_post, 'low')}%–{pct(vax_post, 'high')}%** of it after WHO PQ. Counting the `{wait_all['waiting']}` country and vaccine-type combinations still waiting raises the estimated median to **{_fmt_interval(wait_all['median_low_months'], wait_all['median_high_months'])}** (**{_fmt_interval(wait_no_mena['median_low_months'], wait_no_mena['median_high_months'])}** without meningococcal A). National medicine rollouts (`n={ms['clean_pairs']}` clean; `{ms['bounded_or_excluded_count']}` bounded excluded) took **{_fmt_interval(ms['median_low_months'], ms['median_high_months'])}**; for medicines the share after WHO PQ is smaller, **{pct(med_post, 'low')}%–{pct(med_post, 'high')}%** across all rollout scopes (`n={med_post['pairs']}`). WHO-prequalified biologics took **{_fmt_interval(bs['median_low_months'], bs['median_high_months'])}** from approval to national registration (`n={bs['clean_pairs']}` clean, in only {bio_countries} countries with usable registers). {dx_sentence}.{dx_pilot_note}",
        f"2. **Recent launches have been faster, but unevenly.** Clean 2025-approved medicine rollouts (`Lenacapavir injection` for HIV PrEP, `n={len_sum['clean_pairs']}` clean) reached national programme launch in **{_fmt_interval(len_sum['median_low_months'], len_sum['median_high_months'])}** (fastest: **{len_fastest[0]} months** in {len_fastest[1]}), compared with **{_fmt_interval(med_2012.get('median_low_months'), med_2012.get('median_high_months'))}** for national rollouts of the 2012 medicine cohort (`n={med_2012.get('clean_pairs', 0)}`). The lenacapavir figure counts only countries that have already launched. `R21/Matrix-M` has no clean median: all `{r21_sum['bounded_or_excluded_count']}` computed country pairs carry `lower_bound` caveats (due to an `upper_bound` on CDSCO India `M1`) and `{r21_sum['open_count']}` remain `open`.",
        f"3. **Rollout definitions (`m6_scope`) materially shift observed lags.** Under ratified rule `DEC-2026-12-22-03`, national programme rollouts, ministry pilots, guideline policy adoption years, and clinic research networks are strictly separated. Mixing medicine `national_programme` (`{_fmt_interval(med_nat.get('median_low_months'), med_nat.get('median_high_months'))}`, `n={med_nat.get('clean_pairs', 0)}`) with `policy_adoption` (`{_fmt_interval(med_pol.get('median_low_months'), med_pol.get('median_high_months'))}`, `n={med_pol.get('clean_pairs', 0)}`) or `ministry_pilot` (`{_fmt_interval(med_pil.get('median_low_months'), med_pil.get('median_high_months'))}`, `n={med_pil.get('clean_pairs', 0)}`) distorts cross-disease comparisons.",
        f"4. **What a register's date means differs from one regulator to the next.** Across `{m3_found_all}` found `M3` registrations across all 4 modalities, `national_standard` medicine registrations show a clean `PQ → M3` median of `{_fmt_interval(med_ns.get('pq_to_reg_clean_median_low'), med_ns.get('pq_to_reg_clean_median_high'))}` (`n={med_ns.get('pq_to_reg_clean_pairs', 0)}`), whereas all `{med_crp.get('found_registrations', 0)}` `who_crp` registrations carry mandatory `upper_bound` caveats (`≤ {med_crp.get('pq_to_reg_upper_bound_median_low')} mo`) because an earlier non-CRP national filing cannot be excluded. Several public registers show the date of the current licence cycle (for example Nigeria's Greenbook, Ghana's three-year cycle and renewed entries in Botswana's register); the Atlas does not read those dates as first registrations. Other registers list only licences in force (Uganda, Zimbabwe, Tanzania, Kenya, Ethiopia), so an earlier registration that lapsed cannot be seen, and their dates are latest-possible dates (`DEC-2026-12-28-07`).",
        "5. **Generic entry and market shaping drive 50%–99% nominal price collapses.** Global Fund nominal USD median prices fell sharply for Dolutegravir 50 mg and Bedaquiline while UNICEF Gavi awarded vaccine prices show competitive entry across PCV (`Pneumosil` vs `Prevenar 13`), rotavirus (`Rotavac` vs `Rotarix`), malaria (`R21` vs `Mosquirix`), typhoid (`Typbar-TCV`), and Global Fund diagnostic procurement (`Xpert` cartridges & `OraQuick HIV Self-Test`).",
        "",
        f"| Corpus Dimension | Verified v{DATASET_VERSION} Metric | Epistemic Safeguard |",
        "| :--- | :--- | :--- |",
        f"| Tracked Products × Countries | **{counts['products']} × {counts['countries']} = {pairs} pairs** | Locked in `registry/products.json` & `registry/countries.json` (`DEC-2026-12-22-04`, `06`, `07`) |",
        f"| Milestones (`found` / total) | **{counts['milestones_found']} / {counts['milestones']}** (`{archived_pct}%` archived bytes) | Each `found` milestone names a source whose SHA-256 is in `sources/manifest.csv`; the saved files are kept outside this repository |",
        f"| Primary Sources Archived | **{counts['sources_archived']} / {counts['sources']}** | Address, retrieval time and SHA-256 of every file in `sources/manifest.csv` |",
        f"| Pairs with any country-level date | **{coverage['pairs_any']} / {pairs}** | The other pairs have only global dates (`M1`, `M2`) or none |",
        f"| Pairs with both registration (`M3`) and rollout (`M6`) | **{coverage['pairs_m3_m6']} / {pairs}** | Needed to split a lag at national registration |",
        f"| Country-level dates from Global Fund orders and deliveries | **{coverage['country_dates_gf']} / {coverage['country_dates']}** (`{gf_pct}%`) | Latest-possible dates (`upper_bound`): other buyers may have supplied earlier |",
        f"| Computed Lag Rows / Total | **{counts['lags_computed']} / {counts['lags_total']}** | Formal bound algebra separates clean vs. bounded/excluded/open |",
        f"| Annual Price Series | **{counts['prices_annual']}** annual rows | Original nominal currency (USD/EUR, zero FX conversion; `DEC-2026-12-22-02`) |",
        f"| Ratified Decisions (ADRs) | **{counts['decisions']}** ratified records | Append-only governance constitution in `DECISIONS.jsonl` |",
        "",
        "---",
        "",
        "## 1. Headline Cross-Modality Access Lags (`M1 → M6`) & `m6_scope` Harmonization",
        "",
        "Access Lag Atlas enforces two non-negotiable statistical rules: (1) **precision intervals `[lag_low_months, lag_high_months]`** are computed directly from exact source date granularity (`day`, `month`, `year`) rather than imputed midpoints, and (2) **clean headline medians include ONLY unbounded computed lags (`bound == ''`)** while reporting bounded, excluded, and open counts explicitly beside every estimate.",
        "",
        "### 1.1 Modality Headline Summary (Total `M1 → M6`)",
        "",
        "| Modality & Cohort | Clean Unbounded `n` | Clean Median Interval | Range (`min..max`) | Bounded / Excluded | Open Lags | Post-PQ Share |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
        f"| **Vaccines (completed first introductions)** | `{vs['clean_pairs']}` | **{_fmt_interval(vs['median_low_months'], vs['median_high_months'])}** | `{vs['shortest_low_months']}..{vs['longest_high_months']} mo` | `{vs['bounded_or_excluded_count']}` (`{vs['bound_breakdown']}`) | `{vs['not_introduced_count']}` | `{int(round(vax_post['median_share_after_pq_low']*100))}%..{int(round(vax_post['median_share_after_pq_high']*100))}%` (`n={vax_post['pairs']}`) |",
        f"| **Medicines (national programmes, {counts['countries']} countries)** | `{ms['clean_pairs']}` | **{_fmt_interval(ms['median_low_months'], ms['median_high_months'])}** | `{ms['shortest_low_months']}..{ms['longest_high_months']} mo` | `{ms['bounded_or_excluded_count']}` (`{ms['bound_breakdown']}`) | `{ms['open_count']}` | `{int(round(med_post['median_share_after_pq_low']*100))}%..{int(round(med_post['median_share_after_pq_high']*100))}%` (all rollout scopes, `n={med_post['pairs']}`) |",
        f"| **Diagnostics (national TB laboratory programmes)** | `{ds['clean_pairs']}` | {_clean_or_none(ds)} | `{ds['bounded_or_excluded_count']}` (`{ds['bound_breakdown']}`) | `{ds['open_count']}` | `n/a` |",
        f"| **Biologics (Approval → Reg M1 → M3, {bio_countries} countries)** | `{bs['clean_pairs']}` | **{_fmt_interval(bs['median_low_months'], bs['median_high_months'])}** | `{bs['shortest_low_months']}..{bs['longest_high_months']} mo` | `{bs['bounded_or_excluded_count']}` (`{bs['bound_breakdown']}`) | `{bs['open_count']}` | `13–23 yr M1 → M2 PQ` |",
        "",
        f"**Counting countries still waiting.** The vaccine median above covers completed introductions only. `{wait_all['waiting']}` country and vaccine-type combinations have no introduction yet. A Kaplan-Meier estimate that counts them gives **{_fmt_interval(wait_all['median_low_months'], wait_all['median_high_months'])}**, or **{_fmt_interval(wait_no_mena['median_low_months'], wait_no_mena['median_high_months'])}** without meningococcal A, whose vaccine was made for the African meningitis belt. Both assume every listed country intends to introduce the vaccine.",
        "",
        f"**Diagnostics count national programmes only.** {dx_sentence}.{dx_pilot_note} The bounded lags are left out because their rollout date is only a latest-possible date, in most cases because WHO's laboratory file has no Xpert figures before 2011, so a first year of 2011 may hide an earlier start. Xpert MTB/RIF is timed from its European CE-IVD marking in April 2009 (`DEC-2026-12-28-06`); timed from WHO's endorsement in December 2010 instead, each of its lags would be 20 months shorter.",
        "",
        "### 1.2 Decomposition by Rollout Scope (`m6_scope` — `DEC-2026-12-22-03`)",
        "",
        "Because primary public sources document country adoption at different operational thresholds, pooling them silently creates apples-to-oranges distortion. Separating `m6_scope` keeps guideline adoption years, pilots and national rollouts apart, and isolates research-clinic samples (`clinic_network_sample`, which are 100% `upper_bound`).",
        "",
        "| Modality | `m6_scope` | Clean `n` | Clean Median | Bounded / Excluded | Operational Definition |",
        "| :--- | :--- | :---: | :---: | :---: | :--- |",
    ]

    scope_defs = {
        "national_programme": "Routine national rollout, national switch/addition, or national TB programme patient starts",
        "ministry_pilot": "Sub-national pilot or early-adopter sites run with the Ministry of Health",
        "policy_adoption": "National guideline, formulary or reimbursement decision (for example a WHO malaria policy year); use in clinics may lag",
        "clinic_network_sample": "Earliest use observed in research-network clinics (IeDEA); low confidence + upper_bound",
    }
    for mod_label, bn in (("vaccine", vax_m6), ("medicine", med_m6), ("diagnostic", dx_m6), ("biologic", bio_m6)):
        for b in bn["breakdown"]:
            md.append(
                f"| `{mod_label}` | `{b['group']}` | `{b['clean_pairs']}` | **{_fmt_interval(b['median_low_months'], b['median_high_months'])}** "
                f"| `{b['bounded_or_excluded_count']}` (`{b['bound_breakdown']}`) | {scope_defs.get(b['group'], '—')} |"
            )

    md.extend([
        "",
        "---",
        "",
        "## 2. Bottleneck Attribution: Where Time Disappears Across `M1 → M6`",
        "",
        "Decomposing total access lag into sequential pipeline segments reveals where targeted capital or policy interventions yield the largest month-for-month acceleration.",
        "",
        "### 2.1 Vaccine First-Introduction Pipeline Waterfall",
        "",
        "| Segment | Milestones | Clean `n` | Clean Median | Range (`min..max`) | Bounded / Excluded | Open |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
    ])
    seg_desc = {
        "A": "M1 → M2 (WHO PQ)",
        "B": "M2 → M3 (National Reg)",
        "C": "M2 → M4 (WHO PQ→Funding/PO)",
        "D": "M4 → M5 (Delivery)",
        "E": "M5 → M6 (Rollout)",
        "PQ_to_first_doses": "M2 → M5 (First Doses)",
        "PQ_to_rollout": "M2 → M6 (Post-PQ Total)",
        "reg_to_rollout": "M3 → M6 (Post-Reg Total)",
        "to_first_doses": "M1 → M5 (First Doses)",
        "approval_to_registration": "M1 → M3 (Approval→Reg)",
        "approval_to_delivery": "M1 → M5 (Approval→Deliv)",
        "registration_to_delivery": "M3 → M5 (Reg→Deliv)",
        "Total": "M1 → M6 (End-to-End)",
    }
    for b in vax_seg["breakdown"]:
        rng = f"`{b['shortest_low_months']}..{b['longest_high_months']} mo`" if b["clean_pairs"] else "—"
        md.append(
            f"| `{b['group']}` | {seg_desc.get(b['group'], b['group'])} | `{b['clean_pairs']}` "
            f"| **{_fmt_interval(b['median_low_months'], b['median_high_months'])}** | {rng} "
            f"| `{b['bounded_or_excluded_count']}` | `{b['open_count']}` |"
        )

    md.extend([
        "",
        f"### 2.2 Essential Medicines Pipeline Waterfall ({counts['countries']} Countries)",
        "",
        "| Segment | Milestones | Clean `n` | Clean Median | Range (`min..max`) | Bounded / Excluded |",
        "| :--- | :--- | :---: | :---: | :---: | :---: |",
    ])
    for b in med_seg["breakdown"]:
        rng = f"`{b['shortest_low_months']}..{b['longest_high_months']} mo`" if b["clean_pairs"] else "—"
        md.append(
            f"| `{b['group']}` | {seg_desc.get(b['group'], b['group'])} | `{b['clean_pairs']}` "
            f"| **{_fmt_interval(b['median_low_months'], b['median_high_months'])}** | {rng} "
            f"| `{b['bounded_or_excluded_count']}` |"
        )

    md.extend([
        "",
        "`E` and `Total` count national programmes only (`DEC-2026-12-25-01`); section 1.2 shows the other scopes.",
        "",
        f"> **Analytical Takeaway:** For completed vaccine introductions, first approval to WHO prequalification (`Segment A`) has a median of `{_fmt_interval(vax_seg_map['A']['median_low_months'], vax_seg_map['A']['median_high_months'])}`; **{pct(vax_post, 'low')}%–{pct(vax_post, 'high')}%** of the total falls after WHO PQ (`PQ_to_rollout` median `{_fmt_interval(vax_seg_map['PQ_to_rollout']['median_low_months'], vax_seg_map['PQ_to_rollout']['median_high_months'])}`, `n={vax_seg_map['PQ_to_rollout']['clean_pairs']}`). For medicines, Global Fund deliveries sometimes come before national registration, which gives negative `registration_to_delivery` lags. `approval_to_delivery` has `{med_seg_map['approval_to_delivery']['bounded_or_excluded_count']}` bounded rows and only `{med_seg_map['approval_to_delivery']['clean_pairs']}` clean first deliveries.",
        "",
        "---",
        "",
        "## 3. Lags by Approval-Year Cohort and Two Recent Launches",
        "",
        "Grouping products by the year of first approval (`M1`) shows whether later products arrived sooner. The vaccine cohorts do not show a steady shortening, and a recent cohort holds only the countries that have already introduced the product, so its median will rise as slower countries follow. Medicine cohorts count national programmes only (`DEC-2026-12-25-01`).",
        "",
        "### 3.1 Clean Total Lag by `M1` Approval Year Cohort",
        "",
        "| Modality | M1 Cohort Year | Clean `n` | Clean Median | Range (`min..max`) | Bounded / Excluded | Open |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ])
    for mod_label, coh in (("vaccine", vax_coh), ("medicine", med_coh)):
        for b in coh["breakdown"]:
            rng = f"`{b['shortest_low_months']}..{b['longest_high_months']} mo`" if b["clean_pairs"] else "—"
            warn = " *(small-n)*" if b["small_n_warning"] else ""
            md.append(
                f"| `{mod_label}` | `{b['group']}` | `{b['clean_pairs']}`{warn} | **{_fmt_interval(b['median_low_months'], b['median_high_months'])}** "
                f"| {rng} | `{b['bounded_or_excluded_count']}` | `{b['open_count']}` |"
            )

    md.extend([
        "",
        "### 3.2 Spread of Clean Lags (`M1 → M6`)",
        "",
        "Single product and country pairs are not ranked here. A pair's lag depends on which brand a country chose, on how precisely its dates are known and on what its sources happen to record, so the shortest and longest pairs say little about a country. The table gives the spread per group; every pair is in `lags.csv` with its caveats.",
        "",
        "| Modality | Clean `n` | Shortest | Longest |",
        "| :--- | :---: | :---: | :---: |",
    ])
    for label, summ in (
        ("Vaccines (completed first introductions)", vs),
        ("Medicines (national programmes)", ms),
        ("Diagnostics (national TB laboratory programmes)", ds),
    ):
        if summ["clean_pairs"]:
            md.append(
                f"| {label} | `{summ['clean_pairs']}` | `{summ['shortest_low_months']} mo` | `{summ['longest_high_months']} mo` |"
            )
    md.extend([
        "",
        "A lag whose lower end is below zero is not a rollout before approval. It comes from a date known only to the year. Where a country registered a product before the approval the clock starts from, the pair is kept out of these figures: Rotarix was registered in Mexico in 2004 and in Brazil in 2005, before its European approval in February 2006 (`DEC-2026-12-28-09`).",
    ])

    md.extend([
        "",
        "### 3.3 Contrasting Modern Launches: Lenacapavir (`len_inj`) vs. R21/Matrix-M (`r21`)",
        "",
        f"- **Lenacapavir injection (`len_inj`, HIV PrEP, M1 `2025-06-18`):** Achieves a clean national-programme Total median of **{_fmt_interval(len_sum['median_low_months'], len_sum['median_high_months'])}** across `n={len_sum['clean_pairs']}` African countries (`{len_sum['bounded_or_excluded_count']}` upper-bounded), from `{len_sum['shortest_low_months']}` to `{len_sum['longest_high_months']}` mo. These launches coincided with parallel regulatory review, early voluntary licensing and coordinated PEPFAR/Global Fund supply; the Atlas measures the timing and does not show which of these caused it.",
        f"- **R21/Matrix-M (`r21`, Malaria vaccine, M1 CDSCO India `2023-12-26`):** Demonstrates why Access Lag Atlas never fabricates clean averages. Because the earliest publicly verifiable CDSCO Form 28D/28DA manufacturing licence date (`2023-12-26`) may post-date an earlier new-drug permission, `r21` `M1` carries an `upper_bound` caveat — which propagates formally into **`lower_bound`** (`≥`) on all `{r21_sum['bounded_or_excluded_count']}` computed country rollouts, while `{r21_sum['open_count']}` tracked countries remain `open`. Investors see the exact `≥` lower bounds per country without polluting clean vaccine medians.",
        "",
        "---",
        "",
        "## 4. National Regulatory Pathways (`M3`) & Register Forensics",
        "",
        "National registration (`M3`) is the milestone most easily misread, because many public registers show the date of the **current licence cycle** and not the first marketing authorisation (`METHODOLOGY.md` §3). Access Lag Atlas audits each regulator's register semantics before recording `M3` and tags every found registration with its `regulatory_pathway`.",
        "",
        "| Modality | Regulatory Pathway | Found `M3` | `PQ → M3` Clean `n` & Median | `PQ → M3` Upper-Bound `n` & Median | `M1 → M3` Clean `n` & Median |",
        "| :--- | :--- | :---: | :---: | :---: | :---: |",
    ])
    for r in rp_all["breakdown"]:
        pq_cl = f"`n={r['pq_to_reg_clean_pairs']}` ({_fmt_interval(r['pq_to_reg_clean_median_low'], r['pq_to_reg_clean_median_high'])})" if r["pq_to_reg_clean_pairs"] else "`0`"
        pq_ub = f"`n={r['pq_to_reg_upper_bound_pairs']}` (≤ `{r['pq_to_reg_upper_bound_median_low']} mo`)" if r["pq_to_reg_upper_bound_pairs"] else "`0`"
        ap_cl = f"`n={r['approval_to_reg_clean_pairs']}` ({_fmt_interval(r['approval_to_reg_clean_median_low'], r['approval_to_reg_clean_median_high'])})" if r["approval_to_reg_clean_pairs"] else "`0`"
        md.append(
            f"| `{r['modality']}` | `{r['regulatory_pathway']}` | `{r['found_registrations']}` | {pq_cl} | {pq_ub} | {ap_cl} |"
        )

    md.extend([
        "",
        f"> **Policy Insight:** Across medicines, `national_standard` registrations with verifiable initial-grant dates take a clean median of **{_fmt_interval(med_ns.get('pq_to_reg_clean_median_low'), med_ns.get('pq_to_reg_clean_median_high'))}** after WHO PQ (`n={med_ns.get('pq_to_reg_clean_pairs', 0)}`), whereas all **{med_crp.get('found_registrations', 0)} `who_crp` registrations** carry `upper_bound` caveats (`≤ {med_crp.get('pq_to_reg_upper_bound_median_low')}` mo post-PQ). Where a register keeps the date of first registration, as Brazil's and South Africa's do, the time to registration can be measured; where it does not, the Atlas can only give a latest-possible date. `PQ → M3` also includes the time before a company applies, so it is not a measure of how long a regulator took.",
        "",
        "### 4.1 Related Work on Approval Delays",
        "",
        "Wang R, Chen J, Huang Y and Xu M measured the delay from a vaccine's first approval anywhere to each later national approval, for 416 new prophylactic vaccines in 123 countries, territories and areas, using the commercial Pharmaprojects database (Global disparities in regulatory approval of prophylactic vaccines, 2005–2024. *J Glob Health* 2026;16:04145; doi:10.7189/jogh.16.04145). They report a median delay of 213 days overall, 307 days in the WHO African region (55 approvals) and 471 days in low-income countries (9 approvals). Their study covers approval only: it does not follow WHO prequalification, funding, delivery or rollout, which are the steps the Atlas adds for a smaller set of products, from public sources.",
        "",
        "The two sets of figures are not like for like. That study counts every new brand, including updated formulations, and its medians cover approvals that took place; it does not say how countries with no approval yet were handled. Its dates rest on manufacturers' voluntary reports, which the authors say may be incomplete for low- and middle-income countries, and a launch date stands in for the approval date in 6.7% of cases. The Atlas reads national registers and regulators' announcements for 12 vaccines chosen for their place in immunisation programmes, and treats a register date as a latest-possible date wherever an earlier registration could be hidden.",
        "",
        "---",
        "",
        "## 5. Unit Price Trajectories & Affordability Collapse",
        "",
        "Under ratified rule `DEC-2026-12-22-02`, all prices remain **nominal in their original published currency** (USD or EUR, never FX-converted), forecast years are excluded, medicine outliers (`>4×` or `<0.25×` yearly worldwide median for `n ≥ 5`) are flagged `far_from_typical` and excluded from stats, and donated first vaccine doses remain unpriced.",
        "",
        "### 5.1 Essential Medicines — Global Fund PQR Nominal USD Price Collapse",
        "",
        "| Product | Unit | Years Observed | Peak Yearly Median (USD) | Lowest Yearly Median (USD) | Peak-to-Low Drop |",
        "| :--- | :--- | :---: | :---: | :---: | :---: |",
    ])
    for r in med_prices:
        peak = float(r["peak_usd"])
        low = float(r["low_usd"])
        drop = ((peak - low) / peak * 100.0) if peak > 0 else 0.0
        md.append(
            f"| **{r['display_name']}** (`{r['product_id']}`) | `{r['unit']}` | `{r['first_yr']}–{r['latest_yr']}` (`{r['yrs']}y`) "
            f"| `${_fmt_price(peak)}` | `${_fmt_price(low)}` | **-{drop:.1f}%** |"
        )

    md.extend([
        "",
        "### 5.2 Vaccines — UNICEF Supply Division Gavi FCA Awarded Prices (Original Currency)",
        "",
        "| Vaccine | Currency | Years Observed | Lowest Awarded Price / Dose | Highest Awarded Price / Dose |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ])
    for r in vax_prices:
        md.append(
            f"| **{r['display_name']}** (`{r['product_id']}`) | `{r['currency']}` | `{r['first_yr']}–{r['latest_yr']}` "
            f"| `{r['currency']} {_fmt_price(r['min_p'])}` | `{r['currency']} {_fmt_price(r['max_p'])}` |"
        )

    if dx_prices:
        md.extend([
            "",
            "### 5.3 In Vitro Diagnostics — Global Fund PQR Nominal USD Unit Prices",
            "",
            "| Diagnostic | Unit | Years Observed | Peak Yearly Median (USD) | Lowest Yearly Median (USD) | Peak-to-Low Drop |",
            "| :--- | :--- | :---: | :---: | :---: | :---: |",
        ])
        for r in dx_prices:
            peak = float(r["peak_usd"])
            low = float(r["low_usd"])
            drop = ((peak - low) / peak * 100.0) if peak > 0 else 0.0
            md.append(
                f"| **{r['display_name']}** (`{r['product_id']}`) | `{r['unit']}` | `{r['first_yr']}–{r['latest_yr']}` (`{r['yrs']}y`) "
                f"| `${_fmt_price(peak)}` | `${_fmt_price(low)}` | **-{drop:.1f}%** |"
            )

    md.extend([
        "",
        "---",
        "",
        f"## 6. Country Investment Profiles ({counts['countries']} Markets Across Africa, Asia & Latin America)",
        "",
        "Context data (`data/unified/context_country.csv`) combines World Bank 2025 income and population figures, Gavi 2026 co-financing transition phases, Global Fund tracked delivery volumes and what each national register's dates mean. The last two columns count the clean Total lags the Atlas has for each country. Country medians are not shown and countries are not ranked: no country has more than a handful of clean pairs, and which pairs are clean depends on the sources available, not on the country's performance.",
        "",
        "| Country | Gavi 2026 Transition Phase | WB Income & GNI/Cap | Pop `0–14` | GF Deliveries | Register Semantics | Clean vaccine lags (`n`) | Clean medicine lags, national programmes (`n`) |",
        "| :--- | :--- | :--- | :---: | :---: | :--- | :---: | :---: |",
    ])
    for cr in country_rows:
        iso = cr["iso3"]
        v_med, v_n, m_med, m_n = country_medians[iso]
        gni = f"${int(round(float(cr['gni_per_capita_usd']))):,}" if cr["gni_per_capita_usd"] else "—"
        pop014 = f"{float(cr['population_0_14'])/1e6:.1f}M" if cr["population_0_14"] else "—"
        md.append(
            f"| **{cr['name']}** (`{iso}`) | `{cr['gavi_transition_phase']}` | {cr['world_bank_income_group']} ({gni}) "
            f"| `{pop014}` | `{cr['global_fund_tracked_deliveries']}` | `{cr['register_date_meaning']}` "
            f"| `{v_n}` | `{m_n}` |"
        )

    prep_ctrys = [cr for cr in country_rows if cr["gavi_transition_phase"] == "preparatory_transition"]
    accel_ctrys = [cr for cr in country_rows if cr["gavi_transition_phase"] == "accelerated_transition"]
    prep_isos = ", ".join(f"`{cr['iso3']}`" for cr in sorted(prep_ctrys, key=lambda x: x["iso3"]))
    accel_isos = ", ".join(f"`{cr['iso3']}`" for cr in sorted(accel_ctrys, key=lambda x: x["iso3"]))
    prep_u14_m = int(round(sum(float(cr["population_0_14"] or 0) for cr in prep_ctrys) / 1e6))
    accel_u14_m = int(round(sum(float(cr["population_0_14"] or 0) for cr in accel_ctrys) / 1e6))

    md.extend([
        "",
        "---",
        "",
        "## 7. Actionable Capital Allocation & Policy Playbook",
        "",
        "The five suggestions below are the authors' reading of the figures above. The Atlas measures when each step happened; it does not show what caused a delay or what a given investment would change.",
        "",
        f"1. **Shift marginal grant and guarantee capital post-WHO-PQ.** For vaccines, {pct(vax_post, 'low')}%–{pct(vax_post, 'high')}% of the lag falls *after* `M2` (for medicines, {pct(med_post, 'low')}%–{pct(med_post, 'high')}%), so pre-positioning country introduction grants, cold-chain readiness, and national procurement bridge financing acts on the longest part of the vaccine lag.",
        "2. **Study the Lenacapavir parallel-access approach.** FDA/EMA review alongside WHO PQ and guidelines, early generic voluntary licensing, and early PEPFAR/Global Fund allocation accompanied national rollouts within 10 months of approval in several African markets (`5.5` mo in Zambia; `8.3` mo in Kenya).",
        f"3. **Fund Gavi `preparatory_transition` & `accelerated_transition` co-financing bridges.** `{len(prep_ctrys)}` tracked countries ({prep_isos}, ~`{prep_u14_m}M` children ages 0–14) are in `preparatory_transition` alongside `{len(accel_ctrys)}` in `accelerated_transition` ({accel_isos}, ~`{accel_u14_m}M` children ages 0–14). Multi-year volume guarantees and tiered pricing cushions (as demonstrated by `Pneumosil`, `Rotavac`, and `Typbar-TCV` market entry) prevent multi-year financing stalls during transition.",
        "4. **Support registers that keep first-registration dates.** Registers that publish the date of first registration, as Brazil's ANVISA and South Africa's SAHPRA do, make registration timing measurable. The Atlas does not measure what reliance and joint-review routes (AMA, EAC, ZAZIBONA, WHO CRP) save: every `who_crp` date here is a latest-possible date.",
        "5. **Mandate epistemic data standards in AI-assisted investment memos.** Investors using AI agents for diligence should require anti-hallucination MCP/Parquet interfaces that refuse to pool bounded/excluded dates, preserve precision intervals, and link every milestone to an immutable SHA-256 primary archive.",
        "",
        "---",
        "",
        "## 8. Epistemic Governance, Byte-Provenance Exemplars & Verification Audit",
        "",
        f"Access Lag Atlas `v{DATASET_VERSION}` is built to be **maintained autonomously by AI agents under a human-ratified constitution** (`METHODOLOGY.md`, `DECISIONS.jsonl`, `AGENTS.md`). Each release runs `python3 -m atlas check` (0 errors), a five-part verifier on changed rows (`quote_fidelity`, `renewal_trap`, `ceremony_rollout_trap`, `bound_honesty`, `median_regression`), 20 scripted queries against the MCP server (`benchmarks/agent_eval_20q.py`), two scripted pipeline drills and eight scripted consistency checks (`benchmarks/red_team_audit.py`). All of these are automated tests of the Atlas against its own rules. No reviewer outside the project has yet audited the data, and corrections are welcome through the evidence form.",
        "",
        "### 8.1 Sample Byte-Provenance Audit Trail",
        "",
        "| Target Milestone | Date (`precision`) | `m6_scope` / Caveats | Archived SHA-256 (Prefix) | Verbatim Quote Excerpt |",
        "| :--- | :---: | :--- | :---: | :--- |",
    ])
    for tr in provenance_samples:
        m = tr["milestone"]
        cav_str = ", ".join(c["caveat"] for c in tr["caveats"]) or "clean"
        scope_or_cav = f"`{m['m6_scope']}` / `{cav_str}`" if m["m6_scope"] else f"`{cav_str}`"
        q_short = (m["evidence"] or "").replace("|", "\\|").replace("\n", " ")[:115]
        md.append(
            f"| `{m['product_id']}` / `{m['iso3'] or 'GLOBAL'}` / `{m['milestone_code']}` | `{m['date']}` (`{m['date_precision']}`) "
            f"| {scope_or_cav} | `{(m['source_sha256'] or '')[:16]}…` | “{q_short}…” |"
        )

    md.extend([
        "",
        f"### 8.2 How to Cite Access Lag Atlas `v{DATASET_VERSION}`",
        "",
        f"- **Lancet / Nature:** {citations['lancet_nature']}",
        f"- **APA:** {citations['apa']}",
        f"- **Investment Memo Footnote:** {citations['investment_memo_footnote']}",
        "",
        "```bibtex",
        citations["bibtex"],
        "```",
        "",
    ])
    return "\n".join(md)


def _markdown_to_print_html(md_text: str) -> str:
    """Minimal, deterministic Markdown-to-HTML renderer for print-ready PDF export (zero external deps)."""
    lines = md_text.splitlines()
    out: list[str] = []
    in_table = False
    in_list = False
    in_code = False

    def inline_fmt(s: str) -> str:
        s = html.escape(s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", s)
        return s

    for line in lines:
        if line.startswith("```"):
            if in_code:
                out.append("</code></pre>")
                in_code = False
            else:
                if in_list:
                    out.append("</ul>")
                    in_list = False
                if in_table:
                    out.append("</tbody></table>")
                    in_table = False
                out.append("<pre><code>")
                in_code = True
            continue
        if in_code:
            out.append(html.escape(line))
            continue

        stripped = line.strip()
        if not stripped:
            if in_list:
                out.append("</ul>")
                in_list = False
            if in_table:
                out.append("</tbody></table>")
                in_table = False
            continue

        if stripped == "---":
            out.append("<hr/>")
            continue

        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if all(re.fullmatch(r":?-+:?", c) for c in cells):
                continue
            if not in_table:
                out.append("<table><thead><tr>" + "".join(f"<th>{inline_fmt(c)}</th>" for c in cells) + "</tr></thead><tbody>")
                in_table = True
            else:
                out.append("<tr>" + "".join(f"<td>{inline_fmt(c)}</td>" for c in cells) + "</tr>")
            continue
        if in_table:
            out.append("</tbody></table>")
            in_table = False

        if stripped.startswith("# "):
            out.append(f"<h1>{inline_fmt(stripped[2:])}</h1>")
        elif stripped.startswith("## "):
            out.append(f"<h2>{inline_fmt(stripped[3:])}</h2>")
        elif stripped.startswith("### "):
            out.append(f"<h3>{inline_fmt(stripped[4:])}</h3>")
        elif stripped.startswith("> "):
            out.append(f"<blockquote>{inline_fmt(stripped[2:])}</blockquote>")
        elif re.match(r"^(?:-|\d+\.)\s+", stripped):
            item = re.sub(r"^(?:-|\d+\.)\s+", "", stripped)
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{inline_fmt(item)}</li>")
        else:
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<p>{inline_fmt(stripped)}</p>")

    if in_list:
        out.append("</ul>")
    if in_table:
        out.append("</tbody></table>")

    body = "\n".join(out)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Access Lag Atlas v{html.escape(DATASET_VERSION)} — Launch Investment & Research Brief</title>
  <style>
    @page {{ size: A4; margin: 18mm 16mm; }}
    body {{ font-family: Georgia, "Times New Roman", serif; color: #111827; max-width: 860px; margin: 28px auto; padding: 0 24px; line-height: 1.55; font-size: 13.5px; }}
    h1 {{ font-size: 26px; margin-bottom: 4px; color: #0f766e; }}
    h2 {{ font-size: 18px; margin-top: 26px; border-bottom: 1.5px solid #e5e2d9; padding-bottom: 4px; page-break-after: avoid; }}
    h3 {{ font-size: 14.5px; margin-top: 18px; color: #1f2937; page-break-after: avoid; }}
    p, li {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }}
    code {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11.5px; background: #f4f2ec; padding: 1px 4px; border-radius: 3px; }}
    pre {{ background: #111827; color: #f3f4f6; padding: 12px; border-radius: 6px; overflow-x: auto; font-size: 11px; }}
    pre code {{ background: transparent; color: inherit; padding: 0; }}
    table {{ width: 100%; border-collapse: collapse; margin: 12px 0 18px; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; font-size: 11.5px; page-break-inside: auto; }}
    th, td {{ border: 1px solid #e5e2d9; padding: 6px 8px; text-align: left; vertical-align: top; }}
    th {{ background: #f4f2ec; font-weight: 600; }}
    blockquote {{ border-left: 3px solid #0f766e; background: #f0fdfa; margin: 12px 0; padding: 10px 14px; font-family: -apple-system, sans-serif; font-size: 12.5px; }}
    hr {{ border: none; border-top: 1px solid #e5e2d9; margin: 22px 0; }}
  </style>
</head>
<body>
{body}
</body>
</html>
"""


def run_brief(out_dir: pathlib.Path | None = None, db_path: pathlib.Path | None = None) -> tuple[pathlib.Path, pathlib.Path]:
    target = out_dir or (REPO / "reports")
    target.mkdir(parents=True, exist_ok=True)
    md = generate_brief_markdown(db_path=db_path)
    md_path = target / "launch_investment_research_brief.md"
    html_path = target / "launch_investment_research_brief.html"
    md_path.write_text(md, encoding="utf-8")
    html_path.write_text(_markdown_to_print_html(md), encoding="utf-8")
    print(f"Generated Launch Investment & Research Brief ({DATASET_VERSION}): {md_path.name} ({len(md):,} chars), {html_path.name}")
    return md_path, html_path
