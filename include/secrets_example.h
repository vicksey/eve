#pragma once

// OPTIONAL legacy local HTTP configuration. NVS Serial PROVISION is preferred.
// Copy to include/secrets.h only to retain the reliability-test setup.
// Ignored by the MQTT build; NVS credentials override these Wi-Fi values.
// secrets.h is in .gitignore so passwords never get committed.

#define WIFI_SSID       "YOUR_WIFI_SSID"
#define WIFI_PASSWORD   "YOUR_WIFI_PASSWORD"

// Where the ESP32 POSTs its readings (no trailing slash).
// With server/app.py running on a laptop, use that laptop's IP, e.g.
// "http://192.168.1.50:5000/api/readings". Leave "" to skip uploading.
// With the supplied Node-RED flow, use port 1880 instead of 5000.
#define SERVER_URL      ""

// Device identity is configured in include/eve_config.h.
// An existing local secrets.h DEVICE_ID remains supported for compatibility.
