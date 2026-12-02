#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <Preferences.h>
#include <Wire.h>
#include <DHT.h>
#include <SparkFun_ATECCX08a_Arduino_Library.h>
#include "mbedtls/md.h"
#include "iot_common.h"
#include "iot_display.h"
#include "iot_network.h"
#include "iot_ca_certs.h"
#include "eve_config.h"

// EVE: Environmental Vitality Engine (hardened with the Lab 6 mitigations)
//
// Every READ_INTERVAL_MS: read soil moisture + DHT11 (temp, humidity),
//   show them on the OLED, and turn on the red LED if a threshold is crossed.
// Every SEND_INTERVAL_MS: publish the latest reading over MQTT/TLS to the cloud broker,
//   signed by the ATECC608A.
//
// Security (Lab 6):
//   - TLS: the broker's certificate must chain to BROKER_ROOT_CA_PEM (iot_ca_certs.h).
//     "CA WRONG" switches to a root that did not sign the broker, to prove the check fails.
//   - Credentials: typed once over Serial (PROVISION within 3 s of boot), stored in NVS.
//     None are in the source or in Git.
//   - Signatures: SHA-256 of the exact JSON bytes, signed in the ATECC608A (P-256 key in slot 0,
//     never leaves the chip). Published on iot/<TEAM_ID>/telemetry/sig with the same seq.
//   - seq: increases across reboots (block reserved in NVS), so the server can reject replays.
//
// Serial commands: STATUS, PUBKEY, CA WRONG, CA GOOD, FORGET, HELP
//   (PROVISION within 3 s of boot, or any time while no credentials are stored)
//
// Kit rules: this code only READS the ATECC608A config. It never writes or locks the chip,
// and nothing here enables flash encryption or secure boot (no eFuses are burned).

// ---- Timing ----
constexpr uint32_t READ_INTERVAL_MS = 2000;   // DHT11 can't be read faster than once a second
constexpr uint32_t SEND_INTERVAL_MS = 30000;
constexpr uint32_t MQTT_RETRY_MS    = 5000;
constexpr uint32_t WIFI_RETRY_MS    = 10000;
constexpr uint32_t PROVISION_WINDOW_MS = 3000;
constexpr uint32_t SEQ_BLOCK = 1000;          // seq numbers reserved per NVS write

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

// Credentials, loaded from NVS. Never printed (except the SSID and broker host).
struct Creds {
  String wifiSsid, wifiPass, mqttHost, mqttUser, mqttPass;
  uint16_t mqttPort = DEFAULT_MQTT_PORT;
  bool valid() const { return wifiSsid.length() && mqttHost.length() && mqttUser.length(); }
};

DHT dht(IoTPins::DHT_DATA, DHT11);
Reading latest = {-1, -1, NAN, NAN};
Creds creds;

WiFiClientSecure net;
PubSubClient mqtt(net);
bool useWrongCa = false;
String clientId;
const String topicTelemetry = String("iot/") + TEAM_ID + "/telemetry";
const String topicSig       = String("iot/") + TEAM_ID + "/telemetry/sig";
const String topicPubkey    = String("iot/") + TEAM_ID + "/pubkey";

ATECCX08A atecc;
bool eccSigning = false;
char pubKeyHex[129] = "";

uint32_t seq = 0;          // last seq published
uint32_t seqReserved = 0;  // seq may go up to here before the next NVS write

String serialBuf;

// =====================================================================
// Small helpers
// =====================================================================

void toHex(const uint8_t* bytes, size_t n, char* out) {
  static const char* digits = "0123456789abcdef";
  for (size_t i = 0; i < n; i++) {
    out[2 * i] = digits[bytes[i] >> 4];
    out[2 * i + 1] = digits[bytes[i] & 0x0f];
  }
  out[2 * n] = '\0';
}

String jsonNum(float v) {
  return isnan(v) ? String("null") : String(v, 1);  // "nan" is not valid JSON
}

// "22.0 C", or "--" if the reading failed.
String fmtValue(float v, const char* unit) {
  return isnan(v) ? String("--") : String(v, 1) + unit;
}

