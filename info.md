# EVE - Environmental Vitality Engine

## Overview

EVE is an IoT plant-monitoring system that measures environmental
conditions, sends readings to a cloud MQTT broker, and displays the data
on a dashboard. It also provides local and dashboard alerts when soil
moisture falls below a configured threshold.

The system is designed so the sensor device and the dashboard server do
not need to be on the same network. Both connect outward to a HiveMQ
MQTT broker.

## System Architecture

1.  **ESP32 device** collects sensor readings.
2.  **HiveMQ cloud broker** relays MQTT messages between the device and
    server.
3.  **Flask server** subscribes to device messages, verifies signed
    readings, and stores accepted data.
4.  **Web dashboard** displays readings, status, and alerts.

``` text
Sensors → ESP32 → MQTT over TLS → HiveMQ
                                  ↓
Dashboard ← Flask server ← MQTT subscription
```

## Hardware

-   ESP32 microcontroller
-   Capacitive soil-moisture sensor, read through the ADC on GPIO35
-   DHT11 temperature and humidity sensor on GPIO27
-   OLED display
-   Red LED for local soil-moisture alerts
-   ATECC608A secure element for signing readings

The device reads sensors every 2 seconds and publishes readings
approximately every 30 seconds.

## Software

-   **Device firmware:** Reads sensors, updates the OLED, handles local
    alerts, and publishes MQTT messages.
-   **MQTT:** Device and server communicate through the HiveMQ broker.
-   **Flask:** Receives MQTT readings, verifies signatures, and saves
    accepted data.
-   **Dashboard:** Runs locally at `localhost:5000`, polls for updates
    every 5 seconds, and presents readings and alert history.
-   **Storage:** CSV-based storage is used for the current single-device
    demonstration.

## Security

The project includes several security controls:

-   MQTT communication uses TLS with broker certificate verification.
-   Device and server broker credentials are separate.
-   Credentials are provisioned over Serial and stored in ESP32 NVS;
    server credentials are kept in a gitignored `.env` file.
-   Each reading is signed using the ATECC608A. The private key remains
    inside the secure element.
-   The server validates signatures and rejects invalid, unsigned, or
    replayed readings using sequence numbers.

Flash encryption and secure boot are documented as future
product-hardening steps, but are not enabled on the demonstration boards
because their eFuse configuration is permanent.

## Alerts and Connectivity

-   Local soil-moisture alerts operate on the device and do not require
    network connectivity.
-   The dashboard shows soil alerts after the next device publish and
    dashboard poll.
-   The device retries Wi-Fi connection attempts every 10 seconds.
-   If Wi-Fi is unavailable, the OLED reports the connection status.
    Readings during an outage are currently not buffered.

## Current Limitations

-   The dashboard uses local HTTP and has no login.
-   Device NVS is not encrypted.
-   Serial provisioning and USB flashing require physical access and are
    not fully hardened.
-   Data is not buffered during network or broker outages.
-   CSV storage is suitable for a small demonstration, not a large
    deployment.
-   The device is USB-powered and uses more power than a deep-sleep
    battery design.
