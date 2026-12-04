#!/bin/bash
# Copy the app from this PC to the Pi and restart it. Usage: bash deploy/push.sh pi@192.168.1.50
# Uploads to app.new first and swaps folders, so a power cut mid-copy never leaves a half-updated app.
# Copies the whole app folder except data/, hidden files and __pycache__ (same rule as app_files() in server.py).
# If the new version does not answer within 30 seconds, the previous one is put back (the failed one is
# kept in app.failed) and this script exits with an error.
set -euo pipefail
TARGET="${1:?usage: push.sh user@pi-address}"
NB="${NB_DIR:-/data/notice-board}"   # NB_DIR: only for testing
cd "$(dirname "$0")/.."
# sudo only on the first push: later ones work with just the restart rule setup-pi.sh adds
ssh "$TARGET" "{ [ -w $NB ] || { sudo mkdir -p $NB && sudo chown \"\$(id -un)\": $NB; }; } && rm -rf $NB/app.new && mkdir -p $NB/app.new"
tar -cf - --exclude=./data --exclude='./.*' --exclude=__pycache__ . | ssh "$TARGET" "tar -xf - -C $NB/app.new"
ssh "$TARGET" "NB=$NB bash -s" <<'EOF'
set -u
cd "$NB" || exit 1
sync && rm -rf app.old && { [ ! -d app ] || mv app app.old; } && mv app.new app && sync || exit 1
if ! systemctl is-enabled notice-board >/dev/null 2>&1; then
  echo 'Server service not installed (normal on a screen-only Pi; otherwise run deploy/setup-pi.sh)'
  exit 0
fi
answers() {  # the display data needs the code and the database to work, not just the web server
  for _ in $(seq 30); do
    curl -sf -o /dev/null --max-time 5 http://localhost:8080/api/display && return 0
    sleep 1
  done
  return 1
}
sudo systemctl restart notice-board
if answers; then echo "New version is running."; exit 0; fi
echo "The new version does not answer. Last log lines:" >&2
journalctl -u notice-board -n 15 --no-pager >&2 || true
if [ ! -d app.old ]; then echo "No previous version to go back to." >&2; exit 1; fi
rm -rf app.failed && mv app app.failed && mv app.old app && sync
sudo systemctl restart notice-board
if answers; then
  echo "Put the previous version back; it is running. The failed one is in $NB/app.failed" >&2
else
  echo "Put the previous version back, but it does not answer either: check journalctl -u notice-board" >&2
fi
exit 1
EOF
echo "Pushed to $TARGET"
