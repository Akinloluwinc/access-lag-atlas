/**
 * Access Lag Atlas — Single-Page Application Controller (`app.js`)
 *
 * Routes drawn in the browser:
 *   /                     Overview: headline medians, the steps from M1 to M6, every product in every country
 *   /cohorts              Lag by year of first approval, registration routes, rollout types
 *   /prices               Published prices by year, and price against lag
 *   /products             Product list
 *   /products/:productId  One product in every country
 *   /countries            Country list
 *   /countries/:iso3      Every product in one country
 *   /sql                  SQL in the browser (DuckDB-WASM)
 * Compiled pages the browser leaves as they are (atlas/pages.py):
 *   /guide/ /about/ /data/ /methodology/ and /products/:productId/:iso3/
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
  fmtLag,
  fmtInterval,
  fmtYears,
  lagWords,
  summarizeLags,
  BOUND_WORDS,
  CAVEAT_WORDS,
  SCOPE_WORDS,
  STATUS_WORDS,
  STEP_WORDS,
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

// "M4: reason. M5: the same reason." becomes one sentence that names both steps.
function shortReason(text) {
  const parts = String(text || "").split(/(?=\bM[1-6]: )/).map((x) => x.trim()).filter(Boolean);
  const byReason = new Map();
  for (const part of parts) {
    const m = part.match(/^(M[1-6]): (.*)$/s);
    const [step, reason] = m ? [m[1], m[2]] : ["", part];
    if (!byReason.has(reason)) byReason.set(reason, []);
    if (step) byReason.get(reason).push(STEP_WORDS[step] || step);
  }
  return [...byReason].map(([reason, steps]) => {
    const who = steps.join(" and ");
    return who ? `${who[0].toUpperCase()}${who.slice(1)}: ${reason}` : reason;
  }).join(" ");
}

const LAG_BADGE = { clean: "badge-clean", weak: "badge-weak", bounded: "badge-bound", excluded: "badge-excl", open: "badge-neutral" };

// The figure, its plain label and the reason always travel together.
function lagCell(row, note = "") {
  const w = lagWords(row);
  if (w.kind === "none") return `<span class="lag-none">${esc(w.label)}</span>`;
  const reason = shortReason(w.reason);
  return `<div class="lag-cell">${w.figure === "—" ? "" : `<span class="mono lag-figure">${esc(w.figure)}</span>`}${note} <span class="badge ${LAG_BADGE[w.kind]}">${esc(w.label)}</span>${reason ? `<div class="lag-reason">${esc(reason)}</div>` : ""}</div>`;
}

function noDate(m) {
  const status = m?.status || "";
  return `<span class="lag-none">${esc(STATUS_WORDS[status] || status.replace(/_/g, " ") || "—")}</span>`;
}

function scopeWords(scope) {
  return SCOPE_WORDS[scope] || String(scope || "").replace(/_/g, " ");
}

const CAVEAT_LEGEND = `<p class="table-legend"><span class="click-date has-caveat legend-sample">date</span> An orange outline marks a date with a caveat. The lag column says what that caveat does to the figure. Select any date to read its source and the passage it was read from.</p>`;

// A median over fewer lags than this is shown as a count, not a figure (the guide says so).
const MIN_PAIRS = 5;
function medianOrCount(lo, hi, n) {
  if (!n) return "none";
  return n >= MIN_PAIRS ? `${fmtInterval(lo, hi)} (n=${n})` : `n=${n}, too few for a median`;
}

// The lags a product's headline median counts: first introductions for a vaccine, national programmes for a
// medicine or a diagnostic. The same basis as the overview, so a product card never pools unlike rollouts.
function headlineLags(p) {
  if (p.modality === "biologic") return { rows: store.filterLags({ product_id: p.product_id, segment: "approval_to_registration" }), what: "registrations" };
  const totals = store.filterLags({ product_id: p.product_id, segment: "Total" });
  return p.modality === "vaccine"
    ? { rows: totals.filter((r) => r.role === "first_introduction"), what: "first introductions" }
    : { rows: totals.filter((r) => r.m6_scope === "national_programme"), what: "national programmes" };
}

// The most lags without a caveat, from first approval to rollout, that one country has in one product group.
function mostCleanPerCountry() {
  const n = new Map();
  for (const r of store.filterLags({ segment: "Total" })) {
    if (r.status !== "computed" || r.bound) continue;
    const k = `${r.iso3}|${r.modality}`;
    n.set(k, (n.get(k) || 0) + 1);
  }
  return Math.max(0, ...n.values());
}

// Where a product's clock starts, in words.
function approvalRouteWords(p) {
  const by = p.nra_of_record ? ` (${p.nra_of_record})` : "";
  return {
    stringent_first: `First approved by a stringent regulator${by}`,
    who_pq_first: "The clock starts at WHO prequalification",
    authority_of_record: `First approved by the regulator of the country of manufacture${by}`,
    ema_opinion_non_eu: "The clock starts at the European Medicines Agency's opinion for use outside the EU",
  }[p.approval_route] || "";
}

function downloadTableButton(id, label = "Download this table (CSV)") {
  return `<button type="button" class="btn btn-sm" data-download-table="${esc(id)}">${esc(label)}</button>`;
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
 * Source drawer and citations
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
    const locLabel = m.iso3 ? `${c.name || m.iso3} (${m.iso3})` : "worldwide";
    titleEl.textContent = `${p.display_name || m.product_id} · ${STEP_WORDS[m.milestone_code] || m.milestone_code} (${m.milestone_code}) · ${locLabel}`;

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
              <strong>Caveat: ${esc(CAVEAT_WORDS[cv.caveat] || cv.caveat)}</strong>
              ${cv.segments ? ` (applies to: ${esc(cv.segments)})` : ""}
              <div style="margin-top:4px">${esc(cv.reason)}</div>
            </div>
          </div>`
          )
          .join("")
      : m.status === "found"
        ? `<div class="notice-bar ok"><strong>No caveat on this date.</strong></div>`
        : "";
    const noDateHtml = m.status === "found" ? "" : `<div class="notice-bar warn"><div><strong>No date.</strong> ${esc(m.notes)}</div></div>`;

    const relatedHtml = relatedLags
      .filter((l) => l.status === "computed" || l.status === "open")
      .slice(0, 6)
      .map(
        (l) => `
        <tr>
          <td>${esc(STEP_WORDS[l.from_code] || l.from_code)} to ${esc(STEP_WORDS[l.to_code] || l.to_code)}</td>
          <td>${lagCell(l)}</td>
        </tr>`
      )
      .join("");

    bodyEl.innerHTML = `
      <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
        <span class="badge ${modBadge(m.modality)}">${esc(m.modality)}</span>
        ${m.status === "found" ? "" : `<span class="badge badge-neutral">${esc(STATUS_WORDS[m.status] || m.status)}</span>`}
        ${m.date ? `<span class="badge badge-clean">${esc(m.date)} (${esc(m.date_precision)})</span>` : ""}
        ${m.confidence ? `<span class="badge badge-neutral">confidence: ${esc(m.confidence)}</span>` : ""}
        ${m.m6_scope ? `<span class="badge badge-ai">rollout type: ${esc(scopeWords(m.m6_scope))}</span>` : ""}
        ${m.regulatory_pathway ? `<span class="badge badge-ai">how it was registered: ${esc(fmtPhase(m.regulatory_pathway))}</span>` : ""}
      </div>

      ${noDateHtml}${caveatsHtml}

      <div>
        <div class="kpi-label" style="margin-bottom:6px">The passage the date was read from</div>
        <div class="quote-box">${m.evidence ? `“${esc(m.evidence)}”` : `<span style="color:var(--ink-subtle);font-style:normal">No quote recorded (${esc(m.notes || m.status)}).</span>`}</div>
      </div>

      <div>
        <div class="kpi-label" style="margin-bottom:6px">Source</div>
        <dl class="meta-kv">
          <dt>Source ID</dt><dd class="mono">${esc(m.source_id || "—")}</dd>
          <dt>Publisher</dt><dd>${esc(src.publisher || "—")}</dd>
          <dt>Title</dt><dd>${esc(src.title || "—")}</dd>
          <dt>Source URL</dt><dd>${src.url ? `<a href="${esc(src.url)}" target="_blank" rel="noopener">${esc(src.url)}</a>` : "—"}</dd>
          <dt>Retrieved On</dt><dd class="mono">${esc(src.retrieved_on || "—")}</dd>
        </dl>
        ${
          sha
            ? `<div class="sha-box" style="margin-top:8px">
                 <span>SHA-256 of the project's saved copy: ${esc(sha)}</span>
                 <button type="button" class="btn btn-sm" data-copy-text="${esc(sha)}" data-copy-label="SHA-256 copied">Copy</button>
               </div>
               <p class="lag-reason">The checksum identifies the file the project saved. The saved files belong to their publishers and are not public, so check the date against the source link above.</p>`
            : m.status === "found" && src.archive_status === "archived_dir"
              ? `<p class="lag-reason">This source is a register saved as a folder of files. The checksum of each file is listed in <a href="${esc(store.bundle.repo_url)}/blob/main/sources/manifest.csv" target="_blank" rel="noopener">the source manifest</a>. Check the date against the source link above.</p>`
            : m.status === "found" ? `<p class="lag-reason">No checksum is recorded for this source. Check the date against the source link above.</p>` : ""
        }
      </div>

      ${
        relatedHtml
          ? `<div>
               <div class="kpi-label" style="margin-bottom:6px">Lags that use this date</div>
               <div class="table-wrap">
                 <table class="data-table">
                   <thead><tr><th>Step</th><th>Lag</th></tr></thead>
                   <tbody>${relatedHtml}</tbody>
                 </table>
               </div>
             </div>`
          : ""
      }

      <div>
        <div class="kpi-label" style="margin-bottom:6px">Cite this build</div>
        <p>These links follow the current data. The build date says which data you see now.</p>
        <button class="btn btn-sm" data-copy-text="${esc(human)}">Copy evidence link</button>
        <a class="btn btn-sm" href="${esc(api)}">Current API record</a>
        <div class="cite-tabs" id="drawer-cite-tabs">
          <button type="button" class="cite-tab active" data-cite-style="apa">APA</button>
          <button type="button" class="cite-tab" data-cite-style="lancet_nature">Lancet / Nature</button>
          <button type="button" class="cite-tab" data-cite-style="investment_memo_footnote">Footnote</button>
          <button type="button" class="cite-tab" data-cite-style="bibtex">BibTeX</button>
          <button type="button" class="cite-tab" data-cite-style="inline">Inline</button>
        </div>
        <div class="code-block" id="drawer-cite-text">${esc(cites.apa)}</div>
        <div style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap">
          <button type="button" class="btn btn-primary btn-sm" id="drawer-copy-cite">Copy Citation</button>
          <a class="btn btn-sm" href="/products/${esc(m.product_id)}/" data-route="/products/${esc(m.product_id)}/" data-close-drawer="1">Open the product page</a>
          ${m.iso3 ? `<a class="btn btn-sm" href="/countries/${esc(m.iso3.toLowerCase())}/" data-route="/countries/${esc(m.iso3.toLowerCase())}/" data-close-drawer="1">Open the page for ${esc(c.name || m.iso3)}</a>` : ""}
          <a class="btn btn-sm" href="${esc(store.bundle.repo_url)}/issues/new?template=submit_primary_evidence.yml&title=${encodeURIComponent(`[Evidence]: ${m.product_id} ${m.iso3 || "GLOBAL"} ${m.milestone_code}`)}" target="_blank" rel="noopener">Send a better source ↗</a>
        </div>
      </div>
    `;

    // Wire citation tab switcher
    let activeStyle = "apa";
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
    copyBtn?.addEventListener("click", () => copyText(cites[activeStyle], "Citation copied"));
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
      <div><strong>What the tools return:</strong> every lag comes with its label (no caveat, at most, at least, not counted), the reason, the rollout type and the source. Quote a figure with its label and its number of pairs. The figures have not been reviewed by anyone outside the project.</div>
    </div>

    <div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
        <strong>1. MCP server over HTTP (Claude, Cursor and other agents)</strong>
        <button type="button" class="btn btn-sm" data-copy-text="${esc(mcpHttpJson)}" data-copy-label="HTTP MCP config copied">Copy JSON</button>
      </div>
      <div class="code-block">${esc(mcpHttpJson)}</div>
    </div>

    <div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
        <strong>2. MCP server on your own computer (from a copy of the repository)</strong>
        <button type="button" class="btn btn-sm" data-copy-text="${esc(mcpStdioJson)}" data-copy-label="Stdio MCP config copied">Copy JSON</button>
      </div>
      <div class="code-block">${esc(mcpStdioJson)}</div>
    </div>

    <div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
        <strong>3. SQL over the Parquet files with DuckDB</strong>
        <button type="button" class="btn btn-sm" data-copy-text="${esc(duckdbSql)}" data-copy-label="DuckDB command copied">Copy CLI</button>
      </div>
      <div class="code-block">${esc(duckdbSql)}</div>
    </div>

    <div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
        <strong>4. REST API and Python package</strong>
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
 * View 1: Overview, key figures, step-by-step lag chart and the product by country grid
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
    // "bedaquiline kenya": a product and a country in either order lead to the page for that pair.
    const names = (group, id, label) => [label, id, ...(aliases[group]?.[id] || [])].map(normalize);
    const words = input.value.trim().split(/\s+/);
    const pairs = [];
    for (let i = 1; i < words.length && !matches.length; i += 1) {
      const halves = [normalize(words.slice(0, i).join(" ")), normalize(words.slice(i).join(" "))];
      for (const [a, b] of [halves, [halves[1], halves[0]]]) {
        if (!a || !b) continue;
        const ps = entries.filter(([group, id, label]) => group === "products" && names(group, id, label).some((x) => x.includes(a)));
        const cs = entries.filter(([group, id, label]) => group === "countries" && names(group, id, label).some((x) => x.includes(b)));
        for (const [, pid, pname] of ps) for (const [, iso, cname] of cs) {
          if (!pairs.some(([x, y]) => x === pid && y === iso)) pairs.push([pid, iso, pname, cname]);
        }
      }
    }
    const total = matches.length + pairs.length;
    count.textContent = term ? (total ? `${total} possible ${total === 1 ? "match" : "matches"}` : "No match. Try a product name, a country name, or both together.") : "";
    results.innerHTML = matches.map(([group, id, label]) => {
      const path = `/${group}/${encodeURIComponent(id.toLowerCase())}/`;
      return `<a href="${path}" data-route="${path}">${esc(label)} (${esc(id)})</a>`;
    }).join("") + pairs.slice(0, 12).map(([pid, iso, pname, cname]) => pairHasPage(pid, iso)
      ? `<a href="/products/${esc(pid)}/${esc(iso.toLowerCase())}/">${esc(pname)} in ${esc(cname)}</a>`
      : `<a href="/products/${esc(pid)}/" data-route="/products/${esc(pid)}/">${esc(pname)} in ${esc(cname)}: no dated step yet, open the product page</a>`).join("");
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

  // How many total lags stand without a caveat. No single pair is picked out as the shortest or the longest.
  const allTotals = store.filterLags({ segment: "Total" }).filter((r) => r.status === "computed");
  const firmTotals = allTotals.filter((r) => !r.bound);

  // Filter rows for the step-by-step chart. Segments that do not end at rollout have no m6_scope, so a scope choice keeps them.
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
    .sort((a, b) => a.display_name.localeCompare(b.display_name) || a.country_name.localeCompare(b.country_name));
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
            const [mark, why] = NO_M6[l?.role] ?? ["—", "no rollout date found"];
            return `<td class="matrix-cell muted-cell" data-prov-product="${esc(p.product_id)}" data-prov-iso="${esc(c.iso3)}" data-prov-code="M6" title="${esc(p.display_name)} in ${esc(c.name)}: ${why}">${mark}</td>`;
          }
          if (l.status === "excluded_other_brand") {
            return `<td class="matrix-cell muted-cell" title="${esc(p.display_name)} in ${esc(c.name)}: the country uses another brand">other</td>`;
          }
          if (l.status === "open") {
            return `<td class="matrix-cell open-cell" data-prov-product="${esc(p.product_id)}" data-prov-iso="${esc(c.iso3)}" data-prov-code="M6" title="${esc(p.display_name)} in ${esc(c.name)}: not yet introduced, waiting ${l.lag_low_months}+ months">${Number(l.lag_low_months).toFixed(1)}+</td>`;
          }
          if (l.bound) {
            return `<td class="matrix-cell bound-cell" aria-label="${esc(p.display_name)} in ${esc(c.name)}: ${fmtLag(l.bound, l.lag_low_months, l.lag_high_months)}" data-prov-product="${esc(p.product_id)}" data-prov-iso="${esc(c.iso3)}" data-prov-code="M6" title="${esc(p.display_name)} in ${esc(c.name)}: ${fmtLag(l.bound, l.lag_low_months, l.lag_high_months)} (${BOUND_WORDS[l.bound] || l.bound})">${fmtLag(l.bound, l.lag_low_months, l.lag_high_months, "")}</td>`;
          }
          return `<td class="matrix-cell" style="${heatBg(l.lag_low_months, p.modality)}" data-prov-product="${esc(p.product_id)}" data-prov-iso="${esc(c.iso3)}" data-prov-code="M6" title="${esc(p.display_name)} in ${esc(c.name)}: ${fmtInterval(l.lag_low_months, l.lag_high_months)} (no caveat)">${fmtLag("", l.lag_low_months, l.lag_high_months, "")}</td>`;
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
        <input id="atlas-search" type="search" placeholder="Try lenacapavir, Nigeria, or bedaquiline Kenya" autocomplete="off" />
        <div id="search-count" role="status"></div>
        <div id="search-results"></div>
      </div>
      <nav class="entry-links" aria-label="Explore the evidence">
        <a class="btn btn-sm" href="/countries/" data-route="/countries/">What happened in a country?</a>
        <a class="btn btn-sm" href="/products/" data-route="/products/">How does a product compare?</a>
        <a class="btn btn-sm" href="/guide/">How to read the Atlas</a>
      </nav>
    </section>

    <section class="kpi-grid">
      <div class="kpi-card accent-ink">
        <div class="kpi-label">Products and countries tracked</div>
        <div class="kpi-value">${counts.products} × ${counts.countries} <span style="font-size:14px;color:var(--ink-subtle)">(${counts.pairs} pairs)</span></div>
        <div class="kpi-sub">${counts.countryDated} pairs with any M3–M6 date · ${counts.registrationAndRollout} with both M3 and M6 · ${counts.sources} sources</div>
      </div>

      <div class="kpi-card accent-vax">
        <div class="kpi-label">Vaccines: first approval to rollout, typical case</div>
        <div class="kpi-value">${fmtYears(vaxTotal.summary.median_low_months, vaxTotal.summary.median_high_months)}</div>
        <div class="kpi-sub">Median ${fmtInterval(vaxTotal.summary.median_low_months, vaxTotal.summary.median_high_months, "months")} over ${vaxTotal.summary.clean_pairs} first introductions with no caveat (${vaxTotal.summary.bounded_or_excluded_count} more carry a caveat and are left out)${vaxPostPq ? ` · <strong>${vaxPostPq.low_pct}%–${vaxPostPq.high_pct}% after WHO PQ</strong>` : ""}</div>
        ${waitAll && waitNoMenA ? `<div class="kpi-sub">${store.filterLags({ modality: "vaccine", segment: "Total", role: "not_introduced" }).length} product–country pairs marked not introduced. Counting the ${waitAll.waiting} cases where a country still waits for a vaccine type: <strong>${fmtInterval(waitAll.median_low_months, waitAll.median_high_months)}</strong> (${fmtInterval(waitNoMenA.median_low_months, waitNoMenA.median_high_months)} without meningococcal A), estimated</div>` : ""}
      </div>

      <div class="kpi-card accent-med">
        <div class="kpi-label">Medicines: first approval to national programme, typical case</div>
        <div class="kpi-value">${fmtYears(medTotal.summary.median_low_months, medTotal.summary.median_high_months)}</div>
        <div class="kpi-sub">Median ${fmtInterval(medTotal.summary.median_low_months, medTotal.summary.median_high_months, "months")} over ${medTotal.summary.clean_pairs} national programmes with no caveat (${medTotal.summary.bounded_or_excluded_count} more carry a caveat and are left out)${medPostPq ? ` · <strong>${medPostPq.low_pct}%–${medPostPq.high_pct}% after WHO PQ</strong> across all rollout types` : ""}</div>
      </div>

      <div class="kpi-card accent-ai">
        <div class="kpi-label">How firm are the figures?</div>
        <div class="kpi-value">${firmTotals.length} of ${allTotals.length}</div>
        <div class="kpi-sub">lags from first approval to rollout carry no caveat. The others are marked "at most", "at least" or "not counted", each with its reason. Nobody outside the project has reviewed the figures yet. <a href="/guide/">How to read the Atlas</a></div>
      </div>
    </section>

    <section class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Where the time goes, step by step (M1 → M6)</h2>
          <p class="panel-subtitle">Each bar is the median of the lags that carry no caveat. The dashed cap shows how far the precision of the dates can move it. Beside each bar, n is the number of lags with no caveat and (+N) the number with a caveat, which are left out. Under 5 lags no median is drawn. Select a bar to list the products and countries behind it.</p>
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
          <label for="wf-scope">Rollout type</label>
          <select id="wf-scope">
            <option value="">All types together (not comparable)</option>
            ${Object.keys(SCOPE_WORDS).map((k) => `<option value="${k}" ${state.wfScope === k ? "selected" : ""}>${esc(scopeWords(k))}</option>`).join("")}
          </select>
        </div>
        <div class="filter-group">
          <label for="wf-gavi">Gavi support phase</label>
          <select id="wf-gavi">
            <option value="">All ${counts.countries} countries</option>
            ${["initial_self_financing", "preparatory_transition", "accelerated_transition", "not_eligible"].map((k) => `<option value="${k}" ${state.wfGavi === k ? "selected" : ""}>${esc(fmtPhase(k))}</option>`).join("")}
          </select>
        </div>
        <div class="filter-group">
          <label for="wf-area">Disease area</label>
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
        <span class="legend-item"><span class="legend-swatch" style="background:${wfSwatchMain}"></span>Median of lags with no caveat (low end)</span>
        <span class="legend-item"><span class="legend-swatch" style="background:${wfSwatchCap};border:1px dashed var(--ink-muted)"></span>High end, from the precision of the dates</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#FEF3C7;border:1px dashed #F59E0B"></span>No lag without a caveat, so no median</span>
      </div>

      <div style="margin-top:20px;padding-top:16px;border-top:1px solid var(--border)">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px">
          <div>
            <strong>Selected step: ${esc(SEGMENT_LABELS[state.wfSelectedSeg] || state.wfSelectedSeg)}</strong>
            <span class="badge badge-clean" style="margin-left:8px">${selectedSegStats.summary.clean_pairs} with no caveat</span>
            ${selectedSegStats.summary.bounded_or_excluded_count ? `<span class="badge badge-bound">${selectedSegStats.summary.bounded_or_excluded_count} with a caveat</span>` : ""}
            ${selectedSegStats.summary.open_count ? `<span class="badge badge-neutral">${selectedSegStats.summary.open_count} not yet introduced</span>` : ""}
          </div>
          ${downloadTableButton("segment-table")}
        </div>

        ${selectedSegStats.warnings.map((w) => `<div class="notice-bar warn">${esc(w)}</div>`).join("")}

        ${CAVEAT_LEGEND}
        <div class="table-wrap" style="max-height:420px;overflow-y:auto">
          <table class="data-table lag-first" id="segment-table">
            <thead>
              <tr>
                <th>Product</th>
                <th>Country</th>
                <th>Lag, its label and the reason</th>
                <th>From: ${esc(STEP_WORDS[selectedSegRows[0]?.from_code] || "earlier step")}</th>
                <th>To: ${esc(STEP_WORDS[selectedSegRows[0]?.to_code] || "later step")}</th>
                <th>Rollout type</th>
              </tr>
            </thead>
            <tbody>
              ${
                selectedSegRows.length
                  ? selectedSegRows
                      .map(
                        (r) => `
                      <tr>
                        <td><a href="/products/${esc(r.product_id)}/" data-route="/products/${esc(r.product_id)}/"><strong>${esc(r.display_name)}</strong></a></td>
                        <td><a href="/countries/${esc(r.iso3.toLowerCase())}/" data-route="/countries/${esc(r.iso3.toLowerCase())}/">${esc(r.country_name)} (${esc(r.iso3)})</a></td>
                        <td>${lagCell(r)}</td>
                        <td>
                          <button type="button" class="click-date" data-prov-product="${esc(r.product_id)}" data-prov-iso="${r.from_code === "M1" || r.from_code === "M2" ? "" : esc(r.iso3)}" data-prov-code="${esc(r.from_code)}">${esc(r.from_date || "—")}</button>
                        </td>
                        <td>
                          <button type="button" class="click-date ${r.bound ? "has-caveat" : ""}" data-prov-product="${esc(r.product_id)}" data-prov-iso="${r.to_code === "M1" || r.to_code === "M2" ? "" : esc(r.iso3)}" data-prov-code="${esc(r.to_code)}">${esc(r.to_date || (r.status === "open" ? "not yet" : "—"))}</button>
                        </td>
                        <td>${r.m6_scope ? esc(scopeWords(r.m6_scope)) : "—"}</td>
                      </tr>`
                      )
                      .join("")
                  : `<tr><td colspan="6" style="text-align:center;color:var(--ink-subtle);padding:18px">No pair has a lag for this step under these filters.</td></tr>`
              }
            </tbody>
          </table>
        </div>
      </div>
    </section>

    <section class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Every product in every country: months from first approval to rollout</h2>
          <p class="panel-subtitle">Select a cell to read the source of its rollout date. Striped cells carry a caveat: <code>≤</code> at most, <code>≥</code> at least. <code>+</code> the country has not introduced it yet. <code>—</code> no date found, <code>other</code> another brand is used, <code>brand ?</code> brand not known, <code>n/a</code> vaccine not needed. A blank or a dash never means a product is absent from a country.</p>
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
      <div class="hero-eyebrow">By approval year and by route</div>
      <h1>Do newer products reach rollout sooner?</h1>
      <p class="hero-lead">Each point is one product in one country, placed by the year of its first approval. A rollout is a programme event. It does not show that a person could get the product. The tables below split registrations by route and medicine rollouts by type, because a pilot and a national programme are not the same event.</p>
    </section>

    <section class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Year of first approval against months to rollout</h2>
          <p class="panel-subtitle">The lines join the median of each approval year over lags with no caveat, however few lags that year has. Diamonds are lags with a caveat ("at most" or "at least") and stay out of the lines. Newer products have had less time to show a long lag, so a falling line does not by itself show that access got faster. Select a point to read its source.</p>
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
        <span class="legend-item"><span class="legend-swatch" style="background:#0F766E;border-radius:99px"></span>Vaccine, no caveat (the whisker is the precision of the dates)</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#B45309;border-radius:99px"></span>Medicine in a national programme, no caveat</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#4F46E5;border-radius:99px"></span>Diagnostic, no caveat</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#BE123C;border-radius:99px"></span>Biologic, no caveat</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#FFFFFF;border:2px solid var(--ink-muted);transform:rotate(45deg)"></span>Lag with a caveat (kept out of the lines)</span>
      </div>
    </section>

    <div class="two-col">
      <section class="panel">
        <h2 class="panel-title">How products were registered nationally (M3)</h2>
        <p class="panel-subtitle" style="margin-bottom:12px">A registration through WHO's collaborative procedure is a latest possible date, because an earlier national registration cannot be ruled out.</p>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Group</th>
                <th>Route</th>
                <th>Dates found</th>
                <th>Prequalification to registration, no caveat</th>
                <th>The same, at most</th>
              </tr>
            </thead>
            <tbody>
              ${rpRows
                .map(
                  (r) => `
                  <tr>
                    <td><span class="badge ${modBadge(r.modality)}">${esc(r.modality)}</span></td>
                    <td>${esc(fmtPhase(r.regulatory_pathway))}</td>
                    <td class="mono">${r.found}</td>
                    <td class="mono">${medianOrCount(r.clean_med_lo, r.clean_med_hi, r.clean_n)}</td>
                    <td class="mono">${r.ub_n >= MIN_PAIRS ? `≤ ${Number(r.ub_med_hi).toFixed(1)} mo (n=${r.ub_n})` : r.ub_n ? `n=${r.ub_n}, too few for a median` : "—"}</td>
                  </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </section>

      <section class="panel">
        <h2 class="panel-title">Medicine rollouts by type</h2>
        <p class="panel-subtitle" style="margin-bottom:12px">National programmes, ministry pilots, policy adoptions and clinic samples are different events, so each has its own row and its own median (decision DEC-2026-12-22-03). For the TB medicines, "ministry pilot" means fewer than 10 patients a year reported to WHO.</p>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Rollout type</th>
                <th>Pairs with no caveat</th>
                <th>Their median</th>
                <th>Pairs with a caveat</th>
              </tr>
            </thead>
            <tbody>
              ${medScopes
                .map(
                  (s) => `
                  <tr>
                    <td>${esc(scopeWords(s.scope))}</td>
                    <td class="mono">${s.clean_pairs}</td>
                    <td class="mono">${s.clean_pairs >= MIN_PAIRS ? fmtInterval(s.median_low_months, s.median_high_months) : s.clean_pairs ? "too few for a median" : "none: every pair carries a caveat"}</td>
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
      <div class="hero-eyebrow">Prices</div>
      <h1>Published prices beside the lags</h1>
      <p class="hero-lead">Nominal Global Fund PQR delivery prices (USD) for essential medicines and UNICEF Supply Division Gavi FCA awards (original USD/EUR, never FX-converted) joined with access lags and Gavi transition tiers.</p>
    </section>

    <div class="notice-bar">
      <strong>Price Integrity Rules (DEC-2026-12-22-02):</strong> Currencies are preserved in original published denominations (USD or EUR; never converted). Forecast years are excluded. Donated first doses (e.g., MVIP Mosquirix, HPV demos) carry no price. Global Fund medicine prices reflect Global Fund procurement only.
    </div>

    <div class="two-col">
      <section class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">Published price by year</h2>
            <p class="panel-subtitle">Choose a product to see its published prices over time.</p>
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
            <h2 class="panel-title">Price against the lag to rollout</h2>
            <p class="panel-subtitle">Select a dot or a diamond to read the source of its rollout date. A pattern here is not a cause: price and lag both depend on the product and the year.</p>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap">
            <select id="price-scatter-mod">
              <option value="all" ${state.priceScatterModality === "all" ? "selected" : ""}>All product groups</option>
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
          <h2 class="panel-title">${esc(selProd.display_name)}: lag and price by country</h2>
          <p class="panel-subtitle">Select a country to open its page, or a lag to read the source of its rollout date.</p>
        </div>
        <a class="btn btn-sm" href="/products/${esc(selProd.product_id)}/" data-route="/products/${esc(selProd.product_id)}/">Open Full Product Dossier →</a>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Country</th>
              <th>Gavi support phase</th>
              <th>Lag to rollout and its label</th>
              <th>Price at first delivery</th>
              <th>Latest price</th>
              <th>Cost per person (first to latest, USD)</th>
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
                      ${r.headline_lag_status === "computed" ? `${fmtLag(r.headline_lag_bound, r.headline_lag_low_months, r.headline_lag_high_months)}` : esc(lagWords({ status: r.headline_lag_status }).label)}
                    </button>
                    ${r.headline_lag_status === "computed" ? `<span class="badge ${r.headline_lag_bound ? "badge-bound" : "badge-clean"}">${esc(BOUND_WORDS[r.headline_lag_bound || ""] || r.headline_lag_bound)}</span>` : ""}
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
      const headlineLabel = p.modality === "biologic" ? "Approval to registration, median" : "Approval to rollout, median";
      const headline = headlineLags(p);
      const { summary } = summarizeLags(headline.rows);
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
            <span><strong>${headlineLabel}:</strong> <span class="mono">${summary.clean_pairs >= MIN_PAIRS ? fmtInterval(summary.median_low_months, summary.median_high_months) : "too few countries"}</span></span>
            <span>${summary.clean_pairs} ${headline.what} with no caveat</span>
            ${summary.bounded_or_excluded_count ? `<span style="color:var(--warn)">${summary.bounded_or_excluded_count} with a caveat</span>` : ""}
            ${summary.open_count ? `<span>${summary.open_count} not yet introduced</span>` : ""}
          </div>
        </a>`;
    })
    .join("");

  root.innerHTML = `
    <section class="hero">
      <div class="hero-eyebrow">Products</div>
      <h1>The ${store.t.products.length} products the Atlas follows</h1>
      <p class="hero-lead">Choose a vaccine, medicine, diagnostic or biologic to see its dates in each of the ${store.t.countries.length} countries, with the source, the caveats and the published prices. These products were chosen by the project. They are not a sample of all health products.</p>
    </section>

    <div class="filter-bar">
      <input type="search" id="prod-search" placeholder="Filter by product, disease or maker" value="${esc(state.prodSearch)}" style="min-width:260px;flex:1" />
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
    ? "First approval to national registration, typical country"
    : "First approval to rollout, typical country";
  const headlineColLabel = isBio ? "Approval to registration: lag, label and reason" : "Approval to rollout: lag, label and reason";
  const totalLags = store.filterLags({ product_id: productId, segment: headlineSeg });
  const { warnings } = summarizeLags(totalLags);
  const headline = headlineLags(p);
  const { summary } = summarizeLags(headline.rows);
  const otherKinds = totalLags.filter((r) => r.status === "computed" && !r.bound).length - summary.clean_pairs;
  const priceByIso = new Map(store.t.lag_prices.filter((lp) => lp.product_id === productId).map((lp) => [lp.iso3, lp]));
  const totalByIso = new Map(totalLags.map((l) => [l.iso3, l]));
  const annualSeries = store.t.prices_annual.filter(
    (r) => r.product_id === productId && (p.modality === "vaccine" || r.scope === "global_fund_worldwide")
  );
  const cites = store.formatCitations(`${store.bundle.canonical_url.replace(/\/$/, "")}/products/${p.product_id}/`);

  const countriesSorted = [...store.t.countries].sort((a, b) => a.name.localeCompare(b.name));
  const tableRows = countriesSorted
    .map((c) => {
      const cellBtn = (code) => {
        const m = store.milestoneByKey.get(`${productId}|${c.iso3}|${code}`);
        if (!m || m.status !== "found") return noDate(m);
        const hasCav = (store.caveatsByKey.get(`${productId}|${c.iso3}|${code}`) || []).length > 0;
        return `<button type="button" class="click-date ${hasCav ? "has-caveat" : ""}" data-prov-product="${esc(productId)}" data-prov-iso="${esc(c.iso3)}" data-prov-code="${code}">${esc(m.date)}</button>`;
      };
      const lg = totalByIso.get(c.iso3);
      const pr = priceByIso.get(c.iso3);
      return `
        <tr>
          <td><a href="/countries/${esc(c.iso3.toLowerCase())}/" data-route="/countries/${esc(c.iso3.toLowerCase())}/"><strong>${esc(c.name)}</strong> (${esc(c.iso3)})</a>${pairLink(productId, c.iso3)}</td>
          <td>${lagCell(lg)}</td>
          <td>${cellBtn("M3")}</td>
          <td>${cellBtn("M4")}</td>
          <td>${cellBtn("M5")}</td>
          <td>${cellBtn("M6")}${store.milestoneByKey.get(`${productId}|${c.iso3}|M6`)?.m6_scope ? `<div class="lag-reason">${esc(scopeWords(store.milestoneByKey.get(`${productId}|${c.iso3}|M6`).m6_scope))}</div>` : ""}</td>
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
        <span class="mono" style="font-size:12px;color:var(--ink-subtle)">id: ${esc(p.product_id)}</span>
      </div>
      <h1>${esc(p.display_name)}</h1>
      <p class="hero-lead">${esc(p.specification || p.definition || "")} · Maker: ${esc(p.manufacturer || "several generic makers")} · Regulator of record: ${esc(p.nra_of_record || "—")}</p>
    </section>

    <section class="kpi-grid">
      <div class="kpi-card accent-ink">
        <div class="kpi-label">First approval (M1)</div>
        <div class="kpi-value" style="font-size:20px">
          <button type="button" class="click-date ${(store.caveatsByKey.get(`${productId}||M1`) || []).length ? "has-caveat" : ""}" data-prov-product="${esc(productId)}" data-prov-iso="" data-prov-code="M1">${esc(m1?.date || "—")} (${esc(m1?.date_precision || "—")})</button>
        </div>
        <div class="kpi-sub">${esc(approvalRouteWords(p) || "Select the date to read its source")}</div>
      </div>

      <div class="kpi-card accent-ai">
        <div class="kpi-label">WHO prequalification or FDA tentative approval (M2)</div>
        <div class="kpi-value" style="font-size:20px">
          <button type="button" class="click-date" data-prov-product="${esc(productId)}" data-prov-iso="" data-prov-code="M2">${esc(m2?.date || "—")} (${esc(m2?.date_precision || "—")})</button>
        </div>
        <div class="kpi-sub">WHO IDs: ${esc(p.who_product_ids || "—")}</div>
      </div>

      <div class="kpi-card ${p.modality === "vaccine" ? "accent-vax" : "accent-med"}">
        <div class="kpi-label">${headlineKpiLabel}</div>
        <div class="kpi-value">${summary.clean_pairs >= MIN_PAIRS ? fmtYears(summary.median_low_months, summary.median_high_months) : "Too few countries for a median"}</div>
        <div class="kpi-sub">${summary.clean_pairs >= MIN_PAIRS ? `Median ${fmtInterval(summary.median_low_months, summary.median_high_months, "months")} over ` : ""}${summary.clean_pairs} ${headline.what} with no caveat · ${summary.bounded_or_excluded_count} with a caveat, left out${otherKinds > 0 ? ` · ${otherKinds} of another kind (${p.modality === "vaccine" ? "a later switch or addition of the brand" : "a pilot, an adopted policy or a sample of clinics"}), not counted here` : ""}${p.modality === "vaccine" ? ` · ${store.filterLags({ product_id: productId, segment: "Total", role: "not_introduced" }).length} not yet introduced` : ""}</div>
      </div>
    </section>

    ${warnings.map((w) => `<div class="notice-bar warn">${esc(w)}</div>`).join("")}

    <section class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Timeline in each of the ${store.t.countries.length} countries</h2>
          <p class="panel-subtitle">Select a circle, or a dashed line for the worldwide dates, to read the source and the passage the date was read from.</p>
        </div>
      </div>
      <div class="chart-wrap">${renderProductSwimlaneSvg(productId, store)}</div>
      <div class="chart-legend">
        <span class="legend-item"><span class="legend-swatch" style="background:#4338CA;border-radius:99px"></span>National registration (M3)</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#D97706;border-radius:99px"></span>Financing or first order (M4)</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#0284C7;border-radius:99px"></span>First delivery (M5)</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#0F766E;border-radius:99px"></span>Rollout (M6)</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#FFFFFF;border:2px solid #F59E0B;border-radius:99px"></span>Gold ring: the date carries a caveat</span>
      </div>
    </section>

    <section class="panel">
      <div class="panel-header">
        <h2 class="panel-title">Dates and lag by country</h2>
        ${downloadTableButton("product-table")}
      </div>
      ${CAVEAT_LEGEND}
      <div class="table-wrap">
        <table class="data-table lag-first" id="product-table">
          <thead>
            <tr><th>Country</th><th>${headlineColLabel}</th><th>Registration (M3)</th><th>Financing (M4)</th><th>Delivery (M5)</th><th>Rollout (M6)</th><th>Latest price</th></tr>
          </thead>
          <tbody>${tableRows}</tbody>
        </table>
      </div>
    </section>

    <div class="two-col">
      <section class="panel">
        <h2 class="panel-title" style="margin-bottom:10px">Published price by year</h2>
        <div class="chart-wrap">${renderPriceTrajectorySvg(annualSeries, { productName: p.display_name, modality: p.modality })}</div>
      </section>

      <section class="panel">
        <h2 class="panel-title" style="margin-bottom:10px">Cite this page</h2>
        <div class="code-block" style="margin-bottom:10px">${esc(cites.apa)}</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button type="button" class="btn btn-primary btn-sm" data-copy-text="${esc(cites.apa)}" data-copy-label="Citation copied">Copy citation</button>
          <button type="button" class="btn btn-sm" data-copy-text="${esc(cites.investment_memo_footnote)}" data-copy-label="Footnote copied">Copy as a footnote</button>
          <button type="button" class="btn btn-sm" data-copy-text="${esc(cites.bibtex)}" data-copy-label="BibTeX copied">Copy BibTeX</button>
        </div>
      </section>
    </div>
  `;
}

/* =========================================================================
 * View 5: Country Directory (/countries) & Canonical Country Dossier (/countries/:iso3)
 * ========================================================================= */
