// Alert thresholds: loading/saving, and deciding whether a reading is healthy.
// Saved per device in localStorage for now.
// TODO(backend): save to the server, and have the ESP32 fetch them.

import { DEFAULT_THRESHOLDS } from "./config.js";

export function loadThresholds(device) {
  try {
    return { ...DEFAULT_THRESHOLDS, ...JSON.parse(localStorage.getItem(`eve-thresholds-${device}`) || "{}") };
  } catch { return { ...DEFAULT_THRESHOLDS }; }
}

export function saveThresholds(device, t) {
  localStorage.setItem(`eve-thresholds-${device}`, JSON.stringify(t));
}

// Returns { level: "ok"|"warn"|"crit"|"none", text, message } for one metric.
// The messages match what the device shows on its OLED.
export function evaluate(key, value, t) {
  if (value == null || Number.isNaN(value)) return { level: "none", text: "No data" };
  if (key === "soil_pct" && value < t.minSoil) return { level: "crit", text: "Low", message: "Water me!" };
  if (key === "humidity" && value < t.minHum)  return { level: "warn", text: "Low", message: "Too dry: mist me" };
  if (key === "temp_c"   && value < t.minTemp) return { level: "warn", text: "Low", message: "Too cold" };
  if (key === "temp_c"   && value > t.maxTemp) return { level: "crit", text: "High", message: "Too hot" };
  return { level: "ok", text: "Healthy" };
}

export function healthyRange(key, t) {
  if (key === "soil_pct") return [t.minSoil, 100];
  if (key === "humidity") return [t.minHum, 100];
  return [t.minTemp, t.maxTemp];
}

export function rangeText(key, t) {
  if (key === "soil_pct") return `Healthy at ${t.minSoil}% or more`;
  if (key === "humidity") return `Healthy at ${t.minHum}% or more`;
  return `Healthy from ${t.minTemp} to ${t.maxTemp} °C`;
}
