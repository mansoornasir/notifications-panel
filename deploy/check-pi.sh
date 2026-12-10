#!/bin/bash
# Checks a Pi after setup-pi.sh and a reboot: everything that can't be tested on a PC. Changes nothing.
# Run as the desktop user, on the Pi or over SSH:
#   bash /data/notice-board/app/deploy/check-pi.sh
#   bash /data/notice-board/app/deploy/check-pi.sh --hdmi-test   also switches the TV signal off for 10 s
#                                                                (as the night sleep does): watch the TV
# Each line is OK, WARN (works, but worth fixing) or FAIL (fix before relying on the board).
# The exit code is the number of FAILs.
set -u
HDMI_TEST=""
for a in "$@"; do
  case "$a" in
    --hdmi-test) HDMI_TEST=1 ;;
    *) echo "Unknown option: $a"; exit 99 ;;
  esac
done
[ "$(id -u)" -ne 0 ] || { echo "Run as the normal desktop user, not root."; exit 99; }

NB=/data/notice-board
ME="$(id -un)"
FAILS=0
WARNS=0
ok()   { printf '  OK    %s\n' "$*"; }
warn() { printf '  WARN  %s\n' "$*"; WARNS=$((WARNS + 1)); }
fail() { printf '  FAIL  %s\n' "$*"; FAILS=$((FAILS + 1)); }
info() { printf '        %s\n' "$*"; }
has()  { command -v "$1" >/dev/null 2>&1; }

NB_SERVER="" ROTATE="" SCREEN=""
[ -f "$NB/screen.conf" ] && . "$NB/screen.conf"
MAIN=""
[ -n "$NB_SERVER" ] || MAIN=1
URL="${NB_SERVER:-http://localhost:8080}"

# Over SSH there is no desktop session in the environment: use the logged-in one, as kiosk.sh sees it.
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [ -z "${WAYLAND_DISPLAY:-}" ]; then
  for s in "$XDG_RUNTIME_DIR"/wayland-*; do
    case "$s" in *.lock) ;; *) [ -S "$s" ] && { export WAYLAND_DISPLAY="${s##*/}"; break; } ;; esac
  done
fi

echo "== System"
MODEL="$(tr -d '\0' 2>/dev/null < /proc/device-tree/model)"
info "${MODEL:-unknown model}, $(. /etc/os-release; echo "$PRETTY_NAME"), $(uname -m)"
case "$(. /etc/os-release; echo "$VERSION_CODENAME")" in
  trixie|bookworm) ok "Raspberry Pi OS release" ;;
  *) warn "Not Trixie or Bookworm: the setup was written for those" ;;
esac
[ "$(uname -m)" = aarch64 ] && ok "64-bit" || warn "Not 64-bit Raspberry Pi OS ($(uname -m)): the 64-bit image is the tested one"
if python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
  ok "Python $(python3 -c 'import platform; print(platform.python_version())')"
else
  fail "Python 3.11 or newer is needed"
fi
MISSING=()
# Pi OS is updated by hand (docs/pi-setup.md, Pi OS updates). apt's log is rotated monthly, so read the old ones too.
LAST_UP="$(zcat -f /var/log/apt/history.log* 2>/dev/null | grep -B1 -E '^Commandline: apt(-get)? .*upgrade' \
  | sed -n 's/^Start-Date: \([0-9-]*\).*/\1/p' | sort | tail -n 1)"
if [ -z "$LAST_UP" ]; then warn "Pi OS has not been updated since it was installed (docs/pi-setup.md, Pi OS updates)"
elif [ $(( ($(date +%s) - $(date -d "$LAST_UP" +%s)) / 86400 )) -gt 45 ]; then
  warn "Pi OS was last updated on $LAST_UP: more than 45 days ago (docs/pi-setup.md, Pi OS updates)"
