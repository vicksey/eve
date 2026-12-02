# EMQX Cloud setup and first live reading

Run commands from the EVE repository root. This guide targets your Mac and the existing ESP32 wiring. Do the credential entry privately before the panel. No paid web hosting, cloud VM, Node-RED, port forwarding, or public Flask endpoint is required: Python runs on your laptop and subscribes to the cloud broker.

## 1. Check your deployment

1. Sign in to [EMQX Cloud Console](https://cloud.emqx.com/console/).
2. Open **Deployments** and select your existing deployment with hostname **o309d1ef.ala.us-east-1.emqxsl.com**. Do not create a second deployment.
3. Open **Overview**. Confirm **Running** and copy the connection address. MQTT TLS uses **8883**; do not enter `mqtts://`, a path, or an IP address in the firmware hostname field.
4. For a Serverless deployment, keep **Spend Limit = 0**, using the free quota only. Check its usage before the demo. If quota is exhausted, wait for reset rather than enabling paid usage. See [EMQX deployment creation](https://docs.emqx.com/en/cloud/latest/create/serverless.html) and [quota behavior](https://docs.emqx.com/en/cloud/latest/faq/deploy.html).

The existing hostname passed real chain/hostname verification on port 8883 during implementation. Its leaf certificate then expired January 12, 2027; recheck before presenting. This check did **not** log in to MQTT or validate your account ACLs.

## 2. Create two separate MQTT logins

Within the deployment, choose **Access Control → Authentication** (some consoles label it **Client Authentication**). Click **Add**, enter each username and a separate strong password, then **Confirm**:

| Username | Used by | Password entry |
|---|---|---|
| `eve-device` | ESP32 | Private Serial `PROVISION` prompts |
| `eve-server` | Laptop Python subscriber | Masked `tools/configure_server.py` prompt |
| `eve-demo-test` (optional) | Security attack demonstration only | Private `EVE_ATTACK_USER` / `EVE_ATTACK_PASS` settings |

Do not reuse the EMQX website login as a device credential. Do not put passwords in commands, screenshots, chat, or tracked files. Refer to [EMQX default authentication](https://docs.emqx.com/en/cloud/latest/deployments/default_auth.html).

## 3. Set exact topic permissions

These names assume **TEAM_ID = T27**, **DEVICE_ID = eve-1**, as in `include/eve_config.h`. If you change either, substitute it consistently in every topic, public-key mapping, and command below. The earlier reliability file used `eve-27`; it remains a separate, untouched recording.

Open **Access Control → Authorization** / **Client Authorization**. Under **Username**, click **Add** for each row below. Enter the username, literal Topic, Action, and **Permission = Allow**, then **Confirm**. Topics are case-sensitive; create one rule per row.

| Username | Topic | Action |
|---|---|---|
| `eve-device` | `iot/T27/telemetry` | Publish |
| `eve-device` | `iot/T27/telemetry/sig` | Publish |
| `eve-device` | `iot/T27/pubkey` | Publish |
| `eve-device` | `iot/T27/status/eve-1` | Publish |
| `eve-device` | `iot/T27/ack/eve-1` | Subscribe |
| `eve-server` | `iot/T27/telemetry` | Subscribe |
| `eve-server` | `iot/T27/telemetry/sig` | Subscribe |
| `eve-server` | `iot/T27/pubkey` | Subscribe |
| `eve-server` | `iot/T27/status/+` | Subscribe |
| `eve-server` | `iot/T27/ack/eve-1` | Publish |
| `eve-server` | `iot/T27/server/status` | Publish |

For the optional `eve-demo-test` account, allow **Publish and Subscribe** only on `iot/T27/telemetry` and `iot/T27/telemetry/sig`. Never grant it ACK publishing. Without running that demo, omit this account entirely.

Now select **All Users → Add**. Enter **Topic `#`**, **Action Publish and Subscribe**, **Permission Deny**, and confirm. Remove any existing broad allow rule that would defeat the restriction. Serverless uses this deny-all fallback; its whitelist-mode switch may not be available. User-specific rules are evaluated before the All Users fallback. This follows [EMQX authorization rules](https://docs.emqx.com/en/cloud/latest/deployments/default_authz.html).

Only the backend account may publish storage ACKs. If the ESP32 or test account can publish ACKs, it can forge delivery confirmations. Check these ACLs in rehearsal; code cannot inspect your console account configuration. Never give any account unrestricted `iot/T27/#` publishing.

## 4. Install Python dependencies and check the broker CA

```sh
cd /Users/macbook/eve
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r server/requirements.txt
python3 tools/check_cloud.py
```

Expected: actual broker chain **and hostname** verified over **TLS 1.2**, then wrong CA rejected. The command neither sends credentials nor publishes telemetry. TLS 1.2 is forced to match the ESP32 framework, even if the broker also offers TLS 1.3.

`certs/broker_root.pem` is the deployment-verified **DigiCert Global Root G2** from EMQX's public CA download. Its SHA-256 fingerprint is:

```text
CB:3C:CB:B7:60:31:E5:E0:13:8F:8D:D3:9A:23:F9:DE:47:FF:C3:5E:43:C1:14:4C:EA:27:D4:6A:5A:B1:CB:5F
```

If EMQX rotates its CA, download **Overview → CA Certificate**, save it as `certs/broker_root.pem`, and rerun `python3 tools/check_cloud.py`. Only after validation run `python3 tools/make_ca_header.py`, compile and upload again. Keep `certs/wrong_root.pem` as an unrelated root. Never fix a TLS failure by turning verification off. The Python and ESP32 clients both use the deployment DNS hostname for certificate validation/SNI. See [EMQX ESP32 connection guidance](https://docs.emqx.com/en/cloud/latest/connect_to_deployments/esp32.html).

## 5. Compile, upload and provision the ESP32

The hardware connections remain unchanged: soil ADC GPIO35, DHT11 GPIO27, ATECC608A SDA21/SCL22, SPI OLED, red LED GPIO2. Keep the ESP32 and sensor electronics dry; insert only the probe's marked sensing section in soil. Do not attach the buzzer to GPIO27.

1. Plug the board into USB. Close old Serial Monitors before uploading.
2. Compile and upload the **cloud** environment:

   ```sh
   "$HOME/.platformio/penv/bin/pio" run -e esp32dev-mqtt
   "$HOME/.platformio/penv/bin/pio" run -e esp32dev-mqtt -t upload
   "$HOME/.platformio/penv/bin/pio" device monitor -b 115200 --eol LF
   ```

   In VS Code, the same operations are under PlatformIO → `esp32dev-mqtt` → Upload/Monitor. If PlatformIO is installed elsewhere, use its terminal's `pio` command instead.
3. Press **EN/reset**, immediately type `PROVISION`, and press Enter within three seconds. Enter each prompted line:

   | Prompt | Enter |
   |---|---|
   | Wi-Fi SSID | Your 2.4 GHz WPA2-Personal network name |
   | Wi-Fi password | Your password, masked |
   | Broker host | `o309d1ef.ala.us-east-1.emqxsl.com` (Enter accepts the displayed default) |
   | Broker TLS port | `8883` |
   | MQTT username | `eve-device` (masked) |
   | MQTT password | That account's password, masked |

4. Wait for **Saved and read back from NVS. Restarting...**. If saving fails, provision again. Both supported build environments use Preferences/NVS and exclude `include/secrets.h` from compilation; that private legacy file is left unchanged.
5. Expect the ATECC608A self-test to pass, followed by **Device public key (P-256, X||Y, slot 0)** and one 128-hex line. Copy that **public** key. `PUBKEY` prints it again; never copy anything from the broker as a trust anchor.
6. Expect SNTP clock synchronization, then **MQTT: connected over TLS, broker certificate verified**. Allow internet UDP/123 for time sync; while time is unavailable, TLS waits and local sampling continues. A missing/unprovisioned secure element disables cloud telemetry rather than sending unsigned data. It does not stop local alerts.

No steps initialize/lock the ATECC608A or replace its key. Never burn eFuses, enable flash encryption, or enable secure boot on the kit.

## 6. Configure the backend privately and launch

Open a second terminal at the repository root, with the Python virtual environment active:

```sh
source .venv/bin/activate
python3 tools/configure_server.py
```

Accept the default hostname, use **`eve-server`**, enter its password twice in the hidden prompts, accept **T27** and **eve-1**, and paste the board's complete public key. The tool creates `server/.env` with permissions `0600`, and refuses to overwrite an existing file. If it already exists, edit it privately in VS Code using `server/.env.example` as the field reference; run `chmod 600 server/.env` afterward and never print it in a terminal.

```sh
python3 tools/check_cloud.py --config
python3 server/app.py
```

Expected: **MQTT connected over verified TLS; listening for signed telemetry**. The existing subscriber is integrated with Flask; there is no second bridge service. The Flask development server is sufficient for this local classroom demo; run exactly one process and do not enable its reloader. It binds to localhost, so do not forward router ports or expose it publicly.

Open **http://localhost:5000**. Select **eve-1**. Within a 30-second telemetry interval, expect live sensor values, a verified signature in the table, a backend `SAVED` line, and Serial **ACK backend stored sample ...**. Only that ACK permits queue removal.

New records use **server/demo_readings.csv**. Original **server/readings.csv is never written**, even if configured by mistake. The CSV is the durable deduplication record, rebuilt on server restart. Do not delete the demo CSV to “fix” replay protection; provision a new device identity after an intentional full flash erase instead.

## 7. Troubleshooting the first real reading

| Symptom | Check |
|---|---|
| No connected Wi-Fi | Network is 2.4 GHz; private PROVISION values; antenna/soil placement |
| Waiting for SNTP | Internet time/DNS available; local readings should still print every two seconds |
| TLS error or CA WRONG | `CA GOOD`, correct hostname/8883 and CA; run `check_cloud.py`; correct clock |
| MQTT BAD_CREDENTIALS / UNAUTHORIZED | Device-specific MQTT login and permissions, not your website login |
| Backend rejects “no trusted public key” | Exact device ID and trusted USB public key in private `.env`; restart Python |
| PUB/SIG but no ACK, queue grows | Python running; device can subscribe to its ACK topic; server can publish there; disk writable |
| Backend `DUPLICATE` | Lost ACK retried safely; row count should not increase |
| 403 on HTTP POST | Expected in cloud mode; blocks bypassing signature checks |
| Old/flashing dashboard | Use `http://localhost:5000` without `?demo`; stop fake_esp32.py and old Flask processes |

Stop the server with Ctrl+C. Keep the laptop plugged in and awake during the panel; `caffeinate -is` in another terminal prevents idle sleep while on AC (keep the lid open). The board still needs steady USB power when testing a Wi-Fi outage.
