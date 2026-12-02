# EVE: Environmental Vitality Engine

CS 147 project, Group 27. An ESP32 plant monitor: soil moisture + temperature + humidity,
local alerts (red LED + OLED), and readings uploaded over Wi-Fi to a dashboard.

## Merged working baseline

The default `esp32dev` firmware and server use the reliability-tested **local
HTTP/Node-RED** path. No cloud migration or broker connection is enabled by default.
The 2,880-sample buffer, boot IDs, per-boot sequence numbers, all health metrics,
ATECC608A self-test, sensor behavior, and reporting scripts are retained.

Main's compatible improvements are also kept: NVS Serial provisioning,
MQTT/TLS and ATECC608A telemetry signing (explicit opt-in only), server signature
and replay checks, stricter device IDs, and safe dashboard rendering.

The earlier physical run recorded **4,886 unique samples**, zero missing
sequences, one observed boot session (no observed restart), zero reported buffer
drops, and four duplicate deliveries. The stored first/last sample uptimes span
40.708 hours (the experiment was reported as 40.709 hours). These results describe
the earlier firmware, not a soak test of this merged build.

## Setup (once)

1. Install VS Code with the **PlatformIO** extension, and Python 3.
2. `pip install -r server/requirements.txt`.
3. Configure `DEVICE_ID` and `TEAM_ID` in `include/eve_config.h` (not secret).
4. Prefer **Serial/NVS provisioning**, which replaced `secrets_example.h` in main:
   upload, open the Serial Monitor at 115200 baud, press **EN**, and type
   `PROVISION` within 3 seconds. In the default local build, enter Wi-Fi
   SSID/password and `http://<laptop-ip>:1880/api/readings` for Node-RED (or port
   `5000` for direct Flask uploads). Use a **2.4 GHz** network.
5. For compatibility with the tested setup, an existing **gitignored**
   `include/secrets.h` still works as a local HTTP fallback. The restored
   `include/secrets_example.h` documents only this optional path. NVS Wi-Fi
   values and a saved NVS receiver URL take precedence. A legacy `DEVICE_ID`
   in that file is also respected. The MQTT build never includes this header.

Serial commands in the local baseline: `STATUS`, `PUBKEY`, `FORGET`, `HELP`, and
`PROVISION` (within 3 seconds of boot, or later if unconfigured). Password prompts
are masked. `FORGET` clears NVS credentials and disables the file fallback, so it
does not silently reload credentials on restart; it does not erase the separate
MQTT replay counter. NVS is not encrypted. Do not run provisioning or hardware
erasure commands during a reliability run.

## Run

**Device:** plug in the ESP32, then in PlatformIO click **Upload** and open the **Serial Monitor**
(115200 baud). You should see a reading every 2 s, also shown on the OLED.

**Server + dashboard:** `python server/app.py`, then open http://localhost:5000.
The ESP32 sends a reading every 30 s; it's saved to `server/readings.csv` and shows up on the dashboard.

Flask creates `server/readings.csv` with a header on startup. If an existing
header needs new health/security columns, it expands the schema atomically while
preserving every original cell and unknown column; failed replacement leaves the
original intact. The merge verification itself uses temporary CSVs and does not
rewrite the reliability recordings. Each successful
`POST /api/readings` is written to disk before the server replies `200 OK`, and
the terminal prints `Saved reading to ...`. The dashboard reads that same CSV
through `GET /api/readings` and polls for updates every 5 s. You can inspect
http://localhost:5000/api/readings directly; `[]` means no readings have arrived.
The file persists when Flask restarts.

With the optional file fallback, `WIFI_SSID` and `WIFI_PASSWORD` configure Wi-Fi,
and `SERVER_URL` selects the receiver. Re-upload after editing them. With NVS,
use `PROVISION` to change the stored values instead. The ESP32 and laptop must
use the same reachable network for local uploads. Update the receiver URL if
the laptop's IP changes.

To verify CSV persistence and the dashboard API using temporary test files:

```sh
python3 server/run_tests.py
```

**No board?**
- `python server/fake_esp32.py` (second terminal) sends made-up readings to the server.
  Options: `--device eve-2`, `--soil`, `--interval 2`.
