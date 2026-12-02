#pragma once
// EVE settings that are NOT secret, so they can live in Git.
// Passwords are never here: Wi-Fi and broker credentials are typed once in the
// Serial Monitor (PROVISION within 3 s of boot) and stored in NVS (Preferences).

// MQTT topics are iot/<TEAM_ID>/telemetry, iot/<TEAM_ID>/telemetry/sig, iot/<TEAM_ID>/pubkey.
// Use the same TEAM_ID as your Lab 6 project (your broker credential may only be
// allowed to publish under iot/<TEAM_ID>/#).
#define TEAM_ID   "T27"

// Name of this plant/board. It's inside every reading, so the dashboard can tell plants apart.
// Letters, digits, '-' and '_' only (the server rejects anything else).
#define DEVICE_ID "eve-1"

constexpr uint16_t DEFAULT_MQTT_PORT = 8883;  // MQTT over TLS

// NVS namespaces. FORGET clears the credentials only, never the sequence counter,
// so seq keeps increasing across reboots (the server uses it to reject replays).
constexpr const char* NVS_CREDS = "eve";
constexpr const char* NVS_SEQ   = "eve_seq";
