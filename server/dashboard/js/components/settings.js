// Alert settings drawer, opened by the bell button.

import { DEFAULT_THRESHOLDS } from "../config.js";
import { state } from "../state.js";
import { saveThresholds } from "../thresholds.js";
import { $, isNarrow } from "../utils.js";
import { toast } from "./toast.js";

const FIELDS = ["minSoil", "minTemp", "maxTemp", "minHum"];

function fillForm(t) {
  for (const f of FIELDS) $(f).value = t[f];
  $("notifyDevice").checked = t.notifyDevice;
  $("notifyEmail").checked = t.notifyEmail;
  $("email").value = t.email;
  $("email").disabled = !t.notifyEmail;
  $("settingsError").textContent = "";
}

function open() {
  fillForm(state.thresholds);
  $("settingsDevice").textContent = state.device;
  $("settings").classList.add("show");
  $("settings").setAttribute("aria-hidden", "false");
  $("scrim").classList.add("show");
  // On phones, focusing an input pops up the keyboard right away, so skip it.
  if (!isNarrow()) $("minSoil").focus();
}

function close() {
  $("settings").classList.remove("show");
  $("settings").setAttribute("aria-hidden", "true");
  $("scrim").classList.remove("show");
}

// Returns { t } on success, or { error } with a message to show.
function readForm() {
  const t = {};
  for (const f of FIELDS) {
    const v = parseFloat($(f).value);
    if (Number.isNaN(v)) return { error: "Fill in every threshold." };
    t[f] = v;
  }
  if (t.minSoil < 0 || t.minSoil > 100 || t.minHum < 0 || t.minHum > 100)
    return { error: "Soil moisture and humidity must be between 0 and 100%." };
  if (t.minTemp >= t.maxTemp)
    return { error: "The low temperature limit must be below the high limit." };
  t.notifyDevice = $("notifyDevice").checked;
  t.notifyEmail = $("notifyEmail").checked;
  t.email = $("email").value.trim();
  if (t.notifyEmail && !/^\S+@\S+\.\S+$/.test(t.email))
    return { error: "Enter an email address, or turn off email alerts." };
  return { t };
}

// onSave(newThresholds) is called after the user saves valid settings.
export function initSettings({ onSave }) {
  $("openSettings").onclick = open;
  $("closeSettings").onclick = close;
  $("scrim").onclick = close;
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
  $("notifyEmail").onchange = (e) => { $("email").disabled = !e.target.checked; };

  $("saveSettings").onclick = () => {
    const { t, error } = readForm();
    if (error) { $("settingsError").textContent = error; return; }
    saveThresholds(state.device, t);
    onSave(t);
    close();
    toast("Saved in this browser only. Not sent to the device yet.");
  };

  $("resetSettings").onclick = () => fillForm(DEFAULT_THRESHOLDS);
  $("settingsForm").onsubmit = (e) => { e.preventDefault(); $("saveSettings").click(); };
}
