#pragma once
#include <Arduino.h>
#include <Preferences.h>

#ifndef EVE_ENABLE_MQTT
#define EVE_ENABLE_MQTT 0
#endif
// The legacy local-file fallback is gated for compatibility with old checkouts.
// Both supported builds disable it explicitly; cloud builds always use NVS.
#if !EVE_ENABLE_MQTT && !defined(EVE_NO_LOCAL_SECRETS) && __has_include("secrets.h")
#include "secrets.h"
#endif
#ifndef WIFI_SSID
#define WIFI_SSID ""
#endif
#ifndef WIFI_PASSWORD
#define WIFI_PASSWORD ""
#endif
#ifndef SERVER_URL
#define SERVER_URL ""
#endif
#include "eve_config.h"

struct Creds {
  String wifiSsid, wifiPass, serverUrl, mqttHost, mqttUser, mqttPass;
  uint16_t mqttPort = DEFAULT_MQTT_PORT;
  bool valid() const {
#if EVE_ENABLE_MQTT
    return wifiSsid.length() && mqttHost.length() && mqttUser.length() && mqttPass.length() && mqttPort == 8883;
#else
    return wifiSsid.length() && serverUrl.length();
#endif
  }
};
Creds creds;
String serialBuf;
bool skipSerialLF = false;
constexpr uint32_t PROVISION_WINDOW_MS = 3000;

// Non-blocking: collects characters and returns true once a full line has arrived.
bool readSerialLine(String& out) {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (skipSerialLF && c == '\n') { skipSerialLF = false; continue; }
    skipSerialLF = false;
    if (c == '\r' || c == '\n') {
      skipSerialLF = c == '\r';
      if (serialBuf.length()) {
        out = serialBuf;
        serialBuf = "";
        out.trim();
        return true;
      }
    } else if (serialBuf.length() < 128) {
      serialBuf += c;
    }
  }
  return false;
}

// Blocking prompt used only while provisioning. The Serial Monitor doesn't echo what you type,
// so we echo it back: the character itself, or '*' for secrets. Enter keeps the current value.
String promptLine(const char* label, const String& current, bool secret) {
  if (secret) {
    Serial.printf("%s%s: ", label, current.length() ? " [stored, Enter keeps it]" : "");
  } else {
    Serial.printf("%s%s%s%s: ", label, current.length() ? " [" : "", current.c_str(), current.length() ? "]" : "");
  }
  String line;
  while (true) {
    if (!Serial.available()) { delay(5); continue; }
    char c = (char)Serial.read();
    if (skipSerialLF && c == '\n') { skipSerialLF = false; continue; }
    skipSerialLF = false;
    if (c == '\r' || c == '\n') {
      skipSerialLF = c == '\r';
      break;
    }
    if ((c == 0x08 || c == 0x7f) && line.length()) {  // backspace
      line.remove(line.length() - 1);
      Serial.print("\b \b");
      continue;
    }
    if (line.length() < 192) {
      line += c;
      Serial.print(secret ? '*' : c);
    }
  }
  Serial.println();
  if (!secret) line.trim();
  return line.length() ? line : current;
}

// =====================================================================
// Credentials in NVS (Lab 6 Part B)
// =====================================================================

void loadCreds() {
  Preferences p;
  p.begin(NVS_CREDS, true);  // read-only
  // NVS takes precedence. The optional ignored local header is only a legacy
  // HTTP fallback, never used by the MQTT build. FORGET disables that fallback.
  const bool fallback = !p.getBool("no_fallback", false) && !p.isKey("wifi_ssid");
  creds.wifiSsid = p.getString("wifi_ssid", fallback ? WIFI_SSID : "");
  creds.wifiPass = p.getString("wifi_pass", fallback ? WIFI_PASSWORD : "");
  creds.serverUrl = p.getString("server_url", SERVER_URL);
  creds.mqttHost = p.getString("mqtt_host", DEFAULT_MQTT_HOST);
  creds.mqttPort = p.getUShort("mqtt_port", DEFAULT_MQTT_PORT);
  creds.mqttUser = p.getString("mqtt_user", "");
  creds.mqttPass = p.getString("mqtt_pass", "");
  p.end();
}

