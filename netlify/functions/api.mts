/**
 * Access Lag Atlas — Netlify Serverless Function (`netlify/functions/api.mts`)
 *
 * Serves the read-only REST API (`/v1/*`, `/health`, `/api`)
 * and Streamable HTTP Model Context Protocol server (`POST /mcp`) — including all
 * 10 tools (with read-only `run_sql`) and all 6 `atlas://*` MCP resources —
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
  release_match?: string;
  archived_release?: { version: string; date: string; products: number; countries: number };
  doi: string;
  citation_authors: { apa: string; bibtex: string };
  words?: Record<string, Record<string, string>>;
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
  "Access-Control-Allow-Headers": "Content-Type, Accept, Mcp-Session-Id, MCP-Protocol-Version, Mcp-Method, Mcp-Name",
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

// ---------------------------------------------------------------------------
// One lag in words. The same rules as atlas/words.py and atlas/query.py; the word
// tables themselves come from the bundle, so they are written in one place.
// ---------------------------------------------------------------------------
const MIN_COUNTRY_PAIRS = 10;
const HOW_TO_QUOTE =
  "Name the step the lag runs to, keep its label (no caveat, at most, at least, not counted), " +
  "and name the rollout type (national programme, ministry pilot, adopted policy, clinic network sample). " +
  "A rollout is a programme event: it does not show that any one person could get the product.";
const COUNTRY_MEDIAN_NOTE =
  `A median for one country is given only where it rests on at least ${MIN_COUNTRY_PAIRS} clean lags of one ` +
  "modality, and only when a modality is given. Read each product's lag with its label instead, and do not rank countries.";

const plain = (code: unknown): string => String(code ?? "").replaceAll("_", " ");
// The segments that end at rollout, where the rollout type decides what a lag measures.
const ROLLOUT_SEGMENTS = ["Total", "E", "PQ_to_rollout", "reg_to_rollout"];
const word = (bundle: AtlasBundle, table: string, code: unknown, fallback?: string): string =>
  bundle.words?.[table]?.[String(code ?? "")] ?? fallback ?? plain(code);
const one = (n: unknown): string => Number(n).toFixed(1);
/** Counts by kind in words, in a fixed order: "39 at most, 17 direction unknown". The same as `_counted` in atlas/query.py. */
const counted = (bundle: AtlasBundle, counts: Record<string, number>, table: string): string =>
  Object.keys(counts).sort().map((k) => `${counts[k]} ${table ? word(bundle, table, k) : plain(k)}`).join(", ");
/** Rows in the order the local server gives them (SQLite ORDER BY on these columns), so a `limit` cuts the same rows. */
function ordered<T extends Row>(rows: T[], ...keys: string[]): T[] {
  return [...rows].sort((a, b) => {
    for (const k of keys) {
      const x = a[k] ?? "", y = b[k] ?? "";
      if (x < y) return -1;
      if (x > y) return 1;
    }
    return 0;
  });
}
/** Refuse a filter value that no row can have. The same rule as `check_filter` in atlas/query.py. */
function checkFilter(bundle: AtlasBundle, name: string, value: string | null): void {
  const allowed = word(bundle, "filter_values", name, "").split(", ").filter(Boolean);
  if (value && allowed.length && !allowed.includes(value)) {
    throw Object.assign(new Error(`Unknown ${name} '${value}'. Use one of: ${allowed.join(", ")}.`), { httpStatus: 400 });
  }
}
const capFirst = (text: string): string => text.slice(0, 1).toUpperCase() + text.slice(1);
const notFound = (message: string): Error => Object.assign(new Error(message), { httpStatus: 404 });

function fmtLagWords(bound: string, lo: unknown, hi: unknown, symbols = true): string {
  if (bound === "excluded") return "not counted";
  if (bound === "unknown_bound") return "direction unknown";
  if (lo === null || lo === undefined || lo === "" || hi === null || hi === undefined || hi === "") return "—";
  if (bound === "upper_bound") return `${symbols ? "≤" : "at most"} ${one(hi)} months`;
  if (bound === "lower_bound") return `${symbols ? "≥" : "at least"} ${one(lo)} months`;
  return one(lo) === one(hi) ? `${one(lo)} months` : `${one(lo)} to ${one(hi)} months`;
}

function shortReason(bundle: AtlasBundle, text: unknown): string {
  const byReason = new Map<string, string[]>();
  for (const part of String(text ?? "").split(/(?=\bM[1-6]: )/).map((x) => x.trim()).filter(Boolean)) {
    const m = part.match(/^(M[1-6]): ([\s\S]*)$/);
    const reason = m ? m[2] : part;
    const steps = byReason.get(reason) ?? [];
    if (m) steps.push(word(bundle, "steps", m[1], m[1]));
    byReason.set(reason, steps);
  }
  return [...byReason.entries()]
    .map(([reason, steps]) => (steps.length ? `${capFirst(steps.join(" and "))}: ${reason}` : reason))
    .join(" ");
}

