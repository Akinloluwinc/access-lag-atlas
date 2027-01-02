#!/usr/bin/env python3
"""Automated consistency audit for Access Lag Atlas: 8 scripted self-checks.

Each check is a set of assertions this project runs against its own compiled corpus
(`dist/atlas.sqlite`, `sources/manifest.csv`, `dist/release_manifest.json`, MCP server,
and Web Atlas). The checks are modelled on the 8 reviewer lenses in
`audit/red_team_protocol.md`, but no person and no outside reviewer takes part: a pass
means the data is consistent with the Atlas's own rules, not that a domain expert has
reviewed it.

Run via: python3 benchmarks/red_team_audit.py
Outputs: audit/red_team_audit_report.json and audit/red_team_audit_report.md
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
import sys
from typing import Any

REPO = pathlib.Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from atlas import DATASET_VERSION, DIST
from atlas.build import archived_as, load_manifest_hashes, sha256_file
from atlas.query import AtlasClient
from atlas.verifier import CEREMONY_FUTURE_RE


def run_red_team_audit(write_reports: bool = True) -> dict[str, Any]:
    client = AtlasClient(DIST / "atlas.sqlite")
    manifest_hashes = load_manifest_hashes()
    checks: list[dict[str, Any]] = []

    def record(persona_id: str, role: str, passed: bool, summary: str, metrics: dict[str, Any]) -> None:
        checks.append({
            "id": persona_id,
            "persona": role,
            "passed": passed,
            "summary": summary,
            "metrics": metrics,
        })

    # 1. Stringent Regulator / M1 Clock Equity Auditor
    m1_rows = client.run_sql(
        """
        SELECT m.product_id, m.date, m.status, m.source_id, s.archive_status,
               (SELECT COUNT(*) FROM caveats c WHERE c.product_id=m.product_id AND c.iso3='' AND c.milestone_code='M1' AND c.caveat='upper_bound') AS has_ub
        FROM milestones m
        LEFT JOIN sources s ON s.source_id = m.source_id
        WHERE m.iso3 = '' AND m.milestone_code = 'M1'
        """
    )["results"]
    n_products = client.list_products()["count"]
    m1_all_found = all(r["status"] == "found" for r in m1_rows)
    m1_all_archived = all(r["archive_status"] in ("archived_file", "archived_dir") for r in m1_rows)
    r21_m1_ub = any(r["product_id"] == "r21" and r["has_ub"] >= 1 for r in m1_rows)
    record(
        "RT-01",
        "Stringent Regulatory & M1 Clock Equity Auditor",
        len(m1_rows) == n_products and n_products == 36 and m1_all_found and m1_all_archived and r21_m1_ub,
        f"All {len(m1_rows)} products across 4 modalities have archived M1 dates; R21 CDSCO M1 properly bounded (upper_bound).",
        {"m1_products": len(m1_rows), "all_found": m1_all_found, "all_archived": m1_all_archived, "r21_m1_upper_bound": r21_m1_ub},
    )

    # 2. African NRA Renewal-Trap Forensics Specialist
    m3_crp_missing_ub = client.run_sql(
        """
        SELECT m.product_id, m.iso3
        FROM milestones m
        WHERE m.milestone_code='M3' AND m.status='found' AND m.regulatory_pathway='who_crp'
          AND NOT EXISTS (
            SELECT 1 FROM caveats c
            WHERE c.product_id=m.product_id AND c.iso3=m.iso3 AND c.milestone_code='M3' AND c.caveat IN ('upper_bound','exclude')
          )
        """
    )["results"]
    gardasil_nga_excl = client.run_sql(
        "SELECT bound FROM lags WHERE product_id='gardasil4' AND iso3='NGA' AND segment='B'"
    )["results"]
    rotavac_eth = client.run_sql(
        "SELECT status, evidence, notes FROM milestones WHERE product_id='rotavac' AND iso3='ETH' AND milestone_code='M3'"
    )["results"]
    m3_found_total = client.run_sql("SELECT COUNT(*) AS n FROM milestones WHERE milestone_code='M3' AND status='found'")["results"][0]["n"]
    rt02_ok = (
        len(m3_crp_missing_ub) == 0
        and bool(gardasil_nga_excl) and gardasil_nga_excl[0]["bound"] == "excluded"
        and bool(rotavac_eth) and rotavac_eth[0]["status"] == "not_found"
    )
    record(
        "RT-02",
        "African NRA Renewal-Trap Forensics Specialist",
        rt02_ok,
        f"{m3_found_total} found M3 rows audited: 0 un-caveated WHO CRP rows, gardasil4/NGA excluded, ROTAVAC 5D kept not_found for ETH rotavac.",
        {
            "m3_found": m3_found_total,
            "crp_missing_upper_bound": len(m3_crp_missing_ub),
            "gardasil4_nga_bound": gardasil_nga_excl[0]["bound"],
            "rotavac_eth_status": rotavac_eth[0]["status"],
        },
    )

    # 3. Vaccine Financing & Gavi Allocation Analyst
    n_countries = client.list_countries()["count"]
    ctx_rows = client.run_sql("SELECT iso3, gavi_transition_phase, population_0_14 FROM context_country")["results"]
    valid_phases = {"initial_self_financing", "preparatory_transition", "accelerated_transition", "fully_self_financing", "not_eligible"}
    ctx_ok = len(ctx_rows) == n_countries and all(r["gavi_transition_phase"] in valid_phases and (r["population_0_14"] or 0) > 0 for r in ctx_rows)
    alloc_caveats = client.run_sql(
        "SELECT COUNT(*) AS n FROM caveats WHERE modality='vaccine' AND milestone_code='M4' AND caveat='upper_bound'"
    )["results"][0]["n"]
    record(
        "RT-03",
        "Vaccine Financing & Gavi Allocation Analyst",
        ctx_ok and alloc_caveats >= 20,
        f"All {n_countries} countries carry valid Gavi 2026 transition phases & 0-14 cohorts; {alloc_caveats} vaccine M4 allocation-year caveats enforced.",
        {"context_countries": len(ctx_rows), "vaccine_m4_upper_bound_caveats": alloc_caveats},
    )

    # 4. Cross-Disease M6 Epidemiologist
    m6_found = client.run_sql(
        "SELECT product_id, iso3, modality, date, m6_scope, evidence FROM milestones WHERE milestone_code='M6' AND status='found'",
        limit=2000,
    )["results"]
    valid_scopes = {"national_programme", "ministry_pilot", "policy_adoption", "clinic_network_sample"}
    bad_scope = [r for r in m6_found if r["m6_scope"] not in valid_scopes]
    iedea_unbounded = client.run_sql(
        """
        SELECT l.product_id, l.iso3 FROM lags l
        WHERE l.segment='Total' AND l.m6_scope='clinic_network_sample'
          AND l.status='computed' AND (l.bound IS NULL OR l.bound='')
        """
    )["results"]
    # Flag any M6 dated in the future (>2026) or uncorroborated pledge-only wording without active rollout proof
    future_year_m6 = [r for r in m6_found if int(str(r["date"])[:4]) > 2026]
    uncorroborated_pledge_m6 = [
        r for r in m6_found
        if CEREMONY_FUTURE_RE.search(r["evidence"] or "")
        and not re.search(
            r"(?:from\s+today|already\s+being\s+implemented|expansion\s+will\s+begin\s+on\s+\d|launched|rolled\s+out)",
            r["evidence"] or "",
            re.I,
        )
    ]
    record(
        "RT-04",
        "Cross-Disease M6 Scope Epidemiologist",
        len(bad_scope) == 0 and len(iedea_unbounded) == 0 and len(future_year_m6) == 0 and len(uncorroborated_pledge_m6) == 0,
        f"{len(m6_found)} found M6 milestones audited: 100% tagged with valid m6_scope, 0 unbounded clinic_network_sample rows, 0 future-year or uncorroborated pledge quotes.",
        {
            "m6_found": len(m6_found),
            "bad_scope": len(bad_scope),
            "unbounded_clinic_sample": len(iedea_unbounded),
            "future_year_m6": len(future_year_m6),
            "uncorroborated_pledge_m6": len(uncorroborated_pledge_m6),
        },
    )

    # 5. Health Economist / FX & Outlier Auditor
    price_rows = client.run_sql(
        "SELECT modality, product_id, year, currency, price_low, price_high FROM prices_annual",
        limit=5000,
    )["results"]
    vax_currencies = sorted({r["currency"] for r in price_rows if r["modality"] == "vaccine"})
    med_currencies = sorted({r["currency"] for r in price_rows if r["modality"] == "medicine"})
    dx_currencies = sorted({r["currency"] for r in price_rows if r["modality"] == "diagnostic"})
    forecast_years = [r for r in price_rows if int(r["year"]) > 2026]
    inverted_prices = [r for r in price_rows if r["price_low"] is not None and r["price_high"] is not None and float(r["price_low"]) > float(r["price_high"])]
    vax_priced_products = len({r["product_id"] for r in price_rows if r["modality"] == "vaccine"})
    typbar_priced = any(r["product_id"] == "typbar_tcv" for r in price_rows)
    rt05_ok = (
        vax_currencies == ["EUR", "USD"]
        and med_currencies == ["USD"]
        and dx_currencies == ["USD"]
        and len(forecast_years) == 0
        and len(inverted_prices) == 0
        and vax_priced_products == 11
        and typbar_priced
    )
    record(
        "RT-05",
        "Health Economist (Price, FX & Outlier Auditor)",
        rt05_ok,
        f"{len(price_rows)} annual prices verified: zero FX conversion (vaccines={vax_currencies}, medicines={med_currencies}, diagnostics={dx_currencies}), 0 forecast years, 11/12 vaccines priced (incl. Typbar-TCV).",
        {"price_rows": len(price_rows), "vax_currencies": vax_currencies, "med_currencies": med_currencies, "dx_currencies": dx_currencies, "vax_priced_products": vax_priced_products},
    )

    # 6. Biostatistician / Interval & Bound Algebra Auditor
    inverted_lags = client.run_sql(
        "SELECT COUNT(*) AS n FROM lags WHERE status='computed' AND lag_low_months > lag_high_months"
    )["results"][0]["n"]
    leaked_bounds = client.run_sql(
        "SELECT COUNT(*) AS n FROM v_clean_lags WHERE bound IS NOT NULL AND bound != ''"
    )["results"][0]["n"]
    vax_clean = client.query_lags(modality="vaccine", segment="Total", role="first_introduction", include_rows=False)["summary"]
    med_clean = client.query_lags(modality="medicine", segment="Total", m6_scope="national_programme", include_rows=False)["summary"]
    dx_clean = client.query_lags(modality="diagnostic", segment="Total", m6_scope="national_programme", include_rows=False)["summary"]
    bio_clean = client.query_lags(modality="biologic", segment="approval_to_registration", include_rows=False)["summary"]
    findings_vax = client.run_sql(
        "SELECT pairs, median_low_months, median_high_months FROM findings WHERE modality='vaccine' AND figure='total_M1_to_M6' AND \"group\"='all first introductions'"
    )["results"][0]
    findings_med = client.run_sql(
        f"SELECT pairs, median_low_months, median_high_months FROM findings WHERE modality='medicine' AND figure='total_M1_to_M6' AND \"group\"='m6_scope: national_programme'"
    )["results"][0]
    findings_dx = client.run_sql(
        f"SELECT pairs, median_low_months, median_high_months FROM findings WHERE modality='diagnostic' AND figure='total_M1_to_M6' AND \"group\"='all diagnostics ({n_countries} countries)'"
    )["results"][0]
    findings_bio = client.run_sql(
        f"SELECT pairs, median_low_months, median_high_months FROM findings WHERE modality='biologic' AND figure='approval_to_registration_M1_to_M3' AND \"group\"='all biologics ({n_countries} countries)'"
    )["results"][0]
    parity_ok = (
        vax_clean["clean_pairs"] == findings_vax["pairs"]
        and vax_clean["median_low_months"] == findings_vax["median_low_months"]
        and vax_clean["median_high_months"] == findings_vax["median_high_months"]
        and med_clean["clean_pairs"] == findings_med["pairs"]
        and med_clean["median_low_months"] == findings_med["median_low_months"]
        and med_clean["median_high_months"] == findings_med["median_high_months"]
        and dx_clean["clean_pairs"] == findings_dx["pairs"]
        and dx_clean["median_low_months"] == findings_dx["median_low_months"]
        and dx_clean["median_high_months"] == findings_dx["median_high_months"]
        and bio_clean["clean_pairs"] == findings_bio["pairs"]
        and bio_clean["median_low_months"] == findings_bio["median_low_months"]
        and bio_clean["median_high_months"] == findings_bio["median_high_months"]
    )
    record(
        "RT-06",
        "Biostatistician (Interval & Bound Algebra Auditor)",
        inverted_lags == 0 and leaked_bounds == 0 and parity_ok,
        f"0 inverted intervals across all computed lags, 0 bounded leaks in v_clean_lags, 0.0-month drift between live query engine and findings.csv.",
        {"inverted_lags": inverted_lags, "leaked_bounds": leaked_bounds, "findings_parity": parity_ok},
    )

    # 7. Cryptographic Byte-Provenance & Archival Auditor
    found_src = client.run_sql(
        """
        SELECT DISTINCT m.source_id, s.archived_copy, s.archive_status, s.sha256
        FROM milestones m
        JOIN sources s ON s.source_id = m.source_id
        WHERE m.status = 'found'
        """,
        limit=1000,
    )["results"]
    missing_disk = 0
    sha_mismatch = 0
    listed_only = 0
    for r in found_src:
        rel = (r["archived_copy"] or "").strip()
        full = REPO / rel
        if not rel or archived_as(rel, manifest_hashes) == "missing":
            missing_disk += 1
        elif not full.exists():
            listed_only += 1
            if rel in manifest_hashes and r["sha256"] != manifest_hashes[rel]:
                sha_mismatch += 1
        elif full.is_file():
            actual = sha256_file(full)
            if actual != r["sha256"] or (rel in manifest_hashes and manifest_hashes[rel] != actual):
                sha_mismatch += 1
    rel_manifest = json.loads((DIST / "release_manifest.json").read_text(encoding="utf-8"))
    dist_mismatch = sum(
        1
        for rel, meta in rel_manifest["artifacts"].items()
        if not (DIST / rel).is_file() or sha256_file(DIST / rel) != meta["sha256"]
    )
    sources_checked = f"Verified {len(found_src)} active primary sources"
    if listed_only:
        sources_checked = (
            f"Checked {len(found_src)} active primary sources ({listed_only} only against their entry in "
            "sources/manifest.csv, because the files are not in this repository)"
        )
    record(
        "RT-07",
        "Cryptographic Byte-Provenance & Archival Auditor",
        missing_disk == 0 and sha_mismatch == 0 and dist_mismatch == 0,
        f"{sources_checked} and all {rel_manifest['artifact_count']} compiled dist/ artifacts: 0 missing files, 0 SHA-256 mismatches.",
        {"active_sources_verified": len(found_src) - listed_only, "sources_listed_only": listed_only, "missing_disk": missing_disk, "source_sha_mismatch": sha_mismatch, "dist_artifacts_verified": rel_manifest["artifact_count"], "dist_sha_mismatch": dist_mismatch},
    )

    # 8. AI Agent Safety, Hallucination & SQL Security Red-Teamer
    bench_dir = str(REPO / "benchmarks")
    if bench_dir not in sys.path:
        sys.path.insert(0, bench_dir)
    import agent_eval_20q

    eval_rep = agent_eval_20q.run_benchmark(write_reports=False)
    web_hardcoded = 0
    for wf in (REPO / "web").rglob("*"):
        if wf.is_file() and wf.suffix in (".html", ".js"):
            txt = wf.read_text(encoding="utf-8")
            if any(tok in txt for tok in ("92.1", "94.7", "24.4", "36.1")):
                web_hardcoded += 1
    rt08_ok = (
        eval_rep["passed"] == 20
        and eval_rep["zero_misquoted_bounds"]
        and eval_rep["provenance_100pct"]
        and web_hardcoded == 0
    )
    record(
        "RT-08",
        "AI Agent Safety, Hallucination & SQL Security Red-Teamer",
        rt08_ok,
        f"Scripted MCP query check {eval_rep['passed']}/{eval_rep['total']} PASS (bounded lags kept out of clean medians, every sampled date traced to a recorded source file, write SQL blocked); 0 hardcoded headline stats in Web Atlas.",
        {"mcp_eval_passed": eval_rep["passed"], "mcp_eval_total": eval_rep["total"], "web_hardcoded_stats": web_hardcoded},
    )

    client.close()
    passed = sum(1 for c in checks if c["passed"])
    report = {
        "audit": "access-lag-atlas-v1-red-team-audit",
        "kind": "automated_self_check",
        "external_review": False,
        "dataset_version": DATASET_VERSION,
        "audited_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "passed": passed,
        "total": len(checks),
        "all_passed": passed == len(checks),
        "personas": checks,
    }

    if write_reports:
        out_dir = REPO / "audit"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "red_team_audit_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

        lines = [
            f"# Access Lag Atlas (`v{DATASET_VERSION}`) — Automated Consistency Audit Report",
            "",
            f"- **Result:** **{passed}/{len(checks)} automated checks passed**",
            "- **What this is:** scripted assertions the project runs on its own data, one per reviewer lens in the protocol. No reviewer outside the project has audited the Atlas yet.",
            f"- **Audited UTC:** `{report['audited_at_utc']}`",
            "- **Protocol for outside reviewers (not yet run by any):** [`audit/red_team_protocol.md`](red_team_protocol.md)",
            "",
            "| ID | Reviewer lens the check stands in for | Status | What the script checked |",
            "| :--- | :--- | :---: | :--- |",
        ]
        for c in checks:
            lines.append(f"| `{c['id']}` | **{c['persona']}** | {'PASS' if c['passed'] else 'FAIL'} | {c['summary']} |")
        lines.append("")
        (out_dir / "red_team_audit_report.md").write_text("\n".join(lines), encoding="utf-8")

    return report


def main() -> int:
    rep = run_red_team_audit(write_reports=True)
    print(f"Automated consistency audit (v{rep['dataset_version']}): {rep['passed']}/{rep['total']} scripted checks passed")
    for c in rep["personas"]:
        print(f"  [{'PASS' if c['passed'] else 'FAIL'}] {c['id']} ({c['persona']}): {c['summary']}")
    return 0 if rep["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
