/**
 * Access Lag Atlas — Single-Page Application Controller (`app.js`)
 *
 * Canonical routes:
 *   /                     Overview, KPI strip, M1–M6 Investor Waterfall, Product × Country Heatmap
 *   /cohorts              Cohort Acceleration Curves, Regulatory Pathways, m6_scope splits
 *   /prices               Annual Unit Price Trajectories & Price-vs-Lag Scatter
 *   /products             30-Product Directory (4 Modalities)
 *   /products/:productId  Canonical Product Dossier (country swimlane + pricing + citations)
 *   /countries            Country Directory (Africa, Asia & Latin America)
 *   /countries/:iso3      Canonical Country Dossier (Register forensics + WB/Gavi context)
 *   /sql                  Browser DuckDB-WASM SQL Explorer (with read-only fallback)
 *   /methodology          Epistemic Constitution & Ratified ADRs (DECISIONS.jsonl)
 */

import {
  renderCohortAccelerationSvg,
  renderPriceTrajectorySvg,
  renderPriceVsLagSvg,
  renderProductSwimlaneSvg,
  renderWaterfallSvg,
  SEGMENT_LABELS,
} from "./charts.js";
import {
  AtlasStore,
  EPISTEMIC_NOTICE,
  fmtLag,
  fmtInterval,
  summarizeLags,
} from "./epistemic.js";
import { BrowserSqlEngine, exportRowsToCsv, queryMetadata, PRESET_QUERIES } from "./sql_lab.js";

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => {
    el.hidden = true;
  }, 2400);
}

async function copyText(text, label = "Copied to clipboard") {
  try {
    await navigator.clipboard.writeText(text);
    showToast(label);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    document.body.removeChild(ta);
    showToast(label);
  }
}

function modBadge(modality) {
  return { vaccine: "badge-vax", medicine: "badge-med", diagnostic: "badge-dx", biologic: "badge-bio" }[modality] || "badge-neutral";
}

function modShort(modality) {
  return { vaccine: "Vax", medicine: "Med", diagnostic: "IVD", biologic: "Bio" }[modality] || modality;
}

const MOD_ORDER = { vaccine: 0, medicine: 1, diagnostic: 2, biologic: 3 };

function heatBg(lo, modality) {
  if (lo === null || lo === undefined) return "";
  const cap = modality === "vaccine" ? 160 : modality === "biologic" ? 180 : modality === "diagnostic" ? 60 : 90;
  const ratio = Math.max(0, Math.min(1, Number(lo) / cap));
  const alpha = (0.12 + ratio * 0.45).toFixed(2);
  if (modality === "vaccine") return `background: rgba(15, 118, 110, ${alpha}); color: ${ratio > 0.65 ? "#FFFFFF" : "#115E59"};`;
  if (modality === "diagnostic") return `background: rgba(79, 70, 229, ${alpha}); color: ${ratio > 0.65 ? "#FFFFFF" : "#3730A3"};`;
  if (modality === "biologic") return `background: rgba(190, 18, 60, ${alpha}); color: ${ratio > 0.65 ? "#FFFFFF" : "#9F1239"};`;
  return `background: rgba(180, 83, 9, ${alpha}); color: ${ratio > 0.68 ? "#FFFFFF" : "#78350F"};`;
}

function fmtPhase(phase) {
  return String(phase || "unknown").replace(/_/g, " ");
}

function fmtNum(n) {
  if (n === null || n === undefined || n === "") return "—";
  return Number(n).toLocaleString("en-US");
}

// Persistent view filter state
const state = {
  wfModality: "vaccine",
  wfScope: "",
  wfGavi: "",
  wfArea: "",
  wfSelectedSeg: "Total",
  cohortModality: "all",
  cohortShowBounded: true,
  priceProduct: "bdq",
  priceScatterModality: "all",
  priceScatterMetric: "first_price",
  prodSearch: "",
  prodModality: "all",
  adrSearch: "",
  sqlText: PRESET_QUERIES[0].sql,
  sqlLastResult: null,
  sqlStatus: "Click Run SQL to initialize DuckDB-WASM (loads compiled Parquet tables in browser)",
};

let store = null;
const sqlEngine = new BrowserSqlEngine();

/* =========================================================================
 * Click-to-Verify Provenance Drawer & 1-Click Citation Engine
 * ========================================================================= */
function openProvenanceDrawer(productId, milestoneCode, iso3 = "") {
  const info = store.traceProvenance(productId, milestoneCode, iso3);
  const drawer = document.getElementById("provenance-drawer");
  const backdrop = document.getElementById("drawer-backdrop");
  const titleEl = document.getElementById("drawer-title");
  const bodyEl = document.getElementById("drawer-body");

  if (!info) {
    titleEl.textContent = `${productId} · ${milestoneCode}`;
    bodyEl.innerHTML = `<div class="notice-bar warn">No milestone record found for (${esc(productId)}, ${esc(iso3 || "global")}, ${esc(milestoneCode)}).</div>`;
  } else {
    const { milestone: m, source: src, product: p, country: c, caveats, relatedLags } = info;
    const locLabel = m.iso3 ? `${c.name || m.iso3} (${m.iso3})` : "Global Milestone";
    titleEl.textContent = `${p.display_name || m.product_id} · ${m.milestone_code} · ${locLabel}`;

    const sha = src.sha256 || m.source_sha256 || "";
    const origin = store.bundle.canonical_url.replace(/\/$/, "");
    const query = new URLSearchParams({ milestone: m.milestone_code });
    if (m.iso3) query.set("iso3", m.iso3);
    const human = `${origin}/products/${m.product_id}/?${query}`;
    const api = `${origin}/v1/provenance/${m.product_id}/${m.milestone_code}${m.iso3 ? `?iso3=${m.iso3}` : ""}`;
    const cites = store.formatCitations(`Current evidence: ${human} · source ${m.source_id || "unavailable"}`);

    const caveatsHtml = caveats.length
      ? caveats
          .map(
            (cv) => `
          <div class="notice-bar ${cv.caveat === "exclude" ? "danger" : "warn"}">
            <div>
              <strong>Formal Caveat: <code>${esc(cv.caveat)}</code></strong>
              ${cv.segments ? ` (segments: <code>${esc(cv.segments)}</code>)` : " (all affected segments)"}
              <div style="margin-top:4px">${esc(cv.reason)}</div>
            </div>
          </div>`
          )
          .join("")
      : m.status === "found"
        ? `<div class="notice-bar ok"><strong>No bound or exclusion caveats.</strong> Eligible for clean unbounded median calculations.</div>`
        : "";
    const noDateHtml = m.status === "found" ? "" : `<div class="notice-bar warn"><div><strong>No date.</strong> ${esc(m.notes)}</div></div>`;

    const relatedHtml = relatedLags
      .filter((l) => l.status === "computed" || l.status === "open")
      .slice(0, 6)
      .map(
        (l) => `
        <tr>
          <td><code>${esc(l.segment)}</code></td>
          <td class="mono">${l.status === "open" ? "open" : `${fmtLag(l.bound, l.lag_low_months, l.lag_high_months)}`}</td>
          <td>${l.bound ? `<span class="badge badge-bound">${esc(l.bound)}</span>` : l.status === "open" ? `<span class="badge badge-neutral">open</span>` : `<span class="badge badge-clean">clean</span>`}</td>
        </tr>`
      )
      .join("");

    bodyEl.innerHTML = `
      <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
        <span class="badge ${modBadge(m.modality)}">${esc(m.modality)}</span>
        <span class="badge badge-neutral">status: ${esc(m.status)}</span>
        ${m.date ? `<span class="badge badge-clean">${esc(m.date)} (${esc(m.date_precision)})</span>` : ""}
        ${m.confidence ? `<span class="badge badge-neutral">confidence: ${esc(m.confidence)}</span>` : ""}
        ${m.m6_scope ? `<span class="badge badge-ai">m6_scope: ${esc(m.m6_scope)}</span>` : ""}
        ${m.regulatory_pathway ? `<span class="badge badge-ai">pathway: ${esc(m.regulatory_pathway)}</span>` : ""}
      </div>

      ${noDateHtml}${caveatsHtml}

      <div>
        <div class="kpi-label" style="margin-bottom:6px">Verbatim Evidence Quote</div>
        <div class="quote-box">${m.evidence ? `“${esc(m.evidence)}”` : `<span style="color:var(--ink-subtle);font-style:normal">No quote recorded (${esc(m.notes || m.status)}).</span>`}</div>
      </div>

      <div>
        <div class="kpi-label" style="margin-bottom:6px">Primary Source &amp; Archived Byte Digest</div>
        <dl class="meta-kv">
          <dt>Source ID</dt><dd class="mono">${esc(m.source_id || "—")}</dd>
          <dt>Publisher</dt><dd>${esc(src.publisher || "—")}</dd>
          <dt>Title</dt><dd>${esc(src.title || "—")}</dd>
          <dt>Source URL</dt><dd>${src.url ? `<a href="${esc(src.url)}" target="_blank" rel="noopener">${esc(src.url)}</a>` : "—"}</dd>
          <dt>Retrieved On</dt><dd class="mono">${esc(src.retrieved_on || "—")}</dd>
          <dt>Archived Copy</dt><dd class="mono">${esc(src.archived_copy || "—")} <span class="badge badge-neutral">${esc(src.archive_status || "—")}</span></dd>
        </dl>
        ${
          sha
            ? `<div class="sha-box" style="margin-top:8px">
                 <span>SHA-256: ${esc(sha)}</span>
                 <button type="button" class="btn btn-sm" data-copy-text="${esc(sha)}" data-copy-label="SHA-256 copied">Copy</button>
               </div>`
            : ""
        }
      </div>

      ${
        relatedHtml
          ? `<div>
               <div class="kpi-label" style="margin-bottom:6px">Affected Lag Segments</div>
               <div class="table-wrap">
                 <table class="data-table">
                   <thead><tr><th>Segment</th><th>Interval</th><th>Bound</th></tr></thead>
                   <tbody>${relatedHtml}</tbody>
                 </table>
               </div>
             </div>`
          : ""
      }

      <div>
        <div class="kpi-label" style="margin-bottom:6px">Cite this build · archive match unverified</div>
        <p>These links follow the current data. The digest identifies the loaded file.</p>
        <button class="btn btn-sm" data-copy-text="${esc(human)}">Copy evidence link</button>
        <a class="btn btn-sm" href="${esc(api)}">Current API record</a>
        <div class="cite-tabs" id="drawer-cite-tabs">
          <button type="button" class="cite-tab active" data-cite-style="investment_memo_footnote">Investment Memo</button>
          <button type="button" class="cite-tab" data-cite-style="lancet_nature">Lancet / Nature</button>
          <button type="button" class="cite-tab" data-cite-style="apa">APA</button>
          <button type="button" class="cite-tab" data-cite-style="bibtex">BibTeX</button>
          <button type="button" class="cite-tab" data-cite-style="inline">Inline</button>
        </div>
        <div class="code-block" id="drawer-cite-text">${esc(cites.investment_memo_footnote)}</div>
        <div style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap">
          <button type="button" class="btn btn-primary btn-sm" id="drawer-copy-cite">Copy Citation</button>
          <a class="btn btn-sm" href="/products/${esc(m.product_id)}/" data-route="/products/${esc(m.product_id)}/" data-close-drawer="1">Open Product Dossier</a>
          ${m.iso3 ? `<a class="btn btn-sm" href="/countries/${esc(m.iso3.toLowerCase())}/" data-route="/countries/${esc(m.iso3.toLowerCase())}/" data-close-drawer="1">Open ${esc(m.iso3)} Dossier</a>` : ""}
          <a class="btn btn-sm" href="${esc(store.bundle.repo_url)}/issues/new?template=submit_primary_evidence.yml&title=${encodeURIComponent(`[Evidence]: ${m.product_id} ${m.iso3 || "GLOBAL"} ${m.milestone_code}`)}" target="_blank" rel="noopener">Submit Primary Evidence ↗</a>
        </div>
      </div>
    `;

    // Wire citation tab switcher
    let activeStyle = "investment_memo_footnote";
    const tabsEl = bodyEl.querySelector("#drawer-cite-tabs");
    const textEl = bodyEl.querySelector("#drawer-cite-text");
    const copyBtn = bodyEl.querySelector("#drawer-copy-cite");
    tabsEl?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-cite-style]");
      if (!btn) return;
      activeStyle = btn.dataset.citeStyle;
      tabsEl.querySelectorAll(".cite-tab").forEach((b) => b.classList.toggle("active", b === btn));
      textEl.textContent = cites[activeStyle];
    });
    copyBtn?.addEventListener("click", () => copyText(cites[activeStyle], `${activeStyle} citation copied`));
  }

  backdrop.hidden = false;
  drawer.classList.add("open");
  drawer.setAttribute("aria-hidden", "false");
}

