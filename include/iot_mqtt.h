#pragma once
// EMQX MQTT/TLS transport. Queue removal requires a backend storage receipt.
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <time.h>
#include "iot_delivery.h"
#include "mbedtls/md.h"
#include "iot_ca_certs.h"
WiFiClientSecure net;
PubSubClient mqtt(net);
bool useWrongCa = false;
String clientId;
const String topicTelemetry = String("iot/") + TEAM_ID + "/telemetry";
const String topicSig = String("iot/") + TEAM_ID + "/telemetry/sig";
const String topicAck = String("iot/") + TEAM_ID + "/ack/" + DEVICE_ID;
const String topicStatus = String("iot/") + TEAM_ID + "/status/" + DEVICE_ID;
DeliveryReceipt receipt;
String inflightBody, inflightSignature;
uint32_t inflightSequence = 0;
const String topicPubkey = String("iot/") + TEAM_ID + "/pubkey";
ATECCX08A atecc;
bool eccSigning = false;
char pubKeyHex[129] = "";
std::atomic<uint32_t> seq{0};
uint32_t seqReserved = 0;
uint32_t bootReplayBase = 0;  // Avoid an extra replay counter in every buffered sample.
constexpr uint32_t SEQ_BLOCK = 1000;
std::atomic<bool> replayCounterReady{false};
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

bool reserveSeqBlock(uint32_t from) {
  if (from > UINT32_MAX - SEQ_BLOCK) return false;
  Preferences p;
  if (!p.begin(NVS_SEQ, false)) return false;
  const uint32_t next = from + SEQ_BLOCK;
  const bool saved = p.putUInt("next", next) == sizeof(uint32_t);
  p.end();
  if (saved) seqReserved = next;
  return saved;
}

void initSeq() {
  Preferences p;
  if (p.begin(NVS_SEQ, true)) {
    seq = p.getUInt("next", 0);
    p.end();
  }
  bootReplayBase = seq;
  replayCounterReady = reserveSeqBlock(seq);
  if (!replayCounterReady) Serial.println("NVS replay counter unavailable: cloud sending disabled.");
}

uint32_t nextSeq() {
  if (seq == UINT32_MAX) { replayCounterReady = false; return seq; }
  ++seq;
  if (seq >= seqReserved) replayCounterReady = reserveSeqBlock(seq);
  return seq;
}

// =====================================================================
// ATECC608A (Lab 6 Part C). Read-only: never write the config or lock the chip.
// =====================================================================

void initSecureElement() {
  if (!iotCheckATECC608A()) {
    Serial.println("ATECC608A self-test failed. cloud delivery is disabled until the secure element passes.");
    return;
  }
  if (!atecc.begin(0x60, Wire, Serial)) {
    Serial.println("ATECC608A not found at 0x60. Check the Qwiic cable and the I2C scan. Cloud delivery disabled.");
    return;
  }
  if (!atecc.generatePublicKey(0, false)) {  // reads the public key of slot 0; changes nothing
    Serial.println("ATECC608A: could not read the slot 0 public key. Cloud delivery disabled.");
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

void onStorageReceipt(char* topic, uint8_t* payload, unsigned int length) {
  if (topicAck == topic && receipt.accept(payload, length)) {
    Serial.printf("ACK backend stored sample %lu\n", (unsigned long)inflightSequence);
  }
}

void publishConnectionStatus(bool online) {
  String payload = String("{\"device\":\"") + DEVICE_ID + "\",\"boot_id\":\"" + bootId +
                   "\",\"online\":" + (online ? "true" : "false") + "}";
  mqtt.publish(topicStatus.c_str(), payload.c_str(), true);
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
  mqtt.setCallback(onStorageReceipt);
  mqtt.setKeepAlive(20);
  mqtt.setSocketTimeout(2);
  net.setHandshakeTimeout(3);
}

bool connectMqtt() {
  Serial.printf("MQTT: connecting to %s:%u as %s\n", creds.mqttHost.c_str(), creds.mqttPort, clientId.c_str());
  String will = String("{\"device\":\"") + DEVICE_ID + "\",\"boot_id\":\"" + bootId +
                "\",\"online\":false}";
  if (mqtt.connect(clientId.c_str(), creds.mqttUser.c_str(), creds.mqttPass.c_str(),
                   topicStatus.c_str(), 1, true, will.c_str(), true)) {
    Serial.println("MQTT: connected over TLS, broker certificate verified");
    if (!mqtt.subscribe(topicAck.c_str(), 1)) {
      mqtt.disconnect();
      return false;
    }
    publishConnectionStatus(true);
    if (eccSigning) mqtt.publish(topicPubkey.c_str(), pubKeyHex, true);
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
  if (mqtt.connected()) publishConnectionStatus(false);
  useWrongCa = wrong;
  mqtt.disconnect();
  net.stop();
  configureMqtt();
}

void resetInflight() {
  inflightBody = "";
  inflightSignature = "";
  inflightSequence = 0;
  receipt.reset();
}

bool prepareInflight(const String& body, uint32_t sampleSequence) {
  if (!eccSigning || !replayCounterReady) return false;
  char sigHex[129], digestHex[65];
  uint8_t digest[32];
  if (mbedtls_md(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),
                 (const unsigned char*)body.c_str(), body.length(), digest)) return false;
  if (!signPayload(body, sigHex)) return false;
  toHex(digest, sizeof(digest), digestHex);
  inflightBody = body;
  inflightSequence = sampleSequence;
  // The signed seq is contained in the frozen JSON body.
  inflightSignature = String(sigHex);
  receipt.expect(bootId, sampleSequence, digestHex);
  return true;
}

bool publishInflight(uint32_t replaySeq) {
  if (!inflightBody.length()) return false;
  if (!mqtt.publish(topicTelemetry.c_str(), inflightBody.c_str())) return false;
  Serial.printf("PUB %s %s\n", topicTelemetry.c_str(), inflightBody.c_str());
  String signatureMessage = String("{\"device\":\"") + DEVICE_ID + "\",\"seq\":" + replaySeq +
                            ",\"sig\":\"" + inflightSignature + "\"}";
  if (!mqtt.publish(topicSig.c_str(), signatureMessage.c_str())) return false;
  Serial.printf("SIG %s\n", inflightSignature.c_str());
  return true;  // Socket write only. Main must still wait for receipt.confirmed().
}
