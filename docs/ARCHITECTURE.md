# How the notice board works

This is the developer's map of the code. [README.md](../README.md) is the short operator's guide; the details are in [control-panel.md](control-panel.md), [pi-setup.md](pi-setup.md), [backups.md](backups.md), [troubleshooting.md](troubleshooting.md) and [this-installation.md](this-installation.md). [HISTORY.md](HISTORY.md) explains why things are the way they are.

## The whole system in one picture

```
 staff PC browser ──HTTPS 8443 (or HTTP 8080)──►┐
   /admin  (static/admin/*)                      │
                                                 ▼
                                    server.py  (one Python process, stdlib only)
 TV: Chromium kiosk on the Pi ──HTTP 8080──►     ├─ db.py ──► DATA_DIR/app.db  (SQLite, WAL, synchronous=FULL)
   /display (static/display/*)                   ├─ DATA_DIR/media/   uploaded files, random names
   long-poll /api/changes                        ├─ cms.py      student cards ──► cms.icp.edu.pk (Odoo portal)
   poll /api/display every 30 s                  ├─ push.py     phone notifications ──► Google/Apple/Mozilla/MS push
                                                 ├─ daily.py    Quran/hadees (daily-texts.json), LeetCode challenge
 students' phones ──public https──► tunnel ──►   ├─ weather.py  Open-Meteo weather + AQI
   /push/ on PUSH_PORT 8081 only                 ├─ examsheet.py  date sheet PDFs (pdftotext)
                                                 ├─ importer.py   .xlsx / .csv import
                                                 └─ qr.py         QR codes as SVG
```

One Pi does everything: server, database, files and the screen. Extra screens are Pis that only run the kiosk browser pointed at the main board (`setup-pi.sh --screen-only`).

## Hard rules the code follows

- **Python standard library only**, Python 3.11+ (the Pi has 3.13). No pip, no npm, no build step, no CDN: the board must work offline and survive OS updates. The only optional extras are Debian packages: `python3-cryptography` (student cards, phone notifications), `poppler-utils` (`pdftoppm`, `pdftotext`) and `rclone`.
- **Content is never written in place.** Uploads stream to `DATA_DIR/tmp/`, are fsync'd, then renamed into `media/`. Restores, snapshots, `rclone.conf` and app deploys (`app.new` → `app`) also go through a temporary name and a rename. The database is SQLite in WAL mode with `synchronous=FULL`, one committed transaction per request. (The setup scripts write `server.conf` and `screen.conf` directly; they run once, by hand.)
- **Power cuts are normal.** Every start runs `db.init()` (quick_check, an empty file counts as damaged, restore the newest good snapshot if damaged) and `db.sweep()` (delete tmp files and media no item uses). The display keeps the last good content in `localStorage`.
- **A wrong clock must not hide content or delete anything.** `clock_ok()` (server) and `clockOk()` (display) treat the clock as wrong when the year is before 2025 or the time is earlier than the newest item's `created_at` (5 minutes' grace). With a wrong clock, the display shows everything, backups are skipped, and leaver removal is skipped.
- **A damaged database goes into no backup.** `check_db()` runs before the USB, Drive, laptop and office PC copies and the panel download (before any pruning or headers), so pruning never replaces good copies with a damaged one.
- **Dates are `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM[:SS]`** (`DATE_FORM` in `clean_date`; exam dates `YYYY-MM-DD` in `examsheet.validate`): they are compared as text.
- **Small files go through `db.write_atomic(path, data, tmp_dir, mode)`**: temporary name, fsync, rename, fsync of the folder; `mode` (0o600 for keys) is set before anything is written. Used for the setup code, `pc-backup.pass` and `recover.sh` on the USB stick.
- **One big temporary zip at a time** (`BIG_ZIP` lock): the Drive zip and the office PC copy each need room for a whole backup on `/data`. The other one waits (Drive: next hour; office PC: 503, it tries again).
- **Public vs staff.** `/display`, `/api/display`, `/api/qr`, `/api/health`, `/api/changes`, `/api/screen` and `/media/*` are public. Everything else is the control panel: `require_staff()` (ADMIN_ALLOW address check, HTTPS-only once HTTPS is on), then a session login, then `require_admin()` where needed. `/api/display` never sends pending, paused or programme-only items, nor staff user names, and sends no scheduled or expired items while the clock looks right. While the clock looks wrong it sends every published item (so the screen is never empty).
- **Text is rendered with `textContent`** (the `h()` / `el()` helpers), never `innerHTML` with user text (`innerHTML` is used only for constant icon markup and fixed messages). All text elements use `dir="auto"` for Urdu.