- http://localhost:5000/?demo shows fake data without the server's data at all (for styling work).

> If uploads fail (`-> -1` in the Serial Monitor): laptop and ESP32 must be on the same network,
> allow Python through the Windows firewall, and check the laptop IP hasn't changed.

## 24-hour soil reliability test with Node-RED

The existing gitignored `include/secrets.h` retains the tested local setup,
unless credentials have been provisioned into NVS.
Use a **2.4 GHz** network. If the laptop's IP changes, update the provisioned
receiver URL (or update `SERVER_URL` and re-upload for the file fallback); a DHCP reservation on the router can keep the address stable.
Never commit `secrets.h` or `server/.env`.

1. Put **only the probe's sensing section** in soil, below its marked insertion
   line. Keep the ESP32, sensor electronics, DHT11, and connections dry and above
   the soil. Give the ESP32 steady USB power for the whole test.
2. Start the CSV server: `python3 server/app.py`.
3. Start `node-red`. Open http://localhost:1880, choose **Import**, select
   `server/node-red-flow.json`, then **Deploy**. It uses only built-in nodes.
   The path is ESP32 → Node-RED port 1880 → Flask port 5000 → CSV. Node-RED only
   returns success after Flask has saved the row; failures tell the ESP32 to retry.
4. Upload the firmware with PlatformIO's **Upload**, or
   `pio run -e esp32dev -t upload`, then open the Serial Monitor at 115200 baud.
   Check for a connected IP, plausible `soilRaw`/temperature/humidity values,
   and `POST ... -> 200`. Note the **Boot ID** to identify this test later.
5. Open http://localhost:5000. Confirm real readings arrive (do not use `?demo`
   or run `fake_esp32.py` during the test). Node-RED's debug sidebar shows incoming
   samples; a debug entry alone does not prove a row reached the CSV.
6. Leave the server, Node-RED, Wi-Fi, and USB power running for **at least
   24 hours after the first successful upload**. On this Mac you can run
   `caffeinate -is` in another terminal to prevent idle sleep while plugged in;
   keep the lid open. Stop it with Ctrl+C afterward. Verify the final sample has
   arrived and the upload queue has drained before unplugging the board.
7. Generate a report (substitute the Boot ID printed at startup):

   ```sh
   python3 server/reliability_report.py --device YOUR_DEVICE_ID --boot YOUR_BOOT_ID
   ```

   Use the ID of the recorded device (`eve-27` for the preserved run).
   Omit `--boot` to see all recorded sessions and spot restarts. Inspect
   `server/readings.csv` for the raw data. About 2,880 intervals (2,881 samples
   including the endpoints) cover 24 hours at the nominal 30-second interval;
   check the report's **observed sample span**, since network requests can delay
   the loop slightly. The report shows gaps, duplicate deliveries, sensor validity,
   upload delays, and reported buffer drops; it does not automatically certify a pass.

The firmware reads sensors approximately every 2 seconds and queues one sample
every 30 seconds, plus one at startup. It retries failed uploads and reconnects
Wi-Fi in the background. A 2,880-sample RAM buffer holds about 24 hours of
network downtime; when full it drops the oldest sample and increments `dropped`.
**Queued samples are lost on power loss/reset.** `boot_id` changes on restart;
`sequence` and `uptime_ms` identify sample order within that boot. CSV `time` is
the server's receipt time, while `sample_age_ms` measures time waiting before
the HTTP attempt. Buffered uploads therefore appear together on the dashboard.
An upload whose response is lost can be delivered twice; the report counts
unique `(boot_id, sequence)` samples separately from duplicate CSV rows.

`SOIL_RAW_DRY = 3000` / `SOIL_RAW_WET = 1300` are provisional calibration values.
Check them against your actual probe before treating the percentage as accurate;
the raw ADC measurement is also saved for later analysis.

## Test the temperature sensor connection

Connect the ESP32 over USB and wire the DHT11 as listed below. Close any Serial
Monitor, then run this in a PlatformIO terminal:

```sh
pio test -e esp32dev -f test_dht_connection
```

