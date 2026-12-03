#!/bin/bash
# Started by the desktop autostart. Waits for the server, then keeps Chromium full-screen forever.
# Optional settings in /data/notice-board/screen.conf (written by setup-pi.sh):
#   NB_SERVER=http://192.168.1.50:8080   screen-only Pi: address of the main board
#   ROTATE=90                             portrait TV: 90 or 270
#   SCREEN=library                        this screen's name (Settings > Screens in the control panel)
CONF=/data/notice-board/screen.conf
[ -f "$CONF" ] && . "$CONF"
SERVER="${NB_SERVER:-http://localhost:8080}"
URL="$SERVER/display"
[ -n "${SCREEN:-}" ] && URL="$URL?screen=$SCREEN"
BROWSER="$(command -v chromium || command -v chromium-browser)"
PREF="$HOME/.config/chromium/Default/Preferences"

output() { wlr-randr 2>/dev/null | awk '/^[^ ]/ {print $1; exit}'; }
ROT_ARGS=()
[ -n "${ROTATE:-}" ] && ROT_ARGS=(--transform "$ROTATE")

# Night sleep: switch the HDMI signal off during the hours set in the control panel (most TVs then
# go to standby). If the server can't be reached the screen is left as it is.
screen_power() {
  local last="" want out
  while true; do
    want="$(curl -sf --max-time 10 "$SERVER/api/screen" \
      | python3 -c 'import json, sys; print("on" if json.load(sys.stdin)["on"] else "off")' 2>/dev/null)"
    out="$(output)"
    if [ -n "$want" ] && [ -n "$out" ] && [ "$want" != "$last" ]; then
      if [ "$want" = on ]; then
        wlr-randr --output "$out" --on "${ROT_ARGS[@]}" && last=on
      else
        wlr-randr --output "$out" --off && last=off
      fi
    fi
    sleep 60
  done
}

[ ${#ROT_ARGS[@]} -gt 0 ] && wlr-randr --output "$(output)" "${ROT_ARGS[@]}"
screen_power &

while true; do
  until curl -sf -o /dev/null "$URL"; do sleep 2; done   # never open Chromium onto an error page
  # After a power cut Chromium thinks it crashed and shows a "Restore pages?" bar. Tell it all was fine.
  if [ -f "$PREF" ]; then
    sed -i 's/"exited_cleanly":false/"exited_cleanly":true/; s/"exit_type":"[^"]*"/"exit_type":"Normal"/' "$PREF"
  fi
  "$BROWSER" --kiosk --noerrdialogs --disable-infobars --disable-session-crashed-bubble \
    --check-for-update-interval=31536000 --autoplay-policy=no-user-gesture-required \
    --password-store=basic --disable-features=Translate "$URL"
  sleep 3
done
