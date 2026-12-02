// Entry point: wires the components together and starts the data feed.

import { DEVICE_REFRESH_MS, HISTORY_POINTS } from "./config.js";
import { source } from "./source.js";
import { state } from "./state.js";
import { loadThresholds } from "./thresholds.js";

import { initHeader, renderDevicePicker, renderStatus } from "./components/header.js";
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
  renderStatus();
}

// ---- Data feed ----

let unsubscribe = null;
let selectCount = 0;  // so a slow response for an old device can't overwrite a newer one

function onReadings(rows) {
  state.readings.push(...rows);
  state.readings.splice(0, state.readings.length - HISTORY_POINTS);  // keep the newest N
  renderAll();
}

function onStatus(ok, connection = null) {
  state.online = ok;
  state.connection = connection;
  renderStatus();  // also re-checks "No new data since ..." while nothing arrives
}

async function selectDevice(device) {
  unsubscribe?.();
  unsubscribe = null;
  const mine = ++selectCount;

  state.device = device;
  state.thresholds = loadThresholds(device);
  state.readings = [];
  state.loading = true;
  resetActiveAlerts();
  renderAll();

  let rows = [];
  try {
    rows = await source.history(device, HISTORY_POINTS);
    state.online = true;
  } catch {
    state.online = false;  // keep polling below; it recovers when the server is back
  }
  if (mine !== selectCount) return;

  state.readings = rows;
  state.loading = false;
  renderAll();
  unsubscribe = source.subscribe(device, rows.at(-1)?.time, onReadings, onStatus);
}

async function refreshDevices() {
  try {
    const devices = await source.devices();
    renderDevicePicker(devices);
    return devices;
  } catch {
    renderDevicePicker([]);
    return [];
  }
}

// ---- Start ----

buildTiles();
buildCharts();
initTable();
initHeader({ onSelectDevice: selectDevice });
initSettings({
  onSave(t) {
    state.thresholds = t;
    resetActiveAlerts();
    renderAll();
  },
});
window.addEventListener("resize", renderCharts);

// Show the first plant that has data (or DEFAULT_DEVICE if none yet).
const devices = await refreshDevices();
if (devices.length && !devices.includes(state.device)) state.device = devices[0];
renderDevicePicker(devices);
selectDevice(state.device);
setInterval(refreshDevices, DEVICE_REFRESH_MS);  // pick up plants that come online later
