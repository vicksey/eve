"""Offline security/delivery tests: real ECDSA keys, temporary CSVs, no cloud account."""
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import app as server
from test_app import sign


class ConfirmedDeliveryTests(unittest.TestCase):
    def setUp(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, 'demo.csv')
        p = patch.object(server, 'CSV_PATH', self.path)
        p.start(); self.addCleanup(p.stop)
        server.API_LIMITER.reset()
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.pubkey = self.key.public_key().public_bytes(serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint)[1:].hex()
        self.acks = []
        self.intake = self.new_intake()

    def new_intake(self):
        return server.ReadingIntake({'eve-1': self.pubkey}, log=lambda message: None,
                                    acknowledge=lambda device, ack: self.acks.append((device, ack)))

    def payload(self, seq=1, sequence=1, boot='boot-a', temp=23):
        return json.dumps(dict(device='eve-1', seq=seq, sequence=sequence, boot_id=boot,
            soil_raw=2100, soil_pct=50, temp_c=temp, humidity=50, uptime_ms=30000,
            sample_age_ms=100, wifi_rssi=-60, free_heap=120000, queued=1, dropped=0),
            separators=(',', ':')).encode()

    def deliver(self, payload, intake=None):
        intake = intake or self.intake
        data = json.loads(payload)
        intake.on_telemetry(payload)
        return intake.on_signature(json.dumps(dict(device=data['device'], seq=data['seq'],
                                                   sig=sign(self.key, payload))).encode())

    def rows(self):
        return server.load_rows()

    def test_receipt_binds_exact_stored_bytes_and_is_emitted_after_fsync(self):
        events = []
        original = server.os.fsync
        with patch.object(server.os, 'fsync', side_effect=lambda fd: (events.append('fsync'), original(fd))[-1]):
            self.intake.acknowledge = lambda device, ack: events.append(ack)
            payload = self.payload()
            self.assertTrue(self.deliver(payload))
        self.assertTrue(events[-1].endswith(hashlib.sha256(payload).hexdigest()))
        self.assertIn('fsync', events[:-1])
        self.assertEqual(self.rows()[0]['payload_sha256'], hashlib.sha256(payload).hexdigest())
        self.assertEqual(self.rows()[0]['verified'], 'yes')

    def test_lost_ack_and_server_restart_store_once_and_reissue_same_receipt(self):
        payload = self.payload()
        self.deliver(payload)
        receipt = self.acks[-1]
        self.deliver(payload, self.new_intake())
        self.assertEqual(self.acks, [receipt, receipt])
        self.assertEqual(len(self.rows()), 1)

    def test_no_ack_on_disk_failure_then_retry_recovers(self):
        payload = self.payload()
        with patch.object(server, 'save_row', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.deliver(payload)
        self.assertEqual(self.acks, [])
        self.assertNotIn('eve-1', self.intake.last_seq)
        self.assertTrue(self.deliver(payload))
        self.assertEqual(len(self.acks), 1)

    def test_atomic_append_interruption_preserves_previous_csv_and_sends_no_ack(self):
        self.deliver(self.payload())
        original = Path(self.path).read_bytes()
        with patch.object(server.os, 'replace', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                self.deliver(self.payload(seq=2, sequence=2))
        self.assertEqual(Path(self.path).read_bytes(), original)
        self.assertEqual(len(self.acks), 1)
        self.assertTrue(self.deliver(self.payload(seq=2, sequence=2)))
        self.assertEqual(len(self.rows()), 2)

    def test_directory_sync_failure_after_rename_requires_successful_sync_before_reack(self):
        payload = self.payload()
        with patch.object(server, 'sync_storage_directory', side_effect=OSError('metadata sync failed')):
            with self.assertRaises(OSError): self.deliver(payload)
        self.assertEqual(self.acks, [])
        self.assertEqual(len(self.rows()), 1)
        with patch.object(server, 'sync_storage_directory', wraps=server.sync_storage_directory) as synced:
            self.assertTrue(self.deliver(payload))
            synced.assert_called_once()
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(len(self.acks), 1)

    def test_conflicting_identity_and_old_unknown_replay_do_not_ack_or_store(self):
        self.deliver(self.payload(seq=10))
        self.assertFalse(self.deliver(self.payload(seq=11, temp=99)))
        self.assertFalse(self.deliver(self.payload(seq=2, sequence=2, boot='old-boot')))
        self.assertEqual(len(self.acks), 1)
        self.assertEqual(len(self.rows()), 1)

    def test_replay_high_water_survives_backend_restart(self):
        self.deliver(self.payload(seq=100, sequence=100))
        self.assertFalse(self.deliver(self.payload(seq=2, sequence=2, boot='unknown-old-boot'), self.new_intake()))
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(len(self.acks), 1)

    def test_cli_verifies_captured_payload_and_proves_modified_bytes_fail(self):
        from cryptography.hazmat.primitives import serialization
        payload = self.payload()
        signature = sign(self.key, payload)
        log = Path(self.directory.name)/'test-serial.txt'
        log.write_text('Device public key (P-256):\n' + self.pubkey + '\nPUB iot/T27/telemetry ' +
                       payload.decode() + '\nSIG ' + signature + '\n')
        import sys
        tool = Path(__file__).resolve().parents[1]/'tools/verify_signature.py'
        result = subprocess.run([sys.executable, str(tool), '--log', str(log), '--tamper'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('MODIFIED message rejected: PASS', result.stdout)

    def test_changed_payload_with_original_signature_is_rejected_without_ack(self):
        original = self.payload()
        changed = self.payload(temp=40)
        self.intake.on_telemetry(changed)
        sig = json.dumps(dict(device='eve-1', seq=1, sig=sign(self.key, original))).encode()
        self.assertFalse(self.intake.on_signature(sig))
        self.assertEqual(self.acks, [])
        self.assertEqual(self.rows(), [])

    def test_http_dedup_is_concurrent_and_persists_on_disk(self):
        from concurrent.futures import ThreadPoolExecutor
        payload = self.payload()
        with patch.object(server, 'ALLOW_HTTP_POST', True):
            def send(_):
                with server.app.test_client() as client:
                    return client.post('/api/readings', data=payload, content_type='application/json').status_code
            with patch('builtins.print'), ThreadPoolExecutor(max_workers=4) as pool:
                self.assertEqual(list(pool.map(send, range(8))), [200] * 8)
            self.assertEqual(len(self.rows()), 1)
            response = server.app.test_client().post('/api/readings', data=self.payload(temp=99),
                                                      content_type='application/json')
            self.assertEqual(response.status_code, 409)

    def test_private_setup_file_masks_password_preserves_special_characters_and_refuses_overwrite(self):
        import importlib.util
        import stat
        tool = Path(__file__).resolve().parents[1]/'tools/configure_server.py'
        spec = importlib.util.spec_from_file_location('eve_test_setup', tool)
        wizard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wizard)
        fixture_root = Path(self.directory.name)/'private-setup-fixture'
        (fixture_root/'server').mkdir(parents=True)
        secret = 'test-only-quote"\\ and space '
        answers = ['broker.example', 'eve-server', 'T27', 'eve-1', self.pubkey]
        with patch.object(wizard, 'ROOT', fixture_root), patch('builtins.input', side_effect=answers), \
                patch.object(wizard.getpass, 'getpass', side_effect=[secret, secret]) as masked, patch('builtins.print'):
            wizard.main()
            target = fixture_root/'server/.env'
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            self.assertEqual(masked.call_count, 2)
            with patch.dict(os.environ, {}, clear=True):
                server.load_env_file(target)
                self.assertEqual(os.environ['EVE_MQTT_PASS'], secret)
            before = target.read_bytes()
            with self.assertRaises(SystemExit): wizard.main()
            self.assertEqual(target.read_bytes(), before)

    def test_original_reliability_file_is_protected_before_any_write(self):
        with patch.object(server, 'CSV_PATH', server.ORIGINAL_CSV), patch('builtins.open') as opening:
            with self.assertRaises(RuntimeError):
                server.ensure_storage()
            opening.assert_not_called()

    def test_cloud_http_route_cannot_bypass_signatures_even_when_toggle_is_set(self):
        with patch.object(server, 'TRANSPORT', 'mqtt'), patch.object(server, 'ALLOW_HTTP_POST', True):
            response = server.app.test_client().post('/api/readings', json={'device': 'eve-1'})
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.rows(), [])

    def test_status_api_and_last_will_validate_device_identity(self):
        with patch.object(server, 'DEVICE_STATUS', {}), patch.object(server, 'BROKER_CONNECTED', True):
            self.assertTrue(server.record_device_status('eve-1', b'{"device":"eve-1","online":false}'))
            self.assertFalse(server.record_device_status('eve-2', b'{"device":"eve-1","online":true}'))
            client = server.app.test_client()
            with patch.object(server, 'DASHBOARD_USERS', frozenset({'ericli'})):
                with client.session_transaction() as sess:
                    sess['user'] = 'ericli'
                response = client.get('/api/status').get_json()
            self.assertTrue(response['mqtt_connected'])
            self.assertFalse(response['devices']['eve-1']['online'])

    def test_cloud_config_rejects_unsigned_intake_non_tls_and_http_bypass(self):
        config = dict(MQTT_HOST='broker.example', MQTT_PORT=8883, MQTT_USER='test-only', MQTT_PASS='test-only',
                      TRUSTED_PUBKEYS={'eve-1': self.pubkey}, CA_FILE=str(Path(__file__).parents[1]/'certs/broker_root.pem'),
                      ALLOW_HTTP_POST=False)
        with patch.multiple(server, **config):
            server.validate_mqtt_config()
            for field, value in [('TRUSTED_PUBKEYS', {}), ('MQTT_PORT', 1883), ('ALLOW_HTTP_POST', True)]:
                with patch.object(server, field, value):
                    with self.assertRaises(SystemExit): server.validate_mqtt_config()


class FirmwareDeliveryTests(unittest.TestCase):
    def test_real_firmware_queue_and_receipt_primitives(self):
        compiler = shutil.which('c++')
        if not compiler: self.skipTest('Host C++ compiler unavailable')
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            binary = str(Path(directory)/'delivery-test')
            subprocess.run([compiler, '-std=c++11', '-I', str(root/'include'),
                            str(root/'tools/tests/delivery_host.cpp'), '-o', binary], check=True, capture_output=True)
            subprocess.run([binary], check=True, capture_output=True)

class BrokerBridgeTests(unittest.TestCase):
    setUp = ConfirmedDeliveryTests.setUp
    new_intake = ConfirmedDeliveryTests.new_intake
    payload = ConfirmedDeliveryTests.payload
    rows = ConfirmedDeliveryTests.rows
    def test_bridge_uses_verified_tls_qos_receipt_and_last_will(self):
        import paho.mqtt.client as mqtt
        import ssl
        from types import SimpleNamespace
        client = MagicMock()
        client.publish.return_value = SimpleNamespace(rc=mqtt.MQTT_ERR_SUCCESS)
        config = dict(MQTT_HOST='broker.example', MQTT_PORT=8883, MQTT_USER='test-only', MQTT_PASS='test-only',
                      TRUSTED_PUBKEYS={'eve-1': self.pubkey}, ALLOW_HTTP_POST=False, BROKER_CONNECTED=False,
                      CA_FILE=str(Path(__file__).parents[1]/'certs/broker_root.pem'))
        with patch.multiple(server, **config), patch.object(mqtt, 'Client', return_value=client), patch('builtins.print'):
            server.start_mqtt(self.intake)
            context = client.tls_set_context.call_args.args[0]
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            client.will_set.assert_called_once_with('iot/T27/server/status', '{"online":false}', qos=1, retain=True)
            client.on_connect(client, None, {}, SimpleNamespace(is_failure=False), None)
            self.assertTrue(server.BROKER_CONNECTED)
            topics = client.subscribe.call_args.args[0]
            self.assertIn(('iot/T27/status/+', 1), topics)
            payload = self.payload()
            client.on_message(client, None, SimpleNamespace(topic='iot/T27/telemetry', payload=payload))
            sig = json.dumps(dict(device='eve-1', seq=1, sig=sign(self.key, payload))).encode()
            client.on_message(client, None, SimpleNamespace(topic='iot/T27/telemetry/sig', payload=sig))
            client.publish.assert_any_call('iot/T27/ack/eve-1', server.storage_ack(json.loads(payload), hashlib.sha256(payload).hexdigest()), qos=1, retain=False)
            self.assertEqual(len(self.rows()), 1)
            client.on_disconnect(client, None, {}, SimpleNamespace(), None)
            self.assertFalse(server.BROKER_CONNECTED)

