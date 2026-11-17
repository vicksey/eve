// The three "current reading" tiles at the top.

import { METRICS } from "../config.js";
import { state } from "../state.js";
import { evaluate, rangeText } from "../thresholds.js";
import { $, fmt } from "../utils.js";

const CHIP_ICON = { ok: "✓", warn: "!", crit: "!", none: "–" };

export function buildTiles() {
  $("tiles").innerHTML = METRICS.map((m) => `
    <article class="card tile" id="tile-${m.key}">
      <div class="top">
        <span class="label"><span aria-hidden="true">${m.icon}</span>${m.label}</span>
        <span class="chip ok" data-chip></span>
      </div>
      <div class="value"><span data-value>–</span><span class="unit">${m.unit}</span></div>
      <div class="range" data-range></div>
    </article>`).join("");
}

export function renderTiles() {
  const r = state.readings.at(-1);
  for (const m of METRICS) {
    const el = $(`tile-${m.key}`);
    const v = r?.[m.key];
    const status = evaluate(m.key, v, state.thresholds);
    el.querySelector("[data-value]").textContent = fmt(v, m.decimals);
    const chip = el.querySelector("[data-chip]");
    chip.className = `chip ${status.level}`;
    chip.textContent = `${CHIP_ICON[status.level]} ${status.text}`;
    el.querySelector("[data-range]").textContent = rangeText(m.key, state.thresholds);
  }
}
