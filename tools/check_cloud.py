#!/usr/bin/env python3
"""Verify the actual EMQX deployment without logging in or publishing data.

--config additionally validates the private server settings locally (no values printed).
"""
import argparse
from pathlib import Path
import socket
import ssl
import sys

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HOST = 'o309d1ef.ala.us-east-1.emqxsl.com'


def tls_connection(host, ca):
    context = ssl.create_default_context(cafile=str(ca))
    # Validate the same TLS version supported by this ESP32 Arduino toolchain.
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.maximum_version = ssl.TLSVersion.TLSv1_2
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    with socket.create_connection((host, 8883), timeout=10) as raw:
        with context.wrap_socket(raw, server_hostname=host) as connection:
            return connection.version(), connection.getpeercert()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default=DEFAULT_HOST)
    parser.add_argument('--ca', type=Path, default=ROOT/'certs/broker_root.pem')
    parser.add_argument('--wrong-ca', type=Path, default=ROOT/'certs/wrong_root.pem')
    parser.add_argument('--config', action='store_true')
    args = parser.parse_args()
    if args.config:
        sys.path.insert(0, str(ROOT/'server'))
        import app
        app.validate_mqtt_config()
        args.host, args.ca = app.MQTT_HOST, Path(app.CA_FILE)
        print('PASS: private backend configuration present, signed intake required, HTTP bypass disabled')
    version, certificate = tls_connection(args.host, args.ca)
    print(f'PASS: deployment certificate chain AND DNS hostname verified on 8883 using {version}')
    print(f'Certificate expires: {certificate.get("notAfter")}')
    try:
        tls_connection(args.host, args.wrong_ca)
    except ssl.SSLCertVerificationError:
        print('PASS: wrong CA rejected (verification remained enabled)')
    else:
        raise SystemExit('FAIL: wrong CA unexpectedly trusted the deployment')
    print('No credentials sent and no telemetry published. MQTT login, ACLs, ESP32 and dashboard still require rehearsal.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ssl.SSLError) as error:
        raise SystemExit(f'Cloud TLS check failed: {type(error).__name__}: {error}')
