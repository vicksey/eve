#pragma once
// Existing main-branch Lab 6 transport. Compiled only for esp32dev-mqtt;
// the working local baseline does not instantiate or connect a cloud client.
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include "mbedtls/md.h"
#include "iot_ca_certs.h"
WiFiClientSecure net;
PubSubClient mqtt(net);
bool useWrongCa = false;
String clientId;
const String topicTelemetry = String("iot/") + TEAM_ID + "/telemetry";
const String topicSig = String("iot/") + TEAM_ID + "/telemetry/sig";
const String topicPubkey = String("iot/") + TEAM_ID + "/pubkey";
ATECCX08A atecc;
bool eccSigning = false;
char pubKeyHex[129] = "";
uint32_t seq = 0;
uint32_t seqReserved = 0;
uint32_t bootReplayBase = 0;  // Avoid an extra replay counter in every buffered sample.
constexpr uint32_t SEQ_BLOCK = 1000;
void toHex(const uint8_t* bytes, size_t n, char* out) {
  static const char* digits = "0123456789abcdef";
  for (size_t i = 0; i < n; i++) {
    out[2 * i] = digits[bytes[i] >> 4];
    out[2 * i + 1] = digits[bytes[i] & 0x0f];
  }
  out[2 * n] = '\0';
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
  bootReplayBase = seq;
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
  if (!iotCheckATECC608A()) {
    Serial.println("ATECC608A self-test failed. MQTT readings will be unsigned.");
    return;
  }
  if (!atecc.begin(0x60, Wire, Serial)) {
    Serial.println("ATECC608A not found at 0x60. Check the Qwiic cable and the I2C scan. Publishing UNSIGNED.");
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

void configureMqtt() {
  if (useWrongCa) {
    Serial.printf("TLS: verifying the broker with the WRONG CA (%s): expect a failure\n", WRONG_CA_NAME);
    net.setCACert(WRONG_CA_PEM);
  } else {
    Serial.printf("TLS: verifying the broker with %s\n", BROKER_ROOT_CA_NAME);
    net.setCACert(BROKER_ROOT_CA_PEM);
  }
  mqtt.setServer(creds.mqttHost.c_str(), creds.mqttPort);
  mqtt.setBufferSize(1024);  // queued health metrics plus MQTT topic/header
  mqtt.setKeepAlive(60);
  mqtt.setSocketTimeout(2);
  net.setHandshakeTimeout(3);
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

bool publishBufferedReading(const String& body, uint32_t sampleSeq) {
  // PubSubClient publishes at QoS 0: success means a socket write, not CSV ack.
  char sigHex[129];
  const bool signedPayload = signPayload(body, sigHex);
  if (eccSigning && !signedPayload) return false;
  if (!mqtt.publish(topicTelemetry.c_str(), body.c_str())) return false;
  Serial.printf("PUB %s %s\n", topicTelemetry.c_str(), body.c_str());
  if (signedPayload) {
    String sigMsg = String("{\"device\":\"") + DEVICE_ID + "\",\"seq\":" + sampleSeq + ",\"sig\":\"" + sigHex + "\"}";
    if (!mqtt.publish(topicSig.c_str(), sigMsg.c_str())) return false;
    Serial.printf("SIG %s\n", sigHex);
  } else {
    Serial.println("SIG none (ATECC608A not available: reading is unsigned)");
  }
  return true;
}
