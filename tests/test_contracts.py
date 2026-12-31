"""Optional JSON Schema parity checks for the compiled HTTP and MCP interfaces."""
import json
import shutil
import subprocess
import unittest

from atlas import DIST, REPO
from atlas.contracts import OUTPUTS
from atlas.mcp_server import AtlasMCPServer

try:
    from jsonschema import Draft202012Validator
except ImportError:
    Draft202012Validator = None


class TestContracts(unittest.TestCase):
    def test_output_contracts(self):
        schemas = json.loads((DIST / "openapi.json").read_bytes())["components"]["schemas"]
        server = AtlasMCPServer()
        tools = server.handle_jsonrpc({"id": 1, "method": "tools/list", "jsonrpc": "2.0"})["result"]["tools"]
        for t in tools:
            if t["name"] in OUTPUTS:
                self.assertEqual(t["outputSchema"], schemas[t["name"]])

    @unittest.skipUnless(Draft202012Validator and shutil.which("node"), "needs jsonschema and Node")
    def test_python_and_netlify_payloads(self):
        version = subprocess.check_output(["node", "-v"], text=True)
        if tuple(map(int, version.lstrip("v").split(".")[:2])) < (22, 18):
            self.skipTest("needs Node 22.18 or later")
        server = AtlasMCPServer()
        cases = [
            ("query_lags", {"segment": "Total", "role": "first_introduction", "modality": "vaccine", "include_rows": False}),
            ("query_lags", {"product_id": "bdq", "iso3": "ETH", "include_bounded": True}),
            ("query_lags", {"segment": "Total", "role": "not_introduced", "include_open": True}),
            ("query_lags", {"product_id": "prevenar13", "iso3": "NAM", "segment": "Total"}),
            ("trace_provenance", {"product_id": "len_inj", "iso3": "NGA", "milestone_code": "M6"}),
            ("trace_provenance", {"product_id": "bdq", "milestone_code": "M1"}),
            ("trace_provenance", {"product_id": "prevenar13", "iso3": "NAM", "milestone_code": "M6"}),
            ("run_sql", {"sql": "SELECT 1 AS n", "limit": 1}),
        ]
        requests = [{"path": "/mcp", "body": {"jsonrpc": "2.0", "method": "tools/list", "id": 1}}]
        for name, args in cases:
            requests.append({"path": "/mcp", "body": {"jsonrpc": "2.0", "method": "tools/call", "id": 2,
                                                      "params": {"name": name, "arguments": args}}})
        requests.extend([{"path": "/v1/lags?segment=Total&role=first_introduction&modality=vaccine&include_rows=false"},
                         {"path": "/v1/provenance/len_inj/M6?iso3=NGA"}])
        proc = subprocess.run(["node", "tests/netlify_client.mjs"], cwd=REPO, capture_output=True,
                              input=json.dumps(requests), text=True, timeout=90, check=True)
        answers = [item["body"] for item in json.loads(proc.stdout)["answers"]]
        tools = {t["name"]: t for t in answers[0]["result"]["tools"]}
        for name, schema in OUTPUTS.items():
            Draft202012Validator.check_schema(schema)
            self.assertEqual(tools[name]["outputSchema"], schema)
        for (name, args), answer in zip(cases, answers[1:]):
            validator = Draft202012Validator(OUTPUTS[name])
            remote = answer["result"]["structuredContent"]
            local = server.dispatch_tool(name, args)
            for payload in (local, remote):
                validator.validate(payload)
            self.assertEqual(remote["citation"]["bundle_sha256"], local["citation"]["bundle_sha256"])
            if name == "query_lags":
                self.assertEqual(remote["summary"], local["summary"])
            if name == "trace_provenance":
                self.assertEqual(remote["milestone"]["date"], local["milestone"]["date"])
                self.assertEqual(remote["caveats"], local["caveats"])
        for name, payload in zip(("query_lags", "trace_provenance"), answers[-2:]):
            Draft202012Validator(OUTPUTS[name]).validate(payload)
