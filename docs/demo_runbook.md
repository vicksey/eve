# CS147 final demo runbook

Complete [cloud setup](cloud_setup.md) first. This is a sequence of real demonstrations, not a claim that hardware tests have already passed. All commands below run from the repository root. Keep passwords and provisioning off the projected display.

## Before the panel (10–15 minutes)

1. Use the same tested wiring and stable USB power. Keep the ESP32 above soil and dry. Use the verified 2.4 GHz network.
2. Activate Python and check TLS/configuration:

   ```sh
   source .venv/bin/activate
   python3 tools/check_cloud.py --config
   python3 server/run_tests.py
   ```

3. Start the backend in terminal A:

   ```sh
   python3 server/app.py
   ```

4. Open terminal B for USB Serial:

   ```sh
   "$HOME/.platformio/penv/bin/pio" device monitor -b 115200 --eol LF
   ```

   Do not upload again during the presentation. Type `STATUS`. Check Wi-Fi, MQTT connected, correct CA, `signing ATECC608A`, NVS replay reservation `OK`, clock `ready`, and a queue that drains. Do not run `FORGET` during the demonstration.
5. Open **http://localhost:5000** (no `?demo`). Select the actual device ID. Show the readings table. Confirm plausible soil/temp/humidity, a verified signature, a `SAVED` backend log, and Serial `ACK backend stored sample ...`.
6. Keep the laptop on AC, lid open; optionally run `caffeinate -is` in terminal C. Stop old fake-data senders, local-mode servers, and unused monitors. Verify EMQX quota and exact ACK ACLs.

## 1. Show the live cloud path (60 seconds)

Explain: “ESP32 reads locally every two seconds, generates telemetry every thirty seconds, signs it, and sends it over TLS to EMQX. Python receives it from the cloud, verifies and saves it to CSV, then acknowledges storage. The existing browser dashboard polls Flask every five seconds.”

- Point out new device readings, `PUB`/`SIG` in Serial, `SAVED` in terminal A, then `ACK backend stored sample ...` in Serial.
- Open http://localhost:5000/api/status to show the backend broker connection and device status; this endpoint contains no credentials.
- In EMQX **Monitoring → Clients** (or the Clients list in the deployment), show distinct device and server clients. The laptop and board can use different internet networks.
- There is no public Flask service, paid VM or forwarded laptop port. The broker is the cloud component.

Expected: each new unique generation adds one CSV row and advances the device's per-boot sequence. A MQTT socket write or PUBACK by itself is not a storage acknowledgment.

## 2. Show dashboard and physical alerts (60–90 seconds)

- Remove **only the probe's sensing section** from moist soil into air/dry soil. Keep board power on. Watch the two-second OLED/LED response and, within the next thirty-second telemetry interval plus dashboard polling, the cloud dashboard's low-soil alert.
- Return the probe to moist soil; show recovery when the reading crosses the threshold.
- Calibrate `SOIL_RAW_DRY`/`SOIL_RAW_WET` before the panel if your actual raw measurements do not fit the provisional values. Do not pour water near electronics.
- Dashboard settings are saved in that browser only. For a dashboard-only alert check, set its soil threshold just above the current value. That does **not** change the board's local threshold; do not claim it controls the LED remotely. Defaults on both sides use soil <30%, humidity <40%, temperature outside 15–32 C.

## 3. Show TLS verification (30–60 seconds)

In Serial, enter:

```text
CA WRONG
STATUS
```

Expected: TLS reconnect fails; no unverified connection is established. The sensor task continues, the local alerts still work, and new telemetry is buffered. Then:

```text
CA GOOD
STATUS
```

Expected: verified TLS reconnects, the backlog is saved and acknowledged, and the queue drains. If the wrong-root demonstration unexpectedly succeeds, stop: recheck the deployment root and test CA. Never disable certificate checking to recover.

The separately repeatable laptop check is:

```sh
python3 tools/check_cloud.py
```

It tests actual deployment TLS 1.2 chain/hostname validation and wrong-CA rejection, without MQTT login or telemetry. Device TLS/SNI/clock behavior must still be observed on the physical ESP32.

## 4. Show NVS persistence (30–45 seconds)

1. Run `STATUS` and note that credentials are configured. No password is printed.
2. Ensure the queue is empty, then press EN/reset. **Do not type PROVISION**.
3. Show automatic Wi-Fi/MQTT reconnection and the next storage ACK using the same NVS credentials. `PUBKEY` should be unchanged, `boot_id` should change, per-boot `sequence` should restart, and persistent MQTT `seq` should advance into the next reserved block.
4. Explain that NVS is persistent but **not encrypted**. Physical USB/flash access and unauthenticated Serial are remaining risks on the university kit. Do not burn eFuses or enable secure boot/flash encryption.

Resetting loses queued RAM readings, so drain the queue first. Credentials and the separate replay-counter reservation survive. No raw NVS dump or password display is needed.

## 5. Show actual telemetry signature verification (60 seconds)

Before the panel, capture a short **real** device log after provisioning:

```sh
# Close the other Serial Monitor first; this creates a timestamped monitor log.
"$HOME/.platformio/penv/bin/pio" device monitor -b 115200 --eol LF -f log2file
```