bool saveCreds() {
  Preferences p;
  if (!p.begin(NVS_CREDS, false)) return false;
  p.putString("wifi_ssid", creds.wifiSsid);
  p.putString("wifi_pass", creds.wifiPass);
  p.putString("server_url", creds.serverUrl);
  p.putString("mqtt_host", creds.mqttHost);
  p.putUShort("mqtt_port", creds.mqttPort);
  p.putString("mqtt_user", creds.mqttUser);
  p.putString("mqtt_pass", creds.mqttPass);
  const bool saved = p.getString("wifi_ssid") == creds.wifiSsid && p.getString("wifi_pass") == creds.wifiPass &&
                     p.getString("mqtt_host") == creds.mqttHost && p.getString("mqtt_user") == creds.mqttUser &&
                     p.getString("mqtt_pass") == creds.mqttPass && p.getUShort("mqtt_port") == creds.mqttPort &&
                     p.getString("server_url") == creds.serverUrl;
  p.end();
  return saved;
}

void forgetCreds() {
  Preferences p;
  p.begin(NVS_CREDS, false);
  p.clear();  // credentials only: the replay counter is in a separate namespace
  p.putBool("no_fallback", true);
  p.end();
}

void runProvisioning() {
  Serial.println();
  Serial.println("=== PROVISION: network credentials (stored in NVS) ===");
  Serial.println("Never show this on screen during a demo. Press Enter to keep a stored value.");
  iotDisplayLines("EVE", "Provisioning...", "See Serial Monitor");
  creds.wifiSsid = promptLine("Wi-Fi SSID (2.4 GHz)", creds.wifiSsid, false);
  creds.wifiPass = promptLine("Wi-Fi password", creds.wifiPass, true);
#if EVE_ENABLE_MQTT
  creds.mqttHost = promptLine("Broker host (no mqtts://)", creds.mqttHost, false);
  String port = promptLine("Broker TLS port", String(creds.mqttPort), false);
  if (port != "8883" || creds.mqttHost.indexOf(":") >= 0 || creds.mqttHost.indexOf("/") >= 0 || !creds.mqttHost.length()) {
    Serial.println("Use a DNS hostname without a scheme and TLS port 8883. Nothing saved.");
    return;
  }
  creds.mqttPort = DEFAULT_MQTT_PORT;
  creds.mqttUser = promptLine("MQTT username (this device's own credential)", creds.mqttUser, true);
  creds.mqttPass = promptLine("MQTT password", creds.mqttPass, true);
#else
  creds.serverUrl = promptLine("HTTP receiver URL (http://host:port/api/readings)", creds.serverUrl, false);
  if (creds.serverUrl.length() && !creds.serverUrl.startsWith("http://")) {
    Serial.println("Local baseline requires an http:// receiver URL. Nothing saved.");
    return;
  }
#endif
  if (!creds.valid() || !saveCreds()) {
    Serial.println("Credentials incomplete or NVS write failed. Nothing confirmed; please provision again.");
    return;
  }
  Serial.println("Saved and read back from NVS. Restarting...");
  delay(500);
  ESP.restart();
}

// Gives the user PROVISION_WINDOW_MS after boot to type PROVISION.
void provisioningWindow() {
  Serial.printf("Type PROVISION within %u s to set network credentials.\n",
                (unsigned)(PROVISION_WINDOW_MS / 1000));
  const uint32_t start = millis();
  String line;
  while (millis() - start < PROVISION_WINDOW_MS) {
    if (readSerialLine(line) && line.equalsIgnoreCase("PROVISION")) runProvisioning();
    delay(10);
  }
}
