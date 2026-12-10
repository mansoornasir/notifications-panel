# Campus Notice Board

A Raspberry Pi display for students, with a control panel for staff. It shows text notices, posters, PDFs (one slide per page), short videos, countdowns, upcoming events, the academic calendar, prayer times, the Quran verse and hadees of the day, teachers' counselling hours, today's exam papers (read from the date sheet PDF), class changes (cancelled, room changed, teacher on leave, extra class), lost & found, blood donation requests, student achievements ("Proud of you"), the harassment inquiry committee and helplines, the Islamic date with Ramadan sehri and iftar times, weather and air quality, a scrolling ticker and a full-screen emergency alert. Text can be in English and Urdu/Arabic, and the screen's own labels can be English, Urdu or both.

It is built to survive power cuts: nothing is written in place, the database commits with full sync, half-finished uploads are removed on start, a damaged database is restored from the daily snapshot automatically, and the screen keeps showing the last content it has while the server is down.

- **Display:** `http://<pi-address>:8080/display` (the TV opens this full-screen)
- **Control panel:** `http://<pi-address>:8080/admin` (from any PC on the campus network)

The app uses only the Python 3 standard library (3.11+), SQLite and plain HTML/JS. There is no pip or npm step. `pdftoppm` and `pdftotext` (from poppler-utils) are needed for PDF uploads and exam date sheets.

## Run it on a PC

```
python server.py                      # http://localhost:8080
PORT=8090 python server.py            # if 8080 is taken
python -m unittest discover -s tests  # self-check (under a minute)
python tests/powercut.py 200          # kills the server 200 times mid-work, checks nothing is lost (~10 min)
node tests/soak_display.mjs http://localhost:8080/display 24 soak.csv   # display memory over 24 h (Node 22+, Chrome)
```