function closeProvenanceDrawer() {
  document.getElementById("drawer-backdrop").hidden = true;
  const drawer = document.getElementById("provenance-drawer");
  drawer.classList.remove("open");
  drawer.setAttribute("aria-hidden", "true");
}

/* =========================================================================
 * Connect Your AI Agent Modal
 * ========================================================================= */
function openAgentModal() {
  const origin = window.location.origin;
  const body = document.getElementById("agent-modal-body");

  const mcpStdioJson = JSON.stringify(
    {
      mcpServers: {
        "access-lag-atlas": {
          command: "python3",
          args: ["-m", "atlas", "mcp"],
        },
      },
    },
    null,
    2
  );
  const mcpHttpJson = JSON.stringify(
    {
      mcpServers: {
        "access-lag-atlas": {
          url: `${origin}/mcp`,
        },
      },
    },
    null,
    2
  );
  const duckdbSql = `duckdb -c "SELECT modality, COUNT(*) AS n, ROUND_EVEN(MEDIAN(lag_low_months),1) AS med_lo, ROUND_EVEN(MEDIAN(lag_high_months),1) AS med_hi FROM '${origin}/parquet/lags.parquet' WHERE status='computed' AND (bound IS NULL OR bound='') AND segment='Total' AND (modality != 'vaccine' OR role='first_introduction') AND (modality NOT IN ('medicine', 'diagnostic', 'biologic') OR m6_scope='national_programme') GROUP BY modality;"`;
  const curlCmd = `curl -s "${origin}/v1/lags?modality=vaccine&segment=Total&role=first_introduction&include_rows=false" | jq .summary`;
  const pyCode = `from atlas import AtlasClient\nwith AtlasClient() as client:\n    print(client.query_lags(modality="medicine", segment="Total", m6_scope="national_programme")["summary"])\n    print(client.trace_provenance("len_inj", "M6", "KEN")["milestone"]["source_sha256"])`;

  body.innerHTML = `
    <div class="notice-bar ok">
      <div><strong>Anti-Hallucination MCP Server (${esc(store.bundle.dataset_version)}):</strong> All 9 tools enforce clean-vs-bounded separation, preserve <code>[low, high]</code> precision intervals, and return SHA-256 byte provenance + build-aware citations.</div>
    </div>

    <div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
        <strong>1. Streamable HTTP MCP (Claude / Cursor / Antigravity / Remote Agents)</strong>
        <button type="button" class="btn btn-sm" data-copy-text="${esc(mcpHttpJson)}" data-copy-label="HTTP MCP config copied">Copy JSON</button>
      </div>
      <div class="code-block">${esc(mcpHttpJson)}</div>
    </div>

    <div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
        <strong>2. Local Stdio MCP (Zero-Network Local Repo)</strong>
        <button type="button" class="btn btn-sm" data-copy-text="${esc(mcpStdioJson)}" data-copy-label="Stdio MCP config copied">Copy JSON</button>
      </div>
      <div class="code-block">${esc(mcpStdioJson)}</div>
    </div>

    <div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
        <strong>3. DuckDB Zero-Download Parquet SQL</strong>
        <button type="button" class="btn btn-sm" data-copy-text="${esc(duckdbSql)}" data-copy-label="DuckDB command copied">Copy CLI</button>
      </div>
      <div class="code-block">${esc(duckdbSql)}</div>
    </div>

    <div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
        <strong>4. Read-Only REST API &amp; Python SDK</strong>
        <div style="display:flex;gap:6px">
          <button type="button" class="btn btn-sm" data-copy-text="${esc(curlCmd)}" data-copy-label="curl command copied">Copy curl</button>
          <button type="button" class="btn btn-sm" data-copy-text="${esc(pyCode)}" data-copy-label="Python snippet copied">Copy Python</button>
        </div>
      </div>
      <div class="code-block">${esc(curlCmd)}\n\n# Python SDK:\n${esc(pyCode)}</div>
    </div>

    <div style="display:flex;gap:10px;flex-wrap:wrap;padding-top:6px;border-top:1px solid var(--border)">
      <a class="btn btn-sm" href="/llms.txt" target="_blank">/llms.txt</a>
      <a class="btn btn-sm" href="/llms-full.txt" target="_blank">/llms-full.txt</a>
      <a class="btn btn-sm" href="/openapi.json" target="_blank">/openapi.json</a>
      <a class="btn btn-sm" href="/datapackage.json" target="_blank">/datapackage.json</a>
      <a class="btn btn-sm" href="/croissant.json" target="_blank">/croissant.json</a>
    </div>
  `;

  document.getElementById("agent-modal-backdrop").hidden = false;
}

function closeAgentModal() {
  document.getElementById("agent-modal-backdrop").hidden = true;
}

/* =========================================================================
 * View 1: Overview, KPI Strip, Investor Waterfall & 22×13 Heatmap
 * ========================================================================= */
// Medicine (DEC-2026-12-25-01), biologic (DEC-2026-12-28-04), and diagnostic (DEC-2026-12-28-05) headlines count national programmes only.
function defaultWfScope() {
  return state.wfModality === "medicine" || state.wfModality === "diagnostic" || state.wfModality === "biologic" ? "national_programme" : "";
}

// Broader registry names may match several products. Always let the reader choose.
let aliasRequest;
function bindSearch(root) {
  const input = root.querySelector("#atlas-search");
  const results = root.querySelector("#search-results");
  const count = root.querySelector("#search-count");
  const normalize = (value) => value.normalize("NFD").replace(/\p{M}/gu, "")
    .toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  let aliases = {};
  function update() {
    const term = normalize(input.value);
    const entries = [
      ...store.t.countries.map((c) => ["countries", c.iso3, c.name]),
      ...store.t.products.map((p) => ["products", p.product_id, p.display_name]),
    ];
    const matches = term ? entries.filter(([group, id, label]) =>
      [label, id, ...(aliases[group]?.[id] || [])].some((name) => normalize(name).includes(term))
    ) : [];
    count.textContent = term ? (matches.length ? `${matches.length} possible matches` : "No match in this atlas.") : "";
    results.innerHTML = matches.map(([group, id, label]) => {
      const path = `/${group}/${encodeURIComponent(id.toLowerCase())}/`;
      return `<a href="${path}" data-route="${path}">${esc(label)} (${esc(id)})</a>`;
    }).join("");
  }
  input.addEventListener("input", update);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      input.value = "";
      update();
    }
  });
  aliasRequest ??= fetch("/js/search.json").then((res) => res.json()).catch(() => ({}));
  aliasRequest.then((data) => {
    aliases = data;
    if (input.isConnected) update();
  });
}

