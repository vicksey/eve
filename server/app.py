# EVE server: signed EMQX MQTT/TLS intake, durable CSV receipts, and existing dashboard.
#   pip install -r server/requirements.txt
#   Optional settings: server/.env.example (never commit server/.env)
#   python server/app.py
# Dashboard:  http://localhost:5000          (add ?demo for fake data)
#
# Data paths
#   Default: ESP32 --MQTT/TLS--> EMQX --MQTT/TLS--> this server --CSV--> dashboard
#   Explicit local development EVE_TRANSPORT=http retains ESP32/Node-RED HTTP intake.
#   The server subscribes to iot/<TEAM_ID>/telemetry and iot/<TEAM_ID>/telemetry/sig.
#   With a trusted public key for a device (EVE_DEVICE_PUBKEYS, copied from the Serial Monitor),
#   a reading is saved only if its ATECC608A signature is valid and its seq is newer than the
#   last one saved for that device (rejects forged and replayed readings).
#
# API
#   Dashboard and GET APIs need a login (/login). Allowed usernames: EVE_DASHBOARD_USERS in
#   server/.env; EVE_DASHBOARD_PASSWORD is a shared password (blank = any non-empty password).
#   /api/* and login attempts are rate limited per client IP (429 + Retry-After).
#
#   GET  /api/readings?device=eve-1&limit=90   latest readings, oldest first
#                     &since=<time>            only readings newer than <time>
#   GET  /api/devices                          device IDs that have sent data
#   POST /api/readings                         local ESP32/Node-RED uploads; disabled in MQTT
#                                              mode (startup rejects any HTTP bypass)

import csv
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import time
import tempfile
from collections import deque
from datetime import datetime, timedelta
from threading import Lock

from flask import Flask, jsonify, redirect, request, session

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
            value = value.strip()
            if value.startswith('"'):
                value = json.loads(value)  # preserves quotes/backslashes in generated secret values
            elif value.startswith("'") and value.endswith("'"):
                value = value[1:-1]
            os.environ.setdefault(key.strip(), value)


load_env_file(os.environ.get("EVE_ENV_FILE", os.path.join(HERE, ".env")))

# Files in server/dashboard/ are served at the site root (/, /css/..., /js/...).
app = Flask(__name__, static_folder=os.path.join(HERE, "dashboard"), static_url_path="")
CSV_PATH = os.environ.get("EVE_CSV_PATH", os.path.join(HERE, "demo_readings.csv"))
if not os.path.isabs(CSV_PATH):
    CSV_PATH = os.path.join(REPO, CSV_PATH)
ORIGINAL_CSV = os.path.realpath(os.path.join(HERE, "readings.csv"))
HEALTH_FIELDS = ["boot_id", "sequence", "uptime_ms", "sample_age_ms",
                 "wifi_rssi", "free_heap", "queued", "dropped"]
FIELDS = ["time", "device", "soil_raw", "soil_pct", "temp_c", "humidity"] + HEALTH_FIELDS + ["seq", "verified", "payload_sha256", "signature"]
STORAGE_LOCK = Lock()
DEVICE_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")  # also keeps HTML out of the dashboard

MQTT_HOST = os.environ.get("EVE_MQTT_HOST", "")
MQTT_PORT = int(os.environ.get("EVE_MQTT_PORT", "8883"))
MQTT_USER = os.environ.get("EVE_MQTT_USER", "")
MQTT_PASS = os.environ.get("EVE_MQTT_PASS", "")
TEAM_ID = os.environ.get("EVE_TEAM_ID", "T27")
CA_FILE = os.environ.get("EVE_CA_FILE", os.path.join(REPO, "certs", "broker_root.pem"))
# Cloud demo is the secure default. Local HTTP development must be explicitly selected.
TRANSPORT = os.environ.get("EVE_TRANSPORT", "mqtt").lower()
if TRANSPORT not in ("http", "mqtt"):
    raise SystemExit("EVE_TRANSPORT must be http or mqtt")
