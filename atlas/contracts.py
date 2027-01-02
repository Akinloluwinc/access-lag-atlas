"""Self-contained output schemas shared by REST and MCP structuredContent."""
from __future__ import annotations


def obj(properties, required=None):
    return {"type": "object", "properties": properties,
            "required": list(properties) if required is None else required}


def strings(names, nullable=False):
    return {name: {"type": ["string", "null"] if nullable else "string"} for name in names.split()}


def array(items):
    return {"type": "array", "items": items}


count = {"type": "integer", "minimum": 0}
months = {"type": ["number", "null"], "description": "Months at published precision. Null means unavailable."}
counts = {"type": "object", "additionalProperties": count}
citation = obj({
    **strings("dataset_version engine_version license accessed doi inline apa lancet_nature bibtex investment_memo_footnote"),
    "doi_scope": {"const": "concept", "description": "Refers to all releases. Does not resolve this build."},
    "release_match": {"enum": ["archived", "preview", "unverified"],
                      "description": "archived: the data of the archived release. preview: newer data under the same "
                                     "version label, which no archive holds. unverified: the build is unknown."},
    "built_at_utc": {"type": "string", "format": "date-time"},
    "bundle_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$",
                      "description": "Byte identity of the compiled bundle, not an immutable URL."},
    "sqlite_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
}, ["dataset_version", "engine_version", "doi", "doi_scope", "release_match", "inline"])
citation["anyOf"] = [{"required": ["bundle_sha256", "built_at_utc"]}, {"required": ["sqlite_sha256"]}]


def envelope(tool, query, fields):
    return obj({
        **strings("dataset_version license epistemic_notice"),
        "query": obj({"tool": {"const": tool}, **query}),
        "citation": citation,
        "warnings": array({"type": "string"}),
        **fields,
    })


summary = obj({
    **{field: count for field in ("total_rows_matched", "computed_pairs", "clean_pairs",
                                    "bounded_or_excluded_count", "missing_count", "open_count",
                                    "excluded_other_brand_count", "negative_clean_count")},
    "median_low_months": months, "median_high_months": months,
    "bound_breakdown": counts, "m6_scope_breakdown": counts,
})
summary["description"] = "Clean medians exclude bounded and excluded rows. Missing evidence does not establish non-introduction."
summary["properties"]["not_introduced_count"] = {
    **count, "description": "Product-country pairs, distinct from the country-vaccine-type waiting estimate."}
lag = obj({
    **strings("product_id iso3 segment status role m6_scope"),
    "bound": {"enum": ["", "upper_bound", "lower_bound", "unknown_bound", "excluded"],
              "description": "Upper uses high, lower uses low. Unknown and excluded support no directional claim."},
    "interval_months": {**array(months), "minItems": 2, "maxItems": 2,
                        "description": "Published [low, high]. Open waits have null high.",
                        "examples": [[48.1, 60.1], [192.7, None]]},
    "lag_low_months": months, "lag_high_months": months,
})
lag["properties"]["status"].update(description="Computed, open, excluded_other_brand or missing milestone codes.")
lag["properties"]["m6_scope"].update(description="Programme, pilot or other recorded scope. Empty if unavailable.")
lag_output = envelope("query_lags", {
    **strings("product_id iso3 segment role modality m6_scope therapeutic_area gavi_transition_phase", True),
    **{name: {"type": "boolean"} for name in ("include_rows", "include_open", "include_bounded")},
    "limit": count,
}, {"summary": summary, "returned_rows": count, "truncated": {"type": "boolean"}, "results": array(lag)})

milestone = obj({
    **strings("product_id iso3 milestone_code status"),
    **strings("date date_precision m6_scope evidence source_id source_url source_sha256 notes", True),
})
milestone["properties"]["date"].update(description="Reported precision only. Check caveats before inferring an event date.")
milestone["properties"]["source_sha256"].update(description="Identifies archived bytes. Does not validate interpretation.")
provenance_output = envelope("trace_provenance", strings("product_id iso3 milestone_code"), {
    "milestone": milestone, "caveats": array(obj(strings("caveat segments reason"))),
})
sql_output = envelope("run_sql", {"sql": {"type": "string"}, "limit": count}, {
    "row_count": count, "truncated": {"type": "boolean"}, "results": array({"type": "object"}),
})
OUTPUTS = {"query_lags": lag_output, "trace_provenance": provenance_output, "run_sql": sql_output}
