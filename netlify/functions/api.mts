/**
 * Access Lag Atlas — Netlify Serverless Function (`netlify/functions/api.mts`)
 *
 * Serves the full Anti-Hallucination Epistemic REST API (`/v1/*`, `/health`, `/api`)
 * and Streamable HTTP Model Context Protocol server (`POST /mcp`) — including all
 * 9 epistemic tools (with read-only `run_sql`) and all 6 `atlas://*` MCP resources —
 * directly from compiled `dist/atlas_bundle.json` and `dist/atlas.sqlite`.
 */

import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";

type Row = Record<string, string | number | null>;

interface AtlasBundle {
  bundle_sha256: string;
  dataset_version: string;
  engine_version: string;
  built_at_utc: string;
  license: string;
  canonical_url: string;
  repo_url: string;
  release_date: string;
  doi: string;
  citation_authors: { apa: string; bibtex: string };
  tables: {
    products: Row[];
    countries: Row[];
    sources: Row[];
    milestones: Row[];
    caveats: Row[];
    lags: Row[];
    lag_summary: Row[];
    prices_annual: Row[];
    lag_prices: Row[];
    findings: Row[];
    context_country: Row[];
    decisions: Row[];
  };
}

const EPISTEMIC_NOTICE =
  "Clean medians use ONLY computed lags with no bound (bound == ''). " +
  "Dates preserve source precision (day/month/year) as [low, high] month intervals; " +
  "bounded, excluded, and open lags are counted separately and never silently pooled.";

const CORS_HEADERS: Record<string, string> = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Accept, Mcp-Session-Id",
};

const METHODOLOGY_SECTIONS = {
  milestones: {
    M1: "First stringent regulatory approval (FDA/EMA/FAMHP), WHO NRA of record (CDSCO India), or WHO global endorsement/PQ where no stringent approval existed at introduction; indication-specific for HIV PrEP injectables.",
    M2: "Earliest WHO prequalification effective date (vaccines, IVD diagnostics, biotherapeutics) or earlier of WHO PQ and FDA tentative approval (medicines); not_applicable where adopted via WHO policy endorsement before PQ listing (xpert_mtb_rif).",
    M3: "First national regulatory registration (or special/emergency authorisation) across national medicine/IVD registers or WHO CRP. Renewal dates are NEVER written as M3.",
    M4: "Gavi funding decision paying for first doses (vaccines; not_applicable if donated) or first Global Fund purchase order (medicines & diagnostics, always upper_bound; not_applicable for biologics).",
    M5: "First doses/units delivered in country (demo/pilot/campaign/programme; trials excluded). Global Fund medicine & diagnostic deliveries carry upper_bound; not_applicable for biologics.",
    M6: "First country rollout/use (including WHO TB lab_xpert operational sites for diagnostics), explicitly tagged by m6_scope.",
  },
  m6_scope_vocabulary: {
    national_programme: "Routine national rollout, national switch/addition, national TB programme patient starts, or WHO TB lab_xpert diagnostic rollout.",
    ministry_pilot: "Sub-national pilot or early-adopter sites run with the Ministry of Health / national programme.",
    policy_adoption: "National treatment guideline/policy adoption year (WHO WMR), where clinic use may follow later.",
    clinic_network_sample: "Earliest use observed in research-network clinics (IeDEA), low confidence with upper_bound.",
  },
  regulatory_pathway_vocabulary: {
    national_standard: "Routine marketing authorisation in national register or NRA announcement.",
    who_crp: "WHO Collaborative Registration Procedure (upper_bound unless national register confirms no earlier registration).",
    special_or_emergency_auth: "Conditional, pilot, or emergency authorisation (e.g., MVIP or Ghana R21 conditional approval).",
    regional_joint_review: "Regional harmonization pathway (AMA, EAC, ZAZIBONA, ECOWAS).",
    secondary_unverified: "Secondary literature without primary NRA record (low confidence, excluded from clean figures).",
  },
  bound_algebra: {
    rule: "exclude -> excluded; upper_bound on both A and B -> unknown_bound; upper_bound on B only -> upper_bound (at most); upper_bound on A only -> lower_bound (at least); neither -> clean ('').",
    interval_formula: "lag_low = round((b0 - a1).days / 30.4375, 1); lag_high = round((b1 - a0).days / 30.4375, 1).",
    quoting_rule: "Headline medians MUST use only clean (bound == '') rows; always report intervals and bounded/excluded counts.",
  },
  price_rules: {
    medicines_and_diagnostics: "Global Fund PQR unit price = pack_price_usd / units_per_pack (per tablet/vial/cartridge/test), grouped by delivery year; >4x or <0.25x yearly worldwide median (n>=5) flagged far_from_typical and excluded from stats.",
    vaccines: "UNICEF Supply Division Gavi FCA price per dose in original currency (USD/EUR, unconverted); forecast years excluded; donated first doses unpriced.",
    biologics: "No global pooled donor procurement feed (Global Fund/Gavi) covers oncology/diabetes biologics.",
  },
};

let cachedBundle: AtlasBundle | null = null;

function resolveBundledPath(...relCandidates: string[]): string | null {
  for (const rel of relCandidates) {
    const p = path.join(process.cwd(), rel);
    if (fs.existsSync(p)) return p;
  }
  return null;
}

function parseBundle(bytes: Buffer): AtlasBundle {
  const bundle = JSON.parse(bytes.toString("utf8")) as AtlasBundle;
  bundle.bundle_sha256 = createHash("sha256").update(bytes).digest("hex");
  return bundle;
}

async function loadBundle(origin: string): Promise<AtlasBundle> {
  if (cachedBundle) return cachedBundle;
  const localPath = resolveBundledPath("dist/atlas_bundle.json", "atlas_bundle.json");
  if (localPath) {
    cachedBundle = parseBundle(fs.readFileSync(localPath));
    return cachedBundle;
  }
  const res = await fetch(`${origin}/atlas_bundle.json`);
  if (!res.ok) {
    throw new Error(`Failed to load atlas_bundle.json (HTTP ${res.status})`);
  }
  cachedBundle = parseBundle(Buffer.from(await res.arrayBuffer()));
  return cachedBundle;
}

function medianRound(values: number[], digits = 1): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  const med = sorted.length % 2 === 1 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
  // An exact tie (x.25 or x.75 for digits=1) goes to the even digit, as in Python's round(med, 1).
  if (digits === 1 && Number.isInteger(med * 4) && !Number.isInteger(med * 2)) {
    const below = Math.floor(med * 10);
    return (below % 2 === 0 ? below : below + 1) / 10;
  }
  return Number(med.toFixed(digits));
}

function summarizeLags(rows: Row[]): { summary: Record<string, unknown>; warnings: string[] } {
  const computed = rows.filter((r) => r.status === "computed");
  const clean = computed.filter((r) => !r.bound);
  const bounded = computed.filter((r) => Boolean(r.bound));
  const openRows = rows.filter((r) => r.status === "open");
  const missingRows = rows.filter((r) => String(r.status || "").startsWith("missing_"));
  const otherBrand = rows.filter((r) => r.status === "excluded_other_brand");

  const boundCounts: Record<string, number> = {};
  for (const r of bounded) {
    const b = String(r.bound);
    boundCounts[b] = (boundCounts[b] || 0) + 1;
  }
  const scopeCounts: Record<string, number> = {};
  for (const r of computed) {
    if (r.m6_scope) {
      const s = String(r.m6_scope);
      scopeCounts[s] = (scopeCounts[s] || 0) + 1;
    }
  }
  const negClean = clean.filter((r) => String(r.flags || "").includes("negative"));
  const lows = clean.map((r) => Number(r.lag_low_months)).filter((n) => !Number.isNaN(n));
  const highs = clean.map((r) => Number(r.lag_high_months)).filter((n) => !Number.isNaN(n));

  const warnings: string[] = [];
  if (clean.length === 0 && bounded.length > 0) {
    warnings.push(
      `All ${bounded.length} computed lag(s) carry a bound or exclusion caveat (${JSON.stringify(boundCounts)}); no clean unbounded median exists.`
    );
  } else if (clean.length > 0 && clean.length < 5) {
    warnings.push(`Small sample size: clean median rests on only n=${clean.length} unbounded pair(s).`);
  }
  if (bounded.length > 0) {
    warnings.push(
      `${bounded.length} bounded/excluded computed row(s) (${JSON.stringify(boundCounts)}) are excluded from the clean median.`
    );
  }
  if (openRows.length > 0) {
    warnings.push(`${openRows.length} pair(s) have open lags (vaccine type not yet introduced through latest WHO data).`);
  }
  if (Object.keys(scopeCounts).length > 1) {
    warnings.push(
      `Results span multiple m6_scope categories (${JSON.stringify(scopeCounts)}); filter by m6_scope for strict apples-to-apples comparison.`
    );
  } else if (Object.keys(scopeCounts).length === 1 && !scopeCounts.national_programme) {
    warnings.push(`Every rollout here is ${Object.keys(scopeCounts)[0]}, not a national programme.`);
  }
  if (negClean.length > 0) {
    warnings.push(
      `${negClean.length} clean lag(s) are negative (real system findings such as pre-PQ rollout or pre-registration delivery).`
    );
  }

  return {
    summary: {
      total_rows_matched: rows.length,
      computed_pairs: computed.length,
      clean_pairs: clean.length,
      median_low_months: medianRound(lows),
      median_high_months: medianRound(highs),
      shortest_low_months: lows.length ? Math.min(...lows) : null,
      longest_high_months: highs.length ? Math.max(...highs) : null,
      negative_clean_count: negClean.length,
      bounded_or_excluded_count: bounded.length,
      bound_breakdown: boundCounts,
      open_count: openRows.length,
      missing_count: missingRows.length,
      excluded_other_brand_count: otherBrand.length,
      m6_scope_breakdown: scopeCounts,
    },
    warnings,
  };
}

