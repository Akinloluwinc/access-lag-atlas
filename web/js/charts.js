/**
 * Access Lag Atlas — Pure-SVG Editorial Interactive Charts (`charts.js`)
 *
 * Every chart preserves epistemic interval honesty ([low, high] brackets) and
 * visual distinction between clean unbounded lags vs. bounded/excluded lags.
 * Every bar, point, and milestone node carries click hooks for the Provenance Drawer.
 */

import { fmtLag, fmtInterval, BOUND_WORDS } from "./epistemic.js";

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export const SEGMENT_LABELS = {
  A: "A · First approval (M1) → WHO PQ (M2)",
  B: "B · WHO PQ (M2) → National Reg (M3)",
  C: "C · WHO PQ (M2) → Funding/PO (M4)",
  D: "D · Funding (M4) → Delivery (M5)",
  E: "E · Delivery (M5) → Rollout (M6)",
  PQ_to_first_doses: "WHO PQ → First Doses (M5)",
  PQ_to_rollout: "WHO PQ → Rollout (M6)",
  reg_to_rollout: "National Reg (M3) → Rollout (M6)",
  to_first_doses: "Approval (M1) → First Doses (M5)",
  approval_to_registration: "Approval (M1) → Nat. Reg (M3)",
  approval_to_delivery: "Approval (M1) → Delivery (M5)",
  registration_to_delivery: "Nat. Reg (M3) → Delivery (M5)",
  Total: "Total · Approval (M1) → Rollout (M6)",
};

/**
 * 1. Step-by-step lag chart (horizontal interval bars)
 */
