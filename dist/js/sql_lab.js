/**
 * Access Lag Atlas — Browser DuckDB-WASM SQL Explorer (`sql_lab.js`)
 *
 * Loads DuckDB-WASM in-browser against compiled `/parquet/*.parquet` files and
 * registers all 6 ready-made SQL views (`v_clean_lags`, `v_bounded_or_excluded_lags`,
 * `v_open_lags`, `v_milestone_provenance`, `v_price_vs_lag`, `v_regulatory_pathways`).
 *
 * Automatic Graceful Fallback:
 * If CDN access to DuckDB-WASM is blocked/offline, seamlessly delegates read-only
 * SELECT/WITH queries to the local MCP endpoint when it is available.
 */

const TABLES = [
  "products",
  "countries",
  "sources",
  "milestones",
  "caveats",
  "lags",
  "lag_summary",
  "prices_annual",
  "lag_prices",
  "findings",
  "context_country",
  "decisions",
];

const VIEW_SQL = [
  `CREATE OR REPLACE VIEW v_clean_lags AS
   SELECT l.*, p.display_name, p.therapeutic_area, c.name AS country_name
   FROM lags l JOIN products p ON p.product_id = l.product_id JOIN countries c ON c.iso3 = l.iso3
   WHERE l.status = 'computed' AND (l.bound IS NULL OR l.bound = '')`,

  `CREATE OR REPLACE VIEW v_bounded_or_excluded_lags AS
   SELECT l.*, p.display_name, p.therapeutic_area, c.name AS country_name
   FROM lags l JOIN products p ON p.product_id = l.product_id JOIN countries c ON c.iso3 = l.iso3
   WHERE l.status = 'computed' AND l.bound IS NOT NULL AND l.bound != ''`,

  `CREATE OR REPLACE VIEW v_open_lags AS
   SELECT l.*, p.display_name, p.therapeutic_area, c.name AS country_name
   FROM lags l JOIN products p ON p.product_id = l.product_id JOIN countries c ON c.iso3 = l.iso3
   WHERE l.status = 'open'`,

  `CREATE OR REPLACE VIEW v_milestone_provenance AS
   SELECT m.product_id, p.display_name, m.modality, m.iso3, COALESCE(c.name, '') AS country_name,
          m.milestone_code, m.date, m.date_precision, m.status, m.confidence, m.role,
          m.m6_scope, m.regulatory_pathway, m.evidence, m.source_id,
          s.publisher, s.title AS source_title, s.url AS source_url,
          s.retrieved_on, s.archived_copy, s.archive_status, s.sha256 AS source_sha256, m.notes
   FROM milestones m
   JOIN products p ON p.product_id = m.product_id
   LEFT JOIN countries c ON c.iso3 = m.iso3
   LEFT JOIN sources s ON s.source_id = m.source_id`,

  `CREATE OR REPLACE VIEW v_price_vs_lag AS
   SELECT lp.*, p.display_name, p.therapeutic_area,
          ctx.country_name, ctx.world_bank_income_group, ctx.gni_per_capita_usd,
          ctx.population_total, ctx.population_0_14, ctx.gavi_transition_phase
   FROM lag_prices lp
   JOIN products p ON p.product_id = lp.product_id
   JOIN context_country ctx ON ctx.iso3 = lp.iso3`,

  `CREATE OR REPLACE VIEW v_regulatory_pathways AS
   SELECT m.product_id, p.display_name, m.modality, m.iso3, c.name AS country_name,
          m.date AS m3_date, m.date_precision AS m3_precision, m.regulatory_pathway, m.confidence,
          lb.lag_low_months AS pq_to_reg_low_months, lb.lag_high_months AS pq_to_reg_high_months, lb.bound AS pq_to_reg_bound,
          la.lag_low_months AS approval_to_reg_low_months, la.lag_high_months AS approval_to_reg_high_months, la.bound AS approval_to_reg_bound
   FROM milestones m
   JOIN products p ON p.product_id = m.product_id
   JOIN countries c ON c.iso3 = m.iso3
   LEFT JOIN lags lb ON lb.product_id = m.product_id AND lb.iso3 = m.iso3 AND lb.segment = 'B'
   LEFT JOIN lags la ON la.product_id = m.product_id AND la.iso3 = m.iso3 AND la.segment = 'approval_to_registration'
   WHERE m.milestone_code = 'M3' AND m.status = 'found'`,
];

