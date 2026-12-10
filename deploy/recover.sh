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
# A copy from the office PC backup (notice-board-backup-....zip.gpg, from Settings > Backup > office PC) also
# holds the board's keys: student cards, Google Drive sign-in, HTTPS certificate, GitHub update key. Copy the PC's
# notice-board-backups folder to a stick, then run its recover.sh as in step 2; it asks for the office PC backup
# password once and puts everything back, keys included. Or name the copy: bash recover.sh /path/to/....zip.gpg
#
# With /data on a USB SSD or stick (setup-ssd.sh, label nb-data), plug it in too: its content is used instead of
# a zip, and no copy is opened. The Wi-Fi networks then don't come back: on campus, join eduroam from the
# desktop's network menu before running this (setup downloads packages).
#
# A screen-only Pi has no backup of its own. Use the main board's stick (or zip) and give the screen's
# setup options:   bash recover.sh --screen-only http://192.168.1.50:8080   (only the app is installed)
# Also works on a Pi that still runs (e.g. a spare card cloned earlier): its current content is kept
# in /data/notice-board/data.before-recover-<time>.
set -euo pipefail
[ "$(id -u)" -ne 0 ] || { echo "Run as the normal desktop user, not root."; exit 1; }
NB="${NB_DIR:-/data/notice-board}"   # NB_DIR and USB_ROOT: only for testing
ROOT="${USB_ROOT:-/media}"
NM_DIR="${NM_DIR:-/etc/NetworkManager/system-connections}"   # only for testing
ME="$(id -un)"

ZIP=""
# With two sticks plugged in, the /media/$USER/*/... pattern also passes the other stick's copy: ignore it.
while [[ "${1:-}" == */recover.sh ]]; do shift; done
if [[ "${1:-}" == *.zip || "${1:-}" == *.zip.gpg ]]; then ZIP="$1"; shift; fi