/** Medicine (DEC-2026-12-25-01), biologic (DEC-2026-12-28-04), and diagnostic (DEC-2026-12-28-05) medians count national programmes only. Pairs with no rollout date carry no m6_scope and stay. */
function headlineScope(rows: Row[]): { rows: Row[]; warnings: string[] } {
  const counts = (r: Row): boolean =>
    !["medicine", "diagnostic", "biologic"].includes(String(r.modality)) || !r.m6_scope || r.m6_scope === "national_programme";
  const leftOut: Record<string, number> = {};
  const mods = new Set<string>();
  for (const r of rows) {
    if (!counts(r)) {
      leftOut[String(r.m6_scope)] = (leftOut[String(r.m6_scope)] || 0) + 1;
      mods.add(String(r.modality));
    }
  }
  if (Object.keys(leftOut).length === 0) return { rows, warnings: [] };
  const sortedMods = [...mods].sort();
  const adrMap: Record<string, string> = {
    medicine: "DEC-2026-12-25-01",
    biologic: "DEC-2026-12-28-04",
    diagnostic: "DEC-2026-12-28-05",
  };
  const label = sortedMods.map((m, i) => (i === 0 ? m[0].toUpperCase() + m.slice(1) : m)).join("/");
  const adr = sortedMods.map((m) => adrMap[m]).join(", ");
  return {
    rows: rows.filter(counts),
    warnings: [
      `${label} rollouts count national programmes only (${adr}); lags with another m6_scope are left out (${JSON.stringify(leftOut)}).`,
    ],
  };
}

function formatCitation(bundle: AtlasBundle, style = "all", context?: string): Record<string, unknown> {
  const today = new Date().toISOString().slice(0, 10);
  const year = bundle.release_date.slice(0, 4);
  const doiUrl = `https://doi.org/${bundle.doi}`;
  // Two builds can carry the same version, so the build date stands beside it.
  const built = bundle.built_at_utc.slice(0, 10);
  const suffix = context ? ` [Query: ${context}]` : "";
  const v = bundle.dataset_version;
  const cites: Record<string, string> = {
    dataset_version: v,
    license: bundle.license,
    accessed: today,
    doi: bundle.doi,
    doi_scope: "concept",
    release_match: "unverified",
    engine_version: bundle.engine_version,
    built_at_utc: bundle.built_at_utc,
    bundle_sha256: bundle.bundle_sha256,
    inline: `Access Lag Atlas (${v}, built ${built})${suffix}`,
    apa: `${bundle.citation_authors.apa}. (${year}). Access Lag Atlas (Version ${v}, built ${built}) [Data set]. Zenodo. ${doiUrl} (Website: ${bundle.canonical_url}; Repository: ${bundle.repo_url}; License: ${bundle.license}).${suffix}`,
    lancet_nature: `Access Lag Atlas, version ${v}, built ${built} (${year}; ${doiUrl}; accessed ${today}).${suffix}`,
    investment_memo_footnote: `Source: Access Lag Atlas ${v}, built ${built} (${bundle.license}, ${doiUrl})${suffix}. Clean medians exclude bounded/excluded milestones; intervals preserve source precision.`,
    bibtex:
      `@dataset{access_lag_atlas_${v.replace(/[.-]/g, "_")},\n` +
      `  title     = {Access Lag Atlas},\n` +
      `  author    = {${bundle.citation_authors.bibtex}},\n` +
      `  version   = {${v}},\n` +
      `  year      = {${year}},\n` +
      `  publisher = {Zenodo},\n` +
      `  doi       = {${bundle.doi}},\n` +
      `  url       = {${bundle.canonical_url}},\n` +
      `  note      = {Built ${built}; Repository: ${bundle.repo_url}; License: ${bundle.license}${suffix}}\n}`,
  };
  if (style !== "all" && style in cites) {
    return { dataset_version: v, style, citation: cites[style] };
  }
  return cites;
}

function envelope(
  bundle: AtlasBundle,
  query: Record<string, unknown>,
  payload: Record<string, unknown>,
  warnings: string[] = [],
  citeContext?: string
): Record<string, unknown> {
  return {
    dataset_version: bundle.dataset_version,
    license: bundle.license,
    epistemic_notice: EPISTEMIC_NOTICE,
    warnings,
    query,
    ...payload,
    citation: formatCitation(bundle, "all", query.tool === "query_lags" ? JSON.stringify(query) : citeContext),
  };
}

function jsonResponse(payload: unknown, status = 200, version = "", maxAge = 0): Response {
  const headers: Record<string, string> = {
    "Content-Type": "application/json; charset=utf-8",
    ...CORS_HEADERS,
  };
  if (version) headers["X-Atlas-Dataset-Version"] = version;
  if (maxAge > 0) headers["Cache-Control"] = `public, max-age=${maxAge}`;
  return new Response(JSON.stringify(payload), { status, headers });
}

function queryLags(bundle: AtlasBundle, args: Record<string, unknown>): Record<string, unknown> {
  const productById = new Map(bundle.tables.products.map((p) => [String(p.product_id), p]));
  const countryByIso = new Map(bundle.tables.countries.map((c) => [String(c.iso3), c]));
  const ctxByIso = new Map(bundle.tables.context_country.map((c) => [String(c.iso3), c]));

  const productId = args.product_id ? String(args.product_id) : null;
  const iso3 = args.iso3 ? String(args.iso3).toUpperCase() : null;
  const modality = args.modality ? String(args.modality) : null;
  const segment = args.segment ? String(args.segment) : null;
  const role = args.role ? String(args.role) : null;
  const m6Scope = args.m6_scope ? String(args.m6_scope) : null;
  const therapeuticArea = args.therapeutic_area ? String(args.therapeutic_area).toLowerCase() : null;
  const gaviPhase = args.gavi_transition_phase ? String(args.gavi_transition_phase) : null;
  const includeBounded = Boolean(args.include_bounded);
  const includeOpen = Boolean(args.include_open);
  const includeRows = args.include_rows !== false;
  const requestedLimit = Number(args.limit ?? 100);
  if (!Number.isInteger(requestedLimit)) {
    throw Object.assign(new Error("limit must be an integer"), { httpStatus: 400 });
  }
  const limit = Math.max(1, Math.min(requestedLimit, 500));

  const enriched: Row[] = bundle.tables.lags
    .map((l): Row => {
      const p = productById.get(String(l.product_id));
      const c = countryByIso.get(String(l.iso3));
      const ctx = ctxByIso.get(String(l.iso3));
      return {
        ...l,
        display_name: p?.display_name ?? "",
        therapeutic_area: p?.therapeutic_area ?? "",
        country_name: c?.name ?? "",
        world_bank_income_group: ctx?.world_bank_income_group ?? "",
        gavi_transition_phase: ctx?.gavi_transition_phase ?? "",
      };
    });
  const matchesPlace = (r: Row): boolean => {
    if (productId && r.product_id !== productId) return false;
    if (iso3 && r.iso3 !== iso3) return false;
    if (modality && r.modality !== modality) return false;
    if (segment && r.segment !== segment) return false;
    if (therapeuticArea && String(r.therapeutic_area).toLowerCase() !== therapeuticArea) return false;
    if (gaviPhase && r.gavi_transition_phase !== gaviPhase) return false;
    return true;
  };
  const matched = enriched.filter(
    (r) => matchesPlace(r) && (!role || r.role === role) && (!m6Scope || r.m6_scope === m6Scope)
  );

  const { summary, warnings } = summarizeLags(matched);
  if (role === "first_introduction") {
    // Waiting pairs carry role 'not_introduced', so the role filter hides them.
    const waiting = new Set(
      enriched
        .filter((r) => r.role === "not_introduced" && r.status === "open" && matchesPlace(r))
        .map((r) => `${r.product_id}|${r.iso3}`)
    ).size;
    summary.not_introduced_count = waiting;
    if (waiting > 0) {
      warnings.push(
        `${waiting} product-country pair(s) have not introduced the vaccine type yet; the median covers completed introductions only and understates the typical wait.`
      );
    }
  }
  const filtered = matched
    .filter((r) => {
      if (r.status === "computed" && !r.bound) return true;
      if (r.status === "computed" && r.bound) return includeBounded;
      if (r.status === "open") return includeOpen;
      return false;
    })
    .map((r) => ({ ...r, interval_months: [r.lag_low_months, r.lag_high_months] }));

  const returned = includeRows ? filtered.slice(0, limit) : [];
  const truncated = includeRows && filtered.length > limit;
  if (truncated) {
    warnings.push(`Row list truncated to limit=${limit} of ${filtered.length} matching display rows (summary reflects all rows).`);
  }

  return envelope(
    bundle,
    { tool: "query_lags", product_id: productId, iso3, modality, segment, role, m6_scope: m6Scope,
      therapeutic_area: therapeuticArea, gavi_transition_phase: gaviPhase, include_rows: includeRows,
      include_bounded: includeBounded, include_open: includeOpen, limit },
    { summary, returned_rows: returned.length, truncated, results: returned },
    warnings
  );
}

