// Where readings come from. Right now: fake data.
//
// TODO(backend): replace MockSource with a source that reads from server/app.py, e.g.
//   history:   fetch(`/api/readings?device=${device}&limit=${n}`).then(r => r.json())
//   subscribe: poll that endpoint every few seconds, call onReading for new rows
// Readings use the same shape the ESP32 POSTs:
//   { time, device, soil_pct, temp_c, humidity }

import { MOCK_INTERVAL_MS } from "./config.js";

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
    async history(device, n) {
      const now = Date.now();
      return Array.from({ length: n }, (_, i) => step(device, now - (n - 1 - i) * MOCK_INTERVAL_MS));
    },
    subscribe(device, onReading) {
      const id = setInterval(() => onReading(step(device, Date.now())), MOCK_INTERVAL_MS);
      return () => clearInterval(id);
    },
  };
})();

export const source = MockSource;
