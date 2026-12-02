#!/usr/bin/env python3
"""Lab 6 checklist item 3, live: "If you can publish to their topics, does fake telemetry get noticed?"

Publishes three bad readings to the broker and lets you watch server/app.py reject them:
  1. unsigned  - a made-up reading with no signature           -> "no signature arrived" (after ~15 s)
  2. forged    - a made-up reading with a random signature      -> "INVALID signature"
  3. replay    - captures one REAL signed pair from the board,
                 waits for it to be saved, then re-publishes it -> "replay"

Needs a broker credential that may PUBLISH to iot/<TEAM_ID>/# (e.g. a test credential; give the
server's own credential subscribe-only rights). Reads the broker settings from server/.env:
    EVE_ATTACK_USER=...   EVE_ATTACK_PASS=...   (falls back to EVE_MQTT_USER / EVE_MQTT_PASS)
Run with the board and server/app.py running and EVE_DEVICE_PUBKEYS set:
    python3 tools/attack_demo.py
"""

import json
import os
import secrets
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
from app import CA_FILE, MQTT_HOST, MQTT_PORT, TEAM_ID  # noqa: E402  (also loads server/.env)

import paho.mqtt.client as mqtt  # noqa: E402

USER = os.environ.get("EVE_ATTACK_USER") or os.environ.get("EVE_MQTT_USER", "")
PASS = os.environ.get("EVE_ATTACK_PASS") or os.environ.get("EVE_MQTT_PASS", "")
T_TEL, T_SIG = f"iot/{TEAM_ID}/telemetry", f"iot/{TEAM_ID}/telemetry/sig"

captured = {}  # seq -> {"tel": bytes, "sig": bytes}
got_pair = threading.Event()


def on_message(client, userdata, msg):
    try:
        seq = json.loads(msg.payload)["seq"]
    except (ValueError, KeyError, TypeError):
        return
    entry = captured.setdefault(seq, {})
    entry["tel" if msg.topic == T_TEL else "sig"] = msg.payload
    if "tel" in entry and "sig" in entry:
        got_pair.set()


def main():
    if not MQTT_HOST:
        sys.exit("Set EVE_MQTT_HOST etc. in server/.env first.")
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"eve-attack-{os.getpid()}")
    client.username_pw_set(USER, PASS)
    client.tls_set(ca_certs=CA_FILE)
    client.on_message = on_message
    client.connect(MQTT_HOST, MQTT_PORT, keepalive=60)
    client.subscribe([(T_TEL, 0), (T_SIG, 0)])
    client.loop_start()

    fake = {"seq": 999999999, "device": "eve-1", "soil_raw": 3000, "soil_pct": 0,
            "temp_c": 45.0, "humidity": 5.0, "rssi": -40, "uptime_s": 1}

    print("1) Publishing an UNSIGNED fake reading (soil 0%, 45 C)...")
    client.publish(T_TEL, json.dumps(fake, separators=(",", ":")))
    time.sleep(1)

    print("2) Publishing a fake reading with a FORGED signature...")
    fake["seq"] += 1
    client.publish(T_TEL, json.dumps(fake, separators=(",", ":")))
    client.publish(T_SIG, json.dumps({"device": "eve-1", "seq": fake["seq"], "sig": secrets.token_hex(64)}))
    time.sleep(1)

    print("3) Waiting up to 60 s to capture one real signed reading from the board...")
    if not got_pair.wait(60):
        print("   No signed reading seen: is the board publishing? Skipping the replay test.")
    else:
        seq = next(s for s, e in captured.items() if "tel" in e and "sig" in e)
        print(f"   Captured seq {seq}. Waiting 5 s so the server saves it, then replaying it...")
        time.sleep(5)
        client.publish(T_TEL, captured[seq]["tel"])
        client.publish(T_SIG, captured[seq]["sig"])
    time.sleep(2)
    client.loop_stop()
    print("Done. Check the server terminal: all three should be REJECTED, and the dashboard unchanged.")
    print("(The unsigned one is rejected after 15 s, when its signature never arrives.)")


if __name__ == "__main__":
    main()
