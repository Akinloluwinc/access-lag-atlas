"""Tests for what a reader or an AI agent is handed: a lag never travels without its label.

The local server (Python) and the hosted API (netlify/functions/api.mts) must give the same answers.
"""
import json
import re
import shutil
import subprocess
import threading
import unittest
import urllib.error
import urllib.request

from atlas import DIST, REPO, words
from atlas.mcp_server import MCP_TOOLS, AtlasMCPServer, create_http_server
from atlas.query import MIN_COUNTRY_PAIRS, AtlasClient, UnknownName

VERSION_KEY = "io.modelcontextprotocol/protocolVersion"
MODERN = "2026-07-28"


def node_ok() -> bool:
    node = shutil.which("node")
    if not node:
        return False
    version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout
    return [int(x) for x in re.findall(r"\d+", version)[:2]] >= [22, 18]


def hosted(requests: list[dict]) -> list[dict]:
    proc = subprocess.run(
        [shutil.which("node"), "--no-warnings", str(REPO / "tests" / "netlify_client.mjs")],
        input=json.dumps(requests), capture_output=True, text=True, cwd=REPO, timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.splitlines()[-1])["answers"]


def modern(method: str, params: dict | None = None, version: str = MODERN) -> dict:
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": {**(params or {}), "_meta": {VERSION_KEY: version}}}


def headers_for(msg: dict) -> dict:
    out = {"MCP-Protocol-Version": msg["params"]["_meta"][VERSION_KEY], "Mcp-Method": msg["method"]}
    if msg["method"] == "tools/call":
        out["Mcp-Name"] = msg["params"]["name"]
    return out


def without_citation(answer: dict) -> dict:
    """The citation carries the day it was asked for."""
    return {key: value for key, value in answer.items() if key != "citation"}


