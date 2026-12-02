#include <Arduino.h>
#include <unity.h>
#include "iot_common.h"
#include "iot_secure_element.h"

void setUp() {
  iotInitI2C();
}

void tearDown() {
  Wire.end();
}

void test_atecc608a_configuration_and_sign_verify() {
  TEST_ASSERT_TRUE_MESSAGE(iotCheckATECC608A(),
                           "ATECC608A check failed. See Serial output for wiring, "
                           "configuration-lock, slot 0 key, or sign/verify diagnostics.");
}

void setup() {
  Serial.begin(115200);
  delay(2000);  // Let the host reconnect after the board resets.
  UNITY_BEGIN();
  RUN_TEST(test_atecc608a_configuration_and_sign_verify);
  UNITY_END();
}

void loop() {}
