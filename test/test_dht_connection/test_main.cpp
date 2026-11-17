#include <Arduino.h>
#include <DHT.h>
#include <unity.h>
#include "iot_pins.h"

namespace {
DHT dht(IoTPins::DHT_DATA, DHT11);
constexpr uint8_t MAX_ATTEMPTS = 3;
constexpr uint32_t READ_DELAY_MS = 2000;
}

void setUp() {
  dht.begin();
}

void tearDown() {}

void test_dht11_responds_with_temperature_and_humidity() {
  for (uint8_t attempt = 1; attempt <= MAX_ATTEMPTS; ++attempt) {
    // Allow power-up on the first attempt and respect the DHT read interval.
    delay(READ_DELAY_MS);
    const float tempC = dht.readTemperature(false, true);
    // Reuse the same checksum-validated sample for humidity.
    const float humidity = dht.readHumidity();

    if (!isnan(tempC) && !isnan(humidity)) {
      Serial.printf("DHT11 connected on GPIO%d: %.1f C, %.1f%% humidity\n",
                    IoTPins::DHT_DATA, tempC, humidity);
      return;
    }
    Serial.printf("DHT11 on GPIO%d did not respond (attempt %u/%u)\n",
                  IoTPins::DHT_DATA, attempt, MAX_ATTEMPTS);
  }

  Serial.printf("Check DATA -> GPIO%d, VCC -> 3V3, GND -> GND. "
                "Disconnect the buzzer from GPIO%d.\n",
                IoTPins::DHT_DATA, IoTPins::DHT_DATA);
  TEST_FAIL_MESSAGE("DHT11 did not return valid temperature and humidity after 3 attempts. "
                    "Check wiring and a 4.7k-10k DATA-to-3V3 pull-up for a bare sensor.");
}

void setup() {
  Serial.begin(115200);
  delay(2000);  // Let the host reconnect after the board resets.
  UNITY_BEGIN();
  RUN_TEST(test_dht11_responds_with_temperature_and_humidity);
  UNITY_END();
}

void loop() {}
