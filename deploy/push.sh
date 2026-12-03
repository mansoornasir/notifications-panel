#!/bin/bash
# Copy the app from this PC to the Pi and restart it. Usage: bash deploy/push.sh pi@192.168.1.50
# Uploads to app.new first and swaps folders, so a power cut mid-copy never leaves a half-updated app.
# Copies the whole app folder except data/, hidden files and __pycache__ (same rule as app_files() in server.py).
set -euo pipefail
TARGET="${1:?usage: push.sh user@pi-address}"
cd "$(dirname "$0")/.."
ssh "$TARGET" 'sudo mkdir -p /data/notice-board && sudo chown "$(id -un)": /data/notice-board && rm -rf /data/notice-board/app.new && mkdir -p /data/notice-board/app.new'
tar -cf - --exclude=./data --exclude='./.*' --exclude=__pycache__ . | ssh "$TARGET" 'tar -xf - -C /data/notice-board/app.new'
ssh "$TARGET" "cd /data/notice-board && sync && rm -rf app.old && { [ -d app ] && mv app app.old || true; } && mv app.new app && sync \
  && (systemctl is-enabled notice-board >/dev/null 2>&1 && sudo systemctl restart notice-board || echo 'Server service not installed (normal on a screen-only Pi; otherwise run deploy/setup-pi.sh)')"
echo "Pushed to $TARGET"
