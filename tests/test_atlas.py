"""Automated verification suite for the Access Lag Atlas core engine.

Run via: python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from atlas import ARCHIVE_INCLUDED, BIO, DATA, DIST, DX, MED, UNIFIED
from atlas.build import interval, months, run_build, sha256_file
from atlas.check import run_check
from atlas.compile import EPISTEMIC_VIEWS, TABLE_SPECS
from atlas.diff import run_diff
from atlas.mcp_server import AtlasMCPServer, create_http_server
from atlas.query import AtlasClient
from atlas.registry import load_countries, load_countries_doc, load_products, load_products_doc
from atlas.schema import load_schema, validate_instance, validate_rows
from atlas.vaccines import MILESTONE_FIELDS, build_vaccine_milestones, read_csv


class TestSchemasAndRegistries(unittest.TestCase):
    def test_products_registry_schema_and_counts(self) -> None:
        doc = load_products_doc()
        self.assertEqual(validate_instance(doc, load_schema("registry_products")), [])
        self.assertEqual(len(load_products("vaccine")), 12)
        self.assertEqual(len(load_products("medicine")), 10)
        self.assertEqual(len(load_products("diagnostic")), 4)
        self.assertEqual(len(load_products("biologic")), 4)
        self.assertEqual(len(load_products()), 30)

    def test_countries_registry_schema_and_counts(self) -> None:
        doc = load_countries_doc()
        self.assertEqual(validate_instance(doc, load_schema("registry_countries")), [])
        self.assertEqual(len(load_countries("vaccine")), 33)
        self.assertEqual(len(load_countries("medicine")), 33)
        self.assertEqual(len(load_countries("diagnostic")), 33)
        self.assertEqual(len(load_countries("biologic")), 33)
        self.assertEqual(len(load_countries()), 33)

    def test_decisions_ledger_valid(self) -> None:
        schema = load_schema("decision")
        lines = [ln for ln in (REPO / "DECISIONS.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
        self.assertGreaterEqual(len(lines), 16)
        ids = set()
        for line in lines:
            rec = json.loads(line)
            self.assertEqual(validate_instance(rec, schema), [])
            self.assertNotIn(rec["decision_id"], ids)
            ids.add(rec["decision_id"])

    def test_schema_validator_rejects_bad_rows(self) -> None:
        schema = load_schema("products")
        bad = {
            "product_id": "INVALID-ID",
            "display_name": "",
            "modality": "unknown_modality",
            "entity_granularity": "brand_presentation",
            "therapeutic_area": "HIV",
            "specification": "tab",
            "manufacturer": "",
            "who_product_ids": "",
            "nra_of_record": "",
            "approval_route": "",
            "definition": "",
            "extra_unexpected": "boom",
        }
        errs = validate_instance(bad, schema)
        self.assertGreaterEqual(len(errs), 4)

    def test_legacy_scripts_read_declarative_registry(self) -> None:
        scripts_dir = str(REPO / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import build_m4_m5
        import check_registers
        import fetch_who_pq
        import verify_m2

        self.assertEqual(set(fetch_who_pq.PRODUCT_PAGES), {p["product_id"] for p in load_products("vaccine")})
        self.assertEqual(set(verify_m2.LIST_NAMES), {p["product_id"] for p in load_products("vaccine")})
        self.assertEqual(set(check_registers.BRANDS), {p["product_id"] for p in load_products("vaccine")})
        self.assertIn("pneumosil", check_registers.GENERIC_BY_MAKER)
        self.assertEqual(set(build_m4_m5.WHO_INTRO_NAME), {p["product_id"] for p in load_products("vaccine")})
        self.assertEqual(build_m4_m5.TYPE_WITHOUT_LABEL, {"gardasil9": "hpv"})


class TestIntervalMathAndPureBuild(unittest.TestCase):
    def test_interval_boundaries(self) -> None:
        self.assertEqual(interval("2024-02-15", "day"), (dt.date(2024, 2, 15), dt.date(2024, 2, 15)))
        self.assertEqual(interval("2024-02", "month"), (dt.date(2024, 2, 1), dt.date(2024, 2, 29)))
        self.assertEqual(interval("2023", "year"), (dt.date(2023, 1, 1), dt.date(2023, 12, 31)))
        self.assertEqual(months(365), 12.0)

    def test_pure_vaccine_rebuild_matches_current_grid(self) -> None:
        rebuilt = build_vaccine_milestones()
        n_ctry = len(load_countries("vaccine"))
        self.assertEqual(len(rebuilt), 12 * 2 + 12 * n_ctry * 4)
        rebuilt_map = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in rebuilt}
        cur_rows = read_csv(DATA / "milestones.csv")
        cur_map = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in cur_rows}
        self.assertEqual(set(rebuilt_map), set(cur_map))
        for key, expected in cur_map.items():
            for field in MILESTONE_FIELDS:
                self.assertEqual(
                    rebuilt_map[key][field],
                    expected[field],
                    f"Mismatch on {key}.{field}",
                )


class TestUnifiedBuildCheckAndDiff(unittest.TestCase):
    def test_unified_tables_pass_all_schemas_and_lag_parity(self) -> None:
        for csv_name, schema_name in (
            ("products.csv", "products"),
            ("countries.csv", "countries"),
            ("sources.csv", "sources"),
            ("milestones.csv", "milestones"),
            ("caveats.csv", "caveats"),
            ("lags.csv", "lags"),
            ("prices_annual.csv", "prices_annual"),
            ("lag_prices.csv", "lag_prices"),
            ("findings.csv", "findings"),
            ("context_country.csv", "context_country"),
        ):
            rows = read_csv(UNIFIED / csv_name)
            self.assertGreater(len(rows), 0, f"{csv_name} is empty")
            self.assertEqual(validate_rows(rows, schema_name), [], f"{csv_name} failed schema validation")

        u_lags = {(r["modality"], r["product_id"], r["iso3"], r["segment"]): r for r in read_csv(UNIFIED / "lags.csv")}
        for mod, path in (
            ("vaccine", DATA / "analysis" / "lags.csv"),
            ("medicine", MED / "analysis" / "lags.csv"),
        ):
            for r in read_csv(path):
                uni = u_lags[(mod, r["product_id"], r["iso3"], r["segment"])]
                for f in ("lag_low_months", "lag_high_months", "status", "bound"):
                    self.assertEqual(uni[f], r[f], f"Lag parity mismatch on {(mod, r['product_id'], r['iso3'], r['segment'], f)}")
        # Verify diagnostic and biologic grids exist directly in unified lags
        self.assertEqual(len([k for k in u_lags if k[0] == "diagnostic"]), 4 * 33 * 9)
        self.assertEqual(len([k for k in u_lags if k[0] == "biologic"]), 4 * 33 * 9)

    def test_atlas_check_passes_zero_errors(self) -> None:
        code = run_check()
        self.assertEqual(code, 0)
        summary = json.loads((DATA / "checks" / "atlas_qc_summary.json").read_text(encoding="utf-8"))
        self.assertTrue(summary["passed"])
        self.assertEqual(summary["totals"]["error"], 0)

    def test_atlas_diff_detects_synthetic_baseline_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            shutil.copy(UNIFIED / "milestones.csv", base / "milestones.csv")
            shutil.copy(UNIFIED / "findings.csv", base / "findings.csv")

            # Mutate one row in baseline to simulate a newly found milestone in current
            rows = read_csv(base / "milestones.csv")
            rows[0]["date"] = "2000-01-01"
            with (base / "milestones.csv").open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)

            buf = io.StringIO()
            old_stdout = sys.stdout
            try:
                sys.stdout = buf
                rc = run_diff(baseline_dir=base, markdown=True)
            finally:
                sys.stdout = old_stdout
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertIn("1 changed", out)
            self.assertIn("2000-01-01", out)


class TestWeek3CompilationAndDiscovery(unittest.TestCase):
    def test_dist_artifacts_manifest_and_metadata_valid(self) -> None:
        manifest_path = DIST / "release_manifest.json"
        self.assertTrue(manifest_path.is_file(), "Run `python3 -m atlas compile` first")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(manifest["artifact_count"], 30)

        for rel, meta in manifest["artifacts"].items():
            fpath = DIST / rel
            self.assertTrue(fpath.is_file(), f"Missing manifest artifact: {rel}")
            self.assertEqual(fpath.stat().st_size, meta["bytes"], f"Size mismatch on {rel}")
            self.assertEqual(sha256_file(fpath), meta["sha256"], f"SHA-256 mismatch on {rel}")

        datapkg = json.loads((DIST / "datapackage.json").read_text(encoding="utf-8"))
        self.assertEqual(datapkg["profile"], "tabular-data-package")
        self.assertEqual(len(datapkg["resources"]), len(TABLE_SPECS))

        croissant = json.loads((DIST / "croissant.json").read_text(encoding="utf-8"))
        self.assertEqual(croissant["conformsTo"], "http://mlcommons.org/croissant/1.0")
        self.assertEqual(len(croissant["recordSet"]), len(TABLE_SPECS))

        openapi = json.loads((DIST / "openapi.json").read_text(encoding="utf-8"))
        self.assertEqual(openapi["openapi"], "3.1.0")
        for route in ("/health", "/llms.txt", "/mcp", "/v1/lags", "/v1/bottlenecks", "/v1/provenance/{product_id}/{milestone_code}"):
            self.assertIn(route, openapi["paths"])

        llms_txt = (DIST / "llms.txt").read_text(encoding="utf-8")
        with AtlasClient() as client:
            vt = client.query_lags(modality="vaccine", segment="Total", role="first_introduction", include_rows=False)["summary"]
            mt = client.query_lags(modality="medicine", segment="Total", m6_scope="national_programme", include_rows=False)["summary"]
        self.assertIn(f"{vt['median_low_months']}..{vt['median_high_months']}", llms_txt)
        self.assertIn(f"{mt['median_low_months']}..{mt['median_high_months']}", llms_txt)
        self.assertGreater(len((DIST / "llms-full.txt").read_text(encoding="utf-8")), 5000)

    def test_sqlite_tables_and_epistemic_views(self) -> None:
        with AtlasClient() as client:
            tables = {
                r["name"]
                for r in client.run_sql("SELECT name FROM sqlite_master WHERE type='table'")["results"]
            }
            self.assertEqual(tables, set(TABLE_SPECS))
            views = {
                r["name"]
                for r in client.run_sql("SELECT name FROM sqlite_master WHERE type='view'")["results"]
            }
            self.assertEqual(views, {v[0] for v in EPISTEMIC_VIEWS})


class TestWeek3QueryEngineMcpAndRest(unittest.TestCase):
    def test_atlas_client_epistemic_invariants_and_sql_guard(self) -> None:
        with AtlasClient() as client:
            self.assertEqual(client.list_products()["count"], 30)
            self.assertEqual(client.list_countries()["count"], 33)
            self.assertGreaterEqual(client.list_findings()["count"], 150)

            r21 = client.get_product_dossier("r21")
            self.assertEqual(r21["total_lag_summary"]["clean_pairs"], 0)
            self.assertIsNone(r21["total_lag_summary"]["median_low_months"])

            for grp in ("segment", "product", "country", "cohort", "m6_scope", "regulatory_pathway"):
                res = client.get_bottleneck_breakdown(modality="medicine", group_by=grp)
                self.assertGreater(len(res["breakdown"]), 0, f"Empty breakdown for {grp}")

            with self.assertRaises(KeyError):
                client.get_product_dossier("nonexistent_product")
            with self.assertRaises(KeyError):
                client.get_country_dossier("XXX")
            with self.assertRaises(ValueError):
                client.run_sql("DELETE FROM products")
            with self.assertRaises(ValueError):
                client.run_sql("PRAGMA table_info(products)")

    def test_mcp_stdio_and_http_rest_endpoints(self) -> None:
        import threading
        import urllib.error
        import urllib.request

        # 1. In-process JSON-RPC protocol checks
        mcp = AtlasMCPServer()
        self.assertIsNone(mcp.handle_jsonrpc({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        init = mcp.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}})
        self.assertEqual(init["result"]["protocolVersion"], "2025-03-26")
        bad_tool = mcp.handle_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "no_such_tool", "arguments": {}}})
        self.assertTrue(bad_tool["result"]["isError"])

        # 2. Subprocess stdio transport (`python3 -m atlas mcp`)
        req_lines = "\n".join(
            json.dumps(r)
            for r in (
                {"jsonrpc": "2.0", "id": 1, "method": "ping"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            )
        ) + "\n"
        proc = subprocess.run(
            [sys.executable, "-m", "atlas", "mcp"],
            input=req_lines,
            text=True,
            capture_output=True,
            cwd=str(REPO),
            check=True,
        )
        replies = [json.loads(ln) for ln in proc.stdout.strip().splitlines()]
        self.assertEqual(len(replies), 2)
        self.assertEqual(len(replies[1]["result"]["tools"]), 9)

        # 3. Live local HTTP REST + Streamable HTTP MCP server
        srv = create_http_server("127.0.0.1", 0)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{port}"
            with urllib.request.urlopen(base + "/health") as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("Access-Control-Allow-Origin"), "*")
            with urllib.request.urlopen(base + "/v1/provenance/len_inj/M6?iso3=KEN") as resp:
                prov = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(prov["milestone"]["date"], "2026-02-26")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(base + "/v1/products/not_real")
            self.assertEqual(ctx.exception.code, 404)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_20_question_ai_agent_benchmark_and_notebooks(self) -> None:
        bench_dir = str(REPO / "benchmarks")
        if bench_dir not in sys.path:
            sys.path.insert(0, bench_dir)
        import agent_eval_20q

        report = agent_eval_20q.run_benchmark(write_reports=False)
        self.assertEqual(report["passed"], 20, report)
        self.assertEqual(report["total"], 20)
        self.assertTrue(report["zero_misquoted_bounds"])
        self.assertTrue(report["provenance_100pct"])

        nbs = sorted((REPO / "notebooks").glob("*.ipynb"))
        self.assertEqual(len(nbs), 3)
        for nb_path in nbs:
            nb = json.loads(nb_path.read_text(encoding="utf-8"))
            self.assertEqual(nb["nbformat"], 4)
            ns: dict[str, object] = {}
            for cell in nb["cells"]:
                if cell["cell_type"] == "code":
                    exec(compile("".join(cell["source"]), nb_path.name, "exec"), ns)


class TestPublishedQueriesAndSqlLimits(unittest.TestCase):
    """What people copy gives the headline, and no SQL query can hold a server."""

    PAGES = (
        "README.md",
        "distribution/huggingface/README.md",
        "deploy/cloudflare-worker/README.md",
        "dist/llms.txt",
        "dist/llms-full.txt",
        "web/js/app.js",
        "web/js/sql_lab.js",
    )
    HEADLINE_QUERY = re.compile(r"SELECT modality, COUNT\(\*\).*?GROUP BY modality", re.S)
    AVERAGE = re.compile(r"\b(?:AVG|MEDIAN)\(")
    ENDLESS = "WITH c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT COUNT(*) FROM c"
    HUGE_JOIN = "SELECT a.product_id FROM lags a, lags b, lags c"

    @staticmethod
    def figures(summary: dict) -> tuple:
        return summary["clean_pairs"], summary["median_low_months"], summary["median_high_months"]

    def setUp(self) -> None:
        self.client = AtlasClient()
        self.addCleanup(self.client.close)
        total = {"segment": "Total", "include_rows": False}
        self.headline = {
            "vaccine": self.figures(self.client.query_lags(modality="vaccine", role="first_introduction", **total)["summary"]),
            "medicine": self.figures(self.client.query_lags(modality="medicine", m6_scope="national_programme", **total)["summary"]),
        }

    def assert_headline(self, rows: list[dict], where: str) -> None:
        found = {r["modality"]: tuple(r.values())[1:4] for r in rows}
        self.assertEqual({m: found[m] for m in self.headline}, self.headline, where)

    def test_published_queries_give_the_headline(self) -> None:
        for page in self.PAGES:
            text = (REPO / page).read_text(encoding="utf-8")
            queries = self.HEADLINE_QUERY.findall(text)
            self.assertTrue(queries, page)
            averages = len(self.AVERAGE.findall(text))
            self.assertEqual(averages, len(self.AVERAGE.findall(" ".join(queries))), f"{page} has an average that this test does not check")
            for query in queries:
                self.assert_headline(self.client.run_sql(re.sub(r"'[^']*/lags\.parquet'", "lags", query))["results"], page)
        for path in [REPO / page for page in self.PAGES] + sorted((REPO / "notebooks").glob("*.ipynb")):
            for call in re.findall(r"query_lags\(([^)]*)\)", path.read_text(encoding="utf-8")):
                if "medicine" in call and "Total" in call:
                    self.assertIn("national_programme", call, path.name)

    def test_country_coverage_queries_count_the_headline_pairs(self) -> None:
        page = (REPO / "web/js/sql_lab.js").read_text(encoding="utf-8")
        presets = dict(re.findall(r'id: "(\w+)",\s+label: "[^"]+",\s+sql: `([^`]+)`', page))
        self.assertEqual(len(presets), page.count(" sql: `"))
        results = {name: self.client.run_sql(sql)["results"] for name, sql in presets.items()}
        self.assertEqual([name for name, rows in results.items() if not rows], [])
        notebook = json.loads((REPO / "notebooks/03_price_vs_lag_analysis.ipynb").read_text(encoding="utf-8"))
        code = "\n".join("".join(cell["source"]) for cell in notebook["cells"])
        context = self.client.run_sql(re.search(r"SELECT ctx\.iso3.*?(?=''')", code, re.S).group())["results"]
        for rows, vaccines, medicines in ((results["country_readiness"], "clean_vax", "clean_med"), (context, "vax_clean_n", "med_clean_n")):
            self.assertEqual(sum(r[vaccines] for r in rows), self.headline["vaccine"][0])
            self.assertEqual(sum(r[medicines] for r in rows), self.headline["medicine"][0])

    def test_medicine_summaries_count_national_programmes_only(self) -> None:
        for country in load_countries():
            iso3 = country["iso3"]
            own = self.client.query_lags(modality="medicine", segment="Total", m6_scope="national_programme", iso3=iso3, include_rows=False)
            dossier = self.client.get_country_dossier(iso3)
            self.assertEqual(self.figures(dossier["medicine_total_lag_summary"]), self.figures(own["summary"]), iso3)
        segments = self.client.get_bottleneck_breakdown(modality="medicine", group_by="segment")
        self.assertEqual(self.figures({r["group"]: r for r in segments["breakdown"]}["Total"]), self.headline["medicine"])
        self.assertIn("national programmes only", " ".join(segments["warnings"]))
        for group_by in ("country", "cohort"):
            rows = self.client.get_bottleneck_breakdown(modality="medicine", group_by=group_by)["breakdown"]
            self.assertEqual(sum(r["clean_pairs"] for r in rows), self.headline["medicine"][0], group_by)
        # Figures about one product count every rollout, and must say so.
        by_product = self.client.get_bottleneck_breakdown(modality="medicine", group_by="product")
        self.assertIn("count every m6_scope", " ".join(by_product["warnings"]))
        for product in load_products("medicine"):
            dossier = self.client.get_product_dossier(product["product_id"])
            scopes = set(dossier["total_lag_summary"]["m6_scope_breakdown"])
            if scopes - {"national_programme"}:
                self.assertRegex(" ".join(dossier["warnings"]), "multiple m6_scope|not a national programme", product["product_id"])

    def test_local_sql_tool_stops_long_and_large_queries(self) -> None:
        slow_rows = "SELECT COUNT(*) FROM lags a, lags b WHERE hex(zeroblob(40000)) || a.iso3 LIKE '%' || hex(zeroblob(490)) || '1'"
        with mock.patch("atlas.query.SQL_TIME_LIMIT_S", 0.5):
            for sql in (self.ENDLESS, slow_rows):
                started = time.monotonic()
                with self.assertRaisesRegex(ValueError, "stopped after 0.5 seconds"):
                    self.client.run_sql(sql)
                self.assertLess(time.monotonic() - started, 3)
        first = self.client.run_sql(self.HUGE_JOIN, limit=3)
        self.assertEqual((first["row_count"], first["truncated"]), (3, True))
        whole = self.client.run_sql("SELECT iso3 FROM countries", limit=len(load_countries()))
        self.assertEqual((whole["row_count"], whole["truncated"]), (len(load_countries()), False))
        with self.assertRaisesRegex(ValueError, "larger than 2 MB"):
            self.client.run_sql("SELECT hex(zeroblob(40000)) FROM lags")
        with self.assertRaisesRegex(ValueError, "no such column: nope"):
            self.client.run_sql("SELECT nope FROM lags")

    def ask_live_api(self, requests: list[dict]) -> dict:
        """Send requests to the Netlify function. Node runs its TypeScript directly from version 22.18."""
        node = shutil.which("node")
        version = subprocess.run([node, "--version"], capture_output=True, text=True, check=True).stdout.strip() if node else "none"
        if [int(part) for part in re.findall(r"\d+", version)[:2]] < [22, 18]:
            reason = f"testing the live API needs Node 22.18 or later, found {version}"
            self.assertNotIn("GITHUB_ACTIONS", os.environ, reason)
            self.skipTest(reason)
        proc = subprocess.run(
            [node, "--no-warnings", str(REPO / "tests" / "netlify_client.mjs")],
            input=json.dumps(requests), capture_output=True, text=True, cwd=REPO, timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout.splitlines()[-1])

    def test_live_api_gives_the_headline_and_stops_long_and_large_queries(self) -> None:
        def sql_call(sql: str, **arguments: object) -> dict:
            return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "run_sql", "arguments": {"sql": sql, **arguments}}}

        def error(answer: dict) -> str:
            self.assertTrue(answer["result"]["isError"], answer)
            return json.loads(answer["result"]["content"][0]["text"])["error"]

        countries = [c["iso3"] for c in load_countries()]
        headline_query = next(q for q in self.HEADLINE_QUERY.findall((REPO / "web/js/sql_lab.js").read_text(encoding="utf-8")))
        ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        requests = {
            "headline": {"path": "/mcp", "body": sql_call(headline_query)},
            "first rows": {"path": "/mcp", "body": sql_call(self.HUGE_JOIN, limit=3)},
            "bad limit": {"path": "/mcp", "body": sql_call("SELECT iso3 FROM lags", limit="many")},
            "endless batch": {"path": "/mcp", "body": [sql_call(self.ENDLESS)] * 3},
            "large value": {"path": "/mcp", "body": sql_call("SELECT length(hex(zeroblob(900000000)))")},
            "large result": {"path": "/mcp", "body": sql_call("SELECT hex(zeroblob(10000)) FROM lags", limit=500)},
            "misspelt": {"path": "/mcp", "body": sql_call("SELECT nope FROM lags")},
            "long batch": {"path": "/mcp", "body": [ping] * 21},
            "segments": {"path": "/v1/bottlenecks?modality=medicine&group_by=segment"},
            **{iso3: {"path": f"/v1/countries/{iso3}"} for iso3 in countries},
        }
        live = self.ask_live_api(list(requests.values()))
        answers = dict(zip(requests, live["answers"]))
        body = {name: answer["body"] for name, answer in answers.items()}

        self.assert_headline(body["headline"]["result"]["structuredContent"]["results"], "live API")
        self.assertEqual(self.figures({r["group"]: r for r in body["segments"]["breakdown"]}["Total"]), self.headline["medicine"])
        for iso3 in countries:
            local = self.client.get_country_dossier(iso3)["medicine_total_lag_summary"]
            self.assertEqual(self.figures(body[iso3]["medicine_total_lag_summary"]), self.figures(local), iso3)

        first = body["first rows"]["result"]["structuredContent"]
        self.assertEqual((first["row_count"], first["truncated"]), (3, True))
        self.assertEqual(body["bad limit"]["result"]["structuredContent"]["row_count"], 200)
        self.assertEqual(["5 seconds" in error(answer) for answer in body["endless batch"]], [True] * 3)
        self.assertLess(answers["endless batch"]["seconds"], 8, "one batch shares one time allowance")
        if sys.platform == "linux":
            self.assertIn("256 MB of memory", error(body["large value"]))
        self.assertIn("larger than 2 MB", error(body["large result"]))
        self.assertIn("no such column: nope", error(body["misspelt"]))
        self.assertEqual(answers["long batch"]["status"], 400)
        self.assertEqual(live["config"]["rateLimit"]["windowLimit"], 100)


class TestWeek4InteractiveWebAtlas(unittest.TestCase):
    def test_web_assets_synced_and_zero_hardcoded_medians(self) -> None:
        expected = [
            "index.html",
            "styles.css",
            "js/app.js",
            "js/charts.js",
            "js/epistemic.js",
            "js/sql_lab.js",
        ]
        manifest = json.loads((DIST / "release_manifest.json").read_text(encoding="utf-8"))
        for rel in expected:
            src = REPO / "web" / rel
            dst = DIST / rel
            self.assertTrue(src.is_file(), f"Missing web source {rel}")
            self.assertTrue(dst.is_file(), f"Missing compiled dist web asset {rel}")
            self.assertEqual(sha256_file(src), sha256_file(dst), f"dist/{rel} out of sync with web/{rel}")
            self.assertIn(rel, manifest["artifacts"])

            # Guard against manually typed headline medians in the Web Atlas source
            text = src.read_text(encoding="utf-8")
            for forbidden in ("92.1", "94.7", "24.4", "36.1"):
                self.assertNotIn(forbidden, text, f"Hardcoded headline stat {forbidden} found in web/{rel}")

    def test_web_spa_routes_static_assets_and_traversal_guard(self) -> None:
        import threading
        import urllib.error
        import urllib.request

        srv = create_http_server("127.0.0.1", 0)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{port}"

            # 1. Browser HTML Accept header on / and all canonical SPA routes
            for route in ("/", "/waterfall", "/cohorts", "/prices", "/products/r21", "/countries/KEN", "/sql", "/methodology"):
                req = urllib.request.Request(base + route, headers={"Accept": "text/html,application/xhtml+xml"})
                with urllib.request.urlopen(req) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn("text/html", resp.headers.get("Content-Type", ""))
                    body = resp.read().decode("utf-8")
                    self.assertIn("Access Lag Atlas", body)

            # 2. JSON API discovery still works on / when Accept is application/json and on /api
            req_json = urllib.request.Request(base + "/", headers={"Accept": "application/json"})
            with urllib.request.urlopen(req_json) as resp:
                self.assertEqual(resp.status, 200)
                doc = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(doc["name"], "Access Lag Atlas API")

            # 3. Static assets & compiled Parquet served with proper MIME types
            for path, mime_part in (
                ("/styles.css", "text/css"),
                ("/js/app.js", "application/javascript"),
                ("/js/epistemic.js", "application/javascript"),
                ("/atlas_bundle.json", "application/json"),
                ("/parquet/lags.parquet", "application/octet-stream"),
            ):
                with urllib.request.urlopen(base + path) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn(mime_part, resp.headers.get("Content-Type", ""))
                    self.assertGreater(len(resp.read()), 100)

            # 4. Path traversal outside dist/ must be rejected
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(base + "/js/../../METHODOLOGY.md")
            self.assertEqual(ctx.exception.code, 404)
        finally:
            srv.shutdown()
            srv.server_close()


class TestWeek5AutonomousAgentOS(unittest.TestCase):
    def test_watcher_registry_schema_and_groups(self) -> None:
        from atlas.watcher import load_watchers, load_watchers_doc, run_watch

        doc = load_watchers_doc()
        self.assertEqual(validate_instance(doc, load_schema("registry_watchers")), [])
        self.assertEqual(len(load_watchers("weekly_global_feeds")), 8)
        self.assertEqual(len(load_watchers("monthly_nra_registers")), 16)
        self.assertEqual(len(load_watchers("dedicated_js_nra_portals")), 18)
        self.assertTrue(all(w["tls_strict"] and w["never_bypass_bot_gate"] for w in load_watchers("all")))

        rep = run_watch(group="all", mode="dry-run")
        self.assertEqual(rep["watcher_count"], 42)
        self.assertEqual(rep["error_count"], 0)

    def test_github_workflows_and_issue_template_present(self) -> None:
        expected_files = [
            ".github/ISSUE_TEMPLATE/submit_primary_evidence.yml",
            ".github/workflows/pr-verify.yml",
        ]
        # These read archived files or commit new ones, so they belong only where the archive is.
        archive_only = [
            ".github/workflows/watcher-weekly.yml",
            ".github/workflows/watcher-monthly-nra.yml",
            ".github/workflows/watcher-js-portals.yml",
            ".github/workflows/evidence-intake.yml",
            ".github/workflows/tier1-weekly-batch.yml",
        ]
        if ARCHIVE_INCLUDED:
            expected_files += archive_only
        else:
            self.assertEqual([rel for rel in archive_only if (REPO / rel).exists()], [])
        for rel in expected_files:
            p = REPO / rel
            self.assertTrue(p.is_file(), f"Missing workflow/template: {rel}")
            self.assertGreater(len(p.read_text(encoding="utf-8")), 300)

    @unittest.skipUnless(ARCHIVE_INCLUDED, "the watcher workflows run where the archive is kept")
    def test_one_monthly_watcher_schedule_that_cannot_edit_the_repository(self) -> None:
        def active(name: str) -> list[str]:
            text = (REPO / f".github/workflows/watcher-{name}.yml").read_text(encoding="utf-8")
            return [ln.strip() for ln in text.splitlines() if not ln.strip().startswith("#")]

        for name in ("weekly", "js-portals"):
            self.assertNotIn("schedule:", active(name), name)
        monthly = active("monthly-nra")
        self.assertEqual([ln for ln in monthly if ln.startswith("- cron:")], ['- cron: "0 7 1 * *"'])
        self.assertIn("contents: read", monthly)
        self.assertFalse([ln for ln in monthly if "git push" in ln or "gh pr" in ln])

    @unittest.skipIf(ARCHIVE_INCLUDED, "the archived files belong in this repository")
    def test_no_archived_file_is_committed(self) -> None:
        if not (REPO / ".git").exists():
            self.skipTest("not a git checkout")
        proc = subprocess.run(
            ["git", "-C", str(REPO), "ls-files", "sources"], capture_output=True, text=True, check=True
        )
        self.assertEqual(proc.stdout.split(), ["sources/README.md", "sources/manifest.csv"])

    def test_every_watcher_address_has_an_archived_copy_on_record(self) -> None:
        from atlas.watcher import _baseline_row, load_manifest_rows, load_watchers

        rows = load_manifest_rows()
        missing = [
            (w["watcher_id"], url)
            for w in load_watchers("all")
            for track in w.get("tracks", [])
            for url in track["urls"]
            if _baseline_row(url, w["archive_subdir"], rows) is None
        ]
        self.assertEqual(missing, [])

    @unittest.skipUnless(ARCHIVE_INCLUDED, "reads the archived files, which are not in this repository")
    def test_every_watcher_baseline_was_downloaded_from_the_address_it_tracks(self) -> None:
        from atlas.watcher import load_manifest_rows, load_watchers, run_watch

        url_of = {r["path"]: r["url"] for r in load_manifest_rows()}
        rep = run_watch(group="all", mode="dry-run")
        self.assertEqual([(e["watcher_id"], e["reason"]) for e in rep["watchers"] if e["status"] == "baseline_mismatch"], [])
        for entry in rep["watchers"]:
            for track in entry["tracks"]:
                with self.subTest(watcher=entry["watcher_id"], track=track["label"]):
                    self.assertEqual([url_of[p] for p in track["baseline_paths"]], track["urls"])
        by_hand = {e["watcher_id"] for e in rep["watchers"] if e["status"] == "check_by_hand"}
        self.assertEqual(by_hand, {w["watcher_id"] for w in load_watchers("all") if not w.get("tracks")})

    def test_watcher_reports_real_changes_and_nothing_else(self) -> None:
        import contextlib
        import gzip
        import hashlib
        import io
        import tempfile
        from unittest import mock

        from atlas import watcher

        csv_url, page_url, zip_url = (f"https://example.org/{n}" for n in ("list.csv", "page", "book.xlsx"))

        def book(cell: str, stamp: str) -> bytes:
            import zipfile

            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("docProps/core.xml", stamp)
                zf.writestr(
                    "xl/worksheets/sheet1.xml",
                    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
                    f"<row><c><v>{cell}</v></c></row><row><c t=\"inlineStr\"><is><t>Created: {stamp}</t></is></c></row>"
                    "</sheetData></worksheet>",
                )
            return buf.getvalue()

        page = "<html><script src='recaptcha.js'></script><input value='{token}'><table><tr><td>{row}</td></tr></table></html>"
        old = {
            csv_url: b"id,name\n1,a\n2,b\n",
            page_url: page.format(token="t1", row="Product A").encode(),
            zip_url: book("1", "monday"),
        }
        tracks = [
            {"label": "list", "compare": "csv_lines", "urls": [csv_url]},
            {"label": "page", "compare": "html_rows", "urls": [page_url]},
            {"label": "book", "compare": "xlsx_rows", "urls": [zip_url], "ignore": "^Created: .*"},
        ]
        watch = {
            "watcher_id": "w", "name": "W", "group": "weekly_global_feeds", "modality": "all",
            "url": "https://example.org/", "expected_tier": 1, "archive_subdir": "sources/w", "tracks": tracks,
        }

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "sources/w/2026-01-01").mkdir(parents=True)
            rows = []

            def archive(name: str, url: str, body: bytes, when: str) -> None:
                stored = gzip.compress(body) if name.endswith(".gz") else body
                (root / "sources/w/2026-01-01" / name).write_bytes(stored)
                rows.append({
                    "path": f"sources/w/2026-01-01/{name}", "url": url, "retrieved_at_utc": when,
                    "sha256": hashlib.sha256(stored).hexdigest(),
                })

            archive("list.csv.gz", csv_url, old[csv_url], "2026-01-02T00:00:00Z")
            archive("z_older_list.csv", csv_url, b"id,name\n1,a\n", "2026-01-01T00:00:00Z")
            archive("page.html", page_url, old[page_url], "2026-01-01T00:00:00Z")
            archive("book.xlsx", zip_url, old[zip_url], "2026-01-01T00:00:00Z")
            archive("zz_unrelated.html", "https://example.org/other", b"<html></html>", "2026-02-01T00:00:00Z")

            def run(**live) -> dict:
                bodies = {**old, **{k: v for k, v in zip((csv_url, page_url, zip_url), (live.get("csv"), live.get("page"), live.get("book"))) if v}}
                fetch = lambda url, send_as: bodies[url] if isinstance(bodies[url], dict) else {"fetch_status": "ok", "raw": bodies[url]}
                with (
                    mock.patch.object(watcher, "load_watchers", return_value=[watch]),
                    mock.patch.object(watcher, "load_manifest_rows", return_value=rows),
                    mock.patch.object(watcher, "_polite_fetch", side_effect=fetch),
                    mock.patch.object(watcher, "PAUSE_SECONDS", 0),
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    rep = watcher.run_watch(mode="live", repo_root=root, markdown_path=root / "report.md")
                return {"tracks": [t["status"] for t in rep["watchers"][0]["tracks"]], **rep}

            # Same content: a new page token, a reordered list and a workbook with a new date stamp are not changes
            same = run(csv=b"id,name\r\n2,b\r\n1,a\r\n", page=page.format(token="t2", row="Product A").encode(), book=book("1", "tuesday"))
            self.assertEqual(same["tracks"], ["unchanged"] * 3)

            # New content is a change, with an example that cannot mention or link to anyone
            new = run(csv=old[csv_url] + b"3,`@someone\n", page=page.format(token="t2", row="Product B").encode(), book=book("2", "monday"))
            self.assertEqual((new["tracks"], new["changed_count"], new["recommended_tier"]), (["changed"] * 3, 1, 1))
            self.assertIn("  - New: `3,'@someone`", (root / "report.md").read_text(encoding="utf-8"))

            # An error page, a new layout, a challenge or a refusal is never a change
            blocked = {"fetch_status": "blocked_human_required", "reason": "HTTP 403"}
            bad = run(csv=b"<html>Sorry</html>", page=b"<html>New layout</html>", book=blocked)
            self.assertEqual((bad["tracks"], bad["changed_count"]), (["error", "error", "blocked_human_required"], 0))
            self.assertEqual(run(csv=b"<html>Verify you are human</html>")["tracks"][0], "blocked_human_required")

            # A baseline that cannot be trusted is flagged instead of compared
            (root / "sources/w/2026-01-01/page.html").write_bytes(b"edited")
            rows[:] = [r for r in rows if r["url"] != zip_url]
            wrong = run()
            self.assertEqual((wrong["tracks"], wrong["mismatch_count"]), (["unchanged", "baseline_mismatch", "baseline_mismatch"], 1))

    def test_survival_median_counts_waiting_countries(self) -> None:
        from atlas.build import survival_median

        self.assertEqual(survival_median([10.0, 20.0, 30.0], []), 20.0)
        # Two of four introduced; the other two were still waiting at 25 months.
        self.assertEqual(survival_median([10.0, 20.0], [25.0, 25.0]), 20.0)
        # Textbook product-limit case: 5/6 * 3/4 * 1/2 falls below one half at 30.
        self.assertEqual(survival_median([10.0, 20.0, 30.0], [15.0, 25.0, 40.0]), 30.0)
        self.assertIsNone(survival_median([10.0], [20.0, 20.0]))

    def test_headlines_show_waiting_countries_and_one_medicine_scope(self) -> None:
        from atlas.discovery import generate_llms_txt

        with AtlasClient() as client:
            vax = client.query_lags(modality="vaccine", segment="Total", role="first_introduction", include_rows=False)
            open_pairs = client.query_lags(modality="vaccine", segment="Total", include_rows=False)["summary"]["open_count"]
            self.assertEqual(vax["summary"]["not_introduced_count"], open_pairs)
            self.assertTrue(any("not introduced" in w for w in vax["warnings"]))
            waiting = client.list_findings(modality="vaccine", figure="total_M1_to_M6_counting_waiting")["findings"]
            self.assertEqual(len(waiting), 2)
            for row in waiting:
                self.assertGreater(row["waiting"], 0)
                self.assertGreater(row["median_low_months"], vax["summary"]["median_low_months"])
            national = client.query_lags(modality="medicine", segment="Total", m6_scope="national_programme", include_rows=False)["summary"]
            text = generate_llms_txt(client)
            self.assertIn(f"{national['median_low_months']}..{national['median_high_months']} months", text)
            self.assertNotIn("None", text)

    def test_only_bulk_feed_snapshots_can_auto_merge(self) -> None:
        import contextlib
        import io
        from unittest import mock

        from atlas import verifier
        from atlas.watcher import load_watchers

        def classify(files: list[str] | None = None, **kwargs):
            with contextlib.redirect_stdout(io.StringIO()):
                return verifier.run_verify(baseline_dir=REPO / "data" / "unified", changed_files=files, **kwargs)

        snapshot = ["sources/who_pq/2027-01-04/list.html", "sources/manifest.csv"]
        rep = classify(snapshot)
        self.assertEqual((rep["autonomy_tier"], rep["auto_merge_eligible"]), (0, True))

        for path, tier in (
            ("netlify/functions/api.mts", 2),
            ("web/js/app.js", 2),
            ("dist/js/app.js", 2),
            ("dist/index.html", 2),
            ("tests/test_atlas.py", 2),
            ("benchmarks/fire_drills.py", 2),
            ("pyproject.toml", 2),
            ("netlify.toml", 2),
            ("registry/watchers.json", 2),
            ("a_new_top_level_file", 2),
            ("dist/atlas_bundle.json", 1),
            ("data/unified/lags.csv", 1),
            ("data/extracted/unicef_vaccine_prices.csv", 1),
            ("sources/web/2027-01-04/page.html", 1),
        ):
            with self.subTest(path=path):
                rep = classify([*snapshot, path])
                self.assertEqual((rep["autonomy_tier"], rep["auto_merge_eligible"]), (tier, False))

        # Every tier 0 feed in the registry is on the list, and nothing else is
        feeds = {w["archive_subdir"].rstrip("/") + "/" for w in load_watchers("all") if w["expected_tier"] == 0}
        self.assertEqual(feeds, set(verifier.TIER0_SNAPSHOT_PREFIXES))

        # Editing an archived file, or not knowing what changed, needs a person
        for changes in ([("M", snapshot[0])], [("D", snapshot[0])], None):
            with self.subTest(changes=changes), mock.patch.object(verifier, "_detect_changes", return_value=changes):
                rep = classify()
                self.assertEqual((rep["autonomy_tier"], rep["auto_merge_eligible"]), (2, False))
        self.assertIsNone(verifier._detect_changes(REPO, base_ref="no-such-ref"))

        # An enabled LLM review that fails blocks auto-merge
        for status, verdict, ok in (("error", None, False), ("completed", None, False), ("completed", "APPROVE", True)):
            review = {"status": status, "provider": "x", "verdict": verdict, "notes": []}
            with self.subTest(status=status, verdict=verdict), mock.patch.object(
                verifier, "_optional_llm_review", return_value=review
            ):
                self.assertEqual(classify(snapshot, enable_llm=True)["auto_merge_eligible"], ok)

    def test_adversarial_screener_catches_scope_and_bound_traps(self) -> None:
        from atlas.verifier import screen_milestone_submission

        pilot_flags = screen_milestone_submission(
            milestone_code="M6",
            date="2024-05",
            evidence="Ministry of Health began a sub-national pilot in two districts in May 2024.",
            m6_scope="national_programme",
        )
        self.assertTrue(any(f["code"] == "m6_scope_pilot_mismatch" for f in pilot_flags))

        crp_flags = screen_milestone_submission(
            milestone_code="M3",
            date="2024-03-10",
            evidence="Approved via WHO CRP collaborative registration on 10 March 2024.",
            regulatory_pathway="who_crp",
            caveats=[],
        )
        self.assertTrue(any(f["code"] == "missing_upper_bound_caveat" for f in crp_flags))

    def test_both_end_to_end_autonomous_fire_drills_pass(self) -> None:
        bench_dir = str(REPO / "benchmarks")
        if bench_dir not in sys.path:
            sys.path.insert(0, bench_dir)
        import fire_drills

        rep = fire_drills.run_all_fire_drills(write_reports=False)
        self.assertTrue(rep["all_passed"], rep)
        self.assertEqual(rep["passed"], 2)
        self.assertEqual(rep["total"], 2)


class TestWeek6PublicReleaseAndCredibility(unittest.TestCase):
    def test_v1_academic_metadata_licenses_and_distribution_manifests(self) -> None:
        from atlas import DATASET_VERSION, __version__

        self.assertEqual(__version__, "1.2.0")
        self.assertEqual(DATASET_VERSION, "1.2.0")

        for rel in (
            "LICENSE",
            "LICENSE-DATA",
            "CITATION.cff",
            "codemeta.json",
            ".zenodo.json",
            "CHANGELOG.md",
            "distribution/huggingface/README.md",
            "distribution/mcp-registry/server.json",
            ".github/workflows/release-v1.yml",
            "audit/red_team_protocol.md",
        ):
            p = REPO / rel
            self.assertTrue(p.is_file(), f"Missing Week 6 release artifact: {rel}")
            self.assertGreater(len(p.read_text(encoding="utf-8")), 200)

        cff = (REPO / "CITATION.cff").read_text(encoding="utf-8")
        self.assertIn('version: "1.2.0"', cff)
        self.assertIn('license: "CC-BY-4.0"', cff)

        cm = json.loads((REPO / "codemeta.json").read_text(encoding="utf-8"))
        self.assertEqual(cm["version"], "1.2.0")
        zen = json.loads((REPO / ".zenodo.json").read_text(encoding="utf-8"))
        self.assertEqual(zen["version"], "1.2.0")
        self.assertEqual(zen["license"], "cc-by-4.0")

        mcp_reg = json.loads((REPO / "distribution" / "mcp-registry" / "server.json").read_text(encoding="utf-8"))
        self.assertEqual(mcp_reg["version"], "1.2.0")
        self.assertEqual(len(mcp_reg["capabilities"]["tools"]), 9)

        manifest = json.loads((DIST / "release_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["dataset_version"], "1.2.0")
        openapi = json.loads((DIST / "openapi.json").read_text(encoding="utf-8"))
        self.assertEqual(openapi["info"]["version"], "1.2.0")

    def test_reproducible_launch_brief_and_8_persona_red_team_audit(self) -> None:
        md_path = REPO / "reports" / "launch_investment_research_brief.md"
        html_path = REPO / "reports" / "launch_investment_research_brief.html"
        self.assertTrue(md_path.is_file())
        self.assertTrue(html_path.is_file())
        md = md_path.read_text(encoding="utf-8")
        self.assertGreater(len(md), 18_000)
        for expected_tok in ("v1.2.0", "33 countries", "Diagnostics", "Biologics", "Lenacapavir", "R21/Matrix-M", "Typbar-TCV", "@dataset"):
            self.assertIn(expected_tok, md)

        bench_dir = str(REPO / "benchmarks")
        if bench_dir not in sys.path:
            sys.path.insert(0, bench_dir)
        import red_team_audit

        rep = red_team_audit.run_red_team_audit(write_reports=False)
        self.assertTrue(rep["all_passed"], rep)
        self.assertEqual(rep["passed"], 8)
        self.assertEqual(rep["total"], 8)

    def test_wave1_national_register_renewal_forensics(self) -> None:
        with AtlasClient() as client:
            # ZAF SAHPRA: ROTAVAC 5 DROPS excluded from rotavac; R21 registered 2025-08-20; len_inj 2025-10-20
            zaf_rotavac = client.trace_provenance("rotavac", "M3", "ZAF")["milestone"]
            self.assertEqual(zaf_rotavac["status"], "not_found")
            self.assertIn("ROTAVAC 5 DROPS", zaf_rotavac["notes"])
            zaf_r21 = client.trace_provenance("r21", "M3", "ZAF")["milestone"]
            self.assertEqual(zaf_r21["date"], "2025-08-20")
            zaf_len = client.trace_provenance("len_inj", "M3", "ZAF")["milestone"]
            self.assertEqual(zaf_len["date"], "2025-10-20")

            # BWA BOMRA: BOT0801180 Gardasil renewal date (2026-06-19) rejected; year 2008 from BOT08 used
            bwa_g4 = client.trace_provenance("gardasil4", "M3", "BWA")["milestone"]
            self.assertEqual(bwa_g4["date"], "2008")
            self.assertEqual(bwa_g4["date_precision"], "year")

            # CMR DPML: Tivicay 1541601 renewal date (2022-03-25) rejected; year 2016 from AMM used; Prevenar 13 = 2012-09-20; Artesun = 2008-05-30 (8-digit AMM 15610621 tail year 21 not misread as 2006)
            cmr_dtg = client.trace_provenance("dtg50", "M3", "CMR")["milestone"]
            self.assertEqual(cmr_dtg["date"], "2016")
            self.assertEqual(cmr_dtg["date_precision"], "year")
            cmr_pcv = client.trace_provenance("prevenar13", "M3", "CMR")["milestone"]
            self.assertEqual(cmr_pcv["date"], "2012-09-20")
            cmr_as = client.trace_provenance("as_inj", "M3", "CMR")["milestone"]
            self.assertEqual(cmr_as["date"], "2008-05-30")

    def test_wave2_diagnostics_biologics_and_brazil_anvisa(self) -> None:
        with AtlasClient() as client:
            # Brazil ANVISA open registers across all 4 modalities
            self.assertEqual(client.trace_provenance("trastuzumab", "M3", "BRA")["milestone"]["date"], "1999-09-16")
            self.assertEqual(client.trace_provenance("rituximab", "M3", "BRA")["milestone"]["date"], "1998-06-29")
            self.assertEqual(client.trace_provenance("insulin_glargine", "M3", "BRA")["milestone"]["date"], "2000-11-10")
            self.assertEqual(client.trace_provenance("tocilizumab", "M3", "BRA")["milestone"]["date"], "2009-01-19")
            self.assertEqual(client.trace_provenance("prevenar13", "M3", "BRA")["milestone"]["date"], "2010-04-19")
            self.assertEqual(client.trace_provenance("rotarix", "M3", "BRA")["milestone"]["date"], "2005-07-11")
            self.assertEqual(client.trace_provenance("gardasil4", "M3", "BRA")["milestone"]["date"], "2006-08-28")
            self.assertEqual(client.trace_provenance("xpert_mtb_ultra", "M3", "BRA")["milestone"]["date"], "2018-02-19")
            self.assertEqual(client.trace_provenance("xpert_mtb_xdr", "M3", "BRA")["milestone"]["date"], "2022-03-14")
            self.assertEqual(client.trace_provenance("oraquick_hiv_st", "M3", "BRA")["milestone"]["date"], "2025-05-26")

            # Biologic M1/M2 & Approval->Registration clean median
            self.assertEqual(client.trace_provenance("trastuzumab", "M1")["milestone"]["date"], "1998-09-25")
            self.assertEqual(client.trace_provenance("trastuzumab", "M2")["milestone"]["date"], "2019-12-18")
            bio = client.query_lags(modality="biologic", segment="approval_to_registration", include_rows=False)["summary"]
            self.assertEqual(bio["clean_pairs"], 22)
            self.assertEqual(bio["bounded_or_excluded_count"], 14)
            self.assertGreater(bio["median_low_months"], 95.0)

            # Diagnostic GeneXpert M1->M6 has no clean pair (DEC-2026-12-25-01) & Global Fund USD prices
            dx = client.query_lags(modality="diagnostic", segment="Total", include_rows=False)["summary"]
            self.assertEqual(dx["clean_pairs"], 0)
            self.assertIsNone(dx["median_low_months"])
            self.assertEqual(dx["bound_breakdown"], {"lower_bound": 13, "unknown_bound": 18})
            dx_prices = client.get_price_vs_lag(modality="diagnostic")
            self.assertGreater(len(dx_prices["annual_price_series"]), 200)
            self.assertEqual({r["currency"] for r in dx_prices["annual_price_series"]}, {"USD"})

            # Wave 2 Asia/LatAm country dossiers & vaccines
            bra = client.get_country_dossier("BRA")
            self.assertEqual(len(bra["products"]), 30)
            self.assertEqual(bra["investment_context"]["who_region"], "PAHO")
            self.assertEqual(client.trace_provenance("typbar_tcv", "M6", "PAK")["milestone"]["date"], "2019-11")

    def test_prelaunch_audit_regressions_hf_ssrf_openapi_and_prices(self) -> None:
        from atlas.intake import _validate_public_https_url, process_intake
        from atlas.mcp_server import MCP_TOOLS
        import scripts.publish_hf as publish_hf

        # 1. SSRF guard rejects cloud metadata, loopback, localhost, and plaintext HTTP
        for bad_url in (
            "http://example.org/doc.pdf",
            "http://169.254.169.254/latest/meta-data/",
            "https://169.254.169.254/latest/meta-data/",
            "https://127.0.0.1/admin",
            "https://localhost/internal",
        ):
            with self.assertRaises(ValueError):
                _validate_public_https_url(bad_url)
            res = process_intake({
                "product_id": "xpert_mtb_ultra",
                "iso3": "KEN",
                "milestone_code": "M6",
                "date": "2020",
                "date_precision": "year",
                "source_url": bad_url,
                "evidence": "Kenya national TB programme rolled out Xpert MTB/RIF Ultra nationwide in 2020.",
                "m6_scope": "national_programme",
            })
            self.assertFalse(res["accepted"], f"Expected rejection for {bad_url}")

        # 2. OpenAPI & MCP tool schemas support all 4 modalities and 'not_eligible' Gavi phase
        openapi = json.loads((DIST / "openapi.json").read_text(encoding="utf-8"))
        lags_params = {p["name"]: p["schema"] for p in openapi["paths"]["/v1/lags"]["get"]["parameters"]}
        self.assertEqual(lags_params["modality"]["enum"], ["vaccine", "medicine", "diagnostic", "biologic"])
        self.assertIn("not_eligible", lags_params["gavi_transition_phase"]["enum"])
        self.assertNotIn("non_gavi", lags_params["gavi_transition_phase"]["enum"])

        q_tool = next(t for t in MCP_TOOLS if t["name"] == "query_lags")
        self.assertEqual(q_tool["inputSchema"]["properties"]["modality"]["enum"], ["vaccine", "medicine", "diagnostic", "biologic"])
        self.assertIn("not_eligible", q_tool["inputSchema"]["properties"]["gavi_transition_phase"]["enum"])

        # 3. lag_prices covers all 30 x 33 = 990 pairs including priced diagnostic pairs
        with AtlasClient() as client:
            dx_pvl = client.get_price_vs_lag(modality="diagnostic")
            self.assertEqual(dx_pvl["total_pairs"], 132)
            self.assertGreater(dx_pvl["priced_pairs"], 50)
            all_pvl = client.get_price_vs_lag()
            self.assertEqual(all_pvl["total_pairs"], 990)

        # 4. Segment C is M2 -> M4 (never M3 -> M4) in Web charts and Launch Brief
        charts_js = (REPO / "web" / "js" / "charts.js").read_text(encoding="utf-8")
        brief_md = (REPO / "reports" / "launch_investment_research_brief.md").read_text(encoding="utf-8")
        self.assertNotIn("M3 → M4", charts_js)
        self.assertNotIn("Reg (M3) → Funding/PO (M4)", charts_js)
        self.assertNotIn("M3 → M4", brief_md)
        self.assertNotIn("28 African Markets", brief_md)
        self.assertNotIn("Cite Access Lag Atlas `v1.0.0`", brief_md)

        # 5. Hugging Face staging package is 100% self-contained (zero 404 Croissant/DataPackage refs)
        with tempfile.TemporaryDirectory() as tmp:
            summary = publish_hf.stage_dataset(pathlib.Path(tmp))
            self.assertEqual(summary["parquet_count"], 12)
            self.assertEqual(summary["csv_count"], 12)
            self.assertEqual(summary["file_count"], 29)
            cr = json.loads((pathlib.Path(tmp) / "croissant.json").read_text(encoding="utf-8"))
            self.assertEqual(cr["recordSet"][0]["field"][0]["source"]["fileObject"]["@id"], "products-parquet")

    def test_wave3a_latam_mena_and_mexico_cofepris(self) -> None:
        with AtlasClient() as client:
            # Mexico COFEPRIS annual issued-registration PDFs (2001-2026) across vaccines, medicines, and biologics
            self.assertEqual(client.trace_provenance("rotarix", "M3", "MEX")["milestone"]["date"], "2004")
            self.assertEqual(client.trace_provenance("rotateq", "M3", "MEX")["milestone"]["date"], "2005")
            self.assertEqual(client.trace_provenance("gardasil4", "M3", "MEX")["milestone"]["date"], "2006")
            self.assertEqual(client.trace_provenance("prevenar13", "M3", "MEX")["milestone"]["date"], "2009")
            self.assertEqual(client.trace_provenance("synflorix", "M3", "MEX")["milestone"]["date"], "2009")
            self.assertEqual(client.trace_provenance("gardasil9", "M3", "MEX")["milestone"]["date"], "2022-02-15")
            self.assertEqual(client.trace_provenance("dtg50", "M3", "MEX")["milestone"]["date"], "2014-10-21")
            self.assertEqual(client.trace_provenance("bdq", "M3", "MEX")["milestone"]["date"], "2019-01-31")
            self.assertEqual(client.trace_provenance("dtg_ped", "M3", "MEX")["milestone"]["date"], "2022-07-11")
            # VOCABRIA (182M2022, treatment) excluded from cab_la PrEP; APRETUDE (177M2025) kept
            self.assertEqual(client.trace_provenance("cab_la", "M3", "MEX")["milestone"]["date"], "2025-07-03")
            self.assertEqual(client.trace_provenance("len_inj", "M3", "MEX")["milestone"]["date"], "2026-09-14")
            # Pre-2001 global M1 biologics carry upper_bound due to COFEPRIS PDF floor_year=2001; tocilizumab (2009) clean
            self.assertEqual(client.trace_provenance("insulin_glargine", "M3", "MEX")["milestone"]["date"], "2001")
            self.assertEqual(client.trace_provenance("rituximab", "M3", "MEX")["milestone"]["date"], "2010")
            self.assertEqual(client.trace_provenance("trastuzumab", "M3", "MEX")["milestone"]["date"], "2019-11-11")
            self.assertEqual(client.trace_provenance("tocilizumab", "M3", "MEX")["milestone"]["date"], "2009")
            self.assertEqual(client.trace_provenance("tocilizumab", "M3", "MEX")["caveats"], [])
            self.assertTrue(any(c["caveat"] == "upper_bound" for c in client.trace_provenance("trastuzumab", "M3", "MEX")["caveats"]))
            self.assertTrue(any(c["caveat"] == "upper_bound" for c in client.trace_provenance("rituximab", "M3", "MEX")["caveats"]))
            self.assertTrue(any(c["caveat"] == "upper_bound" for c in client.trace_provenance("insulin_glargine", "M3", "MEX")["caveats"]))
            # Wave 3A WHO region tags & blocked/undated registers remain honestly not_found
            self.assertEqual(client.get_country_dossier("COL")["investment_context"]["who_region"], "PAHO")
            self.assertEqual(client.get_country_dossier("MEX")["investment_context"]["who_region"], "PAHO")
            self.assertEqual(client.get_country_dossier("ARG")["investment_context"]["who_region"], "PAHO")
            self.assertEqual(client.get_country_dossier("EGY")["investment_context"]["who_region"], "EMRO")
            self.assertEqual(client.get_country_dossier("MAR")["investment_context"]["who_region"], "EMRO")
            self.assertEqual(client.trace_provenance("dtg50", "M3", "EGY")["milestone"]["status"], "not_found")
            self.assertEqual(client.trace_provenance("dtg50", "M3", "COL")["milestone"]["status"], "not_found")
            self.assertEqual(client.trace_provenance("dtg50", "M3", "MAR")["milestone"]["status"], "not_found")
            self.assertEqual(client.trace_provenance("dtg50", "M3", "ARG")["milestone"]["status"], "not_found")


if __name__ == "__main__":
    unittest.main()
