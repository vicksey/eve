#pragma once

// Historical local-file template only. Both supported PlatformIO environments
// define EVE_NO_LOCAL_SECRETS and ignore include/secrets.h. Use private Serial
// PROVISION to store Wi-Fi/MQTT credentials in Preferences/NVS instead.
// An existing secrets.h is left unchanged and gitignored; never commit it.

#define WIFI_SSID       "YOUR_WIFI_SSID"
#define WIFI_PASSWORD   "YOUR_WIFI_PASSWORD"

// Where the ESP32 POSTs its readings (no trailing slash).
// With server/app.py running on a laptop, use that laptop's IP, e.g.
// "http://192.168.1.50:5000/api/readings". Leave "" to skip uploading.
// With the supplied Node-RED flow, use port 1880 instead of 5000.
#define SERVER_URL      ""

// Device identity is configured in include/eve_config.h.
// An existing local secrets.h DEVICE_ID remains supported for compatibility.
