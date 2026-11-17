// The dashboard's shared data. Components read from this; main.js updates it.

import { DEFAULT_DEVICE } from "./config.js";
import { loadThresholds } from "./thresholds.js";

export const state = {
  device: DEFAULT_DEVICE,
  thresholds: loadThresholds(DEFAULT_DEVICE),
  readings: [],   // oldest first, newest last
  online: true,   // false when the server isn't answering
  loading: true,  // true while the first batch of readings is loading
};
