#!/bin/bash
# One-time Raspberry Pi setup. Run as the desktop user (not root) after copying the app to /data/notice-board/app:
#   bash /data/notice-board/app/deploy/setup-pi.sh                       main board (server + screen)
#   bash /data/notice-board/app/deploy/setup-pi.sh --screen-only http://192.168.1.50:8080
#                                                                        extra screen showing the main board
#   add  --rotate 90  (or 270) for a TV mounted in portrait
#   add  --screen-name library  to show only that screen's items (names are set in Settings > Screens)
set -euo pipefail
[ "$(id -u)" -ne 0 ] || { echo "Run as the normal desktop user, not root."; exit 1; }

SERVER=""
ROTATE=""
SCREEN=""
while [ $# -gt 0 ]; do
  case "$1" in
    --screen-only) SERVER="${2:?--screen-only needs an address}"; shift 2 ;;
    --rotate) ROTATE="${2:?--rotate needs 90, 180 or 270}"; shift 2 ;;
    --screen-name) SCREEN="${2:?--screen-name needs a name}"; shift 2 ;;
    *) echo "Unknown option: $1"; exit 1 ;;
  esac
done
if [ -n "$SERVER" ] && ! [[ "$SERVER" =~ ^https?://[A-Za-z0-9.:-]+$ ]]; then
  echo "--screen-only needs the main board's address, like http://192.168.1.50:8080"; exit 1
fi
if [ -n "$ROTATE" ] && ! [[ "$ROTATE" =~ ^(90|180|270)$ ]]; then
  echo "--rotate must be 90, 180 or 270"; exit 1
fi
if [ -n "$SCREEN" ] && ! [[ "$SCREEN" =~ ^[a-z0-9][a-z0-9-]{0,29}$ ]]; then
  echo "--screen-name: lower-case letters, digits and -, like cs-block"; exit 1
fi

APP=/data/notice-board/app
ME="$(id -un)"

echo "== Packages"
sudo apt-get update
sudo apt-get install -y fake-hwclock curl unzip wlr-randr
if [ -z "$SERVER" ]; then
  sudo apt-get install -y poppler-utils   # PDF conversion
fi

echo "== Data folder and screen settings"
sudo mkdir -p /data/notice-board/data
sudo chown -R "$ME": /data/notice-board
{
  echo "# Read by deploy/kiosk.sh at login. Change with setup-pi.sh, or edit and reboot."
  if [ -n "$SERVER" ]; then echo "NB_SERVER=$SERVER"; fi
  if [ -n "$ROTATE" ]; then echo "ROTATE=$ROTATE"; fi
  if [ -n "$SCREEN" ]; then echo "SCREEN=$SCREEN"; fi
} > /data/notice-board/screen.conf

if [ -z "$SERVER" ]; then
  echo "== Server service (restarts automatically, and if it hangs)"
  sed "s/__USER__/$ME/" "$APP/deploy/notice-board.service" | sudo tee /etc/systemd/system/notice-board.service >/dev/null
  sudo systemctl daemon-reload
  sudo systemctl enable --now notice-board
fi

echo "== Kiosk browser on login"
mkdir -p "$HOME/.config/labwc"
# Run through bash so it works even if an update loses the execute bit.
grep -qs kiosk.sh "$HOME/.config/labwc/autostart" || echo "bash $APP/deploy/kiosk.sh &" >> "$HOME/.config/labwc/autostart"
sudo raspi-config nonint do_boot_behaviour B4   # boot to desktop, auto-login
sudo raspi-config nonint do_blanking 1          # never blank the screen

echo "== Hardware watchdog (reboots a frozen Pi)"
sudo mkdir -p /etc/systemd/system.conf.d
printf "[Manager]\nRuntimeWatchdogSec=15\n" | sudo tee /etc/systemd/system.conf.d/watchdog.conf >/dev/null

echo "== Auto-repair filesystem on boot"
CMDLINE=/boot/firmware/cmdline.txt
grep -q "fsck.repair=yes" "$CMDLINE" || sudo sed -i 's/$/ fsck.repair=yes/' "$CMDLINE"

echo
echo "Time zone: $(timedatectl show -p Timezone --value 2>/dev/null) (sleep hours and expiry use it; change with sudo timedatectl set-timezone ...)"
echo "Done. Reboot to start the kiosk:  sudo reboot"
if [ -z "$SERVER" ]; then
  echo "Control panel: http://$(hostname -I | awk '{print $1}'):8080/admin"
  echo "Read-only root (overlayfs) is a separate step: see README, 'Power-cut hardening'."
else
  echo "This screen shows $SERVER/display"
fi
