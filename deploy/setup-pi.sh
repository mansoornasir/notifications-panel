#!/bin/bash
# One-time Raspberry Pi setup. Run as the desktop user (not root) after copying the app to /data/notice-board/app:
#   bash /data/notice-board/app/deploy/setup-pi.sh                       main board (server + screen)
#   bash /data/notice-board/app/deploy/setup-pi.sh --screen-only http://192.168.1.50:8080
#                                                                        extra screen showing the main board
#   add  --rotate 90  (or 270) for a TV mounted in portrait
#   add  --screen-name library  to show only that screen's items (names are set in Settings > Advanced > Screens)
# Main board only:
#   add  --admin-allow 10.0.5.0/24  to allow the control panel only from these addresses (comma-separated)
#   add  --https                   to serve the control panel encrypted on port 8443 (self-signed certificate)
#   add  --push-url https://notices.example.edu.pk   phone notifications: students sign up at this public address,
#                                  which a tunnel or proxy forwards to port 8081 (docs/control-panel.md, "Phone notifications")
set -euo pipefail
[ "$(id -u)" -ne 0 ] || { echo "Run as the normal desktop user, not root."; exit 1; }

OPTIONS=("$@")
SERVER=""
ROTATE=""
SCREEN=""
ALLOW=""
HTTPS=""
PUSH_URL=""
while [ $# -gt 0 ]; do
  case "$1" in
    --screen-only) SERVER="${2:?--screen-only needs an address}"; shift 2 ;;
    --rotate) ROTATE="${2:?--rotate needs 90, 180 or 270}"; shift 2 ;;
    --screen-name) SCREEN="${2:?--screen-name needs a name}"; shift 2 ;;
    --admin-allow) ALLOW="${2:?--admin-allow needs addresses, like 10.0.5.0/24}"; shift 2 ;;
    --https) HTTPS=1; shift ;;
    --push-url) PUSH_URL="${2:?--push-url needs an https:// address}"; shift 2 ;;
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
if [ -n "$ALLOW" ] && ! [[ "$ALLOW" =~ ^[0-9A-Fa-f.:/,\ ]+$ ]]; then
  echo "--admin-allow takes addresses or networks separated by commas, like 10.0.5.0/24,10.0.6.12"; exit 1