Wait for boot's public key and at least one `PUB` followed by `SIG`, then Ctrl+C. Use the log filename PlatformIO prints; if necessary save those exact lines as private `serial.txt`. Do not capture provisioning or expose private `.env`/secrets files. Verify with the public key copied from trusted USB:

```sh
python3 tools/verify_signature.py --log serial.txt --tamper
```

If the saved log starts after the boot key, pass `--pubkey YOUR_128_HEX_PUBLIC_KEY` too. Expected: `VALID` for actual JSON/signature pairs and `MODIFIED message rejected: PASS` for the same signature over changed bytes. Appending whitespace deliberately changes the signed bytes even though the JSON value would parse the same.

Explain: the ATECC608A signs SHA-256 of the exact JSON with its existing P-256 private key; the private key never leaves slot 0. Backend trust comes from the USB-copied public key, never from the retained broker public-key topic.

Optional live security exercise, after privately configuring the separate restricted test account:

```sh
python3 tools/attack_demo.py --device eve-1
```

It captures a **signature-valid real pair** first, then sends unsigned, forged, modified and replayed messages. Invalid messages produce no storage ACK or CSV row. A replay of an already stored identical pair is logged as `DUPLICATE (not saved again)` and re-ACKed. This idempotent response is intentional: it recovers lost ACKs without accepting another record. An unknown old/out-of-order signed sequence is rejected. Never grant the test account ACK publishing.

## 6. Show recovery and backend-confirmed delivery (2 minutes)

**Backend outage, with Wi-Fi still on:**

1. Wait for queue zero; Ctrl+C terminal A only. Leave the ESP32 powered and its Serial Monitor open.
2. Wait about 65 seconds. Show sensors/OLED/LED continuing, `PUB`/`SIG` retries, and queued count increasing. There must be no `ACK backend stored` while storage is unavailable.
3. Restart `python3 server/app.py` in A. Expect pending records to verify/save/ACK in generation order, then queue zero. A lost response may print `DUPLICATE`; it must not add a second row.

**Network outage:**

1. Disconnect the **board's Wi-Fi network** or temporarily stop its hotspot/router while preserving USB power. Turning off only the laptop's Wi-Fi tests the backend connection, not the board's Wi-Fi.
2. Observe local sampling and alerts; telemetry generation and queue growth continue.
3. Restore the network. Expect Wi-Fi → verified TLS → signed retries → durable CSV → ACK → queue drain.
4. An abrupt board disconnect/power loss produces its retained Last Will (`online:false`) after broker failure detection, typically on the order of tens of seconds with the 20-second keepalive, not immediately. Restoring it publishes `online:true`. A power loss loses the RAM queue; use Wi-Fi interruption for the lossless recovery exercise.

The 2,880-slot buffer holds about 24 hours at thirty seconds per sample. If full, it **drops new generations**, increments `dropped`, and preserves existing unacknowledged records. This is explicit capacity loss, not successful delivery. Check `dropped == 0` for a successful demo.

## After the run: inspect the new recording

```sh
python3 server/reliability_report.py --csv server/demo_readings.csv --device eve-1
```

Use `--boot BOOT_ID` to isolate a session. Check unique samples, missing sequences, duplicates, drops and sensor validity. `sample_age_ms` is frozen at the first transmission attempt along with all signed bytes; time waiting for a later storage ACK is not added to it. The CSV receipt time reflects backend storage. The earlier 40.709-hour run is separate evidence, not qualification of this new firmware.

## Panel questions: every member should rehearse these

| Ask any member | A complete answer should include |
|---|---|
| Trace one reading | Sensor/ADC/DHT → 2 s local checks → 30 s queue → SHA-256/P-256 → MQTT/TLS → EMQX → Python verification → fsynced CSV → matching receipt → dequeue → browser poll |
| Why Wi-Fi? | Existing ESP32 2.4 GHz hardware/internet access, no LoRa gateway or cellular plan; antenna/soil attenuation, router dependency and power trade-offs |
| Why USB power? | Repeatable stable classroom supply; Wi-Fi/TLS and always-on OLED consume energy; no measured battery-life claim |
| What does TLS prove? | Broker certificate chain, hostname/SNI and validity dates; it does not by itself authenticate the sensor payload to the final receiver |
| Why the hardware signature? | Receiver verifies exact actual JSON against trusted per-device public key; a broker publisher cannot forge it without the hardware key |
| What does the ACK prove? | Backend verified and durably stored the identified payload; only server ACL may publish the digest-bound ACK; MQTT publish alone is insufficient |
| What survives failure? | CSV, credential NVS and replay reservations survive restart; RAM queue does not survive board reset; dedup survives backend restart |
| Why two sequence numbers? | `sequence` is contiguous within a boot for reliability analysis; NVS-reserved `seq` advances across boots for replay protection, with reservation gaps expected |
| Why not enable every security feature? | University-kit restrictions; no eFuse burning, flash encryption, secure boot, key replacement or chip locking; explain remaining physical-access risk |

Have each teammate answer every row aloud and operate at least one recovery/security demo. See [architecture and trade-offs](architecture.md) and [rubric coverage](rubric_coverage.md).