// What is documented for a country. Counts of dates, never a speed.
function documented(iso3) {
  const counts = { M3: 0, M4: 0, M5: 0, M6: 0, any: 0 };
  for (const p of store.t.products) {
    let any = false;
    for (const code of ["M3", "M4", "M5", "M6"]) {
      const m = store.milestoneByKey.get(`${p.product_id}|${iso3}|${code}`);
      if (m && m.status === "found" && m.date) {
        counts[code] += 1;
        any = true;
      }
    }
    if (any) counts.any += 1;
  }
  return counts;
}

function pairHasPage(productId, iso3) {
  return ["M3", "M4", "M5", "M6"].some((code) => {
    const m = store.milestoneByKey.get(`${productId}|${iso3}|${code}`);
    return m && m.status === "found" && m.date;
  });
}

function pairLink(productId, iso3) {
  if (!pairHasPage(productId, iso3)) return "";
  return ` <a class="pair-link" href="/products/${esc(productId)}/${esc(iso3.toLowerCase())}/">all dates and sources</a>`;
}

function renderCountriesDirectory(root) {
  const countries = [...store.t.countries].sort((a, b) => a.name.localeCompare(b.name));
  const cards = countries
    .map((c) => {
      const ctx = store.contextByIso.get(c.iso3) || {};
      const doc = documented(c.iso3);
      return `
        <a class="entity-card" href="/countries/${esc(c.iso3.toLowerCase())}/" data-route="/countries/${esc(c.iso3.toLowerCase())}/">
          <div class="entity-card-top">
            <span class="badge badge-neutral">${esc(c.iso3)} · ${esc(fmtPhase(ctx.gavi_transition_phase))}</span>
            <span class="mono" style="font-size:11px;color:var(--ink-subtle)">income per person $${fmtNum(ctx.gni_per_capita_usd)}</span>
          </div>
          <h3>${esc(c.name)}</h3>
          <div style="font-size:12px;color:var(--ink-muted)">Regulator: ${esc(c.regulator)} · Children aged 0 to 14: ${ctx.population_0_14 ? `${(ctx.population_0_14 / 1e6).toFixed(1)} million` : "—"}</div>
          <div class="entity-card-metrics">
            <span>Rollout dated for <strong>${doc.M6}</strong> of ${store.t.products.length} products</span>
            <span>Registration dated for <strong>${doc.M3}</strong></span>
          </div>
        </a>`;
    })
    .join("");

  root.innerHTML = `
    <section class="hero">
      <div class="hero-eyebrow">Countries</div>
      <h1>The ${countries.length} countries the Atlas follows</h1>
      <p class="hero-lead">Each card says how much is documented for a country, in alphabetical order. The Atlas gives no median and no rank for a country: from first approval to rollout, no country has more than ${mostCleanPerCountry()} lags without a caveat in one product group, and they are for different products. A missing date means the Atlas found no public source, not that the product is absent.</p>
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
  const doc = documented(iso3);
  const nProducts = store.t.products.length;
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
        if (!m || m.status !== "found") return noDate(m);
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
            <span class="badge ${modBadge(p.modality)}" style="margin-left:5px">${modShort(p.modality)}</span>${pairLink(p.product_id, iso3)}
          </td>
          <td>${lagCell(lg, isBio ? ' <span class="lag-reason">approval to registration</span>' : "")}</td>
          <td>${mkBtn("M3")}${m3?.status === "found" && m3?.regulatory_pathway ? `<div class="lag-reason">${esc(fmtPhase(m3.regulatory_pathway))}</div>` : ""}</td>
          <td>${mkBtn("M5")}</td>
          <td>${mkBtn("M6")}${store.milestoneByKey.get(`${p.product_id}|${iso3}|M6`)?.m6_scope ? `<div class="lag-reason">${esc(scopeWords(store.milestoneByKey.get(`${p.product_id}|${iso3}|M6`).m6_scope))}</div>` : ""}</td>
          <td class="mono">${pr?.latest_price_low !== null && pr?.latest_price_low !== undefined && pr?.latest_price_low !== "" ? `${esc(pr.latest_currency)} ${Number(pr.latest_price_low).toFixed(pr.latest_price_low < 1 ? 4 : 2)}` : "—"}</td>
        </tr>`;
    })
    .join("");

  root.innerHTML = `
    <div class="breadcrumb">
      <a href="/countries/" data-route="/countries/">Countries</a> <span>/</span> <span>${esc(c.name)} (${esc(iso3)})</span>
    </div>

    <section class="hero">
      <div class="hero-eyebrow">${esc([ctx.who_region, ctx.world_bank_income_group].filter(Boolean).join(" · "))} · Gavi: ${esc(fmtPhase(ctx.gavi_transition_phase))}</div>
      <h1>${esc(c.name)} (${esc(iso3)})</h1>
      <p class="hero-lead">National regulator: <strong>${esc(c.regulator)}</strong>. What a date in its public register means: ${esc(fmtPhase(c.register_date_meaning))}. ${String(c.register_lapsed_dropped).toLowerCase() === "true" ? "The register drops entries that have lapsed, so a registration date from it is a latest possible date." : ""}</p>
    </section>

    <section class="kpi-grid">
      <div class="kpi-card accent-ink">
        <div class="kpi-label">Income and population</div>
        <div class="kpi-value" style="font-size:20px">$${fmtNum(ctx.gni_per_capita_usd)} <span style="font-size:12px;color:var(--ink-subtle)">income per person (${esc(ctx.gni_year)})</span></div>
        <div class="kpi-sub">Population ${ctx.population_total ? `${(ctx.population_total / 1e6).toFixed(1)} million` : "—"} · aged 0 to 14: ${ctx.population_0_14 ? `${(ctx.population_0_14 / 1e6).toFixed(1)} million` : "—"} · Global Fund deliveries on record: ${fmtNum(ctx.global_fund_tracked_deliveries)}</div>
      </div>

      <div class="kpi-card accent-vax">
        <div class="kpi-label">Products with a rollout date</div>
        <div class="kpi-value">${doc.M6} of ${nProducts}</div>
        <div class="kpi-sub">A rollout is a programme event: a national programme, a pilot or an adopted policy. The table names which.</div>
      </div>

      <div class="kpi-card accent-med">
        <div class="kpi-label">Products with a registration date</div>
        <div class="kpi-value">${doc.M3} of ${nProducts}</div>
        <div class="kpi-sub">${doc.any} of ${nProducts} products have at least one dated step here. A product with no date is one the Atlas found no public source for. It may still be registered or in use.</div>
      </div>

      <div class="kpi-card accent-ai">
        <div class="kpi-label">Why there is no country median</div>
        <div class="kpi-value" style="font-size:18px">Too few comparable lags</div>
        <div class="kpi-sub">From first approval to rollout, no country has more than ${mostCleanPerCountry()} lags without a caveat in one product group, and they are for different products. Read each row with its label.</div>
      </div>
    </section>

    <div class="notice-bar">
      <div><strong>About the register of ${esc(c.regulator)}:</strong> ${esc(c.register_notes || "No note recorded.")} ${c.register_url ? `· <a href="${esc(c.register_url)}" target="_blank" rel="noopener">Open the register</a>` : ""}</div>
    </div>

    <section class="panel">
      <div class="panel-header">
        <h2 class="panel-title">The ${store.t.products.length} products in ${esc(c.name)}</h2>
        ${downloadTableButton("country-table")}
      </div>
      ${CAVEAT_LEGEND}
      <div class="table-wrap">
        <table class="data-table lag-first" id="country-table">
          <thead><tr><th>Product</th><th>Approval to rollout: lag, label and reason</th><th>Registration (M3)</th><th>Delivery (M5)</th><th>Rollout (M6)</th><th>Latest price</th></tr></thead>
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
      <div class="hero-eyebrow">Query the data in your browser</div>
      <h1>SQL Lab</h1>
      <p class="hero-lead">Run read-only <code>SELECT</code> / <code>WITH</code> queries against all 12 tables and 6 ready-made views (<code>v_clean_lags</code>, <code>v_bounded_or_excluded_lags</code>, <code>v_open_lags</code>, <code>v_milestone_provenance</code>, <code>v_price_vs_lag</code>, <code>v_regulatory_pathways</code>).</p>
      <p class="hero-lead"><strong>Before you average anything:</strong> the <code>lags</code> table holds every lag, including those marked at most, at least or not counted. For a median, read <code>v_clean_lags</code>, or filter <code>status = 'computed' AND bound = ''</code>, and keep one <code>segment</code> and one rollout type. A median per country rests on too few comparable dates to rank countries. <a href="/guide/">How to read the Atlas</a></p>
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

// Written once at compile time and never redrawn in the browser: the guide, the method, and one page per product in a country.
const COMPILED_ONLY = /^\/(?:about|guide|data|methodology)$|^\/products\/[^/]+\/[^/]+$/;

// On a phone a table row is laid out as a card, so each cell carries its column heading.
function labelCells(root) {
  root.querySelectorAll("table.lag-first").forEach((table) => {
    const heads = [...table.querySelectorAll("thead th")].map((th) => th.textContent.trim());
    table.querySelectorAll("tbody tr").forEach((tr) => {
      [...tr.children].forEach((td, i) => { if (i && heads[i] && td.tagName === "TD") td.dataset.label = heads[i]; });
    });
  });
}

function renderCurrentRoute() {
  if (!store) return;
  const pathname = window.location.pathname.replace(/\/+$/, "") || "/";
  const root = document.getElementById("app-root");
  closeProvenanceDrawer();
  updateNavActive(pathname);
  if (COMPILED_ONLY.test(pathname)) {
    // After a back or forward step the compiled page may not be the one in the document.
    const shown = document.querySelector(".snapshot[data-path]")?.dataset.path;
    if (shown !== pathname.toLowerCase() + "/") window.location.reload();
    return;
  }
  const interactive = ["/waterfall", "/cohorts", "/prices", "/sql"].includes(pathname);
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
    const views = { cohorts: "By approval year and by route", prices: "Prices", sql: "SQL" };
    const title = label || views[group] || (group ? group[0].toUpperCase() + group.slice(1) : "Overview");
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
  } else {
    document.head.insertAdjacentHTML("beforeend", '<meta name="robots" content="noindex">');
    root.innerHTML = '<h1>Page not found</h1><a href="/">Return to the overview</a>';
  }
}

function navigate(path) {
  if (COMPILED_ONLY.test(path.split("?")[0].replace(/\/+$/, ""))) {
    window.location.assign(path);
    return;
  }
  if (window.location.pathname + window.location.search !== path) {
    window.history.pushState({}, "", path);
  }
  window.scrollTo({ top: 0, behavior: "instant" });
  renderCurrentRoute();
}

function bindGlobalEvents() {
  // Views redraw themselves after a filter change, so label the cells whenever the page content changes.
  const appRoot = document.getElementById("app-root");
  new MutationObserver(() => labelCells(appRoot)).observe(appRoot, { childList: true, subtree: true });
  labelCells(appRoot);
  document.addEventListener("click", (e) => {
    const copyBtn = e.target.closest("[data-copy-text]");
    if (copyBtn) {
      copyText(copyBtn.dataset.copyText, copyBtn.dataset.copyLabel || "Copied");
      return;
    }

    const dl = e.target.closest("[data-download-table]");
    if (dl) {
      const table = document.getElementById(dl.dataset.downloadTable);
      if (table) {
        const text = (cell) => `"${cell.innerText.replace(/\s+/g, " ").trim().replace(/"/g, '""')}"`;
        const lines = [...table.querySelectorAll("tr")].map((tr) => [...tr.children].map(text).join(","));
        const name = `access-lag-atlas-${location.pathname.replace(/^\/|\/$/g, "").replace(/\//g, "-") || "overview"}-${store.bundle.built_at_utc.slice(0, 10)}.csv`;
        downloadBlob(`${lines.join("\n")}\n`, name, "text/csv");
      }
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
    const preview = bundle.release_match === "preview";
    const kind = preview ? "Preview build" : `Version ${bundle.dataset_version}, built`;
    document.getElementById("header-version-meta").textContent = `${kind} ${bundle.built_at_utc.slice(0, 10)} · ${counts.products} products × ${counts.countries} countries`;
    document.getElementById("footer-version").textContent = `${kind} ${bundle.built_at_utc} · bundle SHA-256 ${store.bundleSha256 || "unavailable"} (loaded in ${loadMs} ms)`;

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
