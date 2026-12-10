#!/bin/bash
# Sets up the nightly Google Drive backup (docs/backups.md, "Google Drive backup"). In Pi Connect's Remote shell:
#   bash /data/notice-board/app/deploy/setup-cloud-backup.sh
# 1. A Google sign-in window opens on the board. Open Pi Connect's Screen sharing, sign in with the Google
#    account for backups (its own account, not anyone's personal one) and allow access. Keep this shell open.
# 2. It makes an encryption password and shows it once. Write it down and keep it off the Pi: without it
#    nobody can open the backups, and Google never sees what is in them.
# The Google token and the password stay in /data/notice-board/rclone.conf (only this user can read it); they
# are never put in a backup. Run this again to sign in again: the encryption password stays the same.
#   --off   turns the backup off (the copies already in Drive stay there)
# With the college's own Google sign-in app (docs/backups.md, "Google Drive backup"), start the line with a space (so the
# shell history skips it) and put its ID and secret first:
#    NB_DRIVE_CLIENT_ID=... NB_DRIVE_CLIENT_SECRET=... bash /data/notice-board/app/deploy/setup-cloud-backup.sh
# Signing in again later keeps that app without them.
set -euo pipefail
NB="${NB_DIR:-/data/notice-board}"   # NB_DIR: only for testing
CONF="$NB/rclone.conf"
FOLDER=notice-board-backups   # in the Google account's My Drive
command -v rclone >/dev/null || { echo "rclone is not installed: sudo apt install rclone (read-only root off)"; exit 1; }
if [ "${1:-}" = --off ]; then
  rm -f "$CONF"
  echo "Google Drive backup is off. The copies already in Drive stay there."
  exit 0
fi
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"
BROWSER="$(command -v chromium || command -v chromium-browser)"
umask 077
work="$(mktemp -d /tmp/nb-cloud.XXXXXX)"
rpid="" bpid=""
cleanup() {
  [ -z "$bpid" ] || kill "$bpid" 2>/dev/null || true
  [ -z "$rpid" ] || kill "$rpid" 2>/dev/null || true
  # Chromium writes its profile while it shuts down: wait, or the folder comes back after rm
  for _ in $(seq 20); do [ -n "$bpid" ] && kill -0 "$bpid" 2>/dev/null || break; sleep 0.5; done
  rm -rf "$work"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM   # closing the shell also closes the sign-in window
new="$work/rclone.conf"
# One value from the current rclone.conf: conf_val SECTION KEY
conf_val() { [ ! -f "$CONF" ] || awk -v sec="[$1]" -v key="$2" '/^\[/ {s = ($0 == sec)} s && $1 == key && $2 == "=" {print $3}' "$CONF"; }
# rclone's built-in sign-in app is shared by every rclone user, and Google often refuses it
# ("Error 403: rate_limit_exceeded"). An own app, once given, stays in rclone.conf for the next sign-in.
if [ -n "${NB_DRIVE_CLIENT_ID:-}" ]; then   # a new ID never takes the old app's secret
  client_id="$NB_DRIVE_CLIENT_ID" client_secret="${NB_DRIVE_CLIENT_SECRET:-}"
else
  client_id="$(conf_val nb-drive client_id)" client_secret="$(conf_val nb-drive client_secret)"
fi
[ -z "$client_id" ] || [ -n "$client_secret" ] || { echo "NB_DRIVE_CLIENT_SECRET is missing. Nothing was changed."; exit 1; }
app=()
[ -z "$client_id" ] || app=(client_id="$client_id" client_secret="$client_secret")

echo "== Google sign-in"
# rclone opens the sign-in page with xdg-open, which would put it in the kiosk browser's own profile.
# This xdg-open opens it in a separate window with a throwaway profile instead (as admin-window does).
mkdir "$work/bin"
cat > "$work/bin/xdg-open" <<EOF
#!/bin/sh
"$BROWSER" --user-data-dir="$work/browser" --no-first-run --no-default-browser-check --disable-features=Translate,WebRtcPipeWireCamera \\
  --ozone-platform=wayland --password-store=basic --start-maximized --app="\$1" >/dev/null 2>&1 &
echo \$! > "$work/browser.pid"
EOF
chmod +x "$work/bin/xdg-open"
# drive.file: rclone can only see the files it made, not the rest of the account's Drive.
PATH="$work/bin:$PATH" rclone --config "$new" config create nb-drive drive scope=drive.file "${app[@]}" >"$work/log" 2>&1 &
rpid=$!
for _ in $(seq 30); do [ -s "$work/browser.pid" ] || ! kill -0 "$rpid" 2>/dev/null && break; sleep 1; done
[ -s "$work/browser.pid" ] || { cat "$work/log"; echo "rclone did not start the sign-in. Nothing was changed."; exit 1; }
bpid="$(cat "$work/browser.pid")"
echo "Open Pi Connect's Screen sharing: the Google sign-in is on the board. Sign in and allow access."
echo "Waiting (up to 10 minutes)..."
for _ in $(seq 600); do kill -0 "$rpid" 2>/dev/null || break; sleep 1; done
if kill -0 "$rpid" 2>/dev/null || ! wait "$rpid" || ! grep -q '^\[nb-drive\]' "$new"; then
  tail -n 5 "$work/log"
  echo "Sign-in did not finish. Nothing was changed."
  exit 1
fi
rpid=""
kill "$bpid" 2>/dev/null || true
bpid=""

echo "== Encryption"
old_pass="$(conf_val nb-crypt password)"
if [ -n "$old_pass" ]; then
  # Signing in again: keep the password, or the copies already in Drive could not be opened any more.
  rclone --config "$new" config create nb-crypt crypt remote="nb-drive:$FOLDER" filename_encryption=off \
    directory_name_encryption=false password="$old_pass" --no-obscure >/dev/null   # already obscured
  pass=""
else
  pass="$(openssl rand -base64 24 | tr -d '/+=')"
  rclone --config "$new" config create nb-crypt crypt remote="nb-drive:$FOLDER" filename_encryption=off \
    directory_name_encryption=false password="$pass" --obscure >/dev/null
fi

echo "== Test upload"
rclone --config "$new" mkdir nb-crypt:
echo "notice board test $(date)" | rclone --config "$new" rcat nb-crypt:setup-test.txt
rclone --config "$new" deletefile nb-crypt:setup-test.txt
cp "$new" "$CONF.new"   # /tmp is another drive: copy, then rename inside /data so a power cut leaves old or new
sync
mv "$CONF.new" "$CONF"
sync

echo
echo "Done. The board uploads an encrypted full backup to Google Drive (My Drive > $FOLDER) every night"
echo "and keeps the newest 7. Settings > Backup in the control panel shows the newest copy."
if [ -n "$pass" ]; then
  echo
  echo "Encryption password. Write it down now and keep it somewhere safe, off the Pi. It is not shown again:"
  echo
  echo "    $pass"
  echo
  echo "Without it the backups in Drive cannot be opened (docs/backups.md, \"Google Drive backup\")."
fi
