# Campus Notice Board

A notice board for the students of Islamia College Peshawar. A Raspberry Pi shows notices, posters, PDFs, videos, events, the academic calendar, exam papers, prayer times and more on a TV. Staff manage it in a web control panel. Text can be in English and Urdu.

It is built for frequent power cuts: you can pull the plug at any time, and it starts again by itself with nothing lost.

| Page | Address |
|---|---|
| The TV screen | `http://<pi-address>:8080/display` |
| Control panel | `https://<pi-address>:8443/admin` (or `http://<pi-address>:8080/admin` without `--https`) |

## Run it on a PC

You need Python 3.11 or newer. Nothing else to install: no pip, no npm, no build step. PDF uploads and exam date sheets also need `pdftoppm` and `pdftotext` (poppler-utils).

```
python server.py                        # open http://localhost:8080/admin
PORT=8090 python server.py              # if port 8080 is taken
python -m unittest discover -s tests    # the self-check, about a minute
python tests/powercut.py 200            # kills the server 200 times mid-work, checks nothing is lost (~10 min)
python tests/powercut.py --pi rpi5@<pi-address> --key ~/.ssh/<key>   # pulled-plug test: you pull the Pi's plug 10 times
node tests/soak_display.mjs http://localhost:8080/display 24 soak.csv   # display memory over 24 h (Node 22+, Chrome)
```

The first visit to `/admin` creates the first admin account. From any computer other than the board, it asks for a **setup code**: the server prints it when it starts, and keeps it in `data/setup-code`. Content is stored in `./data/` (or the folder in `DATA_DIR`).

## Set up a board

**You need:** a Raspberry Pi 5 (or Pi 4), a good SD card (A1/A2), the official power supply, a 1080p TV, and a computer on the same network. Recommended: a USB SSD for the content, a small DC mini-UPS (the kind sold for Wi-Fi routers), and a USB stick for backups.

1. **Flash the SD card** with Raspberry Pi Imager: Raspberry Pi OS (64-bit, with desktop). In Imager's settings, set the user name, hostname and Wi-Fi, and turn on SSH.
2. **Copy the app** from your computer: `bash deploy/push.sh <user>@<pi-address>`
3. **Optional, recommended: put the content on a USB SSD.** On the Pi: `bash /data/notice-board/app/deploy/setup-ssd.sh /dev/sda` (find the name with `lsblk`). It erases that disk.
4. **Run the setup** on the Pi, then reboot:
   ```
   bash /data/notice-board/app/deploy/setup-pi.sh --https --admin-allow <staff PCs' address range>
   sudo reboot
   ```
   Ask IT for the staff PCs' range (for example `10.0.5.0/24`). Write down the **setup code** shown at the end. On a Pi 4, use the HDMI port next to the power socket.
5. **Check the time zone:** `timedatectl`. To change it: `sudo timedatectl set-timezone Asia/Karachi`.
6. **Check the board:** `bash /data/notice-board/app/deploy/check-pi.sh`. Fix every FAIL. WARN lines are advice.
7. **Open the control panel** from a staff computer and create the first admin account with the setup code. The browser warns about the certificate the first time: accept it once.
8. **Set up backups** (next section). Do at least one that leaves the board.
9. **Optional:** updates from GitHub, eduroam, phone notifications, more screens. See [Raspberry Pi: setup and running](docs/pi-setup.md).

To change something from home, use Raspberry Pi Connect: run `admin-window` in its Remote shell, then open Screen sharing ([Changes from home](docs/pi-setup.md#changes-from-home)).

## Backups

The board keeps 7 daily copies of its database by itself. That does not help if the SD card dies or the Pi is lost, so set up at least one of these:

| Where | How to set it up | Protects against |
|---|---|---|
| USB stick | Make a folder `notice-board-backups` on the stick and leave it in the Pi. | A dead SD card |
| Google Drive | Run `deploy/setup-cloud-backup.sh` on the Pi | A lost or burnt Pi |
| Office PC (Ubuntu) | *Settings → Backup → Set up office PC backup…* | A lost or burnt Pi; keeps the board's keys too |
| Staff laptop (Windows) | *Settings → Backup → Set up laptop backup…* | A lost or burnt Pi |
| By hand | *Settings → Download backup* | Anything, if you remember to do it |

- **To restore:** *Settings → Restore from backup…*
- **If the SD card dies:** flash a new card, plug in the backup stick, and run `bash /media/$USER/*/notice-board-backups/recover.sh`.

Details: [Backups and recovery](docs/backups.md).

## Update the board

- **From anywhere:** push to the `live` branch. The board installs it within 5 minutes, and puts the old version back if the new one does not start:
  ```
  git push origin master:live
  ```
  Only the repository owner (`wds-icp`) can do this. Turn it on once with `setup-updates.sh` ([Updates from GitHub](docs/pi-setup.md#updates-from-github)).
- **From the same network:** `bash deploy/push.sh <user>@<pi-address>`.
- **Pi OS:** once a month, *Board control → Update Pi OS* in the control panel, then *Reboot the board*. Do it when the power is steady.

## When something goes wrong

1. Run the board check: *Board control → Run the board check* in the panel, or `check-pi.sh` on the Pi.
2. Read the warnings at the top of the control panel.
3. Look in [Troubleshooting](docs/troubleshooting.md).
4. Logs on the Pi: `journalctl -u notice-board -n 50`.

The screen keeps showing its last content while the server is down. To get an email when something fails, or when the board goes offline, turn on [Health alerts](docs/pi-setup.md#health-alerts). To see in Slack each version the board installs from GitHub, emergencies and a weekly report, turn on [Slack messages](docs/pi-setup.md#slack-messages).

## More to read

| Guide | For |
|---|---|
| Staff guide (*Staff guide* in the panel's side menu) | Staff: posting notices, the emergency alert, the warnings |
| [Staff manual](docs/staff-manual/staff-manual.html) | Staff: the full manual with screenshots |
| [The control panel in detail](docs/control-panel.md) | What every part of the panel does; phone notifications |
| [Raspberry Pi: setup and running](docs/pi-setup.md) | Setup options, more screens, Board control, updates, eduroam, power cuts, security |
| [Backups and recovery](docs/backups.md) | Every backup, restoring, rebuilding after a dead SD card |
| [Troubleshooting](docs/troubleshooting.md) | Known problems and their fixes |
| [This installation](docs/this-installation.md) | How the college's board is set up now |
| [Collaborator guide](docs/collaborators/collaborator-guide.html) | Contributors: branches, pull requests, review |
| [CLAUDE.md](CLAUDE.md), [ARCHITECTURE](docs/ARCHITECTURE.md), [HISTORY](docs/HISTORY.md) | Developers: rules, how the code works, past decisions |

The code is under the MIT licence ([LICENSE](LICENSE)). The fonts and the texts in `daily-texts.json` keep their own terms.
