#!/bin/bash
# Turns on updates from GitHub (docs/pi-setup.md, "Updates from GitHub"): every 5 minutes the board checks the
# repository's live branch and installs it when it moves. Run on the Pi as the desktop user, in Pi Connect's
# Remote shell or over SSH. The last step asks for the sudo password.
#   bash /data/notice-board/app/deploy/setup-updates.sh OWNER/REPO
#   bash /data/notice-board/app/deploy/setup-updates.sh --off     turns updates off
# The first run makes a read-only key and shows it: add it in GitHub (repository > Settings > Deploy keys),
# then run this again. GitHub is reached on port 443 (ssh.github.com), which networks that block SSH allow.
set -euo pipefail
NB=/data/notice-board
APP="$NB/app"
ME="$(id -un)"
[ "$(id -u)" -ne 0 ] || { echo "Run as the desktop user, not root."; exit 1; }
put() { cat > "$1.new" && sync && mv "$1.new" "$1" && sync; }   # never write a file in place

if [ "${1:-}" = --off ]; then
  rm -f "$NB/update.conf"   # the timer does nothing without it, even if the steps below fail
  sudo systemctl disable --now notice-board-update.timer 2>/dev/null || true
  sudo rm -f /etc/systemd/system/notice-board-update.service /etc/systemd/system/notice-board-update.timer
  sudo systemctl daemon-reload
  rm -rf "$NB/repo" "$NB/update-seen"
  echo "Updates from GitHub are off. If you no longer need the key, delete it in GitHub (Settings > Deploy keys)."
  exit 0
fi
REPO_NAME="${1:?usage: setup-updates.sh OWNER/REPO   (or --off)}"
[[ "$REPO_NAME" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] \
  || { echo "Give the repository as OWNER/REPO, for example myname/notifications-panel"; exit 1; }
URL="ssh://git@ssh.github.com:443/$REPO_NAME.git"
BRANCH=live

# GitHub's published host key (api.github.com/meta), so nothing else can pose as GitHub.
echo "[ssh.github.com]:443 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl" \
  | put "$NB/update-known-hosts"
HAD_KEY=""; [ ! -f "$NB/update-key" ] || HAD_KEY=1   # e.g. put back by recover.sh: GitHub already knows it
[ -f "$NB/update-key" ] || ssh-keygen -q -t ed25519 -N "" -C "notice-board@$(hostname)" -f "$NB/update-key"
export GIT_SSH_COMMAND="ssh -i $NB/update-key -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$NB/update-known-hosts -o ConnectTimeout=20"

echo "== GitHub access"
OFFLINE=""
if heads="$(git ls-remote --heads "$URL" 2>&1)"; then :
elif grep -qiE "permission denied|not found|not appear to be a git" <<<"$heads"; then
  echo "$heads" | tail -n 3
  echo
  echo "The board cannot read $REPO_NAME yet. In GitHub open the repository > Settings > Deploy keys >"
  echo "Add deploy key. Title: notice board. Key (one line):"
  echo
  echo "    $(cat "$NB/update-key.pub")"
  echo
  echo "Leave \"Allow write access\" off, save, then run this again."
  exit 1
else
  echo "$heads" | tail -n 3
  # No network yet (a rebuilt board) or GitHub down: not a key problem. A known key needs nothing in GitHub,
  # so set the timer up anyway: it tries every 5 minutes. A new key must first be added in GitHub.
  [ -n "$HAD_KEY" ] || { echo "GitHub can't be reached now. Run this again once the board is online."; exit 1; }
  echo "GitHub can't be reached now: the timer below tries again every 5 minutes."
  OFFLINE=1
fi
if [ -z "$OFFLINE" ] && ! grep -q "refs/heads/$BRANCH\$" <<<"$heads"; then
  echo "The repository has no $BRANCH branch yet. On your PC: git push origin master:$BRANCH   Then run this again."
  exit 1
fi
printf 'URL=%s\nBRANCH=%s\n' "$URL" "$BRANCH" | put "$NB/update.conf"
if [ -z "$OFFLINE" ]; then
  echo "OK: the board can read $REPO_NAME"
  echo "== First check (installs the $BRANCH branch now; later only when it moves)"
  bash "$APP/deploy/pull-update.sh" || echo "The first check failed (see above). The timer tries again every 5 minutes."
fi

echo "== Timer, every 5 minutes"
sed "s/__USER__/$ME/" "$APP/deploy/notice-board-update.service" \
  | sudo tee /etc/systemd/system/notice-board-update.service >/dev/null
sudo cp "$APP/deploy/notice-board-update.timer" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now notice-board-update.timer
echo
echo "Done. To change the board, push to $BRANCH (for example: git push origin master:$BRANCH)."
echo "It is installed within 5 minutes. The control panel's Activity log shows each new version."
