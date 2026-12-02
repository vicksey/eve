# EVE server: gets readings from the cloud MQTT broker (Lab 6) and serves the dashboard.
#   pip install -r server/requirements.txt
#   cp server/.env.example server/.env      # then fill in the broker settings (never commit .env)
#   python server/app.py
# Dashboard:  http://localhost:5000          (add ?demo for fake data)
#
# Data path
#   ESP32 --MQTT over TLS--> cloud broker --MQTT over TLS--> this server --CSV--> dashboard
#   The server subscribes to iot/<TEAM_ID>/telemetry and iot/<TEAM_ID>/telemetry/sig.
#   With a trusted public key for a device (EVE_DEVICE_PUBKEYS, copied from the Serial Monitor),
#   a reading is saved only if its ATECC608A signature is valid and its seq is newer than the
#   last one saved for that device (rejects forged and replayed readings).
#
# API
#   GET  /api/readings?device=eve-1&limit=90   latest readings, oldest first
#                     &since=<time>            only readings newer than <time>
#   GET  /api/devices                          device IDs that have sent data
#   POST /api/readings                         dev/testing only (fake_esp32.py); disabled when the
#                                              broker is configured, unless EVE_ALLOW_HTTP_POST=1

import csv
import json
import math
import os
import re
import time
from datetime import datetime
from threading import Lock

from flask import Flask, jsonify, request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)


def load_env_file(path=os.path.join(HERE, ".env")):
    """Minimal .env loader (KEY=value lines). Real environment variables win."""
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env_file()

# Files in server/dashboard/ are served at the site root (/, /css/..., /js/...).
app = Flask(__name__, static_folder=os.path.join(HERE, "dashboard"), static_url_path="")
CSV_PATH = os.path.join(HERE, "readings.csv")
FIELDS = ["time", "device", "soil_raw", "soil_pct", "temp_c", "humidity", "seq", "verified"]
STORAGE_LOCK = Lock()
DEVICE_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")  # also keeps HTML out of the dashboard

MQTT_HOST = os.environ.get("EVE_MQTT_HOST", "")
MQTT_PORT = int(os.environ.get("EVE_MQTT_PORT", "8883"))
MQTT_USER = os.environ.get("EVE_MQTT_USER", "")
MQTT_PASS = os.environ.get("EVE_MQTT_PASS", "")
TEAM_ID = os.environ.get("EVE_TEAM_ID", "T27")
CA_FILE = os.environ.get("EVE_CA_FILE", os.path.join(REPO, "certs", "broker_root.pem"))
ALLOW_HTTP_POST = os.environ.get("EVE_ALLOW_HTTP_POST", "0" if MQTT_HOST else "1") == "1"
SIG_WAIT_S = 15  # how long a reading waits for its signature message


def parse_pubkeys(text):
    """'eve-1=<128 hex>,eve-2=<128 hex>' -> {"eve-1": "<hex>", ...}"""
    keys = {}
    for part in filter(None, (p.strip() for p in text.split(","))):
        device, _, key = part.partition("=")
        key = key.strip().lower()
        if not DEVICE_RE.match(device.strip()) or not re.fullmatch(r"[0-9a-f]{128}", key):
            raise SystemExit(f"EVE_DEVICE_PUBKEYS: can't read '{part[:40]}...' (want device=<128 hex>)")
        keys[device.strip()] = key
    return keys


TRUSTED_PUBKEYS = parse_pubkeys(os.environ.get("EVE_DEVICE_PUBKEYS", ""))


# ---------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------