export function renderWaterfallSvg(segmentSummaries, { modality = "vaccine", selectedSegment = "Total" } = {}) {
  const width = 880;
  const rowH = 42;
  const padTop = 26;
  const padBottom = 34;
  const leftLabelW = 240;
  const rightAnnotW = 225;
  const plotW = width - leftLabelW - rightAnnotW;
  const height = padTop + segmentSummaries.length * rowH + padBottom;

  const maxVal = Math.max(
    60,
    ...segmentSummaries.map((s) => Math.max(s.median_high_months ?? 0, s.median_low_months ?? 0, 0))
  );
  const scaleMax = Math.ceil(maxVal / 20) * 20;
  const x = (v) => leftLabelW + (Math.max(0, v) / scaleMax) * plotW;

  const modPalette = {
    vaccine: ["#0F766E", "#14B8A6", "#F0FDFA"],
    medicine: ["#B45309", "#F59E0B", "#FFFBEB"],
    diagnostic: ["#4F46E5", "#818CF8", "#EEF2FF"],
    biologic: ["#BE123C", "#FB7185", "#FFF1F2"],
  };
  const [colorMain, colorCap, colorBgSel] = modPalette[modality] || modPalette.vaccine;

  const ticks = [];
  const step = scaleMax <= 80 ? 20 : scaleMax <= 160 ? 40 : 50;
  for (let t = 0; t <= scaleMax; t += step) ticks.push(t);

  const gridLines = ticks
    .map(
      (t) => `
      <line x1="${x(t)}" y1="${padTop - 6}" x2="${x(t)}" y2="${height - padBottom}" stroke="#E5E2D9" stroke-dasharray="${t === 0 ? "none" : "3,3"}" />
      <text x="${x(t)}" y="${height - 12}" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="10.5" fill="#6B7280">${t} mo</text>`
    )
    .join("");

  const rowsHtml = segmentSummaries
    .map((s, idx) => {
      const y = padTop + idx * rowH;
      const isTotal = s.segment === "Total";
      const isSelected = s.segment === selectedSegment;
      const label = SEGMENT_LABELS[s.segment] || s.segment;
      const barY = y + 9;
      const barH = 22;

      let barPart = "";
      let annotText = "";
      if (s.clean_pairs > 0 && s.clean_pairs < 5) {
        // Too few lags for a median: the count stands alone.
        barPart = `
          <rect x="${x(0)}" y="${barY + 2}" width="170" height="${barH - 4}" rx="4" fill="#F3F4F6" stroke="#9CA3AF" stroke-dasharray="3,2" />
          <text x="${x(0) + 8}" y="${barY + 15}" font-family="JetBrains Mono, monospace" font-size="10" fill="#374151">too few for a median</text>
        `;
        annotText = `n=${s.clean_pairs}${s.bounded_or_excluded_count ? ` (+${s.bounded_or_excluded_count})` : ""}`;
      } else if (s.clean_pairs > 0 && s.median_low_months !== null) {
        const lo = Math.max(0, s.median_low_months);
        const hi = Math.max(lo, s.median_high_months ?? lo);
        const x0 = x(0);
        const xLo = x(lo);
        const xHi = x(hi);
        const capW = Math.max(xHi - xLo, 0);
        const fill = isTotal ? "#111827" : colorMain;
        const capFill = isTotal ? "#6B7280" : colorCap;

        barPart = `
          <rect x="${x0}" y="${barY}" width="${Math.max(xLo - x0, 2)}" height="${barH}" rx="4" fill="${fill}" opacity="0.9" />
          ${capW > 1 ? `<rect x="${xLo}" y="${barY}" width="${capW}" height="${barH}" rx="3" fill="${capFill}" opacity="0.42" stroke="${fill}" stroke-width="1" stroke-dasharray="2,2" />` : ""}
          ${s.median_low_months < 0 ? `<text x="${x0 + 6}" y="${barY + 15}" font-family="JetBrains Mono, monospace" font-size="10" fill="#B91C1C">${s.median_low_months.toFixed(1)} mo (pre-milestone)</text>` : ""}
        `;
        annotText = `${fmtInterval(s.median_low_months, s.median_high_months)} · n=${s.clean_pairs}${s.bounded_or_excluded_count ? ` (+${s.bounded_or_excluded_count})` : ""}`;
      } else {
        barPart = `
          <rect x="${x(0)}" y="${barY + 2}" width="170" height="${barH - 4}" rx="4" fill="#FEF3C7" stroke="#F59E0B" stroke-dasharray="3,2" />
          <text x="${x(0) + 8}" y="${barY + 15}" font-family="JetBrains Mono, monospace" font-size="10" fill="#92400E">none without a caveat</text>
        `;
        annotText = `n=0${s.bounded_or_excluded_count ? ` (+${s.bounded_or_excluded_count})` : ""}`;
      }

      return `
        <g class="chart-clickable" data-waterfall-segment="${esc(s.segment)}" role="button" tabindex="0">
          <rect x="0" y="${y}" width="${width}" height="${rowH - 2}" rx="6" fill="${isSelected ? colorBgSel : "transparent"}" stroke="${isSelected ? colorMain : "transparent"}" stroke-width="1" />
          <text x="${leftLabelW - 12}" y="${y + 24}" text-anchor="end" font-family="Inter, sans-serif" font-size="12" font-weight="${isTotal || isSelected ? "700" : "500"}" fill="${isTotal ? "#111827" : "#374151"}">${esc(label)}</text>
          ${barPart}
          <text x="${width - rightAnnotW + 12}" y="${y + 24}" font-family="JetBrains Mono, monospace" font-size="11" font-weight="${isTotal ? "700" : "500"}" fill="#111827">${esc(annotText)}</text>
        </g>
      `;
    })
    .join("");

  return `
    <svg class="chart-svg" viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Median lag for each step from first approval to rollout">
      ${gridLines}
      ${rowsHtml}
    </svg>
  `;
}

/**
 * 2. Cohort Acceleration Scatter + Trend Line (M1 Year vs Total Lag)
 */