function getBottleneckBreakdown(bundle: AtlasBundle, args: Record<string, unknown>): Record<string, unknown> {
  const modality = args.modality ? String(args.modality) : null;
  const groupBy = String(args.group_by ?? "segment");
  const productId = args.product_id ? String(args.product_id) : null;
  const iso3 = args.iso3 ? String(args.iso3).toUpperCase() : null;
  const role = args.role ? String(args.role) : null;
  const m6Scope = args.m6_scope ? String(args.m6_scope) : null;
  const warnings: string[] = [];

  if (groupBy === "regulatory_pathway") {
    const m3s = bundle.tables.milestones.filter(
      (m) =>
        m.milestone_code === "M3" &&
        m.status === "found" &&
        (!modality || m.modality === modality) &&
        (!productId || m.product_id === productId) &&
        (!iso3 || m.iso3 === iso3)
    );
    const lagByKey = new Map(bundle.tables.lags.map((l) => [`${l.product_id}|${l.iso3}|${l.segment}`, l]));
    const groups = new Map<string, Row[]>();
    for (const m of m3s) {
      const key = `${m.modality}|${m.regulatory_pathway}`;
      const list = groups.get(key) ?? [];
      list.push(m);
      groups.set(key, list);
    }
    const breakdown = [...groups.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([key, grp]) => {
        const [mod, rp] = key.split("|");
        const bs = grp.map((m) => lagByKey.get(`${m.product_id}|${m.iso3}|B`)).filter((x): x is Row => Boolean(x));
        const as = grp.map((m) => lagByKey.get(`${m.product_id}|${m.iso3}|approval_to_registration`)).filter((x): x is Row => Boolean(x));
        const cleanB = bs.filter((r) => r.status === "computed" && !r.bound);
        const ubB = bs.filter((r) => r.status === "computed" && r.bound === "upper_bound");
        const cleanA = as.filter((r) => r.status === "computed" && !r.bound);
        const ubA = as.filter((r) => r.status === "computed" && r.bound === "upper_bound");
        return {
          modality: mod,
          regulatory_pathway: rp,
          found_registrations: grp.length,
          pq_to_reg_clean_pairs: cleanB.length,
          pq_to_reg_clean_median_low: medianRound(cleanB.map((r) => Number(r.lag_low_months))),
          pq_to_reg_clean_median_high: medianRound(cleanB.map((r) => Number(r.lag_high_months))),
          pq_to_reg_upper_bound_pairs: ubB.length,
          pq_to_reg_upper_bound_median_low: medianRound(ubB.map((r) => Number(r.lag_low_months))),
          approval_to_reg_clean_pairs: cleanA.length,
          approval_to_reg_clean_median_low: medianRound(cleanA.map((r) => Number(r.lag_low_months))),
          approval_to_reg_clean_median_high: medianRound(cleanA.map((r) => Number(r.lag_high_months))),
          approval_to_reg_upper_bound_pairs: ubA.length,
          approval_to_reg_upper_bound_median_low: medianRound(ubA.map((r) => Number(r.lag_low_months))),
        };
      });
    warnings.push("WHO CRP registrations carry upper_bound caveats and are reported separately from clean medians.");
    return envelope(bundle, { tool: "get_bottleneck_breakdown", modality, group_by: groupBy }, { breakdown }, warnings);
  }

  const productById = new Map(bundle.tables.products.map((p) => [String(p.product_id), p]));
  const countryByIso = new Map(bundle.tables.countries.map((c) => [String(c.iso3), c]));
  const m1ByPid = new Map(
    bundle.tables.milestones.filter((m) => !m.iso3 && m.milestone_code === "M1").map((m) => [String(m.product_id), String(m.date ?? "")])
  );
  const effRole = role ?? (modality === "vaccine" && (groupBy === "segment" || groupBy === "cohort") ? "first_introduction" : null);
  if (!role && effRole === "first_introduction") {
    warnings.push("Defaulted vaccine bottleneck filter to role='first_introduction'.");
  }

  const rows = bundle.tables.lags.filter((l) => {
    if (modality && l.modality !== modality) return false;
    if (productId && l.product_id !== productId) return false;
    if (iso3 && l.iso3 !== iso3) return false;
    if (effRole && l.role !== effRole) return false;
    if (m6Scope && l.m6_scope !== m6Scope) return false;
    return true;
  });

  // Compute share_of_total_after_pq matching AtlasClient
  const pairSegs = new Map<string, Record<string, Row>>();
  for (const r of rows) {
    const k = `${r.modality}|${r.product_id}|${r.iso3}`;
    const entry = pairSegs.get(k) ?? {};
    entry[String(r.segment)] = r;
    pairSegs.set(k, entry);
  }
  const postPqShares: Record<string, unknown> = {};
  for (const mod of ["vaccine", "medicine", "diagnostic", "biologic"]) {
    const sLo: number[] = [];
    const sHi: number[] = [];
    for (const [k, segs] of pairSegs.entries()) {
      if (!k.startsWith(`${mod}|`)) continue;
      const t = segs.Total;
      const a = segs.A;
      if (
        t &&
        a &&
        t.status === "computed" &&
        a.status === "computed" &&
        !t.bound &&
        !a.bound &&
        Number(t.lag_low_months) > 0 &&
        Number(t.lag_high_months) > 0
      ) {
        sLo.push(1.0 - Number(a.lag_high_months) / Number(t.lag_low_months));
        sHi.push(1.0 - Number(a.lag_low_months) / Number(t.lag_high_months));
      }
    }
    if (sLo.length > 0) {
      postPqShares[mod] = {
        pairs: sLo.length,
        median_share_after_pq_low: medianRound(sLo, 2),
        median_share_after_pq_high: medianRound(sHi, 2),
      };
    }
  }

  let target =
    groupBy === "segment"
      ? rows
      : groupBy === "m6_scope"
      ? rows.filter((r) => r.segment === "Total" && Boolean(r.m6_scope))
      : rows.filter((r) => r.segment === "Total");
  if (["segment", "country", "cohort"].includes(groupBy) && !m6Scope && !productId) {
    const scoped = headlineScope(target);
    target = scoped.rows;
    warnings.push(...scoped.warnings);
  } else if (!m6Scope && groupBy !== "m6_scope" && headlineScope(target).warnings.length > 0) {
    warnings.push(
      "Medicine/diagnostic/biologic medians here count every m6_scope, not national programmes only (DEC-2026-12-25-01, DEC-2026-12-28-04, DEC-2026-12-28-05); filter by m6_scope to compare with the headline."
    );
  }

  const grouped = new Map<string, Row[]>();
  for (const r of target) {
    let label = "";
    if (groupBy === "segment") label = String(r.segment);
    else if (groupBy === "product") label = `${r.product_id} (${productById.get(String(r.product_id))?.display_name ?? ""})`;
    else if (groupBy === "country") label = `${r.iso3} (${countryByIso.get(String(r.iso3))?.name ?? ""})`;
    else if (groupBy === "cohort") label = (m1ByPid.get(String(r.product_id)) || "unknown").slice(0, 4);
    else if (groupBy === "m6_scope") label = String(r.m6_scope);
    else throw Object.assign(new Error(`Unsupported group_by='${groupBy}'`), { httpStatus: 400 });
    const k = `${r.modality}|${label}`;
    const arr = grouped.get(k) ?? [];
    arr.push(r);
    grouped.set(k, arr);
  }

  const breakdown = [...grouped.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([k, grpRows]) => {
      const [mod, grpLabel] = k.split("|");
      const { summary: s } = summarizeLags(grpRows);
      return {
        modality: mod,
        group: grpLabel,
        clean_pairs: s.clean_pairs,
        small_n_warning: Number(s.clean_pairs) > 0 && Number(s.clean_pairs) < 5,
        median_low_months: s.median_low_months,
        median_high_months: s.median_high_months,
        shortest_low_months: s.shortest_low_months,
        longest_high_months: s.longest_high_months,
        negative_clean_count: s.negative_clean_count,
        bounded_or_excluded_count: s.bounded_or_excluded_count,
        bound_breakdown: s.bound_breakdown,
        open_count: s.open_count,
      };
    });

  return envelope(
    bundle,
    { tool: "get_bottleneck_breakdown", modality, group_by: groupBy },
    { share_of_total_after_pq: postPqShares, breakdown },
    warnings
  );
}

