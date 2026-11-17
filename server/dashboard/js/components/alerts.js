// Red banner, the bell's red dot, and the "Recent alerts" log.

import { METRICS } from "../config.js";
import { state } from "../state.js";
import { evaluate } from "../thresholds.js";
import { $, fmt, fmtTime } from "../utils.js";

const log = [];                  // { time, device, message }, newest first
const activeAlerts = new Set();  // metrics currently out of range

// Call when the device or thresholds change, so alerts get logged fresh.
export function resetActiveAlerts() {
  activeAlerts.clear();
}

export function renderAlerts() {
  const r = state.readings.at(-1);
  if (!r) return;

  const messages = [];
  for (const m of METRICS) {
    const s = evaluate(m.key, r[m.key], state.thresholds);
    if (!s.message) { activeAlerts.delete(m.key); continue; }
    messages.push(s.message);
    // Only log when a metric first goes out of range, not on every reading.
    if (!activeAlerts.has(m.key)) {
      activeAlerts.add(m.key);
      log.unshift({ time: r.time, device: r.device,
        message: `${s.message} (${m.label.toLowerCase()} ${fmt(r[m.key], m.decimals)} ${m.unit})` });
      log.length = Math.min(log.length, 20);
    }
  }

  const alerting = messages.length > 0;
  $("banner").classList.toggle("show", alerting);
  $("bannerText").textContent = `${state.device}: ${messages.join(" · ")}`;
  $("bellBadge").hidden = !alerting;

  $("alertLog").innerHTML = log.length
    ? log.map((a) => `<li><time>${fmtTime(a.time)}</time><span>${a.device}: ${a.message}</span></li>`).join("")
    : `<li class="empty">No alerts yet.</li>`;
}
