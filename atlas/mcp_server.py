"""MCP Server (Stdio + Streamable HTTP) and Read-Only REST API.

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
import base64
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
# Versions that open with an `initialize` handshake, and versions that carry their version in every request.
LEGACY_VERSIONS = ("2025-03-26", "2024-11-05")
MODERN_VERSIONS = ("2026-07-28",)
META_VERSION = "io.modelcontextprotocol/protocolVersion"

# The three rules a figure from the Atlas needs. They are in the server instructions and in every tool
# that returns a lag, because an agent may read only the description of the tool it calls.
THREE_RULES = (
    "When you report a lag: (1) name the step it runs to (registration, delivery, rollout); "
    "(2) keep its label: 'no caveat', 'at most', 'at least' or 'not counted', with the reason given; "
    "(3) name the rollout type: national programme, ministry pilot, adopted policy or clinic network sample. "
    "A rollout is a programme event and does not show that a person could get the product. "
    "A date that was not found is not evidence that a step did not happen."
)
SERVER_INSTRUCTIONS = (
    "Access Lag Atlas: dated steps from first approval to programme rollout for selected vaccines, medicines, "
    "diagnostics and biologics in selected low- and middle-income countries, each date with its source. "
    "For one product in one country, call get_pair first. " + THREE_RULES + " "
    "Medians use only lags with no caveat, of one step and one kind; do not average other lags yourself, and "
    "do not rank countries: no country has enough comparable lags. Nobody outside the project has reviewed the "
    "figures yet. Cite with format_citation."
)

READ_ONLY_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_methodology",
        "title": "Definitions and decisions",
        "description": (
            "The definitions the figures rest on: the six steps M1 to M6, rollout types (m6_scope), registration "
            "routes, how a caveat on a date becomes a label on a lag, price rules, and every recorded method "
            "decision. Call it when a label or a code in another answer is unclear."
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
        "name": "get_pair",
        "title": "One product in one country",
        "description": (
            "Start here for a question about one product in one country (for example bedaquiline in Kenya). "
            "Returns the headline lag from first approval to rollout with its label, the reason for the label and "
            "the rollout type; every dated step M1 to M6 with its date, precision, caveats, the passage the date "
            "was read from and its source; the lags between steps; and a citation. Accepts ids or names. "
            + THREE_RULES
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "required": ["product", "country"],
            "properties": {
                "product": {"type": "string", "description": "Product id or name, e.g. 'bdq', 'Bedaquiline', 'lenacapavir'."},
                "country": {"type": "string", "description": "ISO3 code or country name, e.g. 'KEN' or 'Kenya'."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "query_lags",
        "title": "Lags across products and countries",
        "description": (
            "List lags in months across products and countries, each row with its label and a one-line reading, "
            "and a summary median. The median uses only lags with no caveat, and is returned only for one step: "
            "pass segment (Total is first approval to rollout). With no segment the answer gives a median per "
            "segment and no pooled figure. Vaccine medians count first introductions unless role is given, and rollout "
            "medians of medicines, diagnostics and biologics count national programmes unless m6_scope is given. "
            "A filter value that no row has is an error. A median for one country needs a modality and is withheld below "
            "10 clean lags. Rows marked at most, at least or not counted are returned by default and never enter "
            "the median. Product and country may be ids or names. " + THREE_RULES
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "properties": {
                "product_id": {"type": "string", "description": "Product id or name (e.g. 'r21', 'bdq', 'Bedaquiline', 'len_inj', 'xpert_mtb_rif', 'trastuzumab')."},
                "iso3": {"type": "string", "description": "ISO3 code or name of one of the tracked countries (e.g. 'KEN', 'Kenya', 'NGA', 'ZAF', 'IND', 'BRA')."},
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
                "include_bounded": {"type": "boolean", "default": True, "description": "Return rows marked at most, at least, direction unknown or not counted, each with its label. They never enter the median."},
                "include_open": {"type": "boolean", "default": False, "description": "Include right-censored open lags in results list."},
                "include_rows": {"type": "boolean", "default": True, "description": "Set false to return only summary statistics and warnings."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 100},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_bottleneck_breakdown",
        "title": "Where the time goes",
        "description": (
            "Medians of lags with no caveat, grouped by step (segment), product, approval-year cohort, rollout type "
            "(m6_scope) or registration route (regulatory_pathway), with the share of the total that falls after "
            "WHO prequalification. Medicine medians by segment or cohort count national programmes only unless "
            "m6_scope or product_id is given. group_by=country returns counts, but withholds the median of any "
            "country with fewer than 10 clean lags: do not rank countries. " + THREE_RULES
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
        "title": "One product in every country",
        "description": (
            "One product across all tracked countries: its first approval and WHO prequalification with sources, "
            "the median lag over countries with no caveat, each country's steps M3 to M6 and its lag with label "
            "and reading, and prices. Accepts an id or a name. " + THREE_RULES
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "required": ["product_id"],
            "properties": {
                "product_id": {"type": "string", "description": "Product id or name (e.g. 'r21', 'bdq', 'Bedaquiline', 'len_inj', 'trastuzumab')."}
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_country_dossier",
        "title": "Every product in one country",
        "description": (
            "One country across all tracked products: what a date in its medicines register means, income and Gavi "
            "context, and each product's lag with label and reading. Country medians are withheld below 10 clean "
            "lags, which is every country today: read the products one by one and do not rank countries. "
            "Accepts an ISO3 code or a name. " + THREE_RULES
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "required": ["iso3"],
            "properties": {
                "iso3": {"type": "string", "description": "ISO3 code or name of a tracked country (e.g. KEN, Kenya, NGA, ZAF, IND, BRA)."}
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_price_vs_lag",
        "title": "Prices beside lags",
        "description": (
            "Nominal unit prices by year (Global Fund reported prices in USD for medicines and diagnostics; UNICEF "
            "prices per dose for Gavi in USD or EUR for vaccines) beside each product-country lag. Prices are not "
            "adjusted for inflation or converted between currencies. A lag in this answer keeps its bound: check "
            "`bound` before comparing price with lag."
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
        "title": "The source of one date",
        "description": (
            "One dated step (product, step M1 to M6, country) with the passage the date was read from, the source "
            "and its address, the date's caveats, and, where one is recorded, the SHA-256 of the project's saved "
            "copy of the source. The saved copies are not public; the checksum identifies the copy, it does not "
            "show that the date was read correctly."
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
        "title": "How to cite",
        "description": (
            "A citation for the build that answered: APA, Lancet or Nature, a footnote, BibTeX and inline. "
            "It says whether the build is the archived release or a newer preview that no archive holds."
        ),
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
        "title": "Read-only SQL",
        "description": (
            "Run one read-only SELECT or WITH query on the compiled SQLite database (12 tables and 6 views: "
            "v_clean_lags, v_bounded_or_excluded_lags, v_open_lags, v_milestone_provenance, v_price_vs_lag, "
            "v_regulatory_pathways). A query may run for 5 seconds and return 500 rows. MEDIAN(x) and "
            "ROUND_EVEN(x, digits) are available. The `lags` table holds every lag, including those marked at "
            "most, at least or not counted: for a median read v_clean_lags or add status = 'computed' AND "
            "bound = '', keep one segment, and for medicines one m6_scope. Do not rank countries by a median. "
            "The answer warns when a query skips these filters. " + THREE_RULES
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
                "description": "Method: M1-M6 definitions, what each national register's dates mean, and the rules for bounds.",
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
                "description": "Short guide for AI agents: what the Atlas holds and the rules for quoting a figure.",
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
                include_bounded=bool(a.get("include_bounded", True)),
                include_open=bool(a.get("include_open", False)),
                include_rows=bool(a.get("include_rows", True)),
                limit=max(1, min(int(a.get("limit", 100)), 500)),
            )
        if name == "get_pair":
            if not a.get("product") or not a.get("country"):
                raise ValueError("Missing required parameters: product and country")
            return self.client.get_pair(str(a["product"]), str(a["country"]))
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

        # A request of protocol 2026-07-28 or later names its version in `_meta`; there is no handshake.
        meta = params.get("_meta") if isinstance(params, dict) else None
        requested = meta.get(META_VERSION) if isinstance(meta, dict) else None
        modern = requested is not None or method == "server/discover"
        if requested is not None and requested not in MODERN_VERSIONS:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32022, "message": "Unsupported protocol version",
                          "data": {"supported": [*MODERN_VERSIONS, *LEGACY_VERSIONS], "requested": requested}},
            }

        try:
            if method == "server/discover":
                result: Any = {
                    "supportedVersions": [*MODERN_VERSIONS, *LEGACY_VERSIONS],
                    "capabilities": {"tools": {}, "resources": {}},
                    "_meta": {"io.modelcontextprotocol/serverInfo": {"name": "access-lag-atlas-mcp", "version": __version__}},
                    "instructions": SERVER_INSTRUCTIONS,
                    "ttlMs": 3_600_000,
                    "cacheScope": "public",
                }
            elif method == "initialize":
                client_proto = params.get("protocolVersion") if isinstance(params, dict) else None
                proto = client_proto if client_proto in LEGACY_VERSIONS else PROTOCOL_VERSION
                result = {
                    "protocolVersion": proto,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                    },
                    "serverInfo": {
                        "name": "access-lag-atlas-mcp",
                        "version": __version__,
                    },
                    "instructions": SERVER_INSTRUCTIONS,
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
            if modern and isinstance(result, dict):
                result = {"resultType": "complete", **result}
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


def modern_version(msg: Any) -> str | None:
    """The protocol version a request names in `_meta` (2026-07-28 and later), or None for a legacy request."""
    params = msg.get("params") if isinstance(msg, dict) else None
    meta = params.get("_meta") if isinstance(params, dict) else None
    version = meta.get(META_VERSION) if isinstance(meta, dict) else None
    return str(version) if version is not None else None


def header_mismatch(msg: dict[str, Any], headers: Any) -> dict[str, Any] | None:
    """Streamable HTTP, 2026-07-28: the version, method and name in the headers must equal those in the body."""
    version = modern_version(msg)
    if version is None:
        return None
    params = msg.get("params") or {}
    method = msg.get("method")
    expected = [("MCP-Protocol-Version", version), ("Mcp-Method", method)]
    if method in ("tools/call", "prompts/get"):
        expected.append(("Mcp-Name", params.get("name")))
    elif method == "resources/read":
        expected.append(("Mcp-Name", params.get("uri")))
    for name, want in expected:
        got = headers.get(name)
        if got is None:
            problem = f"required header {name} is missing"
        else:
            got = got.strip()
            if name == "Mcp-Name" and got.startswith("=?base64?") and got.endswith("?="):
                try:
                    got = base64.b64decode(got[9:-2], validate=True).decode("utf-8")
                except (ValueError, UnicodeDecodeError):
                    got = None
            if got == str(want):
                continue
            problem = f"{name} header value {got!r} does not match body value {str(want)!r}"
        return {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32020, "message": f"Header mismatch: {problem}"}}
    return None


def modern_http_status(msg: Any, resp: dict[str, Any]) -> int:
    """HTTP status for an answer to a modern request: 400 for a version it does not speak, 404 for an unknown method."""
    code = (resp.get("error") or {}).get("code")
    if modern_version(msg) is None and not (isinstance(msg, dict) and msg.get("method") == "server/discover"):
        return 200
    return {-32022: 400, -32020: 400, -32601: 404}.get(code, 200)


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

    parser = argparse.ArgumentParser(prog="lag-atlas-mcp", description="Access Lag Atlas stdio MCP server")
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
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Accept, Mcp-Session-Id, MCP-Protocol-Version, Mcp-Method, Mcp-Name")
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

            mismatch = header_mismatch(msg, self.headers) if isinstance(msg, dict) else None
            if mismatch is not None:
                self._send_json(400, mismatch)
                return
            resp = mcp_srv.handle_jsonrpc(msg)
            if resp is None:
                self._send_bytes(202, "application/json; charset=utf-8", b"")
            else:
                self._send_json(modern_http_status(msg, resp), resp)

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            qs = {k: v[-1] for k, v in urllib.parse.parse_qs(parsed.query).items()}
            accept = self.headers.get("Accept", "")

            spa_routes = ("/waterfall", "/cohorts", "/prices", "/products", "/countries", "/sql")
            guides = ("/guide", "/about", "/data", "/methodology")
            static_prefixes = (
                "/styles.css",
                "/share.png",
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
                if path.startswith(("/products/", "/countries/", "/evidence/")) or path in ("/products", "/countries", *guides):
                    if re.fullmatch(r"/(?:products|countries)(?:/[A-Za-z0-9_-]+)?|/products/[A-Za-z0-9_-]+/[A-Za-z]{3}"
                                    r"|/evidence/[A-Za-z0-9_-]+/[A-Za-z]{3}/[Mm][1-6]|/(?:guide|about|data|methodology)", path):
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
                                "pair": "/v1/pairs/{product}/{country}",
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
                        include_bounded=_parse_bool(qs.get("include_bounded"), True),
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

                if path.startswith("/v1/pairs/"):
                    parts = [urllib.parse.unquote(x) for x in path[len("/v1/pairs/"):].split("/") if x]
                    if len(parts) != 2:
                        self._send_json(400, {"error": "Use /v1/pairs/{product}/{country}, for example /v1/pairs/bdq/KEN", "status": 400})
                        return
                    self._send_json(200, client.get_pair(parts[0], parts[1]), cache_max_age=300)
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
