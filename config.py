import os
import shutil
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
DATA_DIR = Path(os.environ.get("DATA_DIR", APP_DIR / "data")).resolve()
DB_PATH = DATA_DIR / "app.db"
MEDIA_DIR = DATA_DIR / "media"
TMP_DIR = DATA_DIR / "tmp"
BACKUP_DIR = DATA_DIR / "backups"
BACKUP_KEEP = 7          # daily database snapshots kept
# /data/notice-board on the Pi: setup-args, screen.conf and server.conf, written by setup-pi.sh and
# copied into each backup zip so deploy/recover.sh can rebuild the board on a new SD card.
CONF_DIR = DATA_DIR.parent

HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8080"))

# Optional, set in /data/notice-board/server.conf by setup-pi.sh (see docs/pi-setup.md, "Security notes"):
# ADMIN_ALLOW: comma-separated addresses or networks (e.g. 10.0.5.0/24, 10.0.6.12) allowed to use the control panel.
ADMIN_ALLOW = os.environ.get("ADMIN_ALLOW", "")
# TLS_CERT + TLS_KEY: serve the control panel over HTTPS on HTTPS_PORT; plain HTTP then serves only the display.
TLS_CERT = os.environ.get("TLS_CERT", "")
TLS_KEY = os.environ.get("TLS_KEY", "")
HTTPS_PORT = int(os.environ.get("HTTPS_PORT", "8443"))
# Phone notifications (push.py): PUSH_PORT serves only the students' sign-up page /push/, for a tunnel or
# reverse proxy that publishes it at PUSH_URL, a fixed public https:// address (see docs/control-panel.md, "Phone notifications").
# 0 = off. Changing PUSH_URL later cuts off every phone that signed up at the old address.
PUSH_PORT = int(os.environ.get("PUSH_PORT", "0"))
PUSH_URL = os.environ.get("PUSH_URL", "").rstrip("/") or f"http://localhost:{PUSH_PORT}"

# Nightly full backup to a USB drive that has a folder with this name at its top level.
USB_ROOT = Path(os.environ.get("USB_ROOT", "/media"))  # Pi OS mounts sticks at /media/<user>/<label>
USB_FOLDER = "notice-board-backups"
USB_KEEP = 3             # each zip holds all media, so keep few

# Nightly backup to Google Drive, encrypted by rclone, once deploy/setup-cloud-backup.sh has written CLOUD_CONF.
# The file holds the Google token and the encryption key: it is never put in a plain backup zip (only in the
# office PC's encrypted copy).
CLOUD_CONF = Path(os.environ.get("CLOUD_CONF", CONF_DIR / "rclone.conf"))
CLOUD_REMOTE = "nb-crypt:"
CLOUD_KEEP = 7           # a free Drive has 15 GB and each zip holds all media
RCLONE = os.environ.get("RCLONE") or shutil.which("rclone") or "rclone"
CLOUD_CHECK_DAYS = 7     # how often the newest Drive copy is downloaded and checked as a restore would
# Office PC backup (deploy/pc-backup.py): its copies hold the board's keys too, so they leave the board only
# encrypted with this password (gpg). The board makes it and shows it until the PC's first copy. It is in no
# plain zip; the office PC's own encrypted copy holds it, so recover.sh can set the PC backup up again.
PC_PASS = Path(os.environ.get("PC_PASS", CONF_DIR / "pc-backup.pass"))
GPG = os.environ.get("GPG") or shutil.which("gpg") or "gpg"
# The Pi's Wi-Fi profiles (eduroam with its password) for that copy: a root-owned helper (deploy/wifi-export.sh).
WIFI_EXPORT = ["sudo", "-n", "/usr/local/sbin/notice-board-wifi-export"]
# Health alerts (docs/pi-setup.md, "Health alerts"): a Healthchecks.io ping address in this file. Every
# HEALTH_EVERY_S the board reports OK or its problems there; the service emails when one fails or the reports stop.
HEALTH_URL_FILE = Path(os.environ.get("HEALTH_URL_FILE", CONF_DIR / "health-url"))
HEALTH_EVERY_S = 300
# Slack messages (slack.py): the address of a Slack incoming webhook. No file, no message.
SLACK_URL_FILE = Path(os.environ.get("SLACK_URL_FILE", CONF_DIR / "slack-url"))
# The emergency messages and the weekly report go here when this file exists (another channel), else to slack-url.
SLACK_BOARD_URL_FILE = Path(os.environ.get("SLACK_BOARD_URL_FILE", CONF_DIR / "slack-board-url"))
# systemd-timesyncd puts a file "synchronized" here once network time has set the clock (each boot).
TIMESYNC_DIR = Path(os.environ.get("TIMESYNC_DIR", "/run/systemd/timesync"))

LOGIN_MAX_FAILS = 5      # per address, within LOGIN_WINDOW_S
LOGIN_USER_MAX_FAILS = 20  # per user name, from addresses that never logged in as that user
LOGIN_WINDOW_S = 15 * 60

SESSION_DAYS = 7
MIN_FREE_BYTES = 500 * 1024 * 1024
MAX_BYTES = {"image": 20 * 1024 * 1024, "pdf": 20 * 1024 * 1024, "video": 200 * 1024 * 1024}
PDF_MAX_PAGES = 10
PDFTOPPM = os.environ.get("PDFTOPPM") or shutil.which("pdftoppm") or "pdftoppm"
PDFTOTEXT = os.environ.get("PDFTOTEXT") or shutil.which("pdftotext") or "pdftotext"  # date sheet PDFs (examsheet.py)
# Root-owned helper that sets the system time; setup-pi.sh installs it and allows it through sudo.
SET_CLOCK = os.environ.get("SET_CLOCK", "/usr/local/sbin/notice-board-set-clock")
