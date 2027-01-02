"""Anti-hallucination MCP Server (Stdio + Streamable HTTP) and Read-Only REST API.

100% pure Python 3.9+ stdlib over dist/atlas.sqlite.
Exposes:
  - Stdio MCP server:  `python3 -m atlas mcp`  (or `lag-atlas-mcp`)
  - HTTP REST + MCP:   `python3 -m atlas serve --host 127.0.0.1 --port 8787`
    * POST /mcp                  Streamable HTTP MCP (JSON-RPC 2.0)
    * GET  /health               Health & version probe
    * GET  /llms.txt             AI-agent discovery map
    * GET  /llms-full.txt        Complete machine reference manual
    * GET  /openapi.json         OpenAPI 3.1.0 specification
    * GET  /v1/methodology       Epistemic rules & ratified ADRs
    * GET  /v1/lags              Filtered lag intervals & clean/bounded summary
    * GET  /v1/bottlenecks       Bottleneck attribution (segment/product/country/cohort/m6_scope/regulatory_pathway)
    * GET  /v1/products          Product catalog
    * GET  /v1/products/{id}     Single product dossier
    * GET  /v1/countries         Country catalog + World Bank/Gavi context
    * GET  /v1/countries/{iso3}  Single country dossier
    * GET  /v1/prices            Price trajectories joined with access lags
    * GET  /v1/findings          Pre-computed headline findings table
    * GET  /v1/provenance/{product_id}/{milestone_code}?iso3=...  SHA-256 byte provenance
    * GET  /v1/citation          Build-aware citations
"""
from __future__ import annotations

import http.server
import json
import re
import mimetypes
import pathlib
import sys
import urllib.parse
from typing import Any

from atlas import (
    CANONICAL_URL,
    DATA_LICENSE,
    DATASET_VERSION,
    DIST,
    REPO,
    REPO_URL,
    __version__,
)
from atlas.cache import resolve_db_path, resolve_dist_dir, sync_cache
from atlas.query import AtlasClient
from atlas.contracts import OUTPUTS

PROTOCOL_VERSION = "2025-03-26"

