# How to talk to our device (Lab 6 one-page sheet)

No passwords on this sheet. This sheet documents main's retained, optional Lab 6
MQTT transport (`esp32dev-mqtt`). The merged default is local HTTP/Node-RED;
see README.md. The cloud path has not yet been reliability-qualified.

**Team and device:** CS 147 Group 27, team ID `T27` (check `include/eve_config.h`). EVE plant monitor:
soil moisture (capacitive sensor, GPIO35), temperature and humidity (DHT11, GPIO27), red alert LED
and OLED. Device ID `eve-1`.

**Network:** Wi-Fi, 2.4 GHz WPA2-Personal (a team member's home network or a phone hotspot).
Broker: **[EMQX Serverless / HiveMQ Cloud host]**, port **8883**, TLS **on**. The device verifies the
broker against **[ISRG Root X1 / DigiCert Global Root CA]** and checks the host name.

**Topics** (all under `iot/T27/`):

| Topic | Direction | Payload example | Retained |
|---|---|---|---|
| `iot/T27/telemetry` | device publishes; server subscribes | `{"seq":12,"device":"eve-1","soil_raw":2140,"soil_pct":50,"temp_c":22.0,"humidity":48.0,"rssi":-61,"uptime_s":130}` | no |
| `iot/T27/telemetry/sig` | device publishes; server subscribes | `{"device":"eve-1","seq":12,"sig":"<128 hex: r then s>"}` | no |
| `iot/T27/pubkey` | device publishes | `<128 hex: P-256 X then Y>` | yes |

The device subscribes to nothing.

**Commands it accepts:** none over MQTT. Over the USB Serial console (115200 baud): `STATUS`,
`PUBKEY`, `CA WRONG`, `CA GOOD`, `FORGET`, `HELP`, and `PROVISION` (within 3 s of boot, or any time
if no credentials are stored). No BLE. No HTTP on the device.

**What is authenticated:**
- Broker login: per-device MQTT username and password (stored in NVS).
- Server certificate: checked by the device (root CA above) and by our server.
- Message signatures: every reading is signed by the ATECC608A (slot 0, P-256). The public key is
  printed on the Serial console at boot; our server trusts only that key (copied in person), not the
  one on the broker. The server rejects bad signatures and readings whose `seq` is not newer than the
  last one saved.

**What is NOT authenticated:** the USB Serial console (anyone with the board can run every command,
including `PROVISION` and `FORGET`); the local dashboard (no login, plain HTTP, listens on the
laptop only).

**Physical interfaces:** micro-USB (serial console and flashing), BOOT and EN buttons, all header
pins exposed, Qwiic I²C port with the ATECC608A.

**How it is updated:** USB flashing with PlatformIO only. No OTA. Firmware images are not signed
(no secure boot: kit boards must not have eFuses burned).

**Known weak spots (what we'd attack first):**
1. Dump NVS over USB (`read_flash 0x9000 0x5000`) to read the Wi-Fi and broker passwords. NVS is
   not encrypted (no flash encryption).
2. Use the unauthenticated Serial console to `FORGET` or re-`PROVISION` the board onto your own broker.
3. Flash your own firmware over USB (no secure boot).
4. With a broker credential that can publish to `iot/T27/#`: replay or forge readings. Our server
   should reject them (`tools/attack_demo.py`), the shared RAM queue buffers 2,880 samples while offline, but resets lose queued samples
   and a QoS 0 publish does not confirm server storage.
