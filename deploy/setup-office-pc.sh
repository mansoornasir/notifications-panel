#!/bin/bash
# Notice board: set up this Ubuntu PC (the office PC or NUC) to keep the board's encrypted daily backup.
# Made by Settings > Backup > "Set up office PC backup", which puts this board's address and a backup key
# inside, so download it from there rather than using this template.
#
#   bash notice-board-pc-setup.sh                 copies in ~/notice-board-backups, newest 14 kept
#   bash notice-board-pc-setup.sh --folder /srv/nb-backups --keep 30
#
# It asks for your password once (sudo) to keep the PC from sleeping, then copies now and every day by
# itself, also with nobody logged in. The PC needs no address of its own in the panel: it finds the board
# even after the board's address changes. Copies are encrypted on the board; this PC can't open them.
# Stop: python3 ~/.local/share/notice-board-backup/pc-backup.py --uninstall   (the copies stay)
set -euo pipefail
[ "$(id -u)" -ne 0 ] || { echo "Run as the normal user, not root: it asks for the password when it needs it."; exit 1; }
DIR="$HOME/.local/share/notice-board-backup"
mkdir -p "$DIR"
chmod 700 "$DIR"
# The backup script, with the key: only this user can read it.
( umask 077; cat > "$DIR/pc-backup.py.new" ) <<'NB_PC_BACKUP_PY'
__PCBACKUP__
NB_PC_BACKUP_PY
sync
mv "$DIR/pc-backup.py.new" "$DIR/pc-backup.py"

echo "== This PC: always on, timer service running (asks for your password once)"
MISSING=()
command -v python3 >/dev/null || MISSING+=(python3)
command -v crontab >/dev/null || MISSING+=(cron)
if [ ${#MISSING[@]} -gt 0 ]; then sudo apt-get update && sudo apt-get install -y "${MISSING[@]}"; fi
sudo systemctl enable --now cron
# A sleeping PC takes no copies. Ubuntu suspends an idle desktop by default.
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null

echo "== Daily copies"
python3 "$DIR/pc-backup.py" --install "$@" || echo "The first copy did not work (see above). The PC tries again every hour."
echo
echo "Done. To start again after a power cut by itself, set the PC's BIOS to \"Power on after AC loss\"."
