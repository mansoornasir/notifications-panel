# Troubleshooting

Fixes for problems seen on the board. First run `bash /data/notice-board/app/deploy/check-pi.sh` on the Pi (or *Board control → Run the board check* in the panel): it lists what is wrong. Back to the [README](../README.md).

- **Pi Connect screen sharing types Urdu (or another language) letters.** Screen sharing takes its keyboard layout from `/etc/default/keyboard`, not from your computer. Set `XKBLAYOUT="us"` there, then restart it: `sudo sed -i 's/^XKBLAYOUT=.*/XKBLAYOUT="us"/' /etc/default/keyboard && systemctl --user restart rpi-connect-wayvnc`. Reconnect the screen share.
- **`admin-window` closes when the Remote shell closes.** Make sure the Pi has the current app (`push.sh`): the current `admin-window` runs as its own user service. "The control panel window may already be open" means it is: `systemctl --user stop nb-admin-window` closes it.
- **A script on the Pi fails with `set: -: invalid option` or `$'\r': command not found`.** It has Windows line endings. `.gitattributes` keeps `*.sh` as LF in git, but a Windows editor can still write CRLF into the working copy. Check with `git ls-files --eol` before `push.sh`, and fix with `rm <file> && git checkout -- <file>` (git then writes it with LF).
- **Changes are gone after a reboot.** The read-only root is on: only `/data` keeps changes. Run `check-pi.sh`; if it says `/data` is covered by the overlay, `recurse=0` is missing ([Power-cut hardening](pi-setup.md#power-cut-hardening), step 3).
- **The Pi restarted or lost the network, and you want to know why.** The Activity log shows *restarted the network* and *restarted the Pi* when the network watchdog acted. `journalctl -b -1 -n 200` shows the end of the run before the last restart. This needs the system log kept across restarts: `setup-pi.sh` does that. On a board set up before 2026-12-09, run once in Pi Connect's Remote shell (it asks for the `sudo` password):

  ```
  sudo mkdir -p /etc/systemd/journald.conf.d
  printf '[Journal]\nStorage=persistent\nSystemMaxUse=64M\nSyncIntervalSec=60\n' | sudo tee /etc/systemd/journald.conf.d/90-notice-board.conf
  sudo systemctl restart systemd-journald
  sudo journalctl --flush
  ```
- **The board shows nothing new and the panel is unreachable.** Over Pi Connect's Remote shell: `systemctl status notice-board`, `journalctl -u notice-board -n 50`, and `bash /data/notice-board/app/deploy/check-pi.sh`.
- **"Google Drive backup failed" in the panel.** The message after the colon says why: no internet, access removed in the Google account (run `setup-cloud-backup.sh` again to sign in), or Drive full. The board tries again every hour; after a failed upload it waits 6 hours, so a full Drive doesn't make it write the whole zip to the stick every hour. A failed USB copy (for example over 4 GB on a FAT32 stick) waits 6 hours the same way; a different stick is tried at once. The Drive zip and the office PC copy are never made at the same time (the second one waits), so the two can't fill the data stick together.
- **"The Google Drive copy … could not be restored" in the panel.** "It cannot be decrypted": the encryption password in `rclone.conf` no longer matches the copies (was `setup-cloud-backup.sh` run with a new password?). Any other fault: the copy was damaged on the way. Tomorrow's copy is new and is checked again; until then, older copies are in Drive. To look yourself, download a copy with rclone ([To open a copy](backups.md#google-drive-backup)) and restore it on a PC ([Run it on a PC](../README.md#run-it-on-a-pc)).
