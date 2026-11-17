// Collapsible table of the latest readings.

import { state } from "../state.js";
import { $, fmt, fmtTime } from "../utils.js";

const isOpen = () => $("tableWrap").classList.contains("show");

export function initTable() {
  $("toggleTable").onclick = () => {
    const show = $("tableWrap").classList.toggle("show");
    $("toggleTable").textContent = show ? "Hide table" : "Show table";
    renderTable();
  };
}

export function renderTable() {
  if (!isOpen()) return;
  $("tableBody").innerHTML = state.readings.slice(-30).reverse().map((r) => `
    <tr><td>${fmtTime(r.time)}</td><td>${fmt(r.soil_pct, 0)} %</td>
    <td>${fmt(r.temp_c, 1)} °C</td><td>${fmt(r.humidity, 1)} %</td></tr>`).join("");
}