function traceProvenance(bundle: AtlasBundle, productId: string, milestoneCode: string, iso3 = ""): Record<string, unknown> {
  const code = milestoneCode.toUpperCase();
  const iso = code === "M1" || code === "M2" ? "" : iso3.toUpperCase();
  const m = bundle.tables.milestones.find(
    (r) => r.product_id === productId && String(r.iso3 || "") === iso && r.milestone_code === code
  );
  if (!m) {
    throw Object.assign(new Error(`No milestone found for (${productId}, ${iso}, ${code}).`), { httpStatus: 404 });
  }
  const src = bundle.tables.sources.find((s) => s.source_id === m.source_id);
  const prod = bundle.tables.products.find((p) => p.product_id === productId);
  const ctry = bundle.tables.countries.find((c) => c.iso3 === iso);
  const caveats = bundle.tables.caveats
    .filter((cv) => cv.product_id === productId && String(cv.iso3 || "") === iso && cv.milestone_code === code)
    .map((cv) => ({ caveat: cv.caveat, segments: cv.segments, reason: cv.reason }));

  const warnings: string[] = [];
  if (caveats.length > 0) {
    warnings.push(`This milestone carries ${caveats.length} formal caveat(s): ${JSON.stringify(caveats.map((c) => c.caveat))}.`);
  }

  return envelope(
    bundle,
    { tool: "trace_provenance", product_id: productId, iso3: iso, milestone_code: code },
    {
      milestone: {
        ...m,
        display_name: prod?.display_name ?? "",
        country_name: ctry?.name ?? "",
        publisher: src?.publisher ?? "",
        source_title: src?.title ?? "",
        source_url: src?.url ?? "",
        retrieved_on: src?.retrieved_on ?? "",
        archived_copy: src?.archived_copy ?? "",
        archive_status: src?.archive_status ?? "",
        source_sha256: src?.sha256 ?? m.source_sha256 ?? "",
      },
      caveats,
    },
    warnings,
    `provenance(${productId}/${iso || "global"}/${code})`
  );
}

function getProductDossier(bundle: AtlasBundle, productId: string): Record<string, unknown> {
  const product = bundle.tables.products.find((p) => p.product_id === productId);
  if (!product) {
    throw Object.assign(new Error(`Unknown product_id '${productId}'.`), { httpStatus: 404 });
  }
  const countryByIso = new Map(bundle.tables.countries.map((c) => [String(c.iso3), c]));
  const totalLags = bundle.tables.lags.filter((l) => l.product_id === productId && l.segment === "Total");
  const { summary, warnings } = summarizeLags(totalLags);
  const globalMs = bundle.tables.milestones.filter((m) => m.product_id === productId && !m.iso3);
  const countryMs = bundle.tables.milestones.filter((m) => m.product_id === productId && Boolean(m.iso3));
  const prices = bundle.tables.lag_prices.filter((p) => p.product_id === productId);
  const annualPrices = bundle.tables.prices_annual.filter(
    (p) => p.product_id === productId && p.scope !== "global_fund_country"
  );

  const byCountry = new Map<string, { iso3: string; role: string; milestones: Record<string, unknown> }>();
  for (const m of countryMs) {
    const iso = String(m.iso3);
    const entry = byCountry.get(iso) ?? { iso3: iso, role: String(m.role ?? ""), milestones: {} };
    entry.milestones[String(m.milestone_code)] = {
      date: m.date,
      date_precision: m.date_precision,
      status: m.status,
      confidence: m.confidence,
      m6_scope: m.m6_scope,
      regulatory_pathway: m.regulatory_pathway,
      source_id: m.source_id,
    };
    byCountry.set(iso, entry);
  }
  const lagByIso = new Map(totalLags.map((l) => [String(l.iso3), l]));
  const priceByIso = new Map(prices.map((p) => [String(p.iso3), p]));
  const countryTimelines = [...byCountry.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([iso, entry]) => {
      const lg = lagByIso.get(iso);
      const pr = priceByIso.get(iso);
      return {
        iso3: iso,
        country_name: countryByIso.get(iso)?.name ?? "",
        role: entry.role,
        milestones: entry.milestones,
        total_lag: {
          interval_months: [lg?.lag_low_months ?? null, lg?.lag_high_months ?? null],
          status: lg?.status ?? "",
          bound: lg?.bound ?? "",
          caveats: lg?.caveats ?? "",
        },
        pricing: {
          first_delivery_price_low: pr?.first_delivery_price_low ?? null,
          first_delivery_price_high: pr?.first_delivery_price_high ?? null,
          first_delivery_currency: pr?.first_delivery_currency ?? "",
          latest_year: pr?.latest_year ?? null,
          latest_price_low: pr?.latest_price_low ?? null,
          latest_price_high: pr?.latest_price_high ?? null,
          latest_currency: pr?.latest_currency ?? "",
          cost_per_person_first_usd: pr?.cost_per_person_first_usd ?? null,
          cost_per_person_latest_usd: pr?.cost_per_person_latest_usd ?? null,
        },
      };
    });

  return envelope(
    bundle,
    { tool: "get_product_dossier", product_id: productId },
    {
      product,
      global_milestones: globalMs,
      total_lag_summary: summary,
      country_timelines: countryTimelines,
      country_milestones: countryMs,
      lag_prices: prices,
      reference_annual_prices: annualPrices,
    },
    warnings,
    `product_dossier(${productId})`
  );
}

function getCountryDossier(bundle: AtlasBundle, iso3: string): Record<string, unknown> {
  const iso = iso3.toUpperCase();
  const country = bundle.tables.countries.find((c) => c.iso3 === iso);
  if (!country) {
    throw Object.assign(new Error(`Unknown iso3 '${iso}'.`), { httpStatus: 404 });
  }
  const productById = new Map(bundle.tables.products.map((p) => [String(p.product_id), p]));
  const context = bundle.tables.context_country.find((c) => c.iso3 === iso) ?? null;
  const totalLags = bundle.tables.lags.filter((l) => l.iso3 === iso && l.segment === "Total");
  const m3Map = new Map(
    bundle.tables.milestones
      .filter((m) => m.iso3 === iso && m.milestone_code === "M3")
      .map((m) => [
        String(m.product_id),
        {
          product_id: m.product_id,
          date: m.date,
          date_precision: m.date_precision,
          status: m.status,
          regulatory_pathway: m.regulatory_pathway,
          confidence: m.confidence,
        },
      ])
  );
  const priceByPid = new Map(bundle.tables.lag_prices.filter((p) => p.iso3 === iso).map((p) => [String(p.product_id), p]));

  const vax = summarizeLags(totalLags.filter((l) => l.modality === "vaccine" && l.role === "first_introduction"));
  const medLags = headlineScope(totalLags.filter((l) => l.modality === "medicine"));
  const med = summarizeLags(medLags.rows);
  const dx = summarizeLags(totalLags.filter((l) => l.modality === "diagnostic"));
  const bioReg = summarizeLags(
    bundle.tables.lags.filter((l) => l.iso3 === iso && l.modality === "biologic" && l.segment === "approval_to_registration")
  );

  const productsView = totalLags.map((r) => {
    const pid = String(r.product_id);
    const prod = productById.get(pid);
    const pr = priceByPid.get(pid);
    return {
      product_id: pid,
      display_name: prod?.display_name ?? pid,
      modality: r.modality,
      therapeutic_area: prod?.therapeutic_area ?? "",
      role: r.role,
      m6_scope: r.m6_scope,
      m3: m3Map.get(pid) ?? {},
      total_lag_months: [r.lag_low_months, r.lag_high_months],
      total_lag_status: r.status,
      total_lag_bound: r.bound,
      first_delivery_price_low: pr?.first_delivery_price_low ?? null,
      first_delivery_currency: pr?.first_delivery_currency ?? "",
      latest_price_low: pr?.latest_price_low ?? null,
      latest_currency: pr?.latest_currency ?? "",
    };
  });

  return envelope(
    bundle,
    { tool: "get_country_dossier", iso3: iso },
    {
      country,
      investment_context: context,
      vaccine_first_intro_summary: vax.summary,
      medicine_total_lag_summary: med.summary,
      diagnostic_total_lag_summary: dx.summary,
      biologic_registration_lag_summary: bioReg.summary,
      products: productsView,
      total_lags: totalLags,
    },
    [
      ...vax.warnings.map((w) => `[vaccine] ${w}`),
      ...[...medLags.warnings, ...med.warnings].map((w) => `[medicine] ${w}`),
      ...dx.warnings.map((w) => `[diagnostic] ${w}`),
      ...bioReg.warnings.map((w) => `[biologic] ${w}`),
    ],
    `country_dossier(${iso})`
  );
}

