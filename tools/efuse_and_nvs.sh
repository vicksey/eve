#!/usr/bin/env bash
# READ-ONLY checks for the Lab 6 demo. Close the Serial Monitor first (it holds the port).
#   bash tools/efuse_and_nvs.sh summary <port>    # espefuse.py summary -> efuse_summary.txt
#   bash tools/efuse_and_nvs.sh nvs <port>        # explain the risk; never dump or print credentials
# Find the port with: pio device list   (e.g. /dev/cu.usbserial-0001, /dev/ttyUSB0, COM5)
#
# NEVER run any espefuse burn_* command and never enable flash encryption or secure boot on a
# kit board: those changes are permanent. This script only reads.
set -eu
cmd="${1:-}"; port="${2:-}"
[ -z "$cmd" ] || [ -z "$port" ] && { sed -n '2,8p' "$0"; exit 2; }

esp() {  # runs a tool shipped with PlatformIO's esptool package
  pio pkg exec -p tool-esptoolpy -- "$@"
}

case "$cmd" in
  summary)
    esp espefuse.py --port "$port" summary | tee efuse_summary.txt
    echo
    echo "Look for: FLASH_CRYPT_CNT (odd = encryption on), FLASH_CRYPT_CONFIG, BLOCK1 (flash key),"
    echo "BLOCK2 (secure boot key), ABS_DONE_0 / ABS_DONE_1 (secure boot), JTAG_DISABLE."
    echo "Saved to efuse_summary.txt"
    ;;
  nvs)
    echo "Raw NVS dumps contain credentials and are deliberately disabled."
    echo "Use STATUS, press EN, then STATUS again to demonstrate persisted credentials without disclosure."
    ;;
  *) echo "unknown command: $cmd"; exit 2 ;;
esac
