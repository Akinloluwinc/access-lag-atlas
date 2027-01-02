"""Automated verification suite for the Access Lag Atlas core engine.

Run via: python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import ast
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

from atlas import ARCHIVE_INCLUDED, ARCHIVED_RELEASE, BIO, CANONICAL_URL, DATA, DIST, DOI, DX, MED, RELEASE_DATE, UNIFIED
from atlas.build import interval, months, run_build, sha256_file
from atlas.check import run_check
from atlas.compile import EPISTEMIC_VIEWS, TABLE_SPECS
from atlas.diff import run_diff
from atlas.mcp_server import AtlasMCPServer, create_http_server
from atlas.query import AtlasClient
from atlas.registry import load_countries, load_countries_doc, load_products, load_products_doc
from atlas.schema import load_schema, validate_instance, validate_rows
from atlas.vaccines import MILESTONE_FIELDS, build_vaccine_milestones, read_csv, write_csv


class TestSchemasAndRegistries(unittest.TestCase):
    def test_products_registry_schema_and_counts(self) -> None:
        doc = load_products_doc()
        self.assertEqual(validate_instance(doc, load_schema("registry_products")), [])
        self.assertEqual(len(load_products("vaccine")), 12)
        self.assertEqual(len(load_products("medicine")), 14)
        self.assertEqual(len(load_products("diagnostic")), 5)
        self.assertEqual(len(load_products("biologic")), 5)
        self.assertEqual(len(load_products()), 36)

    def test_countries_registry_schema_and_counts(self) -> None:
        doc = load_countries_doc()
        self.assertEqual(validate_instance(doc, load_schema("registry_countries")), [])
        self.assertEqual(len(load_countries("vaccine")), 42)
        self.assertEqual(len(load_countries("medicine")), 42)
        self.assertEqual(len(load_countries("diagnostic")), 42)
        self.assertEqual(len(load_countries("biologic")), 42)
        self.assertEqual(len(load_countries()), 42)

    def test_every_table_has_as_many_values_in_a_row_as_columns(self) -> None:
        """A comma outside quotes cuts a note short, and moves the rest of the row into the wrong columns."""
        for path in [*DATA.rglob("*.csv"), REPO / "sources" / "manifest.csv"]:
            with path.open(newline="", encoding="utf-8-sig") as fh:
                rows = csv.reader(fh)
                columns = len(next(rows))
                self.assertEqual([rows.line_num for row in rows if len(row) != columns], [], path.relative_to(REPO))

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

    def test_a_partly_filled_source_folder_is_not_read_as_the_latest(self) -> None:
        """A wave for a few countries saves only the files it used. The builders must keep to the last complete folder."""
        scripts_dir = str(REPO / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import med_products

        with tempfile.TemporaryDirectory() as tmp:
            raw = pathlib.Path(tmp)
            for name in ("2026-12-12/who.csv", "2026-12-12/orders.csv", "2026-12-29/orders.csv"):
                (raw / name).parent.mkdir(exist_ok=True)
                (raw / name).write_text("x", encoding="utf-8")
            self.assertEqual(med_products.latest_snapshot(raw).name, "2026-12-29")
            self.assertEqual(med_products.latest_snapshot(raw, "who.csv", "orders.csv").name, "2026-12-12")
            with self.assertRaises(SystemExit):
                med_products.latest_snapshot(raw, "absent.csv")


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
        self.assertEqual(len([k for k in u_lags if k[0] == "diagnostic"]), 5 * 42 * 9)
        self.assertEqual(len([k for k in u_lags if k[0] == "biologic"]), 5 * 42 * 9)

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
        omitted = vt["bounded_or_excluded_count"]
        self.assertIn(f"Vaccines Total M1->M6 (first introductions, n={vt['clean_pairs']} clean; "
                      f"{omitted} with a caveat, left out", llms_txt)
        full = (DIST / "llms-full.txt").read_text(encoding="utf-8")
        self.assertGreater(len(full), 5000)
        vaccines = full.split("### Vaccines (First Introductions)", 1)[1].split("\n\n", 1)[0]
        total = next(line for line in vaccines.splitlines() if "Segment `Total`" in line)
        self.assertIn(f"clean n={vt['clean_pairs']}, median={vt['median_low_months']}.."
                      f"{vt['median_high_months']} mo, bounded/excluded={omitted}", total)
        breakdown = total.split("(", 1)[1].split(")", 1)[0]
        self.assertEqual(ast.literal_eval(breakdown), vt["bound_breakdown"])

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
            self.assertEqual(client.list_products()["count"], 36)
            self.assertEqual(client.list_countries()["count"], 42)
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
        self.assertEqual(len(replies[1]["result"]["tools"]), 10)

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
            "diagnostic": self.figures(self.client.query_lags(modality="diagnostic", m6_scope="national_programme", **total)["summary"]),
            "biologic": self.figures(self.client.query_lags(modality="biologic", m6_scope="national_programme", **total)["summary"]),
        }

    def assert_headline(self, rows: list[dict], where: str) -> None:
        found = {r["modality"]: tuple(r.values())[1:4] for r in rows}
        # A modality with no clean pair has no row in a published query and no median in the engine (DEC-2026-12-28-10).
        expected = {m: figures for m, figures in self.headline.items() if figures[0]}
        self.assertEqual({m: found.get(m) for m in expected}, expected, where)
        self.assertFalse(set(found) & (set(self.headline) - set(expected)), where)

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
                self.assertRegex(" ".join(dossier["warnings"]), "more than one type|not a national programme", product["product_id"])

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

    def test_every_citation_has_the_doi_and_the_year_of_the_release(self) -> None:
        styles = ("apa", "lancet_nature", "investment_memo_footnote", "bibtex")

        class YearsLater(dt.date):
            @classmethod
            def today(cls) -> dt.date:
                return cls(2031, 1, 2)

        with mock.patch("atlas.query.dt", mock.Mock(date=YearsLater)):
            later = self.client.format_citation()
        for style in styles:
            self.assertIn(DOI, later[style], style)
        # An archived release is cited by its release year. A preview build is not the
        # release, so it is cited by the year it was built, and says it is not archived.
        preview = self.client.build["release_match"] != "archived"
        year = self.client.build["built_at_utc"][:4] if preview else RELEASE_DATE[:4]
        for style in ("apa", "lancet_nature"):
            self.assertIn(f"({year}", later[style], style)
        self.assertIn(f"year      = {{{year}}}", later["bibtex"])
        for style in styles:
            self.assertEqual("not archived" in later[style], preview, style)
        self.assertIn("accessed 2031-01-02", later["lancet_nature"])
        # Reference managers read the DOI and the publisher only from their own BibTeX fields.
        self.assertIn(f"  doi       = {{{DOI}}},\n", later["bibtex"])
        # The DOI holds the archived release. A preview names the website first and says what the DOI holds.
        self.assertEqual("  publisher = {Zenodo},\n" in later["bibtex"], not preview)
        where = (f"[Data set]. {CANONICAL_URL}. Archived release {ARCHIVED_RELEASE['version']}: https://doi.org/{DOI} " if preview
                 else f"[Data set]. Zenodo. https://doi.org/{DOI} ")
        self.assertIn(where, later["apa"])
        if preview:
            for style in ("lancet_nature", "investment_memo_footnote"):
                self.assertIn(f"{CANONICAL_URL}; archived release {ARCHIVED_RELEASE['version']}: https://doi.org/{DOI}", later[style], style)
            self.assertIn(f"the DOI holds archived release {ARCHIVED_RELEASE['version']}", later["bibtex"])
        built = json.loads((DIST / "atlas_bundle.json").read_bytes())["built_at_utc"][:10]
        for style in (*styles, "inline"):
            self.assertIn(f"uilt {built}", later[style], style)
            self.assertNotIn("unverified", later[style], style)

        def texts(cites: dict) -> dict:
            return {style: re.sub(r"accessed [\d-]+", "accessed", cites[style]) for style in styles}

        live = self.ask_live_api([{"path": "/v1/citation"}])["answers"][0]["body"]
        self.assertEqual(texts(live), texts(later), "live API")
        website = subprocess.run(
            [shutil.which("node"), "--no-warnings", "--input-type=module", "-e", """
                import { readFileSync } from "node:fs";
                import { AtlasStore } from "./web/js/epistemic.js";
                import { createHash } from "node:crypto";
                const bytes = readFileSync("dist/atlas_bundle.json");
                const store = new AtlasStore(JSON.parse(bytes));
                store.bundleSha256 = createHash("sha256").update(bytes).digest("hex");
                console.log(JSON.stringify(store.formatCitations()));
            """],
            capture_output=True, text=True, cwd=REPO, timeout=60,
        )
        self.assertEqual(website.returncode, 0, website.stderr)
        self.assertEqual(texts(json.loads(website.stdout)), texts(later), "website")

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
            "pathways": {"path": "/v1/bottlenecks?group_by=regulatory_pathway"},
            **{iso3: {"path": f"/v1/countries/{iso3}"} for iso3 in countries},
        }
        live = self.ask_live_api(list(requests.values()))
        answers = dict(zip(requests, live["answers"]))
        body = {name: answer["body"] for name, answer in answers.items()}

        self.assert_headline(body["headline"]["result"]["structuredContent"]["results"], "live API")
        self.assertEqual(self.figures({r["group"]: r for r in body["segments"]["breakdown"]}["Total"]), self.headline["medicine"])
        local = self.client.get_bottleneck_breakdown(group_by="regulatory_pathway")["breakdown"]
        self.assertTrue(all((r["approval_to_reg_clean_median_high"] is None) == (r["approval_to_reg_clean_pairs"] == 0) for r in local))
        self.assertEqual(body["pathways"]["breakdown"], local)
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
            if rel == "index.html":
                self.assertNotIn("{{", (DIST / "spa.html").read_text(encoding="utf8"))
                self.assertIn("atlas-generated", dst.read_text(encoding="utf8"))
            else:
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
        self.assertEqual(len(load_watchers("monthly_nra_registers")), 21)
        self.assertEqual(len(load_watchers("dedicated_js_nra_portals")), 22)
        self.assertTrue(all(w["tls_strict"] and w["never_bypass_bot_gate"] for w in load_watchers("all")))

        rep = run_watch(group="all", mode="dry-run")
        self.assertEqual(rep["watcher_count"], 51)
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

        csv_url, page_url, zip_url, json_url = (f"https://example.org/{n}" for n in ("list.csv", "page", "book.xlsx", "rows"))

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
            json_url: b'{"data": [{"token": "t1", "name": "Comprim\\u00e9 \\u00e0 contr\\u00f4ler 10", "by": {"name": "X\\u00ae"}}]}',
        }
        tracks = [
            {"label": "list", "compare": "csv_lines", "urls": [csv_url]},
            {"label": "page", "compare": "html_rows", "urls": [page_url]},
            {"label": "book", "compare": "xlsx_rows", "urls": [zip_url], "ignore": "^Created: .*"},
            {"label": "rows", "compare": "json_rows", "urls": [json_url], "key": "data", "fields": ["name", "by.name"]},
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
            archive("rows.json", json_url, old[json_url], "2026-01-01T00:00:00Z")
            archive("zz_unrelated.html", "https://example.org/other", b"<html></html>", "2026-02-01T00:00:00Z")

            def run(**live) -> dict:
                bodies = {**old, **{k: live[n] for k, n in ((csv_url, "csv"), (page_url, "page"), (zip_url, "book"), (json_url, "rows")) if n in live}}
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

            # Same content: a new page token, a reordered list, a workbook with a new date stamp, and an entry with
            # another token and a garbled accent are not changes
            same = run(
                csv=b"id,name\r\n2,b\r\n1,a\r\n", page=page.format(token="t2", row="Product A").encode(), book=book("1", "tuesday"),
                rows=b'{"data": [{"token": "t2", "name": "Comprim\\u00c8 \\u2021 contr\\u00d9ler 10", "by": {"name": "X\\u00c6"}}]}',
            )
            self.assertEqual(same["tracks"], ["unchanged"] * 4)

            # New content is a change, with an example that cannot mention or link to anyone
            new = run(csv=old[csv_url] + b"3,`@someone\n", page=page.format(token="t2", row="Product B").encode(), book=book("2", "monday"))
            self.assertEqual((new["tracks"], new["changed_count"], new["recommended_tier"]), (["changed"] * 3 + ["unchanged"], 1, 1))
            text = (root / "report.md").read_text(encoding="utf-8")
            self.assertIn("  - New: `3,'@someone`", text)
            self.assertIn("**New entries that name a product of the Atlas:** none.", text)

            # An entry that names a product of the Atlas comes first, with the product beside it
            named = run(rows=b'{"data": [{"name": "Aspirin", "by": {"name": "Y"}}, {"name": "ROTARIX, oral", "by": {"name": null}}]}')
            self.assertEqual(named["tracks"], ["unchanged"] * 3 + ["changed"])
            text = (root / "report.md").read_text(encoding="utf-8")
            self.assertIn("**New entries that name a product of the Atlas:** 1 in W.", text)
            self.assertLess(text.index("  - **New, names rotarix:** `ROTARIX, oral |`"), text.index("  - New: `Aspirin | Y`"))

            # An error page, a new layout, a challenge or a refusal is never a change
            blocked = {"fetch_status": "blocked_human_required", "reason": "HTTP 403"}
            bad = run(csv=b"<html>Sorry</html>", page=b"<html>New layout</html>", book=blocked, rows=b'{"data": [{"title": "B"}]}')
            self.assertEqual((bad["tracks"], bad["changed_count"]), (["error", "error", "blocked_human_required", "error"], 0))
            self.assertEqual(run(csv=b"<html>Verify you are human</html>")["tracks"][0], "blocked_human_required")

            # A baseline that cannot be trusted is flagged instead of compared
            (root / "sources/w/2026-01-01/page.html").write_bytes(b"edited")
            rows[:] = [r for r in rows if r["url"] != zip_url]
            wrong = run()
            self.assertEqual((wrong["tracks"], wrong["mismatch_count"]), (["unchanged", "baseline_mismatch", "baseline_mismatch", "unchanged"], 1))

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


class TestSubmittedEvidence(unittest.TestCase):
    """What the evidence form accepts, refuses or leaves to a person, and what then reaches the tables."""

    CASES = {
        "medicine": ("dtg50", "ETH", "M6", "2019-03-14", "The Ministry of Health of {country} launched dolutegravir 50 mg in the national HIV programme on 14 March 2019, with first patients starting treatment the same day."),
        "biologic": ("trastuzumab", "KEN", "M6", "2020-10-14", "Trastuzumab biosimilar treatment for breast cancer started for patients in the national programme in {country} on 14 October 2020."),
        "vaccine": ("r21", "RWA", "M6", "2026-05-12", "{country} started nationwide vaccination of children with the R21/Matrix-M malaria vaccine on 12 May 2026."),
        "no brand": ("mosquirix", "SEN", "M6", "2026-05-12", "Nationwide malaria vaccination of children started in {country} on 12 May 2026."),
        "pilot": ("len_inj", "GHA", "M6", "2026-06-02", "{country} began a pilot of lenacapavir injections for HIV prevention on 2 June 2026, and the first clients received the medicine."),
        "emergency use": ("tocilizumab", "GHA", "M3", "2023-02-03", "Tocilizumab was granted emergency use authorisation by the medicines regulator of {country} on 3 February 2023."),
        "scanned": ("rituximab", "GHA", "M6", "2021-06-01", "The Ministry of Health started rituximab for lymphoma patients nationwide on 1 June 2021."),
        "other product": ("xpert_mtb_ultra", "ETH", "M6", "2026-05-12", "The first children in two districts of {country} received long-acting cabotegravir through the ministry on 12 May 2026."),
    }

    @classmethod
    def setUpClass(cls) -> None:
        if str(REPO / "benchmarks") not in sys.path:
            sys.path.insert(0, str(REPO / "benchmarks"))
        import fire_drills

        cls.drills, cls.PASSAGES = fire_drills, {}
        for name, (product, preferred, code, date, text) in cls.CASES.items():
            country = fire_drills.free_country(product, code, preferred, skip=tuple(p[1] for p in cls.PASSAGES.values() if p[2] == code))
            cls.PASSAGES[name] = (product, country["iso3"], code, date, text.format(country=country["name"]))

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)

    def source(self, content: str | bytes, name: str = "page.html") -> pathlib.Path:
        path = self.tmp / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return path

    @staticmethod
    def submission(product: str, iso3: str, code: str, date: str, passage: str, **more: str) -> dict[str, str]:
        return {
            "product_id": product, "iso3": iso3, "milestone_code": code, "date": date,
            "date_precision": {4: "year", 7: "month", 10: "day"}[len(date)],
            "source_url": "https://www.example.org/news/1", "publisher": "Ministry of Health", "source_title": "News",
            "evidence": passage, "confidence": "high", "m6_scope": "national_programme" if code == "M6" else "", **more,
        }

    BLANK_PDF = (
        b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\nxref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n"
        b"0000000052 00000 n \n0000000101 00000 n \ntrailer<</Size 4/Root 1 0 R>>\nstartxref\n164\n%%EOF"
    )

    def test_a_source_is_read_once_for_many_dates_and_again_when_it_changes(self) -> None:
        from atlas import evidence

        rows = "id,text\n1,First delivery to Ghana on 3 May 2021\n2,First delivery to Kenya on 4 June 2022\n"
        path = self.source(rows, "list.csv")
        with mock.patch.object(evidence, "_texts", wraps=evidence._texts) as read:
            self.assertEqual([], evidence.check_passage("First delivery to Ghana on 3 May 2021", path))
            self.assertEqual([], evidence.check_passage("First delivery to Kenya on 4 June 2022", path))
            self.assertEqual(1, read.call_count)
            self.source(rows.replace("4 June", "5 June"), "list.csv")
            found = evidence.check_passage("First delivery to Kenya on 4 June 2022", path)
        self.assertEqual(["passage_not_in_data_file"], [f["code"] for f in found])

    def test_passage_counts_as_found_only_in_the_text_a_reader_sees(self) -> None:
        from atlas.evidence import check_passage

        passage = "Côte d’Ivoire introduced the vaccine on 12 May 2026 in 1/12 of its districts"
        page = "<p>Intro.</p><p>C&ocirc;te d&#8217;Ivoire intro<b>duced</b> the vaccine<br>on 12&nbsp;May 2026 in 1/12 of its dis&shy;tricts.</p>"
        cases = {
            "entities, tags and soft hyphens": (page, "page.html", []),
            "an old character set": ('<meta charset="iso-8859-1"><p>C\xf4te d\x27Ivoire introduced the vaccine on 12 May 2026 in 1/12 of its districts</p>'.encode("latin-1"), "page.html", []),
            "another day": (page.replace("12&nbsp;May", "112&nbsp;May"), "page.html", ["quote_not_in_archive"]),
            "another fraction": (page.replace("1/12", "11/2"), "page.html", ["quote_not_in_archive"]),
            "only in the code": (f'<script>{{"text": "{passage}"}}</script><p>Loading</p>', "page.html", ["passage_only_in_code"]),
            "a data file with it": (json.dumps({"news": passage}), "feed.json", []),
            "a data file without it": ("country,date\nCIV,2026-05-12\n", "feed.csv", ["passage_not_in_data_file"]),
            "a spreadsheet": (b"PK\x03\x04\x00\x00", "table.xlsx", ["source_not_readable"]),
        }
        for name, (content, file_name, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual([f["code"] for f in check_passage(passage, self.source(content, file_name))], expected)

        story = self.source("<p>Rwanda began vaccination in 2026.</p><p>" + "Other news. " * 200 + "</p><p>The first child was vaccinated in Kigali.</p>")
        for text, expected in (
            ("Rwanda began ... vaccination in 2026", ["fragment_too_short"]),
            ("Rwanda began vaccination in 2026 ... The first child was vaccinated in Kigali", ["fragments_far_apart"]),
            ("The first child was vaccinated ... Rwanda began vaccination", ["quote_not_in_archive"]),
            ("Rwanda began vaccination ... in 2019", ["quote_not_in_archive"]),
        ):
            with self.subTest(text):
                self.assertEqual([f["code"] for f in check_passage(text, story)], expected)

    def test_every_quoted_passage_must_be_in_a_source_that_its_record_names(self) -> None:
        import io
        import zipfile

        from atlas.check import check_quotes
        from atlas.evidence import quoted_passages

        self.assertEqual(
            quoted_passages("""WHO: "Yes (P)"; 'Ghana's programme began' (second), “in the north”, 5' tall"""),
            ["Yes (P)", "Ghana's programme began", "in the north"],
        )
        book = io.BytesIO()
        with zipfile.ZipFile(book, "w") as zf:
            zf.writestr("xl/workbook.xml", '<workbook><sheets><sheet name="As at December 25" sheetId="1"/></sheets></workbook>')
            zf.writestr(
                "xl/worksheets/sheet1.xml",
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
                '<row><c t="inlineStr"><is><t>Ghana</t></is></c><c t="inlineStr"><is><t>TLD tablet</t></is></c></row></sheetData></worksheet>',
            )
        files = {
            "first": self.source("<p>Ghana&#8217;s programme began in May 2021.</p>", "first.html"),
            "second": self.source("<p>The first doses arrived in April.</p>", "second.html"),
            "book": self.source(book.getvalue(), "book.xlsx"),
            "blank": self.source(self.BLANK_PDF, "blank.pdf"),
            "gone": self.tmp / "gone.html",
        }
        sources = {name: {"archived_copy": path.name} for name, path in files.items()}

        def look_up(source: str, evidence: str, findings: list[dict] = []) -> tuple[dict, list]:
            row = {"modality": "vaccine", "product_id": "r21", "iso3": "GHA", "milestone_code": "M3", "status": "found"}
            errors: list = []
            tally = check_quotes([{**row, "source_id": source, "evidence": evidence}], sources, findings, lambda *a: errors.append(a), self.tmp)
            return dict(tally), errors

        for source, evidence, expected in (
            ("first", "'Ghana's programme began in May 2021'", {"found": 1}),
            ("first", "'Ghana's programme began in June 2021'", {"missing": 1}),
            ("first", "'The first doses arrived in April'", {"missing": 1}),  # the record does not say where that stands
            ("first", "'The first doses arrived in April' (second)", {"found": 1}),
            ("first", "'Ghana's programme began' and 'the last doses arrived' (second)", {"found": 1, "missing": 1}),
            ("book", '"As at December 25": "Ghana | TLD tablet"', {"found": 2}),
            ("book", '"Ghana | TLE tablet"', {"missing": 1}),
            ("blank", "'The first doses arrived in April'", {"unread": 1}),
            ("gone", "'The first doses arrived in April'", {"absent": 1}),
            ("first", "Ghana began in June 2021", {}),
        ):
            with self.subTest(evidence, source=source):
                tally, errors = look_up(source, evidence)
                self.assertEqual(tally, expected)
                self.assertEqual(len(errors), expected.get("missing", 0))

        finding = {"product_id": "r21", "iso3": "GHA", "source_id": "second", "check": "quote", "text": "The first doses arrived in April"}
        self.assertEqual(look_up("first", "'The first doses arrived in April'", [finding])[0], {"found": 2})
        tally, errors = look_up("first", "", [{**finding, "text": "The first doses arrived in May"}])
        self.assertEqual(tally, {"missing": 1})
        self.assertEqual(errors[0][:3] + errors[0][4:], ("vaccine", "quotes", "error", "r21", "GHA", "M3"))

    def test_a_record_is_compared_by_what_it_quotes(self) -> None:
        from atlas.evidence import check_evidence

        story = self.source("<p>Rwanda began vaccination in 2026, the ministry's spokesperson said.</p>")
        other = self.source("<p>The first child was vaccinated in Kigali.</p>", "other.html")
        said = "Ministry, 3 May 2026: 'Rwanda began vaccination in 2026, the ministry's spokesperson said'"
        both = "'Rwanda began vaccination in 2026'; 'The first child was vaccinated in Kigali'"
        for evidence, files, expected in (
            ("'Rwanda began vaccination in 2026'", [story], []),
            (said, [story], ["words_outside_quotes"]),
            (said.replace("2026,", "2019,"), [story], ["quote_not_in_archive", "words_outside_quotes"]),
            (both, [story, other], []),
            (both, [story], ["quote_not_in_archive"]),
        ):
            with self.subTest(evidence, files=len(files)):
                self.assertEqual([f["code"] for f in check_evidence(evidence, files)], expected)

    def test_every_pdf_goes_to_a_person(self) -> None:
        from atlas.evidence import check_passage

        for name, content in (("blank", self.BLANK_PDF), ("damaged", b"%PDF-1.7 broken"), ("named as a page", self.BLANK_PDF)):
            with self.subTest(name):
                found = check_passage("Rwanda began vaccination in 2026", self.source(content, "page.html" if name == "named as a page" else "file.pdf"))
                self.assertEqual([(f["severity"], f["code"]) for f in found], [("review", "pdf_needs_person")])
                self.assertNotIn("is on page", found[0]["message"])

    def test_passage_must_be_about_this_product_country_and_date(self) -> None:
        from atlas.evidence import check_subject

        def codes(product: str, iso3: str, date: str, passage: str) -> list[str]:
            precision = {4: "year", 7: "month", 10: "day"}[len(date)]
            return [f["code"] for f in check_subject(passage, product, product, iso3, iso3, date, precision)]

        cases = [
            (("r21", "RWA", "2026-05-12", "Rwanda started R21/Matrix-M vaccination on May 12th, 2026"), []),
            (("mosquirix", "CMR", "2024-01-22", "Le vaccin RTS,S a été introduit au Cameroun le 22 janvier 2024"), []),
            (("len_inj", "MOZ", "2026-03", "Moçambique iniciou o lenacapavir em março de 2026"), []),
            (("cab_la", "ZMB", "2024-02-20", "CAB-LA reached Zambia on 20/02/2024"), []),
            (("cab_la", "ZMB", "2024-02-03", "CAB-LA reached Zambia on 03/02/2024"), ["date_not_in_passage"]),  # or 2 March
            (("cab_la", "ZMB", "2024-02-20", "CAB-LA reached Zambia on 120/02/2024"), ["date_not_in_passage"]),
            (("gardasil4", "KEN", "2019", "Kenya introduced Gardasil in 2019"), ["product_not_named"]),
            (("prevenar13", "TZA", "2012-12-06", "Tanzania launched Rotarix and PCV13 on 6 December 2012"), ["product_not_named"]),
            (("bdq", "ZMB", "2022", "Bedaquiline and pretomanid reached Zambia in 2022"), ["several_products_named"]),
            (("xpert_mtb_rif", "KEN", "2018", "Kenya moved to Xpert MTB/RIF Ultra in 2018"), ["passage_names_other_product"]),
            (("trastuzumab", "BRA", "2021", "Brazil registered trastuzumab deruxtecan in 2021"), ["passage_names_other_product"]),
            (("rotavac", "GHA", "2021", "Ghana registered ROTAVAC 5D in 2021"), ["passage_names_other_product"]),
            (("rotarix", "KEN", "2014-07-07", "Rotarix is offered at every clinic"), ["country_not_named", "date_not_in_passage"]),
        ]
        for case, expected in cases:
            with self.subTest(case[3]):
                self.assertEqual(codes(*case), expected)

    def test_names_cover_the_registry(self) -> None:
        from atlas.evidence import load_names, named_products, names_country

        names = load_names()
        self.assertEqual(set(names["products"]), {p["product_id"] for p in load_products()})
        self.assertEqual(set(names["countries"]), {c["iso3"] for c in load_countries()})
        for product in load_products():
            if product["product_id"] != "gardasil4":  # plain "Gardasil" can also mean Gardasil 9
                self.assertEqual(named_products(product["display_name"])[0], {product["product_id"]})
        for country in load_countries():
            for field in ("name", "who_name", "unicef_name", "global_fund_name"):
                self.assertTrue(names_country(country[field], country["iso3"]), country[field])

    def test_no_date_in_the_atlas_would_be_refused_for_its_product(self) -> None:
        from atlas.evidence import check_subject

        wrong = [
            (r["product_id"], r["iso3"], r["milestone_code"], f["message"])
            for r in read_csv(UNIFIED / "milestones.csv") if r["status"] == "found"
            for f in check_subject(r["evidence"], r["product_id"], r["product_id"], r["iso3"], r["iso3"], r["date"], r["date_precision"])
            if f["severity"] == "fail"
        ]
        self.assertEqual(wrong, [])

    def test_register_that_shows_renewals_needs_a_caveat_or_a_first_grant(self) -> None:
        from atlas.verifier import screen_milestone_submission

        country = next(c for c in load_countries() if c["iso3"] == "NGA")
        shared = dict(milestone_code="M3", date="2015", date_precision="year", regulatory_pathway="national_standard", country=country,
                      country_register_meaning=country["register"]["date_meaning"], source_url="https://greenbook.nafdac.gov.ng/product/1")
        def codes(evidence: str, **more: object) -> list[str]:
            return [f["code"] for f in screen_milestone_submission(evidence=evidence, **{**shared, **more})]

        self.assertEqual(codes("Rotarix, approved in Nigeria, 2015"), ["register_renewal_semantics"])
        self.assertEqual(codes("Rotarix, first registered in Nigeria, 2015"), [])
        self.assertEqual(codes("Rotarix, approved in Nigeria, 2015", caveats=["upper_bound"]), [])
        self.assertEqual(codes("Rotarix, approved in Nigeria, 2015", source_url="https://www.example.org/news"), [])

    def test_vaccine_date_needs_to_say_what_happened_where_another_brand_is_used(self) -> None:
        from atlas.intake import process_intake

        roles = {r["role"]: (r["product_id"], r["iso3"]) for r in read_csv(DATA / "extracted" / "m6_roles.csv")}
        product, iso3 = roles["other_brand"]
        case = self.submission(product, iso3, "M6", "2026-03-02", f"{product} replaced the earlier brand on 2 March 2026")
        self.assertEqual(process_intake(case)["status"], "needs_vaccine_event")
        named = process_intake({**case, "vaccine_event": "switch"})
        self.assertEqual((named["accepted"], named["vaccine_event"], named["autonomy_tier"]), (True, "switch", 2))
        self.assertTrue(any("other_brand" in p for p in named["needs_person"]))
        waiting = self.submission(*self.PASSAGES["vaccine"], vaccine_event="switch")
        self.assertEqual(process_intake(waiting)["status"], "needs_vaccine_event")
        year = self.PASSAGES["vaccine"][4].replace("12 May 2026", "2024")
        early = process_intake({**self.submission(*self.PASSAGES["vaccine"]), "date": "2024", "date_precision": "year", "evidence": year})
        self.assertTrue(any("WHO's introduction data" in p for p in early["needs_person"]), early)
        policy = process_intake({**self.submission(*self.PASSAGES["vaccine"]), "m6_scope": "policy_adoption"})
        self.assertEqual([f["code"] for f in policy["flags"]], ["scope_not_for_vaccines"])

    def test_editing_a_table_touches_only_the_row_it_changes(self) -> None:
        from atlas.intake import _drop_cell, _upsert_csv_row

        path = self.tmp / "t.csv"
        before = b'product_id,iso3,milestone_code,date\r\nr21,GHA,M6,2023\r\n"r21","KEN",M6,"20\n24"\r\nr21,NGA,M6,2024'
        path.write_bytes(before)
        _upsert_csv_row(path, ("product_id", "iso3"), {"product_id": "r21", "iso3": "GHA", "milestone_code": "M6", "date": "2023-05"})
        _upsert_csv_row(path, ("product_id", "iso3"), {"product_id": "r21", "iso3": "ZMB", "milestone_code": "M6", "date": "a,b"})
        after = before.replace(b"GHA,M6,2023", b"GHA,M6,2023-05") + b'\r\nr21,ZMB,M6,"a,b"\r\n'
        self.assertEqual(path.read_bytes(), after)
        _drop_cell(path, "r21", "KEN", "M6")
        self.assertEqual(path.read_bytes(), after.replace(b'"r21","KEN",M6,"20\n24"\r\n', b""))

    def test_form_mistakes_are_refused_with_a_reason(self) -> None:
        from atlas.intake import intake_summary, process_intake

        good = self.submission(*self.PASSAGES["medicine"])
        known = next(r for r in read_csv(UNIFIED / "milestones.csv") if r["status"] == "found" and r["milestone_code"] == "M3" and r["date_precision"] == "day")
        for change, reason in (
            ({"date": "2019-02-30"}, "not a real date"),
            ({"date": "2099-01-01"}, "in the future"),
            ({"evidence": "x" * 1_001}, "the limit is 1000"),
            ({"product_id": "[click](https://example.org) @someone"}, "Unknown product_id: 'clickhttps://example.org someone'"),
            ({"iso3": known["iso3"], "product_id": known["product_id"], "milestone_code": "M3", "date": known["date"]}, "already has this date"),
        ):
            with self.subTest(reason):
                res = process_intake({**good, **change})
                self.assertFalse(res["accepted"])
                self.assertIn(reason, " ".join(res["errors"]))
        # A spreadsheet must not run a submitted text as a formula, and nothing in it may notify anyone.
        summary = intake_summary({**good, "notes": "=HYPERLINK(1) ``` @someone"}, process_intake(good))
        self.assertIn("\nNotes: HYPERLINK(1) ``` @someone\n````\n", summary)
        self.assertIn("The source was not opened in this run", summary)

    def test_accepted_dates_reach_the_tables_and_only_checked_ones_are_tier_1(self) -> None:
        run_atlas, sandbox = self.drills._run_atlas, self.drills._make_sandbox(self.tmp)
        baseline = self.tmp / "baseline_unified"
        more = {"pilot": {"m6_scope": "ministry_pilot"}, "emergency use": {"regulatory_pathway": "special_or_emergency_auth"},
                "other product": {"m6_scope": "ministry_pilot"}, "medicine": {"caveat": "exclude", "notes": "=One hospital only"}}
        results = {}
        shared = {p: (sandbox / p).read_bytes() for p in ("sources/manifest.csv", "data/reference/m6_events.csv", "data/sources.csv")}
        for name, case in self.PASSAGES.items():
            page = self.BLANK_PDF if name == "scanned" else f"<html><body><p>{case[4]}</p></body></html>"
            (self.tmp / "in.json").write_text(json.dumps(self.submission(*case, **more.get(name, {}))), encoding="utf-8")
            run_atlas(sandbox, [
                "intake", "--json-file", str(self.tmp / "in.json"), "--apply", "--report", str(self.tmp / "out.json"),
                "--local-source", str(self.source(page, "scan.pdf" if name == "scanned" else "page.html")),
            ], check=False)
            results[name] = json.loads((self.tmp / "out.json").read_text(encoding="utf-8"))
        self.assertEqual({n: r["accepted"] for n, r in results.items()}, {n: n != "other product" for n in self.PASSAGES})
        self.assertEqual({n for n, r in results.items() if r["autonomy_tier"] == 1}, {"medicine", "biologic", "vaccine", "pilot", "emergency use"})
        self.assertIn("The source is a PDF", results["scanned"]["needs_person"][0])
        for path, before in shared.items():  # a review of the change must show the new rows and nothing else
            self.assertTrue((sandbox / path).read_bytes().startswith(before), path)

        run_atlas(sandbox, ["build"])
        tables = {p.name: p.read_bytes() for p in (sandbox / "data" / "unified").glob("*.csv")}
        run_atlas(sandbox, ["build"])
        self.assertEqual([n for n, old in tables.items() if (sandbox / "data" / "unified" / n).read_bytes() != old], [])
        run_atlas(sandbox, ["check"])  # fails on any error

        def table(name: str) -> list[dict[str, str]]:
            return read_csv(sandbox / "data" / "unified" / f"{name}.csv")

        cells = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in table("milestones")}
        kept = {n: cells[case[:3]] for n, case in self.PASSAGES.items()}
        self.assertEqual({n for n, r in kept.items() if (r["status"], r["date"]) != ("found", self.PASSAGES[n][3])}, {"other product"})
        self.assertEqual((kept["vaccine"]["role"], kept["no brand"]["role"]), ("first_introduction", "first_introduction"))
        self.assertEqual((kept["pilot"]["m6_scope"], kept["biologic"]["m6_scope"]), ("ministry_pilot", "national_programme"))
        self.assertEqual(kept["emergency use"]["regulatory_pathway"], "special_or_emergency_auth")
        self.assertEqual(kept["medicine"]["notes"], "One hospital only")
        vaccine, medicine = self.PASSAGES["vaccine"][:2], self.PASSAGES["medicine"][:2]
        self.assertEqual(cells[("mosquirix", vaccine[1], "M6")]["role"], "other_brand")  # no longer waiting for a malaria vaccine
        lags = {(r["product_id"], r["iso3"], r["segment"]): r for r in table("lags")}
        self.assertEqual(lags[(*medicine, "Total")]["bound"], "excluded")
        prices = {(r["product_id"], r["iso3"]): r for r in table("lag_prices")}
        self.assertEqual(prices[vaccine]["headline_lag_low_months"], lags[(*vaccine, "Total")]["lag_low_months"])

        run_atlas(sandbox, [
            "verify", "--baseline", str(baseline), "--markdown", "--report", str(self.tmp / "verify.json"),
            "--changed-files", "data/unified/milestones.csv", "sources/manifest.csv",
        ])
        report = json.loads((self.tmp / "verify.json").read_text(encoding="utf-8"))
        self.assertEqual((report["verdict"], report["gates"]["quote_fidelity"]), ("ESCALATE_TIER2", "REVIEW"))
        self.assertEqual({(f["key"][1], f["code"]) for f in report["flags"]},
                         {("mosquirix", "product_not_named"), ("rituximab", "pdf_needs_person"), ("rituximab", "country_not_named")})
        self.assertNotIn("verified with archived bytes", " ".join(report["reasons"]))

    @unittest.skipIf(ARCHIVE_INCLUDED, "the archived files are in this repository")
    def test_a_new_date_whose_source_is_in_the_archive_goes_to_a_person(self) -> None:
        """The archive keeps some sources as one file and some, such as a register, as a folder of files."""
        import contextlib
        import io

        from atlas.verifier import run_verify

        copies = {s["source_id"]: s["archived_copy"] for s in read_csv(UNIFIED / "sources.csv")}
        rows = read_csv(UNIFIED / "milestones.csv")
        found = [r for r in rows if r["status"] == "found"]
        new = [next(r for r in found if copies[r["source_id"]].endswith("/") == folder) for folder in (True, False)]
        write_csv(self.tmp / "milestones.csv", list(rows[0]), [r for r in rows if r not in new])
        shutil.copy(UNIFIED / "findings.csv", self.tmp)
        with contextlib.redirect_stdout(io.StringIO()):
            report = run_verify(baseline_dir=self.tmp, changed_files=["data/unified/milestones.csv"])
        about_the_copy = [f for f in report["flags"] if f["code"].startswith("archive")]
        self.assertEqual([(f["severity"], f["code"]) for f in about_the_copy], [("review", "archive_not_here")] * 2)

    @unittest.skipUnless(ARCHIVE_INCLUDED, "submissions are processed where the archive is kept")
    def test_intake_starts_only_by_hand_and_keeps_the_token_away_from_submitted_files(self) -> None:
        text = (REPO / ".github/workflows/evidence-intake.yml").read_text(encoding="utf-8")
        triggers = text[text.index("\non:"):text.index("\nrun-name:")]
        self.assertEqual(re.findall(r"^  (\w+):", triggers, re.M), ["workflow_dispatch"])
        self.assertIn("persist-credentials: false", text)
        steps = {step.split("\n")[0]: step for step in text.split("      - name: ")[1:]}
        self.assertEqual([name for name, step in steps.items() if "github.token" in step], ["Read the issue", "Save it on a new branch"])
        for step in steps.values():  # input typed by a person never becomes part of a script
            self.assertNotIn("${{", step.split("run: |")[-1])

    def test_every_choice_in_the_form_is_understood(self) -> None:
        from atlas.intake import FIELD_HEADING_MAP, VACCINE_EVENTS, parse_issue_markdown

        form = (REPO / ".github/ISSUE_TEMPLATE/submit_primary_evidence.yml").read_text(encoding="utf-8")
        blocks = [b for b in form.split("\n  - type: ")[1:] if not b.startswith("markdown")]
        choices = {}
        for block in blocks:
            label = re.search(r"label: (.+)", block).group(1)
            self.assertIn(label.lower(), FIELD_HEADING_MAP)
            options = re.findall(r"^        - (.+)$", block, re.M)
            choices[FIELD_HEADING_MAP[label.lower()]] = [parse_issue_markdown(f"### {label}\n\n{o}\n").get(FIELD_HEADING_MAP[label.lower()]) for o in options]
        self.assertEqual(set(choices["product_id"]), {p["product_id"] for p in load_products()})
        self.assertEqual(set(choices["iso3"]), {c["iso3"] for c in load_countries()} | {""})
        self.assertEqual(choices["vaccine_event"], ["", *VACCINE_EVENTS])
        self.assertEqual(choices["caveat"], ["", "upper_bound", "exclude"])
        self.assertEqual(choices["m6_scope"], ["", "national_programme", "ministry_pilot", "policy_adoption", "clinic_network_sample"])


class TestWeek6PublicReleaseAndCredibility(unittest.TestCase):
    def test_v1_academic_metadata_licenses_and_distribution_manifests(self) -> None:
        from atlas import DATASET_VERSION, __version__

        self.assertEqual(__version__, "1.3.1")
        self.assertEqual(DATASET_VERSION, "1.3.1")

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
        self.assertIn('version: "1.3.1"', cff)
        self.assertIn('license: "CC-BY-4.0"', cff)

        cm = json.loads((REPO / "codemeta.json").read_text(encoding="utf-8"))
        self.assertEqual(cm["version"], "1.3.1")

        changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
        newest, released = re.search(r"^## \[(.+?)\] — (\S+)$", changelog, re.M).groups()
        self.assertEqual((newest, released), (DATASET_VERSION, RELEASE_DATE))
        self.assertIn(f'date-released: "{released}"', cff)
        self.assertEqual(cm["dateModified"], released)

        self.assertEqual(cff.count(f'doi: "{DOI}"'), 2, "the dataset and its preferred citation")
        self.assertEqual(cm["identifier"], f"https://doi.org/{DOI}")
        for rel in ("README.md", "METHODOLOGY.md", "distribution/huggingface/README.md", "web/index.html",
                    "dist/llms.txt", "dist/llms-full.txt", "dist/datapackage.json", "dist/croissant.json"):
            self.assertIn(f"https://doi.org/{DOI}", (REPO / rel).read_text(encoding="utf-8"), rel)

        zen = json.loads((REPO / ".zenodo.json").read_text(encoding="utf-8"))
        self.assertEqual(zen["version"], "1.3.1")
        self.assertEqual(zen["license"], "cc-by-4.0")

        orcid = f"https://orcid.org/{zen['creators'][0]['orcid']}"
        self.assertEqual(cff.count(f'orcid: "{orcid}"'), 2, "the dataset and its preferred citation")
        self.assertEqual(cm["author"][0]["@id"], orcid)
        for rel in ("README.md", "distribution/huggingface/README.md", "web/index.html"):
            self.assertIn(orcid, (REPO / rel).read_text(encoding="utf-8"), rel)

        mcp_reg = json.loads((REPO / "distribution" / "mcp-registry" / "server.json").read_text(encoding="utf-8"))
        self.assertEqual(mcp_reg["version"], "1.3.1")
        self.assertEqual(mcp_reg["name"], "io.github.Akinloluwinc/access-lag-atlas")
        self.assertLessEqual(len(mcp_reg["description"]), 100)
        from atlas.mcp_server import MCP_TOOLS
        self.assertEqual(mcp_reg["_meta"]["org.accesslagatlas/metadata"]["tools"], [tool["name"] for tool in MCP_TOOLS])

        manifest = json.loads((DIST / "release_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["dataset_version"], "1.3.1")
        openapi = json.loads((DIST / "openapi.json").read_text(encoding="utf-8"))
        self.assertEqual(openapi["info"]["version"], "1.3.1")

    def test_public_texts_name_the_present_number_of_countries(self) -> None:
        """A new country also changes the texts that readers, search engines and registries see."""
        countries = len(load_countries())
        pairs = f"{countries * len(load_products()):,}"
        with_pairs = ("README.md", "CITATION.cff", ".zenodo.json", "distribution/huggingface/README.md", "notebooks/01_headline_findings.ipynb")
        for rel in (*with_pairs, "codemeta.json", "distribution/mcp-registry/server.json", "dist/spa.html", "dist/index.html"):
            text = (REPO / rel).read_text(encoding="utf-8")
            self.assertEqual({int(n) for n in re.findall(r"\b(\d\d)\W{0,2}(?:-country|countries)\b", text)}, {countries}, rel)
            if rel in with_pairs:
                self.assertIn(pairs, text, rel)

    def test_price_summary_covers_every_country_with_a_price(self) -> None:
        """Four countries once joined lag_prices.csv while this table stayed at 33 countries."""
        priced = [r["product_id"] for r in read_csv(MED / "analysis" / "lag_prices.csv") if r["unit_price_first_delivery_usd"]]
        for r in read_csv(MED / "analysis" / "price_summary.csv"):
            self.assertEqual(int(r["pairs_with_price"]), priced.count(r["product_id"]), r["product_id"])

    def test_first_prices_follow_one_rule_in_every_country(self) -> None:
        """A wave's own script once averaged two presentations of one day, and skipped a flagged first delivery."""
        if str(REPO / "scripts") not in sys.path:
            sys.path.insert(0, str(REPO / "scripts"))
        import build_med_prices

        deliveries: dict[tuple[str, str], list[dict]] = {}
        for t in read_csv(MED / "prices" / "transactions.csv"):
            if t["actual_delivery_date"] and t["flag"] != "before_first_approval":
                t["unit_price_usd"] = float(t["unit_price_usd"]) if t["unit_price_usd"] else ""
                t["units"] = int(t["units"]) if t["units"] else ""
                deliveries.setdefault((t["product_id"], t["iso3"]), []).append(t)
        fields = ("first_global_fund_delivery", "presentation", "transactions_in_first_delivery",
                  "unit_price_first_delivery_usd", "latest_year", "latest_unit_price_usd")
        for r in read_csv(MED / "analysis" / "lag_prices.csv"):
            pair = (r["product_id"], r["iso3"])
            want = build_med_prices.price_line(*pair, deliveries.get(pair, []), {}, {})
            self.assertEqual({f: r[f] for f in fields}, {f: str(want.get(f, "")) for f in fields}, pair)

    def test_reproducible_launch_brief_and_8_persona_red_team_audit(self) -> None:
        md_path = REPO / "reports" / "launch_investment_research_brief.md"
        html_path = REPO / "reports" / "launch_investment_research_brief.html"
        self.assertTrue(md_path.is_file())
        self.assertTrue(html_path.is_file())
        md = md_path.read_text(encoding="utf-8")
        self.assertGreater(len(md), 18_000)
        for expected_tok in ("v1.3.1", "42 countries", "Diagnostics", "Biologics", "Lenacapavir", "R21/Matrix-M", "Typbar-TCV", "@dataset"):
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
            table = [r for r in read_csv(UNIFIED / "lags.csv") if r["status"] == "computed"]
            bio_bounds = [r["bound"] for r in table if r["modality"] == "biologic" and r["segment"] == "approval_to_registration"]
            self.assertGreaterEqual(bio["clean_pairs"], 16)  # Uganda, Zimbabwe and Tanzania are bounded (DEC-2026-12-28-07)
            self.assertEqual(bio["clean_pairs"], bio_bounds.count(""))
            self.assertEqual(bio["bounded_or_excluded_count"], len(bio_bounds) - bio_bounds.count(""))
            self.assertGreater(bio["median_low_months"], 12.0)  # more than a year where the register keeps first-registration dates

            # Xpert MTB/RIF M1 anchored to April 2009 European CE-IVD (DEC-2026-12-28-06): 17 post-2011 clean, 20 year-2011 upper_bound
            xpert_m1 = client.trace_provenance("xpert_mtb_rif", "M1")
            self.assertEqual((xpert_m1["milestone"]["date"], xpert_m1["caveats"]), ("2009-04", []))
            dx = client.query_lags(product_id="xpert_mtb_rif", segment="Total", include_rows=False)["summary"]
            self.assertEqual(dx["clean_pairs"], 22)
            self.assertIsNotNone(dx["median_low_months"])
            bounds = [r["bound"] for r in table if r["product_id"] == "xpert_mtb_rif" and r["segment"] == "Total"]
            self.assertEqual(dx["bound_breakdown"], {"upper_bound": 20})
            self.assertEqual(set(bounds), {"", "upper_bound"})
            dx_prices = client.get_price_vs_lag(modality="diagnostic")
            self.assertGreater(len(dx_prices["annual_price_series"]), 200)
            self.assertEqual({r["currency"] for r in dx_prices["annual_price_series"]}, {"USD"})

            # Wave 2 Asia/LatAm country dossiers & vaccines
            bra = client.get_country_dossier("BRA")
            self.assertEqual(len(bra["products"]), 36)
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

        # 3. lag_prices covers all 36 x 42 = 1,512 pairs including priced diagnostic pairs
        with AtlasClient() as client:
            dx_pvl = client.get_price_vs_lag(modality="diagnostic")
            self.assertEqual(dx_pvl["total_pairs"], 210)
            self.assertGreater(dx_pvl["priced_pairs"], 50)
            all_pvl = client.get_price_vs_lag()
            self.assertEqual(all_pvl["total_pairs"], 1512)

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
            # The yearly lists start in 2001; COFEPRIS's list of original biotech brands dates the older ones (DEC-2026-12-28-03)
            for pid, date, number in (("trastuzumab", "2000", "202M2000"), ("rituximab", "1998", "248M98"),
                                      ("insulin_glargine", "2001", "189M2001"), ("tocilizumab", "2009", "044M2009")):
                trace = client.trace_provenance(pid, "M3", "MEX")
                self.assertEqual((trace["milestone"]["date"], trace["caveats"]), (date, []), pid)
                self.assertIn(number, trace["milestone"]["evidence"])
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

    def test_mexican_numbers_keep_the_year_of_first_registration(self) -> None:
        """DEC-2026-12-28-03: the year in a number of COFEPRIS's reference list is the year of the yearly list it first stood in."""
        scripts_dir = str(REPO / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import registers_wave3a

        numbers = ("202M2000", "248M98", "189M2001", "without a year")
        self.assertEqual([registers_wave3a.year_in_number(n) for n in numbers], ["2000", "1998", "2001", ""])
        first_listed = {r["registration_no"]: (r["brand"], r["date"][:4]) for r in registers_wave3a.load_mex()}
        reference = {r["registration_no"]: (r["brand"], r["date"]) for r in registers_wave3a.load_mex_reference()}
        since_2001 = {number: row for number, row in reference.items() if row[1] >= "2001"}
        self.assertEqual({row[0] for row in since_2001.values()}, {"LANTUS", "ROACTEMRA", "KADCYLA"})
        self.assertEqual(since_2001, {number: first_listed.get(number) for number in since_2001})

    def test_vaccine_roles_are_not_guessed(self) -> None:
        """DEC-2026-12-28-02: "other brand" needs a source that names it, and a wait needs a need for the vaccine."""
        roles = {(r["product_id"], r["iso3"]): r for r in read_csv(DATA / "extracted" / "m6_roles.csv")}
        type_of = {pid: r["vaccine_type"] for (pid, _), r in roles.items()}
        with_event = {(e["iso3"], type_of[e["product_id"]]) for e in read_csv(DATA / "reference" / "m6_events.csv")}
        with_event |= {(r["iso3"], r["who_vaccine"]) for r in read_csv(DATA / "reference" / "vaccine_brand_by_country.csv")}
        m6 = {(r["product_id"], r["iso3"]): r for r in read_csv(UNIFIED / "milestones.csv")
              if r["modality"] == "vaccine" and r["milestone_code"] == "M6"}
        total = {(r["product_id"], r["iso3"]): r for r in read_csv(UNIFIED / "lags.csv") if r["segment"] == "Total"}
        for (pid, iso3), r in roles.items():
            named = r["brands_received_2016_2026"] != "none" or (iso3, r["vaccine_type"]) in with_event
            if r["role"] == "other_brand":
                self.assertTrue(named, (pid, iso3))
            elif r["role"] == "brand_unknown":
                self.assertFalse(named, (pid, iso3))
                self.assertEqual((m6[(pid, iso3)]["status"], total[(pid, iso3)]["status"]), ("not_found", "missing_M6"), (pid, iso3))
        # Archived primary articles now resolve MEX Rotarix (PMC6783135) & MAR Prevenar 13 (PMC9838000); unresolved non-Gavi pairs stay brand_unknown.
        self.assertEqual([roles[k]["role"] for k in (("rotarix", "MEX"), ("prevenar13", "MAR"))], ["first_introduction"] * 2)
        self.assertEqual([roles[k]["role"] for k in (("prevenar13", "NAM"), ("gardasil4", "ZAF"))], ["brand_unknown"] * 2)
        # WHO's "Yes (R)", for risk groups, is a yes: these countries give a meningococcal vaccine of unknown brand.
        self.assertEqual([roles[("menafrivac", iso3)]["role"] for iso3 in ("ARG", "BRA", "THA")], ["brand_unknown"] * 3)

    def test_a_named_brand_decides_where_a_shipment_label_fits_two(self) -> None:
        """DEC-2027-01-01-01: UNICEF's "TCV-5" fits Typbar-TCV and TYPHIBEV. A source that names the country's brand decides."""
        table = {(r["iso3"], r["who_vaccine"]): r for r in read_csv(DATA / "reference" / "vaccine_brand_by_country.csv")}
        self.assertIn(("NPL", "Typhoid conjugate vaccine"), table)
        roles = {(r["product_id"], r["iso3"]): r for r in read_csv(DATA / "extracted" / "m6_roles.csv")}
        rows = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in read_csv(UNIFIED / "milestones.csv")}
        typhoid = {iso3: r for (iso3, vaccine), r in table.items() if vaccine == "Typhoid conjugate vaccine"}
        for iso3, r in typhoid.items():
            found = [code for code in ("M4", "M5", "M6") if rows[("typbar_tcv", iso3, code)]["status"] == "found"]
            if r["product_id"] == "typbar_tcv":
                self.assertEqual((r["brand"], found), ("Typbar-TCV", ["M4", "M5", "M6"]), iso3)
                self.assertNotIn("probable", rows[("typbar_tcv", iso3, "M5")]["notes"])
            else:  # the deliveries belong to the other brand
                self.assertEqual((r["product_id"], found, roles[("typbar_tcv", iso3)]["role"]), ("", [], "other_brand"), iso3)
                for code in ("M5", "M6"):
                    self.assertIn(r["brand"], rows[("typbar_tcv", iso3, code)]["notes"], (iso3, code))

    def test_first_deliveries_after_the_gap_in_the_reports_are_latest_possible(self) -> None:
        """No UNICEF report covers 11 September to 31 December 2025. If one does some day, drop REPORT_GAP and these bounds."""
        in_gap = [r for r in read_csv(DATA / "extracted" / "unicef_gavi_shipments.csv")
                  if "2025-09-11" <= r["actual_delivery_date"] <= "2025-12-31"]
        # one misprint: the report of 2024 cannot hold a delivery of December 2025
        self.assertEqual([(r["report_file"], r["country"]) for r in in_gap], [("Gavi-shipments-2024.pdf", "Tanzania")])
        bounded = {(c["product_id"], c["iso3"]) for c in read_csv(UNIFIED / "caveats.csv")
                   if c["milestone_code"] == "M5" and c["caveat"] == "upper_bound"}
        late = [r for r in read_csv(UNIFIED / "milestones.csv")
                if r["milestone_code"] == "M5" and r["source_id"].startswith("unicef_gavi") and r["date"] > "2025-12-31"]
        self.assertGreaterEqual(len(late), 3)
        for r in late:
            self.assertIn((r["product_id"], r["iso3"]), bounded)
            self.assertEqual(r["confidence"], "medium", r["iso3"])

    def test_countries_without_malaria_do_not_wait_for_a_malaria_vaccine(self) -> None:
        listed = read_csv(DATA / "reference" / "vaccine_not_needed.csv")
        self.assertEqual({r["iso3"] for r in listed}, {"ARG", "EGY", "MAR", "LKA"})
        sources = {r["source_id"]: r["archived_copy"] for r in read_csv(DATA / "sources.csv")}
        saved = {r["path"] for r in read_csv(REPO / "sources" / "manifest.csv")}
        names = {c["iso3"]: c["name"] for c in load_countries()}
        total = {(r["product_id"], r["iso3"]): r for r in read_csv(UNIFIED / "lags.csv") if r["segment"] == "Total"}
        for r in listed:
            self.assertIn(sources[r["source_id"]], saved)
            year = re.search(r"\d{4}", r["reason"]).group()
            self.assertTrue(names[r["iso3"]] in r["evidence"] and year in r["evidence"], r["iso3"])
            for pid in ("mosquirix", "r21"):
                self.assertEqual((total[(pid, r["iso3"])]["role"], total[(pid, r["iso3"])]["status"]), ("not_needed", "missing_M6"))
        waiting = {(r["iso3"], r["product_id"]) for r in total.values() if r["modality"] == "vaccine" and r["status"] == "open"}
        self.assertFalse({iso3 for iso3, pid in waiting if pid in ("mosquirix", "r21")} & {"ARG", "EGY", "MAR", "LKA"})
        for f in read_csv(UNIFIED / "findings.csv"):  # the earlier end of an estimate comes first
            if f["median_low_months"] and f["median_high_months"]:
                self.assertLessEqual(float(f["median_low_months"]), float(f["median_high_months"]), f["group"])

    def test_no_patient_started_is_not_a_first_use(self) -> None:
        rows = {(r["product_id"], r["iso3"]): r for r in read_csv(MED / "milestones.csv")
                if r["milestone_code"] == "M6" and r["status"] == "found" and r["source_id"].startswith("med_who_tb")}
        for key, r in rows.items():
            self.assertNotIn(f"{r['date']}:yes(0 started)", r["evidence"], key)

    def test_tb_rollout_needs_ten_patients_in_a_year(self) -> None:
        """DEC-2026-12-28-08: one patient is not a national rollout, and neither is a "yes" without a number."""
        rows = {(r["product_id"], r["iso3"]): r for r in read_csv(UNIFIED / "milestones.csv")
                if r["milestone_code"] == "M6" and r["status"] == "found" and r["source_id"].startswith("med_who_tb")}
        bounded = {(c["product_id"], c["iso3"]) for c in read_csv(UNIFIED / "caveats.csv")
                   if c["milestone_code"] == "M6" and c["caveat"] == "upper_bound"}
        for key, r in rows.items():
            counts = {y: int(n) for y, n in re.findall(r"(\d{4}):yes ?\((\d+) started\)", r["evidence"])}
            if max(counts.values(), default=0) < 10:
                self.assertEqual(r["m6_scope"], "ministry_pilot", key)
            else:
                self.assertEqual(r["m6_scope"], "national_programme", key)
                self.assertGreaterEqual(counts.get(r["date"], 0), 10, key)
        # Argentina: 1 patient in 2018, 15 in 2019. Kenya: 1 in 2015, no answer for 2016, 10 in 2017.
        self.assertEqual((rows[("bdq", "ARG")]["date"], ("bdq", "ARG") in bounded), ("2019", False))
        self.assertEqual((rows[("bdq", "KEN")]["date"], ("bdq", "KEN") in bounded), ("2017", True))
        self.assertEqual((rows[("dlm", "CMR")]["date"], rows[("dlm", "CMR")]["m6_scope"]), ("2017", "ministry_pilot"))
        # Zimbabwe and Sri Lanka: "yes" to the pretomanid regimen for 2023, and no number.
        for iso in ("ZWE", "LKA"):
            self.assertEqual((rows[("pa", iso)]["date"], rows[("pa", iso)]["m6_scope"]), ("2023", "ministry_pilot"))

    def test_who_tb_answers_are_read_alike_in_every_country(self) -> None:
        """A "yes" is a start unless WHO's file gives 0 patients. A date after a year without an answer is a latest-possible one."""
        bounded = {(c["product_id"], c["iso3"]) for c in read_csv(UNIFIED / "caveats.csv")
                   if c["milestone_code"] == "M6" and c["caveat"] == "upper_bound"}
        rows = [r for r in read_csv(UNIFIED / "milestones.csv")
                if r["milestone_code"] == "M6" and r["source_id"].startswith("med_who_tb")]
        self.assertGreater(len(rows), 100)
        for r in rows:
            key = (r["product_id"], r["iso3"])
            answers = {y: (a, n) for y, a, n in re.findall(r"(\d{4}):(yes|no|unknown)(?: ?\((\d+) started\))?", r["evidence"])}
            started = any(a == "yes" and n != "0" for a, n in answers.values())
            self.assertEqual(r["status"], "found" if started else "not_found", key)
            if started:
                answer, number = answers.get(str(int(r["date"]) - 1), ("", ""))
                not_yet = answer == "no" or (number != "" and int(number) < 10)
                # lzd BPaLM starts always carry upper_bound because linezolid was used in MDR-TB regimens prior to BPaLM
                expected_ub = True if r["product_id"] == "lzd" else (not not_yet)
                self.assertEqual(key in bounded, expected_ub, key)

    def test_a_median_moved_by_a_caveat_goes_to_a_person(self) -> None:
        """A caveat decides which lags are clean. A shift that follows one is for a person; one with no cause is refused."""
        import contextlib

        from atlas import verifier

        def write(path: pathlib.Path, rows: list[dict]) -> None:
            with path.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)

        def flags(drop_caveat_of: str) -> tuple[str, set[str]]:
            with tempfile.TemporaryDirectory() as tmp:
                base = pathlib.Path(tmp)
                shutil.copy(UNIFIED / "milestones.csv", base / "milestones.csv")
                findings = read_csv(UNIFIED / "findings.csv")
                row = next(f for f in findings if f["modality"] == "biologic" and f["figure"] == "approval_to_registration_M1_to_M3")
                row["pairs"] = str(int(row["pairs"]) + 1)  # the baseline had one more clean biologic pair
                write(base / "findings.csv", findings)
                caveats = read_csv(UNIFIED / "caveats.csv")
                gone = next(c for c in caveats if c["modality"] == drop_caveat_of and c["milestone_code"] == "M3")
                write(base / "caveats.csv", [c for c in caveats if c is not gone])
                with contextlib.redirect_stdout(io.StringIO()):
                    report = verifier.run_verify(baseline_dir=base, changed_files=["data/unified/caveats.csv"])
            return report["verdict"], {f["code"] for f in report["flags"] if f["gate"] == "median_regression"}

        self.assertEqual(flags("biologic"), ("ESCALATE_TIER2", {"caveat_driven_shift"}))
        self.assertEqual(flags("vaccine"), ("REQUEST_CHANGES", {"collateral_modality_shift"}))

    def test_registers_that_list_only_licences_in_force_give_latest_possible_dates(self) -> None:
        """DEC-2026-12-28-07, with the pairs set aside by DEC-2026-12-28-09 and DEC-2026-12-28-10."""
        caveats = {(c["product_id"], c["iso3"], c["milestone_code"]): c for c in read_csv(UNIFIED / "caveats.csv")}
        m3 = [r for r in read_csv(UNIFIED / "milestones.csv")
              if r["milestone_code"] == "M3" and r["status"] == "found" and r["iso3"] in ("UGA", "ZWE", "TZA")]
        self.assertGreaterEqual(len(m3), 59)
        for r in m3:
            self.assertIn((r["product_id"], r["iso3"], "M3"), caveats, r["source_id"])
        self.assertEqual(caveats[("rotarix", "UGA", "M3")]["caveat"], "exclude")
        registers = {c["iso3"]: c["register_lapsed_dropped"] for c in read_csv(UNIFIED / "countries.csv")}
        self.assertEqual([registers[iso3] for iso3 in ("UGA", "ZWE", "TZA", "KEN", "ETH")], ["yes"] * 5)
        lags = {(r["product_id"], r["iso3"], r["segment"]): r for r in read_csv(UNIFIED / "lags.csv")}
        for iso3 in ("MEX", "BRA"):  # registered before the approval that starts the clock
            self.assertEqual(lags[("rotarix", iso3, "Total")]["bound"], "excluded")
            self.assertEqual(lags[("rotarix", iso3, "reg_to_rollout")]["bound"], "")
        for key in (("rituximab", "BWA"), ("rituximab", "IDN"), ("trastuzumab", "IDN"), ("xpert_mtb_ultra", "BWA")):
            self.assertEqual(caveats[key + ("M6",)]["caveat"], "upper_bound", key)
        with AtlasClient() as client:
            bio = client.query_lags(modality="biologic", segment="Total", m6_scope="national_programme", include_rows=False)["summary"]
            self.assertEqual((bio["clean_pairs"], bio["median_low_months"]), (0, None))
            self.assertEqual(client.trace_provenance("dtg_ped", "M2")["milestone"]["date"], "2020-11-19")

    def test_track1_depth_milestones_and_standalone_packaging(self) -> None:
        from atlas.cache import resolve_db_path

        # 1. Track 1 curated milestones: Brazil CONITEC (biologics + medicines), WHO WLA-CRP, WHO CRP IVD, Xpert Ultra M6
        with AtlasClient() as client:
            for pid, expected_date in (("trastuzumab", "2012-07-26"), ("rituximab", "2012-09-11"), ("tocilizumab", "2012-09-11")):
                tr = client.trace_provenance(pid, "M6", "BRA")["milestone"]
                self.assertEqual((tr["date"], tr["m6_scope"]), (expected_date, "policy_adoption"), pid)
            for pid, expected_date in (("dtg50", "2015-10-29"), ("dlm", "2020-08-26"), ("pa", "2023-09-22")):
                tr = client.trace_provenance(pid, "M6", "BRA")["milestone"]
                self.assertEqual((tr["date"], tr["m6_scope"]), (expected_date, "policy_adoption"), pid)

            # WHO WLA-CRP len_inj M3 carries who_crp + mandatory upper_bound
            for iso, expected_date in (("MOZ", "2026-01-13"), ("UGA", "2026-01-05"), ("ZMB", "2025-11-04"), ("MWI", "2025-11-28")):
                tr = client.trace_provenance("len_inj", "M3", iso)
                self.assertEqual((tr["milestone"]["date"], tr["milestone"]["regulatory_pathway"]), (expected_date, "who_crp"), iso)
                self.assertTrue(any(c["caveat"] == "upper_bound" for c in tr["caveats"]), iso)

            # WHO CRP IVD oraquick_hiv_st M3: Nigeria exact day, Rwanda renewal-guarded year 2020 (not 2025-07-31)
            nga_oq = client.trace_provenance("oraquick_hiv_st", "M3", "NGA")
            self.assertEqual((nga_oq["milestone"]["date"], nga_oq["milestone"]["regulatory_pathway"]), ("2023-09-06", "who_crp"))
            self.assertTrue(any(c["caveat"] == "upper_bound" for c in nga_oq["caveats"]))
            rwa_oq = client.trace_provenance("oraquick_hiv_st", "M3", "RWA")
            self.assertEqual((rwa_oq["milestone"]["date"], rwa_oq["milestone"]["date_precision"], rwa_oq["milestone"]["regulatory_pathway"]), ("2020", "year", "who_crp"))
            self.assertTrue(any(c["caveat"] == "upper_bound" for c in rwa_oq["caveats"]))

            # Xpert MTB/RIF Ultra M6 clean national programme lags in ZAF (2017), UGA (2018-07), BWA (2019), BRA (2019) + bounded RWA (2021-12)
            self.assertEqual(client.trace_provenance("xpert_mtb_ultra", "M6", "ZAF")["milestone"]["date"], "2017")
            self.assertEqual(client.trace_provenance("xpert_mtb_ultra", "M6", "UGA")["milestone"]["date"], "2018-07")
            self.assertEqual(client.trace_provenance("xpert_mtb_ultra", "M6", "BWA")["milestone"]["date"], "2019")
            self.assertEqual(client.trace_provenance("xpert_mtb_ultra", "M6", "BRA")["milestone"]["date"], "2019")
            rwa_ultra = client.trace_provenance("xpert_mtb_ultra", "M6", "RWA")
            self.assertEqual(rwa_ultra["milestone"]["date"], "2021-12")
            self.assertTrue(any(c["caveat"] == "upper_bound" for c in rwa_ultra["caveats"]))
            ultra_tot = client.query_lags(product_id="xpert_mtb_ultra", segment="Total", include_rows=False)["summary"]
            self.assertEqual(ultra_tot["clean_pairs"], 3)  # Botswana is a latest-possible date (DEC-2026-12-28-10)

            # Xpert MTB/RIF M6 now covers all 42/42 countries including AGO/MLI (2014), BEN (2012), NER (2013), SLE (2016) clean
            self.assertEqual(client.trace_provenance("xpert_mtb_rif", "M6", "EGY")["milestone"]["date"], "2015")
            self.assertEqual(client.trace_provenance("xpert_mtb_rif", "M6", "PER")["milestone"]["date"], "2018")
            rif_m6 = [r for r in read_csv(UNIFIED / "milestones.csv") if r["product_id"] == "xpert_mtb_rif" and r["milestone_code"] == "M6" and r["status"] == "found"]
            self.assertEqual(len(rif_m6), 42)

            # OraQuick HIV Self-Test M6 ministry_pilot rollouts (VNM, MWI, ZMB, ZWE clean; SWZ, KEN, ZAF upper_bound)
            for iso, expected_date, is_ub in (
                ("VNM", "2016-05", False),
                ("MWI", "2016", False),
                ("ZMB", "2016", False),
                ("ZWE", "2016", False),
                ("SWZ", "2019-04", True),
                ("KEN", "2017-11", True),
                ("ZAF", "2018-04", True),
            ):
                tr = client.trace_provenance("oraquick_hiv_st", "M6", iso)
                self.assertEqual((tr["milestone"]["date"], tr["milestone"]["m6_scope"]), (expected_date, "ministry_pilot"), iso)
                self.assertEqual(any(c["caveat"] == "upper_bound" for c in tr["caveats"]), is_ub, iso)

            # DEC-2026-12-28-05 & DEC-2026-12-28-06: diagnostic Total headline counts national_programme only (17 Xpert MTB/RIF + 3 Xpert Ultra = 20 clean; Ultra in Botswana is bounded under DEC-2026-12-28-10), separating ministry_pilot (4 clean + 3 bounded OraQuick)
            dx_findings = {r["group"]: r for r in client.list_findings(modality="diagnostic", figure="total_M1_to_M6")["findings"]}
            self.assertEqual(dx_findings["all diagnostics (42 countries)"]["pairs"], 25)
            self.assertEqual(dx_findings["m6_scope: national_programme"]["pairs"], 25)
            self.assertEqual(dx_findings["m6_scope: ministry_pilot"]["pairs"], 4)
            self.assertEqual(dx_findings["m6_scope: ministry_pilot"]["bounded_or_excluded"], 3)
            dx_bn = client.get_bottleneck_breakdown(modality="diagnostic", group_by="segment")
            dx_tot_seg = next(b for b in dx_bn["breakdown"] if b["group"] == "Total")
            self.assertEqual(dx_tot_seg["clean_pairs"], 25)
            self.assertTrue(any("DEC-2026-12-28-05" in w for w in dx_bn["warnings"]), dx_bn["warnings"])

            # DEC-2026-12-28-04: biologic Total headline counts national_programme only (all 8 are upper_bound: DEC-2026-12-28-10 bounds IDN trastuzumab/rituximab and BWA rituximab, so no median is quoted), separating policy_adoption (6 clean + 2 upper_bound)
            for pid, iso, expected_date, expected_scope, bounded in (
                ("trastuzumab", "IDN", "2010", "national_programme", True),
                ("rituximab", "IDN", "2014", "national_programme", True),
                ("rituximab", "BWA", "2014", "national_programme", True),
                ("trastuzumab", "MEX", "2007", "national_programme", True),
                ("rituximab", "MEX", "2010", "national_programme", True),
                ("rituximab", "ZAF", "2012", "national_programme", True),
                ("trastuzumab", "BWA", "2017", "national_programme", True),
                ("insulin_glargine", "MEX", "2019-01", "national_programme", True),
                ("trastuzumab", "PHL", "2008", "policy_adoption", False),
                ("trastuzumab", "MAR", "2009-10", "policy_adoption", False),
                ("rituximab", "MAR", "2009-10", "policy_adoption", False),
                ("trastuzumab", "ZAF", "2019-12", "policy_adoption", True),
                ("insulin_glargine", "ZAF", "2020", "policy_adoption", True),
            ):
                tr = client.trace_provenance(pid, "M6", iso)
                self.assertEqual((tr["milestone"]["date"], tr["milestone"]["m6_scope"]), (expected_date, expected_scope), (pid, iso))
                self.assertEqual(any(c["caveat"] == "upper_bound" for c in tr["caveats"]), bounded, (pid, iso))

            bio_findings = {r["group"]: r for r in client.list_findings(modality="biologic", figure="total_M1_to_M6")["findings"]}
            self.assertEqual(bio_findings["all biologics (42 countries)"]["pairs"], 0)
            self.assertEqual(bio_findings["all biologics (42 countries)"]["bounded_or_excluded"], 8)
            self.assertEqual(bio_findings["m6_scope: national_programme"]["pairs"], 0)
            self.assertEqual(bio_findings["m6_scope: policy_adoption"]["pairs"], 7)
            self.assertEqual(bio_findings["m6_scope: policy_adoption"]["bounded_or_excluded"], 2)
            bio_bn = client.get_bottleneck_breakdown(modality="biologic", group_by="segment")
            bio_tot_seg = next(b for b in bio_bn["breakdown"] if b["group"] == "Total")
            self.assertEqual(bio_tot_seg["clean_pairs"], 0)
            self.assertTrue(any("DEC-2026-12-28-04" in w for w in bio_bn["warnings"]), bio_bn["warnings"])

        # 2. Standalone PyPI cache resolution & packaging/registry parity
        self.assertEqual(resolve_db_path(), DIST / "atlas.sqlite")
        pyproj = (REPO / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('version = "1.3.1"', pyproj)
        self.assertIn("10.5281/zenodo.25713537", pyproj)
        mcp_reg = json.loads((REPO / "distribution" / "mcp-registry" / "server.json").read_text(encoding="utf-8"))
        self.assertEqual(mcp_reg["version"], "1.3.1")
        self.assertEqual(mcp_reg["_meta"]["org.accesslagatlas/metadata"]["doi"], "10.5281/zenodo.25713537")
        self.assertIn("mcp-name: io.github.Akinloluwinc/access-lag-atlas", (REPO / "README.md").read_text(encoding="utf-8"))
        self.assertTrue((REPO / ".github" / "workflows" / "publish-pypi.yml").is_file())
        self.assertTrue((REPO / "docs" / "PYPI_AND_MCP_REGISTRY.md").is_file())

    def test_wave3b_asia_and_tha_fda_lka_nmra(self) -> None:
        scripts_dir = str(REPO / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import registers_wave3b

        self.assertEqual(registers_wave3b.be_year_to_ce("1C 10/52 (NB)"), "2009")
        self.assertEqual(registers_wave3b.be_year_to_ce("2C 4/53 (NB)"), "2010")
        self.assertEqual(registers_wave3b.be_year_to_ce("1C 50/60 (NBC)"), "2017")
        with AtlasClient() as client:
            for pid, expected_yr in (
                ("rotarix", "2009"),
                ("rotateq", "2012"),
                ("gardasil4", "2012"),
                ("gardasil9", "2017"),
                ("prevenar13", "2010"),
            ):
                tr = client.trace_provenance(pid, "M3", "THA")
                self.assertEqual(tr["milestone"]["date"], expected_yr, pid)
                self.assertTrue(any(c["caveat"] == "upper_bound" for c in tr["caveats"]), pid)
            for pid, expected_d in (("dtg50", "2019-12-04"), ("tld", "2019-12-27")):
                tr = client.trace_provenance(pid, "M3", "THA")
                self.assertEqual((tr["milestone"]["date"], tr["milestone"]["regulatory_pathway"]), (expected_d, "who_crp"))
                self.assertTrue(any(c["caveat"] == "upper_bound" for c in tr["caveats"]))
            # Sri Lanka current-licence-only register is never written as M3
            self.assertEqual(client.trace_provenance("dtg50", "M3", "LKA")["milestone"]["status"], "not_found")
            # Nepal introduced TyphiBEV (PMC12851488), NOT typbar_tcv
            self.assertEqual(client.trace_provenance("typbar_tcv", "M6", "NPL")["milestone"]["status"], "not_applicable")
            self.assertEqual(client.trace_provenance("typbar_tcv", "M5", "NPL")["milestone"]["status"], "not_found")
            # Thailand trastuzumab NLEM 2014 tagged policy_adoption (DEC-2026-12-28-04)
            tha_tras = client.trace_provenance("trastuzumab", "M6", "THA")
            self.assertEqual((tha_tras["milestone"]["date"], tha_tras["milestone"]["m6_scope"]), ("2014", "policy_adoption"))
            # WHO regions
            self.assertEqual(client.get_country_dossier("THA")["investment_context"]["who_region"], "SEARO")
            self.assertEqual(client.get_country_dossier("NPL")["investment_context"]["who_region"], "SEARO")
            self.assertEqual(client.get_country_dossier("LKA")["investment_context"]["who_region"], "SEARO")
            self.assertEqual(client.get_country_dossier("KHM")["investment_context"]["who_region"], "WPRO")
            # WMR & Xpert M6 checks
            # Injectable artesunate: WHO's reports do not show the year of the change, so each date is a latest-possible one
            for iso, yr in (("THA", "2018"), ("KHM", "2015"), ("NPL", "2013"), ("LKA", "2018")):
                tr = client.trace_provenance("as_inj", "M6", iso)
                self.assertEqual(tr["milestone"]["date"], yr, iso)
                self.assertTrue(any(c["caveat"] == "upper_bound" for c in tr["caveats"]), iso)
            self.assertEqual(client.trace_provenance("pyras", "M6", "THA")["milestone"]["date"], "2019")
            for iso, yr, is_ub in (("THA", "2011", True), ("KHM", "2011", True), ("NPL", "2012", False), ("LKA", "2012", False)):
                tr = client.trace_provenance("xpert_mtb_rif", "M6", iso)
                self.assertEqual(tr["milestone"]["date"], yr, iso)
                self.assertEqual(any(c["caveat"] == "upper_bound" for c in tr["caveats"]), is_ub, iso)

    def test_wave3c_africa_and_ben_mli_sle_registers(self) -> None:
        scripts_dir = str(REPO / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import registers_wave3c

        self.assertEqual(registers_wave3c.amm_year_ben("AMM_2018_3730"), "2018")
        self.assertEqual(registers_wave3c.amm_year_ben("G0006/12"), "2012")
        self.assertEqual(registers_wave3c.amm_year_ben("9240/12"), "2012")
        self.assertEqual(registers_wave3c.visa_year_mli("2017-001909"), "2017")
        self.assertEqual(registers_wave3c.visa_year_mli("626/11-1994"), "1994")
        with AtlasClient() as client:
            # BEN ABMed clean original-year registrations (lapsed_dropped=false)
            for pid, yr in (
                ("rotarix", "2018"), ("synflorix", "2012"), ("menafrivac", "2012"),
                ("pneumosil", "2020"), ("mosquirix", "2024"),
                ("as_inj", "2012"), ("pyras", "2016"), ("tld", "2018"), ("dtg50", "2020"),
                ("insulin_glargine", "2015"),
            ):
                tr = client.trace_provenance(pid, "M3", "BEN")
                self.assertEqual(tr["milestone"]["date"], yr, pid)
                self.assertFalse(any(c["caveat"] == "upper_bound" for c in tr["caveats"]), pid)
            # BEN OraQuick WHO PQ IVD CRP
            ben_oq = client.trace_provenance("oraquick_hiv_st", "M3", "BEN")
            self.assertEqual((ben_oq["milestone"]["date"], ben_oq["milestone"]["regulatory_pathway"]), ("2026-10-09", "who_crp"))
            self.assertTrue(any(c["caveat"] == "upper_bound" for c in ben_oq["caveats"]))
            # MLI DPM CSV (upper_bound)
            for pid, yr in (("as_inj", "2017"), ("tld", "2024")):
                tr = client.trace_provenance(pid, "M3", "MLI")
                self.assertEqual(tr["milestone"]["date"], yr, pid)
                self.assertTrue(any(c["caveat"] == "upper_bound" for c in tr["caveats"]), pid)
            # SLE PBSL PDFs (upper_bound floor_year=2021) + exclusions
            for pid, expected_d in (
                ("rotarix", "2022-04-08"), ("as_inj", "2021-11-19"),
                ("dtg50", "2022-04-08"), ("rituximab", "2022-12-15"),
            ):
                tr = client.trace_provenance(pid, "M3", "SLE")
                self.assertEqual(tr["milestone"]["date"], expected_d, pid)
                self.assertTrue(any(c["caveat"] == "upper_bound" for c in tr["caveats"]), pid)
            self.assertEqual(client.trace_provenance("trastuzumab", "M3", "SLE")["milestone"]["status"], "not_found")
            self.assertEqual(client.trace_provenance("typbar_tcv", "M3", "SLE")["milestone"]["status"], "not_found")
            # AGO & NER M3 unavailable
            self.assertEqual(client.trace_provenance("dtg50", "M3", "AGO")["milestone"]["status"], "not_found")
            self.assertEqual(client.trace_provenance("dtg50", "M3", "NER")["milestone"]["status"], "not_found")
            # All 5 Xpert MTB/RIF M6 clean post-2011
            for iso, yr in (("AGO", "2014"), ("BEN", "2012"), ("MLI", "2014"), ("NER", "2013"), ("SLE", "2016")):
                tr = client.trace_provenance("xpert_mtb_rif", "M6", iso)
                self.assertEqual(tr["milestone"]["date"], yr, iso)
                self.assertFalse(any(c["caveat"] == "upper_bound" for c in tr["caveats"]), iso)
            # Curated vaccine M6, WHO TB M6 (incl. NER dlm 2018 yes-without-count), & WMR policy M6
            self.assertEqual(client.trace_provenance("rotavac", "M6", "BEN")["milestone"]["date"], "2019-12-01")
            self.assertEqual(client.trace_provenance("gardasil4", "M6", "SLE")["milestone"]["date"], "2022-10-03")
            ner_dlm = client.trace_provenance("dlm", "M6", "NER")
            self.assertEqual((ner_dlm["milestone"]["date"], ner_dlm["milestone"]["status"], ner_dlm["milestone"]["m6_scope"]), ("2018", "found", "ministry_pilot"))
            self.assertIn("WHO's file gives no number of patients", ner_dlm["milestone"]["notes"])
            self.assertEqual(ner_dlm["caveats"], [])
            for iso in ("AGO", "BEN", "NER", "SLE"):
                as_tr = client.trace_provenance("as_inj", "M6", iso)
                self.assertEqual((as_tr["milestone"]["date"], as_tr["milestone"]["m6_scope"]), ("2013", "policy_adoption"), iso)
                self.assertTrue(any(c["caveat"] == "upper_bound" for c in as_tr["caveats"]), iso)
            mli_as = client.trace_provenance("as_inj", "M6", "MLI")
            self.assertEqual((mli_as["milestone"]["date"], mli_as["milestone"]["m6_scope"]), ("2019", "policy_adoption"))
            self.assertFalse(any(c["caveat"] == "upper_bound" for c in mli_as["caveats"]))
            for iso, phase in (
                ("AGO", "preparatory_transition"), ("BEN", "preparatory_transition"),
                ("MLI", "initial_self_financing"), ("NER", "initial_self_financing"), ("SLE", "initial_self_financing"),
            ):
                ctx = client.get_country_dossier(iso)["investment_context"]
                self.assertEqual(ctx["who_region"], "AFRO", iso)
                self.assertEqual(ctx["gavi_transition_phase"], phase, iso)

    def test_wave4_priority_products_and_bounds(self) -> None:
        with AtlasClient() as client:
            # 1. Six Wave 4 products present with exact M1/M2 dates and honest bounds. Linezolid's clock starts at WHO
            #    prequalification (ratified 2016-07-11), so it carries upper_bound, as injectable artesunate does
            checks = [
                ("lzd", "M1", "2016-07-11", True),
                ("lzd", "M2", "2016-07-11", False),
                ("sof", "M1", "2013-12-06", False),
                ("sof", "M2", "2017-07-20", False),
                ("carbetocin", "M1", "2020-05", True),
                ("carbetocin", "M2", "2022-07-04", False),
                ("cefiderocol", "M1", "2019-11-14", False),
                ("cefiderocol", "M2", "2024-02-22", False),
                ("semaglutide", "M1", "2017-12-05", False),
                ("semaglutide", "M2", "2026-12-14", False),
                ("bioline_hiv_syphilis_duo", "M1", "2015-10-28", True),
                ("bioline_hiv_syphilis_duo", "M2", "2015-10-28", False),
            ]
            for pid, code, expected_d, expect_ub in checks:
                tr = client.trace_provenance(pid, code)
                self.assertEqual(tr["milestone"]["date"], expected_d, f"{pid} {code}")
                self.assertEqual(any(c["caveat"] == "upper_bound" for c in tr["caveats"]), expect_ub, f"{pid} {code}")
            # 2. Clean national-register M3 dates (Brazil ANVISA, South Africa SAHPRA, Botswana BoMRA);
            #    refrigerated/non-heat-stable carbetocin (Duratocin, Pabal) excluded
            for pid, iso, expected_d in (
                ("lzd", "BRA", "2000-06-06"),
                ("lzd", "ZAF", "2002-02-08"),
                ("lzd", "BWA", "2012-09-17"),
                ("sof", "BRA", "2015-03-30"),
                ("sof", "BWA", "2018-05-30"),
                ("sof", "BEN", "2016"),
                ("sof", "MEX", "2015-12-16"),
                ("carbetocin", "BWA", "2026-08-06"),
                ("semaglutide", "BRA", "2018-08-06"),
                ("semaglutide", "ZAF", "2020-07-07"),
                ("semaglutide", "BWA", "2026-11-06"),
                ("semaglutide", "MEX", "2019-07-03"),
                ("bioline_hiv_syphilis_duo", "BRA", "2015-05-25"),
            ):
                tr = client.trace_provenance(pid, "M3", iso)
                self.assertEqual(tr["milestone"]["date"], expected_d, f"{pid}/{iso}")
                self.assertFalse(any(c["caveat"] == "upper_bound" for c in tr["caveats"]), f"{pid}/{iso}")
            for iso in ("BRA", "ETH", "NGA", "ZAF"):
                self.assertEqual(client.trace_provenance("carbetocin", "M3", iso)["milestone"]["status"], "not_found", iso)
            # 3. Active-only national registers and WHO CRP M3 dates always carry upper_bound
            for pid, iso, expected_path in (
                ("carbetocin", "KEN", "national_standard"),
                ("carbetocin", "MLI", "national_standard"),
                ("carbetocin", "SLE", "national_standard"),
                ("lzd", "MEX", "national_standard"),
                ("semaglutide", "KEN", "national_standard"),
                ("lzd", "MOZ", "who_crp"),
                ("sof", "THA", "who_crp"),
            ):
                tr = client.trace_provenance(pid, "M3", iso)
                self.assertEqual(tr["milestone"]["regulatory_pathway"], expected_path, f"{pid}/{iso}")
                self.assertTrue(any(c["caveat"] == "upper_bound" for c in tr["caveats"]), f"{pid}/{iso}")
            # 4. Heat-stable carbetocin pilot M6 tagged ministry_pilot (incl. Sierra Leone)
            for iso in ("BFA", "ETH", "GHA", "SLE", "UGA"):
                tr = client.trace_provenance("carbetocin", "M6", iso)
                self.assertEqual((tr["milestone"]["date"], tr["milestone"]["m6_scope"]), ("2022", "ministry_pilot"), iso)
            # 5. Linezolid M6 from WHO TB BPaLM follows DEC-2026-12-28-08 (yes without count -> ministry_pilot) and carries upper_bound
            lzd_zaf = client.trace_provenance("lzd", "M6", "ZAF")
            self.assertEqual((lzd_zaf["milestone"]["status"], lzd_zaf["milestone"]["m6_scope"]), ("found", "national_programme"))
            self.assertTrue(any(c["caveat"] == "upper_bound" for c in lzd_zaf["caveats"]))
            for iso, yr in (("BFA", "2022"), ("LKA", "2023"), ("ZWE", "2023")):
                lzd_p = client.trace_provenance("lzd", "M6", iso)
                self.assertEqual((lzd_p["milestone"]["date"], lzd_p["milestone"]["m6_scope"]), (yr, "ministry_pilot"), iso)
                self.assertTrue(any(c["caveat"] == "upper_bound" for c in lzd_p["caveats"]), iso)
            # 6. Linezolid in Zambia's BPaLM programme, and sofosbuvir's first use in public programmes (DEC-2027-01-02-01)
            for pid, iso, expected in (
                ("lzd", "ZMB", ("2024", "national_programme")),
                ("sof", "EGY", ("2014-10", "national_programme")),
                ("sof", "BRA", ("2015-10", "national_programme")),
                ("sof", "PAK", ("2016", "national_programme")),
                ("sof", "GHA", ("2023", "national_programme")),
                ("sof", "KHM", ("2016", "ministry_pilot")),
                ("sof", "IDN", ("2017-07", "ministry_pilot")),
                ("sof", "RWA", ("2015-06", "policy_adoption")),
                ("sof", "THA", ("2018", "policy_adoption")),
            ):
                tr = client.trace_provenance(pid, "M6", iso)["milestone"]
                self.assertEqual((tr["date"], tr["m6_scope"]), expected, f"{pid}/{iso}")
            # A registration that only an article gives stays out of the figures, and no register is still waiting to be searched
            pak = client.trace_provenance("sof", "M3", "PAK")
            self.assertEqual((pak["milestone"]["date"], pak["milestone"]["regulatory_pathway"]), ("2014-11", "secondary_unverified"))
            self.assertEqual([c["caveat"] for c in pak["caveats"]], ["exclude"])
            for iso in ("BEN", "CMR", "MAR", "SEN"):
                for pid in ("lzd", "sof", "carbetocin", "cefiderocol", "semaglutide"):
                    self.assertIn("searched by name on 2 January 2027", client.trace_provenance(pid, "M3", iso)["milestone"]["notes"], f"{pid}/{iso}")
            # 7. Linezolid was bought for TB before its clock starts: the true first orders stand, with negative lags
            #    that stay out of the clean medians (DEC-2026-12-31-01)
            for iso, ordered, delivered in (("BGD", "2013-07-22", "2014-07-26"), ("IND", "2014-02-20", "2014-06-06"), ("ZWE", "2015-05-07", "2016-01-18")):
                self.assertEqual(client.trace_provenance("lzd", "M4", iso)["milestone"]["date"], ordered, iso)
                self.assertEqual(client.trace_provenance("lzd", "M5", iso)["milestone"]["date"], delivered, iso)
            with (UNIFIED / "lags.csv").open(encoding="utf-8") as fh:
                from_m1 = [r for r in csv.DictReader(fh) if r["product_id"] == "lzd" and r["from_code"] == "M1" and r["status"] == "computed"]
            self.assertTrue(any("negative" in r["flags"] for r in from_m1))
            self.assertEqual([r["iso3"] for r in from_m1 if not r["bound"]], [])
            with (REPO / "data/medicines/prices/transactions.csv").open(encoding="utf-8") as fh:
                self.assertFalse(any(r["flag"] == "before_first_approval" for r in csv.DictReader(fh) if r["product_id"] == "lzd"))
            # 8. Global Fund PQR prices populated for lzd, sof, and bioline_hiv_syphilis_duo
            self.assertGreater(client.get_price_vs_lag(product_id="lzd")["priced_pairs"], 15)
            self.assertGreaterEqual(client.get_price_vs_lag(product_id="bioline_hiv_syphilis_duo")["priced_pairs"], 11)
            self.assertGreater(client.get_price_vs_lag(product_id="sof")["priced_pairs"], 2)


if __name__ == "__main__":
    unittest.main()