def ensure_storage():
    """Create the CSV and header before the first reading arrives.
    An older CSV (without seq/verified columns) is rewritten with the new header, keeping its rows."""
    with STORAGE_LOCK:
        if os.path.exists(CSV_PATH) and os.path.getsize(CSV_PATH) > 0:
            with open(CSV_PATH, newline="") as f:
                reader = csv.DictReader(f)
                if reader.fieldnames == FIELDS:
                    return
                rows = list(reader)
            with open(CSV_PATH, "w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(rows)
            return
        with open(CSV_PATH, "a", newline="") as f:
            if f.tell() == 0:
                csv.DictWriter(f, fieldnames=FIELDS).writeheader()


def save_row(row):
    # Flask and the MQTT client run on several threads. Keep each append and any
    # initial header together, and finish writing before reporting success.
    with STORAGE_LOCK:
        with open(CSV_PATH, "a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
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
    seq = to_num(row.get("seq"))
    verified = {"yes": True, "no": False}.get(row.get("verified") or "")
    return {
        "time": row["time"],
        "device": row["device"],
        "soil_pct": soil if soil is not None and soil >= 0 else None,  # firmware sends -1 = no soil sensor
        "temp_c": to_num(row.get("temp_c")),
        "humidity": to_num(row.get("humidity")),
        "seq": int(seq) if seq is not None else None,
        "verified": verified,  # True = valid ATECC608A signature, None = not checked
    }


def make_row(data, verified=""):
    row = {"time": datetime.now().isoformat(timespec="seconds")}
    row.update({k: data.get(k) for k in FIELDS[1:6]})
    row["seq"] = data.get("seq", "")
    row["verified"] = verified
    return row


# ---------------------------------------------------------------------
# Signature check (same maths as tools/verify_signature.py)
# ---------------------------------------------------------------------

def verify_signature(pubkey_hex, message, sig_hex):
    """True if sig_hex (r||s, 128 hex) is a valid ECDSA P-256 / SHA-256 signature of message (bytes)."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, utils
    try:
        key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b"\x04" + bytes.fromhex(pubkey_hex))
        sig = bytes.fromhex(sig_hex)
        if len(sig) != 64:
            return False
        der = utils.encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big"))
        key.verify(der, message, ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError):
        return False


# ---------------------------------------------------------------------
# Readings from the broker
# ---------------------------------------------------------------------

class ReadingIntake:
    """Pairs each telemetry message with its signature message, checks both, and saves.

    Kept free of MQTT so it can be unit-tested: feed it raw payload bytes."""

    def __init__(self, pubkeys, clock=time.monotonic, log=print):
        self.pubkeys = pubkeys
        self.clock = clock
        self.log = log
        self.lock = Lock()
        self.pending = {}  # (device, seq) -> (telemetry bytes, parsed dict, arrival time)
        self.early_sigs = {}  # (device, seq) -> (sig hex, arrival time), if a sig beats its reading
        self.last_seq = {}  # device -> highest seq saved
        for r in load_rows():
            seq = to_num(r.get("seq"))
            if seq is not None and r.get("device"):
                self.last_seq[r["device"]] = max(self.last_seq.get(r["device"], -1), int(seq))

    def _expire(self):
        now = self.clock()
        for key, (_, _, t) in list(self.pending.items()):
            if now - t > SIG_WAIT_S:
                del self.pending[key]
                self.log(f"REJECTED {key[0]} seq {key[1]}: no signature arrived")
        for key, (_, t) in list(self.early_sigs.items()):
            if now - t > SIG_WAIT_S:
                del self.early_sigs[key]

    def _accept(self, data, verified):
        device, seq = data["device"], data["seq"]
        if seq <= self.last_seq.get(device, -1):
            self.log(f"REJECTED {device} seq {seq}: replay (last saved seq {self.last_seq[device]})")
            return False
        save_row(make_row(data, verified))
        self.last_seq[device] = seq
        self.log(f"SAVED    {device} seq {seq} ({'signature valid' if verified == 'yes' else 'UNSIGNED: no trusted key'})")
        return True

    def on_telemetry(self, payload):
        try:
            data = json.loads(payload)
            device, seq = data["device"], data["seq"]
        except (ValueError, KeyError, TypeError):
            self.log(f"REJECTED telemetry: not the expected JSON: {payload[:80]!r}")
            return False
        if not isinstance(device, str) or not DEVICE_RE.match(device) or not isinstance(seq, int):
            self.log(f"REJECTED telemetry: bad device or seq: {payload[:80]!r}")
            return False
        with self.lock:
            self._expire()
            if device not in self.pubkeys:
                return self._accept(data, "")
            key = (device, seq)
            self.pending[key] = (payload, data, self.clock())
            if key in self.early_sigs:
                return self._check(key, self.early_sigs.pop(key)[0])
            return None  # waiting for the signature

    def on_signature(self, payload):
        try:
            msg = json.loads(payload)
            key = (msg["device"], msg["seq"])
            sig = msg["sig"]
        except (ValueError, KeyError, TypeError):
            self.log(f"REJECTED signature message: not the expected JSON: {payload[:80]!r}")
            return False
        with self.lock:
            self._expire()
            if key not in self.pending:
                self.early_sigs[key] = (sig, self.clock())
                return None
            return self._check(key, sig)

    def _check(self, key, sig):
        payload, data, _ = self.pending.pop(key)
        if not verify_signature(self.pubkeys[key[0]], payload, sig):
            self.log(f"REJECTED {key[0]} seq {key[1]}: INVALID signature")
            return False
        return self._accept(data, "yes")


def start_mqtt(intake):
    """Connects to the broker over TLS (verifying its certificate) and feeds messages to intake."""
    import paho.mqtt.client as mqtt

    topic_tel = f"iot/{TEAM_ID}/telemetry"
    topic_sig = f"iot/{TEAM_ID}/telemetry/sig"
    topic_pub = f"iot/{TEAM_ID}/pubkey"
    client_id = f"eve-server-{TEAM_ID}-{os.getpid()}"
    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    except AttributeError:  # paho-mqtt 1.x
        client = mqtt.Client(client_id=client_id)
    client.username_pw_set(MQTT_USER, MQTT_PASS)
    client.tls_set(ca_certs=CA_FILE)  # verifies the broker's certificate chain and host name

    def on_connect(client, userdata, *args):
        rc = args[1]
        if getattr(rc, "is_failure", rc != 0):
            print(f"MQTT: broker refused the connection: {rc}", flush=True)
            return
        print(f"MQTT: connected to {MQTT_HOST}:{MQTT_PORT} over TLS; subscribing to {topic_tel}, {topic_sig}", flush=True)
        client.subscribe([(topic_tel, 0), (topic_sig, 0), (topic_pub, 0)])

    def on_message(client, userdata, msg):
        if msg.topic == topic_tel:
            intake.on_telemetry(msg.payload)
        elif msg.topic == topic_sig:
            intake.on_signature(msg.payload)
        elif msg.topic == topic_pub:
            # Never trust a key that arrives over the broker: only compare it with the trusted one.
            key = msg.payload.decode(errors="replace").strip().lower()
            trusted = key in TRUSTED_PUBKEYS.values()
            print(f"MQTT: broker has public key {key[:16]}... "
                  f"({'matches a trusted key' if trusted else 'NOT in EVE_DEVICE_PUBKEYS'})", flush=True)

    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect_async(MQTT_HOST, MQTT_PORT, keepalive=60)
    client.loop_start()  # background thread; reconnects on its own
    return client


# ---------------------------------------------------------------------
# HTTP routes
# ---------------------------------------------------------------------

@app.get("/")
def dashboard():
    return app.send_static_file("index.html")


@app.post("/api/readings")
def add_reading():
    if not ALLOW_HTTP_POST:
        return "HTTP uploads are disabled: readings come from the MQTT broker", 403
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return "Expected a JSON object", 400
    if not isinstance(data.get("device"), str) or not DEVICE_RE.match(data["device"]):
        return "Expected a device ID of letters, digits, '-' or '_'", 400
    row = make_row(data)
    save_row(row)
    print(f"Saved reading to {CSV_PATH}: {row}", flush=True)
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
    if MQTT_HOST:
        if not os.path.exists(CA_FILE):
            raise SystemExit(f"Broker root CA not found: {CA_FILE}")
        if not TRUSTED_PUBKEYS:
            print("WARNING: EVE_DEVICE_PUBKEYS is empty, so signatures are NOT checked. "
                  "Copy the public key from the Serial Monitor into server/.env.", flush=True)
        else:
            print(f"Checking signatures for: {', '.join(TRUSTED_PUBKEYS)}", flush=True)
        start_mqtt(ReadingIntake(TRUSTED_PUBKEYS))
    else:
        print("EVE_MQTT_HOST not set: no broker connection (dev mode, HTTP POST enabled).", flush=True)
    print(f"HTTP POST /api/readings is {'ENABLED' if ALLOW_HTTP_POST else 'disabled'}", flush=True)
    # The ESP32 no longer connects to this laptop (it talks to the broker), so by default the
    # dashboard is only reachable from this machine. EVE_HTTP_HOST=0.0.0.0 shares it on the LAN.
    app.run(host=os.environ.get("EVE_HTTP_HOST", "127.0.0.1"), port=5000)