const char* mqttStateText(int s) {
  switch (s) {
    case -4: return "CONNECTION_TIMEOUT";
    case -3: return "CONNECTION_LOST";
    case -2: return "CONNECT_FAILED (TCP/TLS failed: see the TLS error line)";
    case -1: return "DISCONNECTED";
    case 0:  return "CONNECTED";
    case 1:  return "BAD_PROTOCOL";
    case 2:  return "BAD_CLIENT_ID";
    case 3:  return "UNAVAILABLE";
    case 4:  return "BAD_CREDENTIALS (wrong username or password)";
    case 5:  return "UNAUTHORIZED (credential lacks permission in the broker console)";
    default: return "?";
  }
}

// Non-blocking: collects characters and returns true once a full line has arrived.
bool readSerialLine(String& out) {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r' || c == '\n') {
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
    if (c == '\r' || c == '\n') {
      if (line.length() == 0 && c == '\n') continue;  // LF after CR
      break;
    }
    if ((c == 0x08 || c == 0x7f) && line.length()) {  // backspace
      line.remove(line.length() - 1);
      Serial.print("\b \b");
      continue;
    }
    if (line.length() < 96) {
      line += c;
      Serial.print(secret ? '*' : c);
    }
  }
  Serial.println();
  line.trim();
  return line.length() ? line : current;
}

// =====================================================================
// Credentials in NVS (Lab 6 Part B)
// =====================================================================

void loadCreds() {
  Preferences p;
  p.begin(NVS_CREDS, true);  // read-only
  creds.wifiSsid = p.getString("wifi_ssid", "");
  creds.wifiPass = p.getString("wifi_pass", "");
  creds.mqttHost = p.getString("mqtt_host", "");
  creds.mqttPort = p.getUShort("mqtt_port", DEFAULT_MQTT_PORT);
  creds.mqttUser = p.getString("mqtt_user", "");
  creds.mqttPass = p.getString("mqtt_pass", "");
  p.end();
}

void saveCreds() {
  Preferences p;
  p.begin(NVS_CREDS, false);
  p.putString("wifi_ssid", creds.wifiSsid);
  p.putString("wifi_pass", creds.wifiPass);
  p.putString("mqtt_host", creds.mqttHost);
  p.putUShort("mqtt_port", creds.mqttPort);
  p.putString("mqtt_user", creds.mqttUser);
  p.putString("mqtt_pass", creds.mqttPass);
  p.end();
}

void forgetCreds() {
  Preferences p;
  p.begin(NVS_CREDS, false);
  p.clear();  // credentials only: the seq counter is in a separate namespace
  p.end();
}

void runProvisioning() {
  Serial.println();
  Serial.println("=== PROVISION: Wi-Fi and broker credentials (stored in NVS, not in the code) ===");
  Serial.println("Never show this on screen during a demo. Press Enter to keep a stored value.");
  iotDisplayLines("EVE", "Provisioning...", "See Serial Monitor");
  creds.wifiSsid = promptLine("Wi-Fi SSID (2.4 GHz)", creds.wifiSsid, false);
  creds.wifiPass = promptLine("Wi-Fi password", creds.wifiPass, true);
  creds.mqttHost = promptLine("Broker host (no mqtts://)", creds.mqttHost, false);
  String port = promptLine("Broker TLS port", String(creds.mqttPort), false);
  creds.mqttPort = (uint16_t)port.toInt() ? (uint16_t)port.toInt() : DEFAULT_MQTT_PORT;
  creds.mqttUser = promptLine("MQTT username (this device's own credential)", creds.mqttUser, false);
  creds.mqttPass = promptLine("MQTT password", creds.mqttPass, true);
  saveCreds();
  Serial.println("Saved to NVS. Restarting...");
  delay(500);
  ESP.restart();
}

// Gives the user PROVISION_WINDOW_MS after boot to type PROVISION.
void provisioningWindow() {
  Serial.printf("Type PROVISION within %u s to set Wi-Fi and broker credentials.\n",
                (unsigned)(PROVISION_WINDOW_MS / 1000));
  const uint32_t start = millis();
  String line;
  while (millis() - start < PROVISION_WINDOW_MS) {
    if (readSerialLine(line) && line.equalsIgnoreCase("PROVISION")) runProvisioning();
    delay(10);
  }
}

