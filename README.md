# Campus Notice Board

A Raspberry Pi display for students, with a control panel for staff. It shows text notices, posters, PDFs (one slide per page), short videos, upcoming events, the academic calendar, a scrolling ticker and a full-screen emergency alert. Text can be in English and Urdu/Arabic.

It is built to survive power cuts: nothing is written in place, the database commits with full sync, half-finished uploads are removed on start, a damaged database is restored from the daily snapshot automatically, and the screen keeps showing the last content it has while the server is down.

- **Display:** `http://<pi-address>:8080/display` (the TV opens this full-screen)
- **Control panel:** `http://<pi-address>:8080/admin` (from any PC on the campus network)

The app uses only the Python 3 standard library (3.11+), SQLite and plain HTML/JS. There is no pip or npm step. `pdftoppm` (from poppler-utils) is needed for PDF uploads.

## Run it on a PC

```
python server.py                      # http://localhost:8080
PORT=8090 python server.py            # if 8080 is taken
python -m unittest discover -s tests  # self-check
```

On first visit to `/admin` you choose the admin password. Data lives in `./data/`, or in the folder set by `DATA_DIR`.

## Using the control panel

| Section | What it does |
|---|---|
| Notices & media | Rotating main area. You can add a text notice (with an optional image), a poster, a PDF or a video. Use ↑/↓ to set the order. "Urgent" items go first and are marked red. |
| Events | Shown in "Upcoming events" until their date passes. |
| Academic calendar | Exams, holidays and registration windows. Single dates or date ranges. |
| Ticker | Short one-line messages that scroll along the bottom. |
| Emergency alert | Turns the whole screen red with your message until you clear it. |
| Settings | Name, subtitle, logo, seconds per slide, accent colour, night sleep hours, password, backup download and restore, free storage, and when each screen last checked in. |

Any item can have a **Show from / Show until** time, so content appears and expires on its own. The display checks for changes every 30 seconds.

**Night sleep:** set *Screen off at* and *Screen on at* in Settings (for example 22:00 and 07:00). In those hours the display goes black and, on a Pi, the HDMI signal is switched off so most TVs go to standby. The screen stays on during an emergency alert, and also while the Pi's clock looks wrong.

Content guidelines:
- **Video:** MP4 encoded as H.264, 1080p or lower, up to 200 MB. Videos play muted and then move to the next slide. Video is not converted on the Pi, so export it in this format from your phone or editor.
- **PDF:** up to 20 MB. The first 10 pages become slides.
- **Images:** JPG, PNG, WEBP or GIF, up to 20 MB. Landscape 16:9 fits best.

## Raspberry Pi setup

Assumes Raspberry Pi OS (64-bit, with desktop), a Pi 4 or Pi 5, and a 1080p TV. Use the current release (Trixie); Bookworm also works. Flash it with Raspberry Pi Imager and turn on SSH in Imager's settings.

1. From this PC, copy the app over: `bash deploy/push.sh <user>@<pi-address>`
2. On the Pi, run once: `bash /data/notice-board/app/deploy/setup-pi.sh`, then `sudo reboot`.
3. Check the time zone with `timedatectl` (set it with `sudo timedatectl set-timezone Asia/Karachi` or your zone). Sleep hours, the clock and expiry times all use it.

`setup-pi.sh` does the following:
- Installs `poppler-utils`, `fake-hwclock`, `wlr-randr` and `unzip`.
- Runs the server as a systemd service with `Restart=always`. The service also has a watchdog: the server checks every 20 seconds that it still answers HTTP and reads the database, and tells systemd so. If it hangs without exiting, systemd restarts it within 60 seconds.
- Logs in to the desktop automatically and starts `deploy/kiosk.sh`.
- Turns off screen blanking.
- Turns on the hardware watchdog, so a frozen Pi reboots.
- Makes sure `fsck.repair=yes` is set.

`kiosk.sh` waits until the server answers before opening Chromium. It also clears Chromium's "Restore pages?" crash bubble left by a power cut, restarts the browser if it ever exits, and switches the HDMI output off and on for the night sleep hours.

**More screens.** Any device on the network can open `http://<main-pi>:8080/display`. For another Pi as a dedicated screen, push the app to it and run setup with the main board's address. It then runs only the browser, not a second server:

```
bash /data/notice-board/app/deploy/setup-pi.sh --screen-only http://<main-pi-address>:8080
```

