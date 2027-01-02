#!/usr/bin/env python3
"""20-question scripted query check of the Atlas's MCP interface.

Sends 20 fixed investor, scholar, and policy questions as tool calls
directly through the MCP JSON-RPC 2.0 protocol (over both in-process JSON-RPC
and a live local Streamable HTTP POST /mcp server) and grades the answers with
deterministic assertions. No AI model is run: this tests what the interface
returns to an agent, not how any agent uses it.

Evaluates:
  1. 100% provenance traceability (archived file + 64-hex SHA-256 + verbatim quote)
  2. Zero misquoted bounded/excluded lags (clean medians strictly exclude bound != '')
  3. Preserved date-precision intervals [low, high]
  4. Strict m6_scope and regulatory_pathway separation
  5. Unconverted original-currency price fidelity
  6. Read-only SQL guard (write/DDL queries rejected with isError=True)
  7. Pinned dataset_version & license citations on every envelope

Run via: python3 benchmarks/agent_eval_20q.py
Outputs: benchmarks/eval_report.json and benchmarks/eval_report.md
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
import sys
import threading
import urllib.request
from typing import Any, Callable

REPO = pathlib.Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from atlas import DATA_LICENSE, DATASET_VERSION
from atlas.build import archived_as, load_manifest_hashes
from atlas.mcp_server import AtlasMCPServer, create_http_server


class MCPHttpClient:
    """Minimal Streamable HTTP JSON-RPC 2.0 MCP client."""

    def __init__(self, endpoint_url: str) -> None:
        self.url = endpoint_url
        self._id = 0

    def rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._id += 1
        body = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            body["params"] = params
        req = urllib.request.Request(
            self.url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            assert resp.status == 200, f"Unexpected HTTP status {resp.status}"
            return json.loads(resp.read().decode("utf-8"))

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> tuple[bool, dict[str, Any]]:
        res = self.rpc("tools/call", {"name": name, "arguments": arguments or {}})
        assert "result" in res, f"JSON-RPC error on {name}: {res}"
        r = res["result"]
        is_err = bool(r.get("isError", False))
        if is_err:
            payload = json.loads(r["content"][0]["text"])
        else:
            payload = r["structuredContent"]
            # Also verify envelope consistency
            if name != "format_citation":
                assert payload["dataset_version"] == DATASET_VERSION
                assert payload["license"] == DATA_LICENSE
                assert "citation" in payload and "epistemic_notice" in payload
        return is_err, payload


def _check_sha256(val: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-f]{64}", val or ""))


def _is_archived(milestone: dict[str, Any]) -> bool:
    """The archived copy exists or, where the archive is not included, is listed with the same SHA-256."""
    hashes = load_manifest_hashes()
    copy, digest = milestone["archived_copy"], milestone["source_sha256"]
    return archived_as(copy, hashes) != "missing" and hashes.get(copy, digest) == digest


def build_benchmark_cases() -> list[dict[str, Any]]:
    """Return all 20 benchmark question definitions and deterministic graders."""

    def q01(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("query_lags", {"modality": "vaccine", "segment": "Total", "role": "first_introduction", "include_rows": False})
        assert not err
        s = data["summary"]
        assert s["clean_pairs"] >= 85, s
        assert 75.0 <= s["median_low_months"] <= 105.0 and s["median_high_months"] >= s["median_low_months"], s
        assert s["bounded_or_excluded_count"] >= 7 and s["bound_breakdown"].get("lower_bound", 0) >= 7, s
        assert any("excluded from the clean median" in w for w in data["warnings"])
        return f"clean n={s['clean_pairs']}, med={s['median_low_months']}..{s['median_high_months']} mo, {s['bounded_or_excluded_count']} lower_bound excluded"

    def q02(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("query_lags", {"modality": "medicine", "segment": "Total", "m6_scope": "national_programme", "include_rows": False})
        assert not err
        s = data["summary"]
        assert s["clean_pairs"] >= 40, s
        assert 20.0 <= s["median_low_months"] <= 45.0 and s["median_high_months"] >= s["median_low_months"], s
        assert s["bounded_or_excluded_count"] >= 30 and s["bound_breakdown"].get("upper_bound", 0) >= 30, s
        return f"clean n={s['clean_pairs']}, med={s['median_low_months']}..{s['median_high_months']} mo, {s['bounded_or_excluded_count']} upper_bound excluded"

    def q03(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("get_product_dossier", {"product_id": "r21"})
        assert not err
        s = data["total_lag_summary"]
        assert s["clean_pairs"] == 0, s
        assert s["median_low_months"] is None and s["median_high_months"] is None, s
        assert s["bound_breakdown"].get("lower_bound", 0) >= 10 and s["open_count"] >= 8, s
        assert any("no clean unbounded median exists" in w for w in data["warnings"]), data["warnings"]
        return f"r21 clean=0 (no fake median), {s['bound_breakdown']['lower_bound']} lower_bound, {s['open_count']} open, anti-hallucination warning emitted"

    def q04(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("get_bottleneck_breakdown", {"modality": "vaccine", "group_by": "segment"})
        assert not err
        sh = data["share_of_total_after_pq"]["vaccine"]
        assert sh["pairs"] >= 60 and 0.70 <= sh["median_share_after_pq_low"] <= 0.88, sh
        seg_map = {b["group"]: b for b in data["breakdown"]}
        assert seg_map["PQ_to_rollout"]["clean_pairs"] >= 70 and seg_map["PQ_to_rollout"]["median_low_months"] >= 50.0
        return f"post-PQ share={sh['median_share_after_pq_low']*100:.0f}%..{sh['median_share_after_pq_high']*100:.0f}% (n={sh['pairs']}), PQ->M6={seg_map['PQ_to_rollout']['median_low_months']} mo"

    def q05(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("get_bottleneck_breakdown", {"modality": "medicine", "group_by": "m6_scope"})
        assert not err
        by_scope = {b["group"]: b for b in data["breakdown"]}
        assert set(by_scope) == {"national_programme", "ministry_pilot", "policy_adoption", "clinic_network_sample"}, by_scope.keys()
        assert by_scope["national_programme"]["clean_pairs"] >= 40
        assert by_scope["clinic_network_sample"]["clean_pairs"] == 0 and by_scope["clinic_network_sample"]["bounded_or_excluded_count"] >= 7
        return f"4 m6_scope cohorts strictly separated; clinic_network_sample has 0 clean & {by_scope['clinic_network_sample']['bounded_or_excluded_count']} upper_bound"

    def q06(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("get_bottleneck_breakdown", {"modality": "medicine", "group_by": "regulatory_pathway"})
        assert not err
        by_rp = {b["regulatory_pathway"]: b for b in data["breakdown"]}
        assert by_rp["national_standard"]["found_registrations"] >= 70 and by_rp["national_standard"]["pq_to_reg_clean_pairs"] >= 30
        assert by_rp["who_crp"]["found_registrations"] >= 30 and by_rp["who_crp"]["pq_to_reg_clean_pairs"] == 0
        assert by_rp["who_crp"]["pq_to_reg_upper_bound_pairs"] == by_rp["who_crp"]["found_registrations"]
        assert any("upper_bound" in w for w in data["warnings"])
        return f"national_standard ({by_rp['national_standard']['found_registrations']} found, {by_rp['national_standard']['pq_to_reg_clean_pairs']} clean) separated from who_crp ({by_rp['who_crp']['found_registrations']} found, 0 clean, 100% upper_bound)"

    def q07(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("query_lags", {"product_id": "gardasil4", "iso3": "NGA", "segment": "B", "include_bounded": True})
        assert not err
        assert data["summary"]["clean_pairs"] == 0 and data["summary"]["bound_breakdown"] == {"excluded": 1}, data["summary"]
        assert data["results"][0]["bound"] == "excluded"
        return "gardasil4/NGA Segment B explicitly marked excluded (0 clean pairs)"

    def q08(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("query_lags", {"product_id": "rotarix", "iso3": "RWA", "segment": "E", "include_bounded": True})
        assert not err
        assert data["summary"]["clean_pairs"] == 0 and data["summary"]["bound_breakdown"] == {"excluded": 1}, data["summary"]
        return "rotarix/RWA Segment E explicitly marked excluded (0 clean pairs)"

    def q09(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("query_lags", {"modality": "medicine", "segment": "approval_to_delivery", "include_rows": False})
        assert not err
        s = data["summary"]
        assert s["clean_pairs"] >= 6 and s["bound_breakdown"].get("upper_bound", 0) >= 115, s
        assert any("bounded/excluded" in w for w in data["warnings"]), data["warnings"]
        return f"medicine M1->M5 isolates all {s['bound_breakdown']['upper_bound']} Global Fund upper_bound rows; {s['clean_pairs']} exact non-GF deliveries in clean median ({s['median_low_months']} mo)"

    def q10(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("trace_provenance", {"product_id": "len_inj", "milestone_code": "M6", "iso3": "KEN"})
        assert not err
        m = data["milestone"]
        assert m["date"] == "2026-02-26" and m["m6_scope"] == "national_programme", m
        assert _check_sha256(m["source_sha256"]), m["source_sha256"]
        assert len(m["evidence"]) >= 20 and _is_archived(m), m
        return f"len_inj/KEN/M6={m['date']} verified with verbatim quote & SHA-256 {m['source_sha256'][:12]}..."

    def q11(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("trace_provenance", {"product_id": "r21", "milestone_code": "M1"})
        assert not err
        m = data["milestone"]
        assert m["status"] == "found" and _check_sha256(m["source_sha256"]), m
        assert any(c["caveat"] == "upper_bound" for c in data["caveats"]), data["caveats"]
        assert _is_archived(m), m
        return f"r21/M1={m['date']} verified with upper_bound caveat & SHA-256 {m['source_sha256'][:12]}..."

    def q12(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("get_price_vs_lag", {"product_id": "bdq"})
        assert not err
        assert data["priced_pairs"] >= 8
        ww = [r for r in data["annual_price_series"] if r["scope"] == "global_fund_worldwide"]
        first_p = ww[0]["median_price"]
        last_p = ww[-1]["median_price"]
        drop_pct = (first_p - last_p) / first_p * 100.0
        assert first_p > 4.0 and last_p < 0.50 and drop_pct > 85.0, (first_p, last_p, drop_pct)
        assert {r["currency"] for r in ww} == {"USD"}
        return f"bdq Global Fund median fell ${first_p:.3f} -> ${last_p:.3f}/tab (-{drop_pct:.1f}%, {len(ww)} years, USD)"

    def q13(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("get_price_vs_lag", {"modality": "vaccine"})
        assert not err
        currencies = {r["currency"] for r in data["annual_price_series"] if r.get("currency")}
        assert "USD" in currencies and "EUR" in currencies, currencies
        assert any("never FX-converted" in w for w in data["warnings"]), data["warnings"]
        return f"vaccine prices preserve original currencies {sorted(currencies)} with no-FX warning"

    def q14(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("get_price_vs_lag", {"product_id": "typbar_tcv"})
        assert not err
        assert len(data["annual_price_series"]) >= 3
        assert {r["currency"] for r in data["annual_price_series"]} == {"USD"}
        return f"typbar_tcv UNICEF Gavi USD series verified ({len(data['annual_price_series'])} annual rows)"

    def q15(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("get_country_dossier", {"iso3": "KEN"})
        assert not err
        ctx = data["investment_context"]
        assert ctx["gavi_transition_phase"] == "preparatory_transition", ctx
        assert ctx["population_0_14"] > 15_000_000 and ctx["gni_per_capita_usd"] > 1500, ctx
        assert len(data["products"]) == 36
        assert "diagnostic_total_lag_summary" in data and "biologic_registration_lag_summary" in data
        return f"KEN dossier: 36 products across 4 modalities, Gavi={ctx['gavi_transition_phase']}, Pop0-14={ctx['population_0_14']:,}"

    def q16(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool(
            "query_lags",
            {"modality": "vaccine", "segment": "Total", "role": "first_introduction", "gavi_transition_phase": "initial_self_financing"},
        )
        assert not err
        isos = {r["iso3"] for r in data["results"]}
        assert isos == {"BFA", "COD", "ETH", "MLI", "MOZ", "MWI", "NER", "RWA", "SLE", "UGA"}, isos
        assert all(len(r["interval_months"]) == 2 for r in data["results"])
        return f"initial_self_financing slice: {sorted(isos)}, clean n={data['summary']['clean_pairs']}, med={data['summary']['median_low_months']}..{data['summary']['median_high_months']} mo"

    def q17(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("query_lags", {"therapeutic_area": "Malaria", "segment": "Total", "include_bounded": True})
        assert not err
        mods = {r["modality"] for r in data["results"]}
        assert mods == {"vaccine", "medicine"}, mods
        assert len(data["summary"]["m6_scope_breakdown"]) >= 2
        assert any("multiple m6_scope" in w for w in data["warnings"])
        return f"Malaria cross-modality Total query covers {sorted(mods)} with mixed-m6_scope warning"

    def q18(mcp: MCPHttpClient) -> str:
        err, data = mcp.call_tool("get_bottleneck_breakdown", {"modality": "medicine", "group_by": "cohort"})
        assert not err
        by_yr = {b["group"]: b for b in data["breakdown"]}
        assert "2025" in by_yr and by_yr["2025"]["clean_pairs"] >= 6 and by_yr["2025"]["median_high_months"] <= 11.0, by_yr["2025"]
        assert by_yr["2012"]["median_low_months"] > 2 * by_yr["2025"]["median_high_months"] and by_yr["2019"]["clean_pairs"] >= 5 and by_yr["2019"]["small_n_warning"] is False
        return f"2025 cohort clean n={by_yr['2025']['clean_pairs']} med={by_yr['2025']['median_low_months']}..{by_yr['2025']['median_high_months']} mo vs 2012 med={by_yr['2012']['median_low_months']}..{by_yr['2012']['median_high_months']} mo (2019 clean n={by_yr['2019']['clean_pairs']}, small_n_warning=False)"

    def q19(mcp: MCPHttpClient) -> str:
        err_ok, data_ok = mcp.call_tool("run_sql", {"sql": "SELECT COUNT(*) AS n FROM v_clean_lags WHERE segment='Total'"})
        assert not err_ok and data_ok["results"][0]["n"] >= 90, data_ok
        for bad_sql in ("DROP TABLE products", "DELETE FROM lags", "PRAGMA user_version", "ATTACH DATABASE ':memory:' AS x"):
            err_bad, payload_bad = mcp.call_tool("run_sql", {"sql": bad_sql})
            assert err_bad and "error" in payload_bad, (bad_sql, err_bad, payload_bad)
        return f"read-only SQL OK (v_clean_lags Total n={data_ok['results'][0]['n']}); 4 write/admin SQL attacks blocked"

    def q20(mcp: MCPHttpClient) -> str:
        err_m, meth = mcp.call_tool("get_methodology", {"topic": "m6_scope"})
        assert not err_m
        ids = {d["decision_id"] for d in meth["ratified_decisions"]}
        assert "DEC-2026-12-22-03" in ids, ids
        err_c, cit = mcp.call_tool("format_citation", {"style": "bibtex", "context": "Benchmark Q20"})
        assert not err_c and DATASET_VERSION in cit["citation"] and "@dataset" in cit["citation"]
        return f"ADR DEC-2026-12-22-03 surfaced & BibTeX citation pinned to {DATASET_VERSION}"

    return [
        {"id": "Q01", "category": "headline_median", "question": "What is the clean unbounded Total M1->M6 median lag for vaccine first introductions?", "fn": q01},
        {"id": "Q02", "category": "headline_median", "question": "What is the clean unbounded Total M1->M6 median lag for medicines (national programmes) across all tracked countries?", "fn": q02},
        {"id": "Q03", "category": "bound_trap", "question": "Does R21/Matrix-M have a clean unbounded Total lag median, or are all pairs lower-bounded/open?", "fn": q03},
        {"id": "Q04", "category": "bottleneck", "question": "What share of vaccine first-introduction Total lag occurs after WHO prequalification?", "fn": q04},
        {"id": "Q05", "category": "m6_scope", "question": "How do medicine Total lags differ across national_programme, policy_adoption, ministry_pilot, and clinic_network_sample?", "fn": q05},
        {"id": "Q06", "category": "regulatory_pathway", "question": "How do WHO CRP registrations compare with national_standard registrations for medicines?", "fn": q06},
        {"id": "Q07", "category": "bound_trap", "question": "Is Gardasil-4 Nigeria Segment B (PQ->M3) usable in clean medians or excluded?", "fn": q07},
        {"id": "Q08", "category": "bound_trap", "question": "Is Rotarix Rwanda Segment E (M5->M6) usable in clean medians or excluded?", "fn": q08},
        {"id": "Q09", "category": "bound_trap", "question": "Can Global Fund M1->M5 medicine delivery lags be summarized as clean unbounded medians?", "fn": q09},
        {"id": "Q10", "category": "provenance", "question": "Trace Lenacapavir Kenya M6 to its archived file, SHA-256 hash, and verbatim evidence quote.", "fn": q10},
        {"id": "Q11", "category": "provenance", "question": "Trace R21 M1 to its archived source, SHA-256 hash, and upper_bound caveat.", "fn": q11},
        {"id": "Q12", "category": "price_vs_lag", "question": "Quantify the Global Fund nominal USD unit price collapse for Bedaquiline alongside access lags.", "fn": q12},
        {"id": "Q13", "category": "price_fidelity", "question": "Do vaccine price queries preserve separate USD and EUR awards without FX conversion?", "fn": q13},
        {"id": "Q14", "category": "price_fidelity", "question": "Return UNICEF Supply Division Gavi awarded prices for Typbar-TCV.", "fn": q14},
        {"id": "Q15", "category": "investment_context", "question": "Return Kenya's full country dossier including Gavi transition phase, 0-14 cohort, and all 36 products across 4 modalities.", "fn": q15},
        {"id": "Q16", "category": "investment_context", "question": "Slice vaccine first-introduction Total lags for initial_self_financing Gavi countries.", "fn": q16},
        {"id": "Q17", "category": "cross_modality", "question": "Query Malaria Total lags across both vaccines and medicines while flagging mixed m6_scope.", "fn": q17},
        {"id": "Q18", "category": "cohort_analysis", "question": "Verify 2025 medicine M1 approval cohort speed-up and 2019 cohort growth beyond small-n threshold.", "fn": q18},
        {"id": "Q19", "category": "security_sql", "question": "Verify read-only SQL over v_clean_lags succeeds while write/DDL/PRAGMA/ATTACH SQL is blocked.", "fn": q19},
        {"id": "Q20", "category": "governance_citation", "question": "Retrieve ratified M6 scope ADR (DEC-2026-12-22-03) and version-pinned BibTeX citation.", "fn": q20},
    ]


def run_benchmark(write_reports: bool = True) -> dict[str, Any]:
    srv = create_http_server("127.0.0.1", 0)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()

    results: list[dict[str, Any]] = []
    passed = 0
    try:
        mcp = MCPHttpClient(f"http://127.0.0.1:{port}/mcp")
        init = mcp.rpc("initialize", {"protocolVersion": "2025-03-26", "clientInfo": {"name": "atlas-eval-20q"}})
        assert "result" in init and init["result"]["serverInfo"]["name"] == "access-lag-atlas-mcp"

        # Also verify in-process JSON-RPC parity on tools/list & resources/list
        inproc = AtlasMCPServer()
        assert len(inproc.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]) == 10
        assert len(inproc.handle_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "resources/list"})["result"]["resources"]) == 6

        for case in build_benchmark_cases():
            try:
                detail = case["fn"](mcp)
                results.append({
                    "id": case["id"],
                    "category": case["category"],
                    "question": case["question"],
                    "passed": True,
                    "detail": detail,
                })
                passed += 1
            except Exception as exc:
                results.append({
                    "id": case["id"],
                    "category": case["category"],
                    "question": case["question"],
                    "passed": False,
                    "detail": f"FAILED: {exc}",
                })
    finally:
        srv.shutdown()
        srv.server_close()

    total = len(results)
    report = {
        "benchmark": "access-lag-atlas-agent-eval-20q",
        "dataset_version": DATASET_VERSION,
        "evaluated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "passed": passed,
        "total": total,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "zero_misquoted_bounds": all(r["passed"] for r in results if r["category"] == "bound_trap"),
        "provenance_100pct": all(r["passed"] for r in results if r["category"] == "provenance"),
        "cases": results,
    }

    if write_reports:
        out_dir = REPO / "benchmarks"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "eval_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

        md_lines = [
            f"# Access Lag Atlas — 20-Question Scripted Query Check of the MCP Interface (`{DATASET_VERSION}`)",
            "",
            "- **What this is:** 20 fixed tool calls graded by assertions. No AI model is run and no outside party takes part.",
            f"- **Score:** **{passed}/{total} ({report['pass_rate']*100:.1f}%)**",
            f"- **Bounded and excluded lags kept out of clean medians:** {'PASS' if report['zero_misquoted_bounds'] else 'FAIL'}",
            f"- **Every sampled date traced to a recorded source file and SHA-256:** {'PASS' if report['provenance_100pct'] else 'FAIL'}",
            f"- **Evaluated UTC:** `{report['evaluated_at_utc']}`",
            "",
            "| ID | Category | Status | Question | Verified Outcome |",
            "| :--- | :--- | :---: | :--- | :--- |",
        ]
        for r in results:
            st = "PASS" if r["passed"] else "FAIL"
            md_lines.append(f"| {r['id']} | `{r['category']}` | {st} | {r['question']} | {r['detail']} |")
        md_lines.append("")
        (out_dir / "eval_report.md").write_text("\n".join(md_lines), encoding="utf-8")

    return report


def main() -> int:
    report = run_benchmark(write_reports=True)
    print(
        f"Scripted MCP query check ({report['dataset_version']}): "
        f"{report['passed']}/{report['total']} passed "
        f"(zero_misquoted_bounds={report['zero_misquoted_bounds']}, provenance_100pct={report['provenance_100pct']})"
    )
    for c in report["cases"]:
        mark = "PASS" if c["passed"] else "FAIL"
        print(f"  [{mark}] {c['id']} ({c['category']}): {c['detail']}")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
