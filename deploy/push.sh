#!/bin/bash
# Copy the app from this PC to the Pi and restart it. Usage: bash deploy/push.sh pi@192.168.1.50
# Uploads to app.new first and swaps folders, so a power cut mid-copy never leaves a half-updated app.
# The board then runs this copy until its live branch moves (pull-update.sh), if updates from GitHub are on.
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
# The swap, restart and rollback are in install-app.sh, shared with updates from GitHub (pull-update.sh).
ssh "$TARGET" "bash $NB/app.new/deploy/install-app.sh $NB app.new"
echo "Pushed to $TARGET"
