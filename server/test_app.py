"""Run with: python3 -m unittest discover -s server -p 'test_*.py'."""

import csv
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import app as server


def logged_in_client(user="ericli"):
    client = server.app.test_client()
    with client.session_transaction() as sess:
        sess["user"] = user
    return client


class ReadingStorageTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.csv_path = os.path.join(self.directory.name, "readings.csv")
        self.path_patch = patch.object(server, "CSV_PATH", self.csv_path)
        self.path_patch.start()
        self.addCleanup(self.path_patch.stop)
        self.log_patch = patch("builtins.print")
        self.log_patch.start()
        self.addCleanup(self.log_patch.stop)
        http = patch.object(server, "ALLOW_HTTP_POST", True)
        http.start()
        self.addCleanup(http.stop)
        users = patch.object(server, "DASHBOARD_USERS", frozenset({"ericli", "vickyzhang", "ryanyu"}))
        users.start()
        self.addCleanup(users.stop)
        server.API_LIMITER.reset()
        server.LOGIN_LIMITER.reset()
        self.client = logged_in_client()

    def test_startup_creates_readable_storage_without_fake_readings(self):
        server.ensure_storage()
        with open(self.csv_path, newline="") as f:
            reader = csv.DictReader(f)
            self.assertEqual(reader.fieldnames, server.FIELDS)
            self.assertEqual(list(reader), [])
        self.assertEqual(self.client.get("/api/readings").get_json(), [])

    def test_post_is_saved_and_read_by_dashboard_api_after_reload(self):
        reading = {"device": "eve-1", "soil_raw": 2150, "soil_pct": 50,
                   "temp_c": 23.5, "humidity": 61}
        self.assertEqual(self.client.post("/api/readings", json=reading).status_code, 200)
        with open(self.csv_path, newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["temp_c"], "23.5")

        # A new client reads persisted data, rather than an in-memory buffer.
        client = logged_in_client()
        data = client.get("/api/readings?device=eve-1").get_json()
        self.assertEqual(len(data), 1)
        for key in ("device", "soil_pct", "temp_c", "humidity"):
            self.assertEqual(data[0][key], reading[key])
        self.assertEqual(client.get("/api/devices").get_json(), ["eve-1"])
        self.assertEqual(client.get("/api/readings?device=eve-2").get_json(), [])

    def test_empty_file_gets_header_and_existing_data_is_preserved(self):
        open(self.csv_path, "w").close()
        self.client.post("/api/readings", json={"device": "eve-1", "temp_c": 22})
        server.ensure_storage()
        with open(self.csv_path, newline="") as f:
            reader = csv.DictReader(f)
            self.assertEqual(reader.fieldnames, server.FIELDS)
            self.assertEqual(len(list(reader)), 1)

    def test_missing_or_nonfinite_sensor_values_are_json_null(self):
        self.client.post("/api/readings", json={
            "device": "eve-1", "soil_pct": -1, "temp_c": "nan", "humidity": "inf"})
        row = self.client.get("/api/readings").get_json()[0]
        for key in ("soil_pct", "temp_c", "humidity"):
            self.assertIsNone(row[key])

    def test_invalid_device_is_rejected_without_creating_readings(self):
        for reading in ({}, {"device": ""}, {"device": 1}, []):
            self.assertEqual(self.client.post("/api/readings", json=reading).status_code, 400)
        self.assertFalse(os.path.exists(self.csv_path))

    def test_concurrent_requests_keep_one_header_and_all_rows(self):
        def send(index):
            with server.app.test_client() as client:
                return client.post("/api/readings", json={
                    "device": "eve-1", "soil_raw": index}).status_code

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(send, range(12))), [200] * 12)
        with open(self.csv_path, newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 12)
        self.assertEqual({int(row["soil_raw"]) for row in rows}, set(range(12)))

    def test_device_ids_with_html_are_rejected(self):
        bad = {"device": "<img src=x onerror=alert(1)>", "temp_c": 22}
        self.assertEqual(self.client.post("/api/readings", json=bad).status_code, 400)

    def test_http_post_can_be_disabled(self):
        with patch.object(server, "ALLOW_HTTP_POST", False):
            r = self.client.post("/api/readings", json={"device": "eve-1", "temp_c": 22})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(os.path.exists(self.csv_path))

    def test_old_csv_is_migrated_to_new_header_keeping_rows(self):
        with open(self.csv_path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["time", "device", "soil_raw", "soil_pct", "temp_c", "humidity"])
            w.writerow(["2026-11-30T10:00:00", "eve-1", "2100", "52", "21.0", "45.0"])
        server.ensure_storage()
        with open(self.csv_path, newline="") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
        self.assertEqual(reader.fieldnames, server.FIELDS)
        self.assertEqual(rows[0]["temp_c"], "21.0")
        data = self.client.get("/api/readings").get_json()
        self.assertEqual(data[0]["soil_pct"], 52)
        self.assertIsNone(data[0]["verified"])


    def test_old_csv_is_migrated_without_losing_recordings(self):
        original = {"time": "2026-11-29T12:00:00", "device": "eve-1",
                    "soil_raw": "2150", "soil_pct": "50", "temp_c": "23", "humidity": "61"}
        with open(self.csv_path, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(original))
            writer.writeheader()
            writer.writerow(original)
        server.ensure_storage()
        server.ensure_storage()
        self.client.post("/api/readings", json={"device": "eve-1", "boot_id": "abc",
                         "sequence": 2, "uptime_ms": 60000, "sample_age_ms": 90000,
                         "dropped": 0, "queued": 3})
        with open(self.csv_path, newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 2)
        for key, value in original.items():
            self.assertEqual(rows[0][key], value)
        self.assertEqual(rows[1]["sample_age_ms"], "90000")
        data = self.client.get("/api/readings").get_json()
        self.assertEqual(data[1]["boot_id"], "abc")
        self.assertEqual(data[1]["sequence"], 2)
        self.assertEqual(data[1]["uptime_ms"], 60000)

    def test_migration_preserves_unknown_columns_when_appending(self):
        with open(self.csv_path, "w", newline="") as f:
            f.write("time,device,custom\n2026-11-29T12:00:00,eve-1,keep me\n")
        server.ensure_storage()
        self.client.post("/api/readings", json={"device": "eve-1", "boot_id": "migration-test", "sequence": 1})
        with open(self.csv_path, newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(rows[0]["custom"], "keep me")
        self.assertEqual(rows[1]["sequence"], "1")

    def test_reliability_csv_migration_keeps_every_metric_and_original_values(self):
        original = {"time": "2026-11-30T10:00:00", "device": "eve-1",
                    "soil_raw": "2100", "soil_pct": "52", "temp_c": "21.0", "humidity": "45.0",
                    "boot_id": "tested-boot", "sequence": "4886", "uptime_ms": "146552400",
                    "sample_age_ms": "120", "wifi_rssi": "-61", "free_heap": "123456",
                    "queued": "1", "dropped": "0", "extra": "preserve this too"}
        with open(self.csv_path, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(original))
            writer.writeheader()
            writer.writerow(original)
        server.ensure_storage()
        with open(self.csv_path, "rb") as f:
            before = f.read()
        server.ensure_storage()
        with open(self.csv_path, "rb") as f:
            self.assertEqual(f.read(), before)
        with open(self.csv_path, newline="") as f:
            migrated = list(csv.DictReader(f))[0]
        for key, value in original.items():
            self.assertEqual(migrated[key], value)
        row = self.client.get("/api/readings").get_json()[0]
        for key in server.HEALTH_FIELDS:
            expected = original[key] if key == "boot_id" else float(original[key])
            self.assertEqual(row[key], expected)
        self.assertIsNone(row["verified"])

    def test_interrupted_schema_upgrade_does_not_truncate_original(self):
        original = b"time,device,custom\r\n2026-11-30T10:00:00,eve-1,keep me\r\n"
        with open(self.csv_path, "wb") as f:
            f.write(original)
        with patch.object(server.os, "replace", side_effect=OSError("simulated interruption")):
            with self.assertRaises(OSError):
                server.ensure_storage()
        with open(self.csv_path, "rb") as f:
            self.assertEqual(f.read(), original)
        self.assertEqual(os.listdir(self.directory.name), ["readings.csv"])

    def test_storage_failure_does_not_acknowledge_upload(self):
        with patch.object(server, "save_row", side_effect=OSError("simulated disk failure")):
            with patch.object(server.app.logger, "error"):
                response = self.client.post("/api/readings", json={"device": "eve-1"})
        self.assertEqual(response.status_code, 500)


def sign(private_key, message):
    """What the ATECC608A does: ECDSA P-256 over SHA-256 of the exact bytes, returned as r||s hex."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, utils
    r, s = utils.decode_dss_signature(private_key.sign(message, ec.ECDSA(hashes.SHA256())))
    return (r.to_bytes(32, "big") + s.to_bytes(32, "big")).hex()


class SignedIntakeTests(unittest.TestCase):
    """The MQTT side: pairing telemetry with signatures, rejecting forged and replayed readings."""

    def setUp(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.csv_path = os.path.join(self.directory.name, "readings.csv")
        p = patch.object(server, "CSV_PATH", self.csv_path)
        p.start()
        self.addCleanup(p.stop)

        self.key = ec.generate_private_key(ec.SECP256R1())
        point = self.key.public_key().public_bytes(serialization.Encoding.X962,
                                                   serialization.PublicFormat.UncompressedPoint)
        self.pubhex = point[1:].hex()  # X||Y, 128 hex, as the firmware prints it
        self.now = [1000.0]
        self.logs = []
        self.intake = server.ReadingIntake({"eve-1": self.pubhex}, clock=lambda: self.now[0],
                                           log=self.logs.append)

    def telemetry(self, seq, temp=22.0):
        return json.dumps({"seq": seq, "device": "eve-1", "soil_raw": 2140, "soil_pct": 50,
                           "temp_c": temp, "humidity": 48.0, "rssi": -61, "uptime_s": 130,
                           "boot_id": "test-boot", "sequence": seq}, separators=(",", ":")).encode()

    def sig_msg(self, seq, sig):
        return json.dumps({"device": "eve-1", "seq": seq, "sig": sig}).encode()

    def saved(self):
        if not os.path.exists(self.csv_path):
            return []
        with open(self.csv_path, newline="") as f:
            return list(csv.DictReader(f))

    def test_valid_signature_is_saved_as_verified(self):
        t = self.telemetry(1)
        self.assertIsNone(self.intake.on_telemetry(t))  # waits for its signature
        self.assertTrue(self.intake.on_signature(self.sig_msg(1, sign(self.key, t))))
        rows = self.saved()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["seq"], rows[0]["verified"]), ("1", "yes"))

    def test_signature_matches_cli_verifier(self):
        import importlib.util
        from pathlib import Path
        verifier_path = Path(__file__).resolve().parents[1] / "tools" / "verify_signature.py"
        spec = importlib.util.spec_from_file_location("eve_cli_verifier", verifier_path)
        verifier = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(verifier)
        t = self.telemetry(5)
        signature = sign(self.key, t)
        self.assertTrue(server.verify_signature(self.pubhex, t, signature))
        self.assertTrue(verifier.verify(self.pubhex, t.decode(), signature))

    def test_changed_reading_is_rejected(self):
        t = self.telemetry(1)
        sig = sign(self.key, t)
        self.intake.on_telemetry(self.telemetry(1, temp=40.0))  # tampered: one value changed
        self.assertFalse(self.intake.on_signature(self.sig_msg(1, sig)))
        self.assertEqual(self.saved(), [])
        self.assertIn("INVALID", self.logs[-1])

    def test_signature_from_another_key_is_rejected(self):
        from cryptography.hazmat.primitives.asymmetric import ec
        other = ec.generate_private_key(ec.SECP256R1())
        t = self.telemetry(1)
        self.intake.on_telemetry(t)
        self.assertFalse(self.intake.on_signature(self.sig_msg(1, sign(other, t))))
        self.assertEqual(self.saved(), [])

    def test_identical_replay_is_deduplicated_and_unknown_old_sequence_rejected(self):
        t = self.telemetry(7)
        sig = sign(self.key, t)
        self.intake.on_telemetry(t)
        self.assertTrue(self.intake.on_signature(self.sig_msg(7, sig)))
        self.intake.on_telemetry(t)  # attacker re-publishes the same valid pair
        self.assertTrue(self.intake.on_signature(self.sig_msg(7, sig)))  # idempotent duplicate re-ACK
        old = self.telemetry(3)  # or an older valid one
        self.intake.on_telemetry(old)
        self.assertFalse(self.intake.on_signature(self.sig_msg(3, sign(self.key, old))))
        self.assertEqual(len(self.saved()), 1)
        self.assertIn("replay", self.logs[-1])

    def test_replay_check_survives_server_restart(self):
        t = self.telemetry(9)
        self.intake.on_telemetry(t)
        self.intake.on_signature(self.sig_msg(9, sign(self.key, t)))
        restarted = server.ReadingIntake({"eve-1": self.pubhex}, log=self.logs.append)
        restarted.on_telemetry(t)
        self.assertTrue(restarted.on_signature(self.sig_msg(9, sign(self.key, t))))
        self.assertEqual(len(self.saved()), 1)

    def test_unsigned_reading_expires_without_being_saved(self):
        self.intake.on_telemetry(self.telemetry(1))
        self.now[0] += server.SIG_WAIT_S + 1
        self.intake.on_telemetry(self.telemetry(2))  # any message triggers the clean-up
        self.assertEqual(self.saved(), [])
        self.assertTrue(any("no signature" in line for line in self.logs))

    def test_signature_arriving_first_still_pairs(self):
        t = self.telemetry(4)
        self.assertIsNone(self.intake.on_signature(self.sig_msg(4, sign(self.key, t))))
        self.assertTrue(self.intake.on_telemetry(t))
        self.assertEqual(self.saved()[0]["verified"], "yes")

    def test_device_without_trusted_key_is_rejected(self):
        intake = server.ReadingIntake({}, log=self.logs.append)
        self.assertFalse(intake.on_telemetry(self.telemetry(1)))
        self.assertEqual(self.saved(), [])

    def test_garbage_and_html_device_ids_are_rejected(self):
        self.assertFalse(self.intake.on_telemetry(b"not json"))
        self.assertFalse(self.intake.on_telemetry(b'{"seq":1,"device":"<script>"}'))
        self.assertFalse(self.intake.on_signature(b'{"seq":1}'))
        self.assertEqual(self.saved(), [])

    def test_pubkey_list_parsing(self):
        self.assertEqual(server.parse_pubkeys(f"eve-1={self.pubhex.upper()}"), {"eve-1": self.pubhex})
        with self.assertRaises(SystemExit):
            server.parse_pubkeys("eve-1=abc")

    def test_signed_queued_reading_preserves_health_and_both_sequence_counters(self):
        data = json.loads(self.telemetry(1001))
        data.update(boot_id="merged-boot", sequence=1, uptime_ms=30000, sample_age_ms=90000,
                    wifi_rssi=-61, free_heap=120000, queued=3, dropped=0)
        payload = json.dumps(data, separators=(",", ":")).encode()
        self.intake.on_telemetry(payload)
        self.assertTrue(self.intake.on_signature(self.sig_msg(1001, sign(self.key, payload))))
        row = self.saved()[0]
        self.assertEqual(row["seq"], "1001")
        self.assertEqual(row["verified"], "yes")
        for key in server.HEALTH_FIELDS:
            self.assertEqual(row[key], str(data[key]))
        # The legacy MQTT payload names are also retained in canonical health columns.
        self.assertEqual(server.make_row({"rssi": -50, "uptime_s": 130})["wifi_rssi"], -50)
        self.assertEqual(server.make_row({"rssi": -50, "uptime_s": 130})["uptime_ms"], 130000)

    def test_malformed_signature_types_do_not_crash_intake(self):
        for data in ({"device": [], "seq": 1, "sig": "a" * 128},
                     {"device": "eve-1", "seq": [], "sig": "a" * 128},
                     {"device": "eve-1", "seq": True, "sig": "a" * 128},
                     {"device": "eve-1", "seq": -1, "sig": "a" * 128},
                     {"device": "eve-1", "seq": 1, "sig": []}):
            self.assertFalse(self.intake.on_signature(json.dumps(data).encode()))
        self.assertEqual(self.saved(), [])


if __name__ == "__main__":
    unittest.main()


class LoginAndRateLimitTests(unittest.TestCase):
    def setUp(self):
        for name, value in (("DASHBOARD_USERS", frozenset({"ericli", "vickyzhang", "ryanyu"})),
                            ("DASHBOARD_PASSWORD", "")):
            p = patch.object(server, name, value)
            p.start()
            self.addCleanup(p.stop)
        quiet = patch("builtins.print")
        quiet.start()
        self.addCleanup(quiet.stop)
        server.API_LIMITER.reset()
        server.LOGIN_LIMITER.reset()
        self.client = server.app.test_client()

    def login(self, username, password="anything"):
        return self.client.post("/login", data={"username": username, "password": password})

    def test_dashboard_and_api_require_login(self):
        for path in ("/", "/index.html"):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 302)
            self.assertTrue(r.headers["Location"].endswith("/login"))
        for path in ("/api/readings", "/api/devices", "/api/status", "/api/me"):
            self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.client.get("/login").status_code, 200)
        self.assertEqual(self.client.get("/css/base.css").status_code, 200)

    def test_allowed_users_log_in_with_any_password_for_now(self):
        for user in ("ericli", "VickyZhang", "ryanyu"):
            client = server.app.test_client()
            r = client.post("/login", data={"username": user, "password": "whatever"})
            self.assertEqual(r.status_code, 302)
            self.assertEqual(client.get("/api/me").get_json(), {"user": user.lower()})
            self.assertEqual(client.get("/").status_code, 200)

    def test_unknown_user_or_empty_password_is_rejected(self):
        self.assertEqual(self.login("mallory").status_code, 401)
        self.assertEqual(self.login("ericli", "").status_code, 401)
        self.assertEqual(self.client.get("/api/devices").status_code, 401)

    def test_configured_shared_password_is_enforced(self):
        with patch.object(server, "DASHBOARD_PASSWORD", "s3cret"):
            self.assertEqual(self.login("ericli", "wrong").status_code, 401)
            self.assertEqual(self.login("ericli", "s3cret").status_code, 302)

    def test_logout_ends_session(self):
        self.login("ericli")
        self.assertEqual(self.client.post("/logout").status_code, 302)
        self.assertEqual(self.client.get("/api/devices").status_code, 401)

    def test_user_removed_from_env_loses_access(self):
        self.login("ryanyu")
        with patch.object(server, "DASHBOARD_USERS", frozenset({"ericli"})):
            self.assertEqual(self.client.get("/api/devices").status_code, 401)

    def test_api_is_rate_limited_per_client(self):
        self.login("ericli")
        with patch.object(server.API_LIMITER, "limit", 3):
            codes = [self.client.get("/api/devices").status_code for _ in range(4)]
            self.assertEqual(codes, [200, 200, 200, 429])
            r = self.client.get("/api/readings")
            self.assertGreaterEqual(int(r.headers["Retry-After"]), 1)
            other = self.client.get("/api/devices", environ_base={"REMOTE_ADDR": "10.0.0.9"})
            self.assertEqual(other.status_code, 200)  # a different IP has its own budget

    def test_login_attempts_are_rate_limited(self):
        with patch.object(server.LOGIN_LIMITER, "limit", 2):
            self.assertEqual(self.login("mallory").status_code, 401)
            self.assertEqual(self.login("mallory").status_code, 401)
            r = self.login("ericli")  # even a valid login waits once the budget is spent
            self.assertEqual(r.status_code, 429)
            self.assertIn("Retry-After", r.headers)

    def test_rate_limit_window_slides(self):
        now = [0.0]
        limiter = server.RateLimiter(2, window_s=60, clock=lambda: now[0])
        self.assertEqual([limiter.check("ip"), limiter.check("ip")], [0, 0])
        self.assertEqual(limiter.check("ip"), 60)
        now[0] = 60.0
        self.assertEqual(limiter.check("ip"), 0)