class TestOneProductInOneCountry(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = AtlasClient()
        cls.addClassCleanup(cls.client.close)
        cls.bundle = json.loads((DIST / "atlas_bundle.json").read_bytes())

    def test_pair_gives_the_figure_with_its_label_reason_and_rollout_type(self) -> None:
        pair = self.client.get_pair("bedaquiline", "Kenya")
        self.assertEqual(pair["query"], {"tool": "get_pair", "product_id": "bdq", "iso3": "KEN"})
        head = pair["headline"]
        self.assertEqual((head["figure"], head["label"], head["kind"]), ("≤ 60.1 months", "at most", "bounded"))
        self.assertTrue(head["reason"])
        self.assertTrue(head["reading"].startswith("At most 60.1 months. "))
        self.assertEqual(head["rollout_type"], "national programme")
        self.assertTrue(any("Do not quote it without the label" in w for w in pair["warnings"]))
        self.assertEqual([s["milestone_code"] for s in pair["steps"]], ["M1", "M2", "M3", "M4", "M5", "M6"])
        for step in pair["steps"]:
            if step["status"] == "found":
                self.assertTrue(step["evidence"] and step["source_id"], step)
        self.assertEqual(pair["page"], "https://accesslagatlas.org/products/bdq/ken/")
        for lag in pair["lags"]:
            self.assertTrue(lag["label"] and lag["reading"] and lag["from_to"], lag)
        # A biologic's headline runs to registration, and says so.
        bio = self.client.get_pair("trastuzumab", "BRA")
        self.assertEqual(bio["headline"]["segment"], "approval_to_registration")
        self.assertTrue(any("Biologics" in w for w in bio["warnings"]))

    def test_names_resolve_and_a_wrong_name_is_an_error_not_an_empty_answer(self) -> None:
        self.assertEqual(self.client.resolve_product("Bedaquiline"), "bdq")
        self.assertEqual(self.client.resolve_product("beda"), "bdq")
        self.assertEqual(self.client.resolve_country("kenya"), "KEN")
        self.assertEqual(self.client.resolve_country("ken"), "KEN")
        with self.assertRaisesRegex(UnknownName, "fits more than one product: dtg50 .*Pass one of these ids"):
            self.client.resolve_product("dolutegravir")
        with self.assertRaisesRegex(UnknownName, "no product 'aspirin'.*full list is at /v1/products"):
            self.client.get_pair("aspirin", "KEN")
        with self.assertRaisesRegex(UnknownName, r"Did you mean KEN \(Kenya\)\?"):
            self.client.query_lags(iso3="Kenia")
        by_name = self.client.query_lags(product_id="bedaquiline", iso3="kenya", segment="Total")
        self.assertEqual(by_name["summary"], self.client.query_lags(product_id="bdq", iso3="KEN", segment="Total")["summary"])
        self.assertEqual(len(by_name["results"]), 1)

    def test_no_median_across_different_steps_and_bounded_rows_come_labelled(self) -> None:
        mixed = self.client.query_lags(product_id="bdq", iso3="KEN")
        summary = mixed["summary"]
        self.assertIsNone(summary["median_low_months"])
        self.assertIsNone(summary["median_high_months"])
        self.assertEqual(summary["median_basis"], "none: no segment was given")
        self.assertGreater(len(summary["median_by_segment"]), 1)
        self.assertIn("No segment was given", mixed["warnings"][0])
        # Bounded rows are returned by default, and each says what it is.
        kinds = {row["label"] for row in mixed["results"]}
        self.assertIn("at most", kinds)
        for row in mixed["results"]:
            self.assertTrue(row["reading"].endswith("."), row)
            self.assertEqual(row["interval_months"], [row["lag_low_months"], row["lag_high_months"]])

    def test_vaccine_median_counts_first_introductions_unless_a_role_is_given(self) -> None:
        pooled = self.client.query_lags(modality="vaccine", segment="Total", include_rows=False)
        first = self.client.query_lags(modality="vaccine", segment="Total", role="first_introduction", include_rows=False)
        for field in ("median_low_months", "median_high_months"):
            self.assertEqual(pooled["summary"][field], first["summary"][field])
        self.assertEqual(pooled["summary"]["pairs_in_median"], first["summary"]["clean_pairs"])
        self.assertGreater(pooled["summary"]["clean_pairs"], pooled["summary"]["pairs_in_median"])
        self.assertTrue(any("first introductions only" in w for w in pooled["warnings"]))

    def test_country_medians_are_withheld_below_the_floor(self) -> None:
        for iso3 in ("KEN", "NGA", "BRA"):
            one = self.client.query_lags(iso3=iso3, segment="Total", modality="vaccine")
            if one["summary"]["clean_pairs"] < MIN_COUNTRY_PAIRS:
                self.assertIsNone(one["summary"]["median_low_months"], iso3)
                self.assertTrue(one["summary"]["median_withheld"], iso3)
            dossier = self.client.get_country_dossier(iso3)
            summaries = [name for name in dossier if name.endswith("_summary")]
            self.assertEqual(len(summaries), 4)
            for name in summaries:
                if dossier[name]["clean_pairs"] < MIN_COUNTRY_PAIRS:
                    self.assertIsNone(dossier[name]["median_low_months"], (iso3, name))
                    self.assertTrue(dossier[name]["median_withheld"], (iso3, name))
            for product in dossier["products"]:
                self.assertIn("total_lag_label", product)
        groups = self.client.get_bottleneck_breakdown(group_by="country", modality="vaccine")
        for group in groups["breakdown"]:
            self.assertEqual(group["median_withheld"], group["clean_pairs"] < MIN_COUNTRY_PAIRS)
            if group["median_withheld"]:
                self.assertIsNone(group["median_low_months"])
        self.assertTrue(any("do not rank countries" in w for w in groups["warnings"]))

    def test_sql_that_pools_unlike_lags_is_answered_with_a_warning(self) -> None:
        ranked = self.client.run_sql("SELECT iso3, AVG(lag_low_months) AS m FROM lags GROUP BY iso3")
        text = " ".join(ranked["warnings"])
        for token in ("without looking at `bound`", "without choosing a `segment`", "cannot rank countries"):
            self.assertIn(token, text)
        careful = self.client.run_sql(
            "SELECT COUNT(*) AS n FROM lags WHERE status = 'computed' AND bound = '' AND segment = 'Total'")
        self.assertEqual(careful["warnings"], [])
        self.assertEqual(self.client.run_sql("SELECT COUNT(*) AS n FROM products")["warnings"], [])

    def test_mcp_2026_07_28_and_older_clients(self) -> None:
        server = AtlasMCPServer()
        found = server.handle_jsonrpc(modern("server/discover"))["result"]
        self.assertEqual(found["resultType"], "complete")
        self.assertEqual(found["supportedVersions"][0], MODERN)
        self.assertIn("get_pair", found["instructions"])
        self.assertIn("io.modelcontextprotocol/serverInfo", found["_meta"])
        refused = server.handle_jsonrpc(modern("tools/list", version="1900-01-01"))["error"]
        self.assertEqual((refused["code"], refused["data"]["requested"]), (-32022, "1900-01-01"))
        self.assertIn(MODERN, refused["data"]["supported"])
        tools = server.handle_jsonrpc(modern("tools/list"))["result"]
        self.assertEqual(tools["resultType"], "complete")
        for tool in tools["tools"]:
            self.assertTrue(tool["title"], tool["name"])
            self.assertGreater(len(tool["description"]), 80, tool["name"])
        for name in ("get_pair", "query_lags", "get_product_dossier", "get_country_dossier", "run_sql"):
            described = next(t for t in tools["tools"] if t["name"] == name)["description"]
            for rule in ("step", "label", "rollout type"):
                self.assertIn(rule, described, name)
        # A client of an older protocol still gets its handshake, and no resultType.
        old = server.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                     "params": {"protocolVersion": "2024-11-05", "capabilities": {}}})["result"]
        self.assertEqual(old["protocolVersion"], "2024-11-05")
        self.assertNotIn("resultType", server.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"])

    def test_local_server_and_hosted_api_give_the_same_answers(self) -> None:
        if not node_ok():
            self.skipTest("comparing with the hosted API needs Node 22.18 or later")
        pair_call = modern("tools/call", {"name": "get_pair", "arguments": {"product": "bedaquiline", "country": "Kenya"}})
        rest = ["/v1/pairs/bdq/KEN", "/v1/pairs/lenacapavir/Nigeria", "/v1/pairs/trastuzumab/bra", "/v1/pairs/rotarix/uga",
                "/v1/pairs/r21/gha", "/v1/pairs/xpert_mtb_ultra/ZAF", "/v1/pairs/menafrivac/ken",
                "/v1/lags?product_id=bedaquiline&iso3=kenya&include_rows=false",
                "/v1/lags?modality=vaccine&segment=Total&include_rows=false",
                "/v1/lags?iso3=KEN&segment=Total&modality=vaccine&include_rows=false",
                "/v1/pairs/aspirin/KEN", "/v1/pairs/dolutegravir/KEN", "/v1/pairs/bdq/Kenia", "/v1/lags?iso3=Kenia"]
        rpc = {
            "discover": (modern("server/discover"), None),
            "list": (modern("tools/list"), None),
            "bad version": (modern("tools/list", version="1900-01-01"), None),
            "no headers": (pair_call, {}),
            "wrong name": (pair_call, {**headers_for(pair_call), "Mcp-Name": "run_sql"}),
            "encoded name": (pair_call, {**headers_for(pair_call), "Mcp-Name": "=?base64?Z2V0X3BhaXI=?="}),
            "unknown method": (modern("nope/nope"), None),
            "old handshake": ({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}, {}),
            "old unknown method": ({"jsonrpc": "2.0", "id": 1, "method": "nope/nope"}, {}),
        }
        requests = [{"path": path} for path in rest]
        requests += [{"path": "/mcp", "body": msg, "headers": headers_for(msg) if hdr is None else hdr} for msg, hdr in rpc.values()]
        requests.append({"path": "/mcp", "body": pair_call, "headers": headers_for(pair_call)})
        requests.append({"path": "/mcp", "headers": {}, "body": {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "run_sql", "arguments": {"sql": "SELECT iso3, AVG(lag_low_months) AS m FROM lags GROUP BY iso3", "limit": 3}}}})
        live = hosted(requests)

        server = create_http_server("127.0.0.1", 0)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        origin = f"http://127.0.0.1:{server.server_address[1]}"

        def local(request: dict) -> tuple[int, dict]:
            body = request.get("body")
            req = urllib.request.Request(
                origin + request["path"], data=None if body is None else json.dumps(body).encode(),
                headers={"Content-Type": "application/json", **request.get("headers", {})})
            try:
                with urllib.request.urlopen(req) as response:
                    return response.status, json.loads(response.read())
            except urllib.error.HTTPError as error:
                return error.code, json.loads(error.read())

        expected_status = dict(zip(rpc, (200, 200, 400, 400, 400, 200, 404, 200, 200)))
        for request, answer, name in zip(requests, live, rest + list(rpc) + ["pair call", "sql call"]):
            status, body = local(request)
            self.assertEqual(answer["status"], status, name)
            if name in expected_status:
                self.assertEqual(status, expected_status[name], name)
            if name in expected_status and name != "encoded name":
                self.assertEqual(answer["body"], body, name)
            elif name in ("pair call", "sql call", "encoded name"):
                mine, theirs = body["result"]["structuredContent"], answer["body"]["result"]["structuredContent"]
                self.assertEqual(without_citation(theirs), without_citation(mine), name)
                self.assertEqual(json.loads(answer["body"]["result"]["content"][0]["text"])["warnings"], mine["warnings"])
            elif status == 404:
                self.assertEqual(answer["body"]["error"], body["error"], name)
            elif name.startswith("/v1/pairs/"):
                self.assertEqual(without_citation(answer["body"]), without_citation(body), name)
            else:
                for field in ("median_low_months", "median_high_months", "clean_pairs", "median_basis",
                              "pairs_in_median", "median_withheld", "median_by_segment"):
                    self.assertEqual(answer["body"]["summary"].get(field), body["summary"].get(field), (name, field))
                self.assertEqual(len(answer["body"]["warnings"]), len(body["warnings"]), name)
        self.assertEqual(live[rest.index("/v1/pairs/aspirin/KEN")]["status"], 404)
        self.assertEqual(live[rest.index("/v1/lags?iso3=Kenia")]["status"], 404)