// =====================================================================
// Sequence numbers that survive reboots
// =====================================================================

void reserveSeqBlock(uint32_t from) {
  Preferences p;
  p.begin(NVS_SEQ, false);
  seqReserved = from + SEQ_BLOCK;
  p.putUInt("next", seqReserved);
  p.end();
}

void initSeq() {
  Preferences p;
  p.begin(NVS_SEQ, true);
  seq = p.getUInt("next", 0);  // start after everything a previous boot could have used
  p.end();
  reserveSeqBlock(seq);
}

uint32_t nextSeq() {
  seq++;
  if (seq >= seqReserved) reserveSeqBlock(seq);  // one NVS write every SEQ_BLOCK readings
  return seq;
}

// =====================================================================
// ATECC608A (Lab 6 Part C). Read-only: never write the config or lock the chip.
// =====================================================================

void initSecureElement() {
  if (!atecc.begin(0x60, Wire, Serial)) {
    Serial.println("ATECC608A not found at 0x60. Check the Qwiic cable and the I2C scan. Publishing UNSIGNED.");
    return;
  }
  if (!atecc.readConfigZone(false)) {
    Serial.println("ATECC608A: could not read the config zone. Publishing UNSIGNED.");
    return;
  }
  char serialHex[2 * SERIAL_NUMBER_SIZE + 1];
  toHex(atecc.serialNumber, SERIAL_NUMBER_SIZE, serialHex);
  Serial.printf("ATECC608A serial %s\n", serialHex);
  Serial.printf("  config zone locked: %s\n", atecc.configLockStatus ? "yes" : "no");
  Serial.printf("  data/OTP locked   : %s\n", atecc.dataOTPLockStatus ? "yes" : "no");
  Serial.printf("  slot 0 locked     : %s\n", atecc.slot0LockStatus ? "yes" : "no");

  if (!atecc.configLockStatus || !atecc.dataOTPLockStatus) {
    Serial.println("ATECC608A NOT PROVISIONED - ask a TA (do not lock it yourself). Publishing UNSIGNED.");
    return;
  }
  if (!atecc.generatePublicKey(0, false)) {  // reads the public key of slot 0; changes nothing
    Serial.println("ATECC608A: could not read the slot 0 public key. Publishing UNSIGNED.");
    return;
  }
  toHex(atecc.publicKey64Bytes, 64, pubKeyHex);
  Serial.println("Device public key (P-256, X||Y, slot 0):");
  Serial.println(pubKeyHex);
  eccSigning = true;
}

// SHA-256 of the exact payload bytes, signed in the chip. sigHex gets 128 hex chars (r then s).
bool signPayload(const String& payload, char* sigHex) {
  if (!eccSigning) return false;
  uint8_t digest[32];
  const mbedtls_md_info_t* sha256 = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
  if (mbedtls_md(sha256, (const unsigned char*)payload.c_str(), payload.length(), digest) != 0) {
    Serial.println("SHA-256 failed");
    return false;
  }
  if (!atecc.createSignature(digest, 0)) {
    Serial.println("ATECC608A: signing failed");
    return false;
  }
  toHex(atecc.signature, 64, sigHex);
  return true;
}

// =====================================================================
// Sensors and local alerts
// =====================================================================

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
  // NAN is sent as null, which the dashboard shows as "No data".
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

// =====================================================================
// MQTT over TLS (Lab 6 Part A)
// =====================================================================

void configureMqtt() {
  if (useWrongCa) {
    Serial.printf("TLS: verifying the broker with the WRONG CA (%s): expect a failure\n", WRONG_CA_NAME);
    net.setCACert(WRONG_CA_PEM);
  } else {
    Serial.printf("TLS: verifying the broker with %s\n", BROKER_ROOT_CA_NAME);
    net.setCACert(BROKER_ROOT_CA_PEM);
  }
  mqtt.setServer(creds.mqttHost.c_str(), creds.mqttPort);
  mqtt.setBufferSize(512);   // telemetry ~150 B, signature message ~180 B
  mqtt.setKeepAlive(60);
  mqtt.setSocketTimeout(10);
}