else ok "Pi OS updated on $LAST_UP"; fi
# A power cut or a reboot in the middle of an update leaves packages half-installed.
if dpkg --audit 2>/dev/null | grep -q .; then
  fail "A Pi OS update was stopped halfway: press Update Pi OS again (Board control), or run sudo dpkg --configure -a"
fi
for p in curl wlr-randr fake-hwclock unzip openssl $([ -n "$MAIN" ] && echo poppler-utils); do
  dpkg -s "$p" >/dev/null 2>&1 || MISSING+=("$p")
done
if [ ${#MISSING[@]} -eq 0 ]; then ok "Packages installed"
else warn "Missing packages: ${MISSING[*]} (with internet: sudo apt-get install ${MISSING[*]})"; fi
has curl || fail "curl is missing: kiosk.sh cannot start the browser without it"
if has vcgencmd; then
  T="$(vcgencmd get_throttled 2>/dev/null | sed 's/.*=//')"  # bit 0: under-voltage now, bit 16: since boot
  if [ -z "$T" ]; then info "vcgencmd gave no power reading"
  elif [ "$T" = 0x0 ]; then ok "Power supply: no under-voltage since boot"
  elif (( T & 0x10001 )); then warn "Power supply too weak (get_throttled=$T): use the official Pi power supply"
  else warn "The Pi slowed down to cool off (get_throttled=$T): give it air or a heatsink"; fi
fi
# What the power supply told a Pi 5 at boot (USB-PD): the official 27 W supply gives 5000 mA. On 2026-12-09 a Pi
# that read 900 mA switched itself off under full load. A stronger supply on the same Pi also read 900 mA but held
# full load, so the reading can come from the Pi's socket or cable: still a warning, the cause is worth finding.
PSU_MA="$(od -An -tu4 --endian=big /proc/device-tree/chosen/power/max_current 2>/dev/null | tr -d ' ')"
if [[ "$MODEL" == *"Pi 5"* ]] && [ -n "$PSU_MA" ]; then
  if [ "$PSU_MA" -ge 5000 ]; then ok "Power supply offers 5 A"
  else warn "The power supply offered only $PSU_MA mA at boot, not 5 A: under full load the Pi can switch off. Use the official 27 W supply, plugged straight into the Pi (no adapter, switch or extension cable)"; fi
fi
FREE=$(df -Pk /data 2>/dev/null | awk 'NR == 2 {print int($4 / 1024)}')
if [ -z "$FREE" ]; then fail "No /data folder (run setup-pi.sh first)"
elif [ "$FREE" -lt 500 ]; then fail "Only $FREE MB free on /data: uploads are refused below 500 MB"
elif [ "$FREE" -lt 2048 ]; then warn "Only $FREE MB free on /data"
else ok "$FREE MB free on /data"; fi

echo "== Power cuts"
ROOT_FS="$(findmnt -n -o FSTYPE /)"
DATA_FS="$(findmnt -no FSTYPE /data 2>/dev/null)"
if mountpoint -q /data && [ "$DATA_FS" != ext4 ]; then
  fail "/data is mounted as $DATA_FS, not ext4: on overlay or tmpfs every upload is lost on reboot"
  [ "$DATA_FS" != overlay ] || echo "        In /boot/firmware/cmdline.txt change overlayroot=tmpfs to overlayroot=tmpfs:recurse=0, then reboot"
elif mountpoint -q /data; then ok "/data is its own partition ($(findmnt -no SOURCE /data))"
elif [ "$ROOT_FS" = overlay ]; then fail "Read-only root is on but /data is not a partition: every upload is lost on reboot"
else warn "/data is on the system partition (docs/pi-setup.md, Power-cut hardening, step 3)"; fi
[ "$ROOT_FS" = overlay ] && ok "Read-only root (overlay) is on" \
  || warn "Read-only root is off: a power cut can still damage the system (docs/pi-setup.md, Power-cut hardening, step 3)"
if grep -q fsck.repair=yes /proc/cmdline; then ok "Filesystems are repaired at boot"
elif grep -qs fsck.repair=yes /boot/firmware/cmdline.txt; then warn "fsck.repair=yes is set but not active yet: reboot"
else fail "fsck.repair=yes is missing from /boot/firmware/cmdline.txt (run setup-pi.sh)"; fi
WD="$(systemctl show -p RuntimeWatchdogUSec --value 2>/dev/null)"
case "$WD" in
  ""|0|infinity) warn "Hardware watchdog is off (setup-pi.sh turns it on after a reboot)" ;;
  *) ok "Hardware watchdog: a frozen Pi reboots after $WD" ;;
