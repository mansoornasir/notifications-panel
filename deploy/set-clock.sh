#!/bin/bash
# Sets the Pi's clock from the control panel ("Set the board's clock to this computer's time"), for a
# campus network without time servers. setup-pi.sh installs a root-owned copy as
# /usr/local/sbin/notice-board-set-clock and lets the board's user run only that through sudo.
# Usage: notice-board-set-clock <unix seconds>
set -eu
[[ "${1:-}" =~ ^[0-9]{10}$ ]] || { echo "usage: notice-board-set-clock <unix seconds>" >&2; exit 2; }
date -s "@$1" >/dev/null
# Keep it over a power cut: fake-hwclock restores the saved time at boot ("force": also when going back).
if command -v fake-hwclock >/dev/null; then fake-hwclock save force; fi
# Pi 5 with a clock battery: set the real-time clock too.
if [ -e /dev/rtc0 ] && command -v hwclock >/dev/null; then hwclock --systohc || true; fi
