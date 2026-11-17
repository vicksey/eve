"""Run with: python3 -m unittest discover -s server -p 'test_*.py'."""

import csv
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


if __name__ == "__main__":
    unittest.main()