## Python modules

| File | Lines | What it does |
|---|---|---|
| `server.py` | ~2150 | `ThreadingHTTPServer` + `Handler`: routing (`Handler.route`), static files with HTTP Range (video seeking), JSON API, auth and sessions, upload pipeline (`store_upload`, PDF → PNG pages with `pdftoppm`, MP4 codec check), validation (`validate_item`, `clean_settings`), backup zip write/restore, USB and Google Drive backup, panel warnings, the HTTPS listener (`TLSServer`), the phone sign-up listener (`PushHandler`), systemd notify + watchdog, and the background threads. |
| `db.py` | ~550 | Schema (`SCHEMA`), column upgrades for old databases and old backups (`ADDED_COLUMNS`, `prepare()`), settings defaults (`DEFAULT_SETTINGS` are public, `PRIVATE_SETTINGS` are not sent to screens), item CRUD and ordering, users, activity log, date sheets, daily snapshots (`snapshot()`, `recover()`), startup `sweep()`. |
| `config.py` | ~55 | Paths and limits, all from environment variables (see "Configuration"). |
| `cms.py` | ~650 | Student cards: logs in to the college CMS (Odoo 15 with the AARSOL "odoocms" portal) as the student, scrapes the portal pages, builds the tap summary. AES-GCM sealing of CMS passwords with `DATA_DIR/cms.key` (in no plain zip; uploaded encrypted to Drive by `cloud_backup()`, and in the office PC's encrypted copy). Status `re-enrol` only means the key can't open the password: the panel's student list and a tap set it back to `ok` once the old key is back. In-memory CMS sessions for 1 hour. A tap's summary is kept in memory (`RECENT`) for `cms_keep_hours` (3 by default, `summary_s()`; refusals and errors 30 s), cleared on any staff change to students or cards. Per-student tap limits (`_over_limit`, `CHECKS` in memory; settings `cms_per_hour`, `cms_per_day`): only taps that reach the CMS count. Lost cards, reader-speed check, leaver removal, the board's reader as desk reader (`capture_*`). |
| `boardctl.py` | ~230 | Board control (admins): a fixed table of commands, none built from the request. Restart the kiosk browser (`pkill -f -- --kiosk`), restart the app (SIGTERM to itself; systemd's `Restart=always` starts it again), reboot, the update check and the Pi OS update (through `sudo -n` rules for exactly those command lines, checked in the `sudo -n -l` listing for NOPASSWD; both updates run as their own systemd units, because a server restart would kill a child halfway; the Pi OS update's state and log come from `systemctl show` and the journal (read as JSON: dpkg's `\r` progress lines are stored as bytes); systemd forgets a run that ended cleanly, so then the newest run is found in the journal and its last line gives the result; it blocks a reboot while it runs), the board check (`check-pi.sh`, own process group, 150 s timeout, report in memory), and the screen test (`SCREEN_TEST`: `screen_awake()` says off for 180 s, so `kiosk.sh` runs the real night-sleep path). Only works when `INVOCATION_ID` is set (a systemd service) on a Raspberry Pi; reboots are limited to 3 an hour from the activity log. |
| `push.py` | ~260 | Web push: RFC 8291 payload encryption and VAPID (RFC 8292) signing with `cryptography`, subscriber table, sending in a background thread. The VAPID key is in the settings table, so backups carry it. |
| `daily.py` | ~150 | Slides of the day: picks a Quran verse and a hadees from `daily-texts.json` (hand-picked, offline), and fetches the LeetCode daily problem when online. State in `DATA_DIR/daily.json`. |
| `weather.py` | ~55 | Open-Meteo forecast + air quality for the prayer location, saved to `DATA_DIR/weather.json`; hidden when older than 3 hours. |
| `examsheet.py` | ~240 | Reads a date sheet PDF (a Word/Excel table printed to PDF, not a scan) with `pdftotext -bbox-layout` (first 20 pages): finds columns, dates, times, classes, rooms, papers; flags rows it is unsure of. |
| `importer.py` | ~330 | Reads `.xlsx` (zip + XML, no openpyxl) and `.csv` for the events, calendar, counselling hours and Proud of you imports, and for the student removal list; day-first dates. Counselling rows (one per day and time) are grouped into one item per teacher; each kind has its own column names. |
| `qr.py` | ~230 | QR code encoder (byte mode, error correction M) that returns SVG. |
| `slack.py` | ~55 | Slack messages: `post(text, board)` sends `{"text": ...}` to the incoming webhook in `SLACK_URL_FILE` (`/data/notice-board/slack-url`), or with `board` in `SLACK_BOARD_URL_FILE` (`slack-board-url`) when that exists; missing = off (False), not `https://hooks.slack.com/` = error. `<`, `>` and `&` are escaped so no text can mention the channel. `deploy(result, about)` is called by `pull-update.sh` and never raises; errors are printed without the address (`failed()`). |

## Data

Everything lives under `DATA_DIR` (`./data` on a PC, `/data/notice-board/data` on the Pi):

```
app.db (+ -wal, -shm)   the database
media/                  uploads, random names like 3f9c…e1.jpg; PDFs become one PNG per page
tmp/                    half-finished uploads, deleted at start
backups/                daily database snapshots, newest 7
cms.key                 AES key for student CMS passwords (in no plain zip; Drive and the office PC get encrypted copies)
daily.json, weather.json   cached slides of the day and weather
slack-week                 the ISO week of the last Slack weekly report
pi-week.json               the Pi since the last weekly report: highest temperature, trouble flags, boot id
setup-code              the first-admin setup code, until an account exists
```

One level up, in `/data/notice-board/` on the Pi (`config.CONF_DIR`): `app/` (the code), `app.old/` (previous version, for rollback), `setup-args`, `server.conf`, `screen.conf`, `tls/` (self-signed certificate), `rclone.conf` (Google token + encryption key, mode 600, never in a plain backup zip), `pc-backup.pass` (office PC backup password, mode 600, never in any backup), `gnupg/` (gpg's working folder, no keys).

### Tables (db.py `SCHEMA` + `ADDED_COLUMNS`)

- **`items`**: everything shown. `kind` is one of `notice` (also notice cards: a notice with `facts`), `media` (poster, PDF pages or video), `gallery`, `countdown`, `event`, `calendar`, `ticker`, `lostfound`, `counsel`, `classchange`, `helpline`, `blood`, `achievement`. Common columns: `title`, `body`, `media` (JSON list of file names), `event_date` (event/calendar start, countdown target, card deadline), `end_date`, `location`, `category`, `starts_at`/`ends_at` (show from/until), `priority` (`normal`|`urgent`), `attention` (flash), `pinned` (emergency event), `duration_s`, `sort`, `link` (QR code), `screens` (JSON names, `[]` = all), `status` (`published`|`pending`|`paused`), `programmes` (JSON roll-number prefixes: shown only in those students' card taps), `slots` (counselling hours), `facts` (notice card / poster key facts), `fp` (picture fingerprint for the duplicate warning), `pushed_at`/`pushed_n`, `created_by`, `created_at`. The four kinds in `db.ROTATION` share one ordering.
- **`settings`**: key/value strings. `DEFAULT_SETTINGS` go to the screens; `PRIVATE_SETTINGS` and others (laptop key hash, push VAPID key, recovery note) stay on the server.
- **`users`** (`admin`|`editor`), **`sessions`** (hashed tokens, 7 days), **`activity`** (last 2000 actions).
- **`date_sheets`** + **`exam_papers`**: exam date sheets (`draft`|`pending`|`published`).
- **`cms_students`**, **`cms_lost_cards`**, **`cms_tap_counts`**: student cards. Cards are matched by a keyed hash (`card_hash`); the number itself is kept only sealed with `cms.key` (`card_no`, for the *Students* list; filled in at the next tap for cards linked before 2026-12-08). No CMS page content is ever stored. A student's programme comes from their roll number (`cms.programme()`, matched to `cms.PROGRAMMES`: BSCS, BSSE, BSAI, MSCS, PHD; dashes ignored); credit hours per programme, programme notices and batch removal all use it.
- **`push_subs`**: phone push endpoints and keys, no names.

To add a column: put it in `ADDED_COLUMNS` (never only in `SCHEMA`), so old databases and old backup zips get it in `prepare()`. If it is an item field the panel sends, add it to `FIELDS` (and `JSON_FIELDS` if JSON) and validate it in `server.validate_item`.

## HTTP API

All under `/api/`, JSON in and out. The router is a list of `if route == (method, path)` checks in `Handler.route`, in this order:

| Route | Who | Purpose |
|---|---|---|
| `GET display[?screen=&preview=]` | public | Settings (public part), live items, today's texts, exam papers, weather. ETag, so an unchanged poll costs a 304. Records the screen as seen (for the "stopped checking in" warning). |
| `GET qr?text=` | public | QR SVG. |
| `GET health` | public | `{ok, now, started}`: screens sync their clock to `now` and reload when `started` changes (new version deployed). |
| `GET changes?since=` | public | Long poll (25 s): answers early when any write succeeded (`bump_changes`), so screens update within seconds. |
| `GET screen` | public | `{on}`: `kiosk.sh` polls it to switch HDMI off for night sleep (and for the Board control screen test; polls from 127.0.0.1 are noted for it). |
| `POST tap` | Pi (127.0.0.1), or an admin session from an allowed address | Student card tap from the kiosk browser, or an admin testing taps with `/display` open on their computer (each logged as `tested a card tap`). If a staff computer is waiting (`cms/capture`), a reader-typed card goes there instead, even with taps off. Never removes a student (staff do that in the panel); a `remove` field from an older page is ignored. |
| — | | *`require_staff()` from here on* |
| `GET backup`, `GET backup/recover.sh` with `Authorization: Bearer` | office PC key | The office PC's copy: `pc_backup_file()` streams `write_backup_zip(keys=True)` (adds `secrets/`: `cms.key`, `rclone.conf`, `pc-backup.pass`, `tls/`, `update-*`, `health-url`, `slack-url`, `slack-board-url`, and `wifi/*.nmconnection` from the root helper `config.WIFI_EXPORT` via `wifi_profiles()`) into `gpg --symmetric` (AES-256, passphrase `config.PC_PASS`, made and shown once by `POST pc-backup`), then sends the ciphertext with `Content-Length` and `X-Backup-SHA256`. Only from `pc_allow` when set. |
| `GET backup` with `Authorization: Bearer` | laptop key | Laptop backup download. |
| `GET me`, `POST setup`, `POST login`, `POST logout` | anyone allowed | Login state, first admin (needs the setup code unless on the Pi), login with lockout. |
| — | | *`require_auth()` from here on* |
| `items`, `items/<id>[/move\|/approve\|/push\|/pause\|/emergency]` | staff | Item CRUD and actions. Editors' changes wait for approval when `require_approval` is on. |
| `POST upload?name=&fp=&item=` | staff | Raw body upload (no multipart: `cgi` is gone in 3.13). Returns stored names and duplicate warnings. |
| `POST import`, `GET import-template` | staff | Excel/CSV import of events, calendar, counselling hours and Proud of you (dry run, then commit). Counselling hours: a teacher already in the list (same name, spaces and case ignored) is updated in the same transaction, not added again. |
| `datesheets`, `datesheets/parse`, `datesheets/<id>` | staff | Exam date sheets. |
| `GET/PUT settings` | staff / admin | Settings; GET also returns warnings, backup status, screens seen. |
| `GET backup`, `POST restore`, `POST/DELETE laptop-backup`, `POST/PUT/DELETE pc-backup`, `DELETE recovery-note`, `POST clock` | admin | Backups and the clock button. `POST pc-backup` returns `setup-office-pc.sh` with `pc-backup.py` (filled in) inside it, and the password while the PC has taken no copy with it yet (`pc_pass_used()`: setting `pc_pass_used`, or an old board's `pc_last`; a new setup clears `pc_last`, so the flag keeps it hidden for good); `PUT` sets `pc_allow`. |
| `cms/...` | admin | Student cards: students (each with its programme), CSV, batch removal (by programme and joining year, or by roll number start), removal from a list (`cms/remove-list`: an Excel/CSV file or pasted roll numbers; dry run, then remove with the count), lost cards, handover, `cms/capture` (wait up to 60 s for the next card read on the board's reader; in memory, one at a time), and `cms/watch` (POST start, GET `?after=<seq>` every second from `/display?preview=1&watch=1`, DELETE stop: the board's newest tap, in memory, passed on only while a panel asked in the last 10 s; each one seen is logged as `saw a board tap`). |
| `daily`, `daily/next` | admin | Quran and Hadees page. |
| `users`, `users/<id>`, `activity`, `POST password` | admin / self | Accounts and the activity log. |
| `GET system`, `POST system/<screen\|screen-test\|check\|update\|os-update\|app\|reboot>` | admin | Board control (`boardctl.py`): which buttons work now and why not, and the screen test's progress; a press is checked again, logged before it acts, and answered before a restart or reboot starts. |

The phone sign-up listener (`PushHandler`, port `PUSH_PORT`) answers only `/push/...`: the sign-up page, `manifest.json`, `api/info`, `api/recent`, `api/subscribe`, `api/unsubscribe`.

Cross-site requests are refused: any non-GET with an `Origin` that does not match `Host` gets 403.

## Background threads (server.py `main`)

- **`backup_loop` → `housekeeping()`, hourly:** daily DB snapshot (if due and the DB checks out), expired sessions and CMS sessions, old tap counts, leaver removal, USB backup (if a `notice-board-backups` folder is under `/media`), Google Drive backup (if `rclone.conf` exists; it also uploads `cms.key` as `cms-key-<sha256[:12]>.key` when Drive lacks that name, never deleted), then `cloud_check()`. Backups are skipped while the clock looks wrong. The Drive backup also waits, without a warning, while `network_time_wait()`: systemd-timesyncd runs (`TIMESYNC_DIR`) but has not written `synchronized`, for at most 15 minutes after the server started; `housekeeping()` then returns True and the loop runs again in 2 minutes instead of an hour. `cloud_check()`: every `CLOUD_CHECK_DAYS` (7) downloads the newest Drive copy and checks it with the restore's own checks (`backup_entries()`, `check_backup_db()`) plus `ZipFile.testzip()` and `app/server.py`; the result is the setting `cloud_check` (`day|file|fault`), shown as a panel warning while `fault` is set and re-checked after a day. Network and rclone errors raise and are retried the next hour.
- **`daily_loop`, every 10 min:** slides of the day.
- **`health_loop`, every `HEALTH_EVERY_S` (300 s), first one after that wait:** `health_ping()` reads `HEALTH_URL_FILE` (`/data/notice-board/health-url`; missing = off, not `http(s)://` = error) and POSTs "OK" to it, or `health_problems()` (the admin `panel_warnings` of level warn, `clock_ok`, and `vcgencmd get_throttled` bits 0-3 only) as text to `<url>/fail`. Failures are printed without the address. The file is in `secret_files()`.
- **`slack_loop`, every 60 s, while a Slack address file exists and `clock_ok`:** `slack_emergency()` compares `emergency_state()` (the `emergency` setting is set; a pinned, published, non-programme item is live) with the last look (in memory; the first look after a start posts nothing) and posts each change from `EMERGENCY_TEXT` (no text, no names); a failed post leaves the state, so it is tried next minute. `slack_weekly()` posts `weekly_report()` once per ISO week from Monday 09:00 local time, recorded in `DATA_DIR/slack-week` (`write_atomic`) after a successful post. Between them `pi_sample()` notes the highest temperature (`THERMAL`) and the `throttled()` flags in `PI_WEEK`, saved to `DATA_DIR/pi-week.json` only when they change; since-boot flags count once per boot (`boot_seen`, by `BOOT_ID`), "now" flags every report. `pi_week_lines()` adds them and the Pi OS updates waiting (`apt list --upgradable`, package list date, `/var/lib/dpkg/status` date) to the report; `pi_week_reset()` clears them after a sent report.
- **`weather_loop`, every 30 min** (1 min while the clock is wrong, 10 min after a failure).
- **`watchdog_loop`:** under systemd, pings `WATCHDOG=1` only while `/api/health` answers, so a hung server is restarted.

## Frontend

Plain JS, no framework, no build. Each page is one `index.html` + CSS + JS, served from `static/`.

- **`static/display/display.js`** (the TV). Loads the cached data from `localStorage`, then polls `/api/display` every 30 s and long-polls `/api/changes`. `buildSlides()` makes the rotation: urgent first, then notices/posters/galleries/countdowns, plus generated slides (today's exams, counselling hours, class changes, help contacts, blood requests, achievements, Ramadan, weather advice, slides of the day). `renderAll()` draws the header (clock, Islamic date, weather), side lists (events, calendar, prayer times), lost & found box, ticker, emergency and night sleep. `?preview=1` is the control panel's live preview (no check-in). Card taps: key presses are collected and sent to `/api/tap`; the summary lives only in the overlay. It reloads itself at night, after errors, and when the server restarts with a new version.
- **`static/display/prayer.js`**: prayer time calculation (Karachi method, Hanafi/standard Asr), offline.
- **`static/admin/admin.js`** (the control panel). `VIEWS` describes each list page (notices, events, calendar, ticker, lost & found, counselling, class changes, help, blood, achievements); `openEditor()` is the one editor for every kind; `renderSettings()`, `renderCards()`, `renderUsers()`, `renderActivity()`, `renderDateSheets()`, `renderDailyPage()` are the other pages. Navigation is the URL hash. `upload.js` (shared) shrinks photos to 1920 px before upload and computes the picture fingerprint.
- **`static/admin/visual.html` + `visual.js` + `visual-frame.js`**: an experimental visual editor (the real board in an iframe, text edited in place). Not linked as the main editor. The frame leaves out what `/api/display` leaves out (paused items, notices for some programmes) but can still draw any item the side panel picks.
- **`static/admin/upload.js`**: uploads, plus the helpers both panels share: `h()`, `parseDate()` and `status()` (one copy, so the two editors agree on Live/Scheduled/Expired/Paused).
- **`static/admin/guide.html`**: the short printable staff guide.
- **`static/push/`**: students' phone sign-up page and its service worker.
- **`static/fonts/`**: Inter, Gulzar (Nastaliq) and IndoPak Nastaleeq (Quran), with their licences.

## Deploy scripts (deploy/)

| Script | Runs on | What it does |
|---|---|---|
| `push.sh user@pi` | PC (bash) | Tars the **working copy** (not git HEAD; excludes `data/`, dot files, `__pycache__`) into `app.new`, then runs that copy's `install-app.sh`. |
| `install-app.sh NB DIR` | Pi | Under `flock install.lock`: swaps `DIR` in as `app` (old one to `app.old`), restarts with `sudo -n`, waits 30 s for `/api/display`, rolls back on failure (`app.failed`). Exit 0 running, 1 rolled back, 2 nothing changed. |
| `pull-update.sh` | Pi, `notice-board-update.timer` (5 min, as the desktop user) | Reads `update.conf` (URL, BRANCH=live); shallow-fetches the branch into the bare repo `/data/notice-board/repo` over ssh.github.com:443 with `update-key` and the pinned host key in `update-known-hosts`. If the commit differs from `update-seen`: `git archive` into `app.pull` (top-level dot files dropped), runs its `install-app.sh` from a copy, records the commit (also after a rollback, so a bad commit is tried once), writes the Activity log as user `board`, then posts the same to Slack (`slack.deploy`, when `slack-url` exists). A damaged local repo is deleted and fetched again. |
| `setup-updates.sh OWNER/REPO [--off]` | Pi, once | Makes the deploy key, checks access and the `live` branch, writes `update.conf`, runs the first check, installs and enables the timer (sudo). |
| `setup-pi.sh [options]` | Pi, once | Packages, systemd service (`notice-board.service`), autologin + kiosk autostart, screen blanking off, hardware watchdog, persistent journal, network watchdog, Wi-Fi power saving off, `rpcbind` masked, clock helper + sudo rules, `admin-window`, options saved to `setup-args`, `server.conf`, `screen.conf`. Run again to change options. |
| `kiosk.sh` | Pi, at login | Waits for the server, clears Chromium's crash flag, keeps Chromium full-screen, switches HDMI for night sleep, picks 1080p on 4K TVs. |
| `check-pi.sh [--hdmi-test]` | Pi | Read-only health check, OK/WARN/FAIL; exit code = FAILs. |
| `setup-ssd.sh /dev/sdX` | Pi | Erases a USB drive, makes ext4 `nb-data`, moves `/data` onto it, adds it to fstab. |
| `setup-cloud-backup.sh [--off]` | Pi (Pi Connect) | Google sign-in for rclone in a separate browser window (with the college's own sign-in app when `NB_DRIVE_CLIENT_ID`/`NB_DRIVE_CLIENT_SECRET` are given; kept in `rclone.conf`), makes the crypt remote, test upload, shows the encryption password once. |
| `recover.sh [zip] [options]` | Pi | Rebuilds a board on a new SD card from a backup zip, an office PC `.zip.gpg` (asks for the password; puts `secrets/` back before `setup-pi.sh`, so the certificate is kept, then runs `setup-updates.sh` with the saved repository) or the `nb-data` drive. Wi-Fi profiles from the copy go into `/etc/NetworkManager/system-connections` first, so setup can download on campus. |
| `admin-window.sh` | Pi (Pi Connect) | Opens the control panel in its own window over the board, as a user service (`nb-admin-window`) that survives the Remote shell closing. |
| `net-watchdog.sh` | Pi, root, `notice-board-net.timer` (every minute) | Installed as `/usr/local/sbin/notice-board-net-watchdog`. Pings the default gateway (ARP if ping is blocked). After it answered once this boot (`/run/notice-board-net/was-up`): down 5 min, restarts NetworkManager; 15 min, reboots. Times from `/proc/uptime`. Logs the network state to the journal and the Activity log (as the database's owner, via `runuser`). |
| `os-update.sh` | Pi, root, `notice-board-os-update.service` (started by Board control) | Installed as `/usr/local/sbin/notice-board-os-update`. Pauses the network watchdog, `dpkg --configure -a`, `apt-get update`, `apt-get -y full-upgrade` (keeps changed config files, waits for the apt lock), then starts the GitHub update check. Refuses with the read-only root on. Output in the journal. |
| `set-clock.sh` | Pi, root | Installed as `/usr/local/sbin/notice-board-set-clock`; the panel's clock button calls it through a sudo rule. |
| `wifi-export.sh` | Pi, root (sudo rule) | Installed as `/usr/local/sbin/notice-board-wifi-export`; prints the Wi-Fi NetworkManager keyfiles (eduroam with its password) as a tar for `server.wifi_profiles()`, which puts them only in the encrypted office PC copy. Updates do not refresh it. |
| `laptop-backup.ps1` | Windows laptop | Template filled in by Settings → Backup; scheduled task that downloads a backup daily. |
| `setup-office-pc.sh` + `pc-backup.py` | Ubuntu PC | Templates filled in by Settings → Backup (one `.sh` with the `.py` inside): masks sleep, enables cron, installs `pc-backup.py` in `~/.local/share/notice-board-backup` (mode 700) with crontab lines (hourly, `@reboot`). `pc-backup.py` checks the certificate pin before sending the key, checks length and SHA-256, writes temp → fsync → rename, prunes after, keeps `recover.sh` beside the copies. When the saved address fails it tries `NAME.local` and its own /24 in parallel, pin-checked (`find_board`). Python stdlib only; no gpg on the PC. |
| `demo-data.py [--remove]` | Pi or PC | Adds or removes demo content (made-up data, `created_by = demo`). |

## Configuration (environment, config.py)

`DATA_DIR`, `HOST` (0.0.0.0), `PORT` (8080), `ADMIN_ALLOW`, `TLS_CERT` + `TLS_KEY`, `HTTPS_PORT` (8443), `PUSH_PORT` (0 = off; 8081 on the Pi when set up), `PUSH_URL`, `USB_ROOT` (/media), `CLOUD_CONF`, `RCLONE`, `HEALTH_URL_FILE`, `SLACK_URL_FILE`, `SLACK_BOARD_URL_FILE`, `TIMESYNC_DIR` (/run/systemd/timesync), `PDFTOPPM`, `PDFTOTEXT`, `SET_CLOCK`. On the Pi the service sets `DATA_DIR` and `PORT`, and `server.conf` adds the rest.

## Tests

```
python -m unittest discover -s tests       # tests/test_selfcheck.py, about a minute
python tests/powercut.py 200               # kills the server mid-write 200 times
python tests/powercut.py --pi <user>@<pi> --key <key> [rounds]   # the same on the Pi; you pull the plug each round
node tests/soak_display.mjs <url> 24 out.csv   # display memory over hours (Chrome, Node 22+)
```

- `test_selfcheck.py` sets `DATA_DIR` to a temporary folder, runs the real server in-process on a free port and calls the API over HTTP. Tests are numbered `test_01` … `test_53` by when they were added; each feature added a test. `rclone`, the CMS login and the push services are replaced by local stubs, so no test needs the internet.
- `powercut.py --pi` runs a scratch server on the Pi (`/data/notice-board/plugtest`, with `HOST=127.0.0.1` and no keys in its parent folder, so no Slack, health, Drive or USB side effects) through an SSH tunnel (`-L`, `ServerAliveInterval=2`). The workers and the record of confirmed saves stay on the PC, so a drive that drops its last writes cannot also drop the record. After each start the PC pipes `powercut.py` to `python3 - inspect <folder>` on the Pi for the database and file checks (`test_53`). A round counts as a power cut only if `/proc/sys/kernel/random/boot_id` changed; then it also waits up to 3 minutes for the real board's `/api/health`, checks this boot's `Database:` line in its log says `ok`, and counts `EXT4-fs error` lines in the kernel log. The scratch folder is deleted after a clean run and kept after a problem.
- PDF tests need `pdftoppm`/`pdftotext`. On the original Windows PC they come from TeX Live: set `PDFTOPPM` and `PDFTOTEXT` to their full paths.
- CI: `.github/workflows/tests.yml` runs the suite with the system Python and the Debian packages `poppler-utils` and `python3-cryptography` (no pip) on every pull request and every push to `master`. The same job runs ShellCheck (`-S warning`) on `deploy/*.sh`. The `master` ruleset requires its check `tests` to pass before a merge. `.github/workflows/powercut.yml` runs `tests/powercut.py 200` every night (and on demand); `.github/dependabot.yml` keeps the Actions versions current; the workflows pin each Action to a commit (with the version in a comment). CodeQL default setup (configured in the repository settings, no workflow file) scans Python, JavaScript and the workflows. Run the suite on Linux (WSL or the Pi) to check restore.
- Linux-only parts (systemd, setup scripts) were tested in WSL Ubuntu with user systemd, and on the real Pi.
- The UI is checked by driving headless Chrome over the DevTools protocol, and on the Pi by screenshots through Pi Connect.

## Conventions

- Comments say *why*, in one line, in plain English. Keep existing comments when editing.
- User-facing text (panel, display, README and `docs/` guides, staff manual) is plain, short English: short sentences, active voice, one term per thing. Urdu labels are checked by a native speaker.
- Every feature: code + a numbered test in `test_selfcheck.py` + README or `docs/` guide + (if staff see it) the staff guide/manual.
- `*.sh` must be LF (`.gitattributes`). Check `git ls-files --eol` before `push.sh`, because it copies the working copy.
- Shortcuts with known limits are marked `# shortcut: <limit>, <when to upgrade>`.

## Files (one line each)

```
server.py   HTTP server, API, uploads, auth
cms.py      student cards: CMS login, reading the student portal, encrypted passwords
boardctl.py Board control: the panel's buttons that restart the screen, the app or the Pi, and run the board check
push.py     phone notifications: web push encryption (RFC 8291), VAPID signing, sending
db.py       SQLite schema and queries, startup cleanup, upgrades older databases
qr.py       QR code maker (SVG)
slack.py    Slack messages: deploys (pull-update.sh), emergencies and the weekly report (server.py)
importer.py reads Excel (.xlsx) and CSV files for import
examsheet.py reads exam date sheet PDFs into papers (needs pdftotext from poppler-utils)
daily.py    Quran verse, hadees and coding challenge of the day; the texts are in daily-texts.json
weather.py  weather and air quality for the header, from Open-Meteo
config.py   paths, port, limits (env: DATA_DIR, PORT, HOST, PDFTOPPM, PDFTOTEXT, ADMIN_ALLOW, TLS_CERT, TLS_KEY, HTTPS_PORT, PUSH_PORT, PUSH_URL)
static/display/   TV page (prayer.js: prayer time calculation)
static/push/      students' sign-up page for phone notifications, and its service worker
static/admin/     control panel
static/fonts/     Inter + Gulzar Nastaliq (SIL OFL) and IndoPak Nastaleeq for the Quran (King Fahd Complex free font), bundled for offline use
deploy/     systemd unit, kiosk launcher, Pi setup, push script, recover.sh (rebuild from a backup),
            laptop-backup.ps1 (template for Settings > Backup > Set up laptop backup),
            setup-office-pc.sh + pc-backup.py (template for Settings > Backup > Set up office PC backup),
            set-clock.sh (root helper for the control panel's clock button),
            admin-window.sh (control panel over the board, for Pi Connect from home),
            check-pi.sh (checks a set-up Pi, changes nothing), setup-ssd.sh (moves /data to a USB SSD), setup-cloud-backup.sh (Google Drive backup),
            install-app.sh (folder swap, restart, rollback; used by push.sh and pull-update.sh),
            setup-updates.sh + pull-update.sh + notice-board-update.service/.timer (updates from GitHub),
            net-watchdog.sh + notice-board-net.service/.timer (network watchdog, installed as root by setup-pi.sh),
            demo-data.py + demo/ (demo content of every kind, see "Demo content")
static/admin/guide.html   printable staff guide (Staff guide in the panel's side menu)
tests/      self-check (python -m unittest discover -s tests), powercut.py, soak_display.mjs
daily-texts.json   the hand-picked Quran verses and hadees for the slides of the day
docs/staff-manual/ the full staff manual (HTML with screenshots; print it to PDF from a browser)
docs/proposal/     one-page proposal for the college (its screenshot board.png shows the crest and is not in git)
docs/card-demo/    student card tap demo (HTML + PDF), made with made-up data
docs/collaborators/ guide for collaborators: branches, pull requests, review, the rules (HTML + PDF)
.github/CODEOWNERS the owner must approve every pull request to master
docs/nuc-notes.md  notes on an Intel NUC as a spare or as the server (not built)
docs/ARCHITECTURE.md  how the code works: modules, data, API, background jobs, tests
docs/HISTORY.md       decisions, rejected options and open questions, with dates
CLAUDE.md          instructions for Claude Code sessions working on this repo
LICENSE            MIT licence for the code; the fonts and the texts in daily-texts.json keep their own terms
```
