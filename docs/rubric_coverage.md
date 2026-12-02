# Final CS147 rubric coverage and evidence

**Completed** means the implementation or artifact is present and its stated
checks pass. **Partially completed** means implementation exists but the final
live behavior still requires rehearsal. **Untested** identifies physical/cloud
account/presentation checks that this coding session cannot certify.

## Existing implementation found before changes

The merged baseline already contained DHT11/soil sensing, OLED/LED thresholds,
2-second/30-second schedules, a 2,880-slot RAM queue, boot IDs, reliability and
persistent MQTT sequence counters, all requested health fields, CSV and report
scripts, the existing Flask/dashboard, NVS provisioning, secure-element self-test,
telemetry signing, TLS CA switching, and a Python MQTT verifier/replay filter.
These were reused. Missing pieces were backend storage receipts, durable dedup,
Last Will/status display, the actual EMQX CA, fail-closed cloud defaults, and a
complete setup/rehearsal package. Network calls also shared the sampling loop.

## Coverage

| Rubric / requirement | Status | Evidence now | Physical/live check still needed |
|---|---|---|---|
| Device senses → cloud → dashboard live | Partially completed | Existing sensor/JSON/dashboard preserved; integrated subscriber/Flask path; both firmware builds compile | Provision/login with real accounts; demonstrate a real value moving end to end |
| Dashboard and local alerts | Partially completed | Existing threshold/banner/OLED/LED logic retained; broker/LWT notices added | Dry/moist probe and threshold-crossing demonstration on the actual kit |
| MQTT/TLS 8883, chain and hostname/SNI verification | Completed in code and live laptop TLS check | `check_cloud.py` passed against supplied hostname using TLS 1.2 with certificate checks enabled | ESP32 successful TLS and `CA WRONG` / `CA GOOD` observation |
| Correct actual EMQX CA | Completed | DigiCert Global Root G2 validated against actual deployment; unrelated ISRG root rejected | Rerun checker before demo to detect rotation/expiry |
| EMQX usernames, topic permissions, cost settings | Untested account configuration | Exact console steps and least-privilege ACL table in cloud_setup.md | Create/check accounts, deny-all fallback and spend limit in user's console |
| Wi-Fi/MQTT credentials in NVS | Partially completed | Both supported builds exclude secrets.h; masked provisioning and NVS readback; no committed passwords | Reset/reconnect without re-provisioning; confirm passwords never shown |
| ATECC608A signs actual JSON; independent verifier | Partially completed | Existing hardware signing reused; immutable SHA-256/P-256 payload; CLI tamper check and offline ECDSA tests | Capture a real board PUB/SIG log and run verifier with trusted USB key |
| Receiver verification and replay protection | Completed in backend tests | Unknown keys/forgeries rejected; global sequence high-water restored; identical retries dedup/re-ACK | Optional live restricted-account attack demo |
| Remove buffered data only after storage | Completed in offline protocol tests; live untested | Digest/boot/sequence receipt only after verified atomic CSV/fsync; host compiles the actual queue/receipt primitives | Kill/restart backend with board powered; observe no dequeue before ACK |
| Dedup by device, boot ID, sequence; persistence | Completed | Concurrency, lost-ACK and restart tests; conflicting payloads rejected | Observe one row per generation during live recovery |
| 2 s readings / 30 s generation / 2,880 slots | Partially completed | Dedicated sensor task and protected queue; real host capacity/overflow test; firmware compiles | Measure cadence while TLS fails; perform fresh cloud soak test |
| Uptime, sample age, RSSI, free heap, queued/dropped | Completed in code/tests | Existing fields retained through signed storage and API | Observe actual values/heap trend; age is first-transmission snapshot |
| Reconnect/retry and Last Will/status | Partially completed | Background Wi-Fi reconnect, bounded TLS retry, frozen signed retries, retained device/server wills and status API/UI; mocked bridge tests | Disconnect board/router; observe retained offline/online and recovery |
| Preserve original reliability data | Completed | New demo CSV default; write guard for original; original file verified unchanged | Keep external backup; never use original as new storage target |
| No eFuse burns, secure boot, flash encryption, or hardware key replacement | Completed in source/tool review | GPIO map and secure-element code retained; no prohibited hardware operation run; raw credential dumps disabled | Only optional read-only kit summary if panel requests it |
| Explain radio, power, architecture and trade-offs | Completed preparation; delivery untested | Architecture diagram, choices table and limitations in architecture.md | Each member practices explaining without measured power/range claims |
| Every member answers any subsystem question | Untested human requirement | Cross-system Q&A and rehearsal sequence in demo_runbook.md | Team rotation and verbal practice with all members |

## Validation categories

**Automated and offline:** 45 passing tests, including Python backend/security/persistence tests using generated
software test keys and temporary CSVs, host C++ tests of actual queue/ACK code,
PlatformIO compile for local and cloud builds, syntax/secret/wiring checks.
No software test generates or replaces the ATECC608A hardware key.

**Live network, no MQTT credentials:** actual EMQX hostname on TLS 1.2/8883,
correct root accepted and unrelated root rejected. This validates the public TLS
endpoint, not account authentication, ACLs or real telemetry.

**Not performed here:** USB flashing/provisioning, real ATECC608A telemetry signing,
NVS restart test, sensor/LED/OLED timing on this firmware, MQTT login/ACL tests,
LWT on an unexpected disconnect, live recovery, a fresh long run, or the team's
panel answers. Use the runbook and record results before marking those rows done.

The earlier test was reported as 40.709 h, 4,886 unique samples, zero gaps,
no observed restarts, zero reported drops and four duplicates. Its stored
first/last sample uptimes span 40.708 h. Preserve that evidence; do not attribute
it to this new cloud/ACK/task implementation.