function getPriceVsLag(bundle: AtlasBundle, args: Record<string, unknown>): Record<string, unknown> {
  const productId = args.product_id ? String(args.product_id) : null;
  const iso3 = args.iso3 ? String(args.iso3).toUpperCase() : null;
  const modality = args.modality ? String(args.modality) : null;

  const rows = bundle.tables.lag_prices.filter((r) => {
    if (productId && r.product_id !== productId) return false;
    if (iso3 && r.iso3 !== iso3) return false;
    if (modality && r.modality !== modality) return false;
    return true;
  });
  const annual = bundle.tables.prices_annual.filter((r) => {
    if (productId && r.product_id !== productId) return false;
    if (modality && r.modality !== modality) return false;
    if (iso3 && r.iso3 !== iso3 && r.iso3 !== "") return false;
    return true;
  });
  return envelope(
    bundle,
    { tool: "get_price_vs_lag", product_id: productId, iso3, modality },
    {
      priced_pairs: rows.filter((r) => r.first_delivery_price_low !== null && r.first_delivery_price_low !== "").length,
      total_pairs: rows.length,
      pair_lag_prices: rows,
      annual_price_series: annual,
    },
    [
      "Prices are nominal in original published currency (USD or EUR; never FX-converted).",
      "Medicine and diagnostic prices reflect Global Fund PQR deliveries only; vaccine prices are UNICEF Gavi FCA awards.",
    ],
    `price_vs_lag(product=${productId}, iso3=${iso3}, modality=${modality})`
  );
}

function getMethodology(bundle: AtlasBundle, topic?: string): Record<string, unknown> {
  let decisions = bundle.tables.decisions;
  if (topic) {
    const t = topic.toLowerCase();
    decisions = decisions.filter((d) =>
      `${d.scope ?? ""} ${d.title ?? ""} ${d.rule ?? ""}`.toLowerCase().includes(t)
    );
  }
  return envelope(
    bundle,
    { tool: "get_methodology", topic: topic ?? null },
    {
      methodology: METHODOLOGY_SECTIONS,
      ratified_decisions: decisions.filter((d) => d.status === "ratified"),
      proposed_decisions: decisions.filter((d) => d.status === "proposed"),
    },
    [],
    "Methodology & ADRs"
  );
}

function materializeViewOrTable(bundle: AtlasBundle, name: string): Row[] {
  const key = name.toLowerCase();
  if (key in bundle.tables) {
    return (bundle.tables as Record<string, Row[]>)[key];
  }
  const prodById = new Map(bundle.tables.products.map((p) => [String(p.product_id), p]));
  const ctryByIso = new Map(bundle.tables.countries.map((c) => [String(c.iso3), c]));
  const srcById = new Map(bundle.tables.sources.map((s) => [String(s.source_id), s]));
  const ctxByIso = new Map(bundle.tables.context_country.map((c) => [String(c.iso3), c]));

  if (key === "v_clean_lags") {
    return bundle.tables.lags
      .filter((l) => l.status === "computed" && !l.bound)
      .map((l) => ({
        ...l,
        display_name: prodById.get(String(l.product_id))?.display_name ?? "",
        therapeutic_area: prodById.get(String(l.product_id))?.therapeutic_area ?? "",
        country_name: ctryByIso.get(String(l.iso3))?.name ?? "",
      }));
  }
  if (key === "v_bounded_or_excluded_lags") {
    return bundle.tables.lags
      .filter((l) => l.status === "computed" && Boolean(l.bound))
      .map((l) => ({
        ...l,
        display_name: prodById.get(String(l.product_id))?.display_name ?? "",
        therapeutic_area: prodById.get(String(l.product_id))?.therapeutic_area ?? "",
        country_name: ctryByIso.get(String(l.iso3))?.name ?? "",
      }));
  }
  if (key === "v_open_lags") {
    return bundle.tables.lags
      .filter((l) => l.status === "open")
      .map((l) => ({
        ...l,
        display_name: prodById.get(String(l.product_id))?.display_name ?? "",
        therapeutic_area: prodById.get(String(l.product_id))?.therapeutic_area ?? "",
        country_name: ctryByIso.get(String(l.iso3))?.name ?? "",
      }));
  }
  if (key === "v_milestone_provenance") {
    return bundle.tables.milestones.map((m) => {
      const p = prodById.get(String(m.product_id));
      const c = ctryByIso.get(String(m.iso3));
      const s = srcById.get(String(m.source_id));
      return {
        product_id: m.product_id,
        display_name: p?.display_name ?? "",
        modality: m.modality,
        iso3: m.iso3,
        country_name: c?.name ?? "",
        milestone_code: m.milestone_code,
        date: m.date,
        date_precision: m.date_precision,
        status: m.status,
        confidence: m.confidence,
        role: m.role,
        m6_scope: m.m6_scope,
        regulatory_pathway: m.regulatory_pathway,
        evidence: m.evidence,
        source_id: m.source_id,
        publisher: s?.publisher ?? "",
        source_title: s?.title ?? "",
        source_url: s?.url ?? "",
        retrieved_on: s?.retrieved_on ?? "",
        archived_copy: s?.archived_copy ?? "",
        archive_status: s?.archive_status ?? "",
        source_sha256: s?.sha256 ?? m.source_sha256 ?? "",
        notes: m.notes,
      };
    });
  }
  if (key === "v_price_vs_lag") {
    return bundle.tables.lag_prices.map((lp) => {
      const p = prodById.get(String(lp.product_id));
      const ctx = ctxByIso.get(String(lp.iso3));
      return {
        ...lp,
        display_name: p?.display_name ?? "",
        therapeutic_area: p?.therapeutic_area ?? "",
        country_name: ctx?.country_name ?? "",
        world_bank_income_group: ctx?.world_bank_income_group ?? "",
        gni_per_capita_usd: ctx?.gni_per_capita_usd ?? null,
        population_total: ctx?.population_total ?? null,
        population_0_14: ctx?.population_0_14 ?? null,
        gavi_transition_phase: ctx?.gavi_transition_phase ?? "",
      };
    });
  }
  if (key === "v_regulatory_pathways") {
    const lagByKey = new Map(bundle.tables.lags.map((l) => [`${l.product_id}|${l.iso3}|${l.segment}`, l]));
    return bundle.tables.milestones
      .filter((m) => m.milestone_code === "M3" && m.status === "found")
      .map((m) => {
        const p = prodById.get(String(m.product_id));
        const c = ctryByIso.get(String(m.iso3));
        const lb = lagByKey.get(`${m.product_id}|${m.iso3}|B`);
        const la = lagByKey.get(`${m.product_id}|${m.iso3}|approval_to_registration`);
        return {
          product_id: m.product_id,
          display_name: p?.display_name ?? "",
          modality: m.modality,
          iso3: m.iso3,
          country_name: c?.name ?? "",
          m3_date: m.date,
          m3_precision: m.date_precision,
          regulatory_pathway: m.regulatory_pathway,
          confidence: m.confidence,
          pq_to_reg_low_months: lb?.lag_low_months ?? null,
          pq_to_reg_high_months: lb?.lag_high_months ?? null,
          pq_to_reg_bound: lb?.bound ?? "",
          approval_to_reg_low_months: la?.lag_low_months ?? null,
          approval_to_reg_high_months: la?.lag_high_months ?? null,
          approval_to_reg_bound: la?.bound ?? "",
        };
      });
  }
  throw new Error(`Unknown table or epistemic view: '${name}'`);
}

const UNSUPPORTED_SQL = "Complex SQL requires DuckDB-WASM in /sql or local `python3 -m atlas mcp`.";

