/**
 * Access Lag Atlas — Browser Epistemic Engine (`epistemic.js`)
 *
 * Pure ES module over `dist/atlas_bundle.json`.
 * Mirrors the exact mathematical and epistemic guarantees of `atlas/query.py`:
 *   - Clean medians strictly exclude bounded/excluded lags (`bound != ''`)
 *   - Date-precision intervals [lag_low_months, lag_high_months] preserved everywhere
 *   - Explicit counts of bounded, excluded, open, and m6_scope categories
 *   - Byte-level SHA-256 provenance lookup and build-aware citations
 */

export const EPISTEMIC_NOTICE =
  "Clean medians use ONLY computed lags with no bound (bound == ''). " +
  "Dates preserve source precision (day/month/year) as [low, high] month intervals; " +
  "bounded, excluded, and open lags are counted separately and never silently pooled.";

export function medianRound(values) {
  const nums = values.filter((v) => typeof v === "number" && !Number.isNaN(v));
  if (nums.length === 0) return null;
  const sorted = [...nums].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  const med = sorted.length % 2 === 1 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
  // An exact tie (x.25 or x.75) goes to the even digit, as in Python's round(med, 1).
  if (Number.isInteger(med * 4) && !Number.isInteger(med * 2)) {
    const below = Math.floor(med * 10);
    return (below % 2 === 0 ? below : below + 1) / 10;
  }
  return Number(med.toFixed(1));
}

export function fmtInterval(lo, hi, unit = "mo") {
  if (lo === null || lo === undefined || hi === null || hi === undefined) return "—";
  const a = Number(lo).toFixed(1);
  const b = Number(hi).toFixed(1);
  return a === b ? `${a} ${unit}` : `${a} to ${b} ${unit}`;
}

// METHODOLOGY section 4.3. A directional claim must hold across the precision interval.
export function fmtLag(bound, lo, hi, unit = "mo") {
  if (bound === "excluded") return "not counted";
  if (bound === "unknown_bound") return "direction unknown";
  if ([lo, hi].some((v) => v == null || v === "" || !Number.isFinite(Number(v)))) return "—";
  const start = bound === "upper_bound" ? hi : lo;
  const end = bound === "lower_bound" ? lo : hi;
  return fmtBoundPrefix(bound) + fmtInterval(start, end, unit).trim();
}

function fmtBoundPrefix(bound) {
  if (bound === "upper_bound") return "≤ ";
  if (bound === "lower_bound") return "≥ ";
  if (bound === "excluded") return "[excl] ";
  if (bound === "unknown_bound") return "? ";
  return "";
}

// Plain words for every code a reader meets. atlas/words.py holds the same table for the static pages.
// Counts by kind in words, in a fixed order: "39 at most, 17 direction unknown".
const counted = (counts, names) =>
  Object.keys(counts).sort().map((k) => `${counts[k]} ${names[k] ?? String(k).replaceAll("_", " ")}`).join(", ");

export const STEP_WORDS = {
  M1: "first approval",
  M2: "WHO prequalification",
  M3: "national registration",
  M4: "financing or first order",
  M5: "first delivery",
  M6: "rollout",
};

export const SCOPE_WORDS = {
  national_programme: "national programme",
  ministry_pilot: "ministry pilot",
  policy_adoption: "policy adopted, use not shown",
  clinic_network_sample: "a sample of clinics",
};

export const STATUS_WORDS = {
  not_found: "no date found",
  not_applicable: "does not apply",
  excluded_other_brand: "the country uses another brand",
  open: "not yet introduced",
};

export const BOUND_WORDS = {
  "": "no caveat",
  upper_bound: "at most",
  lower_bound: "at least",
  unknown_bound: "direction unknown",
  excluded: "not counted",
};

export const BOUND_EXPLAINED = {
  "": "Neither date carries a caveat.",
  upper_bound: "The later date is a latest possible date, so the true lag may be shorter.",
  lower_bound: "The earlier date is a latest possible date, so the true lag may be longer.",
  unknown_bound: "Both dates are latest possible dates, so the true lag may be shorter or longer.",
  excluded: "A date is too uncertain to count, so this lag is kept out of every median.",
};

