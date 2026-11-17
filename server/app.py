# EVE server: receives readings from the ESP32 and serves the dashboard.
#   pip install flask
#   python server/app.py
# Dashboard:  http://localhost:5000
# ESP32 POSTs JSON to http://<this-laptop-ip>:5000/api/readings

import csv
import os
from datetime import datetime

from flask import Flask, request

HERE = os.path.dirname(__file__)

# Files in server/dashboard/ are served at the site root (/, /css/..., /js/...).
app = Flask(__name__, static_folder=os.path.join(HERE, "dashboard"), static_url_path="")
CSV_PATH = os.path.join(HERE, "readings.csv")
FIELDS = ["time", "device", "soil_raw", "soil_pct", "temp_c", "humidity"]


@app.get("/")
def dashboard():
    return app.send_static_file("index.html")


@app.post("/api/readings")
def add_reading():
    data = request.get_json()
    row = {"time": datetime.now().isoformat(timespec="seconds")}
    row.update({k: data.get(k) for k in FIELDS[1:]})

    new_file = not os.path.exists(CSV_PATH)
    with open(CSV_PATH, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        if new_file:
            writer.writeheader()
        writer.writerow(row)

    print(row)
    # TODO: check per-plant thresholds here and send an email alert.
    return "OK"


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