esac
# Not just "is /var/log/journal there": Pi OS has that folder empty while it keeps the log in memory.
if journalctl --header -n0 2>/dev/null | grep -q "File path: /var/log/journal"; then ok "System log is kept across restarts (journalctl -b -1: the run before the last restart)"
else warn "System log is kept in memory only: a power cut erases what happened before it (run setup-pi.sh, or docs/troubleshooting.md)"; fi
# Updates never refresh the root-owned copy: compare it with the app's.
if ! systemctl is-active -q notice-board-net.timer; then
  warn "Network watchdog is off: a Pi that loses the Wi-Fi stays off the network until a power cycle (docs/pi-setup.md, Network watchdog)"
elif ! cmp -s "$NB/app/deploy/net-watchdog.sh" /usr/local/sbin/notice-board-net-watchdog; then
  warn "Network watchdog runs an older copy: install the new one (docs/pi-setup.md, Network watchdog)"
else ok "Network watchdog: reconnects after 5 minutes without the router, restarts the Pi after 15"; fi
# The server's unit, too: an old one can't put app/ back after a power cut during an update.
if [ -n "$MAIN" ] && ! sed "s/__USER__/$ME/" "$NB/app/deploy/notice-board.service" | cmp -s - /etc/systemd/system/notice-board.service; then
  warn "The server's systemd unit is older than the app's: install the new one (docs/pi-setup.md, under 'To update the app later')"
fi

echo "== Clock"
TZ_NAME="$(timedatectl show -p Timezone --value 2>/dev/null)"
case "$TZ_NAME" in
  ""|UTC|Etc/UTC|Europe/London) warn "Time zone is '${TZ_NAME:-unknown}': sleep hours and dates follow it. Fix: sudo timedatectl set-timezone Asia/Karachi" ;;
  *) ok "Time zone $TZ_NAME, now $(date '+%a %d %b %Y %H:%M')" ;;