/** Refuse a column that the table does not have: a blank in its place would look like an answer. */
function requireColumn(rows: Row[], column: string): string {
  if (rows.length && !Object.hasOwn(rows[0], column)) throw new Error(UNSUPPORTED_SQL);
  return column;
}

/** Filter on simple conditions joined by AND. All of them are read first, so none is silently ignored. */
function evalSimpleWhere(rows: Row[], whereClause: string): Row[] {
  if (!whereClause.trim()) return rows;
  const tests = whereClause.split(/\s+AND\s+/i).map((cond): ((row: Row) => boolean) => {
    const c = cond.trim().replace(/^\(+|\)+$/g, "");
    const compare = c.match(/^([a-zA-Z0-9_]+)\s*(!?=)\s*'([^']*)'$/);
    if (compare) {
      const column = requireColumn(rows, compare[1]);
      return (row) => (String(row[column] ?? "") === compare[3]) === (compare[2] === "=");
    }
    const blank = c.match(/^([a-zA-Z0-9_]+)\s+IS\s+(NOT\s+)?NULL$/i);
    if (blank) {
      const column = requireColumn(rows, blank[1]);
      return (row) => (row[column] === null || row[column] === "") === !blank[2];
    }
    throw new Error(UNSUPPORTED_SQL);
  });
  return rows.filter((row) => tests.every((test) => test(row)));
}

// Limits on run_sql, which anyone can call. Node cannot interrupt a running SQLite query, so each one
// runs in a helper process that is ended when it takes too long or uses too much memory.
const SQL_TIME_LIMIT_MS = 5_000;
const SQL_MEMORY_LIMIT_MB = 256;
const SQL_RESULT_LIMIT_MB = 2;
const MAX_BATCH_MESSAGES = 20;
const SQL_TIME_MESSAGE = `The query was stopped. SQL in one request may run for ${SQL_TIME_LIMIT_MS / 1000} seconds in all. Filter the rows or join fewer tables.`;
const SQL_MEMORY_MESSAGE = `The query was stopped because it used more than ${SQL_MEMORY_LIMIT_MB} MB of memory. Filter the rows or join fewer tables.`;

// Reads one query from standard input and answers in JSON. MEDIAN and ROUND_EVEN match DuckDB, so a
// published query gives the same answer in both. Temporary data stays in memory, where it is limited.
const SQL_HELPER = `
const { DatabaseSync } = require("node:sqlite");
let input = "";
process.stdin.setEncoding("utf8").on("data", (part) => { input += part; }).on("end", () => {
  let answer;
  try {
    const { file, sql, limit, maxLength } = JSON.parse(input);
    const db = new DatabaseSync(file, { readOnly: true });
    db.exec("PRAGMA temp_store = MEMORY");
    db.aggregate?.("median", {
      start: () => [],
      step: (seen, value) => { if (value !== null) seen.push(value); return seen; },
      result: (seen) => {
        if (seen.length === 0) return null;
        seen.sort((a, b) => a - b);
        const mid = Math.floor(seen.length / 2);
        return seen.length % 2 === 1 ? seen[mid] : (seen[mid - 1] + seen[mid]) / 2;
      },
    });
    db.function("round_even", { deterministic: true }, (value, digits) => {
      if (value === null) return null;
      const d = Number(digits);
      if (d === 1 && Number.isInteger(value * 4) && !Number.isInteger(value * 2)) {
        const below = Math.floor(value * 10);
        return (below % 2 === 0 ? below : below + 1) / 10;
      }
      return Number(Number(value).toFixed(d));
    });
    const rows = [];
    let truncated = false;
    for (const row of db.prepare(sql).iterate()) {
      if (rows.length === limit) { truncated = true; break; }
      rows.push(row);
    }
    answer = JSON.stringify({ rows, truncated });
    if (answer.length > maxLength) throw new Error("The result is larger than " + maxLength / 1e6 + " MB. Select fewer rows or columns.");
  } catch (err) {
    answer = JSON.stringify({ error: err.message });
  }
  process.stdout.write(answer);
});
`;

interface SqlAnswer {
  rows: Row[];
  truncated: boolean;
}

/** Resolves to null when the helper cannot start or has no SQLite, so the caller can use its fallback. */
function runSqlHelper(file: string, sql: string, limit: number, timeLimitMs: number): Promise<SqlAnswer | null> {
  return new Promise((resolve, reject) => {
    let stopped = "";
    const helper = execFile(
      process.execPath,
      ["--no-warnings", `--max-old-space-size=${SQL_MEMORY_LIMIT_MB / 2}`, "-e", SQL_HELPER],
      { env: { ...process.env, NODE_OPTIONS: "" }, maxBuffer: SQL_RESULT_LIMIT_MB * 4e6 },
      (err, stdout) => {
        clearTimeout(timer);
        clearInterval(memoryCheck);
        if (stopped || err?.signal) return reject(new Error(stopped || SQL_MEMORY_MESSAGE));
        if (err) return resolve(null);
        const answer = JSON.parse(stdout) as SqlAnswer & { error?: string };
        if (answer.error) return reject(new Error(answer.error));
        resolve(answer);
      }
    );
    const stop = (why: string): void => {
      stopped = why;
      helper.kill("SIGKILL");
    };
    const timer = setTimeout(() => stop(SQL_TIME_MESSAGE), timeLimitMs);
    const memoryCheck = setInterval(() => {
      try {
        const status = fs.readFileSync(`/proc/${helper.pid}/status`, "utf-8");
        if (Number(status.match(/VmRSS:\s+(\d+) kB/)?.[1] ?? 0) > SQL_MEMORY_LIMIT_MB * 1000) stop(SQL_MEMORY_MESSAGE);
      } catch {
        // The helper has ended, or this is not Linux.
      }
    }, 20);
    helper.stdin?.on("error", () => {}); // The helper may end before it has read the query.
    helper.stdin?.end(JSON.stringify({ file, sql, limit, maxLength: SQL_RESULT_LIMIT_MB * 1e6 }));
  });
}

async function runReadOnlySql(
  bundle: AtlasBundle,
  sqlRaw: string,
  limitRaw: unknown,
  sqlTime: { leftMs: number }
): Promise<Record<string, unknown>> {
  const cleaned = String(sqlRaw ?? "").trim().replace(/;+$/, "").trim();
  if (!cleaned) throw new Error("Empty SQL query.");
  if (cleaned.includes(";")) throw new Error("Multiple SQL statements are not allowed.");
  if (!/^(SELECT|WITH)\b/i.test(cleaned)) {
    throw new Error("Only read-only SELECT or WITH statements are permitted.");
  }
  if (/\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX)\b/i.test(cleaned)) {
    throw new Error("Disallowed SQL keyword in read-only query.");
  }
  const limit = Math.max(1, Math.min(Math.floor(Number(limitRaw)) || 200, 500));

  // Primary engine: Node's built-in read-only SQLite over bundled dist/atlas.sqlite, in a helper process
  const sqlitePath = resolveBundledPath("dist/atlas.sqlite", "atlas.sqlite");
  if (sqlitePath) {
    if (sqlTime.leftMs <= 0) throw new Error(SQL_TIME_MESSAGE);
    const started = Date.now();
    try {
      const answer = await runSqlHelper(sqlitePath, cleaned, limit, sqlTime.leftMs);
      if (answer) {
        const { rows: results, truncated } = answer;
        const warnings = truncated ? [`Result set truncated to limit=${limit} rows.`] : [];
        return envelope(bundle, { tool: "run_sql", sql: cleaned, limit }, { row_count: results.length, truncated, results }, warnings, "custom_sql_query");
      }
    } finally {
      sqlTime.leftMs -= Date.now() - started;
    }
  }

  // Fallback in-memory evaluator for SELECT 1, COUNT(*), and single-table/view filters
  if (/^SELECT\s+1(?:\s+AS\s+([a-zA-Z0-9_]+))?$/i.test(cleaned)) {
    const alias = cleaned.match(/AS\s+([a-zA-Z0-9_]+)$/i)?.[1] ?? "1";
    return envelope(bundle, { tool: "run_sql", sql: cleaned, limit }, { row_count: 1, truncated: false, results: [{ [alias]: 1 }] }, [], "custom_sql_query");
  }
  const countMatch = cleaned.match(/^SELECT\s+COUNT\(\*\)(?:\s+AS\s+([a-zA-Z0-9_]+))?\s+FROM\s+([a-zA-Z0-9_]+)(?:\s+WHERE\s+(.+))?$/i);
  if (countMatch) {
    const alias = countMatch[1] || "count";
    const rows = evalSimpleWhere(materializeViewOrTable(bundle, countMatch[2]), countMatch[3] || "");
    return envelope(bundle, { tool: "run_sql", sql: cleaned, limit }, { row_count: 1, truncated: false, results: [{ [alias]: rows.length }] }, [], "custom_sql_query");
  }
  const selMatch = cleaned.match(/^SELECT\s+(.+?)\s+FROM\s+([a-zA-Z0-9_]+)(?:\s+WHERE\s+(.+?))?(?:\s+LIMIT\s+(\d+))?$/i);
  if (selMatch) {
    const colsRaw = selMatch[1].trim();
    const effLim = selMatch[4] ? Math.min(limit, Number(selMatch[4])) : limit;
    const rows = evalSimpleWhere(materializeViewOrTable(bundle, selMatch[2]), selMatch[3] || "");
    const columns = colsRaw === "*" ? [] : colsRaw.split(",").map((x) => requireColumn(rows, x.trim()));
    const projected =
      colsRaw === "*"
        ? rows.slice(0, effLim)
        : rows.slice(0, effLim).map((r) => {
            const out: Row = {};
            for (const c of columns) out[c] = r[c] ?? null;
            return out;
          });
    return envelope(bundle, { tool: "run_sql", sql: cleaned, limit }, { row_count: projected.length, truncated: rows.length > effLim, results: projected }, [], "custom_sql_query");
  }
  throw new Error(UNSUPPORTED_SQL);
}

