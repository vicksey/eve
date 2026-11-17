// Entry point: wires the components together and starts the data feed.

import { HISTORY_POINTS } from "./config.js";
import { source } from "./source.js";
import { state } from "./state.js";
import { loadThresholds } from "./thresholds.js";
import { $, fmtTime } from "./utils.js";

import { buildTiles, renderTiles } from "./components/tiles.js";
import { buildCharts, renderCharts } from "./components/charts.js";
import { initTable, renderTable } from "./components/table.js";
import { renderAlerts, resetActiveAlerts } from "./components/alerts.js";
import { initSettings } from "./components/settings.js";

// Redraw everything from `state`.
function renderAll() {
  renderTiles();
  renderCharts();
  renderTable();
  renderAlerts();
  const last = state.readings.at(-1);
  $("lastUpdate").textContent = last ? `Updated ${fmtTime(last.time)}` : "Waiting for data...";
}

let unsubscribe = null;

async function selectDevice(device) {
  unsubscribe?.();
  state.device = device;
  state.thresholds = loadThresholds(device);
  resetActiveAlerts();
  state.readings = await source.history(device, HISTORY_POINTS);
  renderAll();
  unsubscribe = source.subscribe(device, (r) => {
    state.readings.push(r);
    if (state.readings.length > HISTORY_POINTS) state.readings.shift();
    renderAll();
  });
}

// ---- Start ----
buildTiles();
buildCharts();
initTable();
initSettings({
  onSave(t) {
    state.thresholds = t;
    resetActiveAlerts();
    renderAll();
  },
});

$("deviceSelect").onchange = (e) => selectDevice(e.target.value);
window.addEventListener("resize", renderCharts);

selectDevice(state.device);
