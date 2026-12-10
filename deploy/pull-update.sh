#!/bin/bash
# Installs a new version from GitHub when the board's branch (live) moves. docs/pi-setup.md, "Updates from GitHub".
# Run every 5 minutes by notice-board-update.timer as the desktop user; set up with setup-updates.sh.
# Only a move of the branch installs: a version copied with push.sh stays until the branch moves again.
# A version that does not start is put back by install-app.sh and not tried again; the activity log says so.
# Everything is in main(): bash reads a script while it runs, and this file is replaced by the update.
main() {
  set -u -o pipefail   # pipefail: a broken git archive must not install a half-extracted app
  local NB="${NB_DIR:-/data/notice-board}"   # NB_DIR: only for testing
  local REPO="$NB/repo" URL="" BRANCH=live
  [ -f "$NB/update.conf" ] && . "$NB/update.conf"
  [ -n "$URL" ] || { echo "Updates from GitHub are off (no $NB/update.conf)"; return 0; }
  export GIT_SSH_COMMAND="ssh -i $NB/update-key -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$NB/update-known-hosts -o ConnectTimeout=20 -o ServerAliveInterval=15 -o ServerAliveCountMax=4"  # a stalled fetch gives up in a minute: it blocks Reboot meanwhile
  [ -d "$REPO" ] || git init -q --bare "$REPO" || return 1
  if ! git -C "$REPO" fetch -q --depth 1 --no-tags "$URL" "+refs/heads/$BRANCH:refs/heads/$BRANCH"; then
    # No internet is normal. A local copy a power cut damaged is not: drop it, it is fetched again next time.
    git -C "$REPO" fsck --connectivity-only >/dev/null 2>&1 || { echo "Local copy damaged: removed it" >&2; rm -rf "$REPO"; }
    return 1
  fi
  # When the board last reached GitHub: the control panel warns when this is more than a day ago.
  date +%s > "$NB/update-checked.new" && mv "$NB/update-checked.new" "$NB/update-checked"
  local new seen about result
  new="$(git -C "$REPO" rev-parse -q --verify "refs/heads/$BRANCH^{commit}")" || { rm -rf "$REPO"; return 1; }
  seen="$(cat "$NB/update-seen" 2>/dev/null)"
  [ "$new" != "$seen" ] || return 0
  about="$(git -C "$REPO" log -1 --format='%h %s' "$new" | cut -c1-200)"
  echo "Installing $about"
  rm -rf "$NB/app.pull" && mkdir "$NB/app.pull" || return 1
  # The fetch worked but the files can't be read: a power cut damaged the local copy. Kept, it would fail like
  # this every time while the check still looks fine. Dropped, it is fetched again in full next time.
  git -C "$REPO" archive "$new" | tar -xf - -C "$NB/app.pull" \
    || { echo "Could not unpack $about: removed the local copy, it is fetched again next time" >&2; rm -rf "$REPO"; return 1; }
  # The same files as push.sh: no hidden files at the top (data/ and __pycache__ are never in git).
  find "$NB/app.pull" -mindepth 1 -maxdepth 1 -name '.*' -exec rm -rf {} +
  # Git keeps the scripts without the execute bit (made on Windows); admin-window runs its script directly.
  chmod +x "$NB/app.pull"/deploy/*.sh
  # A version whose update scripts don't parse would install, then no later version could install itself.
  bash -n "$NB/app.pull/deploy/pull-update.sh" && bash -n "$NB/app.pull/deploy/install-app.sh" \
    || { echo "$about: its update scripts do not parse; not installed" >&2; return 1; }
  # Its own install-app.sh, run from a copy: Windows (the tests) cannot rename a folder with a script open in it.
  cp "$NB/app.pull/deploy/install-app.sh" "$NB/install-app.run" || return 1
  bash "$NB/install-app.run" "$NB" app.pull
  case $? in
    0) result="installed a new version" ;;
    1) result="new version failed"; about="$about: it did not start, so the previous version runs" ;;
    *) return 1 ;;   # nothing changed: try again next time
  esac
  printf '%s\n' "$new" > "$NB/update-seen.new" && sync && mv "$NB/update-seen.new" "$NB/update-seen" && sync
  # The control panel's Activity log, through the version now running, then the Slack message (slack.py).
  # The log comes first: a version put back may be older than slack.py.
  (cd "$NB/app" && DATA_DIR="$NB/data" python3 -c \
    'import sys, db; db.log(db.connect(), "board", sys.argv[1], sys.argv[2]); import slack; slack.deploy(*sys.argv[1:])' \
    "$result" "$about") || true
  [ "$result" = "installed a new version" ]
}
main "$@"
exit $?