bool connectMqtt() {
  Serial.printf("MQTT: connecting to %s:%u as %s\n", creds.mqttHost.c_str(), creds.mqttPort, clientId.c_str());
  if (mqtt.connect(clientId.c_str(), creds.mqttUser.c_str(), creds.mqttPass.c_str())) {
    Serial.println("MQTT: connected over TLS, broker certificate verified");
    if (eccSigning) mqtt.publish(topicPubkey.c_str(), pubKeyHex, true);  // retained
    return true;
  }
  char err[128] = "";
  int code = net.lastError(err, sizeof(err));
  if (code != 0) Serial.printf("TLS error %d: %s\n", code, err);
  Serial.printf("MQTT: failed, state %d %s\n", mqtt.state(), mqttStateText(mqtt.state()));
  return false;
}

// Drops the connection and reconnects with the other root CA (CA WRONG / CA GOOD).
void switchCa(bool wrong) {
  useWrongCa = wrong;
  mqtt.disconnect();
  net.stop();
  configureMqtt();
}

void publishReading(const Reading& r) {
  const uint32_t s = nextSeq();
  String body = String("{\"seq\":") + s +
                ",\"device\":\"" + DEVICE_ID + "\"" +
                ",\"soil_raw\":" + r.soilRaw +
                ",\"soil_pct\":" + r.soilPct +
                ",\"temp_c\":" + jsonNum(r.tempC) +
                ",\"humidity\":" + jsonNum(r.humidity) +
                ",\"rssi\":" + (int)WiFi.RSSI() +            // int8_t would be appended as a char
                ",\"uptime_s\":" + (unsigned long)(millis() / 1000) + "}";

  bool ok = mqtt.publish(topicTelemetry.c_str(), body.c_str());
  Serial.printf("PUB %s %s%s\n", topicTelemetry.c_str(), body.c_str(), ok ? "" : "  (publish FAILED)");

  char sigHex[129];
  if (signPayload(body, sigHex)) {
    String sigMsg = String("{\"device\":\"") + DEVICE_ID + "\",\"seq\":" + s + ",\"sig\":\"" + sigHex + "\"}";
    mqtt.publish(topicSig.c_str(), sigMsg.c_str());
    Serial.printf("SIG %s\n", sigHex);
  } else {
    Serial.println("SIG none (ATECC608A not available: reading is unsigned)");
  }
}

// =====================================================================
// Serial commands
// =====================================================================

void printStatus() {
  Serial.println("--- STATUS ---");
  Serial.printf("Device %s, team %s, client %s\n", DEVICE_ID, TEAM_ID, clientId.c_str());
  Serial.printf("Credentials in NVS: %s\n", creds.valid() ? "yes" : "NO (type PROVISION within 3 s of boot)");
  Serial.printf("Wi-Fi: %s", WiFi.isConnected() ? "connected" : "not connected");
  if (WiFi.isConnected()) Serial.printf(" to %s, IP %s, RSSI %d dBm", WiFi.SSID().c_str(),
                                        WiFi.localIP().toString().c_str(), WiFi.RSSI());
  Serial.println();
  Serial.printf("Broker: %s:%u, MQTT state %d %s\n", creds.mqttHost.c_str(), creds.mqttPort,
                mqtt.state(), mqttStateText(mqtt.state()));
  Serial.printf("TLS root: %s\n", useWrongCa ? WRONG_CA_NAME : BROKER_ROOT_CA_NAME);
  Serial.printf("Signing: %s, last seq %u\n", eccSigning ? "ATECC608A slot 0" : "OFF (unsigned)", (unsigned)seq);
  Serial.printf("Uptime %lu s, free heap %u B\n", millis() / 1000, (unsigned)ESP.getFreeHeap());
}

void handleCommand(const String& raw) {
  String cmd = raw;
  cmd.toUpperCase();
  if (cmd == "STATUS") {
    printStatus();
  } else if (cmd == "PUBKEY") {
    Serial.println(eccSigning ? pubKeyHex : "No public key (ATECC608A not available)");
  } else if (cmd == "CA WRONG") {
    switchCa(true);
  } else if (cmd == "CA GOOD") {
    switchCa(false);
  } else if (cmd == "FORGET") {
    forgetCreds();
    Serial.println("Credentials erased from NVS. Restarting...");
    delay(500);
    ESP.restart();
  } else if (cmd == "PROVISION") {
    if (creds.valid()) Serial.println("PROVISION works within 3 s of boot. Press EN to reboot, then type it.");
    else runProvisioning();
  } else if (cmd == "HELP") {
    Serial.println("Commands: STATUS, PUBKEY, CA WRONG, CA GOOD, FORGET, PROVISION (within 3 s of boot)");
  } else {
    Serial.printf("Unknown command '%s'. Type HELP.\n", raw.c_str());
  }
}