const MCP_RESOURCES = [
  { uri: "atlas://methodology", name: "METHODOLOGY.md", description: "Epistemic constitution, M1-M6 definitions, register forensics, and bound rules.", mimeType: "text/markdown" },
  { uri: "atlas://decisions", name: "DECISIONS.jsonl", description: "Append-only Architecture and Methodological Decision Records (ADRs).", mimeType: "application/x-ndjson" },
  { uri: "atlas://manifest", name: "release_manifest.json", description: "SHA-256 inventory of all compiled distribution artifacts.", mimeType: "application/json" },
  { uri: "atlas://llms.txt", name: "llms.txt", description: "Concise AI-agent discovery file and anti-hallucination rules.", mimeType: "text/plain" },
  { uri: "atlas://llms-full.txt", name: "llms-full.txt", description: "Complete machine-readable Atlas manual with schemas, ADRs, and benchmarks.", mimeType: "text/plain" },
  { uri: "atlas://openapi.json", name: "openapi.json", description: "OpenAPI 3.1.0 specification for REST and MCP endpoints.", mimeType: "application/json" },
];

async function readMcpResource(bundle: AtlasBundle, origin: string, uri: string): Promise<Record<string, unknown>> {
  const spec: Record<string, { files: string[]; webPath?: string; mime: string }> = {
    "atlas://methodology": { files: ["METHODOLOGY.md"], mime: "text/markdown" },
    "atlas://decisions": { files: ["DECISIONS.jsonl"], mime: "application/x-ndjson" },
    "atlas://manifest": { files: ["dist/release_manifest.json", "release_manifest.json"], webPath: "/release_manifest.json", mime: "application/json" },
    "atlas://llms.txt": { files: ["dist/llms.txt", "llms.txt"], webPath: "/llms.txt", mime: "text/plain" },
    "atlas://llms-full.txt": { files: ["dist/llms-full.txt", "llms-full.txt"], webPath: "/llms-full.txt", mime: "text/plain" },
    "atlas://openapi.json": { files: ["dist/openapi.json", "openapi.json"], webPath: "/openapi.json", mime: "application/json" },
  };
  const entry = spec[uri];
  if (!entry) {
    throw Object.assign(new Error(`Unknown resource URI: '${uri}'`), { rpcCode: -32602 });
  }
  const local = resolveBundledPath(...entry.files);
  if (local) {
    return { contents: [{ uri, mimeType: entry.mime, text: fs.readFileSync(local, "utf-8") }] };
  }
  if (uri === "atlas://decisions") {
    const ndjson = bundle.tables.decisions.map((d) => JSON.stringify(d)).join("\n") + "\n";
    return { contents: [{ uri, mimeType: entry.mime, text: ndjson }] };
  }
  if (uri === "atlas://methodology") {
    return { contents: [{ uri, mimeType: entry.mime, text: JSON.stringify(METHODOLOGY_SECTIONS, null, 2) }] };
  }
  if (entry.webPath) {
    const res = await fetch(`${origin}${entry.webPath}`);
    if (res.ok) {
      return { contents: [{ uri, mimeType: entry.mime, text: await res.text() }] };
    }
  }
  throw new Error(`Resource unavailable: ${uri}`);
}

const MODALITY_ENUM = ["vaccine", "medicine", "diagnostic", "biologic"];

const MCP_TOOLS = [
  { name: "get_methodology", description: "Return epistemic rules and ratified ADRs from DECISIONS.jsonl.", inputSchema: { type: "object", properties: { topic: { type: "string" } } } },
  {
    name: "query_lags",
    description: "Query interval access lags across vaccines, medicines, diagnostics, and biologics with clean vs. bounded separation.",
    inputSchema: {
      type: "object",
      properties: {
        product_id: { type: "string" },
        iso3: { type: "string" },
        modality: { type: "string", enum: MODALITY_ENUM },
        segment: { type: "string" },
        role: { type: "string" },
        m6_scope: { type: "string" },
        therapeutic_area: { type: "string" },
        gavi_transition_phase: { type: "string", enum: ["initial_self_financing", "preparatory_transition", "accelerated_transition", "not_eligible"] },
        include_bounded: { type: "boolean" },
        include_open: { type: "boolean" },
        include_rows: { type: "boolean" },
        limit: { type: "integer" },
      },
    },
  },
  {
    name: "get_bottleneck_breakdown",
    description: "Bottleneck attribution by segment, product, country, cohort, m6_scope, or regulatory_pathway. Medicine medians by segment, country or cohort count national programmes only unless m6_scope or product_id is given.",
    inputSchema: { type: "object", properties: { modality: { type: "string", enum: MODALITY_ENUM }, group_by: { type: "string" }, product_id: { type: "string" }, iso3: { type: "string" }, role: { type: "string" }, m6_scope: { type: "string" } } },
  },
  { name: "get_product_dossier", description: "Full M1-M6 dossier, lag summary, and pricing for one product.", inputSchema: { type: "object", required: ["product_id"], properties: { product_id: { type: "string" } } } },
  { name: "get_country_dossier", description: "Country regulator profile, World Bank/Gavi context, and the lags of all tracked products across 4 modalities.", inputSchema: { type: "object", required: ["iso3"], properties: { iso3: { type: "string" } } } },
  { name: "get_price_vs_lag", description: "Annual UNICEF/Global Fund unit prices paired with access lags.", inputSchema: { type: "object", properties: { product_id: { type: "string" }, iso3: { type: "string" }, modality: { type: "string", enum: MODALITY_ENUM } } } },
  { name: "trace_provenance", description: "Exact verbatim quote, source URL, and SHA-256 hash for a milestone.", inputSchema: { type: "object", required: ["product_id", "milestone_code"], properties: { product_id: { type: "string" }, milestone_code: { type: "string" }, iso3: { type: "string" } } } },
  { name: "format_citation", description: "Generate build-aware APA, Lancet/Nature, BibTeX, or investment-memo citations.", inputSchema: { type: "object", properties: { style: { type: "string" }, context: { type: "string" } } } },
  { name: "run_sql", description: "Execute a read-only SELECT/WITH SQL query against the compiled SQLite database (12 tables + 6 epistemic views). A query may run for 5 seconds and return 500 rows. MEDIAN(x) and ROUND_EVEN(x, digits) are available.", inputSchema: { type: "object", required: ["sql"], properties: { sql: { type: "string" }, limit: { type: "integer" } } } },
];

// The packaged OpenAPI file carries the same self-contained schemas as Python MCP.
function toolsWithOutputs() {
  const file = resolveBundledPath("dist/openapi.json", "openapi.json");
  if (!file) return MCP_TOOLS;
  const schemas = JSON.parse(fs.readFileSync(file, "utf8")).components.schemas;
  return MCP_TOOLS.map((tool) => schemas[tool.name]
    ? { ...tool, outputSchema: schemas[tool.name] } : tool);
}

