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
| SPI OLED | same as labs (CS 5, DC 16, RST 17, SCK 18, MOSI 23) |
| Alert LED | LED_1 (GPIO2, red) |

GPIO27 is also the kit's buzzer pin, so don't wire the buzzer while the DHT11 is on it.
If the soil sensor is unplugged, set `SOIL_SENSOR_CONNECTED = false` in `src/main.cpp`.

## TODO

- Save per-plant thresholds on the server and have the ESP32 fetch them
- Email alerts in `server/app.py`
- Calibrate `SOIL_RAW_DRY` / `SOIL_RAW_WET` in `src/main.cpp`
- Buffer readings while Wi-Fi is down (72-hour run)