export const CAVEAT_WORDS = { upper_bound: "latest possible date", exclude: "not counted" };

export function fmtYears(lo, hi) {
  if ([lo, hi].some((v) => v == null || v === "" || !Number.isFinite(Number(v)))) return "—";
  const a = (Number(lo) / 12).toFixed(1);
  const b = (Number(hi) / 12).toFixed(1);
  return a === b ? `${a} years` : `${a} to ${b} years`;
}

// One lag row in words: the figure, a plain label, and the reason the label is there.
export function lagWords(r) {
  if (!r) return { figure: "—", label: "no record", kind: "none", reason: "" };
  const status = String(r.status || "");
  if (status === "excluded_other_brand") return { figure: "—", label: STATUS_WORDS[status], kind: "none", reason: "" };
  if (status.startsWith("missing_")) {
    const special = { brand_unknown: "the brand used is not known", not_needed: "the vaccine is not needed here" }[r.role];
    const steps = status.slice(8).split("_").map((c) => STEP_WORDS[c] || c).join(" and ");
    return { figure: "—", label: special || `no date found for ${steps}`, kind: "none", reason: "" };
  }
  if (status === "open") {
    return {
      figure: `${Number(r.lag_low_months).toFixed(1)}+ mo`,
      label: STATUS_WORDS.open,
      kind: "open",
      reason: "Still waiting when the latest WHO data ended.",
    };
  }
  if (status !== "computed") return { figure: "—", label: status.replace(/_/g, " ") || "no record", kind: "none", reason: "" };
  const bound = r.bound || "";
  const reason = String(r.caveats || "").trim();
  const flags = String(r.flags || "");
  const extra = [];
  if (!bound && r.min_confidence === "low") extra.push("rests on a date of low confidence");
  if (flags.includes("negative")) extra.push("the later step is dated before the earlier one");
  else if (flags.includes("order_uncertain")) extra.push("the order of the two steps is not certain");
  return {
    // "Not counted" and "direction unknown" are labels, not figures: they are said once.
    figure: bound === "excluded" || bound === "unknown_bound" ? "—" : fmtLag(bound, r.lag_low_months, r.lag_high_months),
    label: BOUND_WORDS[bound] ?? bound,
    kind: bound ? (bound === "excluded" ? "excluded" : "bounded") : extra.length && r.min_confidence === "low" ? "weak" : "clean",
    reason: [reason || (bound ? BOUND_EXPLAINED[bound] : ""), ...extra.map((x) => x[0].toUpperCase() + x.slice(1) + ".")].filter(Boolean).join(" "),
  };
}

export function summarizeLags(rows) {
  const computed = rows.filter((r) => r.status === "computed");
  const clean = computed.filter((r) => !r.bound);
  const bounded = computed.filter((r) => Boolean(r.bound));
  const openRows = rows.filter((r) => r.status === "open");
  const missingRows = rows.filter((r) => String(r.status || "").startsWith("missing_"));
  const otherBrand = rows.filter((r) => r.status === "excluded_other_brand");

  const boundCounts = {};
  for (const r of bounded) {
    boundCounts[r.bound] = (boundCounts[r.bound] || 0) + 1;
  }
  const scopeCounts = {};
  for (const r of computed) {
    if (r.m6_scope) scopeCounts[r.m6_scope] = (scopeCounts[r.m6_scope] || 0) + 1;
  }
  const negClean = clean.filter((r) => String(r.flags || "").includes("negative"));
  const lows = clean.map((r) => Number(r.lag_low_months)).filter((n) => !Number.isNaN(n));
  const highs = clean.map((r) => Number(r.lag_high_months)).filter((n) => !Number.isNaN(n));

  const warnings = [];
  if (clean.length === 0 && bounded.length > 0) {
    warnings.push(`All ${bounded.length} lag(s) carry a caveat (${counted(boundCounts, BOUND_WORDS)}), so there is no median.`);
  } else if (clean.length > 0 && clean.length < 5) {
    warnings.push(`Small sample size: clean median rests on only n=${clean.length} unbounded pair(s).`);
  }
  if (bounded.length > 0) {
    warnings.push(`${bounded.length} lag(s) carry a caveat (${counted(boundCounts, BOUND_WORDS)}) and are left out of the median.`);
  }
  if (openRows.length > 0) {
    warnings.push(`${openRows.length} pair(s) are still waiting: the country had not introduced the vaccine type when the latest WHO data ended.`);
  }
  if (Object.keys(scopeCounts).length > 1) {
    warnings.push(`The rollouts here are of more than one type (${counted(scopeCounts, SCOPE_WORDS)}); choose a rollout type to compare like with like.`);
  } else if (Object.keys(scopeCounts).length === 1 && !scopeCounts.national_programme) {
    warnings.push(`Every rollout here is of the type ${SCOPE_WORDS[Object.keys(scopeCounts)[0]] ?? Object.keys(scopeCounts)[0]}, not a national programme.`);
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
    cleanRows: clean,
    boundedRows: bounded,
    openRows,
  };
}