esac
[ "$(date +%Y)" -ge 2025 ] || fail "The clock says $(date +%Y): set it (control panel button, or sudo date -s ...)"
if [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" = yes ]; then ok "Network time is working"
else warn "No network time: after a power cut the time comes from the battery clock or the last save. Ask IT for a campus time server"; fi
if [ -r /sys/class/rtc/rtc0/since_epoch ]; then
  D=$(( $(date +%s) - $(cat /sys/class/rtc/rtc0/since_epoch) ))
  if [ "${D#-}" -le 60 ]; then ok "Hardware clock matches (Pi 5: is its battery fitted? Without it, it forgets the time when unplugged)"
  else warn "Hardware clock is $D s off the system time"; fi
else
  info "No hardware clock: after a power cut the time restarts from fake-hwclock's last save"
fi
FHC="$(sed -n 's/^FILE=//p' /etc/default/fake-hwclock 2>/dev/null | tr -d '"')"
FHC="${FHC:-/etc/fake-hwclock.data}"
if dpkg -s fake-hwclock >/dev/null 2>&1; then
  if mountpoint -q /data && [[ "$FHC" != /data/* ]]; then
    warn "fake-hwclock saves to $FHC, which the read-only root forgets: run setup-pi.sh again to keep it on /data"
  elif [ ! -f "$FHC" ]; then
    warn "fake-hwclock has never saved the time ($FHC is missing)"
  else
    AGE=$(( ($(date +%s) - $(stat -c %Y "$FHC")) / 60 ))
    if [ "$AGE" -gt 120 ]; then warn "fake-hwclock last saved $AGE minutes ago: it should save every hour (cron or timer missing?)"
    else ok "fake-hwclock saves to $FHC, last $AGE minutes ago"; fi
  fi
  for u in fake-hwclock fake-hwclock-load notice-board-clock; do   # older and Trixie unit names, then ours
    if systemctl is-failed -q "$u" 2>/dev/null; then fail "$u failed at boot: systemctl status $u"; fi
  done
fi

if [ -n "$MAIN" ]; then
  echo "== Server"
  if systemctl is-active -q notice-board && systemctl is-enabled -q notice-board; then ok "Service running and starts at boot"
  else fail "Service not running: journalctl -u notice-board -n 30"; fi
  if curl -sf --max-time 5 -o /dev/null http://localhost:8080/api/health; then ok "Server answers on port 8080"
  else fail "Server does not answer on http://localhost:8080"; fi
  CONF="$NB/server.conf"
  if grep -qs '^TLS_CERT=' "$CONF"; then
    if curl -skf --max-time 5 -o /dev/null https://localhost:8443/admin; then ok "HTTPS control panel answers on port 8443"
    else fail "HTTPS is set up but https://localhost:8443/admin does not answer: journalctl -u notice-board -n 30"; fi
  else
    warn "No HTTPS: passwords cross the Wi-Fi readable (setup-pi.sh --https)"
  fi
  grep -qs '^ADMIN_ALLOW=' "$CONF" && ok "Control panel limited to $(sed -n 's/^ADMIN_ALLOW=//p' "$CONF")" \
    || warn "Control panel open to every address on the network (setup-pi.sh --admin-allow <staff range>)"
  H=/usr/local/sbin/notice-board-set-clock
  if [ "$(stat -c %U "$H" 2>/dev/null)" = root ] && sudo -n -l "$H" >/dev/null 2>&1; then ok "Clock button can set the time"
  else fail "Clock button won't work: $H missing or not allowed through sudo (run setup-pi.sh)"; fi
  # The rules listed by name: "sudo -l <command>" also says yes when only the password rule allows it.
  RULES="$(sudo -n -l 2>/dev/null | tr -s ' \n' ' ')"
  if [[ "$RULES" == *"/usr/bin/systemctl reboot"* && "$RULES" == *"/usr/bin/systemctl --no-block start notice-board-update.service"* ]]; then
    ok "Board control can reboot the Pi and check for updates"
  else warn "Board control can't reboot the Pi or check for updates: the sudo rule is missing (docs/pi-setup.md, Board control)"; fi
  if [[ "$RULES" == *"/usr/bin/systemctl --no-block start notice-board-os-update.service"* ]] \
    && [ -f /etc/systemd/system/notice-board-os-update.service ] \
    && [ "$(stat -c %U /usr/local/sbin/notice-board-os-update 2>/dev/null)" = root ]; then
    ok "Board control can update Pi OS"
  else warn "Board control can't update Pi OS: its service or sudo rule is missing (docs/pi-setup.md, Board control)"; fi
  if [[ "$RULES" == *"/usr/local/sbin/notice-board-wifi-export"* ]] \
    && [ "$(stat -c %U /usr/local/sbin/notice-board-wifi-export 2>/dev/null)" = root ]; then
    ok "Office PC copies can carry the Wi-Fi networks (eduroam)"
  else warn "Office PC copies have no Wi-Fi networks: the helper or its sudo rule is missing (docs/pi-setup.md, Board control)"; fi
  # Updates never refresh these root-owned copies either (missing ones are reported above).
  for P in set-clock os-update wifi-export; do
    R="/usr/local/sbin/notice-board-$P"
    [ ! -f "$R" ] || cmp -s "$NB/app/deploy/$P.sh" "$R" \
      || warn "$R is an older copy: install the new one: sudo install -m 755 -o root -g root $NB/app/deploy/$P.sh $R"
  done
  has pdftoppm && ok "PDF uploads (pdftoppm)" || warn "PDF uploads won't work: sudo apt-get install poppler-utils"
  python3 -c "import cryptography" 2>/dev/null && ok "Student cards can store passwords (python3-cryptography)" \
    || warn "Student cards won't work: sudo apt-get install python3-cryptography"
  [ -f "$NB/data/setup-code" ] && info "No account yet. The control panel asks for this setup code: $(cat "$NB/data/setup-code")"

  echo "== USB backup"
  # Same search as the server (find_usb_folder): /media/<user>/<stick>/notice-board-backups
  USB="$(ls -d /media/*/notice-board-backups /media/*/*/notice-board-backups 2>/dev/null | head -n 1)"
  # /media/root-ro and /media/root-rw are the read-only root's own mounts, not sticks
  STICKS="$(findmnt -rn -o TARGET | grep '^/media/' | grep -Ev '^/media/root-r[ow](/|$)' || true)"
  if [ -n "$USB" ]; then
    T="$USB/.nb-check-$$"
    if touch "$T" 2>/dev/null; then rm -f "$T"; ok "Backup folder $USB is writable"
    else fail "Backup folder $USB is not writable by $ME"; fi
    LAST="$(ls -1 "$USB"/notice-board-backup-*.zip 2>/dev/null | sort | tail -n 1)"
    if [ -n "$LAST" ]; then ok "Newest backup: ${LAST##*/}"; else info "No backup yet: the first one is made within the hour"; fi
    SIZE=$(du -sm "$NB/data" 2>/dev/null | cut -f1)
    if [ "$(findmnt -n -o FSTYPE --target "$USB")" = vfat ] && [ "${SIZE:-0}" -gt 3500 ]; then
      warn "The stick is FAT32, which holds files up to 4 GB, and the data is already $SIZE MB: format it as exFAT"
    fi
    case "$(findmnt -n -o FSTYPE --target "$USB")" in
      ntfs*|fuseblk) warn "The stick is NTFS: after a power cut Linux may stop writing to it until Windows repairs it. A stick formatted exFAT is safer" ;;
    esac
  elif [ -n "$STICKS" ]; then
    warn "A drive is plugged in ($STICKS) but has no folder named notice-board-backups at its top"
  else
    warn "No USB stick: no copy of the content off this board (plug in a backup stick, or set up the laptop backup)"
  fi
fi

echo "== Screen"
BROWSER="$(command -v chromium || command -v chromium-browser)"
[ -n "$BROWSER" ] && ok "Chromium installed" || fail "Chromium is missing: sudo apt-get install chromium"
grep -qs kiosk.sh "$HOME/.config/labwc/autostart" && ok "kiosk.sh starts at login" \
  || fail "kiosk.sh is not in ~/.config/labwc/autostart (run setup-pi.sh)"
if pgrep -x labwc >/dev/null; then ok "Desktop is labwc"
elif pgrep -x wayfire >/dev/null; then fail "Desktop is wayfire, which ignores labwc's autostart: sudo raspi-config, Advanced Options, Wayland, labwc"
else warn "No desktop session is running (auto-login off, or no screen plugged in at boot?)"; fi
AL="$(grep -hs '^autologin-user=' /etc/lightdm/lightdm.conf /etc/lightdm/lightdm.conf.d/*.conf | tail -n 1 | cut -d= -f2)"
[ "$AL" = "$ME" ] && ok "Logs in as $ME automatically" \
  || warn "Could not confirm auto-login as $ME: sudo raspi-config, System Options, Boot / Auto Login, Desktop Autologin"
pgrep -x swayidle >/dev/null && warn "swayidle is running: the screen may blank. sudo raspi-config, Display Options, Screen Blanking, No" \
  || ok "No screen-blanking program running"
if pgrep -f deploy/kiosk.sh >/dev/null && pgrep -f -- --kiosk >/dev/null; then ok "Kiosk browser is running"
else warn "Kiosk browser is not running (reboot after setup-pi.sh)"; fi
D="$URL/display${SCREEN:+?screen=$SCREEN}"
curl -sf --max-time 5 -o /dev/null "$D" && ok "Display page answers: $D" || fail "Display page does not answer: $D"
[ -n "$SCREEN" ] && info "Screen name '$SCREEN': it must also be listed in the control panel, Settings, Screens"

if ! has wlr-randr; then
  fail "wlr-randr is missing: night sleep and rotation won't work (sudo apt-get install wlr-randr)"
elif ! RANDR="$(wlr-randr 2>/dev/null)" || [ -z "$RANDR" ]; then
  warn "Can't reach the desktop to read the screen settings (nobody logged in?)"
else
  OUT="$(awk '/^[^ ]/ {print $1; exit}' <<< "$RANDR")"
  MODE="$(grep -m1 'current' <<< "$RANDR" | awk '{print $1, $3}')"
  TRANSFORM="$(awk '/Transform:/ {print $2; exit}' <<< "$RANDR")"
  info "Output $OUT, ${MODE:-mode unknown} Hz, rotation ${TRANSFORM:-normal}"
  case "$MODE" in
    3840x2160*|4096x2160*) warn "The TV runs at 4K: the Pi draws 4 times the pixels and video may stutter. 1920x1080 is enough" ;;
    "") warn "No current screen mode: is the TV on and plugged in?" ;;
    *) ok "Screen mode" ;;
  esac
  if [ -n "$ROTATE" ] && [ "$TRANSFORM" != "$ROTATE" ]; then fail "Rotation is ${TRANSFORM:-normal}, screen.conf says $ROTATE"; fi
  if [ -n "$HDMI_TEST" ]; then
    ROT=()
    [ -n "$ROTATE" ] && ROT=(--transform "$ROTATE")
    info "Switching the TV signal off for 10 seconds. Watch the TV."
    wlr-randr --output "$OUT" --off
    sleep 10
    wlr-randr --output "$OUT" --on "${ROT[@]}"
    sleep 5
    wlr-randr 2>/dev/null | grep -q 'Enabled: yes' && ok "Screen signal back on" || fail "Screen signal did not come back"
    pgrep -f -- --kiosk >/dev/null && ok "Browser still running" || fail "Browser closed when the signal went off"
    info "Check by eye: the TV went to standby (or showed 'no signal'), then came back with the board full-screen."
  fi
