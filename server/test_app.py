"""Run with: python3 -m unittest discover -s server -p 'test_*.py'."""

import csv
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import app as server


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
        self.client = server.app.test_client()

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
        client = server.app.test_client()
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
        # Same shape and key order as publishReading() in src/main.cpp
        return (f'{{"seq":{seq},"device":"eve-1","soil_raw":2140,"soil_pct":50,'
                f'"temp_c":{temp},"humidity":48.0,"rssi":-61,"uptime_s":130}}').encode()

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
        t = self.telemetry(5)
        self.assertTrue(server.verify_signature(self.pubhex, t, sign(self.key, t)))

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

    def test_replayed_reading_is_rejected(self):
        t = self.telemetry(7)
        sig = sign(self.key, t)
        self.intake.on_telemetry(t)
        self.assertTrue(self.intake.on_signature(self.sig_msg(7, sig)))
        self.intake.on_telemetry(t)  # attacker re-publishes the same valid pair
        self.assertFalse(self.intake.on_signature(self.sig_msg(7, sig)))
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
        self.assertFalse(restarted.on_signature(self.sig_msg(9, sign(self.key, t))))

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

    def test_device_without_trusted_key_is_saved_unverified(self):
        intake = server.ReadingIntake({}, log=self.logs.append)
        self.assertTrue(intake.on_telemetry(self.telemetry(1)))
        self.assertEqual(self.saved()[0]["verified"], "")

    def test_garbage_and_html_device_ids_are_rejected(self):
        self.assertFalse(self.intake.on_telemetry(b"not json"))
        self.assertFalse(self.intake.on_telemetry(b'{"seq":1,"device":"<script>"}'))
        self.assertFalse(self.intake.on_signature(b'{"seq":1}'))
        self.assertEqual(self.saved(), [])

    def test_pubkey_list_parsing(self):
        self.assertEqual(server.parse_pubkeys(f"eve-1={self.pubhex.upper()}"), {"eve-1": self.pubhex})
        with self.assertRaises(SystemExit):
            server.parse_pubkeys("eve-1=abc")


if __name__ == "__main__":
    unittest.main()
