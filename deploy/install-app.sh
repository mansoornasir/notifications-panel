#!/bin/bash
# Puts a new app folder in place and restarts the server; puts the previous one back if the new one does
# not answer. Run on the Pi by push.sh (app copied from a PC) and pull-update.sh (app from GitHub):
#   bash install-app.sh /data/notice-board app.new
# The swap is two renames, so a power cut never leaves a half-updated app.
# Exit code: 0 the new version runs (or this Pi has no server), 1 it did not answer and the previous one
# was put back (the failed one is kept in app.failed), 2 nothing was changed.
# Everything is in main(): bash reads a script while it runs, and this file moves with the swap.
main() {
  set -u
  local NB="$1" NEW="$2"
  cd "$NB" || return 2
  exec 9>>install.lock
  flock -w 300 9 || { echo "Another install is still running: nothing was changed" >&2; return 2; }
  [ -d "$NEW" ] || return 2
  local server=""
  systemctl is-enabled notice-board >/dev/null 2>&1 && server=1
  if [ -n "$server" ] && [ -d app.old ] && ! curl -sf -o /dev/null --max-time 5 http://localhost:8080/api/display; then
    # The running version does not answer: a power cut probably came while it was being tried. Keep the
    # version before it (app.old) as the one to go back to, not this one.
    sync && rm -rf app.failed && { [ ! -d app ] || mv app app.failed; } && mv -T "$NEW" app && sync || return 2
  else
    # -T: if the service put app.old back in between (its ExecStartPre), fail instead of moving into it.
    sync && rm -rf app.old && { [ ! -d app ] || mv app app.old; } && mv -T "$NEW" app && sync || return 2
  fi
  if [ -z "$server" ]; then
    echo 'Server service not installed (normal on a screen-only Pi; otherwise run deploy/setup-pi.sh)'
    return 0
  fi
  answers() {  # the display data needs the code and the database to work, not just the web server
    for _ in $(seq 30); do
      curl -sf -o /dev/null --max-time 5 http://localhost:8080/api/display && return 0
      sleep 1
    done
    return 1
  }
  # -n: never wait for a password (the timer has no terminal); setup-pi.sh adds a rule for this restart
  sudo -n systemctl restart notice-board
  if answers; then echo "New version is running."; return 0; fi
  echo "The new version does not answer. Last log lines:" >&2
  journalctl -u notice-board -n 15 --no-pager >&2 || true
  if [ ! -d app.old ]; then echo "No previous version to go back to." >&2; return 1; fi
  rm -rf app.failed && mv app app.failed && mv -T app.old app && sync
  sudo -n systemctl restart notice-board
  if answers; then
    echo "Put the previous version back; it is running. The failed one is in $NB/app.failed" >&2
  else
    echo "Put the previous version back, but it does not answer either: check journalctl -u notice-board" >&2
  fi
  return 1
}
main "$@"
exit $?
