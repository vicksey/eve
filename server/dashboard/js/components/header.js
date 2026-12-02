// Header pieces that change: the plant picker, the live/stale/offline status, the DEMO tag.
// Also the "No new data" notice above the charts (it shares the status logic).

import { STALE_MS } from "../config.js";
import { isDemo } from "../source.js";
import { state } from "../state.js";
import { $, fmtAgo, fmtWhen } from "../utils.js";

export function initHeader({ onSelectDevice }) {
  $("demoTag").hidden = !isDemo;
  $("deviceSelect").onchange = (e) => onSelectDevice(e.target.value);
}

// Fills the plant picker. Always includes the plant being shown, even if it has no data yet.
export function renderDevicePicker(devices) {
  const list = devices.includes(state.device) ? devices : [state.device, ...devices];
  const sel = $("deviceSelect");
  if (sel.dataset.list !== list.join()) {
    sel.replaceChildren(...list.map((d) => new Option(d, d)));
    sel.dataset.list = list.join();
  }
  sel.value = state.device;
}

// Small status in the header, plus a bigger notice above the charts when something's wrong.
export function renderStatus() {
  const last = state.readings.at(-1);
  let text, mode = "", notice = null;  // notice = { title, sub } when there's a problem

  if (state.loading) {
    text = "Loading...";
  } else if (!state.online) {
    text = "Can't reach server"; mode = "offline";
    notice = { title: "Can't reach the server",
      sub: "Is server/app.py still running? The dashboard will reconnect on its own." };
  } else if (!isDemo && state.connection?.transport === "mqtt" && !state.connection.mqtt_connected) {
    text = "Cloud broker disconnected"; mode = "offline";
    notice = { title: "Backend lost its cloud connection",
      sub: "The board retains unacknowledged readings. Check the server terminal; it reconnects automatically." };
  } else if (!isDemo && state.connection?.devices?.[state.device]?.online === false) {
    text = "Device offline (Last Will)"; mode = "stale";
    notice = { title: `${state.device} disconnected from the cloud`,
      sub: "The broker reported the device offline. Check USB power and Wi-Fi; local alerts work while powered." };
  } else if (!last) {
    text = "Waiting for data..."; mode = "stale";
    notice = { title: `No readings from ${state.device} yet`,
      sub: "Check board power and Wi-Fi (STATUS), then the receiver and server/app.py. For Node-RED, confirm the flow is deployed; for MQTT, check the broker connection." };
  } else if (!isDemo && Date.now() - new Date(last.time) > STALE_MS) {
    text = `No new data since ${fmtWhen(last.time)}`; mode = "stale";
    notice = { title: `No new data from ${state.device} for ${fmtAgo(last.time)}`,
      sub: `Last reading at ${fmtWhen(last.time)}. Check the board is powered and on Wi-Fi.` };
  } else {
    text = `Updated ${fmtWhen(last.time)}`;
  }

  $("live").className = `live ${mode}`;
  $("lastUpdate").textContent = text;

  const box = $("statusNotice");
  box.hidden = !notice;
  if (notice) {
    box.className = `notice ${mode}`;
    box.querySelector("[data-title]").textContent = notice.title;
    box.querySelector("[data-sub]").textContent = notice.sub;
  }
}
