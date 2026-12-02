# EVE: Environmental Vitality Engine

CS 147 project, Group 27. An ESP32 plant monitor: soil moisture + temperature + humidity,
local alerts (red LED + OLED), and readings uploaded over Wi-Fi to a dashboard.

## Setup (once)

1. Install VS Code with the **PlatformIO** extension, and Python 3.
2. Copy `include/secrets_example.h` to `include/secrets.h` (gitignored) and fill in:
   - `WIFI_SSID` / `WIFI_PASSWORD`: a **2.4 GHz** network (a phone hotspot works; eduroam doesn't)
   - `SERVER_URL`: `"http://<laptop-ip>:5000/api/readings"`, or `""` to skip Wi-Fi
   - `DEVICE_ID`: `"eve-1"`, `"eve-2"`, ... (one per board)
3. `pip install flask`

## Run

**Device:** plug in the ESP32, then in PlatformIO click **Upload** and open the **Serial Monitor**
(115200 baud). You should see a reading every 2 s, also shown on the OLED.

**Server + dashboard:** `python server/app.py`, then open http://localhost:5000.
The ESP32 sends a reading every 30 s; it's saved to `server/readings.csv` and shows up on the dashboard.

Flask creates `server/readings.csv` with a header on startup. Each successful
`POST /api/readings` is written to disk before the server replies `200 OK`, and
the terminal prints `Saved reading to ...`. The dashboard reads that same CSV
through `GET /api/readings` and polls for updates every 5 s. You can inspect
http://localhost:5000/api/readings directly; `[]` means no readings have arrived.
The file persists when Flask restarts.

`WIFI_SSID` is your Wi-Fi network's name and `WIFI_PASSWORD` is its password.
Replace both placeholders in `include/secrets.h` and upload the firmware after
saving. The ESP32 and laptop must use the same reachable network. If you switch
to a phone hotspot, update `SERVER_URL` to the laptop's new IP on that hotspot.

To verify CSV persistence and the dashboard API using temporary test files:

```sh
python3 -m unittest discover -s server -p 'test_*.py'
```

**No board?**
- `python server/fake_esp32.py` (second terminal) sends made-up readings to the server.
  Options: `--device eve-2`, `--soil`, `--interval 2`.
- http://localhost:5000/?demo shows fake data without the server's data at all (for styling work).

> If uploads fail (`-> -1` in the Serial Monitor): laptop and ESP32 must be on the same network,
> allow Python through the Windows firewall, and check the laptop IP hasn't changed.

## 24-hour soil reliability test with Node-RED

The local, gitignored `include/secrets.h` is configured for the home Wi-Fi and
`http://192.168.0.183:1880/api/readings` (this laptop's address when configured).
Use a **2.4 GHz** network. If the laptop's IP changes, update `SERVER_URL` and
upload again; a DHCP reservation on the router can keep the address stable.
Never commit `secrets.h`.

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
   python3 server/reliability_report.py --device eve-1 --boot YOUR_BOOT_ID
   ```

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

## Brownout detection

EVE **disables brownout detection** at the start of `setup()` with
`WRITE_PERI_REG(RTC_CNTL_BROWN_OUT_REG, 0)`, before initializing peripherals or Wi-Fi.
The framework still enables detection during boot before `setup()` runs.

## Layout

| Path | What it is |
|---|---|
| `src/main.cpp` | Firmware: read sensors, check thresholds, show on OLED, POST to server |
| `include/iot_*.h` | Kit helpers copied from the labs (pins, OLED, Wi-Fi) |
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