This uploads a standalone hardware test (no Wi-Fi or OLED required). It tries up
to three times, two seconds apart, to read temperature and humidity from the
DHT11 on GPIO27. `PASSED` means the sensor responded with valid data; `FAILED`
means it did not respond successfully, so check power, ground, the data wire,
and the pull-up resistor for a bare sensor. Disconnect any buzzer from GPIO27.
The test prints the readings or wiring checks at 115200 baud.

To compile the test without uploading or running it:

```sh
pio test -e esp32dev -f test_dht_connection --without-uploading --without-testing
```

After testing, restore the plant monitor firmware with `pio run -e esp32dev -t upload`.

## Check the ATECC608A (Lab 6)

The ATECC608A is the kit's cryptographic secure element. EVE checks it once at
startup using the same SparkFun library version and Part C checks as the completed
Lab 6: wake the chip at I2C address `0x60`, read its configuration, print its serial
number and config/data/slot 0 lock status, and compute the public key from the
existing slot 0 private key if the config and data/OTP zones are locked.
EVE then hashes the test message `EVE ATECC608A startup self-test` with SHA-256
on the ESP32 and asks the ATECC608A to sign that digest with its existing slot 0
private key. The ESP32 independently verifies the ECDSA P-256 signature using the
public key, then checks that changing the digest makes verification fail.
The test message, digest, public key, and signature print in the Serial Monitor;
the private key stays inside the chip.

Upload EVE, open the Serial Monitor at 115200 baud, and press the board's reset
button to see the startup check:

```sh
pio run -e esp32dev -t upload
pio device monitor -b 115200
```

On working, provisioned hardware, expect these result lines (these are examples,
not results captured from a board):

```text
Signature verified on ESP32: PASS
Tampered digest rejected: PASS
ATECC608A crypto self-test: PASS (private key stays inside chip)
ATECC608A OK: configuration, slot 0 key, and cryptography checked.
```

This check does not provision or lock the chip, replace keys, or sign EVE's HTTP
readings. This is a local startup self-test; the server does not authenticate sensor
uploads using ATECC signatures. Missing hardware, unlocked configuration, a failed
sign/verify test, or an unreadable slot 0 key prints a diagnostic and briefly shows
an OLED warning; plant monitoring continues.
For an unprovisioned chip, ask a TA as in Lab 6.

Wire VCC to 3V3, GND to GND, SDA to GPIO21, and SCL to GPIO22 (or use the Qwiic
connection). I2C runs at 100 kHz for the secure element's wake-up pulse.

To run just this hardware check, close the Serial Monitor and use:

```sh
pio test -e esp32dev -f test_atecc608a_connection
```

To compile without uploading or running against a board:

```sh
pio test -e esp32dev -f test_atecc608a_connection --without-uploading --without-testing
```

Restore EVE afterward with `pio run -e esp32dev -t upload`.

## Retained Lab 6 security support (inactive by default)

The existing MQTT implementation from main is available in the explicit
`esp32dev-mqtt` build; the default environment remains `esp32dev`. Both share the
same sensor, queue, boot ID, and health payload code. No broker configuration,
provisioning, firmware upload, attack demo, or cloud connection is performed by
building or testing this repository.

- `include/iot_credentials.h` retains main's Preferences/NVS keys and provisioning;
  the MQTT build prompts for the broker host, port, username, and password.
- `include/iot_mqtt.h` retains verified TLS root CAs, `CA WRONG` / `CA GOOD`,
  slot 0 signatures over the exact JSON bytes, public-key reporting, and
  NVS-reserved replay sequence blocks. The reliability `sequence` resets per
  boot; MQTT `seq` is separate and persists across reboots. Do not conflate them.
- `server/app.py` retains pairing telemetry/signatures, trusted-key validation,
  replay rejection across server restarts, and signature status in the API.
  `server/.env.example` documents `EVE_TRANSPORT=http`, the default. Only an
  explicit `EVE_TRANSPORT=mqtt` starts the existing subscriber; merely setting
  a broker hostname does not activate it. In MQTT mode HTTP uploads are disabled
  by default and the dashboard binds to loopback. Local mode permits HTTP uploads
  and binds to the LAN for direct ESP32 uploads; set `EVE_HTTP_HOST=127.0.0.1`
  when only Node-RED on the same machine needs access.
