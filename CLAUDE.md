# CLAUDE.md

Guidance for Claude Code sessions working on this repository.

## What this is

A notice board for students of Islamia College Peshawar: a Raspberry Pi 5 shows notices, posters, events, exams, prayer times and more on a TV (`/display`), and staff manage it in a web control panel (`/admin`). Power cuts are frequent at the site, so **surviving a pulled plug with no damage and no manual work is the top requirement** for every change.

Read before changing anything:
1. [README.md](README.md): what the board is, setup in short, backups, updates. The details are in the guides it links: [docs/control-panel.md](docs/control-panel.md) (features), [docs/pi-setup.md](docs/pi-setup.md) (Pi setup, Board control, updates, networks, power cuts, security), [docs/backups.md](docs/backups.md) (backups, recovery), [docs/troubleshooting.md](docs/troubleshooting.md), [docs/this-installation.md](docs/this-installation.md) (the installed board's current state).
2. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): modules, tables, API routes, background threads, frontend, deploy scripts, tests, conventions.
3. [docs/HISTORY.md](docs/HISTORY.md): decisions already made, options rejected (do not re-propose them), open questions.

Other docs: `docs/staff-manual/staff-manual.html` (the full staff manual), `static/admin/guide.html` (short staff guide in the panel), `docs/proposal/`, `docs/card-demo/`, `docs/nuc-notes.md`.

## Hard constraints

- **Python standard library only** (3.11+; the Pi has 3.13) plus plain HTML/CSS/JS. No pip, no npm, no build step, no CDN, no frameworks. Optional Debian packages only: `python3-cryptography`, `poppler-utils`, `rclone`.
- **Never write a file in place.** Write to a temporary name, fsync, rename. SQLite stays WAL + `synchronous=FULL`.
- **A wrong clock must never hide content or delete data** (`clock_ok()` in server.py, `clockOk()` in display.js).
- **Public endpoints leak nothing private:** `/api/display` sends only published, non-programme items and no staff names; scheduled and expired items are left out too, except while the clock looks wrong (then all published items are sent, so the screen is never empty).
- **Render user text with `textContent`**, never `innerHTML`. Use `dir="auto"` for text that may be Urdu.
- **New database columns go in `db.ADDED_COLUMNS`** so old databases and old backup zips are upgraded.
- **Every feature gets a numbered test** in `tests/test_selfcheck.py`, a README or `docs/` guide update, and a staff guide/manual update if staff see it.

## Commands

```
python server.py                        # http://localhost:8080 (PORT=8090 if 8080 is taken; it is on the original dev PC)
python -m unittest discover -s tests    # about a minute; PDF tests need PDFTOPPM / PDFTOTEXT
python tests/powercut.py 200            # power-cut simulation, ~10 min
python tests/powercut.py --pi rpi5@<pi-address> --key ~/.ssh/id_ed25519_pi   # pulled-plug test: the user pulls the plug
bash deploy/push.sh <user>@<pi-address> # deploy to the Pi with automatic rollback
```

`push.sh` copies the **working copy**, uncommitted changes included. Before running it, check `git ls-files --eol`: any `*.sh` with `w/crlf` breaks on the Pi (`set: -: invalid option`); fix it with `rm <file> && git checkout -- <file>`.

GitHub Actions (`.github/workflows/tests.yml`) runs the tests on every pull request and every push to `master`; the `master` ruleset requires the check `tests` to pass. Pin new Actions to a commit with the version in a comment. CodeQL default setup scans pull requests.

## The installed Pi