fi

if [ -n "$BROWSER" ]; then
  # What this Chromium says it can play, and whether 1080p H.264 is smooth (powerEfficient = hardware).
  TMP="$(mktemp -d)"
  cat > "$TMP/c.html" <<'EOF'
<body><script>
const v = document.createElement("video"), out = [];
for (const [n, c] of [["H.264", "avc1.640028"], ["HEVC", "hvc1.1.6.L120.90"], ["VP9", "vp09.00.40.08"], ["AV1", "av01.0.08M.08"]])
  out.push(n + ":" + (v.canPlayType(`video/mp4; codecs="${c}"`) || "no"));
const cfg = (fps) => ({ type: "file", video: { contentType: 'video/mp4; codecs="avc1.640028"', width: 1920, height: 1080, bitrate: 8e6, framerate: fps } });
Promise.all([30, 60].map((f) => navigator.mediaCapabilities.decodingInfo(cfg(f)).then((r) => `1080p${f}:smooth=${r.smooth},hardware=${r.powerEfficient}`)))
  .then((r) => { document.body.textContent = "RES" + "ULT " + out.concat(r).join(" "); });  // split: grep must not find the source
</script></body>
EOF
  # --password-store=basic: otherwise the keyring's password prompt opens on the TV, over the board.
  R="$(timeout 90 "$BROWSER" --headless=new --no-first-run --password-store=basic --user-data-dir="$TMP/profile" --virtual-time-budget=5000 \
    --dump-dom "file://$TMP/c.html" 2>/dev/null | grep -o 'RESULT.*' | sed 's/<.*//; s/^RESULT //')"
  rm -rf "$TMP"
  if [ -z "$R" ]; then warn "Could not ask Chromium which videos it plays"
  else
    info "Chromium video support: $R"
    [[ "$R" == *"H.264:no"* ]] && fail "This Chromium can't play H.264 video: uploaded MP4s won't play" || ok "H.264 video plays"
    [[ "$R" == *"HEVC:no"* ]] || info "HEVC plays here too; the panel still refuses HEVC uploads (other screens may not play it)"
    [[ "$R" == *"1080p60:smooth=false"* ]] && warn "1080p 60 fps video may stutter: ask for 30 fps (HandBrake 'Fast 1080p30')"
  fi
  info "Also play a real uploaded video on the TV and watch it for stutter."