export class AtlasStore {
  constructor(bundle) {
    this.bundle = bundle;
    this.t = bundle.tables;

    this.productById = new Map(this.t.products.map((p) => [p.product_id, p]));
    this.countryByIso = new Map(this.t.countries.map((c) => [c.iso3, c]));
    this.contextByIso = new Map(this.t.context_country.map((c) => [c.iso3, c]));
    this.sourceById = new Map(this.t.sources.map((s) => [s.source_id, s]));

    this.milestoneByKey = new Map();
    for (const m of this.t.milestones) {
      this.milestoneByKey.set(`${m.product_id}|${m.iso3 || ""}|${m.milestone_code}`, m);
    }

    this.caveatsByKey = new Map();
    for (const cv of this.t.caveats) {
      const k = `${cv.product_id}|${cv.iso3 || ""}|${cv.milestone_code}`;
      if (!this.caveatsByKey.has(k)) this.caveatsByKey.set(k, []);
      this.caveatsByKey.get(k).push(cv);
    }

    this.m1ByProduct = new Map();
    for (const m of this.t.milestones) {
      if (!m.iso3 && m.milestone_code === "M1") this.m1ByProduct.set(m.product_id, m);
    }

    // Enrich lag rows once with product & country context
    this.enrichedLags = this.t.lags.map((l) => {
      const p = this.productById.get(l.product_id) || {};
      const c = this.countryByIso.get(l.iso3) || {};
      const ctx = this.contextByIso.get(l.iso3) || {};
      const m1 = this.m1ByProduct.get(l.product_id) || {};
      return {
        ...l,
        display_name: p.display_name || l.product_id,
        therapeutic_area: p.therapeutic_area || "",
        country_name: c.name || l.iso3,
        world_bank_income_group: ctx.world_bank_income_group || "",
        gavi_transition_phase: ctx.gavi_transition_phase || "",
        m1_date: m1.date || "",
        m1_year: m1.date ? Number(String(m1.date).slice(0, 4)) : null,
      };
    });
  }

  getCorpusCounts() {
    const foundMs = this.t.milestones.filter((m) => m.status === "found");
    const datedPairs = (codes) => new Set(foundMs
      .filter((m) => m.iso3 && m.date && codes.includes(m.milestone_code))
      .map((m) => `${m.product_id}|${m.iso3}`));
    const rollout = datedPairs(["M6"]);
    const archivedFound = foundMs.filter((m) => {
      const s = this.sourceById.get(m.source_id);
      return s && (s.archive_status === "archived_file" || s.archive_status === "archived_dir");
    });
    return {
      products: this.t.products.length,
      vaccines: this.t.products.filter((p) => p.modality === "vaccine").length,
      medicines: this.t.products.filter((p) => p.modality === "medicine").length,
      diagnostics: this.t.products.filter((p) => p.modality === "diagnostic").length,
      biologics: this.t.products.filter((p) => p.modality === "biologic").length,
      countries: this.t.countries.length,
      pairs: this.t.products.length * this.t.countries.length,
      milestones: this.t.milestones.length,
      milestones_found: foundMs.length,
      countryDated: datedPairs(["M3", "M4", "M5", "M6"]).size,
      registrationAndRollout: [...datedPairs(["M3"])].filter((key) => rollout.has(key)).length,
      archived_found_pct: foundMs.length ? Math.round((archivedFound.length / foundMs.length) * 1000) / 10 : 0,
      sources: this.t.sources.length,
      lags: this.t.lags.length,
      lags_computed: this.t.lags.filter((l) => l.status === "computed").length,
      prices_annual: this.t.prices_annual.length,
      decisions: this.t.decisions.length,
    };
  }

