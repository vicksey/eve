#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <DHT.h>
#include <atomic>
#include "iot_delivery.h"
#include "soc/soc.h"
#include "soc/rtc_cntl_reg.h"
#include "iot_common.h"
#include "iot_display.h"
#include "iot_credentials.h"
#include "iot_network.h"
#include "iot_secure_element.h"
char bootId[17];
#if EVE_ENABLE_MQTT
#include "iot_mqtt.h"
#else
String localInflightBody;
#endif

// EVE: Environmental Vitality Engine
//
// Every READ_INTERVAL_MS: read soil moisture + DHT11 (temp, humidity),
//   show them on the OLED, and turn on the red LED if a threshold is crossed.
// Every SEND_INTERVAL_MS: queue a sample; retry uploads until acknowledged.

// ---- Timing ----
constexpr uint32_t READ_INTERVAL_MS = 2000;  // DHT11 can't be read faster than once a second
constexpr uint32_t SEND_INTERVAL_MS = 30000;
constexpr uint32_t UPLOAD_RETRY_MS = 5000;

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
Reading latest = {-1, -1, NAN, NAN};
uint32_t latestReadMs = 0;

struct PendingReading {
  Reading reading;
  uint32_t uptimeMs;
  uint32_t sequence;
};

// One day of 30-second samples. RAM survives network outages, but not resets.
constexpr size_t QUEUE_CAPACITY = 24 * 60 * 60 / (SEND_INTERVAL_MS / 1000);
ReliableQueue<PendingReading, QUEUE_CAPACITY> pending;
portMUX_TYPE queueMux = portMUX_INITIALIZER_UNLOCKED;
TaskHandle_t sensorHandle = nullptr;
std::atomic<uint32_t> sequence{0}, dropped{0};

size_t queuedCount() {
  portENTER_CRITICAL(&queueMux);
  const size_t count = pending.size();
  portEXIT_CRITICAL(&queueMux);
  return count;
}

bool peekReading(PendingReading& sample) {
  portENTER_CRITICAL(&queueMux);
  const bool found = pending.peek(sample);
  portEXIT_CRITICAL(&queueMux);
  return found;
}

bool confirmReading(uint32_t sampleSequence) {
  portENTER_CRITICAL(&queueMux);
  const bool removed = pending.confirm(sampleSequence);
  portEXIT_CRITICAL(&queueMux);
  return removed;
}

