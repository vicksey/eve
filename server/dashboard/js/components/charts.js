// One small line chart per metric. Plain SVG, with a hover/touch tooltip.

import { GAP_MS, HISTORY_POINTS, METRICS } from "../config.js";
import { state } from "../state.js";
import { healthyRange } from "../thresholds.js";
import { $, fmt, fmtTime, fmtWhen, isNarrow } from "../utils.js";

const NS = "http://www.w3.org/2000/svg";
const svgEl = (tag, attrs) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  return e;
};

// Space around the plot for axis labels.
const padding = () => (isNarrow()
  ? { top: 8, right: 8, bottom: 22, left: 30 }
  : { top: 8, right: 16, bottom: 22, left: 36 });

export function buildCharts() {
  $("charts").innerHTML = METRICS.map((m) => `
    <article class="card chart-card">
      <h3>${m.label} (${m.unit})</h3>
      <div class="sub">Last ${HISTORY_POINTS} readings</div>
      <div class="chart" id="chart-${m.key}"><div class="tooltip"></div></div>
    </article>`).join("");

  // Pointer events cover mouse, touch, and pen.
  for (const m of METRICS) {
    const box = $(`chart-${m.key}`);
    box.addEventListener("pointermove", (e) => showHover(m, box, e));
    box.addEventListener("pointerdown", (e) => showHover(m, box, e));
    box.addEventListener("pointerleave", () => hideHover(box));
    box.addEventListener("pointercancel", () => hideHover(box));
  }
}

export function renderCharts() {
  METRICS.forEach(renderChart);
}

function yDomain(m, values) {
  if (m.unit === "%") return [0, 100];
  const [lo, hi] = healthyRange(m.key, state.thresholds);
  const min = Math.min(lo, ...values), max = Math.max(hi, ...values);
  return [Math.floor((min - 2) / 5) * 5, Math.ceil((max + 2) / 5) * 5];
}

function niceTicks(lo, hi) {
  const step = hi - lo > 50 ? 25 : hi - lo > 20 ? 10 : 5;
  const ticks = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) ticks.push(v);
  return ticks;
}

function chartGeometry(box, m) {
  const pad = padding();
  const w = box.clientWidth, h = box.clientHeight;
  const values = state.readings.map((r) => r[m.key]).filter((v) => v != null);
  const [y0, y1] = yDomain(m, values);
  const n = Math.max(state.readings.length - 1, 1);
  return {
    pad, w, h, y0, y1,
    x: (i) => pad.left + (i / n) * (w - pad.left - pad.right),
    y: (v) => pad.top + (1 - (v - y0) / (y1 - y0)) * (h - pad.top - pad.bottom),
  };
}

// Index of each reading that comes more than GAP_MS after the one before it.
function findGaps(readings) {
  const gaps = [];
  for (let i = 1; i < readings.length; i++) {
    if (new Date(readings[i].time) - new Date(readings[i - 1].time) > GAP_MS) gaps.push(i);
  }
  return gaps;
}

