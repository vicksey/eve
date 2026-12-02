#!/usr/bin/env python3
"""Create a PRIVATE server/.env using a masked password prompt. Never overwrites it."""
import getpass
import json
import os
from pathlib import Path
import re
import secrets

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HOST = "o309d1ef.ala.us-east-1.emqxsl.com"


def prompt(label, default):
    return input(f"{label} [{default}]: ").strip() or default


def main():
    path = ROOT / "server" / ".env"
    if path.exists():
        raise SystemExit("server/.env already exists. Edit it privately in your editor; nothing overwritten.")
    host = prompt("EMQX DNS hostname (no scheme)", DEFAULT_HOST)
    if not re.fullmatch(r"[A-Za-z0-9.-]+", host):
        raise SystemExit("Use only the deployment DNS hostname")
    user = prompt("SERVER MQTT username (separate from the ESP32)", "eve-server")
    password = getpass.getpass("Server MQTT password (hidden): ")
    if not password or password != getpass.getpass("Confirm server MQTT password (hidden): "):
        raise SystemExit("Passwords missing or different; nothing saved")
    team = prompt("Team ID", "T27")
    device = prompt("Device ID (must match include/eve_config.h)", "eve-1")
    public_key = input("128-hex Device public key from trusted USB Serial (public): ").strip().lower()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", device) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", team):
        raise SystemExit("Invalid team/device ID; nothing saved")
    if not re.fullmatch(r"[0-9a-f]{128}", public_key):
        raise SystemExit("Copy the complete public key from PUBKEY. Nothing saved.")
    values = dict(EVE_TRANSPORT="mqtt", EVE_MQTT_HOST=host, EVE_MQTT_PORT="8883",
                  EVE_MQTT_USER=user, EVE_MQTT_PASS=password, EVE_TEAM_ID=team,
                  EVE_DEVICE_PUBKEYS=f"{device}={public_key}", EVE_ALLOW_HTTP_POST="0",
                  EVE_HTTP_HOST="127.0.0.1", EVE_CSV_PATH="server/demo_readings.csv",
                  EVE_DASHBOARD_USERS="ericli,vickyzhang,ryanyu", EVE_DASHBOARD_PASSWORD="",
                  EVE_SECRET_KEY=secrets.token_hex(32))
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as f:
        for key, value in values.items():
            f.write(f"{key}={json.dumps(value)}\n")
        f.flush()
        os.fsync(f.fileno())
    print("Saved private server/.env (0600). Password not displayed. Original CSV untouched.")


if __name__ == "__main__":
    main()
