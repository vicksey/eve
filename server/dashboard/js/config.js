// Settings you might want to tweak.

// Same defaults as the firmware (src/main.cpp).
export const DEFAULT_THRESHOLDS = {
  minSoil: 30, minTemp: 15, maxTemp: 32, minHum: 40,
  notifyDevice: true, notifyEmail: false, email: "",
};

// One entry per sensor value. `key` matches the JSON the ESP32 sends.
export const METRICS = [
  { key: "soil_pct", label: "Soil moisture", icon: "🌱", unit: "%",  decimals: 0 },
  { key: "temp_c",   label: "Temperature",   icon: "🌡", unit: "°C", decimals: 1 },
  { key: "humidity", label: "Humidity",      icon: "💧", unit: "%",  decimals: 1 },
];

export const HISTORY_POINTS = 90;     // how many readings the charts keep
export const MOCK_INTERVAL_MS = 2000; // how often the fake source makes a new reading
