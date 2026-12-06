#!/bin/bash
# Opens the control panel in a normal window on top of the board, for changes from home through
# Raspberry Pi Connect (connect.raspberrypi.com):
#   1. In Pi Connect, open "Remote shell" and run:  admin-window
#   2. Open "Screen sharing" for the same Pi and use the panel there.
#   3. Close the panel window. The board is underneath, unchanged.
# The window runs as its own user service (nb-admin-window), so closing the Remote shell does not close it.
# The window uses a fresh browser profile that is deleted afterwards: log in each time, nothing is remembered.
# Anyone in front of the screen sees the panel while it is open. At night the TV is not woken (most stay in standby).
set -u
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"
DATA="${DATA_DIR:-/data/notice-board}"
CONF="$DATA/server.conf"
BROWSER="$(command -v chromium || command -v chromium-browser)"

conf() { sed -n "s/^$1=//p" "$CONF" 2>/dev/null | tail -1; }
PORT="$(conf PORT)"; PORT="${PORT:-8080}"
CERT="$(conf TLS_CERT)"
flags=()
if [ -n "$CERT" ] && [ -f "$CERT" ]; then
  HTTPS_PORT="$(conf HTTPS_PORT)"
  URL="https://localhost:${HTTPS_PORT:-8443}/admin"
  # The board's own certificate does not name "localhost": trust exactly that certificate's key, nothing else.
  spki="$(openssl x509 -in "$CERT" -pubkey -noout | openssl pkey -pubin -outform der | openssl dgst -sha256 -binary | base64)"
  flags+=(--ignore-certificate-errors-spki-list="$spki")
else
  URL="http://localhost:$PORT/admin"
fi

if ! curl -sfk -o /dev/null --max-time 10 "$URL"; then
  echo "The control panel does not answer at $URL. Is the notice-board service running?"
  exit 1
fi

if [ -z "${NB_DETACHED:-}" ]; then
  # Pi Connect ends everything started from its Remote shell when the shell closes: run the window outside it.
  if ! systemd-run --user --quiet --collect --unit=nb-admin-window --setenv=NB_DETACHED=1 \
      --setenv=XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" --setenv=WAYLAND_DISPLAY="$WAYLAND_DISPLAY" "$(readlink -f "$0")"; then
    echo "The control panel window may already be open. To close it: systemctl --user stop nb-admin-window"
    exit 1
  fi
  echo "Opening the control panel. Use it in Pi Connect's Screen sharing; close its window when you are done."
  echo "You can close this shell now."
  exit 0
fi

# At night kiosk.sh switches the HDMI output off. Switch it on for Screen sharing (no CEC wake, so the TV
# normally stays in standby), and off again afterwards if it is still night.
out="$(wlr-randr 2>/dev/null | awk '/^[^ ]/ {o = ($1 ~ /^HDMI/) ? $1 : ""} o && /Enabled: no/ {print o; exit}')"
[ -n "$out" ] && wlr-randr --output "$out" --on

profile="$(mktemp -d /tmp/nb-admin.XXXXXX)"
done_() {
  trap - EXIT HUP INT TERM
  rm -rf "$profile"
  if [ -n "$out" ]; then
    on="$(curl -sf --max-time 10 "http://localhost:$PORT/api/screen" \
      | python3 -c 'import json, sys; print(json.load(sys.stdin)["on"])' 2>/dev/null)"
    [ "$on" = True ] || wlr-randr --output "$out" --off
  fi
  echo "Panel closed."
}
trap done_ EXIT
trap 'exit 0' HUP INT TERM

"$BROWSER" --user-data-dir="$profile" --no-first-run --no-default-browser-check --disable-features=Translate \
  --ozone-platform=wayland --password-store=basic --start-maximized "${flags[@]}" --app="$URL" >/dev/null 2>&1
