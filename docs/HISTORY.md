# Decisions, rejected options and open questions

Why the board is built the way it is. Read this before proposing a change that "obviously" improves things: many obvious options were weighed and turned down for a reason. Dates are when the decision was made (2026). Newest state of the installed board: README, "This installation".

## The project

A notice board for students of **Islamia College Peshawar**: a Raspberry Pi 5 driving a TV in a corridor, with a control panel for staff. The site has frequent power cuts, so surviving a pulled plug without damage or manual work is the first requirement. It was built and tested on a Windows PC first, then set up on a real Pi 5 at the developer's home, to be moved to campus.

## Foundations (2026-12-03)

- **Custom app, not Xibo, Concerto or Anthias (Screenly OSE).** Xibo and Concerto need a separate server; Anthias only rotates assets, with no structured notices, calendar, ticker or Urdu handling. Their good ideas were copied: zoned layout, start/end dates on everything, an emergency override.
- **Python standard library only, no pip or npm.** Python is preinstalled on Pi OS; nothing breaks on an OS update; deploy is "copy files + systemd unit". `python3-cryptography` (a Debian package) was later accepted for student cards and push, as the only non-stdlib Python dependency.
- **One Pi does everything.** More screens are extra Pis running only the browser (`--screen-only`).
- **Control panel on the campus network only.** Not exposed to the internet. `--admin-allow` and `--https` lock it down further (students share the Wi-Fi).
- **No Docker.** The app needs nothing but Python, and most of what makes a Pi a notice board (kiosk, auto-login, watchdog, screen settings) is outside any container. A fast rebuild (`recover.sh` from a backup zip) was built instead.
- **Branding:** the college's name, Urdu subtitle and crest colours (navy `#29166f`, red stripe `#ac2425`). The crest image is uploaded as the logo on the Pi; it is **not** in the repo, and official college assets are not copied from the internet.

## Features and their decisions