ALLOW_HTTP_POST = os.environ.get("EVE_ALLOW_HTTP_POST", "0" if TRANSPORT == "mqtt" else "1") == "1"
MAX_PENDING = 128
STATUS_LOCK = Lock()
BROKER_CONNECTED = False
DEVICE_STATUS = {}
SIG_WAIT_S = 15  # how long a reading waits for its signature message

# Dashboard login. Usernames come from server/.env; a blank shared password accepts any
# non-empty password (temporary, for the class demo). A random key means logins reset on restart.
DASHBOARD_USERS = frozenset(u.strip().lower() for u in os.environ.get("EVE_DASHBOARD_USERS", "").split(",")
                            if u.strip())
DASHBOARD_PASSWORD = os.environ.get("EVE_DASHBOARD_PASSWORD", "")
app.secret_key = os.environ.get("EVE_SECRET_KEY") or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  PERMANENT_SESSION_LIFETIME=timedelta(hours=8))


def parse_pubkeys(text):
    """'eve-1=<128 hex>,eve-2=<128 hex>' -> {"eve-1": "<hex>", ...}"""
    keys = {}
    for part in filter(None, (p.strip() for p in text.split(","))):
        device, _, key = part.partition("=")
        key = key.strip().lower()
        if not DEVICE_RE.fullmatch(device.strip()) or not re.fullmatch(r"[0-9a-f]{128}", key):
            raise SystemExit(f"EVE_DEVICE_PUBKEYS: can't read '{part[:40]}...' (want device=<128 hex>)")
        keys[device.strip()] = key
    return keys


TRUSTED_PUBKEYS = parse_pubkeys(os.environ.get("EVE_DEVICE_PUBKEYS", ""))


# ---------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------

def ensure_storage():
    """Create the CSV and header even before the first sensor reading arrives."""
    if os.path.realpath(CSV_PATH) == ORIGINAL_CSV:
        raise RuntimeError("Original reliability CSV is read-only; use server/demo_readings.csv")
    with STORAGE_LOCK:
        if os.path.exists(CSV_PATH) and os.path.getsize(CSV_PATH):
            with open(CSV_PATH, newline="") as f:
                reader = csv.DictReader(f)
                if reader.fieldnames and set(FIELDS).issubset(reader.fieldnames):
                    return
                old_rows = list(reader)
                fields = list(dict.fromkeys(FIELDS + (reader.fieldnames or [])))
            # Preserve old recordings when adding reliability columns. Replace
            # atomically so interruption cannot leave a half-rewritten CSV.
            temp_path = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", newline="", delete=False,
                                                 dir=os.path.dirname(CSV_PATH)) as f:
                    temp_path = f.name
                    writer = csv.DictWriter(f, fieldnames=fields)
                    writer.writeheader()
                    writer.writerows(old_rows)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(temp_path, CSV_PATH)
            finally:
                if temp_path and os.path.exists(temp_path):
                    os.unlink(temp_path)
            return
        with open(CSV_PATH, "a", newline="") as f:
            if f.tell() == 0:
                csv.DictWriter(f, fieldnames=FIELDS).writeheader()


class DuplicateConflict(ValueError):
    pass


def reading_identity(row):
    boot, sequence = row.get("boot_id"), row.get("sequence")
    try:
        if isinstance(sequence, bool) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", boot or ""):
            return None
        value = int(sequence)
        if str(value) != str(sequence) or not 1 <= value <= 0xFFFFFFFF:
            return None
        return row["device"], boot, value
    except (ValueError, TypeError, KeyError):
        return None


def storage_ack(data, digest):
    return f"stored:v1:{data['boot_id']}:{data['sequence']}:{digest}"