function lagWords(bundle: AtlasBundle, row: Row | null | undefined): { figure: string; label: string; kind: string; reason: string } {
  if (!row) return { figure: "—", label: "no record", kind: "none", reason: "" };
  const status = String(row.status ?? "");
  if (status === "excluded_other_brand") return { figure: "—", label: word(bundle, "status", status), kind: "none", reason: "" };
  if (status.startsWith("missing_")) {
    const special: Record<string, string> = { brand_unknown: "the brand used is not known", not_needed: "the vaccine is not needed here" };
    const steps = status.slice(8).split("_").map((c) => word(bundle, "steps", c, c)).join(" and ");
    return { figure: "—", label: special[String(row.role ?? "")] ?? `no date found for ${steps}`, kind: "none", reason: "" };
  }
  if (status === "open") {
    return { figure: `${one(row.lag_low_months)}+ months`, label: word(bundle, "status", "open"), kind: "open",
             reason: "Still waiting when the latest WHO data ended." };
  }
  if (status !== "computed") return { figure: "—", label: plain(status) || "no record", kind: "none", reason: "" };
  const bound = String(row.bound ?? "");
  const flags = String(row.flags ?? "");
  const low = !bound && row.min_confidence === "low";
  const extra: string[] = [];
  if (low) extra.push("Rests on a date of low confidence.");
  if (flags.includes("negative")) extra.push("The later step is dated before the earlier one.");
  else if (flags.includes("order_uncertain")) extra.push("The order of the two steps is not certain.");
  const reason = shortReason(bundle, row.caveats) || (bound ? word(bundle, "bounds_explained", bound, "") : "");
  const kind = bound ? (bound === "excluded" ? "excluded" : "bounded") : low ? "weak" : "clean";
  // "Not counted" and "direction unknown" are labels, not figures: they are said once.
  const figure = bound === "excluded" || bound === "unknown_bound" ? "—" : fmtLagWords(bound, row.lag_low_months, row.lag_high_months);
  return { figure, label: word(bundle, "bounds", bound), kind,
           reason: [reason, ...extra].filter(Boolean).join(" ") };
}

function lagSentence(bundle: AtlasBundle, row: Row | null | undefined): string {
  const w = lagWords(bundle, row);
  if (w.kind === "none") return `${capFirst(w.label)}.`;
  let head: string;
  if ((w.kind === "bounded" || w.kind === "excluded") && (row?.bound === "upper_bound" || row?.bound === "lower_bound")) {
    head = fmtLagWords(String(row.bound), row.lag_low_months, row.lag_high_months, false);
  } else if (w.kind === "bounded" || w.kind === "excluded") head = w.label;
  else head = `${w.figure} (${w.label})`;
  return `${capFirst(head)}.` + (w.reason ? ` ${w.reason}` : "");
}

function labelled(bundle: AtlasBundle, row: Row): Record<string, unknown> {
  return {
    ...row,
    interval_months: [row.lag_low_months ?? null, row.lag_high_months ?? null],
    label: lagWords(bundle, row).label,
    reading: lagSentence(bundle, row),
    rollout_type: row.m6_scope ? word(bundle, "scopes", row.m6_scope, "") : "",
  };
}

