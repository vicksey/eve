// The dashboard's shared data. Components read from this; main.js updates it.

import { loadThresholds } from "./thresholds.js";

export const state = {
  device: "eve-1",
  thresholds: loadThresholds("eve-1"),
  readings: [],   // oldest first, newest last
};