def sync_storage_directory():
    directory = os.open(os.path.dirname(os.path.abspath(CSV_PATH)), os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def save_row(row):
    """Atomic CSV update, serialized deduplication, and fsync before success.

    The demo is a single server process. CSV itself is the durable dedup index;
    no separate database can get out of sync with the displayed recordings.
    """
    ensure_storage()
    with STORAGE_LOCK:
        with open(CSV_PATH, newline="") as f:
            reader = csv.DictReader(f)
            fields, rows = reader.fieldnames, list(reader)
        identity = reading_identity(row)
        if identity:
            for existing in rows:
                if reading_identity(existing) == identity:
                    if existing.get("payload_sha256") != row.get("payload_sha256"):
                        raise DuplicateConflict("Same device/boot/sequence with a different payload")
                    # A lost ACK is retried, never appended a second time. Confirm
                    # the existing bytes are durable before issuing another ACK.
                    with open(CSV_PATH, "a") as f:
                        f.flush()
                        os.fsync(f.fileno())
                    sync_storage_directory()
                    return False
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", newline="", delete=False,
                                             dir=os.path.dirname(os.path.abspath(CSV_PATH))) as f:
                temp_path = f.name
                writer = csv.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
                writer.writerow(row)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, CSV_PATH)
            # Persist the replacement name too (our supported demo platform is macOS/Linux).
            sync_storage_directory()
        finally:
            if temp_path and os.path.exists(temp_path):
                os.unlink(temp_path)
        return True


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
        "soil_raw": to_num(row.get("soil_raw")),
        **{key: row.get(key) if key == "boot_id" else to_num(row.get(key))
           for key in HEALTH_FIELDS},
        "seq": int(seq) if seq is not None else None,
        "verified": verified,  # True = valid ATECC608A signature, None = not checked
    }


def make_row(data, verified=""):
    row = {"time": datetime.now().isoformat(timespec="microseconds")}
    row.update({k: data.get(k) for k in FIELDS[1:] if k != "verified"})
    # Accept main's earlier payload names without discarding their health data.
    if row.get("wifi_rssi") is None:
        row["wifi_rssi"] = data.get("rssi")
    if row.get("uptime_ms") is None:
        uptime_s = to_num(data.get("uptime_s"))
        row["uptime_ms"] = int(uptime_s * 1000) if uptime_s is not None else None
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
    except (InvalidSignature, ValueError, TypeError):
        return False


# ---------------------------------------------------------------------
# Readings from the broker
# ---------------------------------------------------------------------

class ReadingIntake:
    """Verify exact telemetry bytes, persist once, then ACK over the trusted broker.

    Replayed deliveries of an already stored, identical reading are idempotent:
    they reissue the ACK so response loss cannot strand the ESP32's queue.
    """

    def __init__(self, pubkeys, clock=time.monotonic, log=print, acknowledge=None):
        self.pubkeys, self.clock, self.log = pubkeys, clock, log
        self.acknowledge = acknowledge or (lambda device, receipt: None)
        self.lock = Lock()
        self.pending, self.early_sigs, self.last_seq = {}, {}, {}
        for row in load_rows():
            seq = to_num(row.get("seq"))
            if seq is not None and row.get("verified") == "yes":
                self.last_seq[row["device"]] = max(self.last_seq.get(row["device"], -1), int(seq))

    def _expire(self):
        now = self.clock()
        for key, (_, _, at) in list(self.pending.items()):
            if now - at > SIG_WAIT_S:
                del self.pending[key]
                self.log(f"REJECTED {key[0]} seq {key[1]}: no signature arrived")
        for key, (_, at) in list(self.early_sigs.items()):
            if now - at > SIG_WAIT_S:
                del self.early_sigs[key]

    def expire(self):
        with self.lock:
            self._expire()

    def _accept(self, data, payload, signature):
        device, seq = data["device"], data["seq"]
        digest = hashlib.sha256(payload).hexdigest()
        existing = next((r for r in load_rows() if reading_identity(r) == reading_identity(data)), None)
        if existing:
            if existing.get("verified") != "yes" or existing.get("payload_sha256") != digest:
                self.log(f"REJECTED {device} seq {seq}: identity/payload conflict")
                return False
        elif seq <= self.last_seq.get(device, -1):
            self.log(f"REJECTED {device} seq {seq}: replay/out-of-order")
            return False
        row = make_row(data, "yes")
        row.update(payload_sha256=digest, signature=signature)
        saved = save_row(row)  # Any storage exception prevents ACK and counter advancement.
        self.last_seq[device] = max(self.last_seq.get(device, -1), seq)
        self.log(f"{'SAVED' if saved else 'DUPLICATE (not saved again)'} {device} seq {seq}: signature valid")
        self.acknowledge(device, storage_ack(data, digest))
        return True

    def on_telemetry(self, payload):
        if len(payload) > 2048:
            return False
        try:
            data = json.loads(payload)
            device, seq = data["device"], data["seq"]
            if (not isinstance(device, str) or not DEVICE_RE.fullmatch(device) or
                    type(seq) is not int or not 1 <= seq <= 0xFFFFFFFF or not reading_identity(data)):
                return False
        except (ValueError, KeyError, TypeError):
            self.log("REJECTED malformed telemetry")
            return False
        with self.lock:
            self._expire()
            if device not in self.pubkeys:
                self.log(f"REJECTED {device}: no trusted public key")
                return False
            key = (device, seq)
            if len(self.pending) >= MAX_PENDING and key not in self.pending:
                return False
            self.pending[key] = (payload, data, self.clock())
            if key in self.early_sigs:
                return self._check(key, self.early_sigs.pop(key)[0])
            return None

    def on_signature(self, payload):
        if len(payload) > 512:
            return False
        try:
            msg = json.loads(payload)
            key, sig = (msg["device"], msg["seq"]), msg["sig"]
            if (not isinstance(key[0], str) or key[0] not in self.pubkeys or
                    type(key[1]) is not int or not 1 <= key[1] <= 0xFFFFFFFF or
                    not isinstance(sig, str) or not re.fullmatch(r"[0-9a-fA-F]{128}", sig)):
                return False
        except (ValueError, KeyError, TypeError):
            self.log("REJECTED malformed signature")
            return False
        with self.lock:
            self._expire()
            if key not in self.pending:
                if len(self.early_sigs) >= MAX_PENDING:
                    return False
                self.early_sigs[key] = (sig, self.clock())
                return None
            return self._check(key, sig)

    def _check(self, key, sig):
        payload, data, _ = self.pending.pop(key)
        if not verify_signature(self.pubkeys[key[0]], payload, sig):
            self.log(f"REJECTED {key[0]} seq {key[1]}: INVALID signature")
            return False
        return self._accept(data, payload, sig)


