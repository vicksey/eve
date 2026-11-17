// Small message that pops up at the bottom for a few seconds.

import { $ } from "../utils.js";

let timer;

export function toast(msg) {
  $("toast").textContent = msg;
  $("toast").classList.add("show");
  clearTimeout(timer);
  timer = setTimeout(() => $("toast").classList.remove("show"), 2800);
}
