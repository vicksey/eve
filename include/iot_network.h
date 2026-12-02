#pragma once
#include <Arduino.h>
#include <WiFi.h>
#include "secrets.h"

inline bool iotConnectWiFi(uint32_t timeoutMs = 15000) {
  if (strlen(WIFI_SSID) == 0) {
    Serial.println("WiFi SSID is empty. Edit include/secrets.h first.");
    return false;
  }

  WiFi.mode(WIFI_STA);
  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("Connecting to WiFi");
  const uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < timeoutMs) {
    delay(250);
    Serial.print(".");
  }
  Serial.println();

  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("Connected. IP: ");
    Serial.println(WiFi.localIP());
    return true;
  }
  Serial.println("WiFi connection failed.");
  return false;
}

// Reconnect without blocking sensor sampling during an unattended run.
inline bool iotEnsureWiFi() {
  if (WiFi.status() == WL_CONNECTED) return true;
  static uint32_t lastAttempt = 0;
  if (millis() - lastAttempt >= 15000) {
    lastAttempt = millis();
    Serial.println("WiFi lost. Reconnecting in background...");
    WiFi.reconnect();
  }
  return false;
}
