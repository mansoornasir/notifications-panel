#!/bin/bash
# Prints the Pi's Wi-Fi profiles (NetworkManager keyfiles, with their passwords: eduroam's too) as a tar on
# stdout, for the office PC backup, which the board encrypts before it leaves the board; recover.sh puts them
# back. NetworkManager keeps these files readable only by root, so setup-pi.sh installs a root-owned copy as
# /usr/local/sbin/notice-board-wifi-export and lets the board's user run only that through sudo.
set -eu
shopt -s nullglob
cd /etc/NetworkManager/system-connections
# Only Wi-Fi, not wired or VPN profiles.
# shortcut: a certificate file a profile names (802-1x.ca-cert=/path) is not included; put it back by hand.
for f in *.nmconnection; do
  if grep -qx 'type=wifi' "$f"; then printf '%s\0' "$f"; fi
done | tar --null -T - -cf -
