# Pretends to be an ESP32: POSTs a made-up reading to the server every few seconds.
# Handy for testing the dashboard without the board (HTTP dev mode only: with the broker
# configured, POST is off unless EVE_ALLOW_HTTP_POST=1 in server/.env).
#   python server/fake_esp32.py                      # eve-1, every 5 s, no soil sensor
#   python server/fake_esp32.py --device eve-2 --soil --interval 2

import argparse
import json
import random
import time
import urllib.request

parser = argparse.ArgumentParser()
parser.add_argument("--url", default="http://127.0.0.1:5000/api/readings")
parser.add_argument("--device", default="eve-1")
parser.add_argument("--interval", type=float, default=5, help="seconds between readings")
parser.add_argument("--soil", action="store_true", help="also send soil moisture (default: -1 like the real board)")
args = parser.parse_args()

soil, temp, hum = 55.0, 22.0, 50.0
print(f"Sending as {args.device} to {args.url} every {args.interval}s. Ctrl+C to stop.")
while True:
    soil = min(95, max(5, soil - 0.3 + random.uniform(-1, 1)))
    temp = min(36, max(10, temp + random.uniform(-0.3, 0.3)))
    hum = min(85, max(20, hum + random.uniform(-1, 1)))
    body = {
        "device": args.device,
        "soil_raw": -1, "soil_pct": round(soil) if args.soil else -1,
        "temp_c": round(temp, 1), "humidity": round(hum, 1),
    }
    req = urllib.request.Request(args.url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            print(body, "->", r.status, flush=True)
    except OSError as e:
        print("Could not reach server:", e, flush=True)
    time.sleep(args.interval)
