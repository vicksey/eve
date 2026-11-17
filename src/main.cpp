#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <DHT.h>
#include "iot_common.h"
#include "iot_display.h"
#include "iot_network.h"

// EVE: Environmental Vitality Engine
//
// Every READ_INTERVAL_MS: read soil moisture + DHT11 (temp, humidity),
//   show them on the OLED, and turn on the red LED if a threshold is crossed.
// Every SEND_INTERVAL_MS: POST the latest reading as JSON to SERVER_URL.

// ---- Timing ----
constexpr uint32_t READ_INTERVAL_MS = 2000;  // DHT11 can't be read faster than once a second
constexpr uint32_t SEND_INTERVAL_MS = 30000;

// ---- Soil sensor (capacitive, AOUT on GPIO35) ----
// Set to false if the soil sensor is unplugged
// (an unconnected pin reads random values and would trigger "Water me!").
constexpr bool SOIL_SENSOR_CONNECTED = true;

// Soil sensor calibration:
// TODO: Watch "soilRaw" in the Serial Monitor with the sensor in dry air / dry soil,
//       then in a cup of water / soaked soil, and put those numbers here.
//       Capacitive sensors read HIGHER when dry.
constexpr int SOIL_RAW_DRY = 3000;
constexpr int SOIL_RAW_WET = 1300;
constexpr int SOIL_SAMPLES = 10;  // average several reads to smooth out ADC noise

// ---- Default thresholds (local alerts work even without the dashboard) ----
// TODO: let the dashboard override these per plant.
float minSoilPct = 30;
float minHumidityPct = 40;
float minTempC = 15;
float maxTempC = 32;

struct Reading {
  int soilRaw;
  int soilPct;
  float tempC;
  float humidity;
};

DHT dht(IoTPins::DHT_DATA, DHT11);
Reading latest = {};

// Average of SOIL_SAMPLES analog reads (0-4095).
int readSoilRaw() {
  long sum = 0;
  for (int i = 0; i < SOIL_SAMPLES; i++) {
    sum += analogRead(IoTPins::SOIL_ADC);
    delay(2);
  }
  return sum / SOIL_SAMPLES;
}

Reading readSensors() {
  Reading r;
  r.soilRaw = -1;  // -1 = no soil reading (sent to the dashboard as "No data")
  r.soilPct = -1;
  if (SOIL_SENSOR_CONNECTED) {
    r.soilRaw = readSoilRaw();
    // A working sensor never reads the very ends of the range (about 1100-3000 in practice).
    // 0 or 4095 almost always means a loose wire, so don't trust it.
    if (r.soilRaw < 50 || r.soilRaw > 4050) {
      Serial.printf("Soil raw=%d looks wrong. Check AOUT->D35, VCC->3V3, GND.\n", r.soilRaw);
    } else {
      r.soilPct = constrain(map(r.soilRaw, SOIL_RAW_DRY, SOIL_RAW_WET, 0, 100), 0, 100);
    }
  }
  // NAN if the DHT11 didn't answer (bad wiring, missing pull-up, or an occasional glitch).
  // NAN is sent to the server as null, which the dashboard shows as "No data".
  r.tempC = dht.readTemperature();
  r.humidity = dht.readHumidity();
  return r;
}

// Returns a short alert message for the OLED, or "" if everything is fine.
String checkAlerts(const Reading& r) {
  if (r.soilPct >= 0 && r.soilPct < minSoilPct) return "Water me!";
  if (r.humidity < minHumidityPct) return "Too dry: mist me";
  if (r.tempC < minTempC) return "Too cold";
  if (r.tempC > maxTempC) return "Too hot";
  return "";
}

String jsonNum(float v) {
  return isnan(v) ? String("null") : String(v, 1);  // "nan" is not valid JSON
}

// POST the reading to the dashboard. Returns the HTTP status code (negative = no connection).
int sendReading(const Reading& r) {
  String body = String("{\"device\":\"") + DEVICE_ID + "\"" +
                ",\"soil_raw\":" + r.soilRaw +
                ",\"soil_pct\":" + r.soilPct +
                ",\"temp_c\":" + jsonNum(r.tempC) +
                ",\"humidity\":" + jsonNum(r.humidity) + "}";

  HTTPClient http;
  http.begin(SERVER_URL);
  http.addHeader("Content-Type", "application/json");
  int code = http.POST(body);
  http.end();

  Serial.print("POST "); Serial.print(body); Serial.print(" -> "); Serial.println(code);
  return code;
}

// Starts the DHT11 and checks it answers. Explains what to check if it doesn't.
bool initDHT11() {
  dht.begin();
  delay(1500);  // DHT11 needs ~1 s after power-up before the first read
  float t = dht.readTemperature();
  if (!isnan(t)) {
    Serial.printf("DHT11 OK on GPIO%d: %.1f C\n", IoTPins::DHT_DATA, t);
    return true;
  }
  Serial.printf("DHT11 not responding on GPIO%d. Check: VCC->3V3, GND, DATA->GPIO%d, "
                "and a 4.7k-10k pull-up between DATA and 3V3 (bare 4-pin sensor only). "
                "Unplug the buzzer if it's also on GPIO%d.\n",
                IoTPins::DHT_DATA, IoTPins::DHT_DATA, IoTPins::DHT_DATA);
  return false;
}

// "22.0 C", or "--" if the reading failed.
String fmtValue(float v, const char* unit) {
  return isnan(v) ? String("--") : String(v, 1) + unit;
}

void setup() {
  iotStartSerial("EVE: Environmental Vitality Engine");
  iotInitI2C();
  iotInitSPI();
  iotInitDisplay();

  pinMode(IoTPins::LED_1, OUTPUT);
  pinMode(IoTPins::SOIL_ADC, INPUT);

  if (!initDHT11()) {
    iotDisplayLines("DHT11 not found", "Check GPIO27 wiring", "See Serial Monitor");
    delay(3000);
  }

  // Only join Wi-Fi when there is a server to send to.
  if (strlen(SERVER_URL) > 0) {
    iotDisplayLines("EVE", "Joining WiFi...", WIFI_SSID);
    iotConnectWiFi();
  }
}

void loop() {
  static uint32_t lastRead = 0;
  static uint32_t lastSend = 0;

  if (iotEvery(READ_INTERVAL_MS, lastRead)) {
    latest = readSensors();
    String alert = checkAlerts(latest);
    digitalWrite(IoTPins::LED_1, alert.length() ? HIGH : LOW);

    Serial.printf("soilRaw=%d soil=%d%% temp=%.1fC hum=%.1f%% %s\n",
                  latest.soilRaw, latest.soilPct, latest.tempC, latest.humidity, alert.c_str());

    iotDisplayLines(!SOIL_SENSOR_CONNECTED ? String("Soil: n/a")
                    : latest.soilPct < 0 ? String("Soil: --")
                    : "Soil: " + String(latest.soilPct) + "%",
                    "Temp: " + fmtValue(latest.tempC, " C"),
                    "Hum:  " + fmtValue(latest.humidity, "%"),
                    alert.length() ? alert : String(WiFi.isConnected() ? "OK  WiFi" : "OK  no WiFi"));
  }

  if (strlen(SERVER_URL) > 0 && iotEvery(SEND_INTERVAL_MS, lastSend)) {
    if (iotEnsureWiFi()) {
      sendReading(latest);
    }
    // TODO: if offline, buffer readings and send them once Wi-Fi is back.
  }
}