fi
if [ -n "$PUSH_URL" ] && ! [[ "$PUSH_URL" =~ ^https://[A-Za-z0-9.-]+$ ]]; then
  echo "--push-url needs the public address only, like https://notices.example.edu.pk"; exit 1
fi
if [ -n "$SERVER" ] && { [ -n "$ALLOW" ] || [ -n "$HTTPS" ] || [ -n "$PUSH_URL" ]; }; then
  echo "--admin-allow, --https and --push-url are for the main board, not with --screen-only"; exit 1
fi

APP=/data/notice-board/app
ME="$(id -un)"
put() { cat > "$1.new" && sync && mv "$1.new" "$1" && sync; }   # never write a file in place

echo "== Packages"
PKGS=(chromium fake-hwclock curl unzip wlr-randr openssl v4l-utils iputils-arping)   # recent Pi OS images ship without Chromium; v4l-utils: cec-ctl (TV standby); arping: network watchdog
[ -n "$SERVER" ] || PKGS+=(poppler-utils python3-cryptography rclone gnupg)   # PDF conversion; student cards (cms.py); Google Drive backup; office PC backup
MISSING=()
for p in "${PKGS[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || MISSING+=("$p"); done
# Without internet (e.g. rebuilding after a power cut took the network down too) carry on: the board
# works without them, except PDF uploads without poppler-utils and student cards without python3-cryptography.
if [ ${#MISSING[@]} -gt 0 ]; then
  { sudo apt-get update && sudo apt-get install -y "${MISSING[@]}"; } \
    || echo "WARNING: could not install ${MISSING[*]}. Later, with internet: sudo apt-get install ${MISSING[*]}"
fi

echo "== Data folder and screen settings"
sudo mkdir -p /data/notice-board/data
sudo chown -R "$ME": /data/notice-board
{
  echo "# Read by deploy/kiosk.sh at login. Change with setup-pi.sh, or edit and reboot."
  if [ -n "$SERVER" ]; then echo "NB_SERVER=$SERVER"; fi
  if [ -n "$ROTATE" ]; then echo "ROTATE=$ROTATE"; fi
  if [ -n "$SCREEN" ]; then echo "SCREEN=$SCREEN"; fi
} | put /data/notice-board/screen.conf
# The options of this run, one per line: deploy/recover.sh replays them on a new SD card.
printf '%s\n' "${OPTIONS[@]}" | sed '/^$/d' | put /data/notice-board/setup-args

if [ -z "$SERVER" ]; then
  echo "== Control panel access"
  TLS=/data/notice-board/tls
  if [ -n "$HTTPS" ] && [ ! -f "$TLS/cert.pem" ]; then
    mkdir -p "$TLS"
    printf '[req]\ndistinguished_name = dn\n[dn]\n' > "$TLS/openssl.cnf"
    # Without a network (rebuilding after an outage) there is no address yet: the name alone still works.
    IP="$(hostname -I | awk '{print $1}')"
    SAN="DNS:$(hostname).local"
    [ -z "$IP" ] || SAN="IP:$IP,$SAN"
    openssl req -config "$TLS/openssl.cnf" -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=$(hostname)" \
      -addext "subjectAltName=$SAN" \
      -keyout "$TLS/key.pem" -out "$TLS/cert.pem"
    chmod 600 "$TLS/key.pem"
  fi
  {
    echo "# Read by the notice-board service. Change with setup-pi.sh, or edit and: sudo systemctl restart notice-board"
    if [ -n "$ALLOW" ]; then echo "ADMIN_ALLOW=\"$ALLOW\""; fi
    if [ -n "$HTTPS" ]; then echo "TLS_CERT=$TLS/cert.pem"; echo "TLS_KEY=$TLS/key.pem"; fi
    if [ -n "$PUSH_URL" ]; then echo "PUSH_PORT=8081"; echo "PUSH_URL=$PUSH_URL"; fi
  } | put /data/notice-board/server.conf

  echo "== Clock button in the control panel"
  # A root-owned copy (the app folder belongs to the desktop user, who must not be able to change it),
  # and a sudo rule for exactly that program. sudo skips sudoers.d files with a dot, so .new is inert.
  # The restart is for push.sh: newer Pi OS cards ask for the password on any other sudo.
  # Reboot, the update check and the Pi OS update: the control panel's Board control (boardctl.py), exactly
  # these command lines. The Pi OS update runs a root-owned copy too, as its own service.
  sudo install -m 755 -o root -g root "$APP/deploy/set-clock.sh" /usr/local/sbin/notice-board-set-clock
  sudo install -m 755 -o root -g root "$APP/deploy/os-update.sh" /usr/local/sbin/notice-board-os-update
  # The Wi-Fi profiles (eduroam's password) for the office PC's encrypted copy: readable only by root.
  sudo install -m 755 -o root -g root "$APP/deploy/wifi-export.sh" /usr/local/sbin/notice-board-wifi-export
  sudo install -m 644 "$APP/deploy/notice-board-os-update.service" /etc/systemd/system/
  sudo systemctl daemon-reload
  echo "$ME ALL=(root) NOPASSWD: /usr/local/sbin/notice-board-set-clock, /usr/bin/systemctl restart notice-board, /usr/bin/systemctl reboot, /usr/bin/systemctl --no-block start notice-board-update.service, /usr/bin/systemctl --no-block start notice-board-os-update.service, /usr/local/sbin/notice-board-wifi-export" \
    | sudo tee /etc/sudoers.d/notice-board.new >/dev/null
  sudo chmod 440 /etc/sudoers.d/notice-board.new
  if sudo visudo -cf /etc/sudoers.d/notice-board.new >/dev/null; then
    sudo mv /etc/sudoers.d/notice-board.new /etc/sudoers.d/notice-board
  else
    sudo rm -f /etc/sudoers.d/notice-board.new
    echo "WARNING: could not add the sudo rule; the control panel cannot set the clock or reboot the board"
  fi

  echo "== Server service (restarts automatically, and if it hangs)"
  sed "s/__USER__/$ME/" "$APP/deploy/notice-board.service" | sudo tee /etc/systemd/system/notice-board.service >/dev/null
  sudo systemctl daemon-reload
  sudo systemctl enable notice-board
  sudo systemctl restart notice-board   # picks up a changed server.conf on a re-run
fi

echo "== Kiosk browser on login"
mkdir -p "$HOME/.config/labwc"
# Run through bash so it works even if an update loses the execute bit.
grep -qs kiosk.sh "$HOME/.config/labwc/autostart" || echo "bash $APP/deploy/kiosk.sh &" >> "$HOME/.config/labwc/autostart"
# "admin-window": the control panel over the board, for changes from home through Raspberry Pi Connect
mkdir -p "$HOME/.local/bin"
ln -sf "$APP/deploy/admin-window.sh" "$HOME/.local/bin/admin-window"
sudo raspi-config nonint do_boot_behaviour B4   # boot to desktop, auto-login
sudo raspi-config nonint do_blanking 1          # never blank the screen

echo "== Hardware watchdog (reboots a frozen Pi)"
sudo mkdir -p /etc/systemd/system.conf.d
printf "[Manager]\nRuntimeWatchdogSec=15\n" | sudo tee /etc/systemd/system.conf.d/watchdog.conf >/dev/null

echo "== System log kept across restarts (shows what happened before a power cut or a freeze)"
# On the SD card, at most 64 MB; written to disk every minute, so a power cut loses at most the last minute.
# Pi OS keeps it in memory (40-rpi-volatile-storage.conf, to spare the SD card): a later name overrides that.
sudo mkdir -p /etc/systemd/journald.conf.d
printf "[Journal]\nStorage=persistent\nSystemMaxUse=64M\nSyncIntervalSec=60\n" \
  | sudo tee /etc/systemd/journald.conf.d/90-notice-board.conf >/dev/null
sudo systemctl restart systemd-journald
sudo journalctl --flush   # a restarted journald keeps writing to memory until flushed (normally done at boot)

echo "== Network watchdog (reconnects, then restarts the Pi, when the router stops answering)"
# A root-owned copy, as for the clock button: the app folder belongs to the desktop user and to updates.
sudo install -m 755 -o root -g root "$APP/deploy/net-watchdog.sh" /usr/local/sbin/notice-board-net-watchdog
sudo install -m 644 "$APP/deploy/notice-board-net.service" "$APP/deploy/notice-board-net.timer" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now notice-board-net.timer

echo "== Wi-Fi power saving off (with it on, the Pi's Wi-Fi can drop off the network or answer late)"
# The default for every Wi-Fi profile that does not set its own, eduroam and later ones included.
# NetworkManager reads it when it starts: from the reboot below.
sudo mkdir -p /etc/NetworkManager/conf.d
printf "[connection]\nwifi.powersave = 2\n" | sudo tee /etc/NetworkManager/conf.d/90-notice-board-wifi.conf >/dev/null

echo "== Port 111 closed (rpcbind: for network drives, which the board does not use)"
# It answers every device on the network. Masked, not removed: Pi OS's desktop packages need nfs-common, which brings it.
sudo systemctl mask --now rpcbind.socket rpcbind.service

echo "== Package lists downloaded daily (the weekly Slack report counts the Pi OS updates waiting)"
# The lists only: nothing is installed. Updates stay with Update Pi OS in the panel. apt-daily.timer runs it.
printf 'APT::Periodic::Update-Package-Lists "1";\n' | sudo tee /etc/apt/apt.conf.d/20notice-board-lists >/dev/null

if mountpoint -q /data && dpkg -s fake-hwclock >/dev/null 2>&1; then
  echo "== Saved clock time on /data"
  # Without a battery clock (Pi 4) the time after a power cut is fake-hwclock's last save. With the
  # read-only root a save on the SD card is forgotten, so keep it on /data and load it once that is mounted.
  # (fake-hwclock-load runs before the root fsck, before /data exists, so it can't wait for it: a second
  # load does. Load only moves the clock forward, so running twice is harmless.)
  { grep -sv '^FILE=' /etc/default/fake-hwclock || true; echo "FILE=/data/fake-hwclock.data"; } \
    | sudo tee /etc/default/fake-hwclock.new >/dev/null
  sudo mv /etc/default/fake-hwclock.new /etc/default/fake-hwclock
  sudo fake-hwclock save
  printf "[Unit]\nDescription=Restore the saved clock from /data\nRequiresMountsFor=/data\nBefore=notice-board.service time-sync.target\n\n[Service]\nType=oneshot\nExecStart=/usr/sbin/fake-hwclock load\n\n[Install]\nWantedBy=multi-user.target\n" \
    | sudo tee /etc/systemd/system/notice-board-clock.service >/dev/null
  sudo systemctl daemon-reload
  sudo systemctl enable notice-board-clock
fi

echo "== Auto-repair filesystem on boot"
CMDLINE=/boot/firmware/cmdline.txt
# sync: /boot is FAT, with no journal; a power cut before the write reaches the card could leave no boot line
grep -q "fsck.repair=yes" "$CMDLINE" || { sudo sed -i 's/$/ fsck.repair=yes/' "$CMDLINE" && sync; }

echo
echo "Time zone: $(timedatectl show -p Timezone --value 2>/dev/null) (sleep hours and expiry use it; change with sudo timedatectl set-timezone ...)"
echo "Done. Reboot to start the kiosk:  sudo reboot"
echo "After the reboot, check everything:  bash $APP/deploy/check-pi.sh --hdmi-test"
if [ -z "$SERVER" ]; then
  if [ -n "$HTTPS" ]; then
    echo "Control panel: https://$(hostname -I | awk '{print $1}'):8443/admin (accept the certificate warning once per browser)"
  else
    echo "Control panel: http://$(hostname -I | awk '{print $1}'):8080/admin"
  fi
  echo "Read-only root (overlayfs) is a separate step: see docs/pi-setup.md, 'Power-cut hardening'."
  # Written by the server while no account exists (so a student can't create the first admin first).
  if [ -f /data/notice-board/data/setup-code ]; then
    echo "First visit to the control panel: it asks for this setup code: $(cat /data/notice-board/data/setup-code)"
  fi
else
  echo "This screen shows $SERVER/display"
fi
