# EVE dashboard server (minimal starting point).
#   pip install flask
#   python server/app.py
# ESP32 POSTs JSON to http://<this-laptop-ip>:5000/api/readings
# Open http://localhost:5000 in a browser to see the latest readings.

import csv
import os
from datetime import datetime

from flask import Flask, request

app = Flask(__name__)
CSV_PATH = os.path.join(os.path.dirname(__file__), "readings.csv")
FIELDS = ["time", "device", "soil_raw", "soil_pct", "temp_c", "humidity"]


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


@app.get("/")
def dashboard():
    rows = []
    if os.path.exists(CSV_PATH):
        with open(CSV_PATH) as f:
            rows = list(csv.DictReader(f))[-20:]

    # TODO: replace this table with charts of historical trends.
    header = "".join(f"<th>{k}</th>" for k in FIELDS)
    body = "".join(
        "<tr>" + "".join(f"<td>{r[k]}</td>" for k in FIELDS) + "</tr>"
        for r in reversed(rows)
    )
    return (
        "<meta http-equiv='refresh' content='10'>"
        "<h1>EVE Dashboard</h1>"
        f"<table border=1><tr>{header}</tr>{body}</table>"
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