class TestWordsAndPages(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bundle = json.loads((DIST / "atlas_bundle.json").read_bytes())

    def test_website_and_python_use_the_same_words(self) -> None:
        if not node_ok():
            self.skipTest("reading the website's vocabulary needs Node 22.18 or later")
        lags = self.bundle["tables"]["lags"]
        proc = subprocess.run(
            [shutil.which("node"), "--no-warnings", "--input-type=module", "-e", """
                import { readFileSync } from "node:fs";
                import * as e from "./web/js/epistemic.js";
                const lags = JSON.parse(readFileSync("dist/atlas_bundle.json")).tables.lags;
                console.log(JSON.stringify({
                  steps: e.STEP_WORDS, scopes: e.SCOPE_WORDS, status: e.STATUS_WORDS, bounds: e.BOUND_WORDS,
                  bounds_explained: e.BOUND_EXPLAINED, caveats: e.CAVEAT_WORDS,
                  rows: lags.map((r) => { const w = e.lagWords(r); return [w.label, w.kind]; }),
                }));
            """],
            capture_output=True, text=True, cwd=REPO, timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        site = json.loads(proc.stdout)
        tables = {"steps": words.STEP_WORDS, "scopes": words.SCOPE_WORDS, "status": words.STATUS_WORDS,
                  "bounds": words.BOUND_WORDS, "bounds_explained": words.BOUND_EXPLAINED, "caveats": words.CAVEAT_WORDS}
        for name, table in tables.items():
            self.assertEqual(site[name], table, name)
            self.assertEqual(self.bundle["words"][name], table, name)
        for row, (label, kind) in zip(lags, site["rows"]):
            mine = words.lag_words(row)
            self.assertEqual((label, kind), (mine["label"], mine["kind"]), (row["product_id"], row["iso3"], row["segment"]))

    def test_a_page_for_every_pair_with_the_lag_and_its_label_in_the_page_source(self) -> None:
        t = self.bundle["tables"]
        dated = {(m["product_id"], m["iso3"]) for m in t["milestones"]
                 if m["iso3"] and m["status"] == "found" and m["milestone_code"] in ("M3", "M4", "M5", "M6")}
        pages = {(p.parent.parent.name, p.parent.name.upper()) for p in (DIST / "products").glob("*/*/index.html")}
        self.assertEqual(pages, dated)
        self.assertGreater(len(pages), 700)
        sitemap = (DIST / "sitemap.xml").read_text(encoding="utf-8")
        for path in ("/products/bdq/ken/", "/guide/", "/about/", "/data/", "/methodology/"):
            self.assertIn(f"https://accesslagatlas.org{path}</loc>", sitemap)
        pair = (DIST / "products/bdq/ken/index.html").read_text(encoding="utf-8")
        for token in ("Bedaquiline in Kenya", "60.1 months", "at most", "national programme", "/v1/pairs/bdq/KEN"):
            self.assertIn(token, pair)
        # The page an agent reads for a country has each lag in months beside its label, and no country median.
        with AtlasClient() as client:
            kenya = (DIST / "countries/ken/index.html").read_text(encoding="utf-8")
            text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", kenya))
            self.assertNotRegex(text.lower(), r"\bmedian\b[^.]{0,40}\d")
            for row in client.query_lags(iso3="KEN", segment="Total", modality="medicine")["results"]:
                if row["status"] == "computed" and row["bound"] in ("upper_bound", "lower_bound"):
                    figure = words.lag_words(row)["figure"]
                    self.assertIn(figure, text, row["product_id"])
        home = (DIST / "index.html").read_text(encoding="utf-8")
        data = next(json.loads(x) for x in re.findall(r'<script type="application/ld\+json">(.*?)</script>', home, flags=re.S))
        self.assertEqual(data["license"], "https://creativecommons.org/licenses/by/4.0/")
        self.assertEqual(data["creator"][0]["sameAs"], "https://orcid.org/0000-0002-8825-2629")
        self.assertIn("https://doi.org/10.5281/zenodo.25713537", data["identifier"])
        self.assertTrue(data["distribution"])
        self.assertIn('property="og:image" content="https://accesslagatlas.org/share.png"', home)
        self.assertTrue((DIST / "share.png").is_file())

    def test_the_site_claims_only_what_can_be_checked(self) -> None:
        banned = re.compile(
            r"provenance-verified|ai-native|anti-hallucination|click-to-verify|byte provenance|investor|"
            r"fastest|epistemic constitution|each tied to", re.I)
        files = [DIST / name for name in ("llms.txt", "openapi.json", "croissant.json", "datapackage.json", "404.html")]
        files += sorted(DIST.glob("js/*.js")) + [DIST / "index.html", DIST / "spa.html"]
        files += [DIST / page / "index.html" for page in ("guide", "about", "data", "methodology", "products/bdq/ken", "countries/ken")]
        for path in files:
            found = banned.findall(path.read_text(encoding="utf-8"))
            self.assertEqual(found, [], path.name)
        about = (DIST / "about/index.html").read_text(encoding="utf-8")
        self.assertIn("hello@accesslagatlas.org", about)
        self.assertIn("Nobody outside the project has reviewed the figures yet.", about)
        llms = (DIST / "llms.txt").read_text(encoding="utf-8")
        self.assertIn("no outside review yet", llms)
        self.assertIn("get_pair", llms)
        self.assertEqual(len(MCP_TOOLS), 10)
        if self.bundle["release_match"] == "preview":
            self.assertIn("PREVIEW", llms)
            self.assertIn("Preview build", (DIST / "index.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
