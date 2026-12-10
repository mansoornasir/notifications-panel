# Backups and recovery

Where copies of the board go, how to restore one, and how to rebuild a board after its SD card dies. The short version is in the [README](../README.md).

## Backup and restore

The daily copies in `backups/` protect against a damaged database, not against a dead SD card or `/data` drive. Ways to keep a copy elsewhere (a USB backup stick protects against a dead card; the office PC, the laptop and Google Drive also against a lost or burnt Pi):

- **USB drive (automatic).** Make a folder named `notice-board-backups` at the top of a USB stick and leave it plugged into the Pi. Every night (and within an hour of plugging it in) the board writes a full backup zip into that folder and keeps the newest 3. *Settings → Backup* shows the newest copy, or why it failed (for example, a full stick). It never writes to a folder on the SD card itself. A FAT32 stick can't hold a file over 4 GB, so with many videos format the stick as exFAT. Avoid NTFS: after a power cut Linux may refuse to write to an NTFS stick until Windows repairs it (`check-pi.sh` warns). This backup stick is a second stick, separate from any drive that holds `/data` (that one is mounted at `/data`, not under `/media`, so it is never used for these copies). A flash stick wears out under a database's constant writes faster than an SSD: if `/data` is on a stick (as on the board today, see [This installation](this-installation.md#this-installation)), replace it with an SSD when one is available.
- **Staff laptop (automatic, Windows).** In *Settings → Backup*, click **Set up laptop backup…** on the laptop that should keep the copies. It downloads `notice-board-laptop-backup.ps1`; right-click it → **Run with PowerShell**. It asks for a folder and how many daily copies to keep (default 5), adds a Windows scheduled task named "Notice board backup", and makes the first copy. From then on, whenever the laptop is on and on the campus network, it takes one copy a day (it tries at logon and every 15 minutes). Each run adds a line to `backup-log.txt` in that folder, and *Settings → Backup* shows when the laptop last took a copy. Old copies are removed only after a new one has downloaded and checked out.
  - **For a copy in the cloud too,** choose a folder inside Google Drive for desktop (e.g. `G:\My Drive\Notice board backups`). Drive for desktop then uploads each copy; the board itself needs no internet and no Google account. Each copy holds all videos, so keep the number of copies small on a 15 GB free Drive.
  - The script holds a key that can download everything on the board (content and accounts), so keep it on that laptop only. Clicking **Set up laptop backup…** again makes a new key and stops the old one; **Turn off laptop backup** stops it entirely. To remove it from the laptop, delete the task in Task Scheduler.
  - With `--admin-allow`, the laptop's address must be in the allowed range. With `--https`, the laptop only accepts the board's own certificate, so a device pretending to be the board gets nothing. Without `--https`, the key and the backup cross the network unencrypted.
- **Office PC (automatic, Ubuntu; with the keys).** For a PC that stays on in a locked office, such as the department's NUC. It keeps a full copy every day *with the board's keys* (student cards, Google Drive sign-in, HTTPS certificate, GitHub update key), so `recover.sh` rebuilds everything from one copy and one password ([If the SD card dies](#if-the-sd-card-dies)).
  1. In *Settings → Backup*, click **Set up office PC backup…**. The first time, the board shows the **office PC backup password**: write it down and keep it off the board, for example in the college safe. Without it nobody can open the copies, not even that PC. If the message got lost, click the button again: the password shows again until the PC has taken its first copy, never after.
  2. Copy the downloaded `notice-board-pc-setup.sh` to the PC (USB stick), open a terminal there and run `bash notice-board-pc-setup.sh`. It asks for that PC's password once (sudo), stops the PC from sleeping, and makes the first copy. Copies go to `~/notice-board-backups` (newest 14 kept, with `recover.sh` beside them); `bash notice-board-pc-setup.sh --folder /path --keep 30` changes that.
  3. In the PC's BIOS, set "Power on after AC loss", so it starts again after a power cut. Nobody needs to log in: the copies run by themselves (cron, every hour; one copy a day).
  - The board encrypts each copy (gpg, AES-256) before it leaves the board. The PC can't open its copies, and its key downloads nothing else.
  - **The copy also holds the Pi's Wi-Fi networks, eduroam with its password,** so a board rebuilt on campus joins eduroam before setup downloads its packages. NetworkManager keeps these readable only by root: `setup-pi.sh` installs a root-owned helper (`deploy/wifi-export.sh` as `/usr/local/sbin/notice-board-wifi-export`) and a sudo rule for exactly it. On a board set up before 2026-12-10, run the Board control command again ([Board control](pi-setup.md#board-control)); until then the copies have no Wi-Fi networks. A CA certificate file that a profile names (once IT gives one for eduroam) is not included: copy it back by hand.
  - **The PC finds the board by itself.** The board's address changes with the network (DHCP). When the board stops answering at its last address, the PC looks for it by its name on the network and then through the PC's own network (the 254 addresses next to its own). It takes only the device that shows the board's own HTTPS certificate, so another device can't pose as the board. The log says "The board moved: found it at …". This needs the board's `--https`. On a campus network that keeps Wi-Fi devices apart, the PC may not reach the board at all: test it there before relying on it.
  - **Office PC address** (optional, *Settings → Backup*): the board doesn't need it. Once you know the PC's address (each copy shows the address it came from), entering it makes the PC's key work only from there. Leave it empty if the PC gets its address by DHCP, or ask IT for a fixed one.
  - *Settings → Backup* shows the newest copy, and a warning appears when the PC has taken none for 3 days. `backup-log.txt` in the copies folder says why. To stop: `python3 ~/.local/share/notice-board-backup/pc-backup.py --uninstall` on the PC, and **Turn off office PC backup** in the panel (the copies stay). Setting up again keeps the same password. Each copy holds the password too (inside the encryption), so a board rebuilt from it keeps making copies. A board rebuilt from a plain zip has no password: the panel says so; set up again. A lost password: delete `/data/notice-board/pc-backup.pass` on the board and set up again (a new password is shown; old copies still need the old one).
- **Google Drive (automatic, from the Pi).** See [Google Drive backup](#google-drive-backup) below.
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
5. With student cards in use: put the student-card key back from Google Drive ([To put the student-card key back](#google-drive-backup) under the Drive backup), so students don't enrol again.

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
- The read-only overlay (see [Power-cut hardening](pi-setup.md#power-cut-hardening)) is not restored: turn it on again. After a rebuild from a zip, `/data` is on the SD card again: run `setup-ssd.sh` to move it to an SSD.
- A new Pi (not just a new card) has a new network address, unless the DHCP reservation is moved to it. Extra screens look for the old address.

**Faster still: a spare card.** Keep a second card that is already a working board, labelled and stored near the Pi. Make it once with the rebuild steps above (on the same Pi, or any Pi), and test it. When the card in use dies, swap in the spare, then run step 3 again to load the newest content. This also proves the stick works before you need it.