Give the main Pi a fixed address (a DHCP reservation in the router), or the extra screens lose it. If the main board is off when an extra screen starts, that screen waits for it before opening the browser.

**Portrait TV.** Add `--rotate 90` (or `270`, depending on which way the TV is turned) to the setup command. The display switches to a tall layout by itself, with events and calendar below the main area. Both options are saved in `/data/notice-board/screen.conf`.

To update the app later, run `bash deploy/push.sh <user>@<pi-address>` again. The upload goes into a new folder that then replaces the old one, so a power cut during the copy cannot leave a half-updated app.

## Power-cut hardening

Already in the app:
- SQLite runs in WAL mode with `synchronous=FULL`.
- Uploads go to `tmp/`, are fsync'd, and are then renamed into `media/`.
- At startup, leftover tmp files and media files that no item uses are deleted, and the database is checked.
- The display keeps the last good content in memory and in `localStorage`. While the server is unreachable it shows a small grey dot.
- The display reloads itself nightly at 03:00, and only when the server is answering.
- About once a day the database is copied to `backups/` (the newest 7 copies are kept). If the database is damaged or missing at start, it is set aside as `app.db.damaged-<time>` and the newest good copy is restored. The control panel then shows a notice saying which backup was used. Uploaded files are kept, even ones no item uses any more, until someone clicks "OK, I've checked" on that notice. A restored backup also brings back the admin password from that time.
- If the Pi's clock is clearly wrong (no network after an outage), the display shows all content instead of hiding it, and hides the clock.

Recommended on the Pi, in order of value:
1. **A small DC mini-UPS** (the kind sold for Wi-Fi routers) between the adapter and the Pi. This is the cheapest and biggest reliability gain.
2. **A good SD card** (A1/A2 rated, a known brand), or boot from a USB SSD.
3. **A read-only root filesystem with a separate writable `/data` partition.** Create a second ext4 partition for `/data` (e.g. shrink the root partition from another machine, or use a USB drive) and add it to `/etc/fstab`. Then enable the overlay with `sudo raspi-config` → Performance → Overlay File System. The system itself can then never be corrupted by a power cut. Only `/data` (app, database, media) is written, and it is protected by the measures above. **Do not enable the overlay while `/data` is still on the root partition, or every upload is lost on reboot.**
4. **Clock:** a Pi 5 has a real-time clock; fit the RTC battery. On other models `fake-hwclock` and NTP keep the time roughly right. With the read-only overlay on, `fake-hwclock`'s saved time must be stored on `/data`, or every boot restores the same old date. The display also treats the clock as wrong if it is earlier than the newest content's creation time.

## Backup and restore

The daily copies in `backups/` protect against a damaged database, not against a dead SD card. For that, use **Settings → Download backup** after big changes and keep the zip on another computer. It holds the database (`app.db`) and every uploaded file (`media/`).

To restore, use **Settings → Restore from backup…** and choose the zip. It replaces all content. The admin password becomes the one in use when the backup was made. The zip is checked first (only a notice board database and media files are accepted, and each file must be what its name says), so a wrong or damaged file changes nothing.

If the control panel can't be reached, restore by hand on the Pi:

```
sudo systemctl stop notice-board
cd /data/notice-board/data
rm -f app.db app.db-wal app.db-shm
unzip -o ~/notice-board-backup-YYYY-MM-DD.zip
sudo systemctl start notice-board
```

If the database is damaged and no good daily copy exists, the board starts empty and the control panel asks for a new admin password on the next visit. Set it straight away, because until then anyone on the network could set it.

## Files

```
server.py   HTTP server, API, uploads, auth
db.py       SQLite schema and queries, startup cleanup
config.py   paths, port, limits (env: DATA_DIR, PORT, HOST, PDFTOPPM)
static/display/   TV page
static/admin/     control panel
static/fonts/     Inter + Noto Nastaliq Urdu (SIL OFL, bundled for offline use)
deploy/     systemd unit, kiosk launcher, Pi setup, push script
tests/      self-check (python -m unittest discover -s tests)
```

## Security notes

- The control panel is meant for the campus network only. Do not port-forward it to the internet.
- The admin password is stored as a scrypt hash. Sessions use HttpOnly SameSite=Strict cookies and last 7 days. Each failed login waits 1 second.
- Uploads are checked by extension and file signature and get random server-made names. A size cap and a free-space check (500 MB must remain) stop the SD card from filling.