  filterLags({ modality = "", segment = "", role = "", m6_scope = "", therapeutic_area = "", gavi_transition_phase = "", product_id = "", iso3 = "" } = {}) {
    return this.enrichedLags.filter((r) => {
      if (modality && r.modality !== modality) return false;
      if (segment && r.segment !== segment) return false;
      if (role && r.role !== role) return false;
      if (m6_scope && r.m6_scope !== m6_scope) return false;
      if (therapeutic_area && r.therapeutic_area.toLowerCase() !== therapeutic_area.toLowerCase()) return false;
      if (gavi_transition_phase && r.gavi_transition_phase !== gavi_transition_phase) return false;
      if (product_id && r.product_id !== product_id) return false;
      if (iso3 && r.iso3 !== iso3.toUpperCase()) return false;
      return true;
    });
  }

  getPostPqShare(modality, roleFilter = null) {
    const byPair = new Map();
    for (const r of this.enrichedLags) {
      if (r.modality !== modality) continue;
      if (roleFilter && r.role !== roleFilter) continue;
      if (r.segment !== "Total" && r.segment !== "A") continue;
      const k = `${r.product_id}|${r.iso3}`;
      if (!byPair.has(k)) byPair.set(k, {});
      byPair.get(k)[r.segment] = r;
    }
    const lo = [];
    const hi = [];
    for (const segs of byPair.values()) {
      const t = segs.Total;
      const a = segs.A;
      if (
        t && a &&
        t.status === "computed" && a.status === "computed" &&
        !t.bound && !a.bound &&
        Number(t.lag_low_months) > 0 && Number(t.lag_high_months) > 0
      ) {
        lo.push(1 - Number(a.lag_high_months) / Number(t.lag_low_months));
        hi.push(1 - Number(a.lag_low_months) / Number(t.lag_high_months));
      }
    }
    if (!lo.length) return null;
    const medLo = medianRound(lo.map((v) => v * 100));
    const medHi = medianRound(hi.map((v) => v * 100));
    return { pairs: lo.length, low_pct: Math.round(medLo), high_pct: Math.round(medHi) };
  }

  getRegulatoryPathwayBreakdown(modality = "") {
    const m3s = this.t.milestones.filter(
      (m) => m.milestone_code === "M3" && m.status === "found" && (!modality || m.modality === modality)
    );
    const lagMap = new Map(this.t.lags.map((l) => [`${l.product_id}|${l.iso3}|${l.segment}`, l]));
    const grouped = new Map();
    for (const m of m3s) {
      const k = `${m.modality}|${m.regulatory_pathway || "unknown"}`;
      if (!grouped.has(k)) grouped.set(k, []);
      grouped.get(k).push(m);
    }
    return [...grouped.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([k, grp]) => {
        const [mod, pathway] = k.split("|");
        const bs = grp.map((m) => lagMap.get(`${m.product_id}|${m.iso3}|B`)).filter(Boolean);
        const cleanB = bs.filter((r) => r.status === "computed" && !r.bound);
        const ubB = bs.filter((r) => r.status === "computed" && r.bound === "upper_bound");
        return {
          modality: mod,
          regulatory_pathway: pathway,
          found: grp.length,
          clean_n: cleanB.length,
          clean_med_lo: medianRound(cleanB.map((r) => Number(r.lag_low_months))),
          clean_med_hi: medianRound(cleanB.map((r) => Number(r.lag_high_months))),
          ub_n: ubB.length,
          ub_med_hi: medianRound(ubB.map((r) => Number(r.lag_high_months))),
        };
      });
  }