export function renderCohortAccelerationSvg(rows, { showBounded = true } = {}) {
  const width = 880;
  const height = 390;
  const pad = { top: 24, right: 28, bottom: 48, left: 62 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const computed = rows.filter((r) => r.status === "computed" && r.m1_year);
  const clean = computed.filter((r) => !r.bound);
  const bounded = showBounded ? computed.filter((r) => Boolean(r.bound)) : [];
  const allShown = [...clean, ...bounded];

  if (!allShown.length) {
    return `<div class="notice-bar">No computed cohort rows match the current filter.</div>`;
  }

  const minYr = Math.min(...allShown.map((r) => r.m1_year)) - 1;
  const maxYr = Math.max(...allShown.map((r) => r.m1_year)) + 1;
  const maxLag = Math.ceil(Math.max(40, ...allShown.map((r) => Number(r.lag_high_months ?? r.lag_low_months ?? 0))) / 20) * 20;

  const x = (yr) => pad.left + ((yr - minYr) / Math.max(1, maxYr - minYr)) * plotW;
  const y = (mo) => pad.top + plotH - (Math.max(0, mo) / maxLag) * plotH;

  // Compute deterministic horizontal jitter per (m1_year, product_id, iso3)
  const byYrCount = new Map();
  const jitterFor = (r) => {
    const idx = byYrCount.get(r.m1_year) || 0;
    byYrCount.set(r.m1_year, idx + 1);
    const offset = ((idx % 7) - 3) * 0.085;
    return offset;
  };

  // Y gridlines
  const yTicks = [];
  const yStep = maxLag <= 100 ? 20 : maxLag <= 200 ? 40 : 50;
  for (let v = 0; v <= maxLag; v += yStep) yTicks.push(v);

  const grid = yTicks
    .map(
      (v) => `
      <line x1="${pad.left}" y1="${y(v)}" x2="${width - pad.right}" y2="${y(v)}" stroke="#E5E2D9" stroke-dasharray="${v === 0 ? "none" : "3,3"}" />
      <text x="${pad.left - 10}" y="${y(v) + 4}" text-anchor="end" font-family="JetBrains Mono, monospace" font-size="10.5" fill="#6B7280">${v}</text>`
    )
    .join("");

  // X ticks every 2 years
  const xTicks = [];
  for (let yr = Math.ceil(minYr / 2) * 2; yr <= maxYr; yr += 2) xTicks.push(yr);
  const xAxis = xTicks
    .map(
      (yr) => `
      <line x1="${x(yr)}" y1="${pad.top}" x2="${x(yr)}" y2="${pad.top + plotH}" stroke="#F1EFE8" />
      <text x="${x(yr)}" y="${height - 18}" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="10.5" fill="#6B7280">${yr}</text>`
    )
    .join("");

  const modStroke = { vaccine: "#0F766E", medicine: "#B45309", diagnostic: "#4F46E5", biologic: "#BE123C" };
  // Cohort median trend line per modality (clean unbounded only)
  const trendLines = ["vaccine", "medicine", "diagnostic", "biologic"]
    .map((mod) => {
      const byYr = new Map();
      for (const r of clean) {
        if (r.modality !== mod) continue;
        if (!byYr.has(r.m1_year)) byYr.set(r.m1_year, []);
        byYr.get(r.m1_year).push((Number(r.lag_low_months) + Number(r.lag_high_months)) / 2);
      }
      const pts = [...byYr.entries()]
        .sort(([a], [b]) => a - b)
        .map(([yr, vals]) => {
          vals.sort((a, b) => a - b);
          const m = vals[Math.floor(vals.length / 2)];
          return { yr, m, n: vals.length };
        });
      if (pts.length < 2) return "";
      const pathD = pts.map((p, i) => `${i === 0 ? "M" : "L"} ${x(p.yr).toFixed(1)} ${y(p.m).toFixed(1)}`).join(" ");
      const stroke = modStroke[mod] || "#0F766E";
      return `<path d="${pathD}" fill="none" stroke="${stroke}" stroke-width="2.5" opacity="0.72" />`;
    })
    .join("");

  const pointsHtml = allShown
    .map((r) => {
      const cx = x(r.m1_year + jitterFor(r));
      const yLo = y(Number(r.lag_low_months));
      const yHi = y(Number(r.lag_high_months));
      const yMid = (yLo + yHi) / 2;
      const color = modStroke[r.modality] || "#0F766E";
      const tip = `${r.display_name} (${r.country_name}) · M1 ${r.m1_year} · ${fmtLag(r.bound, r.lag_low_months, r.lag_high_months)}${r.bound ? ` (${BOUND_WORDS[r.bound] || r.bound})` : " (no caveat)"}`;

      if (r.bound) {
        return `
          <g class="chart-clickable" data-prov-product="${esc(r.product_id)}" data-prov-iso="${esc(r.iso3)}" data-prov-code="M6">
            <title>${esc(tip)}</title>
            <line x1="${cx}" y1="${yLo}" x2="${cx}" y2="${yHi}" stroke="${color}" stroke-width="1.4" stroke-dasharray="2,2" opacity="0.65" />
            <polygon points="${cx},${yMid - 5.5} ${cx + 5.5},${yMid} ${cx},${yMid + 5.5} ${cx - 5.5},${yMid}" fill="#FFFFFF" stroke="${color}" stroke-width="1.8" />
          </g>
        `;
      }
      return `
        <g class="chart-clickable" data-prov-product="${esc(r.product_id)}" data-prov-iso="${esc(r.iso3)}" data-prov-code="M6">
          <title>${esc(tip)}</title>
          <line x1="${cx}" y1="${yLo}" x2="${cx}" y2="${yHi}" stroke="${color}" stroke-width="2" opacity="0.45" />
          <circle cx="${cx}" cy="${yMid}" r="4.6" fill="${color}" stroke="#FFFFFF" stroke-width="1.2" />
        </g>
      `;
    })
    .join("");

  return `
    <svg class="chart-svg" viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Cohort Acceleration Scatter">
      ${xAxis}
      ${grid}
      <text x="16" y="${pad.top + plotH / 2}" transform="rotate(-90 16 ${pad.top + plotH / 2})" text-anchor="middle" font-family="Inter, sans-serif" font-size="11.5" font-weight="600" fill="#4B5563">Total Lag M1 → M6 (Months)</text>
      <text x="${pad.left + plotW / 2}" y="${height - 2}" text-anchor="middle" font-family="Inter, sans-serif" font-size="11.5" font-weight="600" fill="#4B5563">First Approval Year (M1 Cohort)</text>
      ${trendLines}
      ${pointsHtml}
    </svg>
  `;
}

/**
 * 3. Annual Unit Price Collapse Line Chart (Strict Original Currency)
 */
export function renderPriceTrajectorySvg(rows, { productName = "", modality = "medicine" } = {}) {
  if (!rows.length) {
    return `<div class="notice-bar">No published annual price series available for this selection (donated or unpriced).</div>`;
  }

  // Group by (currency, unit) so USD and EUR are NEVER plotted on a single misleading axis
  const groups = new Map();
  for (const r of rows) {
    const val = modality === "vaccine" ? r.price_low : r.median_price;
    if (val === null || val === undefined) continue;
    const key = `${r.currency || "USD"} / ${r.unit || "unit"}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push({ year: Number(r.year), low: Number(r.price_low ?? val), high: Number(r.price_high ?? val), mid: Number(val), tx: r.transactions });
  }
  const [seriesKey, rawPts] = [...groups.entries()][0] || ["", []];
  if (!rawPts.length) return `<div class="notice-bar">No numeric annual price observations.</div>`;

  // Deduplicate by year (taking min low / max high / median mid)
  const byYr = new Map();
  for (const p of rawPts) {
    if (!byYr.has(p.year)) byYr.set(p.year, []);
    byYr.get(p.year).push(p);
  }
  const pts = [...byYr.entries()]
    .sort(([a], [b]) => a - b)
    .map(([year, list]) => ({
      year,
      low: Math.min(...list.map((d) => d.low)),
      high: Math.max(...list.map((d) => d.high)),
      mid: list.reduce((acc, d) => acc + d.mid, 0) / list.length,
    }));

  const width = 760;
  const height = 270;
  const pad = { top: 26, right: 32, bottom: 40, left: 68 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const minYr = pts[0].year;
  const maxYr = pts.length === 1 ? minYr + 1 : pts[pts.length - 1].year;
  const maxP = Math.max(...pts.map((p) => p.high)) * 1.12 || 1;
  const x = (yr) => pad.left + ((yr - minYr) / Math.max(1, maxYr - minYr)) * plotW;
  const y = (v) => pad.top + plotH - (v / maxP) * plotH;

  const color = modality === "vaccine" ? "#0F766E" : modality === "diagnostic" ? "#4F46E5" : "#B45309";
  const areaFill = modality === "vaccine" ? "rgba(15,118,110,0.12)" : modality === "diagnostic" ? "rgba(79,70,229,0.12)" : "rgba(180,83,9,0.12)";

  const lineD = pts.map((p, i) => `${i === 0 ? "M" : "L"} ${x(p.year).toFixed(1)} ${y(p.mid).toFixed(1)}`).join(" ");
  const areaD = `${lineD} L ${x(pts[pts.length - 1].year).toFixed(1)} ${y(0).toFixed(1)} L ${x(pts[0].year).toFixed(1)} ${y(0).toFixed(1)} Z`;

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((f) => maxP * f);
  const grid = yTicks
    .map(
      (v) => `
      <line x1="${pad.left}" y1="${y(v)}" x2="${width - pad.right}" y2="${y(v)}" stroke="#E5E2D9" stroke-dasharray="${v === 0 ? "none" : "3,3"}" />
      <text x="${pad.left - 8}" y="${y(v) + 4}" text-anchor="end" font-family="JetBrains Mono, monospace" font-size="10.5" fill="#6B7280">${v.toFixed(v < 1 ? 3 : 2)}</text>`
    )
    .join("");

  const xLabels = pts
    .filter((_, i) => pts.length <= 10 || i % 2 === 0 || i === pts.length - 1)
    .map(
      (p) => `<text x="${x(p.year)}" y="${height - 14}" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="10.5" fill="#6B7280">${p.year}</text>`
    )
    .join("");

  const dots = pts
    .map(
      (p) => `
      <g>
        <title>${esc(productName)} (${p.year}): ${p.mid.toFixed(p.mid < 1 ? 4 : 2)} ${esc(seriesKey)}${p.high > p.low ? ` (range ${p.low.toFixed(2)}..${p.high.toFixed(2)})` : ""}</title>
        ${p.high > p.low ? `<line x1="${x(p.year)}" y1="${y(p.low)}" x2="${x(p.year)}" y2="${y(p.high)}" stroke="${color}" stroke-width="2" opacity="0.4" />` : ""}
        <circle cx="${x(p.year)}" cy="${y(p.mid)}" r="4.5" fill="${color}" stroke="#FFFFFF" stroke-width="1.5" />
      </g>`
    )
    .join("");

  return `
    <svg class="chart-svg" viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Annual price trajectory">
      ${grid}
      ${xLabels}
      <text x="${pad.left}" y="15" font-family="JetBrains Mono, monospace" font-size="11" font-weight="600" fill="${color}">Nominal ${esc(seriesKey)} (original published currency)</text>
      <path d="${areaD}" fill="${areaFill}" />
      <path d="${lineD}" fill="none" stroke="${color}" stroke-width="2.5" />
      ${dots}
    </svg>
  `;
}

/**
 * 4. Price vs. Access Lag Scatter Plot (Colored by Gavi Transition Phase)
 */
export function renderPriceVsLagSvg(pairs, { metric = "first_price" } = {}) {
  const pts = pairs.filter((r) => {
    const val = metric === "cost_person" ? r.cost_per_person_first_usd : r.first_delivery_price_low;
    return r.headline_lag_status === "computed" && val !== null && val !== undefined && Number(val) > 0;
  });
  if (!pts.length) {
    return `<div class="notice-bar">No priced pairs with computed headline lags match this filter.</div>`;
  }

  const width = 760;
  const height = 310;
  const pad = { top: 24, right: 26, bottom: 44, left: 68 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const maxLag = Math.ceil(Math.max(40, ...pts.map((r) => Number(r.headline_lag_high_months ?? r.headline_lag_low_months ?? 0))) / 20) * 20;
  const vals = pts.map((r) => Number(metric === "cost_person" ? r.cost_per_person_first_usd : r.first_delivery_price_low));
  const maxY = Math.max(...vals) * 1.12 || 1;

  const x = (v) => pad.left + (Math.max(0, v) / maxLag) * plotW;
  const y = (v) => pad.top + plotH - (v / maxY) * plotH;

  const phaseColor = {
    initial_self_financing: "#0F766E",
    preparatory_transition: "#4338CA",
    accelerated_transition: "#B45309",
    not_eligible: "#6B7280",
  };

  const yGrid = [0, 0.25, 0.5, 0.75, 1]
    .map((f) => {
      const v = maxY * f;
      return `
        <line x1="${pad.left}" y1="${y(v)}" x2="${width - pad.right}" y2="${y(v)}" stroke="#E5E2D9" stroke-dasharray="${f === 0 ? "none" : "3,3"}" />
        <text x="${pad.left - 8}" y="${y(v) + 4}" text-anchor="end" font-family="JetBrains Mono, monospace" font-size="10.5" fill="#6B7280">${v.toFixed(v < 1 ? 2 : v >= 50 ? 0 : 1)}</text>`;
    })
    .join("");

  const xStep = maxLag <= 100 ? 20 : 40;
  const xGrid = [];
  for (let t = 0; t <= maxLag; t += xStep) {
    xGrid.push(`
      <line x1="${x(t)}" y1="${pad.top}" x2="${x(t)}" y2="${pad.top + plotH}" stroke="#F1EFE8" />
      <text x="${x(t)}" y="${height - 16}" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="10.5" fill="#6B7280">${t} mo</text>`);
  }

  const dots = pts
    .map((r) => {
      const val = Number(metric === "cost_person" ? r.cost_per_person_first_usd : r.first_delivery_price_low);
      const xLo = x(Number(r.headline_lag_low_months));
      const xHi = x(Number(r.headline_lag_high_months));
      const cx = (xLo + xHi) / 2;
      const cy = y(val);
      const col = phaseColor[r.gavi_transition_phase] || "#374151";
      const cur = metric === "cost_person" ? "USD" : (r.first_delivery_currency || "USD");
      const tip = `${r.display_name} · ${r.country_name} (${r.gavi_transition_phase}) · Lag ${fmtLag(r.headline_lag_bound, r.headline_lag_low_months, r.headline_lag_high_months)} · ${cur} ${val.toFixed(val < 1 ? 3 : 2)}`;
      if (r.headline_lag_bound) {
        return `
          <g class="chart-clickable" data-prov-product="${esc(r.product_id)}" data-prov-iso="${esc(r.iso3)}" data-prov-code="M6">
            <title>${esc(tip)}</title>
            <line x1="${xLo}" y1="${cy}" x2="${xHi}" y2="${cy}" stroke="${col}" stroke-width="1.4" stroke-dasharray="2,2" opacity="0.65" />
            <polygon points="${cx},${cy - 5.5} ${cx + 5.5},${cy} ${cx},${cy + 5.5} ${cx - 5.5},${cy}" fill="#FFFFFF" stroke="${col}" stroke-width="1.8" />
          </g>`;
      }
      return `
        <g class="chart-clickable" data-prov-product="${esc(r.product_id)}" data-prov-iso="${esc(r.iso3)}" data-prov-code="M6">
          <title>${esc(tip)}</title>
          <line x1="${xLo}" y1="${cy}" x2="${xHi}" y2="${cy}" stroke="${col}" stroke-width="2" opacity="0.45" />
          <circle cx="${cx}" cy="${cy}" r="5" fill="${col}" stroke="#FFFFFF" stroke-width="1.2" />
        </g>`;
    })
    .join("");

  return `
    <svg class="chart-svg" viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Price versus access lag scatter">
      ${xGrid.join("")}
      ${yGrid}
      <text x="${pad.left + plotW / 2}" y="${height - 2}" text-anchor="middle" font-family="Inter, sans-serif" font-size="11" font-weight="600" fill="#4B5563">Headline Access Lag (Months; diamond = bounded)</text>
      <text x="16" y="${pad.top + plotH / 2}" transform="rotate(-90 16 ${pad.top + plotH / 2})" text-anchor="middle" font-family="Inter, sans-serif" font-size="11" font-weight="600" fill="#4B5563">${metric === "cost_person" ? "Cost per Person at First Delivery (USD)" : "First Delivery Unit Price (Original Currency)"}</text>
      ${dots}
    </svg>
  `;
}

/**
 * 5. Canonical Product 13-Country Swimlane Timeline (M1 -> M6)
 */
export function renderProductSwimlaneSvg(productId, store) {
  const m1 = store.milestoneByKey.get(`${productId}||M1`);
  const m2 = store.milestoneByKey.get(`${productId}||M2`);
  const countries = [...store.t.countries].sort((a, b) => a.name.localeCompare(b.name));

  const parseYearFrac = (d) => {
    if (!d) return null;
    const parts = String(d).split("-").map(Number);
    const yr = parts[0];
    if (!yr || Number.isNaN(yr)) return null;
    const mo = parts[1] ? parts[1] - 0.5 : 6;
    const day = parts[2] ? parts[2] / 30.4375 : 0;
    return yr + (mo - 0.5 + day) / 12;
  };

  const allDates = [];
  if (m1?.date) allDates.push(parseYearFrac(m1.date));
  if (m2?.date) allDates.push(parseYearFrac(m2.date));

  const lanes = countries.map((c) => {
    const ms = {};
    for (const code of ["M3", "M4", "M5", "M6"]) {
      const row = store.milestoneByKey.get(`${productId}|${c.iso3}|${code}`);
      if (row && row.status === "found" && row.date) {
        const yf = parseYearFrac(row.date);
        if (yf !== null) {
          ms[code] = { ...row, yf };
          allDates.push(yf);
        }
      }
    }
    return { country: c, ms };
  });

  const valid = allDates.filter((v) => v !== null);
  const minY = Math.floor(Math.min(...valid, 2006));
  const maxY = Math.ceil(Math.max(...valid, 2026) + 0.4);

  const width = 880;
  const rowH = 30;
  const padTop = 46;
  const padBottom = 32;
  const leftW = 132;
  const rightPad = 24;
  const plotW = width - leftW - rightPad;
  const height = padTop + lanes.length * rowH + padBottom;
  const x = (yf) => leftW + ((yf - minY) / Math.max(1, maxY - minY)) * plotW;

  const yearStep = maxY - minY > 12 ? 2 : 1;
  const yearLines = [];
  for (let yr = minY; yr <= maxY; yr += yearStep) {
    yearLines.push(`
      <line x1="${x(yr)}" y1="${padTop - 8}" x2="${x(yr)}" y2="${height - padBottom}" stroke="#ECE9E0" />
      <text x="${x(yr)}" y="${height - 10}" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="10" fill="#6B7280">${yr}</text>
    `);
  }

  const refList = [
    { row: m1, label: "M1", col: "#111827" },
    { row: m2, label: "M2 (PQ)", col: "#4338CA" },
  ]
    .filter((r) => r.row?.date && parseYearFrac(r.row.date) !== null)
    .map((r) => ({ ...r, rx: x(parseYearFrac(r.row.date)) }));

  const closeRefs = refList.length === 2 && Math.abs(refList[0].rx - refList[1].rx) < 95;
  const refLines = refList
    .map((r, idx) => {
      const labelY = closeRefs ? (idx === 0 ? padTop - 28 : padTop - 13) : padTop - 16;
      const anchor = closeRefs
        ? r.rx === Math.min(refList[0].rx, refList[1].rx)
          ? "end"
          : "start"
        : "middle";
      const dx = closeRefs ? (anchor === "end" ? -4 : 4) : 0;
      return `
        <g class="chart-clickable" data-prov-product="${esc(productId)}" data-prov-iso="" data-prov-code="${esc(r.row.milestone_code)}">
          <title>${esc(r.label)}: ${esc(r.row.date)} (${esc(r.row.date_precision)}) · select to read the source</title>
          <line x1="${r.rx}" y1="${padTop - 10}" x2="${r.rx}" y2="${height - padBottom}" stroke="${r.col}" stroke-width="1.6" stroke-dasharray="4,3" />
          <text x="${r.rx + dx}" y="${labelY}" text-anchor="${anchor}" font-family="JetBrains Mono, monospace" font-size="10.5" font-weight="700" fill="${r.col}">${esc(r.label)} ${esc(r.row.date.slice(0, 4))}</text>
        </g>
      `;
    })
    .join("");

  const markerColors = { M3: "#4338CA", M4: "#D97706", M5: "#0284C7", M6: "#0F766E" };
  const lanesHtml = lanes
    .map((lane, idx) => {
      const cy = padTop + idx * rowH + rowH / 2;
      const foundPts = Object.entries(lane.ms).sort(([, a], [, b]) => a.yf - b.yf);
      const span =
        foundPts.length >= 2
          ? `<line x1="${x(foundPts[0][1].yf)}" y1="${cy}" x2="${x(foundPts[foundPts.length - 1][1].yf)}" y2="${cy}" stroke="#9CA3AF" stroke-width="2" />`
          : "";
      const markers = foundPts
        .map(([code, m]) => {
          const hasCav = (store.caveatsByKey.get(`${productId}|${lane.country.iso3}|${code}`) || []).length > 0;
          return `
            <g class="chart-clickable" data-prov-product="${esc(productId)}" data-prov-iso="${esc(lane.country.iso3)}" data-prov-code="${code}">
              <title>${esc(lane.country.name)} ${code}: ${esc(m.date)} (${esc(m.date_precision)})${hasCav ? " · carries a caveat" : ""} · select to read the source</title>
              <circle cx="${x(m.yf)}" cy="${cy}" r="${code === "M6" ? 6 : 4.8}" fill="${markerColors[code]}" stroke="${hasCav ? "#F59E0B" : "#FFFFFF"}" stroke-width="${hasCav ? 2 : 1.3}" />
            </g>
          `;
        })
        .join("");

      return `
        <g>
          <rect x="0" y="${padTop + idx * rowH}" width="${width}" height="${rowH}" fill="${idx % 2 === 0 ? "#FFFFFF" : "#FAF9F6"}" />
          <text x="${leftW - 10}" y="${cy + 4}" text-anchor="end" font-family="Inter, sans-serif" font-size="11.5" font-weight="500" fill="#1F2937">${esc(lane.country.name)} (${esc(lane.country.iso3)})</text>
          ${span}
          ${markers}
        </g>
      `;
    })
    .join("");

  return `
    <svg class="chart-svg" viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Multi-country M1 to M6 swimlane timeline">
      ${lanesHtml}
      ${yearLines.join("")}
      ${refLines}
    </svg>
  `;
}