def record_device_status(topic_device, payload):
    try:
        data = json.loads(payload)
        if (not DEVICE_RE.fullmatch(topic_device) or data.get("device") != topic_device or
                type(data.get("online")) is not bool):
            return False
    except (ValueError, TypeError, AttributeError):
        return False
    with STATUS_LOCK:
        DEVICE_STATUS[topic_device] = {"online": data["online"], "boot_id": data.get("boot_id"),
                                       "received_at": datetime.now().isoformat(timespec="seconds")}
    return True


def validate_mqtt_config():
    if not MQTT_HOST or ":" in MQTT_HOST or "/" in MQTT_HOST:
        raise SystemExit("Set EVE_MQTT_HOST to the deployment DNS hostname, without a URL scheme")
    if MQTT_PORT != 8883:
        raise SystemExit("This demo requires MQTT/TLS port 8883")
    if not MQTT_USER or not MQTT_PASS or MQTT_PASS == "change-me":
        raise SystemExit("Configure the server's separate MQTT credentials in the ignored server/.env")
    if not TRUSTED_PUBKEYS:
        raise SystemExit("Set EVE_DEVICE_PUBKEYS from the board's trusted Serial public key; unsigned intake is forbidden")
    if not os.path.isfile(CA_FILE):
        raise SystemExit("Broker CA file is missing")
    if ALLOW_HTTP_POST:
        raise SystemExit("Disable HTTP uploads in MQTT demo mode to prevent bypassing signature checks")


