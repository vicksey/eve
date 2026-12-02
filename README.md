# EVE: Environmental Vitality Engine

CS 147 project, Group 27. An ESP32 plant monitor: soil moisture + temperature + humidity,
local alerts (red LED + OLED), and signed readings sent over MQTT/TLS to our Lab 6 cloud broker,
then to a live dashboard.

```
ESP32 (+ ATECC608A) --Wi-Fi--> router --MQTT over TLS :8883--> cloud broker --MQTT over TLS--> server/app.py --> dashboard
```

The board and the laptop only connect *outward* to the broker, so they can be on different networks.

## Security (Lab 6)

| Mitigation | Where | How to show it |
|---|---|---|
| TLS with the broker certificate verified against our root CA | `net.setCACert()` in `src/main.cpp`, roots in `include/iot_ca_certs.h` | Serial: `MQTT: connected over TLS, broker certificate verified`; type `CA WRONG` (TLS error -9984), then `CA GOOD` |
| No credentials in the code: typed once over Serial, stored in NVS | `runProvisioning()` / `loadCreds()` | `PROVISION` prompt; `bash tools/check_secrets.sh` |
| Every reading signed by the ATECC608A (key never leaves the chip) | `initSecureElement()` / `signPayload()` | Public key at boot; `python3 tools/verify_signature.py --log serial.txt` |
| Server accepts only validly signed, non-replayed readings | `ReadingIntake` in `server/app.py` | Server log `SAVED ... signature valid`; `python3 tools/attack_demo.py` shows forged/replayed readings REJECTED |
| Flash encryption / secure boot: explained, **not** enabled (kit boards) | — | `bash tools/efuse_and_nvs.sh summary <port>` |

Known limits: NVS isn't encrypted (`bash tools/efuse_and_nvs.sh nvs <port>` shows it), the Serial
console is unauthenticated, USB flashing is unsigned, and the dashboard has no login (it only
listens on this machine by default).

**Kit rules:** never run `espefuse.py burn_*`, never enable flash encryption or secure boot, and
never write or lock the ATECC608A. Type `FORGET` before returning the kit.

## Setup (once)

1. Install VS Code with the **PlatformIO** extension, and Python 3.
2. `pip install -r server/requirements.txt`
3. **Broker root CA.** `include/iot_ca_certs.h` ships with **ISRG Root X1** (HiveMQ Cloud).
   On **EMQX Serverless** (DigiCert Global Root CA), run:
   ```sh
   curl -o certs/broker_root.pem https://assets.emqx.com/data/emqxsl-ca.crt
   python3 tools/make_ca_header.py --name "DigiCert Global Root CA"
   ```
   Check the printed subject/fingerprint against the last issuer from
   `openssl s_client -connect <broker>:8883 -servername <broker> -showcerts </dev/null`.
