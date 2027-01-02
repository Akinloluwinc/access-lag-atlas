// Run with Node >=22.18 from the repository root. No network or model calls.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import handler, { config } from "../netlify/functions/api.mts";
import { AtlasStore, fmtLag, summarizeLags } from "../web/js/epistemic.js";

const bytes = readFileSync("dist/atlas_bundle.json");
const digest = createHash("sha256").update(bytes).digest("hex");
const store = new AtlasStore(JSON.parse(bytes));
const request = async (path) => {
  const response = await handler(new Request("https://atlas.test/v1/" + path));
  assert.equal(response.status, 200);
  return response.json();
};
for (const [bound, lo, hi, expected] of [
  ["upper_bound", 48.1, 60.1, "≤ 60.1 mo"],
  ["lower_bound", 2.8, 3.8, "≥ 2.8 mo"],
  ["upper_bound", -8.5, -3.4, "≤ -3.4 mo"],
  ["unknown_bound", 1, 2, "direction unknown"],
  ["excluded", 1, 2, "not counted"],
  ["upper_bound", 1, null, "—"],
  ["", 1, 2, "1.0 to 2.0 mo"],
]) assert.equal(fmtLag(bound, lo, hi), expected);

const filters = { modality: "vaccine", segment: "Total", role: "first_introduction" };
const api = await request("lags?" + new URLSearchParams({ ...filters, include_rows: false, limit: 7 }));
const ui = summarizeLags(store.filterLags(filters)).summary;
for (const key of ["clean_pairs", "median_low_months", "median_high_months", "bounded_or_excluded_count"]) {
  assert.equal(api.summary[key], ui[key], key);
}
assert.equal(api.citation.bundle_sha256, digest);
assert.equal(api.citation.doi_scope, "concept");
assert.equal(api.citation.release_match, store.bundle.release_match);
assert.equal(api.query.limit, 7);
assert.equal(api.query.include_rows, false);
assert.equal(api.query.role, filters.role);
for (const style of ["inline", "apa", "lancet_nature", "investment_memo_footnote", "bibtex"]) {
  assert.ok(api.citation[style].includes(JSON.stringify(api.query)));
  assert.ok(api.citation[style].includes(`uilt ${store.bundle.built_at_utc.slice(0, 10)}`));
}
const record = await request("provenance/len_inj/M6?iso3=NGA");
const local = store.traceProvenance("len_inj", "M6", "NGA");
assert.equal(record.milestone.date, local.milestone.date);
assert.equal(record.milestone.evidence, local.milestone.evidence);
const limit = await request("provenance/len_inj/M6?iso3=MWI");
assert.ok(limit.caveats.some((c) => Object.values(c).includes("upper_bound")));
console.log("Evidence checks passed", digest, store.getCorpusCounts());

const { queryMetadata } = await import("../web/js/sql_lab.js");
store.bundleSha256 = digest;
const sqlResult = {
  query: { sql: "SELECT source_id FROM milestones", limit: 1 },
  rows: [{ source_id: local.milestone.source_id }],
  truncated: true, engine: "fixture", citation: api.citation,
};
const meta = queryMetadata(sqlResult, store);
assert.deepEqual(meta.query, sqlResult.query);
assert.equal(meta.page_build.bundle_sha256, digest);
assert.equal(meta.source_references[0].sha256, local.source.sha256);
assert.ok(meta.warnings.some((w) => w.includes("returned rows")));
assert.deepEqual(queryMetadata({ ...sqlResult, citation: {} }, store).source_references, []);

// Exact SPA rewrites must leave all four function paths available.
assert.deepEqual(new Set(config.path), new Set(["/v1/*", "/health", "/api", "/mcp"]));
for (const [path, status] of [["/api", 200], ["/health", 200], ["/v1/no-such-endpoint", 404]]) {
  const response = await handler(new Request("https://atlas.test" + path));
  assert.equal(response.status, status);
  assert.match(response.headers.get("content-type"), /application\/json/);
}
const ping = await handler(new Request("https://atlas.test/mcp", {
  method: "POST", body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "ping" }),
}));
assert.deepEqual(await ping.json(), { jsonrpc: "2.0", id: 1, result: {} });