function renderChart(m) {
  const { readings, thresholds } = state;
  const box = $(`chart-${m.key}`);
  box.querySelector("svg")?.remove();
  const g = chartGeometry(box, m);
  const { pad } = g;
  const svg = svgEl("svg", { viewBox: `0 0 ${g.w} ${g.h}`, role: "img",
    "aria-label": `${m.label} over the last ${readings.length} readings` });

  // Nothing to draw yet: show a message instead
  if (!readings.some((r) => r[m.key] != null)) {
    const msg = svgEl("text", { x: g.w / 2, y: g.h / 2, "text-anchor": "middle", class: "chart-empty" });
    msg.textContent = readings.length ? "No data from this sensor" : "No readings yet";
    svg.append(msg);
    box.prepend(svg);
    return;
  }

  // Healthy band
  const [lo, hi] = healthyRange(m.key, thresholds);
  const bTop = g.y(Math.min(hi, g.y1)), bBot = g.y(Math.max(lo, g.y0));
  svg.append(svgEl("rect", { x: pad.left, y: bTop, width: g.w - pad.left - pad.right,
    height: Math.max(0, bBot - bTop), fill: "var(--leaf-soft)", opacity: 0.7 }));

  // Gridlines + y labels
  for (const t of niceTicks(g.y0, g.y1)) {
    svg.append(svgEl("line", { x1: pad.left, x2: g.w - pad.right, y1: g.y(t), y2: g.y(t),
      stroke: "var(--line)", "stroke-width": 1 }));
    const label = svgEl("text", { x: pad.left - 6, y: g.y(t) + 4, "text-anchor": "end" });
    label.textContent = t;
    svg.append(label);
  }

  const last = readings.length - 1;
  const gaps = findGaps(readings);  // indexes where data resumes after an outage

  // Outage markers: dashed divider between the last reading before and the first after
  for (const i of gaps) {
    const x = (g.x(i - 1) + g.x(i)) / 2;
    svg.append(svgEl("line", { x1: x, x2: x, y1: pad.top, y2: g.h - pad.bottom,
      stroke: "var(--ink-3)", "stroke-width": 1, "stroke-dasharray": "3 3" }));
  }

  // X labels: first and last, a label at each reconnect (the "time jump"), and the middle
  // if there's room. Labels that would overlap an earlier one are skipped.
  const xLabels = [
    { i: 0, text: fmtTime(readings[0].time), anchor: "start" },
    { i: last, text: fmtTime(readings[last].time), anchor: "end" },
    ...gaps.map((i) => ({ i, text: `↻ ${fmtWhen(readings[i].time)}`, anchor: "middle", cls: "gap-label" })),
    ...(isNarrow() ? [] : [{ i: Math.floor(last / 2), text: fmtTime(readings[Math.floor(last / 2)].time), anchor: "middle" }]),
  ];
  const placed = [];
  for (const l of xLabels) {
    const x = g.x(l.i);
    if (placed.some((px) => Math.abs(px - x) < 80)) continue;
    placed.push(x);
    const label = svgEl("text", { x, y: g.h - 4, "text-anchor": l.anchor, ...(l.cls && { class: l.cls }) });
    label.textContent = l.text;
    svg.append(label);
  }

  // Line: breaks where a value is missing or the device was offline
  let line = "", penDown = false;
  readings.forEach((r, i) => {
    const v = r[m.key];
    if (v == null || gaps.includes(i)) penDown = false;
    if (v == null) return;
    line += `${penDown ? "L" : "M"}${g.x(i).toFixed(1)},${g.y(v).toFixed(1)}`;
    penDown = true;
  });
  svg.append(svgEl("path", { d: line, fill: "none", stroke: "var(--leaf)", "stroke-width": 2,
    "stroke-linejoin": "round", "stroke-linecap": "round" }));

  // Dots: hollow where the line stops before an outage, solid where it picks back up, solid at the end
  const dot = (i, hollow) => {
    const v = readings[i]?.[m.key];
    if (v == null) return;
    svg.append(svgEl("circle", { cx: g.x(i), cy: g.y(v), r: hollow ? 3.5 : 4.5,
      fill: hollow ? "var(--surface)" : "var(--leaf)", stroke: hollow ? "var(--leaf)" : "var(--surface)",
      "stroke-width": 2 }));
  };
  for (const i of gaps) { dot(i - 1, true); dot(i, false); }
  dot(last, false);

  // Hover layer (filled in by showHover)
  const hover = svgEl("g", { "data-hover": "", style: "display:none" });
  hover.append(svgEl("line", { y1: pad.top, y2: g.h - pad.bottom, stroke: "var(--ink-3)", "stroke-width": 1 }));
  hover.append(svgEl("circle", { r: 5, fill: "var(--leaf)", stroke: "var(--surface)", "stroke-width": 2 }));
  svg.append(hover);

  box.prepend(svg);
}

function showHover(m, box, e) {
  const { readings } = state;
  if (!readings.length) return;
  const g = chartGeometry(box, m);
  const px = e.clientX - box.getBoundingClientRect().left;
  const n = readings.length - 1;
  const i = Math.round(((px - g.pad.left) / (g.w - g.pad.left - g.pad.right)) * n);
  const idx = Math.min(n, Math.max(0, i));
  const r = readings[idx];
  const v = r[m.key];
  const x = g.x(idx), y = v == null ? g.h / 2 : g.y(v);

  const hover = box.querySelector("[data-hover]");
  if (!hover) return;
  hover.style.display = "";
  const [ln, dot] = hover.children;
  ln.setAttribute("x1", x); ln.setAttribute("x2", x);
  dot.setAttribute("cx", x); dot.setAttribute("cy", y);
  dot.style.display = v == null ? "none" : "";

  const tip = box.querySelector(".tooltip");
  tip.style.display = "block";
  tip.style.left = `${Math.min(Math.max(x, 50), g.w - 50)}px`;
  tip.style.top = `${y}px`;
  tip.innerHTML = `<b>${v == null ? "No data" : `${fmt(v, m.decimals)} ${m.unit}`}</b><br>${fmtTime(r.time)}`;
}

function hideHover(box) {
  const hover = box.querySelector("[data-hover]");
  if (hover) hover.style.display = "none";
  box.querySelector(".tooltip").style.display = "none";
}
