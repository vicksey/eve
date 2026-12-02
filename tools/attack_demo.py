#!/usr/bin/env python3
"""Publish unsigned, forged, modified and replayed telemetry to YOUR team's deployment.

Optional live demo. Requires explicit separate EVE_ATTACK_USER/PASS credentials,
never ACK-publish permission, plus the trusted device public key in server/.env.
Does not generate hardware keys or change any board configuration.
"""
import argparse
import json
import os
import secrets
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'server'))
from app import CA_FILE, MQTT_HOST, MQTT_PORT, TEAM_ID, TRUSTED_PUBKEYS, verify_signature
import paho.mqtt.client as mqtt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', default='eve-1')
    parser.add_argument('--timeout', type=float, default=60)
    args = parser.parse_args()
    user, password = os.environ.get('EVE_ATTACK_USER'), os.environ.get('EVE_ATTACK_PASS')
    if not user or not password or args.device not in TRUSTED_PUBKEYS:
        raise SystemExit('Set separate EVE_ATTACK_USER/PASS and the trusted device public key privately in server/.env.')
    if not MQTT_HOST or MQTT_PORT != 8883:
        raise SystemExit('Configure the deployment hostname and TLS port 8883 first.')
    prefix = f'iot/{TEAM_ID}'
    telemetry, signatures = prefix+'/telemetry', prefix+'/telemetry/sig'
    pair_ready, connected = threading.Event(), threading.Event()
    lock, pending, valid_pair = threading.Lock(), {}, []
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f'eve-security-demo-{os.getpid()}')
    client.username_pw_set(user, password)
    client.tls_set(ca_certs=CA_FILE)

    def on_connect(client, userdata, flags, reason, properties):
        if reason.is_failure: return
        client.subscribe([(telemetry, 1), (signatures, 1)])
        connected.set()

    def on_message(client, userdata, message):
        try:
            data = json.loads(message.payload)
            if data['device'] != args.device: return
            sequence = data['seq']
            with lock:
                item = pending.setdefault(sequence, {})
                item['telemetry' if message.topic == telemetry else 'signature'] = message.payload
                if 'telemetry' in item and 'signature' in item:
                    signature = json.loads(item['signature'])['sig']
                    if verify_signature(TRUSTED_PUBKEYS[args.device], item['telemetry'], signature):
                        valid_pair[:] = [item['telemetry'], item['signature']]
                        pair_ready.set()
                if len(pending) > 128: pending.clear()
        except (ValueError, KeyError, TypeError):
            return

    client.on_connect, client.on_message = on_connect, on_message
    client.connect_async(MQTT_HOST, 8883, keepalive=30)
    client.loop_start()
    try:
        if not connected.wait(15): raise SystemExit('Test-client MQTT login failed; check credentials/ACLs.')
        print('Waiting for a REAL signature-valid telemetry pair from the device...')
        if not pair_ready.wait(args.timeout): raise SystemExit('No genuine pair captured. Check the board and test-client subscribe permissions.')
        with lock: real, sig = valid_pair
        fake = json.loads(real)
        fake.update(seq=4000000000, sequence=4000000000, boot_id='security-demo', temp_c=99)
        print('1. UNSIGNED: no storage and no ACK (expires on a later intake message).')
        client.publish(telemetry, json.dumps(fake), qos=1).wait_for_publish(5)
        fake['seq'] += 1
        print('2. FORGED signature: expect INVALID, no storage, no ACK.')
        client.publish(telemetry, json.dumps(fake), qos=1).wait_for_publish(5)
        client.publish(signatures, json.dumps(dict(device=args.device, seq=fake['seq'], sig=secrets.token_hex(64))), qos=1).wait_for_publish(5)
        changed = json.loads(real); changed['temp_c'] = 99
        print('3. MODIFIED actual telemetry with original signature: expect INVALID.')
        client.publish(telemetry, json.dumps(changed), qos=1).wait_for_publish(5)
        client.publish(signatures, sig, qos=1).wait_for_publish(5)
        time.sleep(1)
        print('4. REPLAY real pair: store at most once; expect DUPLICATE and re-ACK if already stored.')
        client.publish(telemetry, real, qos=1).wait_for_publish(5)
        client.publish(signatures, sig, qos=1).wait_for_publish(5)
        time.sleep(1)
    finally:
        client.disconnect()
        client.loop_stop()
    print('Inspect server logs/CSV: invalid messages add no rows, identical retries add no duplicate rows.')


if __name__ == '__main__':
    main()
