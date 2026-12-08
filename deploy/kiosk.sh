#!/bin/bash
# Started by the desktop autostart. Waits for the server, then keeps Chromium full-screen forever.
# Optional settings in /data/notice-board/screen.conf (written by setup-pi.sh):
#   NB_SERVER=http://192.168.1.50:8080   screen-only Pi: address of the main board
#   ROTATE=90                             portrait TV: 90 or 270
#   SCREEN=library                        this screen's name (Settings > Advanced > Screens in the control panel)
CONF=/data/notice-board/screen.conf
# shellcheck source=/dev/null  # written on the Pi by setup-pi.sh, not in git
[ -f "$CONF" ] && . "$CONF"
SERVER="${NB_SERVER:-http://localhost:8080}"
URL="$SERVER/display"
[ -n "${SCREEN:-}" ] && URL="$URL?screen=$SCREEN"
BROWSER="$(command -v chromium || command -v chromium-browser)"
PREF="$HOME/.config/chromium/Default/Preferences"

# The TV: HDMI outputs only. Pi Connect adds a virtual "NOOP" output that must never be switched off.
output() { wlr-randr 2>/dev/null | awk '/^HDMI/ {print $1; exit}'; }

# wlr-randr lines of one output on stdin: prints a 1080p mode to switch to when the TV runs above 1080p
# (a 4K TV makes Chromium draw four times the pixels: a hotter Pi and jerky slides), else nothing.
pick_mode() {
  awk '/^ +[0-9]+x[0-9]+ px/ { split($1, wh, "x"); if (/current/) cw = wh[1] + 0
         if ($1 == "1920x1080" && (best == "" || (!good && $3 + 0 >= 59 && $3 + 0 < 61))) {
           best = $1 "@" $3 "Hz"; good = ($3 + 0 >= 59 && $3 + 0 < 61) } }
       END { if (cw > 1920 && best != "") print best }'
}

# 1080p, rotation, and on: checked every minute, because plugging the TV back in (or a TV waking from
# standby) resets the output to its own preferred mode and drops the rotation.
fit_output() {
  local out="$1" info mode tr args=()
  info="$(wlr-randr 2>/dev/null | awk -v o="$out" '/^[^ ]/ {on = ($1 == o)} on')"
  printf '%s\n' "$info" | grep -q "Enabled: no" && args+=(--on)
  mode="$(printf '%s\n' "$info" | pick_mode)"
  [ -n "$mode" ] && args+=(--mode "$mode")
  tr="$(printf '%s\n' "$info" | awk '/Transform:/ {print $2}')"
  [ -n "${ROTATE:-}" ] && [ "$tr" != "$ROTATE" ] && args+=(--transform "$ROTATE")
  [ ${#args[@]} -eq 0 ] || wlr-randr --output "$out" "${args[@]}"
}

# HDMI-CEC: tell the TV itself to go to standby / wake up (TVs that ignore a lost signal stay lit all
# night otherwise). Best effort on every HDMI port; does nothing without cec-ctl (package v4l-utils).
cec() {
  command -v cec-ctl >/dev/null || return 0
  local d pa
  for d in /dev/cec*; do
    [ -e "$d" ] || continue
    timeout 10 cec-ctl -d "$d" --playback >/dev/null 2>&1   # claim an address before sending
    timeout 10 cec-ctl -d "$d" --to 0 "--$1" >/dev/null 2>&1 && echo "kiosk: CEC $1 sent on $d"
    if [ "$1" = image-view-on ]; then   # and switch the TV to this input
      pa="$(timeout 10 cec-ctl -d "$d" 2>/dev/null | awk '/Physical Address/ {print $NF; exit}')"
      [ -n "$pa" ] && [ "$pa" != f.f.f.f ] && timeout 10 cec-ctl -d "$d" --to 15 --active-source phys-addr="$pa" >/dev/null 2>&1
    fi
  done
}

# Night sleep: during the hours set in the control panel, switch the HDMI signal off and send the TV
# to standby; wake it in the morning (and at every start, e.g. after a power cut left the TV in standby).
# If the server can't be reached the screen is left as it is.
screen_power() {
  local last="" want out
  while true; do
    want="$(curl -sf --max-time 10 "$SERVER/api/screen" \
      | python3 -c 'import json, sys; print("on" if json.load(sys.stdin)["on"] else "off")' 2>/dev/null)"
    out="$(output)"
    if [ -n "$want" ] && [ "$want" != "$last" ]; then
      if [ "$want" = on ]; then
        cec image-view-on   # first: a TV in standby may not show up as an output at all
        [ -n "$out" ] && wlr-randr --output "$out" --on
      else
        [ -n "$out" ] && wlr-randr --output "$out" --off
        cec standby
      fi
      last="$want"
    fi
    [ "$last" = on ] && out="$(output)" && [ -n "$out" ] && fit_output "$out"
    sleep 60
  done
}

out="$(output)"
[ -n "$out" ] && fit_output "$out"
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
