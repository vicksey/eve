#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <Adafruit_BME280.h>
#include "iot_common.h"
#include "iot_display.h"
#include "iot_network.h"

// EVE: Environmental Vitality Engine
//
// Every READ_INTERVAL_MS: read soil moisture + BME280 (temp, humidity),
//   show them on the OLED, and turn on the red LED if a threshold is crossed.
// Every SEND_INTERVAL_MS: POST the latest reading as JSON to SERVER_URL.

// ---- Timing ----
constexpr uint32_t READ_INTERVAL_MS = 2000;
constexpr uint32_t SEND_INTERVAL_MS = 30000;

// ---- Soil sensor ----
// Set to true once the soil sensor is wired. While false, soil is skipped
// (an unconnected pin reads random values and would trigger "Water me!").
constexpr bool SOIL_SENSOR_CONNECTED = false;

// Soil sensor calibration:
// TODO: Watch "soilRaw" in the Serial Monitor with the sensor in dry air / dry soil,
//       then in a cup of water / soaked soil, and put those numbers here.
//       Capacitive sensors read HIGHER when dry.
constexpr int SOIL_RAW_DRY = 3000;
constexpr int SOIL_RAW_WET = 1300;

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

Adafruit_BME280 bme;
bool bmeOk = false;
Reading latest = {};

Reading readSensors() {
  Reading r;
  r.soilRaw = -1;  // -1 = no soil sensor
  r.soilPct = -1;
  if (SOIL_SENSOR_CONNECTED) {
    r.soilRaw = analogRead(IoTPins::SOIL_ADC);
    r.soilPct = constrain(map(r.soilRaw, SOIL_RAW_DRY, SOIL_RAW_WET, 0, 100), 0, 100);
  }
  r.tempC = bmeOk ? bme.readTemperature() : NAN;
  r.humidity = bmeOk ? bme.readHumidity() : NAN;
  return r;
}

// Returns a short alert message for the OLED, or "" if everything is fine.
String checkAlerts(const Reading& r) {
  if (SOIL_SENSOR_CONNECTED && r.soilPct < minSoilPct) return "Water me!";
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

// Reads the chip ID register (0xD0): 0x60 = BME280, 0x58 = BMP280.
// Returns -1 if nothing answers at that address.
int readChipId(uint8_t addr) {
  Wire.beginTransmission(addr);
  Wire.write(0xD0);
  if (Wire.endTransmission() != 0) return -1;
  if (Wire.requestFrom(addr, (uint8_t)1) != 1) return -1;
  return Wire.read();
}

// Tries both possible BME280 addresses and explains what it finds.
bool initBME280() {
  for (uint8_t addr : {0x76, 0x77}) {
    int id = readChipId(addr);
    if (id == 0x60 && bme.begin(addr, &Wire)) {
      Serial.printf("BME280 found at 0x%02X\n", addr);
      return true;
    }
    if (id == 0x58) {
      Serial.printf("0x%02X is a BMP280 (temp/pressure only, NO humidity). "
                    "Unplug the kit BMP280, or your board may be a mislabeled BMP280.\n", addr);
    } else if (id >= 0) {
      Serial.printf("Device at 0x%02X has unexpected chip id 0x%02X\n", addr, id);
    }
  }
  Serial.println("BME280 not found. Check VCC->3.3V, GND, SDA->21, SCL->22. I2C scan:");
  iotI2CScan();
  return false;
}

void setup() {
  iotStartSerial("EVE: Environmental Vitality Engine");
  iotInitI2C();
  iotInitSPI();
  iotInitDisplay();

  pinMode(IoTPins::LED_1, OUTPUT);
  pinMode(IoTPins::SOIL_ADC, INPUT);

  bmeOk = initBME280();
  if (!bmeOk) {
    iotDisplayLines("BME280 not found", "See Serial Monitor");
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

    iotDisplayLines(SOIL_SENSOR_CONNECTED ? "Soil: " + String(latest.soilPct) + "%" : String("Soil: n/a"),
                    "Temp: " + String(latest.tempC, 1) + " C",
                    "Hum:  " + String(latest.humidity, 1) + "%",
                    alert.length() ? alert : String(WiFi.isConnected() ? "OK  WiFi" : "OK  no WiFi"));
  }

  if (strlen(SERVER_URL) > 0 && iotEvery(SEND_INTERVAL_MS, lastSend)) {
    if (iotEnsureWiFi()) {
      sendReading(latest);
    }
    // TODO: if offline, buffer readings and send them once Wi-Fi is back.
  }
}
