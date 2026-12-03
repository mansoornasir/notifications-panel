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

HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8080"))

SESSION_DAYS = 7
MIN_FREE_BYTES = 500 * 1024 * 1024
MAX_BYTES = {"image": 20 * 1024 * 1024, "pdf": 20 * 1024 * 1024, "video": 200 * 1024 * 1024}
PDF_MAX_PAGES = 10
PDFTOPPM = os.environ.get("PDFTOPPM") or shutil.which("pdftoppm") or "pdftoppm"
