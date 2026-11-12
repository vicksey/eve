# EVE: Environmental Vitality Engine

CS 147 project, Group 27. An ESP32 plant monitor: soil moisture + temperature + humidity,
local alerts (red LED + OLED), and readings uploaded over Wi-Fi to a dashboard.

## Layout

| Path | What it is |
|---|---|
| `src/main.cpp` | Firmware: read sensors, check thresholds, show on OLED, POST to server |
| `include/iot_*.h` | Kit helpers copied from the labs (pins, OLED, Wi-Fi) |
| `include/secrets_example.h` | Copy to `include/secrets.h` and fill in (gitignored) |
| `server/app.py` | Minimal Flask server: stores readings in a CSV, shows a table |

## Setup

1. Open this folder in VS Code with PlatformIO.
2. Copy `include/secrets_example.h` to `include/secrets.h` and fill in Wi-Fi + `SERVER_URL`.
3. Build, upload, and open the Serial Monitor at 115200 baud.
4. (Optional) Run the server on a laptop on the same network:
   `pip install flask` then `python server/app.py`, and open http://localhost:5000.

## Wiring

| Part | Pin |
|---|---|
| Soil sensor AOUT | GPIO36 (VP). VCC to 3.3 V, GND to GND |
| BME280 SDA / SCL | GPIO21 / GPIO22, VCC to 3.3 V |
| SPI OLED | same as labs (CS 5, DC 16, RST 17, SCK 18, MOSI 23) |
| Alert LED | LED_1 (GPIO2, red) |

The firmware tries the BME280 at both 0x76 and 0x77. If the kit's BMP280 is also on the
bus at the same address, unplug it. Set `SOIL_SENSOR_CONNECTED = true` in `src/main.cpp`
once the soil sensor is wired.

## TODO

- Calibrate `SOIL_RAW_DRY` / `SOIL_RAW_WET` in `src/main.cpp`
- Per-plant thresholds set from the dashboard
- Email alerts in `server/app.py`
- Charts of history on the dashboard
- Buffer readings while Wi-Fi is down (72-hour run)