def start_mqtt(intake):
    """Existing bridge runs inside Flask's process, so no extra service/paid host is needed."""
    import paho.mqtt.client as mqtt
    import ssl

    validate_mqtt_config()
    prefix = f"iot/{TEAM_ID}"
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"eve-server-{TEAM_ID}-{os.getpid()}")
    client.username_pw_set(MQTT_USER, MQTT_PASS)
    client.tls_set_context(ssl.create_default_context(cafile=CA_FILE))
    client.will_set(prefix + "/server/status", '{"online":false}', qos=1, retain=True)

    def acknowledge(device, receipt):
        result = client.publish(prefix + "/ack/" + device, receipt, qos=1, retain=False)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            print("ACK publish failed; device will retry and the CSV will deduplicate", flush=True)

    intake.acknowledge = acknowledge

    def on_connect(client, userdata, flags, reason_code, properties):
        global BROKER_CONNECTED
        with STATUS_LOCK:
            BROKER_CONNECTED = not reason_code.is_failure
        if reason_code.is_failure:
            print(f"MQTT connection rejected: {reason_code}", flush=True)
            return
        client.subscribe([(prefix + "/telemetry", 1), (prefix + "/telemetry/sig", 1),
                          (prefix + "/status/+", 1), (prefix + "/pubkey", 1)])
        client.publish(prefix + "/server/status", '{"online":true}', qos=1, retain=True)
        print("MQTT connected over verified TLS; listening for signed telemetry", flush=True)

    def on_disconnect(client, userdata, flags, reason_code, properties):
        global BROKER_CONNECTED
        with STATUS_LOCK:
            BROKER_CONNECTED = False
        print("MQTT disconnected; automatic reconnect enabled", flush=True)

    def on_message(client, userdata, msg):
        try:
            if msg.topic == prefix + "/telemetry":
                intake.on_telemetry(msg.payload)
            elif msg.topic == prefix + "/telemetry/sig":
                intake.on_signature(msg.payload)
            elif msg.topic.startswith(prefix + "/status/"):
                record_device_status(msg.topic.rsplit("/", 1)[-1], msg.payload)
            # Broker-published public keys are never enrolled automatically.
        except (OSError, DuplicateConflict) as error:
            print(f"Storage/identity error ({type(error).__name__}); no ACK issued", flush=True)

    client.on_connect, client.on_disconnect, client.on_message = on_connect, on_disconnect, on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect_async(MQTT_HOST, MQTT_PORT, keepalive=30)
    client.loop_start()
    return client


# ---------------------------------------------------------------------
# Rate limiting and login
# ---------------------------------------------------------------------

class RateLimiter:
    """Sliding window: at most `limit` requests per `window_s` seconds for each key (client IP)."""

    def __init__(self, limit, window_s=60, clock=time.monotonic):
        self.limit, self.window_s, self.clock = limit, window_s, clock
        self.hits, self.lock = {}, Lock()

    def check(self, key):
        """Returns 0 if allowed (and counts the request), else seconds until the next is allowed."""
        now = self.clock()
        with self.lock:
            if len(self.hits) > 1024:  # forget idle clients so the table can't grow without bound
                self.hits = {k: q for k, q in self.hits.items() if q and now - q[-1] < self.window_s}
            q = self.hits.setdefault(key, deque())
            while q and now - q[0] >= self.window_s:
                q.popleft()
            if len(q) >= self.limit:
                return max(1, math.ceil(self.window_s - (now - q[0])))
            q.append(now)
            return 0

    def reset(self):
        with self.lock:
            self.hits.clear()


# The dashboard polls about 24 API requests a minute per open tab.
API_LIMITER = RateLimiter(int(os.environ.get("EVE_API_RATE_LIMIT", "120")))
LOGIN_LIMITER = RateLimiter(int(os.environ.get("EVE_LOGIN_RATE_LIMIT", "10")))
LOGIN_PAGE = os.path.join(HERE, "login.html")


def login_page(message="", status=200):
    with open(LOGIN_PAGE, encoding="utf-8") as f:
        page = f.read()
    error = f'<p class="error" role="alert">{message}</p>' if message else ""  # fixed strings only
    return page.replace("<!--ERROR-->", error), status, {"Content-Type": "text/html; charset=utf-8"}


def audit(event):
    print(f"{datetime.now().isoformat(timespec='seconds')} {event} ip={request.remote_addr}", flush=True)