async function dispatchMcpRpc(
  bundle: AtlasBundle,
  origin: string,
  msg: Record<string, unknown>,
  sqlTime: { leftMs: number }
): Promise<Record<string, unknown> | null> {
  const id = msg.id ?? null;
  const method = String(msg.method ?? "");
  const params = (msg.params ?? {}) as Record<string, unknown>;
  if (msg.id === undefined && method.startsWith("notifications/")) return null;

  if (method === "initialize") {
    return {
      jsonrpc: "2.0",
      id,
      result: {
        protocolVersion: "2025-03-26",
        capabilities: {
          tools: { listChanged: false },
          resources: { subscribe: false, listChanged: false },
        },
        serverInfo: { name: "access-lag-atlas-mcp", version: bundle.engine_version },
        instructions:
          "Access Lag Atlas epistemic MCP server. Never average or pool bounded/excluded lags into clean medians; always report [low, high] month intervals, m6_scope, and SHA-256 provenance from trace_provenance.",
      },
    };
  }
  if (method === "ping") return { jsonrpc: "2.0", id, result: {} };
  if (method === "tools/list") return { jsonrpc: "2.0", id, result: { tools: toolsWithOutputs() } };
  if (method === "resources/list") return { jsonrpc: "2.0", id, result: { resources: MCP_RESOURCES } };
  if (method === "resources/read") {
    const uri = String(params.uri ?? "");
    if (!uri) {
      return { jsonrpc: "2.0", id, error: { code: -32602, message: "Missing required param: uri" } };
    }
    try {
      const resPayload = await readMcpResource(bundle, origin, uri);
      return { jsonrpc: "2.0", id, result: resPayload };
    } catch (err) {
      const code = (err as { rpcCode?: number })?.rpcCode ?? -32603;
      return { jsonrpc: "2.0", id, error: { code, message: err instanceof Error ? err.message : String(err) } };
    }
  }
  if (method === "tools/call") {
    const name = String(params.name ?? "");
    const args = (params.arguments ?? {}) as Record<string, unknown>;
    try {
      let payload: Record<string, unknown>;
      if (name === "get_methodology") payload = getMethodology(bundle, args.topic ? String(args.topic) : undefined);
      else if (name === "query_lags") payload = queryLags(bundle, args);
      else if (name === "get_bottleneck_breakdown") payload = getBottleneckBreakdown(bundle, args);
      else if (name === "get_product_dossier") payload = getProductDossier(bundle, String(args.product_id ?? ""));
      else if (name === "get_country_dossier") payload = getCountryDossier(bundle, String(args.iso3 ?? ""));
      else if (name === "get_price_vs_lag") payload = getPriceVsLag(bundle, args);
      else if (name === "trace_provenance") payload = traceProvenance(bundle, String(args.product_id ?? ""), String(args.milestone_code ?? ""), String(args.iso3 ?? ""));
      else if (name === "format_citation") payload = formatCitation(bundle, String(args.style ?? "all"), args.context ? String(args.context) : undefined);
      else if (name === "run_sql") payload = await runReadOnlySql(bundle, String(args.sql ?? ""), args.limit, sqlTime);
      else throw new Error(`Unknown MCP tool '${name}'`);
      return {
        jsonrpc: "2.0",
        id,
        result: { content: [{ type: "text", text: JSON.stringify(payload) }], structuredContent: payload, isError: false },
      };
    } catch (err) {
      return {
        jsonrpc: "2.0",
        id,
        result: { content: [{ type: "text", text: JSON.stringify({ error: err instanceof Error ? err.message : String(err) }) }], isError: true },
      };
    }
  }
  return { jsonrpc: "2.0", id, error: { code: -32601, message: `Method not found: ${method}` } };
}

export default async function handler(req: Request): Promise<Response> {
  const url = new URL(req.url);
  const reqPath = url.pathname.replace(/\/+$/, "") || "/";

  if (req.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: CORS_HEADERS });
  }

  try {
    const bundle = await loadBundle(url.origin);
    const v = bundle.dataset_version;

    if (req.method === "POST" && reqPath === "/mcp") {
      const rpc = await req.json();
      const sqlTime = { leftMs: SQL_TIME_LIMIT_MS };
      if (Array.isArray(rpc)) {
        if (rpc.length > MAX_BATCH_MESSAGES) {
          const error = { code: -32600, message: `Send at most ${MAX_BATCH_MESSAGES} messages in one batch.` };
          return jsonResponse({ jsonrpc: "2.0", id: null, error }, 400, v);
        }
        const outs: Record<string, unknown>[] = [];
        for (const item of rpc) {
          const out = await dispatchMcpRpc(bundle, url.origin, item as Record<string, unknown>, sqlTime);
          if (out) outs.push(out);
        }
        return outs.length === 0 ? new Response(null, { status: 202, headers: CORS_HEADERS }) : jsonResponse(outs, 200, v);
      }
      const out = await dispatchMcpRpc(bundle, url.origin, rpc as Record<string, unknown>, sqlTime);
      return out === null ? new Response(null, { status: 202, headers: CORS_HEADERS }) : jsonResponse(out, 200, v);
    }

    if (req.method !== "GET") {
      return jsonResponse({ error: "Method not allowed", status: 405 }, 405, v);
    }

    if (reqPath === "/health" || reqPath === "/api") {
      return jsonResponse(
        {
          status: "ok",
          name: "Access Lag Atlas API",
          dataset_version: v,
          license: bundle.license,
          endpoints: [
            "/llms.txt",
            "/llms-full.txt",
            "/openapi.json",
            "/mcp",
            "/v1/methodology",
            "/v1/lags",
            "/v1/bottlenecks",
            "/v1/products",
            "/v1/countries",
            "/v1/prices",
            "/v1/findings",
            "/v1/provenance/{product_id}/{milestone_code}",
            "/v1/citation",
          ],
        },
        200,
        v,
        300
      );
    }

    const qp = Object.fromEntries(url.searchParams.entries());
    if (reqPath === "/v1/methodology") return jsonResponse(getMethodology(bundle, qp.topic), 200, v, 300);
    if (reqPath === "/v1/bottlenecks") return jsonResponse(getBottleneckBreakdown(bundle, qp), 200, v, 300);
    if (reqPath === "/v1/lags") {
      return jsonResponse(
        queryLags(bundle, {
          ...qp,
          include_bounded: qp.include_bounded === "true",
          include_open: qp.include_open === "true",
          include_rows: qp.include_rows !== "false",
          limit: qp.limit ? Number(qp.limit) : 100,
        }),
        200,
        v,
        300
      );
    }
    if (reqPath === "/v1/products") {
      const prods = qp.modality ? bundle.tables.products.filter((p) => p.modality === qp.modality) : bundle.tables.products;
      return jsonResponse(envelope(bundle, { tool: "list_products", modality: qp.modality ?? null }, { count: prods.length, products: prods }), 200, v, 300);
    }
    if (reqPath.startsWith("/v1/products/")) {
      return jsonResponse(getProductDossier(bundle, decodeURIComponent(reqPath.slice("/v1/products/".length))), 200, v, 300);
    }
    if (reqPath === "/v1/countries") {
      return jsonResponse(envelope(bundle, { tool: "list_countries" }, { count: bundle.tables.countries.length, countries: bundle.tables.countries }), 200, v, 300);
    }
    if (reqPath.startsWith("/v1/countries/")) {
      return jsonResponse(getCountryDossier(bundle, decodeURIComponent(reqPath.slice("/v1/countries/".length))), 200, v, 300);
    }
    if (reqPath === "/v1/prices") return jsonResponse(getPriceVsLag(bundle, qp), 200, v, 300);
    if (reqPath === "/v1/findings") {
      const rows = bundle.tables.findings.filter(
        (f) => (!qp.modality || f.modality === qp.modality) && (!qp.figure || f.figure === qp.figure)
      );
      return jsonResponse(envelope(bundle, { tool: "list_findings", ...qp }, { count: rows.length, findings: rows }), 200, v, 300);
    }
    if (reqPath.startsWith("/v1/provenance/")) {
      const parts = reqPath.slice("/v1/provenance/".length).split("/").filter(Boolean).map(decodeURIComponent);
      if (parts.length < 2 || parts.length > 3) {
        return jsonResponse({ error: "Use /v1/provenance/{product_id}/{milestone_code}?iso3=KEN", status: 400 }, 400, v);
      }
      return jsonResponse(traceProvenance(bundle, parts[0], parts[1], parts[2] ?? qp.iso3 ?? ""), 200, v, 300);
    }
    if (reqPath === "/v1/citation") {
      return jsonResponse(formatCitation(bundle, qp.style ?? "all", qp.context), 200, v, 300);
    }

    return jsonResponse({ error: `Unknown endpoint: ${reqPath}`, status: 404 }, 404, v);
  } catch (err) {
    const httpStatus = (err as { httpStatus?: number })?.httpStatus ?? 500;
    const message = err instanceof Error ? err.message : String(err);
    console.error(JSON.stringify({ event: "netlify_api_error", path: reqPath, status: httpStatus, error: message }));
    return jsonResponse({ error: message, status: httpStatus }, httpStatus);
  }
}

export const config = {
  path: ["/v1/*", "/mcp", "/health", "/api"],
  // One address gets 100 requests a minute; Netlify answers the rest with 429.
  rateLimit: { windowLimit: 100, windowSize: 60, aggregateBy: ["ip", "domain"] },
};