READ_ONLY_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_methodology",
        "description": (
            "Return Access Lag Atlas epistemic definitions (M1-M6, m6_scope, regulatory_pathway, "
            "formal bound algebra, price rules) and all ratified ADRs from DECISIONS.jsonl."
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {
                    "type": "string",
                    "description": "Optional keyword filter across DECISIONS.jsonl (e.g. 'price', 'm6_scope', 'crp', 'r21').",
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "query_lags",
        "description": (
            "Query interval access lags [lag_low_months, lag_high_months] across vaccines, medicines, diagnostics, and biologics. "
            "Clean summary medians ALWAYS exclude bounded/excluded lags and report bounded/open counts and warnings separately."
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "properties": {
                "product_id": {"type": "string", "description": "Canonical product_id (e.g. 'r21', 'bdq', 'len_inj', 'xpert_mtb_rif', 'trastuzumab')."},
                "iso3": {"type": "string", "description": "ISO3 country code across 42 tracked countries (e.g. 'KEN', 'NGA', 'ZAF', 'IND', 'BRA', 'MEX', 'COL', 'THA', 'NPL', 'KHM', 'LKA', 'AGO', 'BEN', 'MLI', 'NER', 'SLE')."},
                "modality": {"type": "string", "enum": ["vaccine", "medicine", "diagnostic", "biologic"]},
                "segment": {
                    "type": "string",
                    "description": "Lag segment: Total, A, B, C, D, E, PQ_to_rollout, PQ_to_first_doses, reg_to_rollout, to_first_doses, approval_to_registration, approval_to_delivery, registration_to_delivery.",
                },
                "role": {
                    "type": "string",
                    "enum": [
                        "first_introduction",
                        "switch",
                        "addition",
                        "not_introduced",
                        "not_needed",
                        "other_brand",
                        "brand_unknown",
                        "medicine_country",
                        "diagnostic_country",
                        "biologic_country",
                    ],
                },
                "m6_scope": {"type": "string", "enum": ["national_programme", "ministry_pilot", "policy_adoption", "clinic_network_sample"]},
                "therapeutic_area": {"type": "string", "description": "e.g. Malaria, HIV, TB, HPV, Pneumococcal, Rotavirus, Typhoid, Oncology, Diabetes."},
                "gavi_transition_phase": {
                    "type": "string",
                    "enum": ["initial_self_financing", "preparatory_transition", "accelerated_transition", "not_eligible"],
                },
                "include_bounded": {"type": "boolean", "default": False, "description": "Include bounded/excluded rows in results list (never pooled into clean median)."},
                "include_open": {"type": "boolean", "default": False, "description": "Include right-censored open lags in results list."},
                "include_rows": {"type": "boolean", "default": True, "description": "Set false to return only summary statistics and warnings."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 100},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_bottleneck_breakdown",
        "description": (
            "Decompose access lags to identify bottlenecks by segment, product, country, M1 approval cohort, "
            "m6_scope, or regulatory_pathway (national_standard vs who_crp), including share of Total lag after WHO PQ. "
            "Medicine medians by segment, country or cohort count national programmes only unless m6_scope or product_id is given."
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "properties": {
                "modality": {"type": "string", "enum": ["vaccine", "medicine", "diagnostic", "biologic"]},
                "group_by": {
                    "type": "string",
                    "enum": ["segment", "product", "country", "cohort", "m6_scope", "regulatory_pathway"],
                    "default": "segment",
                },
                "product_id": {"type": "string"},
                "iso3": {"type": "string"},
                "role": {"type": "string"},
                "m6_scope": {"type": "string", "enum": ["national_programme", "ministry_pilot", "policy_adoption", "clinic_network_sample"]},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_product_dossier",
        "description": (
            "Return the complete dossier for one product: global M1/M2 provenance, clean Total lag summary, "
            "per-country M3-M6 timelines, caveats, and UNICEF/Global Fund pricing trajectory."
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "required": ["product_id"],
            "properties": {
                "product_id": {"type": "string", "description": "Canonical product_id (e.g. 'r21', 'bdq', 'len_inj', 'xpert_mtb_rif', 'trastuzumab')."}
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_country_dossier",
        "description": (
            "Return the complete dossier for one tracked country (42 countries across Africa, Asia, Latin America, and MENA): "
            "national regulator register forensics, World Bank/Gavi investment context, 4-modality summaries, and the timelines of all tracked products."
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "required": ["iso3"],
            "properties": {
                "iso3": {"type": "string", "description": "ISO3 country code across 42 tracked countries (e.g. KEN, NGA, ZAF, IND, IDN, BRA, PER, COL, MEX, ARG, EGY, MAR, THA, NPL, KHM, LKA, AGO, BEN, MLI, NER, SLE)."}
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_price_vs_lag",
        "description": (
            "Retrieve nominal annual unit prices (Global Fund PQR USD for medicines & diagnostics; UNICEF Gavi FCA USD/EUR for vaccines) "
            "paired with product-country access lags and cost-per-person metrics."
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "properties": {
                "product_id": {"type": "string"},
                "iso3": {"type": "string"},
                "modality": {"type": "string", "enum": ["vaccine", "medicine", "diagnostic", "biologic"]},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "trace_provenance",
        "description": (
            "Trace any milestone (product_id, milestone_code, iso3) directly to its verbatim evidence quote, "
            "primary source URL, archived file path, SHA-256 byte digest, and formal caveats."
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "required": ["product_id", "milestone_code"],
            "properties": {
                "product_id": {"type": "string"},
                "milestone_code": {"type": "string", "enum": ["M1", "M2", "M3", "M4", "M5", "M6"]},
                "iso3": {"type": "string", "default": "", "description": "Country ISO3 code (required for M3-M6; omit or empty for global M1/M2)."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "format_citation",
        "description": "Generate build-aware inline, APA, Lancet/Nature, BibTeX, or investment-memo footnote citations.",
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "properties": {
                "style": {
                    "type": "string",
                    "enum": ["all", "inline", "apa", "lancet_nature", "investment_memo_footnote", "bibtex"],
                    "default": "all",
                },
                "context": {"type": "string", "description": "Optional query/figure context to include in the citation."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "run_sql",
        "description": (
            "Execute a read-only SELECT/WITH SQL query against the compiled SQLite database "
            "(12 tables + 6 epistemic views: v_clean_lags, v_bounded_or_excluded_lags, v_open_lags, "
            "v_milestone_provenance, v_price_vs_lag, v_regulatory_pathways). "
            "A query may run for 5 seconds and return 500 rows. MEDIAN(x) and ROUND_EVEN(x, digits) are available."
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "required": ["sql"],
            "properties": {
                "sql": {"type": "string", "description": "Read-only SELECT or WITH SQL statement."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 200},
            },
            "additionalProperties": False,
        },
    },
]


for tool in MCP_TOOLS:
    if tool["name"] in OUTPUTS:
        tool["outputSchema"] = OUTPUTS[tool["name"]]


class AtlasMCPServer:
    """Protocol-compliant JSON-RPC 2.0 MCP handler over AtlasClient."""

    def __init__(self, db_path: pathlib.Path | str | None = None, dist_dir: pathlib.Path | None = None) -> None:
        resolved_db = resolve_db_path(db_path if db_path is not None else (dist_dir / "atlas.sqlite" if dist_dir is not None else None))
        self.client = AtlasClient(resolved_db)
        self.dist_dir = resolve_dist_dir(dist_dir or (resolved_db.parent if (resolved_db.parent / "release_manifest.json").is_file() else None))

    def list_resources(self) -> list[dict[str, Any]]:
        return [
            {
                "uri": "atlas://methodology",
                "name": "METHODOLOGY.md",
                "description": "Epistemic constitution, M1-M6 definitions, register forensics, and bound rules.",
                "mimeType": "text/markdown",
            },
            {
                "uri": "atlas://decisions",
                "name": "DECISIONS.jsonl",
                "description": "Append-only Architecture and Methodological Decision Records (ADRs).",
                "mimeType": "application/x-ndjson",
            },
            {
                "uri": "atlas://manifest",
                "name": "release_manifest.json",
                "description": "SHA-256 inventory of all compiled distribution artifacts.",
                "mimeType": "application/json",
            },
            {
                "uri": "atlas://llms.txt",
                "name": "llms.txt",
                "description": "Concise AI-agent discovery file and anti-hallucination rules.",
                "mimeType": "text/plain",
            },
            {
                "uri": "atlas://llms-full.txt",
                "name": "llms-full.txt",
                "description": "Complete machine-readable Atlas manual with schemas, ADRs, and benchmarks.",
                "mimeType": "text/plain",
            },
            {
                "uri": "atlas://openapi.json",
                "name": "openapi.json",
                "description": "OpenAPI 3.1.0 specification for REST and MCP endpoints.",
                "mimeType": "application/json",
            },
        ]

    def read_resource(self, uri: str) -> dict[str, Any]:
        meth_path = REPO / "METHODOLOGY.md"
        if not meth_path.is_file() and (self.dist_dir / "METHODOLOGY.md").is_file():
            meth_path = self.dist_dir / "METHODOLOGY.md"
        decisions_path = REPO / "DECISIONS.jsonl"
        mapping: dict[str, tuple[pathlib.Path, str]] = {
            "atlas://methodology": (meth_path, "text/markdown"),
            "atlas://decisions": (decisions_path, "application/x-ndjson"),
            "atlas://manifest": (self.dist_dir / "release_manifest.json", "application/json"),
            "atlas://llms.txt": (self.dist_dir / "llms.txt", "text/plain"),
            "atlas://llms-full.txt": (self.dist_dir / "llms-full.txt", "text/plain"),
            "atlas://openapi.json": (self.dist_dir / "openapi.json", "application/json"),
        }
        if uri not in mapping:
            raise KeyError(f"Unknown resource URI: {uri!r}")
        path, mime = mapping[uri]
        if uri == "atlas://decisions" and not path.exists():
            rows = self.client.run_sql("SELECT * FROM decisions ORDER BY date, decision_id", limit=500)["results"]
            text = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
            return {"contents": [{"uri": uri, "mimeType": mime, "text": text}]}
        if not path.exists():
            raise FileNotFoundError(f"Resource file not built yet: {path}. Run `python3 -m atlas compile` or `lag-atlas cache`.")
        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": mime,
                    "text": path.read_text(encoding="utf-8"),
                }
            ]
        }

    def dispatch_tool(self, name: str, args: dict[str, Any] | None) -> dict[str, Any]:
        a = dict(args or {})
        if name == "get_methodology":
            return self.client.get_methodology(topic=a.get("topic"))
        if name == "query_lags":
            return self.client.query_lags(
                product_id=a.get("product_id"),
                iso3=a.get("iso3"),
                modality=a.get("modality"),
                segment=a.get("segment"),
                role=a.get("role"),
                m6_scope=a.get("m6_scope"),
                therapeutic_area=a.get("therapeutic_area"),
                gavi_transition_phase=a.get("gavi_transition_phase"),
                include_bounded=bool(a.get("include_bounded", False)),
                include_open=bool(a.get("include_open", False)),
                include_rows=bool(a.get("include_rows", True)),
                limit=max(1, min(int(a.get("limit", 100)), 500)),
            )
        if name == "get_bottleneck_breakdown":
            return self.client.get_bottleneck_breakdown(
                modality=a.get("modality"),
                group_by=str(a.get("group_by", "segment")),
                product_id=a.get("product_id"),
                iso3=a.get("iso3"),
                role=a.get("role"),
                m6_scope=a.get("m6_scope"),
            )
        if name == "get_product_dossier":
            if not a.get("product_id"):
                raise ValueError("Missing required parameter: product_id")
            return self.client.get_product_dossier(str(a["product_id"]))
        if name == "get_country_dossier":
            if not a.get("iso3"):
                raise ValueError("Missing required parameter: iso3")
            return self.client.get_country_dossier(str(a["iso3"]))
        if name == "get_price_vs_lag":
            return self.client.get_price_vs_lag(
                product_id=a.get("product_id"),
                iso3=a.get("iso3"),
                modality=a.get("modality"),
            )
        if name == "trace_provenance":
            if not a.get("product_id") or not a.get("milestone_code"):
                raise ValueError("Missing required parameters: product_id and milestone_code")
            return self.client.trace_provenance(
                product_id=str(a["product_id"]),
                milestone_code=str(a["milestone_code"]),
                iso3=str(a.get("iso3", "")),
            )
        if name == "format_citation":
            return self.client.format_citation(
                style=str(a.get("style", "all")),
                context=a.get("context"),
            )
        if name == "run_sql":
            if not a.get("sql"):
                raise ValueError("Missing required parameter: sql")
            return self.client.run_sql(
                sql=str(a["sql"]),
                limit=max(1, min(int(a.get("limit", 200)), 500)),
            )
        raise KeyError(f"Unknown MCP tool: {name!r}")

    def handle_jsonrpc(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
            return {
                "jsonrpc": "2.0",
                "id": msg.get("id") if isinstance(msg, dict) else None,
                "error": {"code": -32600, "message": "Invalid JSON-RPC 2.0 request"},
            }
        req_id = msg.get("id")
        method = str(msg["method"])
        params = msg.get("params") or {}

        # Notifications carry no id and expect no JSON-RPC response body
        if req_id is None and method.startswith("notifications/"):
            return None

        try:
            if method == "initialize":
                client_proto = params.get("protocolVersion") if isinstance(params, dict) else None
                proto = client_proto if client_proto in ("2025-03-26", "2024-11-05") else PROTOCOL_VERSION
                result: Any = {
                    "protocolVersion": proto,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                    },
                    "serverInfo": {
                        "name": "access-lag-atlas-mcp",
                        "version": __version__,
                    },
                    "instructions": (
                        "Access Lag Atlas epistemic MCP server. Never average or pool bounded/excluded "
                        "lags into clean medians; always report [low, high] month intervals, m6_scope, "
                        "and SHA-256 provenance from trace_provenance."
                    ),
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": MCP_TOOLS}
            elif method == "tools/call":
                tool_name = params.get("name")
                tool_args = params.get("arguments") or {}
                try:
                    payload = self.dispatch_tool(str(tool_name), tool_args)
                    result = {
                        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                        "structuredContent": payload,
                        "isError": False,
                    }
                except (KeyError, ValueError) as exc:
                    result = {
                        "content": [{"type": "text", "text": json.dumps({"error": str(exc)})}],
                        "isError": True,
                    }
            elif method == "resources/list":
                result = {"resources": self.list_resources()}
            elif method == "resources/read":
                uri = params.get("uri")
                if not uri:
                    return {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32602, "message": "Missing required param: uri"},
                    }
                result = self.read_resource(str(uri))
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except KeyError as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": str(exc)},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32603, "message": f"Internal error: {exc}"},
            }


def run_stdio(db_path: pathlib.Path | str | None = None) -> int:
    server = AtlasMCPServer(db_path=db_path)
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            sys.stdout.write(json.dumps(err) + "\n")
            sys.stdout.flush()
            continue

        if isinstance(msg, list):
            responses = [r for item in msg if (r := server.handle_jsonrpc(item)) is not None]
            if responses:
                sys.stdout.write(json.dumps(responses, ensure_ascii=False) + "\n")
                sys.stdout.flush()
        else:
            resp = server.handle_jsonrpc(msg)
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
    return 0


def run_stdio_cli(argv: list[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(prog="lag-atlas-mcp", description="Access Lag Atlas anti-hallucination stdio MCP server")
    parser.add_argument("--db", type=pathlib.Path, default=None, help="Optional path to compiled atlas.sqlite")
    parser.add_argument("--refresh-cache", action="store_true", help="Re-download and SHA-256-verify atlas.sqlite from accesslagatlas.org")
    args = parser.parse_args(argv)
    if args.refresh_cache:
        sync_cache(force=True)
    raise SystemExit(run_stdio(db_path=args.db))


def _parse_bool(val: str | None, default: bool = False) -> bool:
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "y")


def create_http_server(
    host: str = "127.0.0.1",
    port: int = 8787,
    db_path: pathlib.Path | str | None = None,
    dist_dir: pathlib.Path | None = None,
) -> http.server.ThreadingHTTPServer:
    mcp_srv = AtlasMCPServer(db_path=db_path, dist_dir=dist_dir)
    client = mcp_srv.client
    out_dist = mcp_srv.dist_dir

    class AtlasHTTPHandler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            # Structured JSON log on stderr (never pollutes stdout)
            entry = {"event": "http_request", "client": self.address_string(), "detail": fmt % args}
            sys.stderr.write(json.dumps(entry) + "\n")

        def _send_bytes(self, status: int, content_type: str, body: bytes, cache_max_age: int = 0) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Accept, Mcp-Session-Id")
            self.send_header("X-Atlas-Dataset-Version", DATASET_VERSION)
            if cache_max_age > 0:
                self.send_header("Cache-Control", f"public, max-age={cache_max_age}")
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _send_json(self, status: int, payload: Any, cache_max_age: int = 0) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status, "application/json; charset=utf-8", raw, cache_max_age=cache_max_age)

        def do_OPTIONS(self) -> None:
            self._send_bytes(204, "text/plain", b"")

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/mcp":
                self._send_json(404, {"error": f"Unknown POST path: {parsed.path}", "status": 404})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 2_000_000:
                    self._send_json(400, {"error": "Invalid or oversized request body", "status": 400})
                    return
                raw = self.rfile.read(length)
                msg = json.loads(raw.decode("utf-8"))
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(
                    400,
                    {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}},
                )
                return

            if isinstance(msg, list):
                resps = [r for item in msg if (r := mcp_srv.handle_jsonrpc(item)) is not None]
                if not resps:
                    self._send_bytes(202, "application/json; charset=utf-8", b"")
                else:
                    self._send_json(200, resps)
                return

            resp = mcp_srv.handle_jsonrpc(msg)
            if resp is None:
                self._send_bytes(202, "application/json; charset=utf-8", b"")
            else:
                self._send_json(200, resp)

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            qs = {k: v[-1] for k, v in urllib.parse.parse_qs(parsed.query).items()}
            accept = self.headers.get("Accept", "")

            spa_routes = ("/waterfall", "/cohorts", "/prices", "/products", "/countries", "/sql", "/methodology")
            static_prefixes = (
                "/styles.css",
                "/robots.txt",
                "/sitemap.xml",
                "/js/",
                "/atlas_bundle.json",
                "/datapackage.json",
                "/croissant.json",
                "/release_manifest.json",
                "/atlas.sqlite",
                "/atlas.duckdb",
                "/parquet/",
                "/csv/",
                "/jsonl/",
            )

            try:
                # Resolve only public page routes. Never fall back to the home page for a bad slug.
                if path.startswith(("/products/", "/countries/", "/evidence/")) or path in ("/products", "/countries"):
                    if re.fullmatch(r"/(?:products|countries)(?:/[A-Za-z0-9_-]+)?|/evidence/[A-Za-z0-9_-]+/[A-Za-z]{3}/[Mm][1-6]", path):
                        page = (out_dist / path[1:].lower() / "index.html").resolve()
                        if out_dist.resolve() in page.parents and page.is_file():
                            self._send_bytes(200, "text/html; charset=utf-8", page.read_bytes(), cache_max_age=60)
                            return
                    self._send_json(404, {"error": "Unknown Atlas page"})
                    return
                if (path == "/" and "text/html" in accept) or path in spa_routes:
                    idx = out_dist / ("index.html" if path == "/" else "spa.html")
                    if idx.is_file():
                        self._send_bytes(200, "text/html; charset=utf-8", idx.read_bytes(), cache_max_age=60)
                        return

                # 2. Static web assets & compiled distribution files from dist/
                if any(path == p or path.startswith(p) for p in static_prefixes):
                    candidate = (out_dist / path.lstrip("/")).resolve()
                    dist_root = out_dist.resolve()
                    if dist_root in candidate.parents and candidate.is_file():
                        ctype, _ = mimetypes.guess_type(str(candidate))
                        if candidate.suffix == ".js":
                            ctype = "application/javascript; charset=utf-8"
                        elif candidate.suffix == ".css":
                            ctype = "text/css; charset=utf-8"
                        elif candidate.suffix == ".json":
                            ctype = "application/json; charset=utf-8"
                        elif candidate.suffix == ".jsonl":
                            ctype = "application/x-ndjson; charset=utf-8"
                        elif candidate.suffix == ".csv":
                            ctype = "text/csv; charset=utf-8"
                        elif candidate.suffix == ".parquet":
                            # Fixed here because the platform MIME table differs between machines
                            ctype = "application/octet-stream"
                        elif not ctype:
                            ctype = "application/octet-stream"
                        self._send_bytes(200, ctype, candidate.read_bytes(), cache_max_age=300)
                        return

                if path in ("/", "/api"):
                    self._send_json(
                        200,
                        {
                            "name": "Access Lag Atlas API",
                            "dataset_version": DATASET_VERSION,
                            "engine_version": __version__,
                            "license": DATA_LICENSE,
                            "canonical_url": CANONICAL_URL,
                            "repository": REPO_URL,
                            "endpoints": {
                                "web_atlas": "/",
                                "health": "/health",
                                "llms_txt": "/llms.txt",
                                "llms_full_txt": "/llms-full.txt",
                                "openapi": "/openapi.json",
                                "mcp": "/mcp",
                                "methodology": "/v1/methodology",
                                "lags": "/v1/lags",
                                "bottlenecks": "/v1/bottlenecks",
                                "products": "/v1/products",
                                "countries": "/v1/countries",
                                "prices": "/v1/prices",
                                "findings": "/v1/findings",
                                "provenance": "/v1/provenance/{product_id}/{milestone_code}",
                                "citation": "/v1/citation",
                            },
                        },
                        cache_max_age=300,
                    )
                    return

                if path == "/health":
                    self._send_json(
                        200,
                        {
                            "status": "ok",
                            "dataset_version": DATASET_VERSION,
                            "engine_version": __version__,
                            "database": str(client.db_path.name),
                        },
                    )
                    return

                if path in ("/llms.txt", "/llms-full.txt"):
                    fpath = out_dist / path.lstrip("/")
                    if not fpath.exists():
                        self._send_json(404, {"error": f"{fpath.name} not compiled yet. Run `python3 -m atlas compile`.", "status": 404})
                        return
                    self._send_bytes(200, "text/plain; charset=utf-8", fpath.read_bytes(), cache_max_age=300)
                    return

                if path == "/openapi.json":
                    fpath = out_dist / "openapi.json"
                    if not fpath.exists():
                        self._send_json(404, {"error": "openapi.json not compiled yet. Run `python3 -m atlas compile`.", "status": 404})
                        return
                    self._send_bytes(200, "application/json; charset=utf-8", fpath.read_bytes(), cache_max_age=300)
                    return

                if path == "/v1/methodology":
                    self._send_json(200, client.get_methodology(topic=qs.get("topic")), cache_max_age=300)
                    return

                if path == "/v1/lags":
                    limit = max(1, min(int(qs.get("limit", "100")), 500))
                    payload = client.query_lags(
                        product_id=qs.get("product_id"),
                        iso3=qs.get("iso3"),
                        modality=qs.get("modality"),
                        segment=qs.get("segment"),
                        role=qs.get("role"),
                        m6_scope=qs.get("m6_scope"),
                        therapeutic_area=qs.get("therapeutic_area"),
                        gavi_transition_phase=qs.get("gavi_transition_phase"),
                        include_bounded=_parse_bool(qs.get("include_bounded"), False),
                        include_open=_parse_bool(qs.get("include_open"), False),
                        include_rows=_parse_bool(qs.get("include_rows"), True),
                        limit=limit,
                    )
                    self._send_json(200, payload, cache_max_age=300)
                    return

                if path == "/v1/bottlenecks":
                    payload = client.get_bottleneck_breakdown(
                        modality=qs.get("modality"),
                        group_by=qs.get("group_by", "segment"),
                        product_id=qs.get("product_id"),
                        iso3=qs.get("iso3"),
                        role=qs.get("role"),
                        m6_scope=qs.get("m6_scope"),
                    )
                    self._send_json(200, payload, cache_max_age=300)
                    return

                if path == "/v1/products":
                    self._send_json(200, client.list_products(modality=qs.get("modality")), cache_max_age=300)
                    return

                if path.startswith("/v1/products/"):
                    pid = urllib.parse.unquote(path[len("/v1/products/"):])
                    self._send_json(200, client.get_product_dossier(pid), cache_max_age=300)
                    return

                if path == "/v1/countries":
                    self._send_json(200, client.list_countries(), cache_max_age=300)
                    return

                if path.startswith("/v1/countries/"):
                    iso = urllib.parse.unquote(path[len("/v1/countries/"):])
                    self._send_json(200, client.get_country_dossier(iso), cache_max_age=300)
                    return

                if path == "/v1/prices":
                    payload = client.get_price_vs_lag(
                        product_id=qs.get("product_id"),
                        iso3=qs.get("iso3"),
                        modality=qs.get("modality"),
                    )
                    self._send_json(200, payload, cache_max_age=300)
                    return

                if path == "/v1/findings":
                    payload = client.list_findings(modality=qs.get("modality"), figure=qs.get("figure"))
                    self._send_json(200, payload, cache_max_age=300)
                    return

                if path.startswith("/v1/provenance/"):
                    parts = [urllib.parse.unquote(p) for p in path[len("/v1/provenance/"):].split("/") if p]
                    if len(parts) not in (2, 3):
                        self._send_json(
                            400,
                            {"error": "Use /v1/provenance/{product_id}/{milestone_code}?iso3=KEN (or /{iso3})", "status": 400},
                        )
                        return
                    pid, mcode = parts[0], parts[1]
                    iso = parts[2] if len(parts) == 3 else qs.get("iso3", "")
                    self._send_json(200, client.trace_provenance(pid, mcode, iso), cache_max_age=300)
                    return

                if path == "/v1/citation":
                    payload = client.format_citation(
                        style=qs.get("style", "all"),
                        context=qs.get("context"),
                    )
                    self._send_json(200, payload, cache_max_age=300)
                    return

                self._send_json(404, {"error": f"Unknown endpoint: {path}", "status": 404})
            except KeyError as exc:
                self._send_json(404, {"error": str(exc), "status": 404})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc), "status": 400})
            except Exception as exc:
                self._send_json(500, {"error": f"Internal error: {exc}", "status": 500})

    return http.server.ThreadingHTTPServer((host, port), AtlasHTTPHandler)


def run_http(host: str = "127.0.0.1", port: int = 8787, db_path: pathlib.Path | str | None = None) -> int:
    srv = create_http_server(host=host, port=port, db_path=db_path)
    sys.stderr.write(
        json.dumps({
            "event": "server_started",
            "url": f"http://{host}:{port}",
            "mcp_endpoint": f"http://{host}:{port}/mcp",
            "openapi": f"http://{host}:{port}/openapi.json",
            "llms_txt": f"http://{host}:{port}/llms.txt",
            "dataset_version": DATASET_VERSION,
        }) + "\n"
    )
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0