export const PRESET_QUERIES = [
  {
    id: "clean_medians",
    label: "Headline Clean Lags by Modality",
    sql: `SELECT modality, COUNT(*) AS clean_n,
       ROUND_EVEN(MEDIAN(lag_low_months), 1) AS median_lo,
       ROUND_EVEN(MEDIAN(lag_high_months), 1) AS median_hi,
       MIN(lag_low_months) AS shortest_lo,
       MAX(lag_high_months) AS longest_hi
FROM v_clean_lags
WHERE segment = 'Total'
  AND (modality != 'vaccine' OR role = 'first_introduction')
  AND (modality NOT IN ('medicine', 'diagnostic', 'biologic') OR m6_scope = 'national_programme')
GROUP BY modality
ORDER BY modality;`,
  },
  {
    id: "biologic_reg",
    label: "Biologic Approval → Registration Lags (M1 → M3)",
    sql: `SELECT product_id, display_name, iso3, country_name,
       from_date AS m1_date, to_date AS m3_date,
       lag_low_months, lag_high_months
FROM v_clean_lags
WHERE modality = 'biologic' AND segment = 'approval_to_registration'
ORDER BY lag_low_months ASC;`,
  },
  {
    id: "shortest_10",
    label: "Ten shortest lags with no caveat (first approval to rollout)",
    sql: `SELECT modality, product_id, display_name, iso3, country_name,
       lag_low_months, lag_high_months, m6_scope
FROM v_clean_lags
WHERE segment = 'Total'
  AND (modality != 'vaccine' OR role = 'first_introduction')
ORDER BY lag_low_months ASC
LIMIT 10;`,
  },
  {
    id: "who_crp",
    label: "WHO CRP vs. National Standard M3",
    sql: `SELECT modality, regulatory_pathway,
       COUNT(*) AS found_registrations,
       SUM(CASE WHEN pq_to_reg_bound IS NULL OR pq_to_reg_bound = '' THEN 1 ELSE 0 END) AS clean_pq_to_m3,
       SUM(CASE WHEN pq_to_reg_bound = 'upper_bound' THEN 1 ELSE 0 END) AS upper_bound_pq_to_m3
FROM v_regulatory_pathways
GROUP BY modality, regulatory_pathway
ORDER BY modality, found_registrations DESC;`,
  },
  {
    id: "price_collapse",
    label: "Medicine Price Collapse (Global Fund)",
    sql: `SELECT p.product_id, p.display_name, pa.unit,
       MIN(pa.year) AS first_yr, MAX(pa.year) AS latest_yr,
       ROUND(MAX(pa.median_price), 4) AS peak_usd,
       ROUND(MIN(pa.median_price), 4) AS low_usd
FROM prices_annual pa
JOIN products p ON p.product_id = pa.product_id
WHERE pa.modality = 'medicine' AND pa.scope = 'global_fund_worldwide'
GROUP BY p.product_id, p.display_name, pa.unit
ORDER BY peak_usd DESC;`,
  },
  {
    id: "country_readiness",
    label: "Country Investment Context × Clean Coverage",
    sql: `SELECT ctx.iso3, ctx.country_name, ctx.who_region, ctx.gavi_transition_phase,
       ctx.gni_per_capita_usd,
       SUM(CASE WHEN l.modality='vaccine' AND l.role='first_introduction' THEN 1 ELSE 0 END) AS clean_vax,
       SUM(CASE WHEN l.modality='medicine' AND l.m6_scope='national_programme' THEN 1 ELSE 0 END) AS clean_med,
       SUM(CASE WHEN l.modality='diagnostic' THEN 1 ELSE 0 END) AS clean_dx
FROM context_country ctx
LEFT JOIN v_clean_lags l ON l.iso3 = ctx.iso3 AND l.segment = 'Total'
GROUP BY ctx.iso3, ctx.country_name, ctx.who_region, ctx.gavi_transition_phase, ctx.gni_per_capita_usd
ORDER BY ctx.who_region, ctx.iso3;`,
  },
  {
    id: "bounded_audit",
    label: "Bounded & Excluded Caveat Audit",
    sql: `SELECT modality, product_id, display_name, iso3, segment,
       lag_low_months, lag_high_months, bound, caveats
FROM v_bounded_or_excluded_lags
WHERE segment = 'Total'
ORDER BY modality, product_id, iso3
LIMIT 30;`,
  },
];

