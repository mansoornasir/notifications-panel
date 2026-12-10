# Raspberry Pi: setup and running

Everything about the Pi itself: setup options, more screens, changes from home, the panel's Board control buttons, updates, networks, power cuts and security. The short version is in the [README](../README.md).

## Raspberry Pi setup

Assumes Raspberry Pi OS (64-bit, with desktop), a Pi 4 or Pi 5, and a 1080p TV. Use the current release (Trixie); Bookworm also works. Flash it with Raspberry Pi Imager and turn on SSH in Imager's settings.

1. From this PC, copy the app over: `bash deploy/push.sh <user>@<pi-address>`
2. With a USB SSD for the data (recommended, see [Power-cut hardening](#power-cut-hardening), step 3): on the Pi, run `bash /data/notice-board/app/deploy/setup-ssd.sh /dev/sda` first.
3. On the Pi, run once: `bash /data/notice-board/app/deploy/setup-pi.sh`, then `sudo reboot`. Note the setup code it prints at the end: the control panel asks for it when you create the first admin account. (If you add the SSD later, run `setup-pi.sh` again afterwards with the same options; `setup-ssd.sh` prints the command.)
   On a Pi 4, plug the TV into the HDMI port next to the power socket (HDMI 0).
4. Check the time zone with `timedatectl` (set it with `sudo timedatectl set-timezone Asia/Karachi` or your zone). Sleep hours, the clock and expiry times all use it.
5. After the reboot, run `bash /data/notice-board/app/deploy/check-pi.sh` (add `--hdmi-test` and watch the TV). It changes nothing and lists each check as OK, WARN or FAIL:
   - OS, Pi OS updates, packages and power supply;
   - the `/data` partition, read-only root, `fsck.repair`, watchdog and the system log;
   - time zone, network time, hardware clock and fake-hwclock;
   - service, HTTPS, `--admin-allow`, the clock button and PDF support;
   - the USB backup stick (writable, FAT32 size limit);
   - kiosk start-up, auto-login, screen blanking, screen mode and rotation;
   - which videos Chromium plays, and whether 1080p is smooth;
   - DHCP or fixed address, Wi-Fi power saving and port 111.

   The exit code is the number of FAILs.

`setup-pi.sh` does the following:
- Installs `chromium`, `fake-hwclock`, `curl`, `unzip`, `wlr-randr`, `openssl`, `v4l-utils` (`cec-ctl`, for TV standby) and `iputils-arping` (network watchdog) if they are missing; on the main board also `poppler-utils` (PDF uploads, date sheets), `python3-cryptography` (student cards, phone notifications) and `rclone` (Google Drive backup). Without internet it warns and carries on.
- Saves its options in `/data/notice-board/setup-args`, so `recover.sh` can set up a new card the same way.
- Runs the server as a systemd service with `Restart=always`. The service also has a watchdog: the server checks every 20 seconds that it still answers HTTP and reads the database, and tells systemd so. If it hangs without exiting, systemd restarts it within 60 seconds.
- Logs in to the desktop automatically and starts `deploy/kiosk.sh`.
- Turns off screen blanking.
- Turns on the hardware watchdog, so a frozen Pi reboots.
- Keeps the system log across restarts (at most 64 MB on the SD card), so after a power cut or a freeze `journalctl -b -1` shows what happened before it.
- Turns on the network watchdog, which reconnects the network, and if needed restarts the Pi, when the router stops answering ([Network watchdog](#network-watchdog)).
- Turns Wi-Fi power saving off, for every Wi-Fi network ([Networks and eduroam](#networks-and-eduroam)).
- Closes port 111: `rpcbind` comes with Pi OS and answers every device on the network ([Security notes](#security-notes)).
- Installs `/usr/local/sbin/notice-board-set-clock` (owned by root) and a sudo rule that lets the board run only that, for the control panel's clock button.
- Makes sure `fsck.repair=yes` is set.
- When `/data` is its own drive (`setup-ssd.sh`), keeps `fake-hwclock`'s saved time in `/data/fake-hwclock.data` and loads it after `/data` is mounted.

`kiosk.sh` waits until the server answers before opening Chromium. It also clears Chromium's "Restore pages?" crash bubble left by a power cut, restarts the browser if it ever exits, and switches the HDMI output off and on for the night sleep hours.

**More screens.** Any device on the network can open `http://<main-pi>:8080/display`. For another Pi as a dedicated screen, push the app to it and run setup with the main board's address. It then runs only the browser, not a second server:

```
bash /data/notice-board/app/deploy/setup-pi.sh --screen-only http://<main-pi-address>:8080
```

Give the main Pi a fixed address (a DHCP reservation in the router), or the extra screens lose it. If the main board is off when an extra screen starts, that screen waits for it before opening the browser.

**Portrait TV.** Add `--rotate 90` (or `270`, depending on which way the TV is turned) to the setup command. The display switches to a tall layout by itself, with events and calendar below the main area.

**Screen name.** Add `--screen-name library` (a name from *Settings → Screens*) so that Pi shows only items meant for it plus those for all screens. All three options are saved in `/data/notice-board/screen.conf`; edit that file and reboot to change them later.

**Locking down the control panel** (main board only; both are recommended, because students share the network):

```
bash /data/notice-board/app/deploy/setup-pi.sh --admin-allow 10.0.5.0/24 --https
```

- `--admin-allow` takes the staff computers' addresses or networks, separated by commas (ask IT which range the staff PCs use). The control panel and its API then refuse every other address; the display keeps working for everyone. The Pi itself is always allowed. A mistyped value doesn't stop the board: the panel then works only on the Pi itself until it is fixed.
- `--https` makes a self-signed certificate and serves the control panel encrypted at `https://<pi-address>:8443/admin`, so passwords and logins can't be read off the Wi-Fi. Each browser shows a certificate warning the first time; accept it once. Plain `http://…:8080/admin` then redirects there, and port 8080 serves only the display.

Both settings are saved in `/data/notice-board/server.conf`. Running `setup-pi.sh` again without them turns them off.

To update the app later, run `bash deploy/push.sh <user>@<pi-address>` again. The upload goes into a new folder that then replaces the old one, so a power cut during the copy cannot leave a half-updated app. If the power goes in the split second between the two renames, the service puts the previous version (`app.old`) back before it starts (`ExecStartPre` in `deploy/notice-board.service`). On a board set up before 2026-12-10, install that unit once: `sed "s/__USER__/$USER/" /data/notice-board/app/deploy/notice-board.service | sudo tee /etc/systemd/system/notice-board.service.new >/dev/null && sudo mv /etc/systemd/system/notice-board.service.new /etc/systemd/system/notice-board.service && sudo systemctl daemon-reload`. After the restart it waits up to 30 seconds for the board to answer. If it doesn't, the previous version is put back and restarted, the failed one is kept in `/data/notice-board/app.failed`, the last log lines are shown, and the script ends with an error. `push.sh` needs a computer on the same network as the Pi. To update from anywhere, see [Updates from GitHub](#updates-from-github) below.

### Demo content

To show the board or train staff, add one or more items of every kind (text notices, a notice card of each type, posters with and without key facts, a gallery, a countdown, events, calendar entries, ticker lines, lost & found, counselling hours, class changes, help contacts (a made-up committee plus Rescue 1122 and Police 15), a blood request, two achievements, a paused notice and an exam date sheet). Dates count from the day you run it. On the Pi:

```
cd /data/notice-board/app && DATA_DIR=/data/notice-board/data python3 deploy/demo-data.py
sudo systemctl restart notice-board
```

Everything it adds is marked as made by "demo" and can be taken away again, with its pictures, without touching staff content: run the same command with `--remove`, then restart. It does not add an emergency alert, a PDF or a video, and changes no settings.

### Changes from home

The control panel is only on the campus network. For a quick change from home, use Raspberry Pi Connect (connect.raspberrypi.com), signed in on the Pi:

1. Open **Remote shell** for the Pi and run `admin-window`. When it says "You can close this shell now", you can close the shell: the panel runs as its own user service (`nb-admin-window`) and stays open.
2. Open **Screen sharing** for the same Pi. The control panel is in a window on top of the board: log in and make the change.
3. Close the panel window. The board is underneath, unchanged. Without screen sharing, `systemctl --user stop nb-admin-window` in a Remote shell closes it too.

The window starts with a fresh browser profile that is deleted afterwards, so you log in each time and nothing is remembered. Anyone in front of the screen sees the panel while it is open; at night the TV is not woken. Keep sessions short: screen sharing makes the Pi run hot. Chromium shows a bar about an "unsupported command-line flag": that flag trusts only the board's own HTTPS certificate. Close the bar. `setup-pi.sh` installs the `admin-window` command (`deploy/admin-window.sh`).

### Board control

*Administration → Board control* in the control panel (admins only) has buttons that act on the board itself. Each press is in *Activity*.

- **Restart the screen:** closes the screen's browser; `kiosk.sh` opens it again in about 5 seconds. Try this first when the screen looks stuck or slow.
- **Test the screen's sleep:** the screen is told "off" for 3 minutes, exactly as at night (HDMI signal off, TV to standby through HDMI-CEC), then "on" again. `kiosk.sh` asks once a minute, so the screen goes off within a minute and comes back 3 to 4 minutes after the press. The page says when the screen was told. Screens on other Pis that follow this board switch off too. Not during an emergency alert, the sleep hours, or while the board's clock looks wrong.
- **Run the board check:** runs `deploy/check-pi.sh` and shows its report on the page (in memory only), with OK lines in green, WARN in amber and FAIL in red, and the counts on top. Its last line, for example "0 FAIL, 2 WARN", goes into *Activity*.
- **Check for updates now:** starts the GitHub update check at once instead of within 5 minutes (only when updates from GitHub are on).
- **Update Pi OS:** installs every Pi OS update (`apt-get full-upgrade`: Chromium, the system, kernel, firmware), then starts the GitHub update check. See [Pi OS updates](#pi-os-updates). Refused while the read-only root is on, with less than 1 GB free on the SD card, and while an update runs; *Reboot the board* waits for it too.
- **Restart the app:** the server stops, and systemd starts it again within seconds.
- **Reboot the board:** restarts the Pi; it is back in about a minute. At most 3 reboots an hour, counted in *Activity*, so a stolen login can't keep the board rebooting.

The buttons work only on the board itself (the `notice-board` service on a Pi), not on a PC. Nothing typed in the panel reaches a command: each button runs one fixed command (`boardctl.py`). There is no Shutdown button: a shut-down Pi stays off until someone presses its button or unplugs it, and the board is built to be unplugged. There is no "run a script" button either: it would give every admin login the whole Pi. For anything else, use Pi Connect's Remote shell.

Reboot, the update check and the Pi OS update need sudo rules for exactly `systemctl reboot`, `systemctl --no-block start notice-board-update.service` and `systemctl --no-block start notice-board-os-update.service` (and the office PC backup one for `notice-board-wifi-export`, see [Office PC](backups.md#backup-and-restore)). The Pi OS update also needs its service (`deploy/notice-board-os-update.service`) and a root-owned copy of `deploy/os-update.sh` in `/usr/local/sbin`: a root service must not run a file that updates can change. `setup-pi.sh` installs all of it. On a board set up before the button was added (2026-12-09), run this in a Remote shell after the update that brought the button (it asks for the password):

```
APP=/data/notice-board/app &&
sudo install -m 755 -o root -g root $APP/deploy/os-update.sh /usr/local/sbin/notice-board-os-update &&
sudo install -m 644 $APP/deploy/notice-board-os-update.service /etc/systemd/system/ &&
sudo install -m 755 -o root -g root $APP/deploy/wifi-export.sh /usr/local/sbin/notice-board-wifi-export &&
sudo systemctl daemon-reload &&
echo "$(id -un) ALL=(root) NOPASSWD: /usr/local/sbin/notice-board-set-clock, /usr/bin/systemctl restart notice-board, /usr/bin/systemctl reboot, /usr/bin/systemctl --no-block start notice-board-update.service, /usr/bin/systemctl --no-block start notice-board-os-update.service, /usr/local/sbin/notice-board-wifi-export" | sudo tee /etc/sudoers.d/notice-board.new >/dev/null &&
sudo chmod 440 /etc/sudoers.d/notice-board.new && sudo visudo -cf /etc/sudoers.d/notice-board.new && sudo mv /etc/sudoers.d/notice-board.new /etc/sudoers.d/notice-board
```

Until then those buttons say "Not set up on this board", and `check-pi.sh` warns. Updates do not refresh `/usr/local/sbin/notice-board-os-update`: when `deploy/os-update.sh` changes, run the first two `sudo install` lines again. `check-pi.sh` warns when one of the root-owned copies (clock, Pi OS update, Wi-Fi export) is older than its `deploy/` script, and prints the command. *Reboot* is refused while Pi OS updates and while the board checks GitHub for a new version (it may be swapping the app folder).

### Updates from GitHub

The board can update itself from the GitHub repository, so a new version can come from any computer on any network. Every 5 minutes the Pi checks the repository's `live` branch. When `live` has moved, the Pi installs that version the same way `push.sh` does: a folder swap, a restart, and the previous version put back if the new one does not answer within 30 seconds. A version that does not start is not tried again. The control panel's Activity log shows each new version ("installed a new version") and each failed one ("new version failed").

Work goes to `master` as usual. To put it on the board, move `live` to it:

```
git push origin master:live
```

The Pi only connects out, to `ssh.github.com` on port 443, so it needs no address of its own. Networks that block SSH usually allow that port; on eduroam this is not tested yet. Without internet nothing changes: the board keeps running the version it has. It reads the repository with a read-only **deploy key** that only it holds (`/data/notice-board/update-key`). Anyone who can push to `live` changes the board: keep two-factor sign-in on for every GitHub account with write access.

Two GitHub rulesets (repository **Settings** > **Rules** > **Rulesets**) guard the branches. Only the repository owner can update `live`. Changes to `master` need a pull request approved by the owner, who is the code owner of every file (`.github/CODEOWNERS`). A new commit after an approval cancels it, and someone other than the last person to push must approve. The tests must also pass: GitHub Actions runs them and ShellCheck on the deploy scripts for every pull request (the check `tests`, `.github/workflows/tests.yml`). Every night it also runs the power-cut test (`tests/powercut.py`, `.github/workflows/powercut.yml`); when it fails, GitHub emails the account that last changed its `cron` line. The workflows use each GitHub Action at a fixed commit, not a tag its owner could move; Dependabot opens a pull request when one needs an update. CodeQL (GitHub's code scanning, default setup) checks the Python, JavaScript and workflows on every pull request and weekly; its alerts are under the repository's **Security** tab. Secret scanning and push protection are on, so GitHub refuses a push that contains a known kind of key or token. Nobody can force-push or delete either branch. The owner (the repository's admin role) may bypass both rules, so the owner can still push directly. Collaborators work on their own branch or fork and open a pull request to `master`, whose description starts from a checklist of the project's rules (`.github/pull_request_template.md`); the owner reviews and merges it, then moves `live`. The guide for collaborators is `docs/collaborators/Collaborator Guide.pdf` (made from `collaborator-guide.html` in the same folder). Problems and ideas are GitHub issues, opened from two forms (`.github/ISSUE_TEMPLATE/`: *Board problem*, *Feature idea*) that warn against personal data; the work is tracked on the society's project board (`wds-icp`'s project "Digital notice board", linked to the repository).

To turn it on, run this on the Pi as `rpi5`, in Pi Connect's Remote shell or over SSH:

1. `bash /data/notice-board/app/deploy/setup-updates.sh OWNER/REPO` (the repository's name on GitHub). The first run makes the key and shows it. `live` must already contain these scripts: the first check installs it, replacing whatever `push.sh` copied.
2. In GitHub, open the repository > **Settings** > **Deploy keys** > **Add deploy key**. Paste the key and leave **Allow write access** off.
3. Run the same command again. It checks that the Pi can read the repository and that `live` exists, installs `live` if it is not running yet, then asks for the `sudo` password to install the timer (`notice-board-update.timer`).

The control panel warns admins when the newest version did not start, and when the board has not reached GitHub for a day (no internet, or a network that blocks port 443). `check-pi.sh` shows whether updates are on and whether the last check worked. The log is in `journalctl -u notice-board-update`. A version copied with `push.sh` stays on the board until `live` moves again. `setup-updates.sh --off` turns updates off. A board rebuilt from the office PC's copy gets its update key back and turns updates on by itself. After rebuilding from a plain zip, run `setup-updates.sh` again and add the new key in GitHub.

### Pi OS updates

The board never updates Pi OS by itself. A power cut in the middle of an update can leave the system half-installed, with nobody there to notice. So Chromium and the system get security fixes only when someone installs them. `check-pi.sh` warns when the last update is more than 45 days old.

**From the control panel** (once a month): *Board control → Update Pi OS*. Press it when the power is steady, not just before load-shedding. It runs as its own service (`notice-board-os-update`), so closing the panel does not stop it; the page shows its progress and log, with errors in red, and keeps the last run's log and result, also after a reboot (read from the journal). A run cut short, by a power cut for example, shows as stopped with an error. The first run on the installed board took under 2 minutes for 24 packages. It answers yes for you (the steps below let you read the list first) and keeps the board's changed settings files. It starts with `dpkg --configure -a`, which finishes an update that a power cut stopped. While it runs, the network watchdog is paused, so a Wi-Fi drop can't restart the Pi in the middle. When it says done, press *Reboot the board*, then *Run the board check*.

**From a Remote shell or SSH** (the same, by hand):

1. Run `check-pi.sh`. If the read-only root is on, turn it off first ([Power-cut hardening](#power-cut-hardening), step 3): with it on, the update is lost at the next reboot. Turn it on again afterwards.
2. Run (it asks for the `sudo` password):

   ```
   sudo apt update
   sudo apt full-upgrade
   ```

   Read the list before you answer `Y`. It needs internet and takes 5 to 20 minutes. **Keep the Remote shell open until the prompt comes back:** closing it stops the update halfway.
3. `sudo reboot`. Then run `check-pi.sh` again and look at the screen.

If the update was stopped halfway (power cut, closed shell), run `sudo dpkg --configure -a`, then step 2 again.

### Health alerts

The board can tell you by email when something is wrong, without anyone looking at the panel. Every 5 minutes it sends a short report to [Healthchecks.io](https://healthchecks.io), a free monitoring service: "OK", or the list of problems. The service emails when a report lists problems, when the board is fine again, and when the reports stop: the Pi is off, has no power or no internet, or the server has stopped. The Pi only connects out (HTTPS), so this works on eduroam and needs no address of its own.

A report lists:

- every warning the control panel shows admins at its top: a screen that stopped checking in (the TV's browser closed, or a screen's Pi is off), no live notice in a rotation, storage almost full, a failed USB or Google Drive backup, a Drive copy that could not be restored, no copy off the board, the laptop or office PC backup not taking copies, a new version from GitHub that did not start, no contact with GitHub for a day;
- a wrong clock;
- a power supply that is too weak right now, and a Pi that is too hot.

Reports carry only this text: no content, no names, no student data. The control panel's "Stop showing within 2 days" reminders are not sent.

To turn it on:

1. Sign in to Healthchecks.io and open **Add Check**. Name it (for example "notice board"). Under **Schedule** choose **Simple**: **Period** 5 minutes, **Grace Time** 1 hour, so a short power cut sends no email. Save.
2. Under **Integrations**, check that email to the right address is on. Telegram, Slack and phone apps are there too.
3. Copy the check's **Ping URL** (`https://hc-ping.com/...`). Anyone who has it can send reports in the board's name: keep it private.
4. On the Pi, in Pi Connect's Remote shell or over SSH, run `nano /data/notice-board/health-url`, paste the address, then Ctrl+O, Enter, Ctrl+X. Then `chmod 600 /data/notice-board/health-url`, so only `rpi5` can read it.

No restart is needed: the first report arrives within 5 minutes, and the check turns green. Each report and its text are in the check's log on Healthchecks.io. To test the email, use the **Test** button next to the email integration. To turn alerts off, delete the file. The office PC's copy carries the address, so a board rebuilt from it keeps reporting. After rebuilding from a plain zip, put the file back. A report that could not be sent is in `journalctl -u notice-board` ("Health report not sent").

### Slack messages

The board can post to Slack:

- **Deploys:** each time it installs a version from GitHub ([Updates from GitHub](#updates-from-github)): "Notice board installed a new version: `abc1234` and the commit's title", or "new version failed" when the version did not start and the previous one runs again. A push to `live` only says a deploy has started; this message says how it ended. It carries only the commit's short id and title, which are public in the repository anyway. A version copied with `push.sh` sends nothing.
- **Emergencies:** within a minute of the full-screen emergency alert going on or off, and of an emergency event appearing on or leaving the screen (also when its end time passes). Only that it happened: never the alert's text, the notice or who did it.
- **Weekly report:** every Monday from 09:00 (or as soon as the board is on, if it was off then): how many notices, posters, galleries and countdowns are on screen, versions installed that week, when the Pi last started (the last power cut or restart), free space, the newest Google Drive and USB copies, and the problems a [health alert](#health-alerts) would list now. Since the last report: the Pi's highest temperature and when, and any heat or power trouble (under-voltage, speed capped, slowed down, near the heat limit), checked every minute and kept over restarts in `pi-week.json` in the data folder. And how many Pi OS updates are waiting, with the date of the package list and of the last change to the installed packages. The count needs a fresh package list: `setup-pi.sh` has the Pi download it daily (`/etc/apt/apt.conf.d/20notice-board-lists`; nothing is installed, updates stay with *Update Pi OS*). On a board set up before 2026-12-11, add it once: `printf 'APT::Periodic::Update-Package-Lists "1";\n' | sudo tee /etc/apt/apt.conf.d/20notice-board-lists`.

To turn it on:

1. Open [api.slack.com/apps](https://api.slack.com/apps), signed in to the society's Slack, and choose **Create New App** > **From scratch**. Name it (for example "Notice board") and pick the workspace.
2. Open **Incoming Webhooks**, turn it on, then **Add New Webhook**. Choose the channel (for example `#deploys`) and allow it.
3. Copy the **Webhook URL** (`https://hooks.slack.com/services/...`). Anyone who has it can post to that channel: keep it private.
4. On the Pi, in Pi Connect's Remote shell or over SSH, run `nano /data/notice-board/slack-url`, paste the address, then Ctrl+O, Enter, Ctrl+X. Then `chmod 600 /data/notice-board/slack-url`, so only `rpi5` can read it.
5. Optional: to get the emergency messages and the weekly report in another channel (for example `#health-checks`), add a second webhook for that channel in the same app, and save its address the same way in `/data/notice-board/slack-board-url`. Without that file they go to the `slack-url` channel.

The board only accepts addresses that start with `https://hooks.slack.com/`. No restart is needed. Deploy messages start with the next version installed from GitHub; the others within a minute. To turn messages off, delete the files. The office PC's copy carries the addresses, like the health alert address. A message that could not be sent is in `journalctl -u notice-board-update` (deploys) or `journalctl -u notice-board` (the rest), as "Slack message not sent"; an update is never stopped by it. Nothing is sent while the Pi's clock looks wrong; an emergency change that could not be sent is tried again every minute.

## Networks and eduroam

The board joins whichever known network is in range; NetworkManager keeps one profile per network. A new Wi-Fi network that uses a plain password can be added in Raspberry Pi Imager (when flashing) or with `sudo nmcli device wifi connect <name> password '<password>'`.

**eduroam (campus).** eduroam uses a personal login (WPA2-Enterprise), which Imager cannot set. The board already has a profile named `eduroam`:

| Setting | Value |
|---|---|
| Network name (SSID) | `eduroam` |
| Security | WPA/WPA2 Enterprise (`wpa-eap`) |
| EAP method | PEAP |
| Inner authentication (phase 2) | MSCHAPv2 |
| CA certificate | none: "Do not validate" |
| Identity | the eduroam login, e.g. `name@ad.icp.edu.pk` |
| Connect automatically | yes, priority 10 (other networks are 0, so eduroam wins when both are in range) |
| Address | DHCP |

The password is not in the profile until someone types it on the Pi. In Pi Connect's Remote shell, or over SSH:

```
 sudo nmcli connection modify eduroam 802-1x.password 'THE-PASSWORD'
```

The space before `sudo` keeps the line out of the shell history (Pi OS sets `HISTCONTROL=ignoreboth`). NetworkManager stores the password in `/etc/NetworkManager/system-connections/eduroam.nmconnection`, readable only by root. To check: `nmcli -f GENERAL.STATE con show eduroam` once on campus, or `nmcli device wifi list` to see whether eduroam is in range.

A board rebuilt from the office PC's copy gets the profile back by itself ([If the SD card dies](backups.md#if-the-sd-card-dies)). To make the profile by hand on a new SD card (it is not in the plain backup zips, because it holds a password). This command matches the profile's settings above but has not been run as written:

```
sudo nmcli connection add type wifi con-name eduroam ifname wlan0 ssid eduroam \
  wifi-sec.key-mgmt wpa-eap 802-1x.eap peap 802-1x.phase2-auth mschapv2 \
  802-1x.identity 'name@ad.icp.edu.pk' 802-1x.system-ca-certs no \
  connection.autoconnect yes connection.autoconnect-priority 10
```

Then add the password as above. With the read-only root on, turn it off first, or the profile is gone after the next reboot.

Keep in mind:
- **"Do not validate" trusts any access point named eduroam.** A fake one could capture the login. Use a login made for the board (ask IT), not a staff member's personal one, and ask IT for the RADIUS server's CA certificate and domain so validation can be turned on (`802-1x.ca-cert`, `802-1x.domain-suffix-match`).
- **On campus the board gets a new address.** Find it in Pi Connect's Remote shell with `hostname -I`. Ask IT for a DHCP reservation, or extra screens and staff bookmarks lose it.
- **eduroam often blocks devices from reaching each other** (client isolation). Staff PCs may then not reach `http://<pi-address>:8080/admin`. Pi Connect still works because it goes out through the internet. Ask IT for a wired port or a staff network for the board if the panel must be reachable on campus.
- A wired cable (Ethernet) is used before Wi-Fi when plugged in.
- **Wi-Fi power saving is off** for every Wi-Fi network (`/etc/NetworkManager/conf.d/90-notice-board-wifi.conf`, from `setup-pi.sh`). With it on, the Pi's Wi-Fi can drop off the network or answer late. On a board set up before 2026-12-09, run once (it asks for the `sudo` password), then restart the Pi:

  ```
  sudo mkdir -p /etc/NetworkManager/conf.d
  printf '[connection]\nwifi.powersave = 2\n' | sudo tee /etc/NetworkManager/conf.d/90-notice-board-wifi.conf
  sudo reboot
  ```

### Network watchdog

On 2026-12-08 the Pi left the Wi-Fi and came back only after a power cycle. The network watchdog (`deploy/net-watchdog.sh`, run every minute by `notice-board-net.timer`) checks that the router answers (ping, or ARP on networks that block ping):

- **5 minutes without the router:** it restarts NetworkManager. The Activity log shows *restarted the network* (user `board`).
- **15 minutes:** it restarts the Pi. The Activity log shows *restarted the Pi*.
- **Only when the router answered earlier since the Pi started.** A power cut that also took the router down, or a board with no network at all, makes it restart the Pi at most once, not again and again.
- Before each step it writes the network state and the last kernel messages to the system log: `journalctl -u notice-board-net` (with the log kept across restarts, `journalctl -b -1 -u notice-board-net` after a restart).

It runs as root from a root-owned copy, `/usr/local/sbin/notice-board-net-watchdog`, so updates from GitHub or `push.sh` never change it. `setup-pi.sh` installs it; `check-pi.sh` warns when it is off or older than the app's copy. To install or refresh it on a board set up before 2026-12-09, run in Pi Connect's Remote shell (it asks for the `sudo` password):

```
sudo install -m 755 -o root -g root /data/notice-board/app/deploy/net-watchdog.sh /usr/local/sbin/notice-board-net-watchdog
sudo install -m 644 /data/notice-board/app/deploy/notice-board-net.service /data/notice-board/app/deploy/notice-board-net.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now notice-board-net.timer
```

## Power-cut hardening

Already in the app:
- SQLite runs in WAL mode with `synchronous=FULL`.
- Uploads go to `tmp/`, are fsync'd, and are then renamed into `media/`.
- At startup, leftover tmp files and media files that no item uses are deleted, and the database is checked.
- The display keeps the last good content in memory and in `localStorage`. While the server is unreachable it shows a small grey dot.
- The display reloads itself nightly at 03:00, and only when the server is answering.
- Once an hour the server deletes expired logins, and about once a day the database is copied to `backups/` (the newest 7 copies are kept). If the database is damaged or missing at start, it is set aside as `app.db.damaged-<time>` and the newest good copy is restored. The control panel then shows a notice saying which backup was used. Uploaded files are kept, even ones no item uses any more, until someone clicks "OK, I've checked" on that notice. A restored backup also brings back the user accounts and passwords from that time. An empty database file (a power cut can leave one) counts as damaged. While the database is damaged, no backup is made (USB, Google Drive, laptop, office PC), so a damaged copy never replaces the good ones; the backup warnings in the panel say so.
- If the Pi's clock is clearly wrong (no network after an outage), the display shows all content instead of hiding it, and hides the clock.
- A clock that is only somewhat wrong (fake-hwclock restores the time of the last save, which can be hours old) is caught by the control panel: when the board's time differs from the staff computer's by more than 5 minutes, admins get *Set the board's clock to this computer's time*. It also saves the time for the next boot. Extra screens use the main board's time, so fixing that one fixes them all.
- `tests/powercut.py` kills the server 200 times in the middle of saves, uploads, deletes and backups; nothing confirmed was lost, and no database damage or stray files were found. (Killing the process does not drop the OS's write cache as a real power cut does; the pulled-plug test on the Pi covers that.)
- **The pulled-plug test** runs the same work on the Pi while you pull its plug. From a computer on the Pi's network, run `python tests/powercut.py --pi rpi5@<pi-address> --key ~/.ssh/<key>` (10 rounds; add a number for more).
  - Each round it says *Pull the Pi's plug now*. Pull it, wait 5 seconds, put it back. The script waits for the Pi and checks it.
  - It works on a scratch board in `/data/notice-board/plugtest`, on the same drive as the real data. The scratch board sends no Slack or health messages and makes no backups. It is deleted after a clean run.
  - After each start it checks that every save the Pi confirmed is still there, that the database is undamaged and no files are missing or left over, that the real board answers ok and started with its database ok (not restored from a backup), and that the kernel logged no file system errors.
  - It ends with *OK: 10 rounds, N of them real power cuts*. A round where the Pi did not restart (only the network dropped) is checked but not counted as a power cut.
  - Before you start, make sure there is a recent backup off the board (Google Drive, laptop or office PC): the real database is on the same drive.

Recommended on the Pi, in order of value:
1. **A small DC mini-UPS** (the kind sold for Wi-Fi routers) between the adapter and the Pi. This is the cheapest and biggest reliability gain.
2. **A good SD card** (A1/A2 rated, a known brand), or boot from a USB SSD.
3. **`/data` on a USB SSD, then a read-only root filesystem.**
   - **Move `/data` to the SSD.** Plug the SSD into a blue USB 3 port, find its name with `lsblk -o NAME,SIZE,MODEL,TRAN` (e.g. `sda`), then run `bash /data/notice-board/app/deploy/setup-ssd.sh /dev/sda`.
     - It shows the disk and asks you to type its name, then erases it.
     - It refuses the disk the system runs from, and a disk that is in use other than under `/media`.
     - It makes one ext4 partition labelled `nb-data` and copies `/data` onto it.
     - It adds `/data` to `/etc/fstab` by that label; the previous fstab is kept as `/etc/fstab.before-ssd`.
     - The SD-card copy stays as `/data-before-ssd`. Delete it once the board looks right after a reboot.
     - If anything fails, `/data` and `/etc/fstab` stay as they were.
     - If the SSD is missing at boot, the Pi still starts (SSH works) but the server doesn't, rather than running on an empty folder.
   - **Then turn on the overlay:** `sudo raspi-config nonint enable_overlayfs` (or `sudo raspi-config` → Performance → Overlay File System). The system itself can then never be corrupted by a power cut. Only `/data` (app, database, media) is written, and it is protected by the measures above.
   - **Before rebooting, keep `/data` writable:** in `/boot/firmware/cmdline.txt` change `overlayroot=tmpfs` to `overlayroot=tmpfs:recurse=0`, for example `sudo sed -i 's/overlayroot=tmpfs /overlayroot=tmpfs:recurse=0 /' /boot/firmware/cmdline.txt`. Without `recurse=0` the overlay also covers `/data`, and every change is lost at the next reboot. After the reboot, `check-pi.sh` must show "/data is its own partition" and "Read-only root (overlay) is on".
   - **With the overlay on:** system updates, Wi-Fi and Pi Connect settings, and new `sudo` rules last only until the next reboot. To change them for good, turn the overlay off (`sudo raspi-config nonint disable_overlayfs`, reboot), make the change, then turn it on again as above. App deploys (`push.sh`) still work, because the app lives in `/data`.
   - **Do not enable the overlay while `/data` is still on the SD card, or every upload is lost on reboot.** `check-pi.sh` reports both.
   - **The SSD:**
     - A Pi 4 gives its USB ports 1.2 A in total. Most small SSDs are fine, but `check-pi.sh` warns about a weak power supply.
     - A known-brand USB SSD avoids the cheap USB-SATA adapters that misbehave on the Pi.
     - The UPS (step 1) also protects the SSD, which can lose its last writes in a power cut.
4. **Clock:**
   - **Pi 4 (no battery clock).** After a power cut, the time is either network time, if the campus network has a time server, or `fake-hwclock`'s last hourly save. The save can be up to an hour old plus however long the power was off.
   - **With `/data` on its own drive,** `setup-pi.sh` keeps that save on `/data` and loads it once `/data` is mounted. The read-only root would otherwise forget it, and every boot would restore the same old date.
   - **A clock that is still behind** shows in the control panel, where an admin fixes it with one button.
   - **A Pi 5** has a real-time clock: fit its battery.
   - The display also treats the clock as wrong if it is earlier than the newest content's creation time.

## Security notes

- The control panel is meant for the campus network only. Do not port-forward it to the internet.
- Passwords are stored as scrypt hashes. Sessions use HttpOnly SameSite=Strict cookies (also Secure over HTTPS) and last 7 days.
- After 5 failed logins from one address, that address must wait 15 minutes. After 20 for one user name from addresses that never logged in as that user, the name is locked for such addresses too; a computer that logged in as that user in the last 60 days can still log in, so students failing on purpose can't lock staff out. The count is kept in memory, so restarting the server clears it.
- The first admin account needs the setup code from the Pi (see [Run it on a PC](../README.md#run-it-on-a-pc)).
- The public display address sends only what is showing now: no scheduled or expired items, and no staff user names.
- *Restore* refuses a backup whose database contains triggers or views, has broken file lists, or has no account.
- Without `--https`, logins cross the network unencrypted, and anyone on the same Wi-Fi could capture them. Use `--https`, `--admin-allow`, or both (see [Raspberry Pi setup](#raspberry-pi-setup)).
- Student cards: CMS passwords are encrypted (AES-GCM) with a key kept in `data/cms.key`. No backup zip holds it, so a zip alone reveals no password. The nightly Google Drive backup uploads it, encrypted, beside the zips (since 2026-12-10), so a board rebuilt on a new SD card gets its students back once the key is put back; without the key they enrol again. A card or roll number is checked only when it comes from the board itself (127.0.0.1) or from a computer logged in to the panel as an admin (each such tap is logged), so another computer can't look up a student. It needs `python3-cryptography` (setup-pi.sh installs it).
- Phone notifications: the public port (8081) answers only `/push/`. A phone's sign-up is accepted only if its address belongs to a known push service (Google, Apple, Mozilla, Microsoft), so the Pi never posts to anywhere else, such as the campus network. The board stores no names or numbers, only each browser's push address and keys.
- Port 111 (`rpcbind`, for network drives) comes with Pi OS and answers every device on the network. The board does not use it, so `setup-pi.sh` turns it off. On a board set up before 2026-12-09, run once: `sudo systemctl mask --now rpcbind.socket rpcbind.service`. The ports left open are 22 (SSH), 8080 and 8443 (the board), and 5353 (the `rpi5.local` name).
- Uploads are checked by extension and file signature and get random server-made names. A size cap and a free-space check (500 MB must remain) stop the SD card from filling.