fi

echo "== Network"
info "Addresses: $(hostname -I 2>/dev/null)"
if has nmcli; then
  CON="$(nmcli -t -f NAME,TYPE con show --active 2>/dev/null | grep -v ':loopback' | head -n 1 | cut -d: -f1)"
  if [ -n "$CON" ] && [ "$(nmcli -g ipv4.method con show "$CON" 2>/dev/null)" = auto ]; then
    if [ -n "$MAIN" ]; then warn "Address comes from DHCP: ask IT to reserve it, or extra screens and staff bookmarks lose the board"
    else info "Address comes from DHCP (fine for an extra screen)"; fi
  elif [ -n "$CON" ]; then ok "Fixed address ($CON)"; fi
  if nmcli -t -f TYPE device 2>/dev/null | grep -qx wifi; then
    if grep -rqsE '^\s*wifi\.powersave\s*=\s*2' /etc/NetworkManager/conf.d/; then ok "Wi-Fi power saving is off"
    else warn "Wi-Fi power saving is on: the Wi-Fi can drop or answer late (run setup-pi.sh, or docs/pi-setup.md, Networks and eduroam)"; fi
  fi
fi
if ss -tuln 2>/dev/null | grep -qE '[:.]111\s'; then
  warn "Port 111 (rpcbind) is open to the network, and the board does not use it (run setup-pi.sh, or docs/pi-setup.md, Security notes)"
else ok "Port 111 (rpcbind) is closed"; fi
if [ -z "$MAIN" ]; then
  curl -sf --max-time 5 -o /dev/null "$NB_SERVER/api/health" && ok "Main board answers at $NB_SERVER" \
    || fail "Main board does not answer at $NB_SERVER"
fi

echo "== Updates from GitHub"
if [ -f "$NB/update.conf" ]; then
  BR="$(. "$NB/update.conf"; echo "$BRANCH")"
  systemctl is-active -q notice-board-update.timer && ok "On: the board installs the $BR branch when it moves"     || fail "update.conf is there but the timer is off: run deploy/setup-updates.sh again"
  if [ "$(systemctl show -p Result --value notice-board-update.service)" = success ]; then ok "Last check worked"
  else warn "Last check failed (no internet, or the deploy key was removed): journalctl -u notice-board-update -n 20"; fi
  [ -f "$NB/update-seen" ] && info "Last version from GitHub: $(cut -c1-7 "$NB/update-seen")"
else
  info "Off (deploy/setup-updates.sh turns them on)"
fi

echo
echo "$FAILS FAIL, $WARNS WARN"
exit $(( FAILS > 98 ? 98 : FAILS ))