void queueReading() {
  const uint32_t sampleSequence = ++sequence;
#if EVE_ENABLE_MQTT
  nextSeq();  // Persistent replay counter = bootReplayBase + per-boot sequence.
#endif
  const PendingReading sample = {latest, latestReadMs, sampleSequence};
  portENTER_CRITICAL(&queueMux);
  const bool accepted = pending.push(sample);
  portEXIT_CRITICAL(&queueMux);
  if (!accepted) {
    ++dropped;
    Serial.println("Upload buffer full: new sample dropped; unacknowledged samples retained.");
  }
}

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
int sendReading(const PendingReading& sample) {
  const Reading& r = sample.reading;
  String body = String("{\"device\":\"") + DEVICE_ID + "\"" +
                ",\"soil_raw\":" + r.soilRaw +
                ",\"soil_pct\":" + r.soilPct +
                ",\"temp_c\":" + jsonNum(r.tempC) +
                ",\"humidity\":" + jsonNum(r.humidity) +
                ",\"boot_id\":\"" + bootId + "\"" +
                ",\"sequence\":" + sample.sequence +
                ",\"uptime_ms\":" + sample.uptimeMs +
                ",\"sample_age_ms\":" + uint32_t(millis() - sample.uptimeMs) +
                ",\"wifi_rssi\":" + WiFi.RSSI() +
                ",\"free_heap\":" + ESP.getFreeHeap() +
                ",\"queued\":" + queuedCount() +
                ",\"dropped\":" + dropped.load() + "}";

#if EVE_ENABLE_MQTT
  body.remove(body.length() - 1);
  const uint32_t replaySeq = bootReplayBase + sample.sequence;
  body += String(",\"seq\":") + replaySeq + "}";
  if (!inflightBody.length() && !prepareInflight(body, sample.sequence)) return -1;
  return publishInflight(replaySeq) ? 202 : -1;  // Queued at broker, NOT stored yet.
#else
  if (!localInflightBody.length()) localInflightBody = body;
  else body = localInflightBody;
  HTTPClient http;
  http.setConnectTimeout(1000);
  http.setTimeout(1500);
  if (!http.begin(creds.serverUrl)) return -1;
  http.addHeader("Content-Type", "application/json");
  int code = http.POST(body);
  http.end();

  Serial.print("POST "); Serial.print(body); Serial.print(" -> "); Serial.println(code);
  return code;
#endif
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

// The local baseline retains main's NVS provisioning and status commands.
void printStatus() {
  Serial.printf("Device %s; boot %s; uptime %lu s; free heap %u B\n",
                DEVICE_ID, bootId, (unsigned long)(millis() / 1000), ESP.getFreeHeap());
  Serial.printf("Wi-Fi %s; configured %s; sequence %lu; queued %u; dropped %lu\n",
                WiFi.isConnected() ? "connected" : "offline", creds.valid() ? "yes" : "no",
                (unsigned long)sequence.load(), (unsigned)queuedCount(), (unsigned long)dropped.load());
#if EVE_ENABLE_MQTT
  Serial.printf("MQTT state %d %s; CA %s; signing %s; replay seq %lu\n", mqtt.state(),
                mqttStateText(mqtt.state()), useWrongCa ? WRONG_CA_NAME : BROKER_ROOT_CA_NAME,
                eccSigning ? "ATECC608A" : "off", (unsigned long)seq);
  Serial.printf("NVS replay reservation %s; TLS clock %s; waiting for backend ACK: %lu\n",
                replayCounterReady ? "OK" : "FAILED", time(nullptr) > 1700000000 ? "ready" : "waiting",
                (unsigned long)inflightSequence);
#else
  Serial.println("Transport: local HTTP/Node-RED (no cloud connection)");
#endif
}

void handleCommand(const String& raw) {
  String cmd = raw;
  cmd.toUpperCase();
  if (cmd == "STATUS") printStatus();
  else if (cmd == "FORGET") {
    forgetCreds();
    Serial.println("NVS credentials cleared; local file fallback disabled. Restarting...");
    delay(500);
    ESP.restart();
  } else if (cmd == "PROVISION") {
    if (creds.valid()) Serial.println("Press EN, then type PROVISION within 3 seconds.");
    else {
      if (sensorHandle) vTaskSuspend(sensorHandle);
      runProvisioning();
      if (sensorHandle) vTaskResume(sensorHandle);  // failed provisioning resumes local monitoring
    }
#if EVE_ENABLE_MQTT
  } else if (cmd == "PUBKEY") Serial.println(eccSigning ? pubKeyHex : "No public key");
  else if (cmd == "CA WRONG") switchCa(true);
  else if (cmd == "CA GOOD") switchCa(false);
#else
  } else if (cmd == "PUBKEY") iotCheckATECC608A();
#endif
  else Serial.println("Commands: STATUS, PUBKEY, FORGET, PROVISION (within 3 s of boot), HELP"
#if EVE_ENABLE_MQTT
                      ", CA WRONG, CA GOOD"
#endif
  );
}

void sensorTask(void* argument);

