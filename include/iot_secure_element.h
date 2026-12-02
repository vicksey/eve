#pragma once
#include <Arduino.h>
#include <Wire.h>
#include <SparkFun_ATECCX08a_Arduino_Library.h>
#include <mbedtls/ecdsa.h>
#include <mbedtls/sha256.h>
#include "iot_pins.h"

inline void iotPrintHex(const uint8_t* bytes, size_t length) {
  for (size_t i = 0; i < length; ++i) {
    Serial.printf("%02x", bytes[i]);
  }
  Serial.println();
}

// Verify on the ESP32 using only public information, independently of the chip.
// ATECC returns raw P-256 X||Y and signature r||s, each 64 bytes.
inline int iotVerifyATECCSignature(const uint8_t* digest, const uint8_t* signature,
                                  const uint8_t* publicKey) {
  mbedtls_ecdsa_context verifier;
  mbedtls_mpi r, s;
  mbedtls_ecdsa_init(&verifier);
  mbedtls_mpi_init(&r);
  mbedtls_mpi_init(&s);

  uint8_t encodedKey[65] = {0x04};  // SEC1 uncompressed point prefix
  memcpy(encodedKey + 1, publicKey, 64);
  int result = mbedtls_ecp_group_load(&verifier.grp, MBEDTLS_ECP_DP_SECP256R1);
  if (result == 0) {
    result = mbedtls_ecp_point_read_binary(&verifier.grp, &verifier.Q,
                                          encodedKey, sizeof(encodedKey));
  }
  if (result == 0) result = mbedtls_ecp_check_pubkey(&verifier.grp, &verifier.Q);
  if (result == 0) result = mbedtls_mpi_read_binary(&r, signature, 32);
  if (result == 0) result = mbedtls_mpi_read_binary(&s, signature + 32, 32);
  if (result == 0) {
    result = mbedtls_ecdsa_verify(&verifier.grp, digest, 32, &verifier.Q, &r, &s);
  }

  mbedtls_mpi_free(&s);
  mbedtls_mpi_free(&r);
  mbedtls_ecdsa_free(&verifier);
  return result;
}

// Demonstrates a real signature from the existing slot 0 key. The fixed message
// is a local self-test, not a remote device-authentication challenge.
inline bool iotATECCCryptoSelfTest(ATECCX08A& atecc) {
  constexpr char message[] = "EVE ATECC608A startup self-test";
  uint8_t digest[32];
  Serial.print("ATECC608A test message: ");
  Serial.println(message);
  if (mbedtls_sha256_ret(reinterpret_cast<const uint8_t*>(message),
                         sizeof(message) - 1, digest, 0) != 0) {
    Serial.println("ATECC608A crypto self-test FAIL: SHA-256 failed.");
    return false;
  }
  Serial.print("SHA-256: ");
  iotPrintHex(digest, sizeof(digest));

  if (!atecc.createSignature(digest, 0)) {
    Serial.println("ATECC608A crypto self-test FAIL: slot 0 signing failed.");
    return false;
  }
  Serial.print("ATECC608A ECDSA signature (r||s): ");
  iotPrintHex(atecc.signature, sizeof(atecc.signature));

  const int result = iotVerifyATECCSignature(digest, atecc.signature, atecc.publicKey64Bytes);
  if (result != 0) {
    Serial.printf("ATECC608A crypto self-test FAIL: signature verification error %d.\n", result);
    return false;
  }
  Serial.println("Signature verified on ESP32: PASS");

  digest[0] ^= 0x01;  // Keep the signature, change the signed digest.
  const int tamperedResult = iotVerifyATECCSignature(digest, atecc.signature,
                                                    atecc.publicKey64Bytes);
  if (tamperedResult != MBEDTLS_ERR_ECP_VERIFY_FAILED) {
    Serial.printf("ATECC608A crypto self-test FAIL: tamper check returned %d.\n", tamperedResult);
    return false;
  }
  Serial.println("Tampered digest rejected: PASS");
  Serial.println("ATECC608A crypto self-test: PASS (private key stays inside chip)");
  return true;
}