@app.before_request
def rate_limit_and_require_login():
    path, method = request.path, request.method
    limiter = API_LIMITER if path.startswith("/api/") else LOGIN_LIMITER if (path, method) == ("/login", "POST") else None
    if limiter:
        retry = limiter.check(request.remote_addr or "unknown")
        if retry:
            headers = {"Retry-After": str(retry)}
            if limiter is LOGIN_LIMITER:
                audit("LOGIN RATE-LIMITED")
                body, status, page_headers = login_page("Too many login attempts. Try again in a minute.", 429)
                return body, status, {**page_headers, **headers}
            return jsonify(error="Too many requests"), 429, headers
    if path in ("/login", "/logout") or path.startswith(("/css/", "/js/")):
        return None
    if (path, method) == ("/api/readings", "POST"):
        return None  # device upload: guarded by transport mode and EVE_ALLOW_HTTP_POST instead
    if session.get("user") in DASHBOARD_USERS:
        return None
    if path.startswith("/api/"):
        return jsonify(error="Login required"), 401
    return redirect("/login")


@app.get("/login")
def show_login():
    if session.get("user") in DASHBOARD_USERS:
        return redirect("/")
    return login_page()


@app.post("/login")
def do_login():
    user = request.form.get("username", "").strip().lower()
    password = request.form.get("password", "")
    password_ok = bool(password) and (not DASHBOARD_PASSWORD or
                                      hmac.compare_digest(password.encode(), DASHBOARD_PASSWORD.encode()))
    if user in DASHBOARD_USERS and password_ok:
        session.clear()
        session["user"] = user
        session.permanent = True
        audit(f"LOGIN OK user={user}")
        return redirect("/")
    # Unknown names aren't logged: people sometimes type a password into the username box.
    audit(f"LOGIN FAILED user={user if user in DASHBOARD_USERS else '<unknown>'}")
    return login_page("Invalid username or password.", 401)


@app.post("/logout")
def logout():
    if session.get("user"):
        audit(f"LOGOUT user={session['user']}")
    session.clear()
    return redirect("/login")


# ---------------------------------------------------------------------
# HTTP routes
# ---------------------------------------------------------------------

@app.get("/")
def dashboard():
    return app.send_static_file("index.html")


@app.get("/api/me")
def whoami():
    return jsonify(user=session.get("user"))


@app.post("/api/readings")
def add_reading():
    if TRANSPORT == "mqtt" or not ALLOW_HTTP_POST:
        return "HTTP uploads are disabled: readings come from the MQTT broker", 403
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return "Expected a JSON object", 400
    if not isinstance(data.get("device"), str) or not DEVICE_RE.fullmatch(data["device"]):
        return "Expected a device ID of letters, digits, '-' or '_'", 400
    if ("boot_id" in data or "sequence" in data) and not reading_identity(data):
        return "Expected valid boot_id and positive integer sequence", 400
    row = make_row(data)
    row["payload_sha256"] = hashlib.sha256(request.get_data()).hexdigest()
    try:
        save_row(row)
    except DuplicateConflict:
        return "Conflicting reading identity", 409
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
    with STATUS_LOCK:
        devices = set(DEVICE_STATUS)
    return jsonify(sorted(devices | {r["device"] for r in load_rows() if r.get("device")}))


@app.get("/api/status")
def get_status():
    with STATUS_LOCK:
        return jsonify(transport=TRANSPORT, mqtt_connected=BROKER_CONNECTED,
                       devices=dict(DEVICE_STATUS))


if __name__ == "__main__":
    if TRANSPORT == "mqtt":
        validate_mqtt_config()
    ensure_storage()
    print(f"Readings are saved to {CSV_PATH}", flush=True)
    if not DASHBOARD_USERS:
        print("WARNING: EVE_DASHBOARD_USERS is empty in server/.env; nobody can log in", flush=True)
    elif not DASHBOARD_PASSWORD:
        print("WARNING: EVE_DASHBOARD_PASSWORD is blank; any password works for "
              + ", ".join(sorted(DASHBOARD_USERS)), flush=True)
    if TRANSPORT == "mqtt":
        start_mqtt(ReadingIntake(TRUSTED_PUBKEYS))
    else:
        print("Explicit local HTTP development mode (no cloud connection)", flush=True)
    default_host = "0.0.0.0" if TRANSPORT == "http" else "127.0.0.1"
    app.run(host=os.environ.get("EVE_HTTP_HOST", default_host), port=5000, use_reloader=False)
