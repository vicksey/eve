# EVE server: receives readings from the ESP32 and serves the dashboard.
#   pip install flask
#   python server/app.py
# Dashboard:  http://localhost:5000          (add ?demo for fake data)
# ESP32 POSTs JSON to http://<this-laptop-ip>:5000/api/readings
#
# API
#   POST /api/readings                         save one reading (from the ESP32)
#   GET  /api/readings?device=eve-1&limit=90   latest readings, oldest first
#                     &since=<time>            only readings newer than <time>
#   GET  /api/devices                          device IDs that have sent data

import csv
import math
import os
from datetime import datetime
from threading import Lock

from flask import Flask, jsonify, request

HERE = os.path.dirname(os.path.abspath(__file__))

# Files in server/dashboard/ are served at the site root (/, /css/..., /js/...).
app = Flask(__name__, static_folder=os.path.join(HERE, "dashboard"), static_url_path="")
CSV_PATH = os.path.join(HERE, "readings.csv")
FIELDS = ["time", "device", "soil_raw", "soil_pct", "temp_c", "humidity"]
STORAGE_LOCK = Lock()


def ensure_storage():
    """Create the CSV and header even before the first sensor reading arrives."""
    with STORAGE_LOCK:
        with open(CSV_PATH, "a", newline="") as f:
            if f.tell() == 0:
                csv.DictWriter(f, fieldnames=FIELDS).writeheader()


def save_row(row):
    # Flask handles requests on multiple threads. Keep each append and any
    # initial header together, and finish writing before acknowledging the ESP32.
    with STORAGE_LOCK:
        with open(CSV_PATH, "a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            if f.tell() == 0:
                writer.writeheader()
            writer.writerow(row)
            f.flush()
            os.fsync(f.fileno())


def load_rows():
    with STORAGE_LOCK:
        if not os.path.exists(CSV_PATH):
            return []
        with open(CSV_PATH, newline="") as f:
            return list(csv.DictReader(f))


def to_num(value):
    """CSV cell -> float, or None if empty / not a number."""
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def to_json(row):
    """A CSV row as the dashboard expects it. Missing sensors become null."""
    soil = to_num(row.get("soil_pct"))
    return {
        "time": row["time"],
        "device": row["device"],
        "soil_pct": soil if soil is not None and soil >= 0 else None,  # firmware sends -1 = no soil sensor
        "temp_c": to_num(row.get("temp_c")),
        "humidity": to_num(row.get("humidity")),
    }


@app.get("/")
def dashboard():
    return app.send_static_file("index.html")


@app.post("/api/readings")
def add_reading():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return "Expected a JSON object", 400
    if not isinstance(data.get("device"), str) or not data["device"].strip():
        return "Expected a nonempty device ID", 400
    row = {"time": datetime.now().isoformat(timespec="seconds")}
    row.update({k: data.get(k) for k in FIELDS[1:]})

    save_row(row)
    print(f"Saved reading to {CSV_PATH}: {row}", flush=True)
    # TODO: check per-plant thresholds here and send an email alert.
    return "OK"


@app.get("/api/readings")
def get_readings():
    device = request.args.get("device")
    since = request.args.get("since")  # times are ISO strings, so string comparison works
    limit = max(1, min(request.args.get("limit", default=100, type=int), 5000))

    rows = [
        r for r in load_rows()
        if (not device or r["device"] == device) and (not since or r["time"] > since)
    ]
    return jsonify([to_json(r) for r in rows[-limit:]])


@app.get("/api/devices")
def get_devices():
    return jsonify(sorted({r["device"] for r in load_rows() if r.get("device")}))


ensure_storage()


if __name__ == "__main__":
    print(f"Readings are saved to {CSV_PATH}", flush=True)
    app.run(host="0.0.0.0", port=5000)