// Adapted from Lab6_T27_main_CA_Fixed.cpp, Part C.
// Call after iotInitI2C(). Checks the existing chip/key without provisioning,
// locking zones, or creating/replacing private keys. This does not sign telemetry.
inline bool iotCheckATECC608A() {
  ATECCX08A atecc;
  if (!atecc.begin(IoTPins::ATECC608A_ADDR, Wire, Serial)) {
    Serial.printf("ATECC608A not responding at 0x%02x. Check SDA->GPIO%d, "
                  "SCL->GPIO%d, VCC->3V3, GND, and the Qwiic cable.\n",
                  IoTPins::ATECC608A_ADDR, IoTPins::I2C_SDA, IoTPins::I2C_SCL);
    return false;
  }

  // Version 1.3.1's readConfigZone() ignores individual read failures and
  // always returns true. Check every block/CRC before trusting lock status.
  uint8_t config[128] = {};
  constexpr uint16_t blockAddresses[] = {
    ADDRESS_CONFIG_READ_BLOCK_0, ADDRESS_CONFIG_READ_BLOCK_1,
    ADDRESS_CONFIG_READ_BLOCK_2, ADDRESS_CONFIG_READ_BLOCK_3
  };
  for (size_t block = 0; block < 4; ++block) {
    if (!atecc.read_output(ZONE_CONFIG, blockAddresses[block], CONFIG_ZONE_READ_SIZE,
                           config + block * CONFIG_ZONE_READ_SIZE, false)) {
      Serial.printf("ATECC608A configuration read failed (block %u).\n",
                    static_cast<unsigned>(block));
      atecc.sleep();
      return false;
    }
  }

  // The chip serial is nine bytes; 1.3.1's SERIAL_NUMBER_SIZE is incorrectly 10.
  uint8_t serialNumber[9];
  memcpy(serialNumber, config + CONFIG_ZONE_SERIAL_PART0, 4);
  memcpy(serialNumber + 4, config + CONFIG_ZONE_SERIAL_PART1, 5);
  const bool configLocked = config[CONFIG_ZONE_LOCK_STATUS] == 0x00;
  const bool dataLocked = config[CONFIG_ZONE_OTP_LOCK] == 0x00;
  const bool slot0Locked = (config[CONFIG_ZONE_SLOTS_LOCK0] & 0x01) == 0;

  Serial.print("ATECC608A serial: ");
  iotPrintHex(serialNumber, sizeof(serialNumber));
  Serial.print("  config zone locked: ");
  Serial.println(configLocked ? "yes" : "no");
  Serial.print("  data/OTP locked: ");
  Serial.println(dataLocked ? "yes" : "no");
  Serial.print("  slot 0 locked: ");
  Serial.println(slot0Locked ? "yes" : "no");

  // Match Lab 6: report slot 0's lock status, but require config/data locks
  // before asking for the public key from the existing private key.
  if (!configLocked || !dataLocked) {
    Serial.println("ATECC608A NOT PROVISIONED - ask a TA; configuration left unchanged.");
    atecc.sleep();
    return false;
  }

  // Public-key computation uses the existing private key; it does not replace it.
  if (!atecc.generatePublicKey(0, false)) {
    Serial.println("ATECC608A slot 0 public-key check failed.");
    atecc.sleep();
    return false;
  }

  Serial.println("ATECC608A slot 0 public key (P-256, X||Y):");
  iotPrintHex(atecc.publicKey64Bytes, sizeof(atecc.publicKey64Bytes));
  const bool cryptoOk = iotATECCCryptoSelfTest(atecc);
  atecc.sleep();
  if (cryptoOk) Serial.println("ATECC608A OK: configuration, slot 0 key, and cryptography checked.");
  return cryptoOk;
}