// =====================================================================
// setup / loop
// =====================================================================

void setup() {
  iotStartSerial("EVE: Environmental Vitality Engine");
  iotInitI2C();
  Wire.setClock(100000);  // the ATECC608A wake-up pulse needs the default 100 kHz
  iotInitSPI();
  iotInitDisplay();

  pinMode(IoTPins::LED_1, OUTPUT);
  pinMode(IoTPins::SOIL_ADC, INPUT);

  loadCreds();
  provisioningWindow();
  if (!creds.valid()) {
    Serial.println("No credentials stored. Type PROVISION to set them. Running locally until then.");
  }

  if (!initDHT11()) {
    iotDisplayLines("DHT11 not found", "Check GPIO27 wiring", "See Serial Monitor");
    delay(3000);
  }

  initSecureElement();
  initSeq();

  char chip[9];
  snprintf(chip, sizeof(chip), "%08X", (unsigned)(ESP.getEfuseMac() & 0xFFFFFFFF));
  clientId = String("eve-") + TEAM_ID + "-" + chip;

  if (creds.valid()) {
    iotDisplayLines("EVE", "Joining WiFi...", creds.wifiSsid);
    iotConnectWiFi(creds.wifiSsid.c_str(), creds.wifiPass.c_str());
    configureMqtt();
  }
}

void loop() {
  static uint32_t lastRead = 0;
  static uint32_t lastSend = 0;
  static uint32_t lastMqttTry = 0;
  static uint32_t lastWifiTry = 0;
  static bool firstMqttTry = true;

  String line;
  if (readSerialLine(line)) handleCommand(line);

  if (iotEvery(READ_INTERVAL_MS, lastRead)) {
    latest = readSensors();
    String alert = checkAlerts(latest);
    digitalWrite(IoTPins::LED_1, alert.length() ? HIGH : LOW);

    Serial.printf("soilRaw=%d soil=%d%% temp=%.1fC hum=%.1f%% %s\n",
                  latest.soilRaw, latest.soilPct, latest.tempC, latest.humidity, alert.c_str());

    String status = !creds.valid()       ? "Not provisioned"
                    : !WiFi.isConnected() ? "OK  no WiFi"
                    : !mqtt.connected()   ? "OK  no cloud"
                    : useWrongCa          ? "CA WRONG test"
                                          : "OK  cloud TLS";
    iotDisplayLines(!SOIL_SENSOR_CONNECTED ? String("Soil: n/a")
                    : latest.soilPct < 0 ? String("Soil: --")
                    : "Soil: " + String(latest.soilPct) + "%",
                    "Temp: " + fmtValue(latest.tempC, " C"),
                    "Hum:  " + fmtValue(latest.humidity, "%"),
                    alert.length() ? alert : status);
  }

  if (!creds.valid()) return;  // local monitoring only until provisioned

  const uint32_t now = millis();
  if (!WiFi.isConnected()) {
    if (now - lastWifiTry >= WIFI_RETRY_MS) {
      lastWifiTry = now;
      iotEnsureWiFi(creds.wifiSsid.c_str(), creds.wifiPass.c_str());
    }
  } else if (!mqtt.connected()) {
    if (firstMqttTry || now - lastMqttTry >= MQTT_RETRY_MS) {
      firstMqttTry = false;
      lastMqttTry = now;
      connectMqtt();
    }
  } else {
    mqtt.loop();
  }

  if (iotEvery(SEND_INTERVAL_MS, lastSend)) {
    if (mqtt.connected()) {
      publishReading(latest);
    } else {
      Serial.println("Not connected to the broker: this reading was not sent.");
      // TODO: buffer readings while offline and send them once the connection is back.
    }
  }
}
