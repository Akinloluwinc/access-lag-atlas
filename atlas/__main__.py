"""Unified CLI for Access Lag Atlas (`python3 -m atlas <command>`)."""
from __future__ import annotations

import argparse
import collections
import pathlib

from atlas import UNIFIED
from atlas.brief import run_brief
from atlas.build import run_build
from atlas.cache import sync_cache
from atlas.check import run_check
from atlas.compile import run_compile
from atlas.diff import run_diff
from atlas.intake import VACCINE_EVENTS, intake_summary, parse_issue_markdown, process_intake
from atlas.mcp_server import run_http, run_stdio
from atlas.vaccines import read_csv
from atlas.verifier import run_verify
from atlas.watcher import run_watch


def run_stats() -> int:
    products = read_csv(UNIFIED / "products.csv")
    countries = read_csv(UNIFIED / "countries.csv")
    sources = read_csv(UNIFIED / "sources.csv")
    milestones = read_csv(UNIFIED / "milestones.csv")
    lags = read_csv(UNIFIED / "lags.csv")
    findings = read_csv(UNIFIED / "findings.csv")

    print("Access Lag Atlas — Unified Corpus Summary")
    print(f"  Products:   {len(products)} ({dict(collections.Counter(r['modality'] for r in products))})")
    print(f"  Countries:  {len(countries)}")
    print(f"  Sources:    {len(sources)} ({dict(collections.Counter(r['archive_status'] for r in sources))})")
    print(f"  Milestones: {len(milestones)} ({dict(collections.Counter(r['status'] for r in milestones))})")
    print(f"  M6 scopes:  {dict(collections.Counter(r['m6_scope'] for r in milestones if r['m6_scope']))}")
    print(f"  M3 paths:   {dict(collections.Counter(r['regulatory_pathway'] for r in milestones if r['regulatory_pathway']))}")
    print(f"  Lag rows:   {len(lags)} ({sum(r['status'] == 'computed' for r in lags)} computed)")
    print("\nHeadline Clean Medians (Unbounded):")
    for r in findings:
        if (r["figure"] == "total_M1_to_M6" and r["group"] in {
            "all first introductions",
            "m6_scope: national_programme",
            f"all diagnostics ({len(countries)} countries)",
        }) or (r["modality"] == "biologic" and r["figure"] == "approval_to_registration_M1_to_M3" and r["group"] == f"all biologics ({len(countries)} countries)"):
            print(
                f"  [{r['modality']:10}] {r['figure']} | {r['group']}: "
                f"{r['median_low_months']}..{r['median_high_months']} months "
                f"(n={r['pairs']} clean, shortest={r['shortest_months']}, longest={r['longest_months']})"
            )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="atlas", description="Access Lag Atlas unified build & QC engine")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_build = sub.add_parser("build", help="Pure deterministic rebuild of slices + data/unified/")
    p_build.add_argument("--no-slices", action="store_true", help="Skip rewriting slice files; compile data/unified/ only")
    p_build.add_argument("--verify", action="store_true", help="Run `atlas check` immediately after building")

    p_check = sub.add_parser("check", help="Run full multi-modality schema, SHA-256, quote, lag, and price QC")
    p_check.add_argument("--strict-sha", action="store_true", help="Flag archived files missing from sources/manifest.csv")

    p_diff = sub.add_parser("diff", help="Compute impact diff against git HEAD or a baseline folder")
    p_diff.add_argument("--baseline", type=pathlib.Path, default=None, help="Path to baseline data/unified/ directory")
    p_diff.add_argument("--markdown", action="store_true", help="Format output as a PR-ready Markdown table")

    sub.add_parser("stats", help="Print a concise summary of the unified Atlas corpus")

    p_compile = sub.add_parser(
        "compile",
        help="Compile dist/ distribution artifacts (SQLite, DuckDB, Parquet, Frictionless, Croissant, OpenAPI, llms.txt)",
    )
    p_compile.add_argument("--no-duckdb", action="store_true", help="Skip DuckDB and Parquet generation")

    p_mcp = sub.add_parser("mcp", help="Run the anti-hallucination MCP server over stdio (JSON-RPC 2.0)")
    p_mcp.add_argument("--db", type=pathlib.Path, default=None, help="Optional path to compiled atlas.sqlite")

    p_serve = sub.add_parser("serve", help="Run local read-only REST API (/v1/*) + Streamable HTTP MCP (/mcp) server")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8787, help="TCP port (default: 8787)")
    p_serve.add_argument("--db", type=pathlib.Path, default=None, help="Optional path to compiled atlas.sqlite")

    p_watch = sub.add_parser("watch", help="Compare upstream sources with their archived copies (registry/watchers.json)")
    p_watch.add_argument(
        "--group",
        default="all",
        choices=["all", "weekly_global_feeds", "monthly_nra_registers", "dedicated_js_nra_portals"],
    )
    p_watch.add_argument("--live", action="store_true", help="Download each source and compare it (default: only check the archived copies)")
    p_watch.add_argument("--simulate-watcher", default=None, help="Watcher ID for deterministic fire-drill simulation")
    p_watch.add_argument("--simulate-file", type=pathlib.Path, default=None, help="Local file standing in for the watcher's first download")
    p_watch.add_argument("--report", type=pathlib.Path, default=None, help="Write JSON watcher report to path")
    p_watch.add_argument("--markdown", type=pathlib.Path, default=None, help="Write the report as a GitHub issue body to path")

    p_verify = sub.add_parser("verify", help="Run 5-gate Adversarial Verifier & Tiered Autonomy classifier")
    p_verify.add_argument("--baseline", type=pathlib.Path, default=None, help="Baseline data/unified/ directory")
    p_verify.add_argument("--base-ref", default=None, help="Git base ref for changed-files detection (e.g. origin/main)")
    p_verify.add_argument(
        "--changed-files", nargs="+", default=None, help="Explicit changed paths (when git cannot supply them)"
    )
    p_verify.add_argument("--llm", action="store_true", help="Enable optional independent LLM peer review if API key set")
    p_verify.add_argument("--markdown", action="store_true", help="Print PR-ready Markdown scorecard")
    p_verify.add_argument("--report", type=pathlib.Path, default=None, help="Write JSON verifier report to path")

    p_intake = sub.add_parser("intake", help="Process a public Submit Primary Evidence issue or JSON payload")
    p_intake.add_argument("--issue-body-file", type=pathlib.Path, default=None, help="Path to GitHub Issue Form markdown")
    p_intake.add_argument("--json-file", type=pathlib.Path, default=None, help="Path to structured JSON submission")
    p_intake.add_argument("--local-source", type=pathlib.Path, default=None, help="Local raw file to archive (offline/tests)")
    p_intake.add_argument("--fetch-live", action="store_true", help="Politely fetch and archive primary source URL")
    p_intake.add_argument("--apply", action="store_true", help="Stage verified evidence into declarative overrides + manifest")
    p_intake.add_argument("--vaccine-event", choices=VACCINE_EVENTS, default=None, help="Vaccine M6: what happened, in place of the form's answer")
    p_intake.add_argument("--report", type=pathlib.Path, default=None, help="Write JSON intake result to path")
    p_intake.add_argument("--summary", type=pathlib.Path, default=None, help="Write a Markdown summary, with a reply for the submitter, to path")

    p_brief = sub.add_parser("brief", help="Generate reproducible Launch Investment & Research Brief (Markdown + print HTML)")
    p_brief.add_argument("--out-dir", type=pathlib.Path, default=None, help="Output directory (default: reports/)")

    p_cache = sub.add_parser("cache", help="Download and SHA-256-verify compiled Atlas SQLite + discovery files locally")
    p_cache.add_argument("--refresh", action="store_true", help="Force re-download even if cached files already match SHA-256")
    p_cache.add_argument("--base-url", default=None, help="Override mirror base URL (default: https://accesslagatlas.org)")
    p_cache.add_argument("--cache-dir", type=pathlib.Path, default=None, help="Override target local cache directory")

    args = parser.parse_args(argv)
    if args.cmd == "build":
        run_build(rebuild_slice_files=not args.no_slices)
        if args.verify:
            return run_check()
        return 0
    if args.cmd == "check":
        return run_check(strict_sha=args.strict_sha)
    if args.cmd == "diff":
        return run_diff(baseline_dir=args.baseline, markdown=args.markdown)
    if args.cmd == "stats":
        return run_stats()
    if args.cmd == "compile":
        run_compile(include_duckdb=not args.no_duckdb)
        return 0
    if args.cmd == "mcp":
        return run_stdio(db_path=args.db)
    if args.cmd == "serve":
        return run_http(host=args.host, port=args.port, db_path=args.db)
    if args.cmd == "watch":
        rep = run_watch(
            group=args.group,
            mode="live" if args.live else "dry-run",
            simulate_watcher_id=args.simulate_watcher,
            simulate_file=args.simulate_file,
            report_path=args.report,
            markdown_path=args.markdown,
        )
        return 0 if rep["error_count"] == rep["mismatch_count"] == 0 else 1
    if args.cmd == "verify":
        rep = run_verify(
            baseline_dir=args.baseline,
            base_ref=args.base_ref,
            changed_files=args.changed_files,
            enable_llm=args.llm,
            markdown=args.markdown,
            report_path=args.report,
        )
        return 0 if rep["verdict"] != "REQUEST_CHANGES" else 1
    if args.cmd == "intake":
        import json

        if args.issue_body_file:
            sub_data = parse_issue_markdown(args.issue_body_file.read_text(encoding="utf-8"))
        elif args.json_file:
            sub_data = json.loads(args.json_file.read_text(encoding="utf-8"))
        else:
            raise SystemExit("Pass --issue-body-file or --json-file to `atlas intake`.")
        if args.vaccine_event:
            sub_data["vaccine_event"] = args.vaccine_event
        res = process_intake(
            sub_data,
            local_source=args.local_source,
            apply_changes=args.apply,
            fetch_live=args.fetch_live,
        )
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
        if args.summary:
            args.summary.write_text(intake_summary(sub_data, res), encoding="utf-8")
        print(json.dumps(res, indent=2))
        return 0 if res["accepted"] else 1
    if args.cmd == "brief":
        run_brief(out_dir=args.out_dir)
        return 0
    if args.cmd == "cache":
        import json

        res = sync_cache(cache_dir=args.cache_dir, base_url=args.base_url, force=args.refresh)
        print(json.dumps(res, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