function renderOverview(root) {
  const counts = store.getCorpusCounts();
  const vaxTotal = summarizeLags(store.filterLags({ modality: "vaccine", segment: "Total", role: "first_introduction" }));
  const medTotal = summarizeLags(store.filterLags({ modality: "medicine", segment: "Total", m6_scope: "national_programme" }));
  const waitFor = (group) =>
    store.t.findings.find((f) => f.figure === "total_M1_to_M6_counting_waiting" && f.group === group);
  const waitAll = waitFor("all vaccine types");
  const waitNoMenA = waitFor("all vaccine types except meningococcal A");
  const vaxPostPq = store.getPostPqShare("vaccine", "first_introduction");
  const medPostPq = store.getPostPqShare("medicine");

  // Dynamically identify fastest recent clean M1->M6 launch (M1 >= 2024)
  const recentClean = store
    .filterLags({ segment: "Total" })
    .filter((r) => r.status === "computed" && !r.bound && r.m1_year >= 2024)
    .sort((a, b) => Number(a.lag_low_months) - Number(b.lag_low_months));
  const fastestRecent = recentClean[0];

  // Filter rows for Investor Waterfall. Segments that do not end at rollout have no m6_scope, so a scope choice keeps them.
  const wfRole = state.wfModality === "vaccine" ? "first_introduction" : "";
  const wfBase = store
    .filterLags({
      modality: state.wfModality,
      role: wfRole,
      gavi_transition_phase: state.wfGavi,
      therapeutic_area: state.wfArea,
    })
    .filter((r) => !state.wfScope || !r.m6_scope || r.m6_scope === state.wfScope);

  const segOrder =
    state.wfModality === "vaccine"
      ? ["A", "B", "C", "D", "E", "PQ_to_rollout", "reg_to_rollout", "Total"]
      : ["A", "B", "C", "D", "E", "approval_to_registration", "approval_to_delivery", "registration_to_delivery", "Total"];

  const wfLegendColors = {
    vaccine: ["#0F766E", "#5EEAD4"],
    medicine: ["#B45309", "#FCD34D"],
    diagnostic: ["#4F46E5", "#A5B4FC"],
    biologic: ["#BE123C", "#FDA4AF"],
  };
  const [wfSwatchMain, wfSwatchCap] = wfLegendColors[state.wfModality] || wfLegendColors.vaccine;

  if (!segOrder.includes(state.wfSelectedSeg)) state.wfSelectedSeg = "Total";

  const segmentSummaries = segOrder.map((seg) => {
    const sub = wfBase.filter((r) => r.segment === seg);
    const { summary } = summarizeLags(sub);
    return { segment: seg, ...summary };
  });

  const selectedSegRows = wfBase
    .filter((r) => r.segment === state.wfSelectedSeg && (r.status === "computed" || r.status === "open"))
    .sort((a, b) => {
      if (Boolean(a.bound) !== Boolean(b.bound)) return a.bound ? 1 : -1;
      return Number(a.lag_low_months ?? 9999) - Number(b.lag_low_months ?? 9999);
    });
  const selectedSegStats = summarizeLags(wfBase.filter((r) => r.segment === state.wfSelectedSeg));

  const areas = [...new Set(store.t.products.filter((p) => p.modality === state.wfModality).map((p) => p.therapeutic_area))].sort();

  // Build complete Products × Countries Heatmap lookup
  const countriesSorted = [...store.t.countries].sort((a, b) => a.iso3.localeCompare(b.iso3));
  const productsSorted = [...store.t.products].sort((a, b) =>
    a.modality === b.modality
      ? a.display_name.localeCompare(b.display_name)
      : (MOD_ORDER[a.modality] ?? 9) - (MOD_ORDER[b.modality] ?? 9)
  );
  const totalLagMap = new Map(
    store.enrichedLags.filter((l) => l.segment === "Total").map((l) => [`${l.product_id}|${l.iso3}`, l])
  );

  const NO_M6 = { brand_unknown: ["brand ?", "brand used is not known"], not_needed: ["n/a", "vaccine not needed"] };
  const heatmapRowsHtml = productsSorted
    .map((p) => {
      const cells = countriesSorted
        .map((c) => {
          const l = totalLagMap.get(`${p.product_id}|${c.iso3}`);
          if (!l || l.status.startsWith("missing_")) {
            const [mark, why] = NO_M6[l?.role] ?? ["—", "M6 not found"];
            return `<td class="matrix-cell muted-cell" data-prov-product="${esc(p.product_id)}" data-prov-iso="${esc(c.iso3)}" data-prov-code="M6" title="${esc(p.display_name)} in ${esc(c.name)}: ${why}">${mark}</td>`;
          }
          if (l.status === "excluded_other_brand") {
            return `<td class="matrix-cell muted-cell" title="${esc(p.display_name)} in ${esc(c.name)}: other brand used">other</td>`;
          }
          if (l.status === "open") {
            return `<td class="matrix-cell open-cell" data-prov-product="${esc(p.product_id)}" data-prov-iso="${esc(c.iso3)}" data-prov-code="M6" title="${esc(p.display_name)} in ${esc(c.name)}: open lag (${l.lag_low_months}+ mo)">${Number(l.lag_low_months).toFixed(1)}+</td>`;
          }
          if (l.bound) {
            return `<td class="matrix-cell bound-cell" aria-label="${esc(p.display_name)} in ${esc(c.name)}: ${fmtLag(l.bound, l.lag_low_months, l.lag_high_months)}" data-prov-product="${esc(p.product_id)}" data-prov-iso="${esc(c.iso3)}" data-prov-code="M6" title="${esc(p.display_name)} in ${esc(c.name)}: ${fmtLag(l.bound, l.lag_low_months, l.lag_high_months)} [${l.bound}]">${fmtLag(l.bound, l.lag_low_months, l.lag_high_months, "")}</td>`;
          }
          return `<td class="matrix-cell" style="${heatBg(l.lag_low_months, p.modality)}" data-prov-product="${esc(p.product_id)}" data-prov-iso="${esc(c.iso3)}" data-prov-code="M6" title="${esc(p.display_name)} in ${esc(c.name)}: ${fmtInterval(l.lag_low_months, l.lag_high_months)} [clean]">${fmtLag("", l.lag_low_months, l.lag_high_months, "")}</td>`;
        })
        .join("");

      return `
        <tr>
          <td class="row-label">
            <a href="/products/${esc(p.product_id)}/" data-route="/products/${esc(p.product_id)}/" style="color:var(--ink);font-weight:600">${esc(p.display_name)}</a>
            <span class="badge ${modBadge(p.modality)}" style="margin-left:5px">${modShort(p.modality)}</span>
          </td>
          ${cells}
        </tr>`;
    })
    .join("");

  root.innerHTML = `
    <section class="hero">
      <div class="hero-eyebrow">Access Lag Atlas · Selected products and countries</div>
      <h1>How long from approval to delivery or programme rollout?</h1>
      <p class="hero-lead">
        Explore selected products and countries. Rollout can mean a pilot or a specific programme. It does not establish individual access. Missing evidence does not prove non-introduction. Select a date to inspect the quote and source.
      </p>
      <div class="atlas-search">
        <label for="atlas-search">Find a product or country</label>
        <input id="atlas-search" type="search" placeholder="Try lenacapavir, Nigeria or NGA" autocomplete="off" />
        <div id="search-count" role="status"></div>
        <div id="search-results"></div>
      </div>
      <nav class="entry-links" aria-label="Explore the evidence">
        <a class="btn btn-sm" href="/countries/" data-route="/countries/">What happened in a country?</a>
        <a class="btn btn-sm" href="/products/" data-route="/products/">How does a product compare?</a>
        <a class="btn btn-sm" href="/cohorts" data-route="/cohorts">Where are waits longest?</a>
      </nav>
    </section>

    <section class="kpi-grid">
      <div class="kpi-card accent-ink">
        <div class="kpi-label">Products and countries tracked</div>
        <div class="kpi-value">${counts.products} × ${counts.countries} <span style="font-size:14px;color:var(--ink-subtle)">(${counts.pairs} pairs)</span></div>
        <div class="kpi-sub">${counts.countryDated} pairs with any M3–M6 date · ${counts.registrationAndRollout} with both M3 and M6 · ${counts.sources} sources</div>
      </div>

      <div class="kpi-card accent-vax">
        <div class="kpi-label">Vaccines, Completed Introductions (M1 → M6)</div>
        <div class="kpi-value">${fmtInterval(vaxTotal.summary.median_low_months, vaxTotal.summary.median_high_months)}</div>
        <div class="kpi-sub">First introductions (n=${vaxTotal.summary.clean_pairs} clean · ${vaxTotal.summary.bounded_or_excluded_count} bounded or excluded)${vaxPostPq ? ` · <strong>${vaxPostPq.low_pct}%–${vaxPostPq.high_pct}% after WHO PQ</strong>` : ""}</div>
        ${waitAll && waitNoMenA ? `<div class="kpi-sub">${store.filterLags({ modality: "vaccine", segment: "Total", role: "not_introduced" }).length} product–country pairs marked not introduced. Counting ${waitAll.waiting} open country–vaccine-type waits: <strong>${fmtInterval(waitAll.median_low_months, waitAll.median_high_months)}</strong> (${fmtInterval(waitNoMenA.median_low_months, waitNoMenA.median_high_months)} without meningococcal A), estimated</div>` : ""}
      </div>

      <div class="kpi-card accent-med">
        <div class="kpi-label">Medicines, National Programmes (M1 → M6)</div>
        <div class="kpi-value">${fmtInterval(medTotal.summary.median_low_months, medTotal.summary.median_high_months)}</div>
        <div class="kpi-sub">${counts.countries} countries across 3 continents (n=${medTotal.summary.clean_pairs} clean · ${medTotal.summary.bounded_or_excluded_count} bounded excl.)${medPostPq ? ` · <strong>${medPostPq.low_pct}%–${medPostPq.high_pct}% after WHO PQ</strong> across all rollout types` : ""}</div>
      </div>

      <div class="kpi-card accent-ai">
        <div class="kpi-label">Fastest Recent Launch (M1 ≥ 2024)</div>
        <div class="kpi-value">${fastestRecent ? fmtInterval(fastestRecent.lag_low_months, fastestRecent.lag_high_months) : "—"}</div>
        <div class="kpi-sub">${fastestRecent ? `<a href="/products/${esc(fastestRecent.product_id)}/" data-route="/products/${esc(fastestRecent.product_id)}/">${esc(fastestRecent.display_name)}</a> in ${esc(fastestRecent.country_name)} (${esc(fastestRecent.m6_scope)})` : "No recent launches"}</div>
      </div>
    </section>

    <section class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Investor Bottleneck Waterfall (M1 → M6)</h2>
          <p class="panel-subtitle">Clean unbounded medians with dashed interval precision caps. Click any segment bar to inspect contributing country pairs and verify quotes.</p>
        </div>
        <div class="segmented" id="wf-modality-toggle">
          <button type="button" data-wf-mod="vaccine" class="${state.wfModality === "vaccine" ? "active" : ""}">Vaccines</button>
          <button type="button" data-wf-mod="medicine" class="${state.wfModality === "medicine" ? "active" : ""}">Medicines</button>
          <button type="button" data-wf-mod="diagnostic" class="${state.wfModality === "diagnostic" ? "active" : ""}">Diagnostics</button>
          <button type="button" data-wf-mod="biologic" class="${state.wfModality === "biologic" ? "active" : ""}">Biologics</button>
        </div>
      </div>

      <div class="filter-bar">
        <div class="filter-group">
          <label for="wf-scope">M6 Rollout Scope</label>
          <select id="wf-scope">
            <option value="">All scopes (with warning)</option>
            <option value="national_programme" ${state.wfScope === "national_programme" ? "selected" : ""}>national_programme</option>
            <option value="ministry_pilot" ${state.wfScope === "ministry_pilot" ? "selected" : ""}>ministry_pilot</option>
            <option value="policy_adoption" ${state.wfScope === "policy_adoption" ? "selected" : ""}>policy_adoption</option>
            <option value="clinic_network_sample" ${state.wfScope === "clinic_network_sample" ? "selected" : ""}>clinic_network_sample</option>
          </select>
        </div>
        <div class="filter-group">
          <label for="wf-gavi">Gavi Transition Phase</label>
          <select id="wf-gavi">
            <option value="">All ${counts.countries} countries</option>
            <option value="initial_self_financing" ${state.wfGavi === "initial_self_financing" ? "selected" : ""}>initial_self_financing</option>
            <option value="preparatory_transition" ${state.wfGavi === "preparatory_transition" ? "selected" : ""}>preparatory_transition</option>
            <option value="accelerated_transition" ${state.wfGavi === "accelerated_transition" ? "selected" : ""}>accelerated_transition</option>
            <option value="not_eligible" ${state.wfGavi === "not_eligible" ? "selected" : ""}>not_eligible</option>
          </select>
        </div>
        <div class="filter-group">
          <label for="wf-area">Therapeutic Area</label>
          <select id="wf-area">
            <option value="">All areas</option>
            ${areas.map((a) => `<option value="${esc(a)}" ${state.wfArea === a ? "selected" : ""}>${esc(a)}</option>`).join("")}
          </select>
        </div>
        <button type="button" class="btn btn-sm" id="wf-reset" style="margin-top:14px">Reset Filters</button>
      </div>

      <div class="chart-wrap">
        ${renderWaterfallSvg(segmentSummaries, { modality: state.wfModality, selectedSegment: state.wfSelectedSeg })}
      </div>

      <div class="chart-legend">
        <span class="legend-item"><span class="legend-swatch" style="background:${wfSwatchMain}"></span>Clean median (low)</span>
        <span class="legend-item"><span class="legend-swatch" style="background:${wfSwatchCap};border:1px dashed var(--ink-muted)"></span>Date-precision interval cap (high)</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#FEF3C7;border:1px dashed #F59E0B"></span>0 clean pairs (bounded/excluded only)</span>
      </div>

      <div style="margin-top:20px;padding-top:16px;border-top:1px solid var(--border)">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px">
          <div>
            <strong>Selected Segment: ${esc(SEGMENT_LABELS[state.wfSelectedSeg] || state.wfSelectedSeg)}</strong>
            <span class="badge badge-clean" style="margin-left:8px">${selectedSegStats.summary.clean_pairs} clean</span>
            ${selectedSegStats.summary.bounded_or_excluded_count ? `<span class="badge badge-bound">${selectedSegStats.summary.bounded_or_excluded_count} bounded/excl</span>` : ""}
            ${selectedSegStats.summary.open_count ? `<span class="badge badge-neutral">${selectedSegStats.summary.open_count} open</span>` : ""}
          </div>
          <span style="font-size:12px;color:var(--ink-subtle)">Click any date pill to verify SHA-256 provenance</span>
        </div>

        ${selectedSegStats.warnings.map((w) => `<div class="notice-bar warn">${esc(w)}</div>`).join("")}

        <div class="table-wrap" style="max-height:320px;overflow-y:auto">
          <table class="data-table">
            <thead>
              <tr>
                <th>Product</th>
                <th>Country</th>
                <th>From (${esc(selectedSegRows[0]?.from_code || "A")})</th>
                <th>To (${esc(selectedSegRows[0]?.to_code || "B")})</th>
                <th>Lag Interval</th>
                <th>Bound / Status</th>
                <th>M6 Scope</th>
              </tr>
            </thead>
            <tbody>
              ${
                selectedSegRows.length
                  ? selectedSegRows
                      .slice(0, 80)
                      .map(
                        (r) => `
                      <tr>
                        <td><a href="/products/${esc(r.product_id)}/" data-route="/products/${esc(r.product_id)}/"><strong>${esc(r.display_name)}</strong></a></td>
                        <td><a href="/countries/${esc(r.iso3.toLowerCase())}/" data-route="/countries/${esc(r.iso3.toLowerCase())}/">${esc(r.country_name)} (${esc(r.iso3)})</a></td>
                        <td>
                          <button type="button" class="click-date" data-prov-product="${esc(r.product_id)}" data-prov-iso="${r.from_code === "M1" || r.from_code === "M2" ? "" : esc(r.iso3)}" data-prov-code="${esc(r.from_code)}">${esc(r.from_date || "—")}</button>
                        </td>
                        <td>
                          <button type="button" class="click-date ${r.bound ? "has-caveat" : ""}" data-prov-product="${esc(r.product_id)}" data-prov-iso="${r.to_code === "M1" || r.to_code === "M2" ? "" : esc(r.iso3)}" data-prov-code="${esc(r.to_code)}">${esc(r.to_date || (r.status === "open" ? "not yet" : "—"))}</button>
                        </td>
                        <td class="mono">${r.status === "open" ? `${Number(r.lag_low_months).toFixed(1)}+ mo` : `${fmtLag(r.bound, r.lag_low_months, r.lag_high_months)}`}</td>
                        <td>${r.bound ? `<span class="badge ${r.bound === "excluded" ? "badge-excl" : "badge-bound"}">${esc(r.bound)}</span>` : r.status === "open" ? `<span class="badge badge-neutral">open</span>` : `<span class="badge badge-clean">clean</span>`}</td>
                        <td>${r.m6_scope ? `<span class="badge badge-neutral">${esc(r.m6_scope)}</span>` : "—"}</td>
                      </tr>`
                      )
                      .join("")
                  : `<tr><td colspan="7" style="text-align:center;color:var(--ink-subtle);padding:18px">No computed or open pairs in this segment under current filters.</td></tr>`
              }
            </tbody>
          </table>
        </div>
      </div>
    </section>

    <section class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Complete ${counts.products} × ${counts.countries} Access Lag Heatmap (Total M1 → M6, Months)</h2>
          <p class="panel-subtitle">Click any cell to open its M6 Click-to-Verify Provenance Drawer. Striped cells indicate bounded lags (<code>≤</code> upper bound, <code>≥</code> lower bound); <code>+</code> indicates an open lag. <code>—</code> no date found, <code>other</code> another brand is used, <code>brand ?</code> brand not known, <code>n/a</code> vaccine not needed.</p>
        </div>
      </div>
      <div class="matrix-wrap">
        <table class="matrix-table">
          <thead>
            <tr>
              <th style="text-align:left;position:sticky;left:0;z-index:3">Product</th>
              ${countriesSorted.map((c) => `<th><a href="/countries/${esc(c.iso3.toLowerCase())}/" data-route="/countries/${esc(c.iso3.toLowerCase())}/" style="color:var(--ink)" title="${esc(c.name)}">${esc(c.iso3)}</a></th>`).join("")}
            </tr>
          </thead>
          <tbody>${heatmapRowsHtml}</tbody>
        </table>
      </div>
    </section>
  `;

  bindSearch(root);
  // Wire Overview controls
  root.querySelectorAll("[data-wf-mod]").forEach((btn) =>
    btn.addEventListener("click", () => {
      state.wfModality = btn.dataset.wfMod;
      state.wfScope = defaultWfScope();
      state.wfArea = "";
      renderCurrentRoute();
    })
  );
  root.querySelector("#wf-scope")?.addEventListener("change", (e) => {
    state.wfScope = e.target.value;
    renderCurrentRoute();
  });
  root.querySelector("#wf-gavi")?.addEventListener("change", (e) => {
    state.wfGavi = e.target.value;
    renderCurrentRoute();
  });
  root.querySelector("#wf-area")?.addEventListener("change", (e) => {
    state.wfArea = e.target.value;
    renderCurrentRoute();
  });
  root.querySelector("#wf-reset")?.addEventListener("click", () => {
    state.wfScope = defaultWfScope();
    state.wfGavi = "";
    state.wfArea = "";
    state.wfSelectedSeg = "Total";
    renderCurrentRoute();
  });
  root.querySelectorAll("[data-waterfall-segment]").forEach((g) =>
    g.addEventListener("click", () => {
      state.wfSelectedSeg = g.dataset.waterfallSegment;
      renderCurrentRoute();
    })
  );
}