  traceProvenance(productId, milestoneCode, iso3 = "") {
    const code = String(milestoneCode).toUpperCase();
    const iso = code === "M1" || code === "M2" ? "" : String(iso3 || "").toUpperCase();
    const key = `${productId}|${iso}|${code}`;
    const m = this.milestoneByKey.get(key);
    if (!m) return null;
    const src = this.sourceById.get(m.source_id) || {};
    const product = this.productById.get(productId) || {};
    const country = this.countryByIso.get(iso) || {};
    const caveats = this.caveatsByKey.get(key) || [];
    const relatedLags = this.enrichedLags.filter(
      (l) =>
        l.product_id === productId &&
        (!iso || l.iso3 === iso) &&
        (l.from_code === code || l.to_code === code)
    );
    return {
      milestone: m,
      source: src,
      product,
      country,
      caveats,
      relatedLags,
    };
  }

  formatCitations(context = "") {
    const v = this.bundle.dataset_version;
    const lic = this.bundle.license;
    const url = this.bundle.canonical_url;
    const repo = this.bundle.repo_url;
    const today = new Date().toISOString().slice(0, 10);
    const doi = this.bundle.doi;
    const doiUrl = `https://doi.org/${doi}`;
    const authors = this.bundle.citation_authors;
    // Two builds can carry the same version, so the build date stands beside it.
    const built = this.bundle.built_at_utc.slice(0, 10);
    // A preview build has data that no archive holds, so it may not pass as the version whose label it carries.
    const preview = this.bundle.release_match === "preview";
    const label = `preview after version ${v}, built ${built}, not archived`;
    const Label = label[0].toUpperCase() + label.slice(1);
    const year = preview ? built.slice(0, 4) : this.bundle.release_date.slice(0, 4);
    const ctx = context ? ` [Query: ${context}]` : "";
    // Where to find it. The DOI holds the archived release, so a preview names the website first and says what the DOI holds.
    const archivedVersion = this.bundle.archived_release?.version ?? v;
    const archived = `archived release ${archivedVersion}: ${doiUrl}`;
    const siteAndArchive = `${url}; ${archived}`;
    return {
      investment_memo_footnote: `Source: Access Lag Atlas${preview ? `, ${label}` : ` ${v}, built ${built}`} (${lic}, ${preview ? siteAndArchive : doiUrl})${ctx}. Medians use only lags with no caveat; each figure is a range set by the precision of its dates.`,
      lancet_nature: `Access Lag Atlas, ${preview ? label : `version ${v}, built ${built}`} (${year}; ${preview ? siteAndArchive : doiUrl}; accessed ${today}).${ctx}`,
      apa: `${authors.apa}. (${year}). Access Lag Atlas (${preview ? Label : `Version ${v}, built ${built}`}) [Data set]. ${preview ? `${url}. A${archived.slice(1)}` : `Zenodo. ${doiUrl}`} (${preview ? "" : `Website: ${url}; `}Repository: ${repo}; License: ${lic}).${ctx}`,
      bibtex: `@dataset{access_lag_atlas_${v.replace(/[.-]/g, "_")},\n  title     = {Access Lag Atlas},\n  author    = {${authors.bibtex}},\n  version   = {${v}${preview ? ` (preview built ${built}, not archived)` : ""}},\n  year      = {${year}},\n${preview ? "" : "  publisher = {Zenodo},\n"}  doi       = {${doi}},\n  url       = {${url}},\n  note      = {${preview ? `${Label}; the DOI holds archived release ${archivedVersion}` : `Built ${built}`}; Repository: ${repo}; License: ${lic}${ctx}}\n}`,
      inline: `Access Lag Atlas (${preview ? label : `${v}, built ${built}`})${ctx}`,
    };
  }
}