# Data on a USB SSD (setup-ssd.sh): after a new SD card the SSD still holds everything, newer than any
# zip. Mount it again and set up from it. Not when a zip was named: then that zip is what's wanted.
FSTAB="${FSTAB:-/etc/fstab}"   # FSTAB and DATA_MNT: only for testing
DATA="${DATA_MNT:-/data}"
SSD="$(lsblk -lnpo NAME,LABEL 2>/dev/null | awk '$2 == "nb-data" {print $1; exit}')"
if [ -z "$ZIP" ] && [ -n "$SSD" ] && ! mountpoint -q "$DATA"; then
  echo "== Found the board's SSD ($SSD): using its content, not a backup zip"
  awk -v d="$DATA" '$2 != d' "$FSTAB" | sudo tee "$FSTAB.new" >/dev/null
  # Same line as setup-ssd.sh writes.
  echo "LABEL=nb-data $DATA ext4 defaults,noatime,nofail,x-systemd.device-timeout=30s 0 2" | sudo tee -a "$FSTAB.new" >/dev/null
  sudo mv "$FSTAB.new" "$FSTAB"
  sudo mkdir -p "$DATA"
  sudo systemctl daemon-reload 2>/dev/null || true
  sudo mount -T "$FSTAB" "$DATA"
  if [ -f "$NB/app/deploy/setup-pi.sh" ]; then
    KEEP=""
    if [ $# -gt 0 ]; then ARGS=("$@")
    elif [ -f "$NB/setup-args" ]; then mapfile -t ARGS < "$NB/setup-args"; KEEP=1
    else ARGS=(); KEEP=1; fi
    # setup-pi.sh rewrites these from the options; keep hand edits, as the zip route does.
    [ -z "$KEEP" ] || for f in screen.conf server.conf; do [ ! -f "$NB/$f" ] || cp -p "$NB/$f" "$NB/$f.keep"; done
    echo "== Setting up the Pi: setup-pi.sh ${ARGS[*]}"
    bash "$NB/app/deploy/setup-pi.sh" "${ARGS[@]}"
    if [ -n "$KEEP" ]; then
      for f in screen.conf server.conf; do [ ! -f "$NB/$f.keep" ] || mv "$NB/$f.keep" "$NB/$f"; done
      if systemctl is-enabled --quiet notice-board 2>/dev/null; then sudo systemctl restart notice-board; fi
    fi
    # Updates from GitHub: update.conf and the key are on the SSD, but the timer was on the old card.
    REPO="$(sed -n 's#^URL=ssh://git@ssh.github.com:443/\(.*\)\.git$#\1#p' "$NB/update.conf" 2>/dev/null || true)"
    if [ -n "$REPO" ]; then
      echo "== Updates from GitHub ($REPO)"
      bash "$NB/app/deploy/setup-updates.sh" "$REPO" || echo "Updates did not start: run it later: bash $NB/app/deploy/setup-updates.sh $REPO"
    fi
    echo
    echo "Recovered from the SSD (content, logins and HTTPS certificate as they were). Now: sudo reboot"
    echo "Not restored (redo by hand if you used them): the read-only overlay, and Wi-Fi networks other than the one you joined."
    exit 0
  fi
  echo "The SSD has no app on it: using a backup zip instead."
fi

if [ -z "$ZIP" ]; then  # newest by the date in the file name, on any stick; of one day, the .zip.gpg (it has the keys)
  ZIP="$(ls -1 "$(dirname "$0")"/notice-board-backup-*.zip{,.gpg} "$ROOT"/*/notice-board-backups/notice-board-backup-*.zip{,.gpg} \
    "$ROOT"/*/*/notice-board-backups/notice-board-backup-*.zip{,.gpg} 2>/dev/null \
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
mkdir -m 700 "$W"   # an office PC copy's keys are unpacked here
trap 'rm -rf "$W"' EXIT

ZIPFILE="$ZIP"
if [[ "$ZIP" == *.gpg ]]; then
  # A new card may have no network yet: eduroam's settings are inside this locked copy.
  command -v gpg >/dev/null || {
    echo "gpg is missing, so this copy can't be unlocked here. Either:"
    echo "  - with internet: sudo apt install gnupg   then run this again, or"
    echo "  - on the office PC: gpg -d $(basename "$ZIP") > $(basename "$ZIP" .gpg)   copy that zip here and run:"
    echo "    bash recover.sh /path/to/$(basename "$ZIP" .gpg)   (it puts the keys back too)."
    echo "    That zip holds the keys unlocked: delete it everywhere once the board runs."
    exit 1
  }
  echo "== Unlocking the copy. Type the office PC backup password (the board showed it once, at setup)."
  mkdir -m 700 "$W/gnupg"
  for _ in 1 2 3; do
    if gpg --homedir "$W/gnupg" --quiet --pinentry-mode loopback --decrypt --output "$W/backup.zip" "$ZIP"; then
      ZIPFILE="$W/backup.zip"; break
    fi
    rm -f "$W/backup.zip"
    echo "That did not work (wrong password?)."
  done
  gpgconf --homedir "$W/gnupg" --kill gpg-agent 2>/dev/null || true
  [ "$ZIPFILE" != "$ZIP" ] || { echo "Could not unlock $ZIP."; exit 1; }
fi

python3 - "$ZIPFILE" "$W" <<'EOF'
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
    sys.exit("This zip has no copy of the app (made by an older version?). Set the board up by hand instead (README, \"Set up a board\").")
need = sum(i.file_size for i in z.infolist()) + (200 << 20)
if shutil.disk_usage(sys.argv[2]).free < need:
    sys.exit(f"Not enough free space on the SD card (needs {need >> 20} MB).")
z.extractall(sys.argv[2])
EOF
[ "$ZIPFILE" = "$ZIP" ] || rm -f "$ZIPFILE"   # the unlocked zip: its content is out now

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

# The keys from an office PC copy, before setup, so it keeps this HTTPS certificate instead of making one.
# Never on a screen-only Pi: it needs none of them.
RESTORED=()
REPO=""
S="$W/secrets"
if [ -z "$SCREEN_ONLY" ] && [ -d "$S" ]; then
  [ ! -f "$S/cms.key" ] || { install -m 600 "$S/cms.key" "$NB/data/cms.key"; RESTORED+=("student-card key"); }
  [ ! -f "$S/rclone.conf" ] || { install -m 600 "$S/rclone.conf" "$NB/rclone.conf"; RESTORED+=("Google Drive sign-in"); }
  [ ! -f "$S/pc-backup.pass" ] || { install -m 600 "$S/pc-backup.pass" "$NB/pc-backup.pass"; RESTORED+=("office PC backup password"); }
  [ ! -f "$S/health-url" ] || { install -m 600 "$S/health-url" "$NB/health-url"; RESTORED+=("health alert address"); }
  [ ! -f "$S/slack-url" ] || { install -m 600 "$S/slack-url" "$NB/slack-url"; RESTORED+=("Slack address"); }
  [ ! -f "$S/slack-board-url" ] || { install -m 600 "$S/slack-board-url" "$NB/slack-board-url"; RESTORED+=("Slack board channel address"); }
  if [ -f "$S/tls/key.pem" ] && [ -f "$S/tls/cert.pem" ]; then
    mkdir -p "$NB/tls"
    install -m 600 "$S/tls/key.pem" "$NB/tls/key.pem"
    install -m 644 "$S/tls/cert.pem" "$NB/tls/cert.pem"
    [ ! -f "$S/tls/openssl.cnf" ] || install -m 644 "$S/tls/openssl.cnf" "$NB/tls/openssl.cnf"
    RESTORED+=("HTTPS certificate")
  fi
  if compgen -G "$S/wifi/*.nmconnection" >/dev/null; then
    # Before setup: on campus a new card knows no network yet (Imager can't set eduroam), and setup downloads packages.
    echo "== Wi-Fi networks from the copy (eduroam and others)"
    for f in "$S"/wifi/*.nmconnection; do
      sudo install -m 600 -o root -g root "$f" "$NM_DIR/"
    done
    sudo nmcli connection reload || true
    for _ in $(seq 30); do  # up to a minute for the network to come up
      if nmcli -t -f STATE general 2>/dev/null | grep -q '^connected'; then break; fi
      sleep 2
    done
    RESTORED+=("Wi-Fi networks")
  fi
  if [ -f "$S/update-key" ]; then
    install -m 600 "$S/update-key" "$NB/update-key"
    for f in update-key.pub update-known-hosts; do [ ! -f "$S/$f" ] || install -m 644 "$S/$f" "$NB/$f"; done
    RESTORED+=("GitHub update key")
    [ ! -f "$S/update.conf" ] || REPO="$(sed -n 's#^URL=ssh://git@ssh.github.com:443/\(.*\)\.git$#\1#p' "$S/update.conf")"
  fi
fi
sync

echo "== Setting up the Pi: setup-pi.sh ${ARGS[*]}"
bash "$NB/app/deploy/setup-pi.sh" "${ARGS[@]}"

if [ -z "$SCREEN_ONLY" ] && [ -n "$FROM_ZIP" ]; then
  # Saved settings files win over freshly written ones, in case they were edited by hand. Not when options
  # were given here: those are newer (e.g. a new --admin-allow) and must not be silently replaced.
  for f in screen.conf server.conf; do
    [ ! -f "$W/conf/$f" ] || { cp "$W/conf/$f" "$NB/$f.new" && sync && mv "$NB/$f.new" "$NB/$f"; }   # never in place
  done
  if systemctl is-enabled --quiet notice-board 2>/dev/null; then sudo systemctl restart notice-board; fi
fi
sync

if [ -n "$REPO" ]; then  # the board had updates from GitHub on: its own key works again, nothing to add in GitHub
  echo "== Updates from GitHub ($REPO)"
  bash "$NB/app/deploy/setup-updates.sh" "$REPO" || echo "Updates did not start: run it later: bash $NB/app/deploy/setup-updates.sh $REPO"
fi

echo
echo "Recovered from $(basename "$ZIP"). Now: sudo reboot"
[ ${#RESTORED[@]} -eq 0 ] || echo "Keys put back: $(IFS=,; echo "${RESTORED[*]}" | sed 's/,/, /g')."
echo "Not restored (redo by hand if you used them): the read-only overlay, and /data on an SSD (setup-ssd.sh)."
if printf '%s\n' "${ARGS[@]}" | grep -qx -- --https && [ ! -f "$S/tls/cert.pem" ]; then
  echo "The HTTPS certificate is new: each browser shows the certificate warning once more."
fi
if [ -z "$SCREEN_ONLY" ] && [ ! -f "$S/cms.key" ]; then
  echo "If you use student cards: this copy has no student-card key. Put it back from Google Drive (docs/backups.md), or students enrol again."
fi
