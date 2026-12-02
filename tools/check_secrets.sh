#!/usr/bin/env bash
# Checks that no password is in the repository and that TLS verification is not switched off.
#   bash tools/check_secrets.sh
# It asks for each secret without echoing it, then runs git grep over every tracked file.
# To run it before every push:  cp tools/check_secrets.sh .git/hooks/pre-push && chmod +x .git/hooks/pre-push
set -u
cd "$(git rev-parse --show-toplevel)" || exit 2
fail=0

check() {  # $1 = label
  local secret=""
  if { : </dev/tty; } 2>/dev/null; then
    read -r -s -p "$1 (Enter to skip): " secret </dev/tty || true
  else
    read -r -s -p "$1 (Enter to skip): " secret || true   # no terminal (e.g. a git hook in an IDE)
  fi
  echo
  [ -z "$secret" ] && return
  if git grep -n -F -- "$secret" >/dev/null; then
    echo "  FOUND in the repository: $(git grep -l -F -- "$secret" | tr '\n' ' ')"
    echo "  Remove it AND change the password in the broker console / router: it is in Git history."
    fail=1
  else
    echo "  clean"
  fi
}

check "Wi-Fi password"
check "ESP32 MQTT password"
check "Server MQTT password"

# Turning off certificate checks is not allowed anywhere in the firmware.
insecure_call="set""Insecure"
if git grep -n "$insecure_call" -- src include; then
  echo "TLS verification is disabled somewhere in src/ or include/ (see above)."; fail=1
fi
for f in include/secrets.h server/.env; do
  if git ls-files --error-unmatch "$f" >/dev/null 2>&1; then
    echo "$f is tracked by Git: it must stay untracked (.gitignore)."; fail=1
  fi
done

[ $fail -eq 0 ] && echo "OK: no secrets found, TLS verification is on." || echo "FAILED"
exit $fail
