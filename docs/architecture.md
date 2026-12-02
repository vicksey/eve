# Architecture, choices and trade-offs

## One reading from soil to screen

```mermaid
sequenceDiagram
    participant Sensor as DHT11 / soil ADC
    participant ESP as ESP32
    participant Key as ATECC608A
    participant Cloud as EMQX Cloud
    participant Backend as Python / Flask
    participant Disk as Demo CSV
    participant UI as Existing dashboard
    Sensor->>ESP: Read every 2 s; OLED and LED thresholds
    ESP->>ESP: Generate and queue every 30 s (2,880 slots)
    ESP->>Key: SHA-256 digest of exact telemetry JSON
    Key-->>ESP: ECDSA P-256 signature (existing slot 0 key)
    ESP->>Cloud: Verified TLS :8883; telemetry + signature
    Cloud->>Backend: MQTT subscription over verified TLS
    Backend->>Backend: Trusted-key verification, dedup and replay check
    Backend->>Disk: Atomic update, fsync data and directory
    Disk-->>Backend: Storage success
    Backend->>Cloud: Unretained, digest-bound storage ACK
    Cloud->>ESP: Device-specific ACK subscription
    ESP->>ESP: Match boot/sequence/digest, then remove head
    UI->>Backend: Existing API poll every 5 s
    Backend-->>UI: Values, signature status and connection state
```

MQTT publish success is not backend storage. The application receipt is
`stored:v1:<boot_id>:<sequence>:<sha256-of-exact-JSON>`, on
`iot/T27/ack/<device>`. The board accepts it only on its own topic and only for its
current frozen in-flight payload. TLS authenticates the broker, and EMQX ACLs
permit **only the server account** to publish those ACKs. The receipt is not a
separate server ECDSA signature; compromising that account/broker could forge it.

The body/signature stay unchanged across retries. This supports exact-byte
signature verification and unambiguous deduplication. `sample_age_ms`, RSSI,
free heap, queue and drop counts are snapshots at the first transmission
attempt; later waiting for an ACK is not reflected in that frozen snapshot.

## Why each choice fits this demo

| Choice | Benefit | Trade-off / limit |
|---|---|---|
| ESP32's built-in 2.4 GHz Wi-Fi | Existing board, router/hotspot internet access, TLS without another radio/gateway | Depends on Wi-Fi/DNS/internet, uses more power than some low-rate radio alternatives; wet soil/antenna placement can reduce reception |
| Keep ESP32/antenna above soil; bury only sensing section | Preserves radio placement and dry electronics with existing wiring | A soil probe is not a waterproof enclosure for the entire board |
| USB power, Wi-Fi sleep disabled, awake OLED | Stable live demonstration and responsive recovery | Continuous power consumption; battery life has not been measured or promised |
| Read at 2 s, send at 30 s | Responsive local alerts, lower network/signing volume | Cloud changes may take a telemetry interval plus browser polling to appear |
| Dedicated sensor task; network loop separate | TLS/HTTP reconnect delays do not block the sensor/alert loop | A mutex protects queue operations; extra task stack/CPU complexity. Nominal cadence still needs timing measurement on the real board |
| EMQX Serverless and Python on laptop | Cloud path with no paid VM/database/public web host; board and laptop connect outward | Laptop must stay running and awake; free quota limits still apply |
| MQTT TLS :8883 with DNS/SNI and SNTP | Encrypted transport and broker chain/hostname/date checks | Clock/network access needed; wait rather than skip verification if time is unavailable |
| NVS Preferences | Credentials/replay reservations survive restart; no password in the supported firmware images | NVS is unencrypted; USB/physical access remains a threat. University-kit rules prevent enabling flash encryption or secure boot |
| ATECC608A SHA-256/ECDSA P-256 | Existing hardware private key never leaves slot 0; actual telemetry can be independently verified | Needs a working, already provisioned chip and a public key enrolled via trusted USB; no automatic broker key enrollment |
| RAM queue, 2,880 slots | About 24 hours at 30 s cadence without per-sample flash writes | Board reset/power loss loses queued records. When full, retain existing records and count dropped new generations |
| One in-flight sample + retries | Generation order, bounded memory and easy ACK matching | Slower backlog drain than parallel publishing; new records wait behind the head |
| CSV as canonical durable record | Existing dashboard/reporting preserved; durable dedup has no separate database consistency problem | A single backend process rewrites the small demo CSV atomically per new row; suitable for this classroom workload, not a high-throughput multi-worker service |
| Persistent MQTT replay counter in blocks of 1,000 | Few NVS writes (about one per 8.3 h at 30 s), prevents sequence reuse on restart | Reservation gaps after restart are expected; counter must not be confused with per-boot reliability sequence |

Do not report RF range, current draw or battery life as measured results: none of
those measurements were performed in this implementation task. Explain the
choices and, if the panel asks, describe how you would measure them.

## Failure behavior and boundaries

- **Wi-Fi/TLS/broker/backend outage:** keep local sensing/alerts, generate into RAM,
  and retry. A failed/unverified/storage-error packet receives no ACK.
- **Lost ACK or backend restart:** verify the retransmitted signature; find the
  durable `(device, boot_id, sequence)` entry; require the same payload hash;
  re-ACK without appending. Old unknown global `seq` values are rejected.
- **Invalid or unknown signing key:** fail closed for cloud delivery. Local
  monitoring continues. The code only reads configuration and uses the existing
  slot 0 key; it never provisions, replaces keys or locks the chip.
- **Device power loss:** Last Will reports offline after broker detection. NVS
  credentials/counter survive; RAM data does not. A new boot ID makes this visible.
- **Dashboard/server:** local-only HTTP UI behind a session login (usernames from
  `EVE_DASHBOARD_USERS` in `server/.env`; logins/logouts are logged with a timestamp).
  `/api/*` and login attempts are rate limited per client IP (HTTP 429). The shared
  password is currently blank, so any password works for the listed users, and there's
  no HTTPS. Do not expose it to the internet. No remote actuation/threshold-sync or email service was added; visual
  dashboard alerts, OLED and LED are the demonstrated alert path.
- **Hardware safety:** wiring and GPIO map are unchanged. No eFuses are burned;
  secure boot/flash encryption stay disabled. Raw NVS credential dumps are disabled
  in the demo tooling. The existing brownout setting is preserved; stable USB
  power is still needed.

## What to measure in rehearsal

Record actual local sample cadence while TLS fails, 30 s generation cadence,
heap trend, maximum queue depth, outage/recovery time, and a queue that drains
only with storage ACKs. Run the reliability report on **demo_readings.csv** and
retain the result separately from the earlier 40.709-hour test. Have every
teammate trace a packet, operate recovery, and explain every row above.