- **Accounts:** admins and editors, optional approval of editors' changes, activity log (2026-12-03).
- **Off-board backup (2026-12-03):** the developer asked for Google Drive or a laptop. First built as a laptop *pull* (`laptop-backup.ps1`, optionally into a Google Drive for desktop folder), so the Pi needs no Google account. Not installed on any laptop yet ("later").
- **Phone notifications (2026-12-05):** free, unlimited WhatsApp messages are not possible (Meta charges for business messages; unofficial libraries risk a number ban). Telegram is unofficially blocked in Pakistan. Built instead: standard web push (no app, no phone numbers) plus a "share to WhatsApp" button for staff. Blocked on a fixed public `https://` name from college IT (Cloudflare Tunnel to port 8081, never 8080). `PUSH_URL` must never change once students sign up.
- **Student cards (2026-12-05):** a student taps a MIFARE card on a USB reader at the board; the Pi logs in to the college CMS as that student and shows a short summary (attendance per course, CGPA/SGPA, credits, fee due date without amounts, registration status, requests, notifications). Conditions agreed with the developer: written approval from the college/CMS owner; opt-in self-enrolment (staff never see passwords); passwords AES-GCM encrypted with a key that is never backed up; nothing from the CMS stored on disk; leavers deleted; failed logins never retried (CMS lockout). **A PIN was rejected by the developer** ("too much work and defeats the purpose"): do not propose it again. Lost/stolen card handling was built instead. The reader and 40 cards were ordered; the feature is **deferred** until they arrive, and it is off on the board. Placeholders to confirm with the college: probation CGPA (2.00) and credit hours per degree (136); the reader speed (80 ms) must be calibrated with the real reader.
- **Student cards on the real reader (2026-12-08):** the USB reader (`ffff:0035` "IC Reader") types a 10-digit number and Enter, with at most 4 ms between keys, so *Reader speed* stays at 80 ms. A card left lying on it gave no repeat reads for minutes; repeats while a card is held near it were not timed. The cards are plain white (no printed number), so cards are linked by tapping them on the reader at the enrolment computer. 3 test students were enrolled and taps were switched on.
- **No self-removal at the board (2026-12-08):** students could remove themselves by tapping their card 3 more times and confirming. During the first real test, repeated taps removed a student by accident. The developer decided removal is done **only by office staff at the desk** (*Students → Remove*, *Card handed back*, *A batch graduates*, or the automatic leaver removal). The board ignores a `remove` flag from an older page. Do not add removal at the board back.
- **One reader for enrolment and taps (2026-12-08):** the developer asked to enrol from the reader on the Pi as well as one at a laptop or PC. Built: *Use the board's reader* in the panel's card fields; the next card read at the board within 60 s fills that field (also with taps off). A reader plugged into the staff computer still types into the field directly.
- **Testing taps on a staff computer (2026-12-08):** the developer asked to see tap results on a laptop, not only on the board. Built: `/api/tap` also accepts a tap from a browser logged in to the panel as an admin (editors and other computers are still refused), so `/display` opened on that computer with its own reader shows the summary there. It shows a student's CMS data on a staff screen, so every such tap goes to the activity log with the roll number. An admin could also send a known card number by hand, without the card; the log is the check on that.
- **Face check for card taps:** explored, not built. Many students cover their face, so a face can never be required; enrolment would be at a staffed desk on a laptop or NUC, templates only.
- **Intel NUC:** considered as a spare or as the server; not building now. See [nuc-notes.md](nuc-notes.md). Keep the Pi.
- **No OCR or AI-drafted text is published.** Staff type notice cards themselves from letters; the board never shows text machine-read or machine-written from a letter. Company hiring adverts are allowed (they help students).
- **Student features (2026-12-06):** class changes, help & complaints (harassment committee, as the HEC policy asks), blood donation requests (never the patient's name), "Proud of you" achievements (photo only with permission), Islamic date with a ±2 day correction for Pakistan's moon sighting, Ramadan sehri/iftar, weather and air quality from Open-Meteo. Rejected as not applicable: "deadlines this week", bus timings, touch kiosks.
- **Animations:** the developer first asked for "fun, not formal", full-on animations; that made Chromium use most of a core and the fanless Pi 5 throttle at 84 °C. The default is now `calm`; the board itself is set to `off`.
- **Remote changes from home (2026-12-06):** no static IP from IT. Chosen: Raspberry Pi Connect (remote shell + screen sharing) with `admin-window`, because remote changes are rare and short. Tailscale (needs IT's OK) and a Cloudflare Tunnel for the panel were set aside. Catch: the panel window appears on the board itself while open, and screen sharing heats the Pi.
- **Storage (2026-12-05 to 12-07):** the plan was `/data` on a USB SSD plus a read-only root. No SSD is coming soon, so `/data` was moved to a 14 GB USB flash stick (ext4 `nb-data`) with the developer's OK to erase it. The read-only root (overlayroot) was turned on, then **turned off on purpose "permanently for now"** on 2026-12-07. Lesson: plain `overlayroot=tmpfs` also overlays `/data`; `recurse=0` is required.
- **Google Drive backup from the Pi (2026-12-07):** chosen over the laptop route as "Option 2": rclone with `drive.file` scope and rclone crypt encryption, nightly, keeping 7. The encryption password is shown once and kept off the board. Set up and verified (the first upload decrypts to a good zip). Debian's rclone 1.60 lacks `--auth-no-open-browser`, hence the fake `xdg-open` in `setup-cloud-backup.sh`.
- **eduroam (2026-12-07):** a NetworkManager profile (PEAP, MSCHAPv2, no CA validation) was made so the board connects on campus by itself. The password is typed by a person on the Pi, never by Claude.
- **Pi Connect keyboard (2026-12-07):** screen sharing typed Urdu because `/etc/default/keyboard` was set to Pakistan (`pk`); changed to `us`.

## Rules about data

- Never store CMS pages, student personal data or credentials on disk, in the repo, in memory notes or in demo content. Demo content and screenshots use made-up data.
- Never commit a real exam date sheet PDF, the college crest, or the proposal screenshot (`docs/proposal/board.png`, which shows the crest).
- `rclone.conf` (Google token + encryption key) and `cms.key` are never in backups or the repo, and their contents are never printed.

## Open questions and pending work

- **Campus move:** eduroam password to be added on the Pi; check client isolation (staff PCs may not reach the panel); new IP address (ask IT for a DHCP reservation); ask IT for the staff PC range (`--admin-allow`) and, ideally, the eduroam CA certificate.
- **Backups:** no USB backup stick and no laptop backup yet; only Google Drive and the on-board snapshots. (The Drive encryption password is written down off the board: confirmed 2026-12-07.)
- **Hardware:** an Active Cooler for the Pi 5; an SSD to replace the flash stick; a UPS; the RTC battery; a real TV to test HDMI-CEC standby, night sleep and 4K→1080p.
- **Phone notifications:** waiting for a public `https://` name from IT. Unverified on a real Android phone over HTTPS and on iPhone.
- **Student cards:** the reader arrived and works (see above). Still open: the student removed by accident must enrol again; confirm probation and credit-hour values; verify request-row parsing (no volunteer had a request). The cards have no printed number, so the number format can't be compared with one.
- **Pi dropped off the network (2026-12-08):** while the reader was moved from the Pi to a laptop with the Pi running, the Pi left the Wi-Fi and did not come back until a power cycle. The cause is unknown: the journal is kept in memory only, so the reboot erased it. As a precaution, plug USB devices in or out only while the Pi is off.
- **Drive backup after a power cut:** on 2026-12-08 the first backup after boot failed with `Invalid Credentials` because the clock was about an hour behind until network time synced (`clock_ok()` accepts an hour-old clock). It worked once the clock synced; the next hourly run clears the warning. Not changed in code.
- **Urdu and Islamic dates:** new Urdu strings, sehri has no precaution minutes, Hijri correction to compare with a Pakistani calendar.
- **Staff manual:** the chapter 11 alerts screenshot shows older warning text.
- **Tests:** `test_08` fails on Windows (see ARCHITECTURE.md, "Tests").