- Raspberry Pi OS Trixie (Debian 13), user `rpi5`, hostname `rpi5`. The address changes with the network (DHCP); at the developer's home it has been `192.168.18.66`. On campus it uses eduroam and gets a new address: ask the user for it.
- App in `/data/notice-board/app`, data in `/data/notice-board/data`, `/data` on a USB stick (ext4 `nb-data`). Service: `notice-board` (systemd). Logs: `journalctl -u notice-board`.
- SSH from the original dev PC uses a key: `ssh -i ~/.ssh/id_ed25519_pi rpi5@<pi-address>` (no `~/.ssh/config` entry). For `push.sh`, wrap ssh/scp in bash functions that add `-i ~/.ssh/id_ed25519_pi -o BatchMode=yes` and `export -f` them.
- `rpi5` has **no passwordless sudo**, except `sudo -n /usr/bin/systemctl restart notice-board` and the clock helper (plus the Board control rules, added 2026-12-09, for `systemctl reboot`, `systemctl --no-block start notice-board-update.service` and `... notice-board-os-update.service`: docs/pi-setup.md, "Board control"). Never press Update Pi OS or Reboot without the user's OK. For other root work the user either types the password or temporarily adds `/etc/sudoers.d/090_setup`; remove it again when done.
- Verify a deploy by comparing `sha256sum` of the changed files locally and on the Pi, and by `curl -s localhost:8080/api/health` on the Pi.
- `/usr/local/sbin/notice-board-net-watchdog`, `notice-board-set-clock` and `notice-board-os-update` are root-owned copies of `deploy/` scripts: updates do not refresh them; reinstall with `sudo install` (docs/pi-setup.md, "Network watchdog").
- Read-only root is **off**. Do not turn it on without the user asking (docs/pi-setup.md, "Power-cut hardening" step 3; it needs `overlayroot=tmpfs:recurse=0`).
- Remote access for the user is Raspberry Pi Connect. Processes started from Pi Connect's Remote shell die when it closes (use `systemd-run --user`); an SSH test does not reproduce this.

## Sessions not on the original dev PC

- **Cloud sessions (claude.ai/code) and other computers** get only what is in git. The Pi is on a private network: a cloud session cannot SSH to it. Deploy with `push.sh` only from a computer on the same network as the Pi; from anywhere else, deploy by pushing to `live` (only when the user asks).
- The original dev PC also has Claude memory notes under `~/.claude/projects/`. They are not in git. [docs/HISTORY.md](docs/HISTORY.md) is the shared record: add new decisions and open questions there.
- In a Linux sandbox `pdftoppm`/`pdftotext` (poppler-utils) may be missing, so PDF and date sheet tests can fail; that is the environment, not the code.

## Working rules agreed with the user

- **Commit and push only when asked.** Deploy to the Pi only when asked. Pushing to the `live` branch is a deploy: once updates from GitHub are on (docs/pi-setup.md, "Updates from GitHub"), the board installs `live` within 5 minutes. The repository is public (`wds-icp/digital-notice-board`, the Web Developers Society's account, since 2026-12-10); rulesets let only the owner update `live` and require the owner's approval (code owner) on every pull request to `master` (the owner bypasses both; docs/HISTORY.md).
- **Never type passwords, tokens or keys** (SSH, sudo, eduroam, Google, CMS). The user types them. Never print `rclone.conf`, `cms.key`, `pc-backup.pass`, `server.conf` secrets or the eduroam password.
- **No package downloads and no persistent system changes on the dev PC without asking.** Never run `deploy/laptop-backup.ps1` there without `-Run` (without it, it installs a scheduled task).
- **No real personal data:** never store CMS pages or student data on disk, in the repo or in notes. Demo content and screenshots use made-up data.
- **Never commit** a real exam date sheet PDF, the college crest, or `docs/proposal/board.png`. Do not copy the college's official assets from the internet.
- **Never publish OCR or AI-drafted text** taken from letters on the board; staff write notice cards themselves.
- **Do not propose a PIN for student cards** (rejected), and **do not add removal at the board back**: only staff remove students, at the desk. Student cards are on, with the real reader (docs/this-installation.md, "This installation").
- Write user-facing text (panel, display, README, `docs/` guides, manuals) in plain, short English: short sentences, active voice, one term per thing.
- Keep existing code comments; comment only the *why*.

## Rebuilding the staff manual PDF

The manual is HTML (`docs/staff-manual/staff-manual.html`, A4 print CSS). Print it to PDF from Chrome or Edge (Save as PDF, margins default, background graphics on). The screenshots in `docs/staff-manual/img/` were taken from the real panel with demo content.
