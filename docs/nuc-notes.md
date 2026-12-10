# Intel NUC as a second machine: notes (not built)

Explored on 2026-12-05. Nothing here is built yet; this records what was found, for when it comes up again.

## The machine

Checked over SSH, read-only (host `qa`, 192.168.18.30 on the home LAN, user `qa`).

| | |
|---|---|
| Model | Intel NUC5i5RYB (2015); BIOS `RYBDWi35.86A.0350` from 2015 |
| CPU | Core i5-5250U, 2 cores / 4 threads, 1.6-2.7 GHz, 15 W; with a fan (42 °C idle) |
| Graphics | Intel HD 6000 (Broadwell): H.264 hardware decode through VA-API, no HEVC/H.265 |
| RAM | 16 GB |
| Storage | Samsung PM991 128 GB NVMe; SMART PASSED, 1% used, 129 unsafe shutdowns |
| Video out | mini-HDMI 1.4 and mini-DisplayPort (1080p60 fine, 4K at 30 Hz at most); no HDMI-CEC |
| Network | Gigabit Ethernet (I218-V), Wi-Fi 7265 |
| Software | Ubuntu 26.04 LTS, kernel 7.0, Python 3.14, Google Chrome, `python3-cryptography`; XFCE + lightdm, GNOME; `labwc` is in apt |

Not yet checked or set up:
- The video decode itself: install `vainfo` and look at `chrome://gpu`.
- Whether the app's tests pass on Python 3.14. A grep found no use of modules removed from Python.
- The watchdog: the `iTCO_wdt` module exists but is not loaded.
- The time zone, which is set to America/Los_Angeles.

Things to know about this machine:
- Another program already uses port 3737. Port 8080 is free.
- The `qa` account has passwordless sudo, and SSH accepts password logins. Change the password, and switch to key-only login, before it goes on the college network.

## What it would and would not fix

- **RAM is not the limit.** The server uses very little memory.
- **Its CPU is about as fast as the Pi 5's.** The gain is that it has a fan and does not throttle; the Pi 5 has no fan and sits at 83-84 °C with the animations.
- **The real gains:**
  - an SSD for the live data, which today sits on the Pi's SD card;
  - steady performance thanks to the fan;
  - H.264 hardware decode.

## Options considered

The user wants to keep the Pi, not replace it.

**Rejected: the NUC as "database only", or for load balancing.**
- The database is SQLite, a file on the same machine as the server. SQLite over the network (NFS/SMB) is unsafe: its file locking breaks and the database can be corrupted.
- A database server (PostgreSQL) would need `db.py` and every query rewritten.
- It would also make the board depend on two machines and the network, which is worse with frequent power cuts.
- There is nothing to load-balance: the heavy work is Chromium drawing the screen, and that has to run on the machine driving the TV.

**Option 1 (recommended; the backup part is built since 2026-12-10, docs/backups.md, "Office PC"): the NUC as a backup copy and spare.**
- The Pi stays the whole board and never depends on the NUC.
- The NUC pulls a backup on a timer (hourly or nightly) onto its SSD, the way `deploy/laptop-backup.ps1` does for a Windows laptop.
- If the Pi's SD card dies, either restore onto a new card with `recover.sh`, or run the board on the NUC from the latest copy.
- Work: a Linux version of the laptop backup script, plus a systemd timer. Small.

**Option 2: the NUC runs the server and data; the Pi only shows the board.**
- Setup: run `setup-pi.sh --screen-only http://<nuc>:8080` on the Pi.
- Gains:
  - the data lives on the SSD;
  - the Pi's SD card is no longer written, so its read-only overlay becomes safe to turn on.
- Costs:
  - Both machines and the network must be up. If the NUC is down, the Pi keeps showing the last notice texts (kept in `localStorage`), but posters, PDFs and videos probably break. How long the browser cache holds them is not verified.
  - **Card taps stop working.** `/api/tap` answers only the board's own machine (loopback), and a screen-only Pi is refused. Allowing the Pi's address with a shared secret is security-sensitive work.
  - The NUC needs a UPS (19 V brick, so an AC UPS) and its BIOS set to "After Power Failure → Power On".

**Not chosen: the NUC replaces the Pi as server and screen.** This is the simplest way to get the SSD and the cooling. The Pi could then become a second, screen-only board. The user prefers to keep the Pi.

## Before any of these

- **BIOS:** set "After Power Failure → Power On". Consider updating the 2015 BIOS.
- **CMOS battery:** check it. It is probably about 10 years old, and if it is dead the clock is wrong after every power cut.
- **Fixed IP:** give the NUC one, because it currently gets its address from DHCP.
- **Porting the setup scripts** (needed if the NUC runs the board or the server):
  - `setup-pi.sh` uses `raspi-config` for auto-login and screen blanking; on Ubuntu that goes through lightdm.
  - `kiosk.sh` expects `chromium`, and this machine has Google Chrome.
  - `recover.sh` calls `setup-pi.sh`, so it breaks on x86 until that script is ported.
  - `check-pi.sh` has Pi-only checks to skip.
- **Moving a live board to another machine:**
  - Copy `data/cms.key` by hand, or put back the copy from Google Drive (docs/backups.md, "To put the student-card key back"). No backup zip includes it, and without it every student must enrol again.
  - Keep `PUSH_URL` the same, and point the tunnel at the new machine.
  - Update `screen.conf` on any screen-only Pi.