const norm = (text: unknown): string =>
  String(text ?? "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim().split(" ").filter(Boolean).join(" ");

/**
 * The id that a code or a name stands for. The same rule as `_resolve` in atlas/query.py.
 *
 * An answer is given only for an exact id, a code in `codes`, an exact name or, with `wholeWords`, whole words of one
 * name of which at least one names the product. The beginning of a word is never enough: it only feeds "Did you mean".
 */
function resolveName(
  query: unknown, rows: Row[], idField: string, nameFields: string[], what: string, listing: string,
  codes: Record<string, string> = {}, generic: Record<string, string> | null = null,
): string {
  const q = norm(query);
  if (!q) throw notFound(`Missing ${what}.`);
  const sorted = [...rows].sort((a, b) => (String(a[idField]) < String(b[idField]) ? -1 : String(a[idField]) > String(b[idField]) ? 1 : 0));
  const byId = sorted.find((r) => norm(r[idField]) === q);
  if (byId) return String(byId[idField]);
  if (Object.hasOwn(codes, q.toUpperCase())) return codes[q.toUpperCase()];
  let named = sorted.filter((r) => nameFields.some((f) => norm(r[f]) === q));
  const words = q.split(" ");
  if (named.length === 0 && generic && words.some((w) => !Object.hasOwn(generic, w) && !/^[0-9]+$/.test(w))) {
    named = sorted.filter((r) => {
      const tokens = norm(r[nameFields[0]]).split(" ");
      return words.every((w) => tokens.includes(w));
    });
  }
  if (named.length === 1) return String(named[0][idField]);
  const show = (r: Row) => `${r[idField]} (${r[nameFields[0]]})`;
  if (named.length > 1) {
    throw notFound(`'${String(query)}' fits more than one ${what}: ${named.map(show).join(", ")}. Pass one of these ids.`);
  }
  // A code of two letters that is not in the table is another country's: no guess.
  const stems = q.length <= 2 ? [] : words.filter((w) => w.length >= 3).map((w) => w.slice(0, 3));
  const near = sorted.filter((r) =>
    `${norm(r[idField])} ${norm(r[nameFields[0]])}`.split(" ").some((t) => stems.some((st) => t.startsWith(st))));
  const hint = near.length ? `Did you mean ${near.slice(0, 5).map(show).join(", ")}? ` : "";
  throw notFound(`The Atlas has no ${what} '${String(query)}'. ${hint}The full list is at ${listing}.`);
}
const resolveProduct = (bundle: AtlasBundle, product: unknown): string =>
  resolveName(product, bundle.tables.products, "product_id", ["display_name"], "product", "/v1/products",
    {}, bundle.words?.generic_name_words ?? {});
const resolveCountry = (bundle: AtlasBundle, country: unknown): string =>
  resolveName(country, bundle.tables.countries, "iso3", ["name", "who_name", "global_fund_name", "unicef_name"], "country", "/v1/countries",
    bundle.words?.iso2 ?? {});

function sqlWarnings(sql: string): string[] {
  const low = sql.toLowerCase().split(/\s+/).filter(Boolean).join(" ");
  const out: string[] = [];
  if (!/\b(?:from|join) lags\b/.test(low)) return out;
  const averages = /\b(?:avg|median|sum|min|max)\s*\(/.test(low);
  if (!low.includes("bound")) {
    out.push(
      "This query reads the lags table without looking at `bound`. The table holds lags marked at most " +
      "(upper_bound), at least (lower_bound), direction unknown (unknown_bound) and not counted (excluded). " +
      "For a median use v_clean_lags, or add status = 'computed' AND bound = ''."
    );
  }
  if (averages && !low.includes("segment")) {
    out.push(
      "This query aggregates lags without choosing a `segment`. Each pair has one row per step, so the " +
      "result mixes different steps. Add segment = 'Total' for first approval to rollout."
    );
  }
  if (averages && /group by[^;]*\b(?:iso3|country_name|name)\b/.test(low)) {
    out.push(
      "This query aggregates lags by country. A country's lags are for different products, few of them carry no caveat, and the " +
      "products differ between countries, so these figures cannot rank countries. The API withholds a " +
      `country median below ${MIN_COUNTRY_PAIRS} clean lags.`
    );
  }
  return out;
}

/** `force` withholds the median whatever the count: lags of different modalities in one country are not comparable. */
function withholdCountryMedian(summary: Record<string, unknown>, warnings: string[], force = false): boolean {
  if (!force && Number(summary.pairs_in_median ?? summary.clean_pairs) >= MIN_COUNTRY_PAIRS) return false;
  summary.median_low_months = null;
  summary.median_high_months = null;
  summary.median_withheld = true;
  for (let i = warnings.length - 1; i >= 0; i--) if (warnings[i].startsWith("Small sample size")) warnings.splice(i, 1);
  return true;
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

function summarizeLags(bundle: AtlasBundle, rows: Row[]): { summary: Record<string, unknown>; warnings: string[] } {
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
    warnings.push(`All ${bounded.length} lag(s) carry a caveat (${counted(bundle, boundCounts, "bounds")}), so there is no median.`);
  } else if (clean.length > 0 && clean.length < 5) {
    warnings.push(`Small sample size: clean median rests on only n=${clean.length} unbounded pair(s).`);
  }
  if (bounded.length > 0) {
    warnings.push(`${bounded.length} lag(s) carry a caveat (${counted(bundle, boundCounts, "bounds")}) and are left out of the median.`);
  }
  if (openRows.length > 0) {
    warnings.push(`${openRows.length} pair(s) are still waiting: the country had not introduced the vaccine type when the latest WHO data ended.`);
  }
  if (Object.keys(scopeCounts).length > 1) {
    warnings.push(`The rollouts here are of more than one type (${counted(bundle, scopeCounts, "scopes")}); pass m6_scope to compare like with like.`);
  } else if (Object.keys(scopeCounts).length === 1 && !scopeCounts.national_programme) {
    warnings.push(`Every rollout here is of the type ${word(bundle, "scopes", Object.keys(scopeCounts)[0])}, not a national programme.`);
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

/** Give a median only for lags that measure the same thing. Returns the warnings to put first. */
function oneLikeForLikeMedian(
  bundle: AtlasBundle, rows: Row[], summary: Record<string, unknown>, warnings: string[], segment: string | null, role: string | null,
  m6Scope: string | null = null,
): string[] {
  const first: string[] = [];
  const clean = rows.filter((r) => r.status === "computed" && !r.bound);
  if (!segment) {
    const bySegment = [...new Set(rows.map((r) => String(r.segment)))].sort().map((seg) => {
      const s = summarizeLags(bundle, rows.filter((r) => r.segment === seg)).summary;
      return { segment: seg, from_to: word(bundle, "segments", seg), clean_pairs: s.clean_pairs,
               median_low_months: s.median_low_months, median_high_months: s.median_high_months,
               bounded_or_excluded_count: s.bounded_or_excluded_count };
    });
    for (const field of ["median_low_months", "median_high_months", "shortest_low_months", "longest_high_months"]) summary[field] = null;
    summary.median_by_segment = bySegment;
    summary.median_basis = "none: no segment was given";
    for (let i = warnings.length - 1; i >= 0; i--) if (warnings[i].startsWith("Small sample size")) warnings.splice(i, 1);
    first.push(
      "No segment was given, so no median is returned: the rows cover different steps, and a median across " +
      "them has no meaning. Pass segment=Total for first approval to rollout, or read summary.median_by_segment. " +
      "For one product in one country use get_pair (/v1/pairs/{product}/{country})."
    );
    return first;
  }
  let basis = `lags with no caveat, segment ${segment}`;
  let kept = clean;
  const roles: Record<string, number> = {};
  for (const r of clean) if (r.modality === "vaccine") roles[String(r.role)] = (roles[String(r.role)] || 0) + 1;
  if (!role && Object.keys(roles).length > 1 && roles.first_introduction) {
    kept = kept.filter((r) => r.modality !== "vaccine" || r.role === "first_introduction");
    basis += "; vaccines: first introductions only";
    first.push(
      `The vaccine lags here are of more than one kind (${counted(bundle, roles, "")}). The median counts the ` +
      `${roles.first_introduction} first introductions only; pass role to choose another kind.`
    );
  } else if (role) basis += `, role ${role}`;
  const scopes: Record<string, number> = {};
  for (const r of clean) if (r.modality !== "vaccine" && r.m6_scope) scopes[String(r.m6_scope)] = (scopes[String(r.m6_scope)] || 0) + 1;
  if (ROLLOUT_SEGMENTS.includes(segment) && !m6Scope && Object.keys(scopes).length > 1 && scopes.national_programme) {
    kept = kept.filter((r) => r.modality === "vaccine" || r.m6_scope === "national_programme");
    basis += "; medicines, diagnostics and biologics: national programmes only";
    first.push(
      `The rollouts here are of more than one type (${counted(bundle, scopes, "scopes")}). The median counts the ` +
      `${scopes.national_programme} national programmes only; pass m6_scope to choose another type.`
    );
    for (let i = warnings.length - 1; i >= 0; i--) if (warnings[i].startsWith("The rollouts here are of more than one type")) warnings.splice(i, 1);
  } else if (m6Scope) basis += `, rollout type ${m6Scope}`;
  if (kept.length !== clean.length) {
    const lows = kept.map((r) => Number(r.lag_low_months)).filter((n) => !Number.isNaN(n));
    const highs = kept.map((r) => Number(r.lag_high_months)).filter((n) => !Number.isNaN(n));
    summary.median_low_months = medianRound(lows);
    summary.median_high_months = medianRound(highs);
    summary.shortest_low_months = lows.length ? Math.min(...lows) : null;
    summary.longest_high_months = highs.length ? Math.max(...highs) : null;
  }
  summary.pairs_in_median = kept.length;
  summary.median_basis = basis;
  if (new Set(clean.map((r) => r.modality)).size > 1) {
    first.push("The lags here are of more than one modality; pass modality for a figure that compares like with like.");
  }
  if (Number(summary.excluded_other_brand_count) > 0) {
    first.push(
      `${summary.excluded_other_brand_count} lag(s) have no figure because the country uses another ` +
      "brand of the same vaccine type. This is not missing data."
    );
  }
  if (Number(summary.missing_count) > 0) {
    first.push(
      `${summary.missing_count} lag(s) have no figure because no public source was found for one of the two ` +
      "dates. A date that was not found is not evidence that the step did not happen."
    );
  }
  return first;
}

function formatCitation(bundle: AtlasBundle, style = "all", context?: string): Record<string, unknown> {
  const today = new Date().toISOString().slice(0, 10);
  const doiUrl = `https://doi.org/${bundle.doi}`;
  // Two builds can carry the same version, so the build date stands beside it.
  const built = bundle.built_at_utc.slice(0, 10);
  // A preview build has data that no archive holds, so it may not pass as the version whose label it carries.
  const preview = bundle.release_match === "preview";
  const label = `preview after version ${bundle.dataset_version}, built ${built}, not archived`;
  const Label = label[0].toUpperCase() + label.slice(1);
  const year = preview ? built.slice(0, 4) : bundle.release_date.slice(0, 4);
  const suffix = context ? ` [Query: ${context}]` : "";
  const v = bundle.dataset_version;
  // Where to find it. The DOI holds the archived release, so a preview names the website first and says what the DOI holds.
  const archivedVersion = bundle.archived_release?.version ?? v;
  const archived = `archived release ${archivedVersion}: ${doiUrl}`;
  const siteAndArchive = `${bundle.canonical_url}; ${archived}`;
  const cites: Record<string, string> = {
    dataset_version: v,
    license: bundle.license,
    accessed: today,
    doi: bundle.doi,
    doi_scope: "concept",
    release_match: bundle.release_match || "unverified",
    engine_version: bundle.engine_version,
    built_at_utc: bundle.built_at_utc,
    bundle_sha256: bundle.bundle_sha256,
    inline: `Access Lag Atlas (${preview ? label : `${v}, built ${built}`})${suffix}`,
    apa: `${bundle.citation_authors.apa}. (${year}). Access Lag Atlas (${preview ? Label : `Version ${v}, built ${built}`}) [Data set]. ${preview ? `${bundle.canonical_url}. A${archived.slice(1)}` : `Zenodo. ${doiUrl}`} (${preview ? "" : `Website: ${bundle.canonical_url}; `}Repository: ${bundle.repo_url}; License: ${bundle.license}).${suffix}`,
    lancet_nature: `Access Lag Atlas, ${preview ? label : `version ${v}, built ${built}`} (${year}; ${preview ? siteAndArchive : doiUrl}; accessed ${today}).${suffix}`,
    investment_memo_footnote: `Source: Access Lag Atlas${preview ? `, ${label}` : ` ${v}, built ${built}`} (${bundle.license}, ${preview ? siteAndArchive : doiUrl})${suffix}. Medians use only lags with no caveat; each figure is a range set by the precision of its dates.`,
    bibtex:
      `@dataset{access_lag_atlas_${v.replace(/[.-]/g, "_")},\n` +
      `  title     = {Access Lag Atlas},\n` +
      `  author    = {${bundle.citation_authors.bibtex}},\n` +
      `  version   = {${v}${preview ? ` (preview built ${built}, not archived)` : ""}},\n` +
      `  year      = {${year}},\n` +
      (preview ? "" : `  publisher = {Zenodo},\n`) +
      `  doi       = {${bundle.doi}},\n` +
      `  url       = {${bundle.canonical_url}},\n` +
      `  note      = {${preview ? `${Label}; the DOI holds archived release ${archivedVersion}` : `Built ${built}`}; Repository: ${bundle.repo_url}; License: ${bundle.license}${suffix}}\n}`,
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

  const productId = args.product_id ? resolveProduct(bundle, args.product_id) : null;
  const iso3 = args.iso3 ? resolveCountry(bundle, args.iso3) : null;
  const modality = args.modality ? String(args.modality) : null;
  const segment = args.segment ? String(args.segment) : null;
  const role = args.role ? String(args.role) : null;
  const m6Scope = args.m6_scope ? String(args.m6_scope) : null;
  for (const [name, value] of [["modality", modality], ["segment", segment], ["role", role], ["m6_scope", m6Scope]] as const) {
    checkFilter(bundle, name, value);
  }
  const therapeuticArea = args.therapeutic_area ? String(args.therapeutic_area).toLowerCase() : null;
  const gaviPhase = args.gavi_transition_phase ? String(args.gavi_transition_phase) : null;
  const includeBounded = args.include_bounded !== false;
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
  const matched = ordered(
    enriched.filter((r) => matchesPlace(r) && (!role || r.role === role) && (!m6Scope || r.m6_scope === m6Scope)),
    "modality", "product_id", "iso3", "segment",
  );

  const { summary, warnings: tail } = summarizeLags(bundle, matched);
  const first = oneLikeForLikeMedian(bundle, matched, summary, tail, segment, role, m6Scope);
  if (iso3 && !productId && segment && withholdCountryMedian(summary, tail, !modality)) {
    summary.median_basis = modality
      ? `none: fewer than ${MIN_COUNTRY_PAIRS} clean lags in this country`
      : "none: no modality was given for a country";
    first.push(COUNTRY_MEDIAN_NOTE);
  }
  const warnings = [...first, ...tail];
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
    .map((r) => labelled(bundle, r));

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
  for (const [name, value] of [["modality", modality], ["role", role], ["m6_scope", m6Scope]] as const) checkFilter(bundle, name, value);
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
      const { summary: s } = summarizeLags(bundle, grpRows);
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

  if (groupBy === "country") {
    let withheld = 0;
    for (const b of breakdown as Record<string, unknown>[]) {
      b.median_withheld = Number(b.clean_pairs) < MIN_COUNTRY_PAIRS;
      if (b.median_withheld) {
        withheld += 1;
        b.median_low_months = null;
        b.median_high_months = null;
      }
    }
    warnings.push(
      `A country median is given only where it rests on at least ${MIN_COUNTRY_PAIRS} clean lags of one ` +
      `modality; ${withheld} of ${breakdown.length} groups have fewer, so theirs is withheld. The products ` +
      "differ between countries, so do not rank countries by these figures."
    );
  }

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

function getProductDossier(bundle: AtlasBundle, productName: string): Record<string, unknown> {
  const productId = resolveProduct(bundle, productName);
  const product = bundle.tables.products.find((p) => p.product_id === productId);
  const countryByIso = new Map(bundle.tables.countries.map((c) => [String(c.iso3), c]));
  const totalLags = bundle.tables.lags.filter((l) => l.product_id === productId && l.segment === "Total");
  const { summary, warnings: tail } = summarizeLags(bundle, totalLags);
  // The same basis as queryLags, so the two give one median for one product.
  const warnings = [...oneLikeForLikeMedian(bundle, totalLags, summary, tail, "Total", null), ...tail];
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
          label: lagWords(bundle, lg).label,
          reading: lagSentence(bundle, lg),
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
  const iso = resolveCountry(bundle, iso3);
  const country = bundle.tables.countries.find((c) => c.iso3 === iso);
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

  const vax = summarizeLags(bundle, totalLags.filter((l) => l.modality === "vaccine" && l.role === "first_introduction"));
  const medLags = headlineScope(totalLags.filter((l) => l.modality === "medicine"));
  const med = summarizeLags(bundle, medLags.rows);
  const dx = summarizeLags(bundle, totalLags.filter((l) => l.modality === "diagnostic"));
  const bioReg = summarizeLags(
    bundle,
    bundle.tables.lags.filter((l) => l.iso3 === iso && l.modality === "biologic" && l.segment === "approval_to_registration")
  );

  const withheld = [vax, med, dx, bioReg].map((x) => withholdCountryMedian(x.summary, x.warnings));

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
      total_lag_label: lagWords(bundle, r).label,
      total_lag_reading: lagSentence(bundle, r),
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
      ...(withheld.some(Boolean) ? [COUNTRY_MEDIAN_NOTE] : []),
      ...vax.warnings.map((w) => `[vaccine] ${w}`),
      ...[...medLags.warnings, ...med.warnings].map((w) => `[medicine] ${w}`),
      ...dx.warnings.map((w) => `[diagnostic] ${w}`),
      ...bioReg.warnings.map((w) => `[biologic] ${w}`),
    ],
    `country_dossier(${iso})`
  );
}

/** One product in one country. The same answer as AtlasClient.get_pair. */
function getPair(bundle: AtlasBundle, product: unknown, country: unknown): Record<string, unknown> {
  const pid = resolveProduct(bundle, product);
  const iso = resolveCountry(bundle, country);
  const prod = bundle.tables.products.find((x) => x.product_id === pid)!;
  const ctry = bundle.tables.countries.find((x) => x.iso3 === iso)!;
  const lags = bundle.tables.lags
    .filter((l) => l.product_id === pid && l.iso3 === iso)
    .sort((a, b) => (String(a.segment) < String(b.segment) ? -1 : String(a.segment) > String(b.segment) ? 1 : 0));
  if (lags.length === 0) throw notFound(`${prod.display_name} is not tracked in ${ctry.name}.`);
  const sourceById = new Map(bundle.tables.sources.map((x) => [String(x.source_id), x]));
  const milestones = new Map(
    bundle.tables.milestones
      .filter((m) => m.product_id === pid && (!m.iso3 || m.iso3 === iso))
      .map((m) => [String(m.milestone_code), m])
  );
  const caveatsOf = (code: string) =>
    bundle.tables.caveats
      .filter((c) => c.product_id === pid && (!c.iso3 || c.iso3 === iso) && c.milestone_code === code)
      .sort((a, b) => `${a.caveat}|${a.segments}`.localeCompare(`${b.caveat}|${b.segments}`))
      .map((c) => ({ caveat: c.caveat, meaning: word(bundle, "caveats", c.caveat), segments: c.segments, reason: c.reason }));
  const steps = ["M1", "M2", "M3", "M4", "M5", "M6"].map((code) => {
    const m = milestones.get(code);
    if (!m) return { milestone_code: code, step: word(bundle, "steps", code), status: "no_record" };
    const source = sourceById.get(String(m.source_id));
    return {
      milestone_code: code,
      step: word(bundle, "steps", code),
      status: m.status,
      date: m.date || null,
      date_precision: m.date_precision || null,
      precision_in_words: word(bundle, "precision", m.date_precision, ""),
      confidence: m.confidence || null,
      rollout_type: code === "M6" && m.m6_scope ? word(bundle, "scopes", m.m6_scope, "") : "",
      caveats: caveatsOf(code),
      evidence: m.evidence || null,
      source_id: m.source_id || null,
      source_url: source?.url || null,
      source_sha256: source?.sha256 || null,
      notes: m.notes || null,
    };
  });
  const segment = prod.modality === "biologic" ? "approval_to_registration" : "Total";
  const headRow = lags.find((l) => l.segment === segment);
  const words = lagWords(bundle, headRow);
  const scope = String(milestones.get("M6")?.m6_scope ?? "");
  const headline = {
    segment,
    from_to: word(bundle, "segments", segment),
    figure: words.figure,
    label: words.label,
    kind: words.kind,
    reason: words.reason,
    reading: lagSentence(bundle, headRow),
    status: headRow ? headRow.status : "no_record",
    bound: headRow?.bound || "",
    interval_months: headRow ? [headRow.lag_low_months ?? null, headRow.lag_high_months ?? null] : [null, null],
    rollout_type: scope ? word(bundle, "scopes", scope, "") : "",
    rollout_type_explained: scope
      ? word(bundle, "scopes_explained",
          scope === "ministry_pilot" && Object.hasOwn(bundle.words?.tb_threshold_products ?? {}, pid) ? "ministry_pilot_tb" : scope, "")
      : "",
  };
  const warnings: string[] = [];
  if (["bounded", "excluded", "weak", "open"].includes(headline.kind)) {
    warnings.push(`The headline figure carries the label '${headline.label}'. Do not quote it without the label and its reason.`);
  }
  if (headline.kind === "none") {
    warnings.push("There is no headline figure for this pair. A date that was not found is not evidence that the step did not happen.");
  }
  if (scope && scope !== "national_programme") {
    warnings.push(`The rollout on record is a ${word(bundle, "scopes", scope)}, not a national programme.`);
  }
  if (segment !== "Total") {
    warnings.push("Biologics have no national-programme rollout figure in the Atlas; the headline runs from first approval to national registration.");
  }
  return envelope(
    bundle,
    { tool: "get_pair", product_id: pid, iso3: iso },
    {
      product: { product_id: prod.product_id, display_name: prod.display_name, modality: prod.modality, therapeutic_area: prod.therapeutic_area },
      country: { iso3: ctry.iso3, name: ctry.name },
      headline,
      how_to_quote: HOW_TO_QUOTE,
      steps,
      lags: lags.map((r) => ({ ...labelled(bundle, r), from_to: word(bundle, "segments", r.segment) })),
      page: `${bundle.canonical_url.replace(/\/$/, "")}/products/${pid}/${iso.toLowerCase()}/`,
    },
    warnings,
    `pair(${pid}/${iso})`
  );
}

function getPriceVsLag(bundle: AtlasBundle, args: Record<string, unknown>): Record<string, unknown> {
  const productId = args.product_id ? String(args.product_id) : null;
  const iso3 = args.iso3 ? String(args.iso3).toUpperCase() : null;
  const modality = args.modality ? String(args.modality) : null;

  checkFilter(bundle, "modality", modality);
  const rows = ordered(bundle.tables.lag_prices.filter((r) => {
    if (productId && r.product_id !== productId) return false;
    if (iso3 && r.iso3 !== iso3) return false;
    if (modality && r.modality !== modality) return false;
    return true;
  }), "modality", "product_id", "iso3");
  const annual = ordered(bundle.tables.prices_annual.filter((r) => {
    if (productId && r.product_id !== productId) return false;
    if (modality && r.modality !== modality) return false;
    if (iso3 && r.iso3 !== iso3 && r.iso3 !== "") return false;
    return true;
  }), "product_id", "scope", "year");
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
        const warnings = [...sqlWarnings(cleaned), ...(truncated ? [`Result set truncated to limit=${limit} rows.`] : [])];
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
  { uri: "atlas://methodology", name: "METHODOLOGY.md", description: "Method: M1-M6 definitions, what each national register's dates mean, and the rules for bounds.", mimeType: "text/markdown" },
  { uri: "atlas://decisions", name: "DECISIONS.jsonl", description: "Append-only Architecture and Methodological Decision Records (ADRs).", mimeType: "application/x-ndjson" },
  { uri: "atlas://manifest", name: "release_manifest.json", description: "SHA-256 inventory of all compiled distribution artifacts.", mimeType: "application/json" },
  { uri: "atlas://llms.txt", name: "llms.txt", description: "Short guide for AI agents: what the Atlas holds and the rules for quoting a figure.", mimeType: "text/plain" },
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
  { name: "get_pair", description: "One product in one country: the headline lag with its label, reason and rollout type, every dated step with its source, and a citation. Accepts ids or names.", inputSchema: { type: "object", required: ["product", "country"], properties: { product: { type: "string" }, country: { type: "string" } } } },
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

const LEGACY_VERSIONS = ["2025-03-26", "2024-11-05"];
const MODERN_VERSIONS = ["2026-07-28"];
const META_VERSION = "io.modelcontextprotocol/protocolVersion";
const FALLBACK_INSTRUCTIONS =
  "Access Lag Atlas. For one product in one country call get_pair. When you report a lag, name the step it runs to, " +
  "keep its label (no caveat, at most, at least, not counted) and name the rollout type. Do not rank countries.";

// The packaged OpenAPI file carries the tool definitions and output schemas of the Python MCP server,
// so both servers describe the tools in the same words. The short list above is used only without that file.
function packagedMcp(): { tools: Record<string, unknown>[]; instructions: string } {
  const file = resolveBundledPath("dist/openapi.json", "openapi.json");
  if (!file) return { tools: MCP_TOOLS, instructions: FALLBACK_INSTRUCTIONS };
  const spec = JSON.parse(fs.readFileSync(file, "utf8"));
  const schemas = spec.components.schemas;
  const tools: Record<string, unknown>[] = spec["x-mcp"]?.tools ?? MCP_TOOLS;
  return {
    tools: tools.map((tool) => (schemas[String(tool.name)] ? { ...tool, outputSchema: schemas[String(tool.name)] } : tool)),
    instructions: spec["x-mcp"]?.instructions ?? FALLBACK_INSTRUCTIONS,
  };
}

function modernVersion(msg: unknown): string | null {
  const meta = (msg as { params?: { _meta?: Record<string, unknown> } })?.params?._meta;
  const version = meta && typeof meta === "object" ? meta[META_VERSION] : undefined;
  return version === undefined || version === null ? null : String(version);
}

/** Streamable HTTP, 2026-07-28: the version, method and name in the headers must equal those in the body. */
function headerMismatch(msg: Record<string, unknown>, headers: Headers): Record<string, unknown> | null {
  const version = modernVersion(msg);
  if (version === null) return null;
  const params = (msg.params ?? {}) as Record<string, unknown>;
  const expected: [string, unknown][] = [["MCP-Protocol-Version", version], ["Mcp-Method", msg.method]];
  if (msg.method === "tools/call" || msg.method === "prompts/get") expected.push(["Mcp-Name", params.name]);
  else if (msg.method === "resources/read") expected.push(["Mcp-Name", params.uri]);
  for (const [name, want] of expected) {
    let got: string | null = headers.get(name);
    let problem: string;
    if (got === null) problem = `required header ${name} is missing`;
    else {
      got = got.trim();
      if (name === "Mcp-Name" && got.startsWith("=?base64?") && got.endsWith("?=")) {
        try {
          got = Buffer.from(got.slice(9, -2), "base64").toString("utf8");
        } catch {
          got = null;
        }
      }
      if (got === String(want)) continue;
      problem = `${name} header value '${got}' does not match body value '${String(want)}'`;
    }
    return { jsonrpc: "2.0", id: msg.id ?? null, error: { code: -32020, message: `Header mismatch: ${problem}` } };
  }
  return null;
}

function modernHttpStatus(msg: Record<string, unknown>, out: Record<string, unknown>): number {
  if (modernVersion(msg) === null && msg.method !== "server/discover") return 200;
  const code = (out.error as { code?: number } | undefined)?.code;
  return code === -32022 || code === -32020 ? 400 : code === -32601 ? 404 : 200;
}

async function dispatchMcpRpc(
  bundle: AtlasBundle,
  origin: string,
  msg: Record<string, unknown>,
  sqlTime: { leftMs: number }
): Promise<Record<string, unknown> | null> {
  const out = await answerMcpRpc(bundle, origin, msg, sqlTime);
  // A request of protocol 2026-07-28 or later names its version in `_meta`, and every result says it is complete.
  const modern = modernVersion(msg) !== null || msg.method === "server/discover";
  if (out && modern && out.result && typeof out.result === "object") {
    out.result = { resultType: "complete", ...(out.result as Record<string, unknown>) };
  }
  return out;
}

async function answerMcpRpc(
  bundle: AtlasBundle,
  origin: string,
  msg: Record<string, unknown>,
  sqlTime: { leftMs: number }
): Promise<Record<string, unknown> | null> {
  const id = msg.id ?? null;
  const method = String(msg.method ?? "");
  const params = (msg.params ?? {}) as Record<string, unknown>;
  if (msg.id === undefined && method.startsWith("notifications/")) return null;

  const requested = modernVersion(msg);
  if (requested !== null && !MODERN_VERSIONS.includes(requested)) {
    return { jsonrpc: "2.0", id, error: { code: -32022, message: "Unsupported protocol version",
                                           data: { supported: [...MODERN_VERSIONS, ...LEGACY_VERSIONS], requested } } };
  }
  if (method === "server/discover") {
    return {
      jsonrpc: "2.0",
      id,
      result: {
        supportedVersions: [...MODERN_VERSIONS, ...LEGACY_VERSIONS],
        capabilities: { tools: {}, resources: {} },
        _meta: { "io.modelcontextprotocol/serverInfo": { name: "access-lag-atlas-mcp", version: bundle.engine_version } },
        instructions: packagedMcp().instructions,
        ttlMs: 3_600_000,
        cacheScope: "public",
      },
    };
  }
  if (method === "initialize") {
    const asked = String(params.protocolVersion ?? "");
    return {
      jsonrpc: "2.0",
      id,
      result: {
        protocolVersion: LEGACY_VERSIONS.includes(asked) ? asked : "2025-03-26",
        capabilities: {
          tools: { listChanged: false },
          resources: { subscribe: false, listChanged: false },
        },
        serverInfo: { name: "access-lag-atlas-mcp", version: bundle.engine_version },
        instructions: packagedMcp().instructions,
      },
    };
  }
  if (method === "ping") return { jsonrpc: "2.0", id, result: {} };
  if (method === "tools/list") return { jsonrpc: "2.0", id, result: { tools: packagedMcp().tools } };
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
      if (name === "get_pair") {
        if (!args.product || !args.country) throw new Error("Missing required parameters: product and country");
        payload = getPair(bundle, args.product, args.country);
      } else if (name === "get_methodology") payload = getMethodology(bundle, args.topic ? String(args.topic) : undefined);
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
      const mismatch = headerMismatch(rpc as Record<string, unknown>, req.headers);
      if (mismatch) return jsonResponse(mismatch, 400, v);
      const out = await dispatchMcpRpc(bundle, url.origin, rpc as Record<string, unknown>, sqlTime);
      return out === null
        ? new Response(null, { status: 202, headers: CORS_HEADERS })
        : jsonResponse(out, modernHttpStatus(rpc as Record<string, unknown>, out), v);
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
            "/v1/pairs/{product}/{country}",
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
          include_bounded: qp.include_bounded !== "false",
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
      checkFilter(bundle, "modality", qp.modality ?? null);
      const prods = ordered(qp.modality ? bundle.tables.products.filter((p) => p.modality === qp.modality) : bundle.tables.products, "modality", "product_id");
      return jsonResponse(envelope(bundle, { tool: "list_products", modality: qp.modality ?? null }, { count: prods.length, products: prods }), 200, v, 300);
    }
    if (reqPath.startsWith("/v1/products/")) {
      return jsonResponse(getProductDossier(bundle, decodeURIComponent(reqPath.slice("/v1/products/".length))), 200, v, 300);
    }
    if (reqPath === "/v1/countries") {
      return jsonResponse(envelope(bundle, { tool: "list_countries" }, { count: bundle.tables.countries.length, countries: ordered(bundle.tables.countries, "iso3") }), 200, v, 300);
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
    if (reqPath.startsWith("/v1/pairs/")) {
      const parts = reqPath.slice("/v1/pairs/".length).split("/").filter(Boolean).map(decodeURIComponent);
      if (parts.length !== 2) {
        return jsonResponse({ error: "Use /v1/pairs/{product}/{country}, for example /v1/pairs/bdq/KEN", status: 400 }, 400, v);
      }
      return jsonResponse(getPair(bundle, parts[0], parts[1]), 200, v, 300);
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
