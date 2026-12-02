# Implementation notes and file-by-file changes

## Scope and reuse

The audit found an already working sensor/UI/reliability foundation and much of
Lab 6's TLS, NVS and signature code. The implementation adds the missing cloud
storage acknowledgment, deduplication, actual deployment trust, status, and demo
operations. Existing sensor pins, calibration/threshold functions, OLED/LED
rendering, dashboard charts/settings, secure-element self-test and reliability
report scripts were retained. There is no extra cloud service, paid hosting,
remote-control feature, new hardware key or GPIO change.

## Every changed or added file

| File | Purpose |
|---|---|
| `.gitignore` | Ignore all server recordings and the local Python virtual environment |
| `README.md` | Final cloud-demo entry point, preserved behavior, safety and links to detailed guides |
| `certs/broker_root.pem` | Actual deployment-verified DigiCert Global Root G2 trust anchor |
| `certs/wrong_root.pem` | Unrelated ISRG Root X1 for an effective negative TLS demonstration |
| `include/iot_ca_certs.h` | Regenerated embedded public roots matching those PEM files |
| `include/eve_config.h` | Public deployment hostname default; keeps existing team/device identity settings |
| `include/iot_credentials.h` | Masked Wi-Fi/MQTT provisioning, fixed 8883/hostname validation, NVS write readback and credential checks |
| `include/secrets_example.h` | Mark the old file template historical; supported firmware builds now use NVS rather than file credentials |
| `include/iot_delivery.h` (new) | Host-testable 2,880-capacity queue and digest-bound receipt matching; protects unacknowledged head entries |
| `include/iot_mqtt.h` | Existing signed TLS transport extended with ACK subscription, immutable retry bytes, retained Last Will/status, and checked replay reservations; fail closed without signing |
| `src/main.cpp` | Dedicated two-second sensor/alert task, thirty-second generation, synchronized queue, SNTP gate, ACK-only dequeue, safe overflow accounting and safe late provisioning; HTTP retry bytes also frozen |
| `platformio.ini` | Default cloud environment, both supported builds explicitly excluding local credential headers; existing pinned dependencies retained |
| `server/.env.example` | Exact public deployment, signed cloud mode, private server credentials, protected new recording and optional separate test account fields |
| `server/app.py` | Integrated subscriber/Flask pipeline; strict verification; atomic fsynced CSV; persistent identity dedup; post-storage ACK; replay protection; status API; protected original CSV; quoted-secret loader and HTTP bypass prevention |
| `server/dashboard/js/source.js` | Poll connection status alongside the existing reading API |
| `server/dashboard/js/state.js` | Hold backend/device connection state without changing readings |
| `server/dashboard/js/main.js` | Pass connection state into existing render/update flow |
| `server/dashboard/js/components/header.js` | Show backend broker disconnects and device Last Will offline notices |
| `server/test_app.py` | Retain existing tests; align fixtures with boot/sequence identity and idempotent replay behavior |
| `server/test_cloud_delivery.py` (new) | Failure/retry/dedup/restart/ACK/bridge/status/config/CLI tests using temporary CSVs and generated software test keys; also compiles the real host C++ primitives |
| `tools/tests/delivery_host.cpp` (new) | Exercise full 2,880-slot retention, overflow, wrong/stale receipts, confirmed removal and ring wrap outside ESP32 hardware tests |
| `tools/check_cloud.py` (new) | Verify actual deployment TLS 1.2 chain and hostname, reject wrong CA, optionally check private backend config without printing values |
| `tools/configure_server.py` (new) | Masked server password setup, `0600` `.env`, private JSON quoting and refusal to overwrite an existing config |
| `tools/make_ca_header.py` | Correct root labels/defaults and regenerated-header workflow for this deployment |
| `tools/verify_signature.py` | Strict signature parsing and `--tamper` proof against modified versions of actual logged telemetry |
| `tools/attack_demo.py` | Separate restricted test account, capture only a signature-valid real pair, and correctly demonstrate unsigned/forged/modified/replayed messages under the new protocol |
| `tools/efuse_and_nvs.sh` | Retain read-only eFuse summary, disable raw NVS credential dumping/printing |
| `docs/device_sheet.md` | Updated protocol topics, receipts, Last Will, Serial interface, hardware and trust boundaries |
| `docs/cloud_setup.md` (new) | Beginner console clicks, exact ACLs, TLS roots, provisioning and laptop launch steps |
| `docs/demo_runbook.md` (new) | Panel commands/expected results for live data, alerts, TLS, NVS, signatures, outages and team questions |
| `docs/architecture.md` (new) | Packet-flow diagram, radio/power/architecture trade-offs and limitations |
| `docs/rubric_coverage.md` (new) | Completed/partial/untested coverage with automated versus physical evidence |
| `docs/implementation_notes.md` (new) | This audit and file-by-file explanation |

The project-local `.venv/` contains only installed existing requirements and is
ignored. No real server credentials were created. No firmware was uploaded,
no account permissions were changed, and nothing was pushed to GitHub.

## Intentional changes to failure behavior

- The earlier MQTT path removed a reading on successful socket publication.
  Now only a matching, unretained backend storage receipt removes it.
- Identical retries are **re-ACKed but never re-stored**. This handles the
  ambiguity of a lost response while rejecting conflicting data for the same
  identity and rejecting unknown older global sequence numbers.
- The earlier full queue discarded its oldest record. Now it retains every
  unacknowledged record and drops/counts a new generation instead. This avoids
  discarding an in-flight record that might be awaiting storage confirmation.
- Both supported firmware builds now provision from NVS. The old ignored
  credentials file is neither modified nor included in those builds.
- The original reliability CSV is protected by path checks; new recordings use
  `server/demo_readings.csv`. The report script itself is unchanged.
- The sensors run in a separate task because blocking TLS/HTTP operations in
  the earlier loop could delay local sampling/alerts. Real timing still needs
  physical verification; no hard-real-time guarantee is claimed.

## Evidence and remaining work

Current results: **45 tests passed** in the project virtual environment,
including the compiled host C++ queue/receipt test. Both PlatformIO environments
build successfully: cloud static RAM 117,180 B / flash 976,289 B; local static
RAM 116,928 B / flash 980,917 B. Runtime heap and physical timing still need
measurement. TLS 1.2 against the actual deployment passed; the unrelated CA was
rejected. Temporary HTTP/API checks and source syntax/credential scans passed.


Run `python3 server/run_tests.py` inside the project virtual environment. Tests
use temporary storage and software test keys only. PlatformIO compiles both
cloud and local firmware. `tools/check_cloud.py` performed a real, credential-free
TLS 1.2 handshake against the supplied hostname and rejected the wrong root.
The original CSV and ignored credentials are checked against protected hashes.

Temporary dashboard HTML/assets, sample API and broker/device status APIs were
checked. No browser was available in the session, so **visual UI behavior is
not certified**. A physical board, real MQTT credentials/ACLs, NVS reset check,
actual hardware signatures, LWT/recovery and a fresh cloud soak test remain in
the runbook. These are practical acceptance tests, not evidence replaced by mocks.