/* =========================================================================
 * View 2: Cohort Acceleration Curves & Regulatory Pathways
 * ========================================================================= */
function renderCohorts(root) {
  const totalRows = store.filterLags({ segment: "Total" }).filter((r) => {
    if (state.cohortModality !== "all" && r.modality !== state.cohortModality) return false;
    if (r.modality === "vaccine" && r.role !== "first_introduction") return false;
    if ((r.modality === "medicine" || r.modality === "diagnostic" || r.modality === "biologic") && r.m6_scope !== "national_programme") return false;
    return true;
  });

  const rpRows = store.getRegulatoryPathwayBreakdown();
  const medScopes = ["national_programme", "policy_adoption", "ministry_pilot", "clinic_network_sample"].map((sc) => {
    const sub = store.filterLags({ modality: "medicine", segment: "Total", m6_scope: sc });
    return { scope: sc, ...summarizeLags(sub).summary };
  });

  root.innerHTML = `
    <section class="hero">
      <div class="hero-eyebrow">Temporal Compression &amp; Institutional Channels</div>
      <h1>Cohort Acceleration Curves &amp; Regulatory Pathways</h1>
      <p class="hero-lead">Are newer global health products reaching African patients faster than 2006–2012 launches? And how do WHO Collaborative Registration (<code>who_crp</code>) and harmonized <code>m6_scope</code> levels change the picture?</p>
    </section>

    <section class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Cohort Acceleration Curve (M1 Approval Year vs. Total M1 → M6 Lag)</h2>
          <p class="panel-subtitle">Trend lines connect clean unbounded cohort medians only. Diamonds plot bounded pairs (e.g., R21 <code>≥ lower_bound</code>) without polluting clean medians. Click any point to verify provenance.</p>
        </div>
        <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
          <div class="segmented">
            <button type="button" data-coh-mod="all" class="${state.cohortModality === "all" ? "active" : ""}">All</button>
            <button type="button" data-coh-mod="vaccine" class="${state.cohortModality === "vaccine" ? "active" : ""}">Vaccines</button>
            <button type="button" data-coh-mod="medicine" class="${state.cohortModality === "medicine" ? "active" : ""}">Medicines</button>
            <button type="button" data-coh-mod="diagnostic" class="${state.cohortModality === "diagnostic" ? "active" : ""}">Diagnostics</button>
            <button type="button" data-coh-mod="biologic" class="${state.cohortModality === "biologic" ? "active" : ""}">Biologics</button>
          </div>
          <label style="display:inline-flex;align-items:center;gap:6px;font-size:12.5px;cursor:pointer">
            <input type="checkbox" id="coh-show-bounded" ${state.cohortShowBounded ? "checked" : ""} />
            Show bounded diamonds
          </label>
        </div>
      </div>

      <div class="chart-wrap">${renderCohortAccelerationSvg(totalRows, { showBounded: state.cohortShowBounded })}</div>

      <div class="chart-legend">
        <span class="legend-item"><span class="legend-swatch" style="background:#0F766E;border-radius:99px"></span>Vaccine clean pair (whisker = precision interval)</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#B45309;border-radius:99px"></span>Medicine clean pair (national programmes)</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#4F46E5;border-radius:99px"></span>Diagnostic clean pair</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#BE123C;border-radius:99px"></span>Biologic clean pair</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#FFFFFF;border:2px solid var(--ink-muted);transform:rotate(45deg)"></span>Bounded pair (excluded from clean trend line)</span>
      </div>
    </section>

    <div class="two-col">
      <section class="panel">
        <h2 class="panel-title">National Regulatory Pathways (M3)</h2>
        <p class="panel-subtitle" style="margin-bottom:12px">WHO CRP registrations carry <code>upper_bound</code> caveats because an earlier non-CRP registration cannot be ruled out.</p>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Modality</th>
                <th>Pathway</th>
                <th>Found</th>
                <th>PQ→M3 Clean</th>
                <th>PQ→M3 Upper-Bound</th>
              </tr>
            </thead>
            <tbody>
              ${rpRows
                .map(
                  (r) => `
                  <tr>
                    <td><span class="badge ${modBadge(r.modality)}">${esc(r.modality)}</span></td>
                    <td><code>${esc(r.regulatory_pathway)}</code></td>
                    <td class="mono">${r.found}</td>
                    <td class="mono">${r.clean_n ? `${fmtInterval(r.clean_med_lo, r.clean_med_hi)} (n=${r.clean_n})` : "0 clean"}</td>
                    <td class="mono">${r.ub_n ? `≤ ${Number(r.ub_med_hi).toFixed(1)} mo (n=${r.ub_n})` : "—"}</td>
                  </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </section>

      <section class="panel">
        <h2 class="panel-title">Medicine Rollout by <code>m6_scope</code></h2>
        <p class="panel-subtitle" style="margin-bottom:12px">Per <code>DEC-2026-12-22-03</code>, national programmes, pilots, policy adoption, and clinic research networks are always tagged separately.</p>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>M6 Scope</th>
                <th>Clean n</th>
                <th>Clean Median</th>
                <th>Bounded / Excl</th>
              </tr>
            </thead>
            <tbody>
              ${medScopes
                .map(
                  (s) => `
                  <tr>
                    <td><code>${esc(s.scope)}</code></td>
                    <td class="mono">${s.clean_pairs}</td>
                    <td class="mono">${s.clean_pairs ? fmtInterval(s.median_low_months, s.median_high_months) : "None (all bounded)"}</td>
                    <td class="mono">${s.bounded_or_excluded_count}</td>
                  </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  `;

  root.querySelectorAll("[data-coh-mod]").forEach((btn) =>
    btn.addEventListener("click", () => {
      state.cohortModality = btn.dataset.cohMod;
      renderCurrentRoute();
    })
  );
  root.querySelector("#coh-show-bounded")?.addEventListener("change", (e) => {
    state.cohortShowBounded = e.target.checked;
    renderCurrentRoute();
  });
}

/* =========================================================================
 * View 3: Price-vs-Lag Explorer
 * ========================================================================= */
function renderPrices(root) {
  const priceModOrder = { medicine: 0, diagnostic: 1, vaccine: 2, biologic: 3 };
  const products = [...store.t.products].sort((a, b) =>
    a.modality === b.modality
      ? a.display_name.localeCompare(b.display_name)
      : (priceModOrder[a.modality] ?? 9) - (priceModOrder[b.modality] ?? 9)
  );
  const selProd = store.productById.get(state.priceProduct) || products[0];
  const series = store.t.prices_annual.filter(
    (r) =>
      r.product_id === selProd.product_id &&
      (selProd.modality === "vaccine" || r.scope === "global_fund_worldwide")
  );

  // Price summary stats for selected product
  const numVals = series
    .map((r) => ({ yr: Number(r.year), val: Number(selProd.modality === "vaccine" ? r.price_low : r.median_price), cur: r.currency, unit: r.unit }))
    .filter((d) => !Number.isNaN(d.val) && d.val > 0)
    .sort((a, b) => a.yr - b.yr);
  const peak = numVals.length ? Math.max(...numVals.map((d) => d.val)) : null;
  const latest = numVals.length ? numVals[numVals.length - 1] : null;
  const dropPct = peak && latest ? ((peak - latest.val) / peak) * 100 : null;

  // Enriched lag_prices for scatter & table
  const lagPrices = store.t.lag_prices
    .map((lp) => {
      const p = store.productById.get(lp.product_id) || {};
      const ctx = store.contextByIso.get(lp.iso3) || {};
      return {
        ...lp,
        display_name: p.display_name || lp.product_id,
        country_name: ctx.country_name || lp.iso3,
        gavi_transition_phase: ctx.gavi_transition_phase || "unknown",
        world_bank_income_group: ctx.world_bank_income_group || "",
      };
    })
    .filter((r) => state.priceScatterModality === "all" || r.modality === state.priceScatterModality);

  const selectedProductPairs = lagPrices.filter((r) => r.product_id === selProd.product_id);

  root.innerHTML = `
    <section class="hero">
      <div class="hero-eyebrow">Affordability &amp; Market Shaping</div>
      <h1>Unit Price Trajectories vs. Access Lags</h1>
      <p class="hero-lead">Nominal Global Fund PQR delivery prices (USD) for essential medicines and UNICEF Supply Division Gavi FCA awards (original USD/EUR, never FX-converted) joined with access lags and Gavi transition tiers.</p>
    </section>

    <div class="notice-bar">
      <strong>Price Integrity Rules (DEC-2026-12-22-02):</strong> Currencies are preserved in original published denominations (USD or EUR; never converted). Forecast years are excluded. Donated first doses (e.g., MVIP Mosquirix, HPV demos) carry no price. Global Fund medicine prices reflect Global Fund procurement only.
    </div>

    <div class="two-col">
      <section class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">Annual Unit Price Trajectory</h2>
            <p class="panel-subtitle">Select any tracked product to inspect its published price curve.</p>
          </div>
          <select id="price-prod-select">
            ${products
              .map(
                (p) =>
                  `<option value="${esc(p.product_id)}" ${p.product_id === selProd.product_id ? "selected" : ""}>[${modShort(p.modality)}] ${esc(p.display_name)}</option>`
              )
              .join("")}
          </select>
        </div>

        ${
          latest
            ? `<div style="display:flex;gap:14px;flex-wrap:wrap;margin-bottom:12px">
                 <span class="badge badge-neutral">Peak: ${esc(latest.cur)} ${peak.toFixed(peak < 1 ? 4 : 2)} / ${esc(latest.unit)}</span>
                 <span class="badge badge-clean">Latest (${latest.yr}): ${esc(latest.cur)} ${latest.val.toFixed(latest.val < 1 ? 4 : 2)} / ${esc(latest.unit)}</span>
                 ${dropPct > 0.5 ? `<span class="badge badge-ai">-${dropPct.toFixed(1)}% from peak</span>` : ""}
               </div>`
            : ""
        }

        <div class="chart-wrap">${renderPriceTrajectorySvg(series, { productName: selProd.display_name, modality: selProd.modality })}</div>
      </section>

      <section class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">Price vs. Headline Access Lag</h2>
            <p class="panel-subtitle">Click any dot or diamond to open the pair's M6 Provenance Drawer.</p>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap">
            <select id="price-scatter-mod">
              <option value="all" ${state.priceScatterModality === "all" ? "selected" : ""}>All modalities</option>
              <option value="medicine" ${state.priceScatterModality === "medicine" ? "selected" : ""}>Medicines (USD)</option>
              <option value="diagnostic" ${state.priceScatterModality === "diagnostic" ? "selected" : ""}>Diagnostics (USD)</option>
              <option value="vaccine" ${state.priceScatterModality === "vaccine" ? "selected" : ""}>Vaccines (USD/EUR)</option>
            </select>
            <select id="price-scatter-metric">
              <option value="first_price" ${state.priceScatterMetric === "first_price" ? "selected" : ""}>Unit Price</option>
              <option value="cost_person" ${state.priceScatterMetric === "cost_person" ? "selected" : ""}>Cost / Person (USD)</option>
            </select>
          </div>
        </div>

        <div class="chart-wrap">${renderPriceVsLagSvg(lagPrices, { metric: state.priceScatterMetric })}</div>

        <div class="chart-legend">
          <span class="legend-item"><span class="legend-swatch" style="background:#0F766E;border-radius:99px"></span>Initial self-financing</span>
          <span class="legend-item"><span class="legend-swatch" style="background:#4338CA;border-radius:99px"></span>Preparatory transition</span>
          <span class="legend-item"><span class="legend-swatch" style="background:#B45309;border-radius:99px"></span>Accelerated transition</span>
          <span class="legend-item"><span class="legend-swatch" style="background:#6B7280;border-radius:99px"></span>Not eligible (MIC/non-Gavi)</span>
        </div>
      </section>
    </div>

    <section class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">${esc(selProd.display_name)} — Country Lags &amp; Pricing Table</h2>
          <p class="panel-subtitle">Click any country to open its Country Dossier or click a lag to verify M6 provenance.</p>
        </div>
        <a class="btn btn-sm" href="/products/${esc(selProd.product_id)}/" data-route="/products/${esc(selProd.product_id)}/">Open Full Product Dossier →</a>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Country</th>
              <th>Gavi Phase</th>
              <th>Headline Lag</th>
              <th>First Delivery Price</th>
              <th>Latest Price</th>
              <th>Cost / Person (First → Latest USD)</th>
              <th>Note</th>
            </tr>
          </thead>
          <tbody>
            ${selectedProductPairs
              .map(
                (r) => `
                <tr>
                  <td><a href="/countries/${esc(r.iso3.toLowerCase())}/" data-route="/countries/${esc(r.iso3.toLowerCase())}/"><strong>${esc(r.country_name)}</strong> (${esc(r.iso3)})</a></td>
                  <td><span class="badge badge-neutral">${esc(fmtPhase(r.gavi_transition_phase))}</span></td>
                  <td>
                    <button type="button" class="click-date ${r.headline_lag_bound ? "has-caveat" : ""}" data-prov-product="${esc(r.product_id)}" data-prov-iso="${esc(r.iso3)}" data-prov-code="M6">
                      ${r.headline_lag_status === "computed" ? `${fmtLag(r.headline_lag_bound, r.headline_lag_low_months, r.headline_lag_high_months)}` : esc(r.headline_lag_status)}
                    </button>
                  </td>
                  <td class="mono">${r.first_delivery_price_low !== null ? `${esc(r.first_delivery_currency)} ${Number(r.first_delivery_price_low).toFixed(r.first_delivery_price_low < 1 ? 4 : 2)}` : "—"}</td>
                  <td class="mono">${r.latest_price_low !== null ? `${esc(r.latest_currency)} ${Number(r.latest_price_low).toFixed(r.latest_price_low < 1 ? 4 : 2)} (${esc(r.latest_year)})` : "—"}</td>
                  <td class="mono">${r.cost_per_person_first_usd !== null ? `$${Number(r.cost_per_person_first_usd).toFixed(2)} → $${Number(r.cost_per_person_latest_usd ?? r.cost_per_person_first_usd).toFixed(2)}` : "—"}</td>
                  <td style="font-size:11.5px;color:var(--ink-subtle)">${esc(r.price_note || "")}</td>
                </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </section>
  `;

  root.querySelector("#price-prod-select")?.addEventListener("change", (e) => {
    state.priceProduct = e.target.value;
    renderCurrentRoute();
  });
  root.querySelector("#price-scatter-mod")?.addEventListener("change", (e) => {
    state.priceScatterModality = e.target.value;
    renderCurrentRoute();
  });
  root.querySelector("#price-scatter-metric")?.addEventListener("change", (e) => {
    state.priceScatterMetric = e.target.value;
    renderCurrentRoute();
  });
}

/* =========================================================================
 * View 4: Product Directory (/products) & Canonical Product Dossier (/products/:id)
 * ========================================================================= */
function renderProductsDirectory(root) {
  const q = state.prodSearch.trim().toLowerCase();
  const prods = store.t.products.filter((p) => {
    if (state.prodModality !== "all" && p.modality !== state.prodModality) return false;
    if (q && !`${p.product_id} ${p.display_name} ${p.therapeutic_area} ${p.manufacturer}`.toLowerCase().includes(q)) return false;
    return true;
  });

  const cards = prods
    .map((p) => {
      const headlineSeg = p.modality === "biologic" ? "approval_to_registration" : "Total";
      const headlineLabel = p.modality === "biologic" ? "M1→M3" : "Median";
      const totals = store.filterLags({ product_id: p.product_id, segment: headlineSeg });
      const { summary } = summarizeLags(totals);
      const m1 = store.m1ByProduct.get(p.product_id);
      return `
        <a class="entity-card" href="/products/${esc(p.product_id)}/" data-route="/products/${esc(p.product_id)}/">
          <div class="entity-card-top">
            <span class="badge ${modBadge(p.modality)}">${esc(p.modality)} · ${esc(p.therapeutic_area)}</span>
            <span class="mono" style="font-size:11px;color:var(--ink-subtle)">M1 ${esc(m1?.date?.slice(0, 4) || "—")}</span>
          </div>
          <h3>${esc(p.display_name)}</h3>
          <div style="font-size:12px;color:var(--ink-muted)">${esc(p.specification || p.definition || "")}</div>
          <div class="entity-card-metrics">
            <span><strong>${headlineLabel}:</strong> <span class="mono">${summary.clean_pairs ? fmtInterval(summary.median_low_months, summary.median_high_months) : "0 clean"}</span></span>
            <span><strong>Clean:</strong> ${summary.clean_pairs}</span>
            ${summary.bounded_or_excluded_count ? `<span style="color:var(--warn)"><strong>Bounded:</strong> ${summary.bounded_or_excluded_count}</span>` : ""}
            ${summary.open_count ? `<span><strong>Open:</strong> ${summary.open_count}</span>` : ""}
          </div>
        </a>`;
    })
    .join("");

  root.innerHTML = `
    <section class="hero">
      <div class="hero-eyebrow">Canonical Product Dossiers</div>
      <h1>All ${store.t.products.length} Tracked Essential Health Products</h1>
      <p class="hero-lead">Select any vaccine, medicine, diagnostic, or biologic to inspect its ${store.t.countries.length}-country M1–M6 swimlane timeline, SHA-256 provenance, caveats, price trajectory, and build-aware citation.</p>
    </section>

    <div class="filter-bar">
      <input type="search" id="prod-search" placeholder="Filter by product, disease, or manufacturer…" value="${esc(state.prodSearch)}" style="min-width:260px;flex:1" />
      <div class="segmented">
        <button type="button" data-p-mod="all" class="${state.prodModality === "all" ? "active" : ""}">All (${store.t.products.length})</button>
        <button type="button" data-p-mod="vaccine" class="${state.prodModality === "vaccine" ? "active" : ""}">Vaccines (${store.t.products.filter((p) => p.modality === "vaccine").length})</button>
        <button type="button" data-p-mod="medicine" class="${state.prodModality === "medicine" ? "active" : ""}">Medicines (${store.t.products.filter((p) => p.modality === "medicine").length})</button>
        <button type="button" data-p-mod="diagnostic" class="${state.prodModality === "diagnostic" ? "active" : ""}">Diagnostics (${store.t.products.filter((p) => p.modality === "diagnostic").length})</button>
        <button type="button" data-p-mod="biologic" class="${state.prodModality === "biologic" ? "active" : ""}">Biologics (${store.t.products.filter((p) => p.modality === "biologic").length})</button>
      </div>
    </div>

    <div class="card-grid">${cards}</div>
  `;

  root.querySelector("#prod-search")?.addEventListener("input", (e) => {
    state.prodSearch = e.target.value;
    renderCurrentRoute();
  });
  root.querySelectorAll("[data-p-mod]").forEach((btn) =>
    btn.addEventListener("click", () => {
      state.prodModality = btn.dataset.pMod;
      renderCurrentRoute();
    })
  );
}

function renderProductDossier(root, productId) {
  const p = store.productById.get(productId);
  if (!p) {
    root.innerHTML = `<div class="notice-bar danger">Unknown product ID <code>${esc(productId)}</code>. <a href="/products/" data-route="/products/">Return to Products directory</a>.</div>`;
    return;
  }

  const m1 = store.milestoneByKey.get(`${productId}||M1`);
  const m2 = store.milestoneByKey.get(`${productId}||M2`);
  const isBio = p.modality === "biologic";
  const headlineSeg = isBio ? "approval_to_registration" : "Total";
  const headlineKpiLabel = isBio
    ? "Clean Approval → Registration Lag (M1 → M3)"
    : "Clean Unbounded Total Lag (M1 → M6)";
  const headlineColLabel = isBio ? "M1 → M3 Reg Lag" : "Total Lag";
  const totalLags = store.filterLags({ product_id: productId, segment: headlineSeg });
  const { summary, warnings } = summarizeLags(totalLags);
  const priceByIso = new Map(store.t.lag_prices.filter((lp) => lp.product_id === productId).map((lp) => [lp.iso3, lp]));
  const totalByIso = new Map(totalLags.map((l) => [l.iso3, l]));
  const annualSeries = store.t.prices_annual.filter(
    (r) => r.product_id === productId && (p.modality === "vaccine" || r.scope === "global_fund_worldwide")
  );
  const cites = store.formatCitations(`Product Dossier: ${p.product_id}`);

  const countriesSorted = [...store.t.countries].sort((a, b) => a.name.localeCompare(b.name));
  const tableRows = countriesSorted
    .map((c) => {
      const cellBtn = (code) => {
        const m = store.milestoneByKey.get(`${productId}|${c.iso3}|${code}`);
        if (!m || m.status !== "found") return `<span style="color:var(--ink-subtle)">${esc(m?.status || "—")}</span>`;
        const hasCav = (store.caveatsByKey.get(`${productId}|${c.iso3}|${code}`) || []).length > 0;
        return `<button type="button" class="click-date ${hasCav ? "has-caveat" : ""}" data-prov-product="${esc(productId)}" data-prov-iso="${esc(c.iso3)}" data-prov-code="${code}">${esc(m.date)}</button>`;
      };
      const lg = totalByIso.get(c.iso3);
      const pr = priceByIso.get(c.iso3);
      return `
        <tr>
          <td><a href="/countries/${esc(c.iso3.toLowerCase())}/" data-route="/countries/${esc(c.iso3.toLowerCase())}/"><strong>${esc(c.name)}</strong> (${esc(c.iso3)})</a></td>
          <td>${cellBtn("M3")}</td>
          <td>${cellBtn("M4")}</td>
          <td>${cellBtn("M5")}</td>
          <td>${cellBtn("M6")}</td>
          <td class="mono">${lg?.status === "computed" ? `${fmtLag(lg.bound, lg.lag_low_months, lg.lag_high_months)}` : esc(lg?.status || "—")}</td>
          <td>${lg?.bound ? `<span class="badge ${lg.bound === "excluded" ? "badge-excl" : "badge-bound"}">${esc(lg.bound)}</span>` : lg?.status === "computed" ? `<span class="badge badge-clean">clean</span>` : `<span class="badge badge-neutral">${esc(lg?.status || "—")}</span>`}</td>
          <td class="mono">${pr?.latest_price_low !== null && pr?.latest_price_low !== undefined ? `${esc(pr.latest_currency)} ${Number(pr.latest_price_low).toFixed(pr.latest_price_low < 1 ? 4 : 2)}` : "—"}</td>
        </tr>`;
    })
    .join("");

  root.innerHTML = `
    <div class="breadcrumb">
      <a href="/products/" data-route="/products/">Products</a> <span>/</span> <span>${esc(p.display_name)}</span>
    </div>

    <section class="hero">
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px">
        <span class="badge ${modBadge(p.modality)}">${esc(p.modality)}</span>
        <span class="badge badge-neutral">${esc(p.therapeutic_area)}</span>
        <span class="badge badge-neutral">${esc(p.entity_granularity)}</span>
        <span class="mono" style="font-size:12px;color:var(--ink-subtle)">id: ${esc(p.product_id)}</span>
      </div>
      <h1>${esc(p.display_name)}</h1>
      <p class="hero-lead">${esc(p.specification || p.definition || "")} · Manufacturer/Holder: ${esc(p.manufacturer || "Generic / multiple")} · NRA of record: ${esc(p.nra_of_record || "—")}</p>
    </section>

    <section class="kpi-grid">
      <div class="kpi-card accent-ink">
        <div class="kpi-label">M1 · First Approval</div>
        <div class="kpi-value" style="font-size:20px">
          <button type="button" class="click-date ${(store.caveatsByKey.get(`${productId}||M1`) || []).length ? "has-caveat" : ""}" data-prov-product="${esc(productId)}" data-prov-iso="" data-prov-code="M1">${esc(m1?.date || "—")} (${esc(m1?.date_precision || "—")})</button>
        </div>
        <div class="kpi-sub">${esc(p.approval_route || "Click date to verify SHA-256 provenance")}</div>
      </div>

      <div class="kpi-card accent-ai">
        <div class="kpi-label">M2 · WHO PQ / Tentative Approval</div>
        <div class="kpi-value" style="font-size:20px">
          <button type="button" class="click-date" data-prov-product="${esc(productId)}" data-prov-iso="" data-prov-code="M2">${esc(m2?.date || "—")} (${esc(m2?.date_precision || "—")})</button>
        </div>
        <div class="kpi-sub">WHO IDs: ${esc(p.who_product_ids || "—")}</div>
      </div>

      <div class="kpi-card ${p.modality === "vaccine" ? "accent-vax" : "accent-med"}">
        <div class="kpi-label">${headlineKpiLabel}</div>
        <div class="kpi-value">${summary.clean_pairs ? fmtInterval(summary.median_low_months, summary.median_high_months) : "No clean median"}</div>
        <div class="kpi-sub">Clean n=${summary.clean_pairs} · Bounded/excl: ${summary.bounded_or_excluded_count} · Open: ${summary.open_count}</div>
      </div>
    </section>

    ${warnings.map((w) => `<div class="notice-bar warn">${esc(w)}</div>`).join("")}

    <section class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">${store.t.countries.length}-Country M1 → M6 Swimlane Timeline</h2>
          <p class="panel-subtitle">Click any milestone circle or dashed M1/M2 reference line to verify its verbatim evidence quote and SHA-256 digest.</p>
        </div>
      </div>
      <div class="chart-wrap">${renderProductSwimlaneSvg(productId, store)}</div>
      <div class="chart-legend">
        <span class="legend-item"><span class="legend-swatch" style="background:#4338CA;border-radius:99px"></span>M3 Registration</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#D97706;border-radius:99px"></span>M4 Funding / PO</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#0284C7;border-radius:99px"></span>M5 First Delivery</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#0F766E;border-radius:99px"></span>M6 Country Rollout</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#FFFFFF;border:2px solid #F59E0B;border-radius:99px"></span>Gold ring = formal caveat attached</span>
      </div>
    </section>

    <section class="panel">
      <h2 class="panel-title" style="margin-bottom:12px">Per-Country Milestones, Total Lags &amp; Latest Pricing</h2>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>Country</th><th>M3 Reg</th><th>M4 Fund</th><th>M5 Deliv</th><th>M6 Rollout</th><th>${headlineColLabel}</th><th>Bound</th><th>Latest Price</th></tr>
          </thead>
          <tbody>${tableRows}</tbody>
        </table>
      </div>
    </section>

    <div class="two-col">
      <section class="panel">
        <h2 class="panel-title" style="margin-bottom:10px">Unit Price Trajectory</h2>
        <div class="chart-wrap">${renderPriceTrajectorySvg(annualSeries, { productName: p.display_name, modality: p.modality })}</div>
      </section>

      <section class="panel">
        <h2 class="panel-title" style="margin-bottom:10px">Cite This Product Dossier</h2>
        <div class="code-block" style="margin-bottom:10px">${esc(cites.investment_memo_footnote)}</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button type="button" class="btn btn-primary btn-sm" data-copy-text="${esc(cites.investment_memo_footnote)}" data-copy-label="Investment footnote copied">Copy Investment Footnote</button>
          <button type="button" class="btn btn-sm" data-copy-text="${esc(cites.lancet_nature)}" data-copy-label="Lancet/Nature citation copied">Copy Lancet/Nature</button>
          <button type="button" class="btn btn-sm" data-copy-text="${esc(cites.bibtex)}" data-copy-label="BibTeX copied">Copy BibTeX</button>
        </div>
      </section>
    </div>
  `;
}

/* =========================================================================
 * View 5: Country Directory (/countries) & Canonical Country Dossier (/countries/:iso3)
 * ========================================================================= */
function renderCountriesDirectory(root) {
  const countries = [...store.t.countries].sort((a, b) => a.name.localeCompare(b.name));
  const cards = countries
    .map((c) => {
      const ctx = store.contextByIso.get(c.iso3) || {};
      const vax = summarizeLags(store.filterLags({ iso3: c.iso3, modality: "vaccine", segment: "Total", role: "first_introduction" })).summary;
      const med = summarizeLags(store.filterLags({ iso3: c.iso3, modality: "medicine", segment: "Total", m6_scope: "national_programme" })).summary;
      return `
        <a class="entity-card" href="/countries/${esc(c.iso3.toLowerCase())}/" data-route="/countries/${esc(c.iso3.toLowerCase())}/">
          <div class="entity-card-top">
            <span class="badge badge-neutral">${esc(c.iso3)} · ${esc(fmtPhase(ctx.gavi_transition_phase))}</span>
            <span class="mono" style="font-size:11px;color:var(--ink-subtle)">GNI $${fmtNum(ctx.gni_per_capita_usd)}</span>
          </div>
          <h3>${esc(c.name)}</h3>
          <div style="font-size:12px;color:var(--ink-muted)">NRA: ${esc(c.regulator)} · Pop 0–14: ${ctx.population_0_14 ? `${(ctx.population_0_14 / 1e6).toFixed(1)}M` : "—"}</div>
          <div class="entity-card-metrics">
            <span><strong>Vax:</strong> <span class="mono">${vax.clean_pairs ? fmtInterval(vax.median_low_months, vax.median_high_months) : "—"}</span> (n=${vax.clean_pairs})</span>
            <span><strong>Med:</strong> <span class="mono">${med.clean_pairs ? fmtInterval(med.median_low_months, med.median_high_months) : "—"}</span> (n=${med.clean_pairs})</span>
          </div>
        </a>`;
    })
    .join("");

  root.innerHTML = `
    <section class="hero">
      <div class="hero-eyebrow">Canonical Country Dossiers</div>
      <h1>All ${countries.length} Tracked Countries (Africa, Asia &amp; Latin America)</h1>
      <p class="hero-lead">National regulatory register forensics paired with strictly separated World Bank income/population cohorts, Gavi 2026 transition phases, and complete ${store.t.products.length}-product timelines across 4 modalities.</p>
    </section>
    <div class="card-grid">${cards}</div>
  `;
}

function renderCountryDossier(root, iso3Raw) {
  const iso3 = String(iso3Raw || "").toUpperCase();
  const c = store.countryByIso.get(iso3);
  if (!c) {
    root.innerHTML = `<div class="notice-bar danger">Unknown ISO3 country code <code>${esc(iso3)}</code>. <a href="/countries/" data-route="/countries/">Return to Countries directory</a>.</div>`;
    return;
  }
  const ctx = store.contextByIso.get(iso3) || {};
  const vax = summarizeLags(store.filterLags({ iso3, modality: "vaccine", segment: "Total", role: "first_introduction" }));
  const med = summarizeLags(store.filterLags({ iso3, modality: "medicine", segment: "Total", m6_scope: "national_programme" }));
  const dx = summarizeLags(store.filterLags({ iso3, modality: "diagnostic", segment: "Total" }));
  const bio = summarizeLags(store.filterLags({ iso3, modality: "biologic", segment: "approval_to_registration" }));
  const totalByPid = new Map(store.filterLags({ iso3, segment: "Total" }).map((l) => [l.product_id, l]));
  const regByPid = new Map(store.filterLags({ iso3, segment: "approval_to_registration" }).map((l) => [l.product_id, l]));
  const priceByPid = new Map(store.t.lag_prices.filter((lp) => lp.iso3 === iso3).map((lp) => [lp.product_id, lp]));

  const rows = [...store.t.products]
    .sort((a, b) =>
      a.modality === b.modality
        ? a.display_name.localeCompare(b.display_name)
        : (MOD_ORDER[a.modality] ?? 9) - (MOD_ORDER[b.modality] ?? 9)
    )
    .map((p) => {
      const mkBtn = (code) => {
        const m = store.milestoneByKey.get(`${p.product_id}|${iso3}|${code}`);
        if (!m || m.status !== "found") return `<span style="color:var(--ink-subtle)">${esc(m?.status || "—")}</span>`;
        const hasCav = (store.caveatsByKey.get(`${p.product_id}|${iso3}|${code}`) || []).length > 0;
        return `<button type="button" class="click-date ${hasCav ? "has-caveat" : ""}" data-prov-product="${esc(p.product_id)}" data-prov-iso="${esc(iso3)}" data-prov-code="${code}">${esc(m.date)}</button>`;
      };
      const isBio = p.modality === "biologic";
      const lg = isBio ? regByPid.get(p.product_id) : totalByPid.get(p.product_id);
      const pr = priceByPid.get(p.product_id);
      const m3 = store.milestoneByKey.get(`${p.product_id}|${iso3}|M3`);
      return `
        <tr>
          <td>
            <a href="/products/${esc(p.product_id)}/" data-route="/products/${esc(p.product_id)}/"><strong>${esc(p.display_name)}</strong></a>
            <span class="badge ${modBadge(p.modality)}" style="margin-left:5px">${modShort(p.modality)}</span>
          </td>
          <td>${mkBtn("M3")} ${m3?.regulatory_pathway ? `<span class="badge badge-neutral">${esc(m3.regulatory_pathway)}</span>` : ""}</td>
          <td>${mkBtn("M5")}</td>
          <td>${mkBtn("M6")}</td>
          <td class="mono">${lg?.status === "computed" ? `${fmtLag(lg.bound, lg.lag_low_months, lg.lag_high_months)}${isBio ? " <span style=\"font-size:10px;color:var(--ink-subtle)\">(M1→M3)</span>" : ""}` : esc(lg?.status || "—")}</td>
          <td>${lg?.bound ? `<span class="badge ${lg.bound === "excluded" ? "badge-excl" : "badge-bound"}">${esc(lg.bound)}</span>` : lg?.status === "computed" ? `<span class="badge badge-clean">clean</span>` : `<span class="badge badge-neutral">${esc(lg?.status || "—")}</span>`}</td>
          <td class="mono">${pr?.latest_price_low !== null && pr?.latest_price_low !== undefined && pr?.latest_price_low !== "" ? `${esc(pr.latest_currency)} ${Number(pr.latest_price_low).toFixed(pr.latest_price_low < 1 ? 4 : 2)}` : "—"}</td>
        </tr>`;
    })
    .join("");

  root.innerHTML = `
    <div class="breadcrumb">
      <a href="/countries/" data-route="/countries/">Countries</a> <span>/</span> <span>${esc(c.name)} (${esc(iso3)})</span>
    </div>

    <section class="hero">
      <div class="hero-eyebrow">${esc(ctx.who_region || "AFRO")} · ${esc(ctx.world_bank_income_group || "")} · Gavi: ${esc(fmtPhase(ctx.gavi_transition_phase))}</div>
      <h1>${esc(c.name)} (${esc(iso3)})</h1>
      <p class="hero-lead">National Regulator: <strong>${esc(c.regulator)}</strong> · Register date semantics: <code>${esc(c.register_date_meaning)}</code> · Lapsed entries dropped: <code>${esc(c.register_lapsed_dropped)}</code>.</p>
    </section>

    <section class="kpi-grid">
      <div class="kpi-card accent-ink">
        <div class="kpi-label">World Bank &amp; Gavi Context</div>
        <div class="kpi-value" style="font-size:20px">$${fmtNum(ctx.gni_per_capita_usd)} <span style="font-size:12px;color:var(--ink-subtle)">GNI/cap (${esc(ctx.gni_year)})</span></div>
        <div class="kpi-sub">Pop: ${ctx.population_total ? `${(ctx.population_total / 1e6).toFixed(1)}M` : "—"} · Ages 0–14: ${ctx.population_0_14 ? `${(ctx.population_0_14 / 1e6).toFixed(1)}M` : "—"} · GF deliveries: ${fmtNum(ctx.global_fund_tracked_deliveries)}</div>
      </div>

      <div class="kpi-card accent-vax">
        <div class="kpi-label">Vaccines Clean Total Lag</div>
        <div class="kpi-value">${vax.summary.clean_pairs ? fmtInterval(vax.summary.median_low_months, vax.summary.median_high_months) : "—"}</div>
        <div class="kpi-sub">First introductions: n=${vax.summary.clean_pairs} clean · ${vax.summary.bounded_or_excluded_count} bounded</div>
      </div>

      <div class="kpi-card accent-med">
        <div class="kpi-label">Medicines Clean Total Lag (national programmes)</div>
        <div class="kpi-value">${med.summary.clean_pairs ? fmtInterval(med.summary.median_low_months, med.summary.median_high_months) : "—"}</div>
        <div class="kpi-sub">n=${med.summary.clean_pairs} clean · ${med.summary.bounded_or_excluded_count} bounded</div>
      </div>

      <div class="kpi-card accent-ai">
        <div class="kpi-label">Diagnostics &amp; Biologics</div>
        <div class="kpi-value" style="font-size:18px">IVD: ${dx.summary.clean_pairs ? fmtInterval(dx.summary.median_low_months, dx.summary.median_high_months) : "—"}</div>
        <div class="kpi-sub">Bio M1→M3: ${bio.summary.clean_pairs ? fmtInterval(bio.summary.median_low_months, bio.summary.median_high_months) : "—"} (n=${bio.summary.clean_pairs} clean · ${bio.summary.bounded_or_excluded_count} bnd)</div>
      </div>
    </section>

    <div class="notice-bar">
      <div><strong>Register Forensics (${esc(c.regulator)}):</strong> ${esc(c.register_notes || "Verified against national register.")} ${c.register_url ? `· <a href="${esc(c.register_url)}" target="_blank" rel="noopener">Open Register Portal</a>` : ""}</div>
    </div>

    <section class="panel">
      <h2 class="panel-title" style="margin-bottom:12px">All ${store.t.products.length} Tracked Products in ${esc(c.name)}</h2>
      <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Product</th><th>M3 Registration &amp; Pathway</th><th>M5 Delivery</th><th>M6 Rollout</th><th>Headline Lag</th><th>Bound</th><th>Latest Price</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    </section>
  `;
}

/* =========================================================================
 * View 6: Browser DuckDB-WASM SQL Lab (/sql)
 * ========================================================================= */
function renderSqlLab(root) {
  const res = state.sqlLastResult;
  const cols = res?.rows?.length ? Object.keys(res.rows[0]) : [];

  root.innerHTML = `
    <section class="hero">
      <div class="hero-eyebrow">In-Browser Columnar Analytics</div>
      <h1>DuckDB-WASM SQL Lab</h1>
      <p class="hero-lead">Run read-only <code>SELECT</code> / <code>WITH</code> queries directly against all 12 compiled Parquet tables and 6 pre-built epistemic views (<code>v_clean_lags</code>, <code>v_bounded_or_excluded_lags</code>, <code>v_open_lags</code>, <code>v_milestone_provenance</code>, <code>v_price_vs_lag</code>, <code>v_regulatory_pathways</code>).</p>
    </section>

    <section class="panel">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:12px">
        <span class="badge ${sqlEngine.mode === "duckdb-wasm" ? "badge-clean" : sqlEngine.mode === "mcp-sqlite" ? "badge-ai" : "badge-neutral"}" id="sql-engine-status">${esc(state.sqlStatus)}</span>
        <span style="font-size:12px;color:var(--ink-subtle)">Shortcut: <kbd>Cmd/Ctrl + Enter</kbd> to run</span>
      </div>

      <div class="preset-pills">
        ${PRESET_QUERIES.map((q) => `<button type="button" class="preset-pill" data-sql-preset="${esc(q.id)}">${esc(q.label)}</button>`).join("")}
      </div>

      <textarea id="sql-editor" class="sql-editor" spellcheck="false">${esc(state.sqlText)}</textarea>

      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:10px">
        <button type="button" class="btn btn-primary" id="sql-run-btn">Run SQL</button>
        ${
          res?.rows?.length
            ? `<button type="button" class="btn btn-sm" id="sql-dl-csv">Download CSV</button>
               <button type="button" class="btn btn-sm" id="sql-dl-json">Download JSON</button>
               <button type="button" class="btn btn-sm" id="sql-dl-meta">Download query metadata</button>
               <span class="mono" style="font-size:12px;color:var(--ink-subtle)">${res.rows.length} of ${res.totalRows} row(s) · ${res.elapsedMs} ms · ${esc(res.engine)}</span>`
            : ""
        }
      </div>

      <div id="sql-error" style="margin-top:12px"></div>

      ${
        res?.rows?.length
          ? `<div class="table-wrap" style="margin-top:14px;max-height:460px;overflow-y:auto">
               <table class="data-table">
                 <thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
                 <tbody>
                   ${res.rows
                     .map(
                       (r) =>
                         `<tr>${cols
                           .map((c) => `<td class="${typeof r[c] === "number" ? "mono" : ""}">${r[c] === null || r[c] === undefined ? "—" : esc(r[c])}</td>`)
                           .join("")}</tr>`
                     )
                     .join("")}
                 </tbody>
               </table>
             </div>`
          : ""
      }
    </section>
  `;

  const editor = root.querySelector("#sql-editor");
  const statusEl = root.querySelector("#sql-engine-status");
  const errEl = root.querySelector("#sql-error");

  const runCurrentSql = async () => {
    state.sqlText = editor.value;
    errEl.innerHTML = "";
    try {
      if (sqlEngine.mode === "uninitialized") {
        await sqlEngine.init((s) => {
          state.sqlStatus = s;
          if (statusEl) statusEl.textContent = s;
        });
      }
      state.sqlLastResult = await sqlEngine.execute(state.sqlText, 200);
      renderCurrentRoute();
    } catch (err) {
      errEl.innerHTML = `<div class="notice-bar danger">${esc(err instanceof Error ? err.message : String(err))}</div>`;
    }
  };

  root.querySelector("#sql-run-btn")?.addEventListener("click", runCurrentSql);
  editor?.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      runCurrentSql();
    }
  });
  root.querySelectorAll("[data-sql-preset]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const found = PRESET_QUERIES.find((q) => q.id === btn.dataset.sqlPreset);
      if (found) {
        state.sqlText = found.sql;
        editor.value = found.sql;
        runCurrentSql();
      }
    })
  );
  root.querySelector("#sql-dl-csv")?.addEventListener("click", () => {
    const csv = exportRowsToCsv(state.sqlLastResult.rows);
    downloadBlob(csv, "access_lag_atlas_query.csv", "text/csv;charset=utf-8");
  });
  root.querySelector("#sql-dl-meta")?.addEventListener("click", () => {
    const metadata = queryMetadata(res, store);
    downloadBlob(JSON.stringify(metadata, null, 2), "access_lag_atlas_query.metadata.json", "application/json");
  });
  root.querySelector("#sql-dl-json")?.addEventListener("click", () => {
    const js = JSON.stringify(state.sqlLastResult.rows, null, 2);
    downloadBlob(js, "access_lag_atlas_query.json", "application/json;charset=utf-8");
  });
}

function downloadBlob(text, filename, mime) {
  const blob = new Blob([text], { type: mime });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
}

/* =========================================================================
 * View 7: Methodology & Ratified ADRs (/methodology)
 * ========================================================================= */
function renderMethodology(root) {
  const q = state.adrSearch.trim().toLowerCase();
  const adrs = store.t.decisions.filter(
    (d) => !q || `${d.decision_id} ${d.scope} ${d.title} ${d.rule} ${d.rationale}`.toLowerCase().includes(q)
  );

  root.innerHTML = `
    <section class="hero">
      <div class="hero-eyebrow">Epistemic Constitution &amp; Governance</div>
      <h1>Methodology &amp; Ratified Decisions Ledger</h1>
      <p class="hero-lead">${esc(EPISTEMIC_NOTICE)}</p>
    </section>

    <div class="two-col">
      <section class="panel">
        <h2 class="panel-title" style="margin-bottom:10px">Six Canonical Access Milestones (M1–M6)</h2>
        <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>Code</th><th>Milestone</th><th>Epistemic Rule</th></tr></thead>
            <tbody>
              <tr><td class="mono"><strong>M1</strong></td><td>First Approval</td><td>First stringent NRA (FDA/EMA/FAMHP) or WHO NRA of record / WHO PQ where no stringent approval existed at introduction.</td></tr>
              <tr><td class="mono"><strong>M2</strong></td><td>WHO PQ / FDA TA</td><td>Earliest WHO prequalification effective date (vaccines) or earlier of WHO PQ and FDA tentative approval (medicines).</td></tr>
              <tr><td class="mono"><strong>M3</strong></td><td>National Registration</td><td>First national marketing authorisation or special/emergency auth. <strong>Renewals are never written as M3.</strong></td></tr>
              <tr><td class="mono"><strong>M4</strong></td><td>Financing / PO</td><td>Gavi funding decision (vaccines) or first Global Fund purchase order (medicines, always <code>upper_bound</code>).</td></tr>
              <tr><td class="mono"><strong>M5</strong></td><td>First Delivery</td><td>First doses delivered in country (trials excluded). Global Fund PQR deliveries carry <code>upper_bound</code>.</td></tr>
              <tr><td class="mono"><strong>M6</strong></td><td>Country Rollout</td><td>First operational rollout/use, explicitly tagged by <code>m6_scope</code>.</td></tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="panel">
        <h2 class="panel-title" style="margin-bottom:10px">Formal Bound Propagation Algebra</h2>
        <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>Start Endpoint (A)</th><th>End Endpoint (B)</th><th>Propagated Bound</th><th>Clean Median?</th></tr></thead>
            <tbody>
              <tr><td>Clean</td><td>Clean</td><td><span class="badge badge-clean">clean ('')</span></td><td>Included</td></tr>
              <tr><td>Clean</td><td><code>upper_bound</code></td><td><span class="badge badge-bound">upper_bound (≤)</span></td><td>Excluded</td></tr>
              <tr><td><code>upper_bound</code></td><td>Clean</td><td><span class="badge badge-bound">lower_bound (≥)</span></td><td>Excluded</td></tr>
              <tr><td><code>upper_bound</code></td><td><code>upper_bound</code></td><td><span class="badge badge-bound">unknown_bound</span></td><td>Excluded</td></tr>
              <tr><td>Any <code>exclude</code></td><td>Any</td><td><span class="badge badge-excl">excluded</span></td><td>Excluded</td></tr>
            </tbody>
          </table>
        </div>
      </section>
    </div>

    <section class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Ratified Architecture &amp; Methodological Decisions (<code>DECISIONS.jsonl</code>)</h2>
          <p class="panel-subtitle">${store.t.decisions.length} append-only decisions governing data semantics, price conventions, and AI agent autonomy tiers.</p>
        </div>
        <input type="search" id="adr-search" placeholder="Search ADRs…" value="${esc(state.adrSearch)}" style="min-width:220px" />
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>ID &amp; Date</th><th>Tier</th><th>Scope</th><th>Title &amp; Ratified Rule</th></tr></thead>
          <tbody>
            ${adrs
              .map(
                (d) => `
                <tr>
                  <td class="mono" style="white-space:nowrap"><strong>${esc(d.decision_id)}</strong><br/><span style="color:var(--ink-subtle)">${esc(d.date)}</span></td>
                  <td><span class="badge badge-ai">Tier ${esc(d.tier)}</span></td>
                  <td><code>${esc(d.scope)}</code></td>
                  <td><strong>${esc(d.title)}</strong><div style="margin-top:3px;color:var(--ink-muted)">${esc(d.rule)}</div></td>
                </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </section>
  `;

  root.querySelector("#adr-search")?.addEventListener("input", (e) => {
    state.adrSearch = e.target.value;
    renderCurrentRoute();
  });
}

/* =========================================================================
 * SPA Router & Bootstrapping
 * ========================================================================= */
function updateNavActive(pathname) {
  document.querySelectorAll(".main-nav .nav-link").forEach((a) => {
    const r = a.dataset.route.replace(/\/+$/, "") || "/";
    const isActive =
      r === "/"
        ? pathname === "/" || pathname === "/waterfall"
        : pathname === r || pathname.startsWith(`${r}/`);
    a.classList.toggle("active", isActive);
  });
}

function renderCurrentRoute() {
  if (!store) return;
  const pathname = window.location.pathname.replace(/\/+$/, "") || "/";
  const root = document.getElementById("app-root");
  closeProvenanceDrawer();
  updateNavActive(pathname);
  const interactive = ["/waterfall", "/cohorts", "/prices", "/sql", "/methodology"].includes(pathname);
  const robots = document.querySelector('meta[name="robots"]');
  if (!interactive) robots?.remove();
  else if (!robots) document.head.insertAdjacentHTML("beforeend", '<meta name="robots" content="noindex">');
  const directory = /^\/(products|countries|evidence)(\/|$)/.test(pathname);
  const publicPath = directory ? pathname.toLowerCase() + "/" : pathname;
  const canonical = store.bundle.canonical_url.replace(/\/$/, "") + publicPath;
  const link = document.querySelector('link[rel="canonical"]');
  if (link.href !== canonical) {
    // On client navigation do not carry a previous dossier's metadata forward.
    const [, group, id] = pathname.split("/");
    const label = group === "products" ? store.productById.get(id)?.display_name
      : group === "countries" ? store.countryByIso.get(id?.toUpperCase())?.name : null;
    const title = label || (group ? group[0].toUpperCase() + group.slice(1) : "Overview");
    document.title = `${title} | Access Lag Atlas`;
    link.href = canonical;
    document.querySelector('meta[property="og:url"]').content = canonical;
    document.querySelectorAll('meta[property="og:title"], meta[name="twitter:title"]').forEach((m) => {
      m.content = document.title;
    });
    document.querySelectorAll('meta[name="description"], meta[property="og:description"], meta[name="twitter:description"]').forEach((m) => {
      m.content = `${title} · Access Lag Atlas evidence, timelines and caveats.`;
    });
    document.querySelector('script[type="application/ld+json"]')?.remove();
  }

  if (pathname === "/" || pathname === "/waterfall") {
    renderOverview(root);
  } else if (pathname === "/cohorts") {
    renderCohorts(root);
  } else if (pathname === "/prices") {
    renderPrices(root);
  } else if (pathname === "/products") {
    renderProductsDirectory(root);
  } else if (pathname.startsWith("/products/")) {
    const product = decodeURIComponent(pathname.slice("/products/".length));
    renderProductDossier(root, product);
    const query = new URLSearchParams(location.search);
    const code = query.get("milestone");
    if (code) openProvenanceDrawer(product, code, query.get("iso3") || "");
  } else if (pathname.startsWith("/evidence/")) {
    const [, , product, iso, code] = pathname.split("/");
    if (store.traceProvenance(product, code, iso)) {
      renderProductDossier(root, product);
      openProvenanceDrawer(product, code, iso);
    } else {
      root.innerHTML = '<h1>Evidence unavailable</h1>';
    }
  } else if (pathname === "/countries") {
    renderCountriesDirectory(root);
  } else if (pathname.startsWith("/countries/")) {
    renderCountryDossier(root, decodeURIComponent(pathname.slice("/countries/".length)));
  } else if (pathname === "/sql") {
    renderSqlLab(root);
  } else if (pathname === "/methodology") {
    renderMethodology(root);
  } else {
    document.head.insertAdjacentHTML("beforeend", '<meta name="robots" content="noindex">');
    root.innerHTML = '<h1>Page not found</h1><a href="/">Return to the overview</a>';
  }
}

function navigate(path) {
  if (window.location.pathname + window.location.search !== path) {
    window.history.pushState({}, "", path);
  }
  window.scrollTo({ top: 0, behavior: "instant" });
  renderCurrentRoute();
}

function bindGlobalEvents() {
  document.addEventListener("click", (e) => {
    const copyBtn = e.target.closest("[data-copy-text]");
    if (copyBtn) {
      copyText(copyBtn.dataset.copyText, copyBtn.dataset.copyLabel || "Copied");
      return;
    }

    const provEl = e.target.closest("[data-prov-product]");
    if (provEl) {
      e.preventDefault();
      openProvenanceDrawer(provEl.dataset.provProduct, provEl.dataset.provCode, provEl.dataset.provIso || "");
      return;
    }

    const routeEl = e.target.closest("[data-route]");
    if (store && routeEl && !e.metaKey && !e.ctrlKey && !e.shiftKey) {
      e.preventDefault();
      if (routeEl.dataset.closeDrawer) closeProvenanceDrawer();
      navigate(routeEl.dataset.route);
    }
  });

  document.getElementById("close-drawer")?.addEventListener("click", closeProvenanceDrawer);
  document.getElementById("drawer-backdrop")?.addEventListener("click", closeProvenanceDrawer);
  document.getElementById("open-agent-modal")?.addEventListener("click", openAgentModal);
  document.getElementById("close-agent-modal")?.addEventListener("click", closeAgentModal);
  document.getElementById("agent-modal-backdrop")?.addEventListener("click", (e) => {
    if (e.target.id === "agent-modal-backdrop") closeAgentModal();
  });

  window.addEventListener("popstate", renderCurrentRoute);
  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeProvenanceDrawer();
      closeAgentModal();
    }
  });
}

async function boot() {
  bindGlobalEvents();
  try {
    const t0 = performance.now();
    const res = await fetch("/atlas_bundle.json");
    if (!res.ok) throw new Error(`Failed to load /atlas_bundle.json (HTTP ${res.status})`);
    const bytes = await res.arrayBuffer();
    const bundle = JSON.parse(new TextDecoder().decode(bytes));
    store = new AtlasStore(bundle);
    if (globalThis.crypto?.subtle) {
      const digest = await crypto.subtle.digest("SHA-256", bytes);
      store.bundleSha256 = Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
    }

    const snapshot = document.querySelector(".snapshot[data-sha256]");
    const expected = snapshot?.dataset.sha256 || document.getElementById("app-root").dataset.bundle;
    if (expected && store.bundleSha256 && expected !== store.bundleSha256) {
      store = null;
      throw new Error("The interactive bundle differs from this page. Refresh to retry.");
    }
    const counts = store.getCorpusCounts();
    const loadMs = Math.round(performance.now() - t0);
    document.getElementById("header-version-meta").textContent = `Engine ${bundle.engine_version} · built ${bundle.built_at_utc.slice(0, 10)} · ${counts.products} products × ${counts.countries} countries · ${bundle.license}`;
    document.getElementById("footer-version").textContent = `Dataset label ${bundle.dataset_version} · built ${bundle.built_at_utc} · bundle SHA-256 ${store.bundleSha256 || "unavailable"} · archive match unverified (loaded in ${loadMs} ms)`;

    renderCurrentRoute();
  } catch (err) {
    if (document.querySelector(".snapshot")) {
      document.querySelector(".snapshot").insertAdjacentHTML("afterbegin",
        '<p role="status">Interactive data unavailable. Showing the compiled page. Reload to retry.</p>');
      return;
    }
    document.getElementById("app-root").innerHTML = `
      <div class="notice-bar danger">
        <strong>Failed to initialize Access Lag Atlas:</strong> ${esc(err instanceof Error ? err.message : String(err))}.
        Run <code>python3 -m atlas compile</code> and serve via <code>python3 -m atlas serve</code>.
      </div>`;
  }
}

boot();
