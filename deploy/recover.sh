#!/bin/bash
# Rebuild the notice board from its USB backup stick after the SD card died or got corrupted.
# Each nightly backup zip holds the content, a copy of the app and the Pi's setup options.
#
#  1. Flash a new card with Raspberry Pi Imager: Raspberry Pi OS (64-bit, with desktop). In Imager's
#     settings use the same user name and hostname as before, and turn on SSH (and Wi-Fi, if used).
#  2. Start the Pi with the backup stick plugged in. When the desktop shows, open a terminal and run:
#       bash /media/$USER/*/notice-board-backups/recover.sh
#     It uses the newest backup on the stick. To use another zip (an older one, or one from
#     Settings > Download backup copied to the Pi):   bash recover.sh /path/to/notice-board-backup-....zip
#  3. sudo reboot
#
# A screen-only Pi has no backup of its own. Use the main board's stick (or zip) and give the screen's
# setup options:   bash recover.sh --screen-only http://192.168.1.50:8080   (only the app is installed)
# Also works on a Pi that still runs (e.g. a spare card cloned earlier): its current content is kept
# in /data/notice-board/data.before-recover-<time>.
set -euo pipefail
[ "$(id -u)" -ne 0 ] || { echo "Run as the normal desktop user, not root."; exit 1; }
NB="${NB_DIR:-/data/notice-board}"   # NB_DIR and USB_ROOT: only for testing
ROOT="${USB_ROOT:-/media}"
ME="$(id -un)"

ZIP=""
# With two sticks plugged in, the /media/$USER/*/... pattern also passes the other stick's copy: ignore it.
while [[ "${1:-}" == */recover.sh ]]; do shift; done
if [[ "${1:-}" == *.zip ]]; then ZIP="$1"; shift; fi
if [ -z "$ZIP" ]; then  # newest by the date in the file name, on any stick
  ZIP="$(ls -1 "$(dirname "$0")"/notice-board-backup-*.zip "$ROOT"/*/notice-board-backups/notice-board-backup-*.zip \
    "$ROOT"/*/*/notice-board-backups/notice-board-backup-*.zip 2>/dev/null \
    | awk -F/ '{print $NF "\t" $0}' | sort | tail -n 1 | cut -f2- || true)"
fi
if [ -z "$ZIP" ] || [ ! -f "$ZIP" ]; then
  echo "No backup zip found. Plug in the backup stick and wait until it opens on the desktop,"
  echo "or give the zip:  bash recover.sh /path/to/notice-board-backup-YYYY-MM-DD.zip"
  exit 1
fi
echo "== Using $ZIP"

mkdir -p "$NB" 2>/dev/null || sudo mkdir -p "$NB"
[ -w "$NB" ] || sudo chown "$ME": "$NB"
W="$NB/.recover"   # not /tmp: on Trixie that is in RAM, too small for videos
rm -rf "$W"
mkdir "$W"
trap 'rm -rf "$W"' EXIT

python3 - "$ZIP" "$W" <<'EOF'
import shutil, sys, zipfile
try:
    z = zipfile.ZipFile(sys.argv[1])
    bad = z.testzip()
except (OSError, zipfile.BadZipFile) as e:
    sys.exit(f"Cannot read the backup zip: {e}")
if bad:
    sys.exit(f"The backup zip is damaged ({bad}). Try an older one: bash recover.sh /path/to/older.zip")
names = set(z.namelist())
if "app.db" not in names or "app/server.py" not in names:
    sys.exit("This zip has no copy of the app (made by an older version?). Use the README's manual setup instead.")
need = sum(i.file_size for i in z.infolist()) + (200 << 20)
if shutil.disk_usage(sys.argv[2]).free < need:
    sys.exit(f"Not enough free space on the SD card (needs {need >> 20} MB).")
z.extractall(sys.argv[2])
EOF

FROM_ZIP=""
if [ $# -gt 0 ]; then
  ARGS=("$@")
elif [ -f "$W/conf/setup-args" ]; then
  mapfile -t ARGS < "$W/conf/setup-args"
  FROM_ZIP=1
else
  ARGS=()
fi
SCREEN_ONLY=""
for a in "${ARGS[@]}"; do [ "$a" != --screen-only ] || SCREEN_ONLY=1; done

if systemctl is-active --quiet notice-board 2>/dev/null; then sudo systemctl stop notice-board; fi
rm -rf "$NB/app.old"
[ ! -d "$NB/app" ] || mv "$NB/app" "$NB/app.old"
mv "$W/app" "$NB/app"

# Content goes in place before setup starts the server, so it never starts empty (an empty board lets
# anyone who can reach the control panel create the admin account).
if [ -z "$SCREEN_ONLY" ]; then
  if [ -d "$NB/data" ]; then
    OLD="$NB/data.before-recover-$(date +%Y%m%d-%H%M%S)"
    mv "$NB/data" "$OLD"
    echo "Previous content moved to $OLD (delete it once the board looks right)."
  fi
  mkdir "$NB/data"
  mv "$W/app.db" "$NB/data/app.db"
  if [ -d "$W/media" ]; then mv "$W/media" "$NB/data/media"; fi
fi
sync

echo "== Setting up the Pi: setup-pi.sh ${ARGS[*]}"
bash "$NB/app/deploy/setup-pi.sh" "${ARGS[@]}"

if [ -z "$SCREEN_ONLY" ] && [ -n "$FROM_ZIP" ]; then
  # Saved settings files win over freshly written ones, in case they were edited by hand. Not when options
  # were given here: those are newer (e.g. a new --admin-allow) and must not be silently replaced.
  for f in screen.conf server.conf; do [ ! -f "$W/conf/$f" ] || cp "$W/conf/$f" "$NB/$f"; done
  if systemctl is-enabled --quiet notice-board 2>/dev/null; then sudo systemctl restart notice-board; fi
fi
sync

echo
echo "Recovered from $(basename "$ZIP"). Now: sudo reboot"
echo "Not restored (redo by hand if you used them): the read-only overlay and a separate /data partition."
if printf '%s\n' "${ARGS[@]}" | grep -qx -- --https; then
  echo "The HTTPS certificate is new: each browser shows the certificate warning once more."
fi
