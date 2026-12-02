#!/usr/bin/env python3
"""Check EVE's ATECC608A signatures on your laptop.

1) From a saved Serial log (pio device monitor -f log2file, or copy-paste into serial.txt):
     python3 tools/verify_signature.py --log serial.txt
   Uses the "Device public key" printed at boot (or --pubkey) and checks every PUB/SIG pair.

2) One message:
     python3 tools/verify_signature.py --pubkey <128 hex> --msg '<telemetry JSON>' --sig <128 hex>
   Change one digit of the message and run it again: it must say INVALID.

Trust the public key only from a trusted place (the Serial Monitor, in person), not from the broker.
Needs: pip install cryptography
"""

import argparse
import re
import sys

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

HEX128 = re.compile(r"\b[0-9a-fA-F]{128}\b")


def verify(pubkey_hex, message, sig_hex):
    try:
        key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b"\x04" + bytes.fromhex(pubkey_hex))
        sig = bytes.fromhex(sig_hex)
        if len(sig) != 64:
            return False
        der = utils.encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big"))
        key.verify(der, message.encode(), ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def pairs_from_log(text):
    """Yields (pubkey or None, json, sig) for each PUB line followed by a SIG line."""
    pubkey, pending = None, None
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("Device public key") and i + 1 < len(lines):
            m = HEX128.search(lines[i + 1])
            if m:
                pubkey = m.group(0)
        elif line.startswith("PUB "):
            m = re.search(r"\{.*\}", line)  # the exact JSON bytes that were signed
            pending = m.group(0) if m else None
        elif line.startswith("SIG ") and pending:
            m = HEX128.search(line)
            if m:
                yield pubkey, pending, m.group(0)
            pending = None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--log")
    p.add_argument("--pubkey")
    p.add_argument("--msg")
    p.add_argument("--sig")
    p.add_argument("--tamper", action="store_true", help="also prove a modified version of each actual message fails")
    a = p.parse_args()

    if a.log:
        with open(a.log, errors="replace") as f:
            text = f.read()
        good = bad = 0
        for logged_key, msg, sig in pairs_from_log(text):
            key = a.pubkey or logged_key
            if not key:
                sys.exit("No public key: pass --pubkey or include the boot output in the log.")
            ok = verify(key, msg, sig)
            good, bad = good + ok, bad + (not ok)
            print(f"{'VALID  ' if ok else 'INVALID'}   {msg}")
            if a.tamper:
                # Keep the original actual telemetry and signature; change its bytes.
                rejected = not verify(key, msg + " ", sig)
                print("MODIFIED message rejected: " + ("PASS" if rejected else "FAIL"))
                if not rejected: bad += 1
        print(f"{good} valid, {bad} invalid")
        sys.exit(1 if bad or not good else 0)

    if not (a.pubkey and a.msg and a.sig):
        p.error("use --log FILE, or all of --pubkey, --msg and --sig")
    ok = verify(a.pubkey, a.msg, a.sig)
    print("VALID" if ok else "INVALID")
    if a.tamper:
        rejected = not verify(a.pubkey, a.msg + " ", a.sig)
        print("MODIFIED message rejected: " + ("PASS" if rejected else "FAIL"))
        ok = ok and rejected
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