void setup() {
  // Disable brownout resets before initializing peripherals or Wi-Fi.
  WRITE_PERI_REG(RTC_CNTL_BROWN_OUT_REG, 0);

  iotStartSerial("EVE: Environmental Vitality Engine");
  snprintf(bootId, sizeof(bootId), "%08lx%08lx",
           (unsigned long)esp_random(), (unsigned long)esp_random());
  Serial.printf("Boot ID: %s; upload buffer: %u samples (24 h at 30 s)\n",
                bootId, (unsigned)QUEUE_CAPACITY);
  iotInitI2C();
  iotInitSPI();
  iotInitDisplay();

  pinMode(IoTPins::LED_1, OUTPUT);
  pinMode(IoTPins::SOIL_ADC, INPUT);
  analogReadResolution(12);
  analogSetPinAttenuation(IoTPins::SOIL_ADC, ADC_11db);

  loadCreds();
  provisioningWindow();
#if EVE_ENABLE_MQTT
  initSecureElement();
  initSeq();
  char chip[9];
  snprintf(chip, sizeof(chip), "%08X", (unsigned)(ESP.getEfuseMac() & 0xFFFFFFFF));
  clientId = String("eve-") + TEAM_ID + "-" + chip;
#else
  if (!iotCheckATECC608A()) {
    Serial.println("Continuing plant monitoring; ATECC608A check did not pass.");
    iotDisplayLines("ATECC608A check failed", "See Serial Monitor", "Continuing EVE...");
    delay(3000);
  }

#endif

  if (!initDHT11()) {
    iotDisplayLines("DHT11 not found", "Check GPIO27 wiring", "See Serial Monitor");
    delay(3000);
  }

  // Only join Wi-Fi when there is a server to send to.
  if (creds.valid()) {
    iotDisplayLines("EVE", "Joining WiFi...", creds.wifiSsid);
    iotConnectWiFi(creds.wifiSsid.c_str(), creds.wifiPass.c_str());
#if EVE_ENABLE_MQTT
    configureMqtt();
#endif
  }
  latest = readSensors();
  latestReadMs = millis();
  if (creds.valid()) queueReading();
  // Keep DHT/soil/OLED/LED and 30 s generation independent of TLS or HTTP delays.
  if (xTaskCreatePinnedToCore(sensorTask, "eve-sensors", 4096, nullptr, 2, &sensorHandle, 1) != pdPASS) {
    Serial.println("Cannot start sensor task; restarting rather than silently losing monitoring.");
    delay(1000);
    ESP.restart();
  }
}

void sensorTask(void* argument) {
  TickType_t wake = xTaskGetTickCount();
  uint32_t lastSend = millis();
  for (;;) {
    vTaskDelayUntil(&wake, pdMS_TO_TICKS(READ_INTERVAL_MS));
    latest = readSensors();
    latestReadMs = millis();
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

    if (creds.valid() && iotEvery(SEND_INTERVAL_MS, lastSend)) {
      queueReading();
      Serial.printf("Sample %lu queued; pending=%u dropped=%lu\n",
                  (unsigned long)sequence.load(), (unsigned)queuedCount(), (unsigned long)dropped.load());
    }
  }
}

void loop() {
  static uint32_t lastUpload = millis() - UPLOAD_RETRY_MS;
  static uint32_t uploadInterval = UPLOAD_RETRY_MS;
  String line;
  if (readSerialLine(line)) handleCommand(line);

  bool transportReady = creds.valid() &&
      iotEnsureWiFi(creds.wifiSsid.c_str(), creds.wifiPass.c_str());
#if EVE_ENABLE_MQTT
  static bool ntpStarted = false;
  if (transportReady && !ntpStarted) {
    configTime(0, 0, "pool.ntp.org", "time.cloudflare.com");
    ntpStarted = true;
    Serial.println("Waiting for SNTP time before certificate validation (sampling continues).");
  }
  static uint32_t lastMqttTry = millis() - UPLOAD_RETRY_MS;
  if (transportReady && time(nullptr) > 1700000000 && !mqtt.connected() &&
      iotEvery(UPLOAD_RETRY_MS, lastMqttTry)) {
    connectMqtt();
    lastMqttTry = millis();
  }
  if (mqtt.connected()) mqtt.loop();
  if (receipt.confirmed() && inflightSequence && confirmReading(inflightSequence)) {
    resetInflight();
    uploadInterval = 100;
    lastUpload = millis();
  }
  transportReady = transportReady && mqtt.connected() && eccSigning && replayCounterReady;
#endif
  PendingReading sample;
  if (transportReady && peekReading(sample) && iotEvery(uploadInterval, lastUpload)) {
    const int code = sendReading(sample);
#if EVE_ENABLE_MQTT
    uploadInterval = UPLOAD_RETRY_MS;  // Retry immutable bytes until a storage ACK arrives.
#else
    if (code >= 200 && code < 300) {
      confirmReading(sample.sequence);
      localInflightBody = "";
      uploadInterval = 100;
    } else uploadInterval = UPLOAD_RETRY_MS;
#endif
    lastUpload = millis();
  }
  delay(1);
}
