#pragma once
#include <Arduino.h>
#include <WiFi.h>

// EVE: the Wi-Fi name and password now come from NVS (typed once with PROVISION),
// not from a header file, so they never end up in the source code or in Git.

inline bool iotConnectWiFi(const char* ssid, const char* password, uint32_t timeoutMs = 15000) {
  if (ssid == nullptr || strlen(ssid) == 0) {
    Serial.println("Wi-Fi: no SSID stored. Type PROVISION within 3 s of boot.");
    return false;
  }

  WiFi.mode(WIFI_STA);
  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  WiFi.setSleep(false);
  WiFi.begin(ssid, password);
  Serial.print("Wi-Fi: connecting to ");
  Serial.print(ssid);
  const uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < timeoutMs) {
    delay(250);
    Serial.print(".");
  }
  Serial.println();

  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("Wi-Fi: connected, IP ");
    Serial.println(WiFi.localIP());
    return true;
  }
  Serial.println("Wi-Fi: connection failed (2.4 GHz WPA2-Personal only; eduroam won't work).");
  return false;
}

// Preserve sensor sampling while reconnecting with the provisioned credentials.
inline bool iotEnsureWiFi(const char* ssid, const char* password) {
  if (WiFi.status() == WL_CONNECTED) return true;
  if (ssid == nullptr || strlen(ssid) == 0) return false;
  static uint32_t lastAttempt = 0;
  if (millis() - lastAttempt >= 15000) {
    lastAttempt = millis();
    Serial.println("Wi-Fi lost. Reconnecting in background...");
    WiFi.reconnect();
  }
  return false;
}
