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

# Optional, set in /data/notice-board/server.conf by setup-pi.sh (see README, "Security"):
# ADMIN_ALLOW: comma-separated addresses or networks (e.g. 10.0.5.0/24, 10.0.6.12) allowed to use the control panel.
ADMIN_ALLOW = os.environ.get("ADMIN_ALLOW", "")
# TLS_CERT + TLS_KEY: serve the control panel over HTTPS on HTTPS_PORT; plain HTTP then serves only the display.
TLS_CERT = os.environ.get("TLS_CERT", "")
TLS_KEY = os.environ.get("TLS_KEY", "")
HTTPS_PORT = int(os.environ.get("HTTPS_PORT", "8443"))

# Nightly full backup to a USB drive that has a folder with this name at its top level.
USB_ROOT = Path(os.environ.get("USB_ROOT", "/media"))  # Pi OS mounts sticks at /media/<user>/<label>
USB_FOLDER = "notice-board-backups"
USB_KEEP = 3             # each zip holds all media, so keep few

LOGIN_MAX_FAILS = 5      # per address, within LOGIN_WINDOW_S
LOGIN_USER_MAX_FAILS = 20  # per user name from all addresses (higher, so a student can't lock the admin out)
LOGIN_WINDOW_S = 15 * 60

# Optional, set in /data/notice-board/server.conf by setup-pi.sh (see README, "Security"):
# ADMIN_ALLOW: comma-separated addresses or networks (e.g. 10.0.5.0/24, 10.0.6.12) allowed to use the control panel.
ADMIN_ALLOW = os.environ.get("ADMIN_ALLOW", "")
# TLS_CERT + TLS_KEY: serve the control panel over HTTPS on HTTPS_PORT; plain HTTP then serves only the display.
TLS_CERT = os.environ.get("TLS_CERT", "")
TLS_KEY = os.environ.get("TLS_KEY", "")
HTTPS_PORT = int(os.environ.get("HTTPS_PORT", "8443"))

# Nightly full backup to a USB drive that has a folder with this name at its top level.
USB_ROOT = Path(os.environ.get("USB_ROOT", "/media"))  # Pi OS mounts sticks at /media/<user>/<label>
USB_FOLDER = "notice-board-backups"
USB_KEEP = 3             # each zip holds all media, so keep few

LOGIN_MAX_FAILS = 5      # per address, within LOGIN_WINDOW_S
LOGIN_USER_MAX_FAILS = 20  # per user name from all addresses (higher, so a student can't lock the admin out)
LOGIN_WINDOW_S = 15 * 60

SESSION_DAYS = 7
MIN_FREE_BYTES = 500 * 1024 * 1024
MAX_BYTES = {"image": 20 * 1024 * 1024, "pdf": 20 * 1024 * 1024, "video": 200 * 1024 * 1024}
PDF_MAX_PAGES = 10
PDFTOPPM = os.environ.get("PDFTOPPM") or shutil.which("pdftoppm") or "pdftoppm"
