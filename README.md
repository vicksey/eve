# EVE: Environmental Vitality Engine

CS147 Group 27: ESP32 soil moisture + DHT11 temperature/humidity, local OLED/LED
alerts, ATECC608A-signed MQTT telemetry through EMQX Cloud, and the existing
Flask/CSV dashboard on your laptop. No paid web hosting or port forwarding.

```text
ESP32 → MQTT/TLS :8883 → EMQX → Python verification → durable CSV → Flask dashboard
ESP32 ← device-specific storage ACK ← backend (only after CSV storage)
```

Start with **[the exact EMQX and provisioning setup](docs/cloud_setup.md)**.
Then rehearse **[the panel demo runbook](docs/demo_runbook.md)**.

- [Architecture and radio/power trade-offs](docs/architecture.md)
- [Rubric coverage, completed work and untested checks](docs/rubric_coverage.md)
- [Every changed file and its purpose](docs/implementation_notes.md)
- [Device protocol and hardware sheet](docs/device_sheet.md)

## Core behavior

A dedicated sensor task reads every two seconds, runs local thresholds and updates
OLED/LED, independently of networking. Every thirty seconds it generates telemetry
into a 2,880-sample RAM queue. Local alerts work without the cloud. Telemetry
contains soil raw/percentage, temperature, humidity, boot ID, per-boot `sequence`,
uptime, sample age, RSSI, free heap, queued/dropped counts, and persistent replay
`seq`. The ATECC608A signs the exact JSON using the existing slot 0 P-256 key.

The device freezes one signed payload and retries until the backend verifies,
atomically saves/fsyncs it, and sends a matching receipt. Identical deliveries are
deduplicated by `(device, boot_id, sequence)` across backend restarts. Invalid
signatures, unknown signing keys and conflicting identities receive no ACK.
Last Will and connection state are reported through the API and dashboard.

The queue survives network outages, **not board resets**. When full, new samples
are counted as dropped and existing unacknowledged entries remain. Health values,
including sample age, are frozen at the first transmission attempt. A new hardware
soak test is needed; the old 40.709-hour result does not qualify this firmware.

## Commands after setup

```sh
source .venv/bin/activate
python3 tools/check_cloud.py --config
python3 server/run_tests.py
"$HOME/.platformio/penv/bin/pio" run -e esp32dev-mqtt -e esp32dev
python3 server/app.py
```

Open **http://localhost:5000** without `?demo`. The PlatformIO default is now
`esp32dev-mqtt`; explicitly select it when uploading. Use the setup guide before
flashing or entering credentials. Both builds use Serial/NVS provisioning and
exclude the ignored legacy secrets header.

**New data:** `server/demo_readings.csv`. The original `server/readings.csv` and
local credentials remain untouched; the server refuses to write to the original
CSV. To analyze the new data:

```sh
python3 server/reliability_report.py --csv server/demo_readings.csv --device eve-1
```

The original recording used `eve-27`, with 4,886 unique samples and four duplicate
deliveries. Its reliability reports and tests remain available and read-only.

## Existing hardware (unchanged)

| Part | Connection |
|---|---|
| Soil probe | AOUT GPIO35 (ADC1), 3V3, GND |
| DHT11 | DATA GPIO27, 3V3, GND; bare sensor requires a 4.7k–10k pull-up |
| ATECC608A | SDA21 / SCL22, 3V3, GND; address 0x60 at 100 kHz |
| SPI OLED | CS5, DC16, RST17, SCK18, MOSI23 |
| Red alert LED | GPIO2 |

Keep the board/electronics out of soil and dry. Do not connect the buzzer to
GPIO27 while using the DHT11. Provisional soil calibration is dry=3000, wet=1300;
check actual probe values before the panel. Default alerts: soil<30%, humidity<40%,
temperature outside 15–32 C. Browser thresholds are local to that browser.

Hardware test commands **upload test firmware**; use only outside a running test:

```sh
"$HOME/.platformio/penv/bin/pio" test -e esp32dev -f test_dht_connection
"$HOME/.platformio/penv/bin/pio" test -e esp32dev -f test_atecc608a_connection
```

Add `--without-uploading --without-testing` for compile-only checks. Restore the
cloud firmware afterward. No hardware test was run by this implementation task.

## Local compatibility mode

The existing HTTP/Node-RED flow is retained for explicit local development.
Use `esp32dev` firmware, NVS `PROVISION` for Wi-Fi and an HTTP receiver URL, and
`EVE_TRANSPORT=http EVE_ALLOW_HTTP_POST=1 python3 server/app.py`. Import
`server/node-red-flow.json` if using Node-RED. This is not the cloud security demo;
cloud mode disables HTTP uploads so signatures cannot be bypassed.

Never commit passwords, `.env`, secrets headers, CSVs or Serial logs. Never burn
eFuses, enable flash encryption/secure boot, lock/provision the ATECC608A or replace
its key. Raw NVS dumps are disabled. Nothing is pushed to GitHub by the workflow.
