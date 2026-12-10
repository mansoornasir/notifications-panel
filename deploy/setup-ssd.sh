#!/bin/bash
# Moves /data (app, database, uploads) from the SD card to a USB SSD. Run once on the main board, before or
# after setup-pi.sh, and before turning on the read-only root (docs/pi-setup.md, Power-cut hardening):
#   lsblk -o NAME,SIZE,MODEL,TRAN            find the SSD's name, like sda
#   bash setup-ssd.sh /dev/sda               ERASES that disk (it asks first), then moves /data onto it
# The SSD gets one ext4 partition labelled nb-data, mounted at /data by that label (/etc/fstab).
# What was in /data is copied over; the old folder stays as /data-before-ssd until you delete it.
# If the SD card dies later, the SSD keeps everything: recover.sh finds it (docs/backups.md, "If the SD card dies").
set -euo pipefail
FSTAB="${FSTAB:-/etc/fstab}"   # FSTAB and DATA_MNT: only for testing
DATA="${DATA_MNT:-/data}"
LABEL=nb-data
# Also in recover.sh. nofail: a missing SSD must not stop the Pi booting (SSH still works); the
# server then refuses to start (RequiresMountsFor=/data) rather than run on an empty SD folder.
LINE="LABEL=$LABEL $DATA ext4 defaults,noatime,nofail,x-systemd.device-timeout=30s 0 2"

DISK="$(readlink -f "${1:-/nonexistent}")"
if [ ! -b "$DISK" ] || ! [[ "$(lsblk -dno TYPE "$DISK")" =~ ^(disk|loop)$ ]]; then
  echo "usage: bash setup-ssd.sh /dev/sdX   (the whole disk, not a partition; see lsblk -o NAME,SIZE,MODEL,TRAN)"
  exit 1
fi
if [ "$(findmnt -no FSTYPE /)" = overlay ]; then
  echo "The read-only root is on, so /etc/fstab changes would be lost. Turn it off (sudo raspi-config,"
  echo "Performance Options, Overlay File System), reboot, and run this again."
  exit 1
fi
if mountpoint -q "$DATA"; then echo "$DATA is already on its own drive ($(findmnt -no SOURCE "$DATA"))."; exit 1; fi
for m in / /boot/firmware; do
  SRC="$(findmnt -no SOURCE "$m" 2>/dev/null)" || continue
  PARENT="$(lsblk -no PKNAME "$SRC" 2>/dev/null | head -n 1)"
  [ -n "$PARENT" ] || PARENT="$(lsblk -dno NAME "$SRC" 2>/dev/null)"   # a filesystem on the whole disk
  if [ -z "$PARENT" ] && [ "$m" = / ]; then echo "Can't tell which disk the system runs from; stopping to be safe."; exit 1; fi
  if [ "/dev/$PARENT" = "$DISK" ]; then echo "$DISK holds the running system. Choose the SSD."; exit 1; fi
done
OTHER="$(lsblk -lnpo NAME,LABEL | awk -v l="$LABEL" -v d="$DISK" '$2 == l && index($1, d) != 1 {print $1}')"
if [ -n "$OTHER" ]; then echo "Another drive is already labelled $LABEL ($OTHER). Unplug it first."; exit 1; fi
for p in $(lsblk -lnpo NAME "$DISK"); do
  if findmnt -rno TARGET -S "$p" | grep -qv '^/media/'; then
    echo "$p is in use ($(findmnt -rno TARGET -S "$p" | head -n 1)). Not that disk?"; exit 1
  fi
done

echo
lsblk -o NAME,SIZE,MODEL,TRAN,FSTYPE,LABEL,MOUNTPOINT "$DISK"
echo
[ -t 0 ] || { echo "Run this in a terminal: it asks before erasing."; exit 1; }
read -r -p "Everything on $DISK will be erased. Type $DISK to go on: " ANSWER
[ "$ANSWER" = "$DISK" ] || { echo "Stopped. Nothing was changed."; exit 1; }

WAS_RUNNING=""
if systemctl is-active -q notice-board 2>/dev/null; then WAS_RUNNING=1; sudo systemctl stop notice-board; fi
NEW=""
FSTAB_DONE=""
failed() {
  [ -z "$NEW" ] || { sudo umount "$NEW" 2>/dev/null; rmdir "$NEW" 2>/dev/null; }
  if [ -n "$FSTAB_DONE" ]; then echo "Stopped by the error above. $FSTAB already lists the SSD; the previous one is $FSTAB.before-ssd."
  else echo "Stopped by the error above. $DATA and $FSTAB are unchanged."; fi
  [ -z "$WAS_RUNNING" ] || sudo systemctl start notice-board
}
trap failed ERR

echo "== Erasing and formatting $DISK"
for p in $(lsblk -lnpo NAME "$DISK"); do   # the desktop mounts a plugged-in drive under /media
  while findmnt -rn -S "$p" >/dev/null; do sudo umount "$p"; done
done
printf 'label: gpt\n,,L\n' | sudo sfdisk --quiet --wipe always --wipe-partitions always "$DISK"
sudo udevadm settle 2>/dev/null || sleep 3
PART="$(lsblk -lnpo NAME,TYPE "$DISK" | awk '$2 == "part" {print $1; exit}')"
[ -n "$PART" ] || { echo "The new partition did not show up."; false; }
sudo mkfs.ext4 -q -F -L "$LABEL" "$PART"

echo "== Copying $DATA to the SSD"
NEW="$(mktemp -d)"
sudo mount "$PART" "$NEW"
[ ! -d "$DATA" ] || sudo cp -a "$DATA/." "$NEW/"
sync
sudo umount "$NEW"
rmdir "$NEW"
NEW=""

echo "== Mounting the SSD at $DATA"
sudo cp "$FSTAB" "$FSTAB.before-ssd"
awk -v d="$DATA" '$2 != d' "$FSTAB" | sudo tee "$FSTAB.new" >/dev/null
echo "$LINE" | sudo tee -a "$FSTAB.new" >/dev/null
sudo mv "$FSTAB.new" "$FSTAB"   # a power cut leaves either the old or the new file, never half of one
FSTAB_DONE=1
OLD=""
if [ -d "$DATA" ]; then
  OLD="$DATA-before-ssd"
  [ ! -e "$OLD" ] || OLD="$OLD-$(date +%Y%m%d-%H%M%S)"
  sudo mv "$DATA" "$OLD"
fi
sudo mkdir "$DATA"
sudo systemctl daemon-reload 2>/dev/null || true
sudo mount -T "$FSTAB" "$DATA"
mountpoint -q "$DATA"
for t in $(findmnt -rno TARGET -S "$PART" | grep '^/media/' || true); do sudo umount "$t"; done
sync
trap - ERR
[ -z "$WAS_RUNNING" ] || sudo systemctl start notice-board

echo
echo "Done: $DATA is now on the SSD ($PART, label $LABEL)."
[ -z "$OLD" ] || echo "The old SD-card copy is in $OLD. Once the board looks right after a reboot: sudo rm -rf $OLD"
ARGS=()
[ ! -f "$DATA/notice-board/setup-args" ] || mapfile -t ARGS < "$DATA/notice-board/setup-args"
echo "Next, (again) with the board's options, so the saved clock time moves to the SSD too:"
echo "  bash $DATA/notice-board/app/deploy/setup-pi.sh ${ARGS[*]}"
echo "Then: sudo reboot, and bash $DATA/notice-board/app/deploy/check-pi.sh"
echo "Then the read-only root: docs/pi-setup.md, Power-cut hardening, step 3."