export class BrowserSqlEngine {
  constructor() {
    this.mode = "uninitialized"; // 'duckdb-wasm' | 'mcp-sqlite' | 'unavailable'
    this.duckdbConn = null;
    this.parquetDigests = {};
    this.initPromise = null;
  }

  async init(onStatus) {
    if (this.initPromise) return this.initPromise;
    this.initPromise = (async () => {
      let worker;
      let workerUrl;
      try {
        onStatus?.("Initializing DuckDB-WASM (loading Parquet tables)…");
        const duckdb = await import("https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.29.0/+esm");
        const JSDELIVR_BUNDLES = duckdb.getJsDelivrBundles();
        const bundle = await duckdb.selectBundle(JSDELIVR_BUNDLES);
        workerUrl = URL.createObjectURL(
          new Blob([`importScripts("${bundle.mainWorker}");`], { type: "text/javascript" })
        );
        worker = new Worker(workerUrl);
        const logger = new duckdb.ConsoleLogger(duckdb.LogLevel.WARNING);
        const db = new duckdb.AsyncDuckDB(logger, worker);
        await db.instantiate(bundle.mainModule, bundle.pthreadWorker);
        const conn = await db.connect();

        // Register all 12 compiled Parquet files from the same origin
        const origin = window.location.origin;
        const loadTable = async (name) => {
          const resp = await fetch(`${origin}/parquet/${name}.parquet`);
          if (!resp.ok) throw new Error(`Parquet fetch failed for ${name} (${resp.status})`);
          const buf = new Uint8Array(await resp.arrayBuffer());
          if (globalThis.crypto?.subtle) {
            const digest = await crypto.subtle.digest("SHA-256", buf);
            this.parquetDigests[name] = Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
          }
          await db.registerFileBuffer(`${name}.parquet`, buf);
          await conn.query(`CREATE TABLE "${name}" AS SELECT * FROM read_parquet('${name}.parquet')`);
        };
        // The first read autoloads DuckDB's Parquet extension. Do not queue
        // eleven more reads on a failed worker if the extension is blocked.
        await loadTable(TABLES[0]);
        await Promise.all(TABLES.slice(1).map(loadTable));
        for (const vsql of VIEW_SQL) {
          await conn.query(vsql);
        }
        this.duckdbConn = conn;
        this.mode = "duckdb-wasm";
        onStatus?.("Ready. 12 tables and 6 ready-made views are loaded in your browser (DuckDB-WASM).");
        return this.mode;
      } catch (err) {
        worker?.terminate();
        this.parquetDigests = {};
        // Fallback: probe local /mcp read-only SQLite endpoint (`run_sql`)
        try {
          const probe = await fetch("/mcp", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              jsonrpc: "2.0",
              id: 1,
              method: "tools/call",
              params: { name: "run_sql", arguments: { sql: "SELECT 1 AS ok", limit: 1 } },
            }),
          });
          if (probe.ok) {
            const out = await probe.json();
            if (out?.result && !out.result.isError) {
              this.mode = "mcp-sqlite";
              onStatus?.("Ready · Read-Only SQLite Engine (local /mcp fallback — DuckDB-WASM CDN offline)");
              return this.mode;
            }
          }
        } catch {
          // ignore
        }
        this.mode = "unavailable";
        onStatus?.(`SQL engine offline (${err instanceof Error ? err.message : String(err)})`);
        return this.mode;
      } finally {
        if (workerUrl) URL.revokeObjectURL(workerUrl);
      }
    })();
    return this.initPromise;
  }

  async execute(sql, limit = 200) {
    const cleaned = sql.trim().replace(/;+$/, "");
    if (!/^(SELECT|WITH)\b/i.test(cleaned)) {
      throw new Error("Only read-only SELECT / WITH queries are permitted.");
    }
    if (/\b(INSERT|UPDATE|DELETE|DROP|ALTER|ATTACH|PRAGMA|CREATE|REPLACE)\b/i.test(cleaned)) {
      throw new Error("Write or administrative SQL keywords are not permitted.");
    }

    const t0 = performance.now();
    if (this.mode === "duckdb-wasm" && this.duckdbConn) {
      const table = await this.duckdbConn.query(cleaned);
      const rawRows = table.toArray().map((r) => {
        const obj = r.toJSON();
        const plain = {};
        for (const [k, v] of Object.entries(obj)) {
          plain[k] = typeof v === "bigint" ? Number(v) : v;
        }
        return plain;
      });
      return {
        engine: "DuckDB-WASM (Browser Parquet)",
        elapsedMs: Math.round(performance.now() - t0),
        totalRows: rawRows.length,
        query: { sql: cleaned, limit },
        truncated: rawRows.length > limit,
        parquet_sha256: this.parquetDigests,
        rows: rawRows.slice(0, limit),
      };
    }

    if (this.mode === "mcp-sqlite") {
      const resp = await fetch("/mcp", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          jsonrpc: "2.0",
          id: Date.now(),
          method: "tools/call",
          params: { name: "run_sql", arguments: { sql: cleaned, limit } },
        }),
      });
      if (resp.status === 429) throw new Error("Too many requests from this address. Try again in a minute.");
      const out = await resp.json();
      if (out?.result?.isError) {
        const errObj = JSON.parse(out.result.content[0].text);
        throw new Error(errObj.error || "SQL execution error");
      }
      const sc = out.result.structuredContent;
      return {
        engine: "SQLite Read-Only (/mcp)",
        elapsedMs: Math.round(performance.now() - t0),
        totalRows: sc.truncated ? `more than ${sc.row_count}` : sc.row_count,
        rows: sc.results,
        query: sc.query,
        warnings: sc.warnings,
        truncated: sc.truncated,
        citation: sc.citation,
      };
    }

    throw new Error("No SQL execution engine available. Ensure network access for DuckDB-WASM or run `python3 -m atlas serve`.");
  }
}

