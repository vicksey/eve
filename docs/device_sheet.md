# How to talk to EVE (CS147 final demo)

Team `T27`, device default `eve-1`; public settings in `include/eve_config.h`.
Broker: `o309d1ef.ala.us-east-1.emqxsl.com`, **MQTT/TLS 8883**, hostname/SNI and
chain verified against **DigiCert Global Root G2**. No passwords on this sheet.

| Topic | Device | Backend | Payload | Retained |
|---|---|---|---|---|
| `iot/T27/telemetry` | Publish | Subscribe | Existing environmental JSON + all health fields + `seq` | No |
| `iot/T27/telemetry/sig` | Publish | Subscribe | `{device, seq, sig}`; 128 hex r\|\|s | No |
| `iot/T27/pubkey` | Publish | Diagnostic subscribe | 128 hex public X\|\|Y; never automatically trusted | Yes |
| `iot/T27/status/eve-1` | Publish + Last Will | Subscribe | `{device, boot_id, online}` | Yes |
| `iot/T27/ack/eve-1` | Subscribe | Publish after durable storage | `stored:v1:<boot>:<sequence>:<sha256>` | No |
| `iot/T27/server/status` | None | Publish + Last Will | `{online}` | Yes |

The PubSubClient telemetry publisher is QoS 0 with application retries; the
backend subscribes and publishes storage ACKs at QoS 1. Broker delivery QoS is not
used as proof of CSV storage. Only a digest-matching receipt removes the queue
head. ACK ACLs must forbid publishing by the device/test accounts.

**Serial 115200, LF:** `STATUS`, `PUBKEY`, `CA WRONG`, `CA GOOD`, `HELP`, `FORGET`,
`PROVISION` (within three seconds of reset, or while unconfigured). `FORGET` clears
credential NVS only and does not touch hardware keys or the replay namespace.
No MQTT command subscriptions, BLE, OTA, or device HTTP server.

**Payload:** `device`, `soil_raw`, `soil_pct`, `temp_c`, `humidity`, `boot_id`,
`sequence`, `uptime_ms`, `sample_age_ms`, `wifi_rssi`, `free_heap`, `queued`,
`dropped`, `seq`. Exact JSON bytes are SHA-256/ECDSA P-256 signed by ATECC608A
slot 0. Receiver trusts the USB-enrolled public key, rejects invalid/unknown
keys and old unknown replay sequences, and deduplicates identical retries.

**Hardware:** soil GPIO35, DHT11 GPIO27, I2C SDA21/SCL22, SPI OLED as existing
kit wiring, red LED GPIO2. USB flashing only. No pin or key changes.

**Limits:** NVS unencrypted, Serial unauthenticated, no secure boot/flash
encryption on the kit. Physical USB/flash access is a threat; the raw NVS dump
demo is deliberately disabled. RAM buffering is lost on reset; capacity is
2,880 samples, with new generations dropped/counted when full. Flask is a
localhost classroom UI with a username login and per-IP rate limiting, not a
hardened public web service (no HTTPS; shared password not yet set).

Use [setup](cloud_setup.md), [runbook](demo_runbook.md), and
[architecture](architecture.md) for operations and presentation questions.
