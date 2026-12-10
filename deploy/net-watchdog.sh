#!/bin/bash
# Brings the network back when it drops and stays down: on 2026-12-08 the Pi left the Wi-Fi and came back
# only after a power cycle. docs/pi-setup.md, "Network watchdog".
# Run every minute as root by notice-board-net.timer. setup-pi.sh installs a root-owned copy as
# /usr/local/sbin/notice-board-net-watchdog: the app folder belongs to the desktop user and to updates.
#   Router not answering for 5 minutes: restart NetworkManager.
#   Still not answering after 15 minutes: restart the Pi.
# Only when the router answered earlier in this boot (the mark is in /run, which a restart empties). So when
# a power cut took the router down too, or the board has no network at all, it restarts the Pi at most once.
set -u
STATE="${NET_STATE:-/run/notice-board-net}"   # NET_STATE, UPTIME_FILE, NB_DIR: only for testing
NB="${NB_DIR:-/data/notice-board}"
mkdir -p "$STATE"
# Seconds since boot, not the clock: the clock jumps when network time syncs after a power cut.
now="$(cut -d. -f1 "${UPTIME_FILE:-/proc/uptime}")"

router_answers() {
  local gw="" dev=""
  read -r gw dev < <(ip -4 route show default | awk '{ for (i = 1; i < NF; i++) { if ($i == "via") g = $(i + 1); if ($i == "dev") d = $(i + 1) } print g, d; exit }')
  [ -n "$gw" ] || return 1
  ping -c1 -W3 "$gw" >/dev/null 2>&1 && return 0
  # Some networks block ping to the router; it still answers ARP.
  [ -n "$dev" ] && command -v arping >/dev/null && arping -c1 -w3 -I "$dev" "$gw" >/dev/null 2>&1
}

# What the network looked like, into the system log: the trace the 2026-12-08 drop did not leave.
trace() {
  echo "Network state:"
  nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device 2>&1
  ip -4 address 2>&1
  ip -4 route 2>&1
  echo "Last kernel messages (the Wi-Fi driver):"
  journalctl -k -n 20 --no-pager 2>&1
}

# The control panel's Activity log, on the main board. Run as the database's owner, so its files stay theirs.
activity() {
  [ -f "$NB/data/app.db" ] || return 0
  (cd "$NB/app" && runuser -u "$(stat -c %U "$NB/data/app.db")" -- env DATA_DIR="$NB/data" python3 -c \
    'import sys, db; db.log(db.connect(), "board", sys.argv[1], sys.argv[2])' "$1" "$2") || true
}

if router_answers; then
  [ -f "$STATE/down" ] && echo "The router answers again after $((now - $(cat "$STATE/down"))) s"
  rm -f "$STATE/down" "$STATE/restarted"
  touch "$STATE/was-up"
  exit 0
fi
[ -f "$STATE/was-up" ] || exit 0
if [ ! -f "$STATE/down" ]; then
  echo "$now" > "$STATE/down"
  echo "The router does not answer"
  trace
  exit 0
fi
down=$((now - $(cat "$STATE/down")))
if [ "$down" -ge 900 ]; then
  echo "The router has not answered for $((down / 60)) minutes: restarting the Pi"
  trace
  activity "restarted the Pi" "the network was down for $((down / 60)) minutes"
  journalctl --sync 2>/dev/null
  sync
  systemctl reboot
elif [ "$down" -ge 300 ] && [ ! -f "$STATE/restarted" ]; then
  echo "The router has not answered for $((down / 60)) minutes: restarting NetworkManager"
  trace
  touch "$STATE/restarted"
  activity "restarted the network" "the router did not answer for $((down / 60)) minutes"
  systemctl restart NetworkManager
fi
exit 0