**Working on the code** (people or Claude Code sessions): read [CLAUDE.md](CLAUDE.md) first, then [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how the code fits together, and [docs/HISTORY.md](docs/HISTORY.md) for what was decided and why.

On first visit to `/admin` you create the first admin account (user name and password). From any computer other than the board itself it also asks for a **setup code**, so a student on the same network can't create the first admin before staff do. The server prints the code when it starts and keeps it in `data/setup-code` until the first account exists; on the Pi, `setup-pi.sh` shows it at the end. Data lives in `./data/`, or in the folder set by `DATA_DIR`.

## Using the control panel

| Section | What it does |
|---|---|
| Notices & media | Rotating main area. You can add a text notice (with an optional image), a poster, a PDF, a video or a countdown ("12 days to go"). Use ↑/↓ to set the order. "Urgent" items go first and are marked red. A new text notice or notice card saved without its own *Seconds on screen* gets a time from its words: about 3 words a second (2 for Urdu) plus 4 s, rounded up to 5 s, at most 60 s; a short one keeps the usual time from *Settings*. Staff change it later in the editor. |
| Notice card | For letters and notifications (scans, screenshots, phone photos) that would be unreadable on the TV: type (scholarship, internship, jobs, training, admissions, exams, event, notice), headline, who it is for, up to 3 key points, what to do, last date, contact, link (QR code) and "issued by" (office, reference, date). The card counts down to its last date and leaves after it; the letter itself is not shown. Type *Event* offers to add it as an event instead. Phones and card taps get the same facts. |
| Poster last date and key facts | A poster can have a last date (countdown, then it leaves) and key facts: with a last date, a type or key points it shows on the left with the facts, the last date and the QR code large on the right. Uploading the same picture or PDF again (also a re-saved or WhatsApp copy) names the item that already has it. |
| Events | Shown in "Upcoming events" until their date passes. Can be imported from Excel or CSV. |
| Academic calendar | Exams, holidays and registration windows. Single dates or date ranges. Can be imported from Excel or CSV. |
| Ticker | Short one-line messages that scroll along the bottom. |
| Lost & found | Lost or found items, one at a time in a small box at the bottom right of the screen, with what it is, where it was found or last seen, where to collect it or whom to contact, and a photo (or an icon). An *Urgent* item (a lost student card, medicine) also gets a full red slide in the rotation. *Found* / *Returned* takes it off; items go away by themselves after two weeks. |
| Counselling hours | Each teacher's weekly counselling times and room. Every day a slide in the rotation lists that day's teachers (8 to a slide); a time leaves the slide once it is over. Pause a teacher who is away. |
| Class changes | Cancelled class, room changed, teacher on leave or extra class: the day, class, department and details. A slide near the start of the rotation lists today's and tomorrow's changes by department (tomorrow's marked *Tomorrow*); each leaves by itself after its day. |
| Proud of you | A student's achievement: name, programme, what they achieved, and a photo only with the student's permission (a medal without one). Shown for two weeks. |
| Blood donation | Blood group, hospital, contact and an optional note; never the patient's name. A red slide before other notices for two days. WhatsApp and phone sharing work. |
| Help & complaints | The harassment inquiry committee's members (the HEC policy asks for them on notice boards) and helplines such as Rescue 1122. One slide in every rotation, the committee first. |
| Quran and Hadees | Admins only. The Quran verse (IndoPak script, with Urdu), hadees (Urdu, Sahih al-Bukhari and Sahih Muslim) and coding challenge of the day, shown after the notices. For each: pause, seconds on screen, *Show a different one today*, *Never show this one*; under *All Quran verses* / *All hadees*, untick texts to leave them out. The verses and hadees are a hand-picked list in `daily-texts.json`, so no internet is needed; the coding challenge comes from LeetCode when the board is online. |
| Exam date sheets | Upload the department's date sheet PDF (a Word/Excel table printed to PDF, not a scan). The board reads date, time, class, room and paper into a grid beside the PDF; rows it is unsure of are yellow. Check, fix and publish. On each exam day a *Today's papers* slide lists the day's papers under a heading per time slot, at most 10 papers a slide, which admins can change (*Papers on one slide*, 4 to 15; more papers means smaller text) (a busy day goes on to more slides, keeping each time slot together), until each paper ends. The exam period also shows in the Academic calendar. |
| Emergency alert | Turns the whole screen red with your message until you clear it. Admins only. |
| Settings | Name, subtitle, logo, seconds per slide, accent colour, screen language, night sleep hours, prayer times, Islamic date (with a ±2 day correction for Pakistan's moon sighting), weather and air quality, screen names, approval, your password, backup download and restore, free storage, and when each screen last checked in. Editors see only their own password here. |
| Student cards | Own group in the menu: *Enrol a student* (step by step, the student types their own password), *Students* (counts, free cards, taps per day, search, link a card, remove, download the enrolment list, remove a graduating batch), *Card handed back* (deregister a returned card so it can be reused) and *Card settings*. Students then tap their card at the board to see their CMS summary. Admins only. See below. |
| Users | Admins add, remove and change accounts. |
| Activity | Who changed what and when (the last 2000 actions). |

Any item can have a **Show from / Show until** time, so content appears and expires on its own. A saved change reaches the screens within a few seconds (each screen keeps a connection open and is told when something changes; if that fails it checks every 30 seconds). Scheduled and expired items are not sent to the screens at all, so they can't be read from the public display address early (except while the board's clock looks wrong: then everything published is sent, so the screen is never empty).

**Pause and emergency events.** *Pause* on any item takes it off the screens and keeps it with all its settings; *Resume* brings it back. *Make emergency* on a notice or poster turns it red and shows only it, nothing else rotates, until its end time (or the end of the day) or *Stop emergency*. While approval is on, only admins can do either.

**Staff guide.** *Staff guide (printable)* in the side menu opens a short how-to for staff (posting, formats, emergency alert, what the warnings mean). Print it and keep it near the staff computers.

**Warnings.** The top of the control panel lists what needs attention, so nobody has to walk to the screen: a screen with nothing to show, a screen that stopped checking in (the unnamed main screen, and screens whose name is listed in *Settings → Screens*), storage almost full, the board's clock off by more than 5 minutes, and items that stop showing within 2 days. Admins also see backup problems: no USB, laptop or Google Drive backup at all, a failed USB or Google Drive backup, a Google Drive copy that failed the weekly restore check, or a laptop backup that hasn't taken a copy for 3 days.

**Night sleep:** set *Screen off at* and *Screen on at* in Settings (for example 22:00 and 07:00). In those hours the display goes black and, on a Pi, the HDMI signal is switched off so most TVs go to standby. The screen stays on during an emergency alert, and also while the Pi's clock looks wrong.

**Preview.** In the editor, *Preview* shows the real display page beside the form. It updates as you type, and nothing is saved until you press Save.

**QR codes.** Give a notice or poster a link (up to 100 characters) and a QR code appears in its corner for students to scan with their phones. Short links scan best.

**Formatting.** In a text notice, `**words**` show in bold, and a line starting with `-` becomes a bullet point. Long notices shrink to fit the slide.

**Import from Excel or CSV.** Under Events, Academic calendar, Counselling hours and Proud of you, *Import from Excel / CSV* reads an `.xlsx` or `.csv` file. Download the template from that dialog to see the columns. Dates are read day first (15/12/2026) or as 2026-12-15. You see every row before anything is saved. If any row has a problem, the dialog lists it by row number and nothing is imported until the file is fixed. Counselling hours: columns Teacher, Room, Day, From, To, one row for each day and time; a teacher's rows become one entry, and a teacher already in the list gets the new times (and the room, if the file gives one) instead of a second entry, keeping its name as typed, *Show until* and screens (a paused one stays paused; while approval is on, only an admin can replace one). Proud of you: columns Name, Programme, Achievement; each shows for two weeks, and photos are added afterwards in the editor.

**Accounts and approval.** Admins can do everything. Editors can add and change notices, events, the calendar and the ticker, but not settings, users, the emergency alert or backups. With *Settings → Approval* turned on, an editor's new or changed item waits (hidden from the screen) until an admin presses *Approve*. A note in the side menu shows how many are waiting. While approval is on, editors cannot change or delete an item that is already showing (otherwise an edit would take approved content off the screen unreviewed); they add a new one and an admin removes the old one.

**Prayer times.** Off by default. Tick *Show prayer times on the screens* in *Settings → Prayer times*; the location is already Peshawar (choose another city or type latitude and longitude if needed). The times are calculated on the board itself (University of Islamic Sciences, Karachi method; Hanafi or standard Asr), so no internet is needed. You can set a fixed jamaat time for any prayer; it is shown instead of the calculated time. On Fridays Zuhr is shown as Jumu'ah. The next prayer is highlighted.

**Islamic date and Ramadan.** On by default (*Settings → Islamic date and Ramadan*). The header shows the Islamic date from the browser's Umm al-Qura calendar, moved by a correction of -2 to +2 days to match Pakistan's moon sighting: compare it with a Pakistani calendar after installing, and again when Ramadan, Eid and Muharram are announced. In Ramadan a slide shows the next sehri (ends at the calculated start of Fajr, never a jamaat time) and iftar (Maghrib) for the prayer location, each only on days that are in Ramadan. It works offline.

**Weather and air quality.** On by default (*Settings → Weather and air quality*). Every 30 minutes the server fetches the temperature and the US AQI for the prayer location from [Open-Meteo](https://open-meteo.com) (free, no key, CC BY 4.0, credited on screen) into `weather.json`. The header shows them; both the server and the screen hide them once they are 3 hours old, so a board without internet shows nothing rather than old air. When the AQI is above 150 or the day reaches 40 °C, an advice slide joins the rotation. The AQI is Open-Meteo's model estimate, not a station reading.

**More than one screen.** In *Settings → Screens*, name your screens (for example `library, cs-block`). Each item then has a *Show on* choice: all screens, or only some. A screen with a name opens `/display?screen=<name>`; a screen without one shows only items meant for all screens.

**Student cards.** Off by default; turn it on in *Student cards → Card settings*. A student enrols once at a staff computer: they type their own roll number and CMS password, tick the consent box, and the board checks both with the college CMS before storing the password encrypted. After that, tapping their card at the board shows their name, attendance in every current course (the percentage; below 75%, how many classes in a row they must attend to get back to it; and "absent the last N classes" after 2 or more absences in a row; never how many they "can miss"), CGPA and latest SGPA, credit hours done out of the degree's total and this term's credit hours (the courses of the term without an SGPA yet, on the *Results* page), courses to repeat (a course whose last final grade is F, read from the *Final Grade* column; a term without an SGPA yet is skipped), fee status (due date only, never amounts), an attendance fine (yes or no and which courses, never the amount), scholarship, registration status, their latest requests and unread CMS notifications for the number of seconds set (15 by default). Students can choose to hide the grade lines. Until a card is linked to them, the student types their roll number on a keyboard plugged into the board and presses Enter: a USB card reader types its card number the same way. To link a card, fill *Card number* in step 2 of *Enrol a student*, or press *Link card* next to the student under *Students*; tap the card on a USB reader at the staff computer, or type the number printed on the card. With only one reader, plugged into the board: press *Use the board's reader* next to the field, then tap the card at the board within a minute. The board says "Card read for the office" and the number fills in on the staff computer. This works with taps switched off too, and also under *Card handed back*. Only a card the reader typed is taken, and only one per press. From then on only the card works, not the roll number. When a student leaves and hands their card back, open *Card handed back*, tap the card on the reader: the panel shows whose it is, and *Deregister card* removes that student (their stored password is deleted) and frees the card for the next student. A lost or stolen card: press *Lost / stolen* next to the student. The card stops working at once, the board tells whoever taps it to hand it in at the office, and each such tap is in the activity log with its time. The student stays enrolled, but nothing (not even their roll number) opens their summary until a new card is linked. If the lost card turns up, link it back to its owner, or free it under *Card handed back*. A removed student's lost card stays blocked (without their roll number). Card numbers are not secret (any NFC phone reads them), so a linked card works only when the USB reader types it: no two keys more than *Reader speed* apart (80 ms by default, *Card settings*; 0 lets typed numbers through). The board's reader leaves at most 4 ms between keys, so 80 ms is plenty. Roll numbers can still be typed. Tapping the card again closes the summary. To test taps away from the board, an admin opens `/display` on their own computer in the browser where they are logged in to the panel, with a USB reader on that computer: a tap there shows the same summary on that screen, and each such tap is in the activity log (*tested a card tap*, with the roll number). Editors and computers not logged in are refused. Without a reader on your computer, press *Show board taps here* under *Student cards → Students*: a view of the board opens in the panel, and each card tapped at the board shows there too, while the page is open. Press *Stop showing board taps* to end it. Meanwhile the board's summary tells the student that staff are viewing it, and the activity log lists each one (*saw a board tap*). Students can't remove themselves at the board: only staff can, at the desk (*Students* → *Remove*, or *Card handed back*). *Students* lists each student's card number, so you can tell the plain white cards apart (a card linked before this was added shows its number after its next tap; you can search by it too). *Students* also shows taps per day and why taps failed (counts only, no names), free cards (enter the number bought under *Card settings*), a *Download list (CSV)* of who enrolled and agreed when and which staff member was present (no passwords or card numbers) for the college's records, and *A batch graduates*: choose the programme and the year the batch joined (2 digits), and it lists those students before removing them (for roll numbers that match no programme, choose *Other* and type the start of the roll numbers). *Remove students from a list* (also on *Students*) takes an Excel or CSV file, or pasted roll numbers, for students who were struck off or transferred: roll numbers can be in any column, dashes, spaces and case are ignored, and it shows who is enrolled (and who is not) before removing them. Up to 500 rows. *Students* also shows each student's programme, with a programme filter next to the search box, and a yellow note lists students whose roll number matches none of the five programmes (they see no credit hours and no programme notices). A notice can be meant for some programmes (tick them under *More options → Only for students of*): it then leaves the screens and shows only in the tap summary of those programmes' students. The first tap logs in to the CMS as that student and takes 3 to 5 seconds (more when the CMS is busy); the board keeps that CMS session in memory (never on disk) for an hour, so later taps skip the login. So that no student can keep the board and the CMS busy, each student's taps that ask the CMS are limited: 6 in any hour and 20 a day by default (*Card settings → At the board*, 0 = no limit). A tap over a limit is told when to try again (in so many minutes, or tomorrow) and asks nothing of the CMS; *Students* counts it under why taps failed. The board keeps each student's summary in memory for 3 hours (*Card settings → At the board*, 0 to 24 hours, 0 = not kept), so a later tap shows it at once, without asking the CMS and without counting. The summary says when it was read from the CMS ("From the CMS at 10:15"); a change in the CMS shows after those hours. Staff changes to the student or the card (enrol again, lost card, removal) clear it at once, and a restart of the board clears it too. A refusal or error is repeated for 30 seconds only. The counts are kept in memory only, so a restart of the board starts them afresh. Nothing from the CMS is saved on disk. Students whose card has not worked for the days set under *Card settings → Leavers* (180 by default, 0 = never) are removed automatically while taps are switched on, and the activity log says so; the board never removes more than half of them at once, in case its clock is wrong; the panel then says how many it kept. If a student changes their CMS password, their next tap asks them to enrol again; the board does not retry, so the CMS can't lock their account. Set the total credit hours of each degree (BSCS, BSSE, BSAI, MS CS, PhD) under *Card settings → What the summary shows*; leave a box empty and that programme's students see no credit hours line. A student's programme is read from the start of their roll number, dashes ignored (MS-CS-… and MSCS-… are both MS CS; PhD-… is PhD). Students with a CGPA below 2.00 see a probation warning (the college's line, confirmed 2026-12-08).

Content guidelines:
- **Video:** MP4 encoded as H.264, 1080p or lower, up to 200 MB. Videos play muted and then move to the next slide. Video is not converted on the Pi, so export it in this format from your phone or editor. The upload is refused, with what to do, if the MP4 is HEVC/H.265 (iPhone "High Efficiency", which the screen can't play) or larger than 1920x1080 (which it can't play smoothly). WebM files are not checked.
- **PDF:** up to 20 MB. The first 10 pages become slides.
- **Images:** JPG, PNG, WEBP or GIF, up to 20 MB. Landscape 16:9 fits best. Large photos are shrunk to 1920 pixels in the browser before upload, which saves space and loads faster on the Pi (GIFs are left as they are).

## Raspberry Pi setup

Assumes Raspberry Pi OS (64-bit, with desktop), a Pi 4 or Pi 5, and a 1080p TV. Use the current release (Trixie); Bookworm also works. Flash it with Raspberry Pi Imager and turn on SSH in Imager's settings.

1. From this PC, copy the app over: `bash deploy/push.sh <user>@<pi-address>`
2. With a USB SSD for the data (recommended, see "Power-cut hardening", step 3): on the Pi, run `bash /data/notice-board/app/deploy/setup-ssd.sh /dev/sda` first.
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
- Turns on the network watchdog, which reconnects the network, and if needed restarts the Pi, when the router stops answering ("Network watchdog").
- Turns Wi-Fi power saving off, for every Wi-Fi network ("Networks and eduroam").
- Closes port 111: `rpcbind` comes with Pi OS and answers every device on the network ("Security notes").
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

To update the app later, run `bash deploy/push.sh <user>@<pi-address>` again. The upload goes into a new folder that then replaces the old one, so a power cut during the copy cannot leave a half-updated app. If the power goes in the split second between the two renames, the service puts the previous version (`app.old`) back before it starts (`ExecStartPre` in `deploy/notice-board.service`). On a board set up before 2026-12-10, install that unit once: `sed "s/__USER__/$USER/" /data/notice-board/app/deploy/notice-board.service | sudo tee /etc/systemd/system/notice-board.service.new >/dev/null && sudo mv /etc/systemd/system/notice-board.service.new /etc/systemd/system/notice-board.service && sudo systemctl daemon-reload`. After the restart it waits up to 30 seconds for the board to answer. If it doesn't, the previous version is put back and restarted, the failed one is kept in `/data/notice-board/app.failed`, the last log lines are shown, and the script ends with an error. `push.sh` needs a computer on the same network as the Pi. To update from anywhere, see "Updates from GitHub" below.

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
- **Update Pi OS:** installs every Pi OS update (`apt-get full-upgrade`: Chromium, the system, kernel, firmware), then starts the GitHub update check. See "Pi OS updates". Refused while the read-only root is on, with less than 1 GB free on the SD card, and while an update runs; *Reboot the board* waits for it too.
- **Restart the app:** the server stops, and systemd starts it again within seconds.
- **Reboot the board:** restarts the Pi; it is back in about a minute. At most 3 reboots an hour, counted in *Activity*, so a stolen login can't keep the board rebooting.

The buttons work only on the board itself (the `notice-board` service on a Pi), not on a PC. Nothing typed in the panel reaches a command: each button runs one fixed command (`boardctl.py`). There is no Shutdown button: a shut-down Pi stays off until someone presses its button or unplugs it, and the board is built to be unplugged. There is no "run a script" button either: it would give every admin login the whole Pi. For anything else, use Pi Connect's Remote shell.

Reboot, the update check and the Pi OS update need sudo rules for exactly `systemctl reboot`, `systemctl --no-block start notice-board-update.service` and `systemctl --no-block start notice-board-os-update.service` (and the office PC backup one for `notice-board-wifi-export`, see "Office PC"). The Pi OS update also needs its service (`deploy/notice-board-os-update.service`) and a root-owned copy of `deploy/os-update.sh` in `/usr/local/sbin`: a root service must not run a file that updates can change. `setup-pi.sh` installs all of it. On a board set up before the button was added (2026-12-09), run this in a Remote shell after the update that brought the button (it asks for the password):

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

Two GitHub rulesets (repository **Settings** > **Rules** > **Rulesets**) guard the branches. Only the repository owner can update `live`. Changes to `master` need a pull request approved by the owner, who is the code owner of every file (`.github/CODEOWNERS`). A new commit after an approval cancels it, and someone other than the last person to push must approve. The tests must also pass: GitHub Actions runs them and ShellCheck on the deploy scripts for every pull request (the check `tests`, `.github/workflows/tests.yml`). Every night it also runs the power-cut test (`tests/powercut.py`, `.github/workflows/powercut.yml`); GitHub emails the owner when it fails. The workflows use each GitHub Action at a fixed commit, not a tag its owner could move; Dependabot opens a pull request when one needs an update. CodeQL (GitHub's code scanning, default setup) checks the Python, JavaScript and workflows on every pull request and weekly; its alerts are under the repository's **Security** tab. Secret scanning and push protection are on, so GitHub refuses a push that contains a known kind of key or token. Nobody can force-push or delete either branch. The owner (the repository's admin role) may bypass both rules, so the owner can still push directly. Collaborators work on their own branch or fork and open a pull request to `master`; the owner reviews and merges it, then moves `live`. The guide for collaborators is `docs/collaborators/Collaborator Guide.pdf` (made from `collaborator-guide.html` in the same folder).

To turn it on, run this on the Pi as `rpi5`, in Pi Connect's Remote shell or over SSH:

1. `bash /data/notice-board/app/deploy/setup-updates.sh OWNER/REPO` (the repository's name on GitHub). The first run makes the key and shows it. `live` must already contain these scripts: the first check installs it, replacing whatever `push.sh` copied.
2. In GitHub, open the repository > **Settings** > **Deploy keys** > **Add deploy key**. Paste the key and leave **Allow write access** off.
3. Run the same command again. It checks that the Pi can read the repository and that `live` exists, installs `live` if it is not running yet, then asks for the `sudo` password to install the timer (`notice-board-update.timer`).

The control panel warns admins when the newest version did not start, and when the board has not reached GitHub for a day (no internet, or a network that blocks port 443). `check-pi.sh` shows whether updates are on and whether the last check worked. The log is in `journalctl -u notice-board-update`. A version copied with `push.sh` stays on the board until `live` moves again. `setup-updates.sh --off` turns updates off. A board rebuilt from the office PC's copy gets its update key back and turns updates on by itself. After rebuilding from a plain zip, run `setup-updates.sh` again and add the new key in GitHub.

### Pi OS updates

The board never updates Pi OS by itself. A power cut in the middle of an update can leave the system half-installed, with nobody there to notice. So Chromium and the system get security fixes only when someone installs them. `check-pi.sh` warns when the last update is more than 45 days old.

**From the control panel** (once a month): *Board control → Update Pi OS*. Press it when the power is steady, not just before load-shedding. It runs as its own service (`notice-board-os-update`), so closing the panel does not stop it; the page shows its progress and log, with errors in red, and keeps the last run's log and result, also after a reboot (read from the journal). A run cut short, by a power cut for example, shows as stopped with an error. The first run on the installed board took under 2 minutes for 24 packages. It answers yes for you (the steps below let you read the list first) and keeps the board's changed settings files. It starts with `dpkg --configure -a`, which finishes an update that a power cut stopped. While it runs, the network watchdog is paused, so a Wi-Fi drop can't restart the Pi in the middle. When it says done, press *Reboot the board*, then *Run the board check*.

**From a Remote shell or SSH** (the same, by hand):

1. Run `check-pi.sh`. If the read-only root is on, turn it off first ("Power-cut hardening", step 3): with it on, the update is lost at the next reboot. Turn it on again afterwards.
2. Run (it asks for the `sudo` password):

   ```
   sudo apt update
   sudo apt full-upgrade
   ```

   Read the list before you answer `Y`. It needs internet and takes 5 to 20 minutes. **Keep the Remote shell open until the prompt comes back:** closing it stops the update halfway.
3. `sudo reboot`. Then run `check-pi.sh` again and look at the screen.

If the update was stopped halfway (power cut, closed shell), run `sudo dpkg --configure -a`, then step 2 again.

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

A board rebuilt from the office PC's copy gets the profile back by itself ("If the SD card dies"). To make the profile by hand on a new SD card (it is not in the plain backup zips, because it holds a password). This command matches the profile's settings above but has not been run as written:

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

## Phone notifications

Students can get chosen notices on their phones as normal notifications. It is free, needs no app, has no message limit and keeps no phone numbers. The Pi sends each message through the phone's own push service (Google, Apple, Mozilla or Microsoft), encrypted so the push service can't read it.

- **Staff:** under Notices, Events or Calendar, the phone button next to a live item sends it to every signed-up phone. It asks first, then shows how many phones it reached. While approval is on, only an admin can send. The chat button opens WhatsApp with the text filled in: pick the college's WhatsApp channel, community or group, and press send.
- **Students:** open the sign-up address and tap **Turn on notifications**. *Settings → Phone notifications* shows the address and a QR code; to put the code on the screens, paste the address into a notice's link field. On Android use Chrome. On iPhone (iOS 16.4 or newer) open it in Safari, tap **Share → Add to Home Screen**, then open it from the new icon and turn notifications on there. The page also lists recently sent notices.

**Setting it up (once).** Phones only allow notifications from a site with a real certificate, so the sign-up page needs a fixed public `https://` address:

1. Get a name, for example `notices.icp.edu.pk`, from college IT. The college domain is already on Cloudflare, so IT can make a free Cloudflare Tunnel: `cloudflared` on the Pi connects out to Cloudflare, so there is no port forwarding. Point the name at `http://localhost:8081`, never at 8080. A reverse proxy run by IT that forwards to the Pi's port 8081 also works, if it passes the public `Host` header on unchanged. Otherwise sign-up is refused as a cross-site request. Cloudflare Tunnel keeps the header by default.
2. On the Pi, run `setup-pi.sh` with your usual options plus `--push-url https://notices.icp.edu.pk`.
3. The Pi needs outbound internet: HTTPS to `fcm.googleapis.com`, `web.push.apple.com`, `*.push.services.mozilla.com` and `*.notify.windows.com`.

Port 8081 answers only `/push/`: the sign-up page, the recently sent notices, and sign-up and sign-off. Nothing of the board or the control panel is reachable through it.

Keep in mind:

- **Never change the address later.** Phones signed up at the old address stop getting messages, and every student has to sign up again.
- The board's signing key is kept in the database, so it is in every backup, and a restored board keeps its subscribers. A board that starts empty makes a new key, and students tap **Turn on notifications** again.
- Phones that signed off are removed at the next send, and so is a phone that fails 5 sends in a row. At most 20,000 phones can sign up, and at most 300 new ones an hour from one address, or from one phone's IPv6 range (so a script needs days, not minutes, to fill the list with made-up phones). A notice meant for some programmes can't be sent to phones: the sign-up page is public.
- Delivery is not guaranteed. A phone that stays off for more than 3 days misses the message, and some Android battery savers delay notifications. For anything critical, also use the screens and WhatsApp.
- To try it on a PC: `PUSH_PORT=8091 python server.py`, then open `http://localhost:8091/push/` in Chrome, which allows notifications on localhost.

## Backup and restore

The daily copies in `backups/` protect against a damaged database, not against a dead SD card or `/data` drive. Ways to keep a copy elsewhere (a USB backup stick protects against a dead card; the office PC, the laptop and Google Drive also against a lost or burnt Pi):

- **USB drive (automatic).** Make a folder named `notice-board-backups` at the top of a USB stick and leave it plugged into the Pi. Every night (and within an hour of plugging it in) the board writes a full backup zip into that folder and keeps the newest 3. *Settings → Backup* shows the newest copy, or why it failed (for example, a full stick). It never writes to a folder on the SD card itself. A FAT32 stick can't hold a file over 4 GB, so with many videos format the stick as exFAT. Avoid NTFS: after a power cut Linux may refuse to write to an NTFS stick until Windows repairs it (`check-pi.sh` warns). This backup stick is a second stick, separate from any drive that holds `/data` (that one is mounted at `/data`, not under `/media`, so it is never used for these copies). A flash stick wears out under a database's constant writes faster than an SSD: if `/data` is on a stick (as on the board today, see "This installation"), replace it with an SSD when one is available.
- **Staff laptop (automatic, Windows).** In *Settings → Backup*, click **Set up laptop backup…** on the laptop that should keep the copies. It downloads `notice-board-laptop-backup.ps1`; right-click it → **Run with PowerShell**. It asks for a folder and how many daily copies to keep (default 5), adds a Windows scheduled task named "Notice board backup", and makes the first copy. From then on, whenever the laptop is on and on the campus network, it takes one copy a day (it tries at logon and every 15 minutes). Each run adds a line to `backup-log.txt` in that folder, and *Settings → Backup* shows when the laptop last took a copy. Old copies are removed only after a new one has downloaded and checked out.
  - **For a copy in the cloud too,** choose a folder inside Google Drive for desktop (e.g. `G:\My Drive\Notice board backups`). Drive for desktop then uploads each copy; the board itself needs no internet and no Google account. Each copy holds all videos, so keep the number of copies small on a 15 GB free Drive.
  - The script holds a key that can download everything on the board (content and accounts), so keep it on that laptop only. Clicking **Set up laptop backup…** again makes a new key and stops the old one; **Turn off laptop backup** stops it entirely. To remove it from the laptop, delete the task in Task Scheduler.
  - With `--admin-allow`, the laptop's address must be in the allowed range. With `--https`, the laptop only accepts the board's own certificate, so a device pretending to be the board gets nothing. Without `--https`, the key and the backup cross the network unencrypted.
- **Office PC (automatic, Ubuntu; with the keys).** For a PC that stays on in a locked office, such as the department's NUC. It keeps a full copy every day *with the board's keys* (student cards, Google Drive sign-in, HTTPS certificate, GitHub update key), so `recover.sh` rebuilds everything from one copy and one password ("If the SD card dies").
  1. In *Settings → Backup*, click **Set up office PC backup…**. The first time, the board shows the **office PC backup password**: write it down and keep it off the board, for example in the college safe. Without it nobody can open the copies, not even that PC. If the message got lost, click the button again: the password shows again until the PC has taken its first copy, never after.
  2. Copy the downloaded `notice-board-pc-setup.sh` to the PC (USB stick), open a terminal there and run `bash notice-board-pc-setup.sh`. It asks for that PC's password once (sudo), stops the PC from sleeping, and makes the first copy. Copies go to `~/notice-board-backups` (newest 14 kept, with `recover.sh` beside them); `bash notice-board-pc-setup.sh --folder /path --keep 30` changes that.
  3. In the PC's BIOS, set "Power on after AC loss", so it starts again after a power cut. Nobody needs to log in: the copies run by themselves (cron, every hour; one copy a day).
  - The board encrypts each copy (gpg, AES-256) before it leaves the board. The PC can't open its copies, and its key downloads nothing else.
  - **The copy also holds the Pi's Wi-Fi networks, eduroam with its password,** so a board rebuilt on campus joins eduroam before setup downloads its packages. NetworkManager keeps these readable only by root: `setup-pi.sh` installs a root-owned helper (`deploy/wifi-export.sh` as `/usr/local/sbin/notice-board-wifi-export`) and a sudo rule for exactly it. On a board set up before 2026-12-10, run the Board control command again ("Board control"); until then the copies have no Wi-Fi networks. A CA certificate file that a profile names (once IT gives one for eduroam) is not included: copy it back by hand.
  - **The PC finds the board by itself.** The board's address changes with the network (DHCP). When the board stops answering at its last address, the PC looks for it by its name on the network and then through the PC's own network (the 254 addresses next to its own). It takes only the device that shows the board's own HTTPS certificate, so another device can't pose as the board. The log says "The board moved: found it at …". This needs the board's `--https`. On a campus network that keeps Wi-Fi devices apart, the PC may not reach the board at all: test it there before relying on it.
  - **Office PC address** (optional, *Settings → Backup*): the board doesn't need it. Once you know the PC's address (each copy shows the address it came from), entering it makes the PC's key work only from there. Leave it empty if the PC gets its address by DHCP, or ask IT for a fixed one.
  - *Settings → Backup* shows the newest copy, and a warning appears when the PC has taken none for 3 days. `backup-log.txt` in the copies folder says why. To stop: `python3 ~/.local/share/notice-board-backup/pc-backup.py --uninstall` on the PC, and **Turn off office PC backup** in the panel (the copies stay). Setting up again keeps the same password. Each copy holds the password too (inside the encryption), so a board rebuilt from it keeps making copies. A board rebuilt from a plain zip has no password: the panel says so; set up again. A lost password: delete `/data/notice-board/pc-backup.pass` on the board and set up again (a new password is shown; old copies still need the old one).
- **Google Drive (automatic, from the Pi).** See "Google Drive backup" below.
- **By hand.** Use **Settings → Download backup** after big changes and keep the zip on another computer.

All these zips are the same: the database (`app.db`), every uploaded file (`media/`), a copy of the app (`app/`) and the Pi's setup options (`conf/`). The last two are for rebuilding a new SD card (next section); restoring in the control panel ignores them. The board's keys (HTTPS key, student-card key, Drive sign-in, GitHub update key) are never in these zips: only the office PC's copy has them, encrypted.

To restore, use **Settings → Restore from backup…** and choose the zip. It replaces all content. The user accounts and passwords become the ones in use when the backup was made, and everyone is logged out. The laptop and office PC backup keys stay as they are on this board: a key you turned off (a lost laptop) does not come back with an older zip. A backup from an older version of the app is upgraded automatically; its single admin password becomes the account `admin`. The zip is checked first (only a notice board database and media files are accepted, and each file must be what its name says), so a wrong or damaged file changes nothing.

If the control panel can't be reached, restore by hand on the Pi:

```
sudo systemctl stop notice-board
cd /data/notice-board/data
rm -f app.db app.db-wal app.db-shm
unzip -o ~/notice-board-backup-YYYY-MM-DD.zip
sudo systemctl start notice-board
```

If the database is damaged and no good daily copy exists, the board starts empty and the control panel asks for a new admin account, with the setup code: on the Pi, `cat /data/notice-board/data/setup-code`. A backup without any account is refused by *Restore*.

### Google Drive backup

Every night the board uploads the same full backup zip to Google Drive with `rclone`, encrypted on the Pi first, and keeps the newest 7. The oldest is deleted just before the upload, so a Drive that holds 7 copies but not 8 never stays full. Deleted copies skip Drive's Trash (trashed files still count against the 15 GB for 30 days): they are gone for good. Boards before 2026-12-10 sent them to the Trash: empty it once in Google Drive. It needs internet on the Pi, not on any staff computer.

- **Use a Google account made only for the backups**, not anyone's personal one. The board only gets access to the files it makes itself (`drive.file`), not the rest of that Drive.
- **Ask IT or the administration first:** the zips hold the staff accounts (password hashes) and student-service entries.
- **Set it up:**
  1. On the Pi, install `rclone`: `setup-pi.sh` installs it, or run `sudo apt install rclone`. With the read-only root on, turn it off first.
  2. In Pi Connect's **Remote shell**, run `bash /data/notice-board/app/deploy/setup-cloud-backup.sh`. Keep the shell open.
  3. Open **Screen sharing**: a Google sign-in window is on the board. Sign in with the backup account and allow access.
  4. Back in the shell, the script uploads a test file and shows an **encryption password once**. Write it down and keep it off the Pi, for example in the college safe. Without it nobody can open the backups. With it, the Google sign-in is not needed to open a downloaded copy.
- **If Google refuses the sign-in with `Error 403: rate_limit_exceeded`:** rclone's built-in sign-in app is shared by every rclone user, and Google limits it. Make the college's own app once, signed in as the backup account:
  1. In [Google Cloud Console](https://console.cloud.google.com/), make a project, then turn on the **Google Drive API** (APIs & Services > Library).
  2. Under **OAuth consent screen**, choose *External*, fill in the app name and email, and **publish the app** (In production). An app left in *Testing* signs the board out after 7 days. The board asks only for `drive.file`, so Google does not need to review it.
  3. Under **Credentials**, create an **OAuth client ID** of type *Desktop app*. Keep its client ID and client secret off the board's backups and out of git.
  4. In the Remote shell, start the line with a space (so the shell history skips it) and put both first: ` NB_DRIVE_CLIENT_ID=... NB_DRIVE_CLIENT_SECRET=... bash /data/notice-board/app/deploy/setup-cloud-backup.sh`. Then go on from step 3 above.

  The app is kept in `rclone.conf`: signing in again later uses it without typing them again. A new ID needs its secret too, or nothing is changed. Google lets each sign-in app see only the files it made itself: a board that switches to its own app on the same Google account no longer sees, or deletes, the copies made before. Delete those in Google Drive by hand once the new copies are there.
- *Settings → Backup* shows the newest copy in Drive, and a warning appears in the control panel when an upload fails, e.g. no internet, or access was removed in the Google account.
- **After a power cut the board waits for network time** (at most 15 minutes) before the first upload. The clock can be an hour behind until then, and Google refuses the upload with `Invalid Credentials`.
- **Once a week the board checks that the newest copy can be restored.** It downloads the copy, decrypts it and checks it as a restore would (every file's checksum, the database, the app for `recover.sh`), without changing anything. This downloads one full copy a week. A copy that fails gives admins a warning until a later check passes; it is checked again the next day. No internet is not a failure: the board tries again the next hour. *Settings → Backup* shows the last check.
- **The student-card key goes to Drive too** (since 2026-12-10), encrypted the same way, as `cms-key-<12 letters>.key`. It locks the students' stored CMS passwords and card numbers. Without it, a rebuilt board asks every student to enrol again. It is never in a plain backup zip (those also go to USB sticks and laptops; the office PC's copy is encrypted) and the board never deletes it from Drive. A new key (a rebuilt board) is uploaded beside the old one. Anyone with the Drive account and the encryption password can open every stored CMS password: keep both safe.
- The Google token and the password are in `/data/notice-board/rclone.conf`, readable only by the board's user. They are never put in a plain backup zip, only in the office PC's encrypted copy. Run the script again to sign in again; the encryption password stays the same. `setup-cloud-backup.sh --off` stops the uploads.
- **Each copy holds all videos.** A free Drive has 15 GB, so with many videos the uploads will fail once Drive is full: delete old videos, or use a larger Drive.
- **To open a copy** on any computer with [rclone](https://rclone.org):
  1. In drive.google.com, open **My Drive → notice-board-backups** and download a file, e.g. `notice-board-backup-2026-12-07.zip.bin`, into an empty folder such as `C:\nb-restore`.
  2. Run:
     ```
     rclone config create nb-open crypt remote=C:\nb-restore filename_encryption=off directory_name_encryption=false password=THE-PASSWORD --obscure
     rclone copy nb-open: C:\nb-restore\opened
     ```
  3. `C:\nb-restore\opened` now holds the normal zip. Restore it as above, or use it with `recover.sh` on a new SD card.
- **To put the student-card key back** on a rebuilt board (do it before anyone enrols there: students enrolled on the new board must enrol again afterwards):
  1. Download the `cms-key-….key.bin` file into `C:\nb-restore` too and open it as above. If Drive holds several, take the newest one dated before the board was lost.
  2. Copy the opened file to the Pi (USB stick, or `scp`), then on the Pi run:
     ```
     install -m 600 cms-key-XXXXXXXXXXXX.key /data/notice-board/data/cms.key
     sudo -n systemctl restart notice-board
     ```
  3. Delete the copies on the laptop and the USB stick. In *Student cards → Students*, students show *Active* again; cards and stored passwords work without enrolling. A student still shown *Enrol again* was enrolled under another key.

## If the SD card dies

Docker is not used: the app needs nothing but Python, and most of what makes a Pi a notice board (kiosk browser, auto-login, watchdog, screen settings) lives outside any container. What a dead card needs is a fast rebuild, and the USB backup stick already holds everything for one: the newest content, a copy of the app, the setup options and `recover.sh`.

**Rebuild from the office PC's copy (everything, keys included):**

1. Flash a new card as in step 1 below, start the Pi and wait for the desktop.
2. Copy the office PC's `notice-board-backups` folder (or just its newest `.zip.gpg` and `recover.sh`) to a USB stick and plug it into the Pi.
3. Open a terminal and run: `bash /media/$USER/*/notice-board-backups/recover.sh`. Type the office PC backup password when asked, and the Pi's password for setup.
4. `sudo reboot`

If the new card has no `gpg` and no internet, `recover.sh` says so: open the copy on the office PC instead (`gpg -d notice-board-backup-….zip.gpg > backup.zip`), copy `backup.zip` to the stick and run `bash recover.sh /path/to/backup.zip`. It still has the keys: delete it afterwards.

Content, accounts, students and their cards, the Wi-Fi networks (eduroam too: put back first, so setup can download on campus), the Google Drive backup, the HTTPS certificate (browsers, the laptop and the office PC keep trusting the board) and updates from GitHub all come back, and so does the office PC backup (its password is in the copy). Pi Connect needs signing in again. On campus, the new card joins eduroam by itself while recover.sh runs. With the board's `nb-data` stick or SSD plugged in, `recover.sh` uses that instead and opens no copy: then join eduroam from the desktop's network menu first, because the Wi-Fi networks don't come back that way. If GitHub can't be reached yet, updates start by themselves once the board is online.

**Rebuild from the USB backup stick (about 15 minutes, no PC needed for the app):**

1. Flash a new card with Raspberry Pi Imager: Raspberry Pi OS (64-bit, with desktop). In Imager's settings use the **same user name and hostname** as before, and turn on SSH (and Wi-Fi, if used).
2. Put the card in the Pi, plug in the backup stick, power on and wait for the desktop.
3. Open a terminal and run: `bash /media/$USER/*/notice-board-backups/recover.sh`
4. `sudo reboot`
5. With student cards in use: put the student-card key back from Google Drive ("To put the student-card key back" under the Drive backup), so students don't enrol again.

`recover.sh` takes the newest zip on the stick, checks it, puts the content in place, installs the app and runs `setup-pi.sh` with the options the board had. To use another zip (an older one, or a download from *Settings → Download backup* copied to the Pi), give its path: `bash recover.sh /path/to/notice-board-backup-YYYY-MM-DD.zip`. Setup options given after it (for example a new `--admin-allow`) replace the saved ones, and the saved `server.conf` / `screen.conf` are then not copied back. On a Pi that still has content, that content is moved to `/data/notice-board/data.before-recover-<time>`, not deleted; delete it once the board looks right, as each copy takes the full size of the content.

Only zips made by this version or later contain the app. After updating the app, leave the stick in for an hour (or one night) before relying on it.

**With `/data` on a USB SSD** (`setup-ssd.sh`), the content survives a dead SD card, and it is newer than any zip.
- Do the same rebuild with the SSD plugged in. `recover.sh` finds the SSD by its label, mounts it at `/data` again, and runs `setup-pi.sh` with the saved options.
- No zip is used. Content, logins and the HTTPS certificate stay as they were.
- Updates from GitHub start again by themselves. The Wi-Fi networks don't come back: on campus, join eduroam from the desktop's network menu before you run `recover.sh`.
- Naming a zip (`bash recover.sh /path/to/the.zip`) restores that zip instead.
- Without the backup stick, `recover.sh` is also on the SSD: `bash /media/$USER/nb-data/notice-board/app/deploy/recover.sh`.

**Extra screens** have no backup of their own. Use the main board's stick or zip and give the screen's options: `bash recover.sh --screen-only http://<main-pi-address>:8080` (plus `--rotate` / `--screen-name` as before). Only the app is installed.

**After a rebuild:**
- From a USB stick or laptop zip, with `--https`, the certificate is new, so each browser shows the warning once more, and the laptop and office PC backups stop with "the board's certificate changed" in their logs: click **Set up laptop backup…** / **Set up office PC backup…** again and run the new script there. A rebuild from the office PC's copy keeps the certificate.
- A copy from the laptop rebuilds the board too: copy the zip to the Pi and run `bash recover.sh /path/to/the.zip` (recover.sh is inside the zip's `app/deploy/`, or on the stick).
- The read-only overlay (see "Power-cut hardening") is not restored: turn it on again. After a rebuild from a zip, `/data` is on the SD card again: run `setup-ssd.sh` to move it to an SSD.
- A new Pi (not just a new card) has a new network address, unless the DHCP reservation is moved to it. Extra screens look for the old address.

**Faster still: a spare card.** Keep a second card that is already a working board, labelled and stored near the Pi. Make it once with the rebuild steps above (on the same Pi, or any Pi), and test it. When the card in use dies, swap in the spare, then run step 3 again to load the newest content. This also proves the stick works before you need it.

## This installation

The board as it was set up on 2026-12-07 (update this section when it changes):

- **Hardware:** Raspberry Pi 5 with its built-in clock (fit the RTC battery), no fan. It runs at about 65-75 °C, and at 84 °C and throttled while a Pi Connect screen-sharing session is open or under full load: the official Active Cooler is recommended.
- **Power supply:** since 2026-12-09 a stronger USB-C supply. On the official 27 W supply the Pi switched itself off twice under full load. The new supply held the same load (all four cores, lowest 5.02 V, no under-voltage). Both supplies read 900 mA at boot, not 5000 mA, with no USB-PD offers, so `check-pi.sh` warns about the power supply. Because of that reading the USB ports get 600 mA in total: enough for the flash stick and the card reader. Two supplies reading the same points to the Pi's USB-C socket or the cable.
- **TV:** tested on 2026-12-09 on a 4K Sony TV at home, on HDMI 0 (next to the power socket). `kiosk.sh` picked 1080p at 60 Hz, as the campus 1080p TV will get, and the screen used about 4% CPU. Switching HDMI off and on, and HDMI-CEC standby and wake (`/dev/cec0`), worked when run by hand. Not yet tested: a whole night with *Screen off at* / *Screen on at*, and the campus TV.
- **OS:** Raspberry Pi OS 64-bit (Trixie, Debian 13), Python 3.13, user `rpi5`, hostname `rpi5`.
- **Storage:** `/data` is on a 14 GB SanDisk Ultra USB flash stick (ext4, label `nb-data`, made by `setup-ssd.sh`). A flash stick is a stopgap until an SSD is available. The old SD-card copy is still at `/data-before-ssd`.
- **Read-only root:** off. It was turned on and then turned off on purpose ("Power-cut hardening", step 3 describes how to turn it on again, with `recurse=0`).
- **Setup options:** `--https` (control panel at `https://<pi-address>:8443/admin`). No `--admin-allow` yet: ask IT for the staff PCs' address range. No `--push-url` yet: phone notifications wait for a public address from IT.
- **Backups:** daily database copies on the board, and the nightly encrypted Google Drive backup. No USB backup stick and no laptop backup. The Drive encryption password is written down and kept off the board (confirmed 2026-12-07).
- **Remote access:** Raspberry Pi Connect is signed in (Remote shell and Screen sharing). `admin-window` is installed. Screen sharing types with the US keyboard layout (see "Troubleshooting").
- **Networks:** the home Wi-Fi it was set up on, and the `eduroam` profile for campus ("Networks and eduroam"). The profile uses a staff member's personal eduroam login, not an account made for the board: replace it with a board account from IT when possible.
- **sudo:** the user `rpi5` needs a password for `sudo`, except for the clock helper, `systemctl restart notice-board`, and the Board control rules for reboot, the update check and Update Pi OS (all added 2026-12-09, with the Pi OS update's service and root-owned script). For other root work, type the password in Pi Connect's Remote shell.
- **Content:** one admin account. Built-in sample items (made by `sample`) and demo content (made by `demo`, removable with `demo-data.py --remove`) are on the board until staff replace them.
- **Student cards:** on since 2026-12-08, with the USB reader (`ffff:0035` "IC Reader") on the Pi and *Reader speed* 80 ms. A few test students are enrolled. As a precaution, plug the reader in or out only while the Pi is off: once, moving it while the Pi ran was followed by the Pi dropping off the network (cause unknown).
- **Updates from GitHub:** on since 2026-12-08, following `live` of `wds-icp/digital-notice-board` (moved from `mansoornasir/notifications-panel` on 2026-12-10; the deploy key does not follow GitHub's redirect, so `update.conf` on the board was changed to the new address. A board recovered from a copy made before then checks the old address: run `setup-updates.sh wds-icp/digital-notice-board` on it) with a read-only deploy key ("notice board" in the repository's Deploy keys). Tested on the home network; not yet on eduroam.
- **System log and network watchdog:** the system log is kept across restarts, and the network watchdog is installed (both since 2026-12-09).
- **Wi-Fi power saving and port 111:** Wi-Fi power saving is off and `rpcbind` (port 111) is masked, both since 2026-12-09. Pi OS was last updated on 2026-12-09, with *Update Pi OS* in the panel (24 packages: glibc 2.41-12+rpt2+deb13u6, OpenSSL 3.5.10, ffmpeg, Wi-Fi firmware), then rebooted from the panel.
- **Not switched on:** phone notifications, prayer times, night sleep hours.

## Troubleshooting

- **Pi Connect screen sharing types Urdu (or another language) letters.** Screen sharing takes its keyboard layout from `/etc/default/keyboard`, not from your computer. Set `XKBLAYOUT="us"` there, then restart it: `sudo sed -i 's/^XKBLAYOUT=.*/XKBLAYOUT="us"/' /etc/default/keyboard && systemctl --user restart rpi-connect-wayvnc`. Reconnect the screen share.
- **`admin-window` closes when the Remote shell closes.** Make sure the Pi has the current app (`push.sh`): the current `admin-window` runs as its own user service. "The control panel window may already be open" means it is: `systemctl --user stop nb-admin-window` closes it.
- **A script on the Pi fails with `set: -: invalid option` or `$'\r': command not found`.** It has Windows line endings. `.gitattributes` keeps `*.sh` as LF in git, but a Windows editor can still write CRLF into the working copy. Check with `git ls-files --eol` before `push.sh`, and fix with `rm <file> && git checkout -- <file>` (git then writes it with LF).
- **Changes are gone after a reboot.** The read-only root is on: only `/data` keeps changes. Run `check-pi.sh`; if it says `/data` is covered by the overlay, `recurse=0` is missing ("Power-cut hardening", step 3).
- **The Pi restarted or lost the network, and you want to know why.** The Activity log shows *restarted the network* and *restarted the Pi* when the network watchdog acted. `journalctl -b -1 -n 200` shows the end of the run before the last restart. This needs the system log kept across restarts: `setup-pi.sh` does that. On a board set up before 2026-12-09, run once in Pi Connect's Remote shell (it asks for the `sudo` password):

  ```
  sudo mkdir -p /etc/systemd/journald.conf.d
  printf '[Journal]\nStorage=persistent\nSystemMaxUse=64M\nSyncIntervalSec=60\n' | sudo tee /etc/systemd/journald.conf.d/90-notice-board.conf
  sudo systemctl restart systemd-journald
  sudo journalctl --flush
  ```
- **The board shows nothing new and the panel is unreachable.** Over Pi Connect's Remote shell: `systemctl status notice-board`, `journalctl -u notice-board -n 50`, and `bash /data/notice-board/app/deploy/check-pi.sh`.
- **"Google Drive backup failed" in the panel.** The message after the colon says why: no internet, access removed in the Google account (run `setup-cloud-backup.sh` again to sign in), or Drive full. The board tries again every hour; after a failed upload it waits 6 hours, so a full Drive doesn't make it write the whole zip to the stick every hour. A failed USB copy (for example over 4 GB on a FAT32 stick) waits 6 hours the same way; a different stick is tried at once. The Drive zip and the office PC copy are never made at the same time (the second one waits), so the two can't fill the data stick together.
- **"The Google Drive copy … could not be restored" in the panel.** "It cannot be decrypted": the encryption password in `rclone.conf` no longer matches the copies (was `setup-cloud-backup.sh` run with a new password?). Any other fault: the copy was damaged on the way. Tomorrow's copy is new and is checked again; until then, older copies are in Drive. To look yourself, download a copy with rclone ("To open a copy") and restore it on a PC ("Run it on a PC").

## Files

```
server.py   HTTP server, API, uploads, auth
cms.py      student cards: CMS login, reading the student portal, encrypted passwords
boardctl.py Board control: the panel's buttons that restart the screen, the app or the Pi, and run the board check
push.py     phone notifications: web push encryption (RFC 8291), VAPID signing, sending
db.py       SQLite schema and queries, startup cleanup, upgrades older databases
qr.py       QR code maker (SVG)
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

## Security notes

- The control panel is meant for the campus network only. Do not port-forward it to the internet.
- Passwords are stored as scrypt hashes. Sessions use HttpOnly SameSite=Strict cookies (also Secure over HTTPS) and last 7 days.
- After 5 failed logins from one address, that address must wait 15 minutes. After 20 for one user name from addresses that never logged in as that user, the name is locked for such addresses too; a computer that logged in as that user in the last 60 days can still log in, so students failing on purpose can't lock staff out. The count is kept in memory, so restarting the server clears it.
- The first admin account needs the setup code from the Pi (see "Run it on a PC").
- The public display address sends only what is showing now: no scheduled or expired items, and no staff user names.
- *Restore* refuses a backup whose database contains triggers or views, has broken file lists, or has no account.
- Without `--https`, logins cross the network unencrypted, and anyone on the same Wi-Fi could capture them. Use `--https`, `--admin-allow`, or both (see "Raspberry Pi setup").
- Student cards: CMS passwords are encrypted (AES-GCM) with a key kept in `data/cms.key`. No backup zip holds it, so a zip alone reveals no password. The nightly Google Drive backup uploads it, encrypted, beside the zips (since 2026-12-10), so a board rebuilt on a new SD card gets its students back once the key is put back; without the key they enrol again. A card or roll number is checked only when it comes from the board itself (127.0.0.1) or from a computer logged in to the panel as an admin (each such tap is logged), so another computer can't look up a student. It needs `python3-cryptography` (setup-pi.sh installs it).
- Phone notifications: the public port (8081) answers only `/push/`. A phone's sign-up is accepted only if its address belongs to a known push service (Google, Apple, Mozilla, Microsoft), so the Pi never posts to anywhere else, such as the campus network. The board stores no names or numbers, only each browser's push address and keys.
- Port 111 (`rpcbind`, for network drives) comes with Pi OS and answers every device on the network. The board does not use it, so `setup-pi.sh` turns it off. On a board set up before 2026-12-09, run once: `sudo systemctl mask --now rpcbind.socket rpcbind.service`. The ports left open are 22 (SSH), 8080 and 8443 (the board), and 5353 (the `rpi5.local` name).
- Uploads are checked by extension and file signature and get random server-made names. A size cap and a free-space check (500 MB must remain) stop the SD card from filling.
