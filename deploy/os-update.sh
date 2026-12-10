#!/bin/bash
# Pi OS update from the control panel (Board control, "Update Pi OS"): every package, then a check for a new
# notice board version. Installed by setup-pi.sh as the root-owned /usr/local/sbin/notice-board-os-update and
# run by notice-board-os-update.service, never by the server itself (a server restart would kill it halfway).
# The output goes to the journal; the panel shows it. docs/pi-setup.md, "Pi OS updates".
set -u -o pipefail
export DEBIAN_FRONTEND=noninteractive
# Wait for the desktop's own update checker instead of failing on its lock; keep changed config files.
APT=(apt-get -y -o DPkg::Lock::Timeout=600 -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold)

# The network watchdog restarts the Pi after 15 minutes without the router: not in the middle of an update.
# A power cut starts it again at boot (the timer is enabled).
systemctl stop notice-board-net.timer 2>/dev/null
trap 'systemctl start notice-board-net.timer 2>/dev/null' EXIT

if [ "$(findmnt -n -o FSTYPE /)" = overlay ]; then
  echo "FAIL  The read-only root is on: the update would be lost at the next reboot (docs/pi-setup.md, Power-cut hardening, step 3)"
  exit 1
fi
echo "== Finishing an update that was stopped halfway, if any"
dpkg --configure -a || { echo "FAIL  dpkg --configure -a did not finish"; exit 1; }
echo "== Package lists"
"${APT[@]}" update || { echo "FAIL  Could not download the package lists (no internet?)"; exit 1; }
echo "== Installing updates"
"${APT[@]}" full-upgrade || { echo "FAIL  The update did not finish: press Update Pi OS again"; exit 1; }
sync
echo "== Notice board: checking GitHub for a new version"
if [ -f /data/notice-board/update.conf ]; then
  systemctl --no-block start notice-board-update.service && echo "OK    Started (see Activity)"
else echo "      Updates from GitHub are off on this board"; fi
echo "OK    Pi OS is up to date. Reboot the board to use the new versions (Chromium, kernel, firmware)."