export function exportRowsToCsv(rows) {
  if (!rows.length) return "";
  const cols = Object.keys(rows[0]);
  const cell = (v) => {
    const s = v === null || v === undefined ? "" : String(v);
    return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return [cols.join(","), ...rows.map((r) => cols.map((c) => cell(r[c])).join(","))].join("\n") + "\n";
}

// Use the executed statement, never the potentially edited SQL Lab textarea.
export function queryMetadata(result, store) {
  const b = store.bundle;
  const warnings = [...(result.warnings || [])];
  const projected = [...new Set(result.rows.map((r) => r.source_id).filter(Boolean))];
  const mismatch = result.citation && (!store.bundleSha256 || result.citation.bundle_sha256 !== store.bundleSha256);
  if (mismatch) warnings.push("Server and page builds could not be matched. Source lookup omitted.");
  const references = mismatch ? [] : projected.flatMap((id) => {
    const src = store.sourceById.get(id);
    return src ? [{ source_id: id, publisher: src.publisher, title: src.title, url: src.url, sha256: src.sha256 }] : [];
  });
  if (result.truncated) warnings.push("The download contains only the returned rows.");
  if (!result.citation && !Object.keys(result.parquet_sha256 || {}).length) {
    warnings.push("Parquet file digests unavailable.");
  }
  warnings.push("Source references match returned source_id values against the page bundle. They do not establish SQL lineage.",
    "Preserve scope, bounds and exclusions. Missing evidence does not establish non-introduction.",
    "Source rights remain with their publishers. Digests identify bytes and do not establish factual accuracy.");
  return {
    exported_at_utc: new Date().toISOString(),
    query: result.query,
    engine: result.engine,
    returned_rows: result.rows.length,
    truncated: result.truncated,
    page_build: {
      engine_version: b.engine_version, dataset_version: b.dataset_version,
      built_at_utc: b.built_at_utc, bundle_sha256: store.bundleSha256 || null,
      release_match: b.release_match || "unverified", concept_doi: b.doi, license: b.license,
    },
    query_citation: result.citation || null,
    loaded_parquet_sha256: result.parquet_sha256 || null,
    source_references: references,
    warnings,
  };
}