4. **Firmware settings** (not secret): `TEAM_ID` and `DEVICE_ID` in `include/eve_config.h`.
5. **Wiring:** plug the ATECC608A Qwiic breakout into the I²C bus (see Wiring). No other changes.
6. **Upload** (PlatformIO: Upload), open the **Serial Monitor** (115200), press **EN**, and type
   `PROVISION` within 3 s. Enter the Wi-Fi SSID/password (2.4 GHz; eduroam won't work), the broker
   host, port 8883, and this device's own MQTT username/password. They're saved in NVS.
   Never show this on screen.
7. Copy the **Device public key** printed at boot.
8. **Server:** `cp server/.env.example server/.env` and fill in the broker host, a *separate*
   server credential, `EVE_TEAM_ID`, and `EVE_DEVICE_PUBKEYS=eve-1=<the public key>`.
   `server/.env` is gitignored.

## Run

**Device:** after provisioning it connects by itself. Serial commands: `STATUS`, `PUBKEY`,
`CA WRONG`, `CA GOOD`, `FORGET`, `HELP` (`PROVISION` within 3 s of boot).
Each reading every 30 s prints a `PUB` line (the exact JSON) and a `SIG` line (the signature).

**Server + dashboard:** `python server/app.py`, then open http://localhost:5000.
The server prints `MQTT: connected ... over TLS` and one `SAVED` / `REJECTED` line per reading.
Readings go to `server/readings.csv` (with `seq` and `verified` columns); the dashboard polls
every 5 s and its table shows ✓ for verified readings.

**Verify signatures yourself:** save the Serial output to `serial.txt`
(`pio device monitor -f log2file`), then `python3 tools/verify_signature.py --log serial.txt`.

**No board?**
- http://localhost:5000/?demo shows fake data without the server's data at all (for styling work).
- `python server/fake_esp32.py` posts fake readings over HTTP: dev mode only (no `EVE_MQTT_HOST`,
  or `EVE_ALLOW_HTTP_POST=1`).

**Tests:** `python3 -m unittest discover -s server -p 'test_*.py'`

> Board says `MQTT: failed, state -2` with a TLS error: wrong root CA for your broker (see Setup 3).
> `state -2` without a TLS error: network blocks port 8883 or the host is wrong (`STATUS`, re-`PROVISION`).
> `state 4/5`: wrong MQTT username/password, or no permission for `iot/<TEAM_ID>/#` in the broker console.
> Server rejects everything as `replay` after you erased the board's flash: the seq counter restarted;
> move `server/readings.csv` aside.

## Test the temperature sensor connection

```sh
pio test -e esp32dev -f test_dht_connection
```

A standalone hardware test (no Wi-Fi or OLED). It tries up to three times, two seconds apart, to
read the DHT11 on GPIO27. `PASSED` = valid data; `FAILED` = check power, ground, the data wire, and
the pull-up resistor for a bare sensor. Disconnect any buzzer from GPIO27. Afterwards restore the
firmware with `pio run -e esp32dev -t upload`.

## Layout

| Path | What it is |
|---|---|
| `src/main.cpp` | Firmware: sensors, local alerts, NVS credentials, MQTT/TLS, ATECC608A signing, Serial commands |
| `include/eve_config.h` | Non-secret settings: `TEAM_ID`, `DEVICE_ID` |
| `include/iot_ca_certs.h` | Generated root CA certificates (public) |
| `include/iot_*.h` | Kit helpers from the labs (pins, OLED, Wi-Fi) |
| `certs/` | Root CA PEMs: broker root (also used by the server) and the "wrong" root for `CA WRONG` |
| `server/app.py` | Flask server: MQTT subscriber (signature + replay checks), CSV storage, dashboard + API |
| `server/dashboard/` | Dashboard: `index.html`, `css/`, `js/` (`components/` has one file per section) |
| `tools/` | `make_ca_header.py`, `check_secrets.sh`, `verify_signature.py`, `attack_demo.py`, `efuse_and_nvs.sh` |
| `docs/device_sheet.md` | Lab 6 one-page "How to talk to our device" sheet |

## Wiring

| Part | Pin |
|---|---|
| Capacitive soil sensor | AOUT to D35 (GPIO35), VCC to 3V3, GND to GND |
| DHT11 (temp + humidity) | DATA to GPIO27, VCC to 3V3, GND to GND. Bare 4-pin sensor: 4.7k-10k pull-up from DATA to 3V3, pin 3 unused |
| ATECC608A (Qwiic) | I²C: SDA D21, SCL D22, 3V3, GND. Address 0x60, bus at 100 kHz |
| SPI OLED | same as labs (CS 5, DC 16, RST 17, SCK 18, MOSI 23) |
| Alert LED | LED_1 (GPIO2, red) |

GPIO27 is also the kit's buzzer pin, so don't wire the buzzer while the DHT11 is on it.
If the soil sensor is unplugged, set `SOIL_SENSOR_CONNECTED = false` in `src/main.cpp`.

## TODO

- Save per-plant thresholds on the server and have the ESP32 fetch them
- Email alerts in `server/app.py`
- Calibrate `SOIL_RAW_DRY` / `SOIL_RAW_WET` in `src/main.cpp`
- Buffer readings while offline (72-hour run)
- Dashboard login + HTTPS before exposing it beyond this machine
