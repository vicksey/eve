// Where readings come from.
//   ApiSource:  real readings from server/app.py (default)
//   MockSource: fake data, for working on the look without a board (open the page with ?demo)
//
// Both have the same shape:
//   devices()                     -> Promise<["eve-1", ...]>
//   history(device, n)            -> Promise<[reading, ...]>  oldest first
//   subscribe(device, lastTime, onReadings, onStatus) -> stop()
//       onReadings([reading, ...]) is called with new readings
//       onStatus(true/false) says whether the server answered
// A reading: { time, device, soil_pct, temp_c, humidity }  (any value can be null)

import { HISTORY_POINTS, MOCK_INTERVAL_MS, POLL_MS } from "./config.js";

export const isDemo = new URLSearchParams(location.search).has("demo");

// ---------------------------------------------------------------------
// Real data from the server
// ---------------------------------------------------------------------

async function getJSON(url) {
  const res = await fetch(url);
  if (res.status === 401) location.href = "/login";  // session expired or server restarted
  if (!res.ok) throw new Error(`${url} -> ${res.status}`);
  return res.json();
}

const readingsUrl = (device, limit, since) =>
  `/api/readings?device=${encodeURIComponent(device)}&limit=${limit}` +
  (since ? `&since=${encodeURIComponent(since)}` : "");

const ApiSource = {
  devices: () => getJSON("/api/devices"),

  history: (device, n) => getJSON(readingsUrl(device, n)),

  // Polls for readings newer than lastTime. Waits for each request to finish before the next.
  subscribe(device, lastTime, onReadings, onStatus = () => {}) {
    let stopped = false;
    let timer;
    async function poll() {
      try {
        const [rows, connection] = await Promise.all([
          getJSON(readingsUrl(device, HISTORY_POINTS, lastTime)), getJSON("/api/status"),
        ]);
        if (stopped) return;
        if (rows.length) {
          lastTime = rows.at(-1).time;
          onReadings(rows);
        }
        onStatus(true, connection);
      } catch {
        if (!stopped) onStatus(false);
      }
      if (!stopped) timer = setTimeout(poll, POLL_MS);
    }
    timer = setTimeout(poll, POLL_MS);
    return () => { stopped = true; clearTimeout(timer); };
  },
};

// ---------------------------------------------------------------------
// Fake data (?demo)
// ---------------------------------------------------------------------

const MockSource = (() => {
  const state = {};  // per-device random walk

  function step(device, t) {
    const s = state[device] ??= device === "eve-2"
      ? { soil: 26, temp: 24, hum: 38 }   // eve-2 starts a bit thirsty, to show alerts
      : { soil: 55, temp: 22, hum: 50 };
    const walk = (v, amt, lo, hi) => Math.min(hi, Math.max(lo, v + (Math.random() - 0.5) * amt));
    s.soil = walk(s.soil - 0.05, 1.2, 5, 95);   // slowly dries out
    s.temp = walk(s.temp, 0.4, 10, 36);
    s.hum  = walk(s.hum, 1.2, 20, 85);
    return {
      time: new Date(t).toISOString(), device,
      soil_pct: Math.round(s.soil), temp_c: +s.temp.toFixed(1), humidity: +s.hum.toFixed(1),
    };
  }

  return {
    async devices() { return ["eve-1", "eve-2"]; },
    async history(device, n) {
      const now = Date.now();
      return Array.from({ length: n }, (_, i) => step(device, now - (n - 1 - i) * MOCK_INTERVAL_MS));
    },
    subscribe(device, lastTime, onReadings, onStatus = () => {}) {
      const id = setInterval(() => { onReadings([step(device, Date.now())]); onStatus(true); }, MOCK_INTERVAL_MS);
      return () => clearInterval(id);
    },
  };
})();

export const source = isDemo ? MockSource : ApiSource;