- The dashboard retains safe rendering of device IDs and the Signature column.
  A local HTTP upload is **not** an authenticated ATECC608A telemetry message;
  the startup chip self-test does not authenticate HTTP readings.
- `certs/`, generated `include/iot_ca_certs.h`, `tools/make_ca_header.py`,
  `tools/verify_signature.py`, `tools/check_secrets.sh`, `tools/attack_demo.py`,
  `tools/efuse_and_nvs.sh`, and `docs/device_sheet.md` are preserved.
  The device sheet describes the optional Lab 6 transport.

The MQTT path has **not** inherited the earlier run's reliability qualification.
Its PubSubClient QoS 0 publish result confirms a socket write, **not** server CSV
storage. An end-to-end acknowledgment design and a new hardware soak test remain
future cloud work. RAM buffering also cannot survive a reset in either build.
TLS certificate verification remains enabled; NVS is unencrypted and the USB
Serial console is unauthenticated. Nothing provisions/locks the secure element,
burns eFuses, enables flash encryption, or enables secure boot.

The shipped broker root is ISRG Root X1. `tools/make_ca_header.py` can regenerate
it from public PEMs for another broker; verify issuer and fingerprint first.
`tools/verify_signature.py --log serial.txt` verifies saved MQTT PUB/SIG pairs.
Only public keys copied from a trusted source belong in `EVE_DEVICE_PUBKEYS`;
a broker-published public key does not establish trust. After an intentional
flash erase, preserve all CSV recordings and provision a new device identity
rather than deleting history to reset replay protection.

## Brownout detection

EVE **disables brownout detection** at the start of `setup()` with
`WRITE_PERI_REG(RTC_CNTL_BROWN_OUT_REG, 0)`, before initializing peripherals or Wi-Fi.
The framework still enables detection during boot before `setup()` runs.

## Layout

| Path | What it is |
|---|---|
| `src/main.cpp` | Firmware: read sensors, check thresholds, show on OLED, POST to server |
| `include/iot_*.h` | Pins, OLED, Wi-Fi, NVS provisioning, secure-element self-test, optional MQTT transport |
| `include/eve_config.h` | Non-secret team/device settings |
| `server/reliability_report.py` | Read-only reliability report over saved CSV data |
| `server/node-red-flow.json` | Importable local HTTP → persistent CSV flow |
| `server/app.py` | Flask server: saves readings to a CSV, serves the dashboard + `/api/readings`, `/api/devices` |
| `server/fake_esp32.py` | Sends fake readings, for testing without the board |
| `server/dashboard/` | Dashboard: `index.html`, `css/`, `js/` (`components/` has one file per section) |

## Wiring

| Part | Pin |
|---|---|
| Capacitive soil sensor | AOUT to D35 (GPIO35), VCC to 3V3, GND to GND |
| DHT11 (temp + humidity) | DATA to GPIO27, VCC to 3V3, GND to GND. Bare 4-pin sensor: 4.7k-10k pull-up from DATA to 3V3, pin 3 unused |
| ATECC608A (Lab 6 secure element) | SDA to GPIO21, SCL to GPIO22, VCC to 3V3, GND to GND; I2C `0x60` |
| SPI OLED | same as labs (CS 5, DC 16, RST 17, SCK 18, MOSI 23) |
| Alert LED | LED_1 (GPIO2, red) |

GPIO27 is also the kit's buzzer pin, so don't wire the buzzer while the DHT11 is on it.
If the soil sensor is unplugged, set `SOIL_SENSOR_CONNECTED = false` in `src/main.cpp`.

## TODO

- Save per-plant thresholds on the server and have the ESP32 fetch them
- Email alerts in `server/app.py`
- Calibrate `SOIL_RAW_DRY` / `SOIL_RAW_WET` in `src/main.cpp`
- Persist the upload buffer across power loss if longer unattended runs need it
- End-to-end storage acknowledgments and a fresh hardware soak test before cloud migration
- Dashboard login + HTTPS before exposing it beyond the local network
