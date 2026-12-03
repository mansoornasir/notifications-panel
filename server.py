"""Notice board server: display page, control panel and JSON API. Python stdlib only."""
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import zipfile
from datetime import datetime
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
import urllib.request

import config
import db
import importer
import qr

TYPES = {
    ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8", ".json": "application/json",
    ".svg": "image/svg+xml", ".ico": "image/x-icon", ".woff2": "font/woff2", ".ttf": "font/ttf",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
    ".gif": "image/gif", ".mp4": "video/mp4", ".webm": "video/webm", ".pdf": "application/pdf",
}
UPLOAD_KIND = {".jpg": "image", ".jpeg": "image", ".png": "image", ".webp": "image", ".gif": "image",
               ".pdf": "pdf", ".mp4": "video", ".webm": "video"}
MEDIA_NAME = re.compile(r"^[0-9a-f]{32}\.(jpg|jpeg|png|webp|gif|mp4|webm)$")
KINDS = {"notice", "media", "countdown", "event", "calendar", "ticker"}
CATEGORIES = {"", "exam", "holiday", "registration", "event", "other"}
STATIC_ROOTS = {"display", "admin", "fonts"}
SEEN = {}  # (screen IP, screen name) -> last time it fetched /api/display (memory only)
SCREEN_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,29}$")
USERNAME = re.compile(r"^[A-Za-z0-9._-]{2,30}$")
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
ROLES = ("admin", "editor")


class ApiError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


# ---------- helpers (pure, unit-tested) ----------

def parse_range(header, size):
    """Return (start, end) inclusive for a single 'bytes=' range, None if absent, 'invalid' if unsatisfiable."""
    if not header:
        return None
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
    if not m or (m[1] == "" and m[2] == ""):
        return "invalid"
    if m[1] == "":
        n = int(m[2])
        if n == 0:
            return "invalid"
        return max(0, size - n), size - 1
    start = int(m[1])
    end = int(m[2]) if m[2] else size - 1
    if start >= size or end < start:
        return "invalid"
    return start, min(end, size - 1)


def magic_ok(kind, ext, head):
    if kind == "pdf":
        return head.startswith(b"%PDF")
    if ext in (".jpg", ".jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return head.startswith(b"\x89PNG")
    if ext == ".gif":
        return head.startswith(b"GIF8")
    if ext == ".webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if ext == ".mp4":
        return head[4:8] == b"ftyp"
    if ext == ".webm":
        return head.startswith(b"\x1a\x45\xdf\xa3")
    return False


def hash_password(pw, salt=None):
    salt = salt or secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1)
    return f"scrypt${salt.hex()}${h.hex()}"


def check_password(pw, stored):
    try:
        _, salt, _ = stored.split("$")
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(hash_password(pw, bytes.fromhex(salt)), stored)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


fsync_dir = db.fsync_dir


def clean_date(v, field):
    if v in (None, ""):
        return None
    if not isinstance(v, str) or len(v) > 25:
        raise ApiError(400, f"Bad date in {field}")
    try:
        datetime.fromisoformat(v)
    except ValueError:
        raise ApiError(400, f"Bad date in {field}")
    return v


def clean_text(v, field, maxlen):
    if v is None:
        return ""
    if not isinstance(v, str):
        raise ApiError(400, f"{field} must be text")
    v = v.strip()
    if len(v) > maxlen:
        raise ApiError(400, f"{field} is too long (max {maxlen})")
    return v


def validate_item(data):
    kind = data.get("kind")
    if kind not in KINDS:
        raise ApiError(400, "Unknown kind")
    out = {
        "kind": kind,
        "title": clean_text(data.get("title"), "Title", 200),
        "body": clean_text(data.get("body"), "Text", 3000),
        "location": clean_text(data.get("location"), "Location", 200),
        "category": data.get("category") or "",
        "event_date": clean_date(data.get("event_date"), "date"),
        "end_date": clean_date(data.get("end_date"), "end date"),
        "starts_at": clean_date(data.get("starts_at"), "show from"),
        "ends_at": clean_date(data.get("ends_at"), "show until"),
        "priority": data.get("priority") or "normal",
        "link": clean_text(data.get("link"), "Link", 300),
    }
    if out["link"]:
        if not re.fullmatch(r"https?://\S+", out["link"]):
            raise ApiError(400, "The link must start with http:// or https:// and have no spaces")
        try:
            qr.encode(out["link"])
        except ValueError as e:
            raise ApiError(400, str(e))
    screens = data.get("screens") or []
    if not isinstance(screens, list) or len(screens) > 20 or not all(
            isinstance(n, str) and SCREEN_NAME.match(n) for n in screens):
        raise ApiError(400, "Bad screen list")
    out["screens"] = sorted(set(screens))
    if out["category"] not in CATEGORIES:
        raise ApiError(400, "Unknown category")
    if out["priority"] not in ("normal", "urgent"):
        raise ApiError(400, "Unknown priority")
    d = data.get("duration_s")
    if d in (None, ""):
        out["duration_s"] = None
    else:
        try:
            d = int(d)
        except (TypeError, ValueError):
            raise ApiError(400, "Seconds must be a number")
        if not 3 <= d <= 600:
            raise ApiError(400, "Seconds must be between 3 and 600")
        out["duration_s"] = d
    media = data.get("media") or []
    if not isinstance(media, list) or len(media) > 20:
        raise ApiError(400, "Bad media list")
    for name in media:
        if not isinstance(name, str) or not MEDIA_NAME.match(name):
            raise ApiError(400, "Bad media file name")
        if not (config.MEDIA_DIR / name).is_file():
            raise ApiError(400, "An uploaded file is missing (server restarted?). Please upload it again.")
    out["media"] = media
    if kind in ("event", "calendar", "ticker", "countdown") and not out["title"]:
        raise ApiError(400, "Title is required")
    if kind in ("event", "calendar", "countdown") and not out["event_date"]:
        raise ApiError(400, "Date is required")
    if kind == "notice" and not (out["title"] or out["body"]):
        raise ApiError(400, "Write a title or some text")
    if kind == "media" and not media:
        raise ApiError(400, "Upload a file first")
    if out["end_date"] and out["event_date"] and out["end_date"] < out["event_date"]:
        raise ApiError(400, "End date is before start date")
    if out["ends_at"] and out["starts_at"] and out["ends_at"] < out["starts_at"]:
        raise ApiError(400, "'Show until' is before 'Show from'")
    return out


def clean_settings(data):
    """Validated subset of data that an admin may change in Settings."""
    new = {}
    for k in list(db.PUBLIC_SETTINGS) + list(db.PRIVATE_SETTINGS):
        if k in data:
            new[k] = clean_text(data[k], k, 1000)
    if "slide_seconds" in new and not (new["slide_seconds"].isdigit() and 3 <= int(new["slide_seconds"]) <= 600):
        raise ApiError(400, "Slide seconds must be between 3 and 600")
    for k in ("sleep_from", "sleep_until", "jamaat_fajr", "jamaat_zuhr", "jamaat_asr", "jamaat_maghrib", "jamaat_isha"):
        if new.get(k) and not HHMM.match(new[k]):
            raise ApiError(400, "Times must look like 22:00")
    if new.get("accent") and not re.fullmatch(r"#[0-9a-fA-F]{6}", new["accent"]):
        raise ApiError(400, "Accent must be a colour like #1f6feb")
    if new.get("logo") and not (MEDIA_NAME.match(new["logo"]) and (config.MEDIA_DIR / new["logo"]).is_file()):
        raise ApiError(400, "Logo file missing. Upload it again.")
    if "language" in new and new["language"] not in ("en", "ur", "both"):
        raise ApiError(400, "Unknown language")
    if "prayer_asr" in new and new["prayer_asr"] not in ("hanafi", "standard"):
        raise ApiError(400, "Unknown Asr method")
    for k, lim in (("prayer_lat", 90), ("prayer_lon", 180)):
        if new.get(k):
            try:
                ok = -lim <= float(new[k]) <= lim
            except ValueError:
                ok = False
            if not ok:
                raise ApiError(400, "Latitude must be -90 to 90 and longitude -180 to 180")
    if "require_approval" in new and new["require_approval"] not in ("0", "1"):
        raise ApiError(400, "Bad approval setting")
    if "screen_names" in new:
        names = [n.strip().lower() for n in new["screen_names"].split(",") if n.strip()]
        if len(names) > 20 or not all(SCREEN_NAME.match(n) for n in names):
            raise ApiError(400, "Screen names: up to 20, lower-case letters, digits and dashes, e.g. library")
        new["screen_names"] = ",".join(dict.fromkeys(names))
    return new


def receive(rfile, length, path):
    """Stream a request body of length bytes to path and fsync it."""
    remaining = length
    with open(path, "wb") as f:
        while remaining:
            chunk = rfile.read(min(1 << 20, remaining))
            if not chunk:
                raise ApiError(400, "Upload interrupted")
            f.write(chunk)
            remaining -= len(chunk)
        f.flush()
        os.fsync(f.fileno())


def restore_backup(rfile, length):
    """Check a backup zip from Settings > Download backup, then make it the live content."""
    if length <= 0:
        raise ApiError(400, "Empty file")
    if shutil.disk_usage(config.DATA_DIR).free - 2 * length < config.MIN_FREE_BYTES:
        raise ApiError(507, "Not enough free storage to restore this backup.")
    tok = secrets.token_hex(8)
    zpath, dbtmp = config.TMP_DIR / f"restore-{tok}.zip", config.TMP_DIR / f"restore-{tok}.db"
    try:
        receive(rfile, length, zpath)
        try:
            z = zipfile.ZipFile(zpath)
        except zipfile.BadZipFile:
            raise ApiError(400, "This is not a backup zip file.")
        with z:
            restore_files(z, tok, dbtmp)
        fsync_dir(config.MEDIA_DIR)
        db.restore_from(dbtmp)
        db.snapshot()
    except zipfile.BadZipFile:
        raise ApiError(400, "The backup zip is damaged.")
    finally:
        for p in config.TMP_DIR.glob(f"restore-{tok}*"):
            p.unlink(missing_ok=True)


def restore_files(z, tok, dbtmp):
    """Validate the zip's database into dbtmp and move its media files into place."""
    files = [i for i in z.infolist() if not i.is_dir()]
    media = [i for i in files if i.filename != "app.db"]
    if len(media) == len(files) or not all(
            i.filename.startswith("media/") and MEDIA_NAME.match(i.filename[6:]) for i in media):
        raise ApiError(400, "This zip is not a notice board backup.")
    if shutil.disk_usage(config.DATA_DIR).free - sum(i.file_size for i in files) < config.MIN_FREE_BYTES:
        raise ApiError(507, "Not enough free storage to restore this backup.")
    ok = False
    try:
        with z.open("app.db") as src, open(dbtmp, "wb") as dst:
            shutil.copyfileobj(src, dst)
        db.fsync_file(dbtmp)
        if db.check_file(dbtmp) == "ok":
            c = sqlite3.connect(dbtmp)
            try:
                c.execute("SELECT id, kind, media FROM items LIMIT 1")
                c.execute("SELECT key FROM settings LIMIT 1")
                ok = True
            finally:
                c.close()
    except (zipfile.BadZipFile, sqlite3.DatabaseError):
        pass
    if not ok:
        raise ApiError(400, "The database in this backup is damaged.")
    for i in media:  # a corrupt entry raises BadZipFile: reported as a 400 below
        name = i.filename[6:]
        dest = config.MEDIA_DIR / name
        if dest.exists():  # names are random: same name means same file
            continue
        tmp = config.TMP_DIR / f"restore-{tok}-{name}"
        with z.open(i) as src, open(tmp, "wb") as dst:
            head = src.read(16)
            dst.write(head)
            shutil.copyfileobj(src, dst)
        ext = os.path.splitext(name)[1]
        if not magic_ok(UPLOAD_KIND[ext], ext, head):
            raise ApiError(400, f"File {name} in the backup is not a valid {UPLOAD_KIND[ext]}.")
        db.fsync_file(tmp)
        os.replace(tmp, dest)


def clock_ok(con):
    """Same rule as the display: the clock can't be earlier than the newest content was made."""
    newest = con.execute("SELECT MAX(created_at) FROM items").fetchone()[0] or ""
    return (time.localtime().tm_year >= 2025
            and newest <= time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() + 300)))


def screen_awake(con):
    """False during the nightly sleep hours. Stays on with an emergency alert or a doubtful clock."""
    s = db.get_settings(con)
    start, end = s.get("sleep_from", ""), s.get("sleep_until", "")
    if not start or not end or start == end or s.get("emergency", "").strip() or not clock_ok(con):
        return True
    now = time.strftime("%H:%M")
    asleep = start <= now < end if start < end else (now >= start or now < end)
    return not asleep


def describe(item):
    """Short label of an item for the activity log."""
    label = {"notice": "notice", "media": "poster/PDF/video", "countdown": "countdown", "event": "event",
             "calendar": "calendar entry", "ticker": "ticker message"}.get(item["kind"], item["kind"])
    title = item.get("title") or (item.get("body") or "")[:60]
    return f"{label}: {title}" if title else label


def remove_unreferenced(con, names):
    if not names:
        return
    keep = db.referenced_media(con)
    for n in names:
        if n not in keep and MEDIA_NAME.match(n):
            (config.MEDIA_DIR / n).unlink(missing_ok=True)


def store_upload(rfile, length, filename):
    """Stream body to tmp, fsync, verify, then atomically move into media. Returns list of media names."""
    ext = os.path.splitext(filename or "")[1].lower()
    kind = UPLOAD_KIND.get(ext)
    if not kind:
        raise ApiError(415, "Allowed: JPG, PNG, WEBP, GIF, PDF, MP4, WEBM")
    if length <= 0:
        raise ApiError(400, "Empty file")
    if length > config.MAX_BYTES[kind]:
        raise ApiError(413, f"File too large (max {config.MAX_BYTES[kind] // 1024 // 1024} MB for {kind})")
    if shutil.disk_usage(config.DATA_DIR).free - length < config.MIN_FREE_BYTES:
        raise ApiError(507, "Storage almost full. Delete old items first.")

    tok = secrets.token_hex(16)
    tmp = config.TMP_DIR / tok
    made = []
    try:
        receive(rfile, length, tmp)
        with open(tmp, "rb") as f:
            if not magic_ok(kind, ext, f.read(16)):
                raise ApiError(415, "File content does not match its type")

        if kind == "pdf":
            prefix = config.TMP_DIR / (tok + "-p")
            try:
                subprocess.run([config.PDFTOPPM, "-png", "-scale-to", "1800", "-l", str(config.PDF_MAX_PAGES),
                                str(tmp), str(prefix)], check=True, timeout=180, capture_output=True)
            except FileNotFoundError:
                raise ApiError(500, "PDF support needs pdftoppm (apt install poppler-utils)")
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                raise ApiError(400, "Could not read this PDF")
            pages = sorted(config.TMP_DIR.glob(tok + "-p-*.png"), key=lambda p: int(p.stem.rsplit("-", 1)[1]))
            if not pages:
                raise ApiError(400, "PDF has no pages")
            for p in pages:
                db.fsync_file(p)
                name = secrets.token_hex(16) + ".png"
                os.replace(p, config.MEDIA_DIR / name)
                made.append(name)
        else:
            name = tok + (".jpg" if ext == ".jpeg" else ext)
            os.replace(tmp, config.MEDIA_DIR / name)
            made.append(name)
        fsync_dir(config.MEDIA_DIR)
        return made
    finally:
        tmp.unlink(missing_ok=True)
        for p in config.TMP_DIR.glob(tok + "-p-*"):
            p.unlink(missing_ok=True)


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    server_version = "NoticeBoard/1.0"
    timeout = 60  # an idle or stalled client must not hold a thread forever

    def log_request(self, code="-", size="-"):
        if isinstance(code, int) and code >= 400:
            super().log_request(code, size)

    def do_GET(self):
        self.handle_any("GET")

    def do_HEAD(self):
        self.handle_any("HEAD")

    def do_POST(self):
        self.handle_any("POST")

    def do_PUT(self):
        self.handle_any("PUT")

    def do_DELETE(self):
        self.handle_any("DELETE")

    def handle_any(self, method):
        url = urlparse(self.path)
        self.query = parse_qs(url.query)
        self.con = None
        try:
            if method not in ("GET", "HEAD"):
                origin = self.headers.get("Origin")
                if origin and urlparse(origin).netloc != self.headers.get("Host"):
                    raise ApiError(403, "Cross-site request refused")
            self.route(method, url.path)
        except ApiError as e:
            self.send_json({"error": e.message}, e.code)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            pass
        except Exception:
            traceback.print_exc()
            try:
                self.send_json({"error": "Server error"}, 500)
            except OSError:
                pass
        finally:
            if self.con:
                self.con.close()

    @property
    def db(self):
        if not self.con:
            self.con = db.connect()
        return self.con

    # ----- responses -----

    def send_json(self, obj, code=200, extra_headers=()):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in extra_headers:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def redirect(self, to):
        self.send_response(302)
        self.send_header("Location", to)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def serve_file(self, path, immutable=False):
        if not path.is_file():
            raise ApiError(404, "Not found")
        size = path.stat().st_size
        rng = parse_range(self.headers.get("Range"), size)
        if rng == "invalid":
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        start, end = rng or (0, size - 1)
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", TYPES.get(path.suffix.lower(), "application/octet-stream"))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "public, max-age=31536000, immutable" if immutable else "no-cache")
        self.end_headers()
        if self.command == "HEAD" or size == 0:
            return
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left:
                chunk = f.read(min(256 * 1024, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    # ----- auth -----

    def session_token(self):
        c = cookies.SimpleCookie()
        try:
            c.load(self.headers.get("Cookie", ""))
        except cookies.CookieError:
            return None
        return c["sid"].value if "sid" in c else None

    def current_user(self):
        """The logged-in user (dict) or None."""
        tok = self.session_token()
        if not tok:
            return None
        row = self.db.execute("SELECT u.id, u.username, u.role FROM sessions s JOIN users u ON u.id = s.user_id "
                              "WHERE s.token_hash = ? AND s.expires_at > ?", (token_hash(tok), time.time())).fetchone()
        return dict(row) if row else None

    def require_auth(self):
        self.user = self.current_user()
        if not self.user:
            raise ApiError(401, "Please log in")

    def require_admin(self):
        if self.user["role"] != "admin":
            raise ApiError(403, "Only an admin can do this")

    def log(self, action, detail=""):
        db.log(self.db, self.user["username"], action, detail)

    def new_session_cookie(self, user_id):
        tok = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO sessions(token_hash, expires_at, user_id) VALUES (?, ?, ?)",
                        (token_hash(tok), time.time() + config.SESSION_DAYS * 86400, user_id))
        return ("Set-Cookie", f"sid={tok}; HttpOnly; SameSite=Strict; Path=/; "
                              f"Max-Age={config.SESSION_DAYS * 86400}")

    def needs_approval(self):
        return self.user["role"] != "admin" and db.get_settings(self.db).get("require_approval") == "1"

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 1 << 20:
            raise ApiError(413, "Request too large")
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            raise ApiError(400, "Bad JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "Bad JSON")
        return data

    # ----- routes -----

    def route(self, method, path):
        parts = [p for p in path.split("/") if p]

        if method in ("GET", "HEAD"):
            if not parts:
                return self.redirect("/display")
            if parts[0] in ("display", "admin") and len(parts) == 1:
                return self.serve_file(config.STATIC_DIR / parts[0] / "index.html")
            if parts[0] in STATIC_ROOTS and len(parts) == 2 and not parts[1].startswith("."):
                return self.serve_file(config.STATIC_DIR / parts[0] / parts[1])
            if parts[0] == "media" and len(parts) == 2 and MEDIA_NAME.match(parts[1]):
                return self.serve_file(config.MEDIA_DIR / parts[1], immutable=True)

        if not parts or parts[0] != "api":
            raise ApiError(404, "Not found")
        api = "/".join(parts[1:])
        route = (method if method != "HEAD" else "GET", api)

        if route == ("GET", "display"):
            screen = (self.query.get("screen") or [""])[0]
            if screen and not SCREEN_NAME.match(screen):
                raise ApiError(400, "Bad screen name")
            if not self.query.get("preview"):  # the control panel's preview is not a screen
                SEEN[(self.client_address[0], screen)] = time.time()
            s = db.get_settings(self.db)
            s = {k: s.get(k, "") for k in db.PUBLIC_SETTINGS}
            have = {p.name for p in config.MEDIA_DIR.iterdir()}
            if s["logo"] not in have:
                s["logo"] = ""
            items = []
            for it in db.list_items(self.db):
                if it["status"] != "published" or (it["screens"] and screen not in it["screens"]):
                    continue
                it["media"] = [m for m in it["media"] if m in have]  # a restored backup may miss files
                if it["kind"] != "media" or it["media"]:
                    items.append(it)
            return self.send_json({"settings": s, "items": items})

        if route == ("GET", "qr"):
            try:
                body = qr.svg((self.query.get("text") or [""])[0]).encode()
            except ValueError as e:
                raise ApiError(400, str(e))
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")  # same text, same image
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return

        if route == ("GET", "health"):
            self.db.execute("SELECT 1").fetchone()
            return self.send_json({"ok": True})

        if route == ("GET", "screen"):  # polled by deploy/kiosk.sh to switch the HDMI output
            return self.send_json({"on": screen_awake(self.db)})

        if route == ("GET", "me"):
            user = self.current_user()
            needs_setup = not self.db.execute("SELECT 1 FROM users LIMIT 1").fetchone()
            return self.send_json({"authed": bool(user), "needs_setup": needs_setup, "user": user})

        if route == ("POST", "setup"):
            data = self.read_json()
            username = (data.get("username") or "admin").strip()
            pw = data.get("password") or ""
            if not USERNAME.match(username):
                raise ApiError(400, "User name: 2-30 letters, digits, dots, dashes or underscores")
            if len(pw) < 8:
                raise ApiError(400, "Password must be at least 8 characters")
            self.db.execute("BEGIN IMMEDIATE")
            if self.db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                self.db.execute("ROLLBACK")
                raise ApiError(403, "Setup is already done")
            uid = self.db.execute("INSERT INTO users(username, password_hash, role) VALUES (?, ?, 'admin')",
                                  (username, hash_password(pw))).lastrowid
            db.log(self.db, username, "set up the board")
            self.db.execute("COMMIT")
            return self.send_json({"ok": True}, extra_headers=[self.new_session_cookie(uid)])

        if route == ("POST", "login"):
            data = self.read_json()
            username = (data.get("username") or "admin").strip()
            user = db.get_user(self.db, username=username)
            if not user or not check_password(data.get("password") or "", user["password_hash"]):
                time.sleep(1)  # slow down guessing
                raise ApiError(401, "Wrong user name or password")
            db.log(self.db, user["username"], "logged in", self.client_address[0])
            return self.send_json({"ok": True}, extra_headers=[self.new_session_cookie(user["id"])])

        if route == ("POST", "logout"):
            tok = self.session_token()
            if tok:
                self.db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(tok),))
            return self.send_json({"ok": True}, extra_headers=[("Set-Cookie", "sid=; Path=/; Max-Age=0")])

        # Everything below needs a logged-in user; admin-only routes call require_admin().
        self.require_auth()
        me = self.user

        if route == ("POST", "password"):
            data = self.read_json()
            full = db.get_user(self.db, user_id=me["id"])
            if not check_password(data.get("current") or "", full["password_hash"]):
                raise ApiError(400, "Current password is wrong")
            if len(data.get("new") or "") < 8:
                raise ApiError(400, "New password must be at least 8 characters")
            self.db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(data["new"]), me["id"]))
            self.db.execute("DELETE FROM sessions WHERE user_id = ?", (me["id"],))
            self.log("changed own password")
            return self.send_json({"ok": True}, extra_headers=[self.new_session_cookie(me["id"])])

        if route == ("GET", "items"):
            return self.send_json({"items": db.list_items(self.db)})

        if route == ("POST", "items"):
            item = validate_item(self.read_json())
            status = "pending" if self.needs_approval() else "published"
            item_id = db.create_item(self.db, item, status, me["username"])
            self.log("added" + (" (waiting for approval)" if status == "pending" else ""), describe(item))
            return self.send_json({"id": item_id, "status": status})

        if route == ("POST", "import"):
            kind = (self.query.get("kind") or [""])[0]
            if kind not in ("calendar", "event"):
                raise ApiError(400, "Import works for the calendar and events")
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= 5 * 1024 * 1024:
                raise ApiError(413, "File too large (max 5 MB)")
            name = (self.query.get("name") or [""])[0]
            try:
                rows, errors = importer.to_items(importer.read_table(self.rfile.read(length), name), kind)
            except ValueError as e:
                raise ApiError(400, str(e))
            items = []
            for n, row in enumerate(rows):
                try:
                    items.append(validate_item(row))
                except ApiError as e:
                    errors.append(f"{row['title']}: {e.message}")
            if self.query.get("commit"):
                if errors:
                    raise ApiError(400, "Fix the errors first")
                status = "pending" if self.needs_approval() else "published"
                db.create_items(self.db, items, status, me["username"])
                self.log(f"imported {len(items)} {kind} entries", name)
            return self.send_json({"items": items, "errors": errors})

        m = re.fullmatch(r"items/(\d+)(/move|/approve)?", api)
        if m:
            item_id = int(m[1])
            old = db.get_item(self.db, item_id)
            if not old:
                raise ApiError(404, "Item not found")
            if method == "POST" and m[2] == "/move":
                db.move_item(self.db, item_id, -1 if self.read_json().get("dir") == "up" else 1)
                return self.send_json({"ok": True})
            if method == "POST" and m[2] == "/approve":
                self.require_admin()
                db.set_status(self.db, item_id, "published")
                self.log("approved", describe(old) + (f" by {old['created_by']}" if old["created_by"] else ""))
                return self.send_json({"ok": True})
            if method == "PUT" and not m[2]:
                item = validate_item(self.read_json())
                status = "pending" if self.needs_approval() else "published"
                db.update_item(self.db, item_id, item, status)
                remove_unreferenced(self.db, set(old["media"]) - set(item["media"]))
                self.log("edited" + (" (waiting for approval)" if status == "pending" else ""), describe(item))
                return self.send_json({"ok": True, "status": status})
            if method == "DELETE" and not m[2]:
                db.delete_item(self.db, item_id)
                remove_unreferenced(self.db, old["media"])
                self.log("deleted", describe(old))
                return self.send_json({"ok": True})

        if route == ("POST", "upload"):
            length = self.headers.get("Content-Length")
            if length is None:
                raise ApiError(411, "Length required")
            names = store_upload(self.rfile, int(length), (self.query.get("name") or [""])[0])
            return self.send_json({"files": names})

        if route == ("GET", "settings"):
            s = db.get_settings(self.db)
            du = shutil.disk_usage(config.DATA_DIR)
            now = time.time()
            screens = [{"ip": ip, "screen": name, "ago_s": int(now - t)}
                       for (ip, name), t in sorted(SEEN.copy().items(), key=lambda x: -x[1])]
            keys = list(db.PUBLIC_SETTINGS) + list(db.PRIVATE_SETTINGS)
            return self.send_json({"settings": {k: s.get(k, "") for k in keys},
                                   "disk_free": du.free, "disk_total": du.total, "screens": screens,
                                   "recovery_note": s.get("recovery_note", "") if me["role"] == "admin" else ""})

        if route == ("GET", "import-template"):
            kind = (self.query.get("kind") or ["calendar"])[0]
            body = importer.TEMPLATES.get(kind, importer.TEMPLATES["calendar"]).encode("utf-8-sig")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{kind}-template.csv"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return

        # Admin only from here on: settings, emergency alert, accounts, activity, backups.
        self.require_admin()

        if route == ("DELETE", "recovery-note"):
            db.set_settings(self.db, {"recovery_note": ""})
            self.log("acknowledged the database recovery notice")
            return self.send_json({"ok": True})

        if route == ("GET", "backup"):
            return self.send_backup()

        if route == ("POST", "restore"):
            length = self.headers.get("Content-Length")
            if length is None:
                raise ApiError(411, "Length required")
            restore_backup(self.rfile, int(length))
            # Sessions and accounts now come from the backup: everyone logs in again.
            db.log(self.db, me["username"], "restored a backup")
            return self.send_json({"ok": True}, extra_headers=[("Set-Cookie", "sid=; Path=/; Max-Age=0")])

        if route == ("PUT", "settings"):
            old = db.get_settings(self.db)
            new = clean_settings(self.read_json())
            db.set_settings(self.db, new)
            if "logo" in new and old.get("logo") and old["logo"] != new["logo"]:
                remove_unreferenced(self.db, [old["logo"]])
            if "emergency" in new and new["emergency"] != old.get("emergency", ""):
                self.log("showed emergency alert" if new["emergency"] else "cleared emergency alert", new["emergency"])
            changed = [k for k in new if k != "emergency" and new[k] != old.get(k, "")]
            if changed:
                self.log("changed settings", ", ".join(changed))
            return self.send_json({"ok": True})

        if route == ("GET", "activity"):
            return self.send_json({"activity": db.list_activity(self.db)})

        if route == ("GET", "users"):
            return self.send_json({"users": db.list_users(self.db)})

        if route == ("POST", "users"):
            data = self.read_json()
            username, pw, role = (data.get("username") or "").strip(), data.get("password") or "", data.get("role")
            if not USERNAME.match(username):
                raise ApiError(400, "User name: 2-30 letters, digits, dots, dashes or underscores")
            if len(pw) < 8:
                raise ApiError(400, "Password must be at least 8 characters")
            if role not in ROLES:
                raise ApiError(400, "Role must be admin or editor")
            if db.get_user(self.db, username=username):
                raise ApiError(400, "That user name is taken")
            self.db.execute("INSERT INTO users(username, password_hash, role) VALUES (?, ?, ?)",
                            (username, hash_password(pw), role))
            self.log("added user", f"{username} ({role})")
            return self.send_json({"ok": True})

        m = re.fullmatch(r"users/(\d+)", api)
        if m:
            target = db.get_user(self.db, user_id=int(m[1]))
            if not target:
                raise ApiError(404, "User not found")
            last_admin = target["role"] == "admin" and db.count_admins(self.db) == 1
            if method == "PUT":
                data = self.read_json()
                role, pw = data.get("role", target["role"]), data.get("password") or ""
                if role not in ROLES:
                    raise ApiError(400, "Role must be admin or editor")
                if last_admin and role != "admin":
                    raise ApiError(400, "There must be at least one admin")
                if pw and len(pw) < 8:
                    raise ApiError(400, "Password must be at least 8 characters")
                self.db.execute("UPDATE users SET role = ? WHERE id = ?", (role, target["id"]))
                if pw:
                    self.db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(pw), target["id"]))
                if pw or role != target["role"]:
                    self.db.execute("DELETE FROM sessions WHERE user_id = ?", (target["id"],))
                self.log("changed user", target["username"] + (f": role {role}" if role != target["role"] else "")
                         + (": new password" if pw else ""))
                headers = [self.new_session_cookie(me["id"])] if target["id"] == me["id"] and role == "admin" else []
                return self.send_json({"ok": True}, extra_headers=headers)
            if method == "DELETE":
                if last_admin:
                    raise ApiError(400, "There must be at least one admin")
                self.db.execute("DELETE FROM sessions WHERE user_id = ?", (target["id"],))
                self.db.execute("DELETE FROM users WHERE id = ?", (target["id"],))
                self.log("removed user", target["username"])
                return self.send_json({"ok": True})

        raise ApiError(404, "Not found")

    def send_backup(self):
        """Stream a zip of the database and all media. Restore steps are in the README."""
        snap = config.TMP_DIR / f"download-{secrets.token_hex(8)}.db"
        try:
            db.copy_db(snap)
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition",
                             f'attachment; filename="notice-board-backup-{time.strftime("%Y-%m-%d")}.zip"')
            self.send_header("Cache-Control", "no-store")
            self.end_headers()  # no Content-Length: the body ends when the connection closes (HTTP/1.0)
            if self.command == "HEAD":
                return
            with zipfile.ZipFile(self.wfile, "w", zipfile.ZIP_STORED) as z:
                z.write(snap, "app.db")
                for p in sorted(config.MEDIA_DIR.iterdir()):
                    if p.is_file():
                        z.write(p, "media/" + p.name)
        finally:
            snap.unlink(missing_ok=True)


def sd_notify(msg):
    """Tell systemd we are alive (Type=notify). Does nothing outside systemd."""
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return
    if addr[0] == "@":
        addr = "\0" + addr[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
        s.connect(addr)
        s.sendall(msg.encode())


def watchdog_loop(interval):
    """Ping systemd only while the server really answers HTTP and reads the database.
    If it hangs, the pings stop and systemd restarts it (WatchdogSec in the service file)."""
    host = config.HOST if config.HOST not in ("", "0.0.0.0", "::") else "127.0.0.1"
    url = f"http://{host}:{config.PORT}/api/health"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while True:
        try:
            with opener.open(url, timeout=10) as r:
                if r.status == 200:
                    sd_notify("WATCHDOG=1")
        except Exception:
            pass
        time.sleep(interval)


def backup_loop():
    """Take a database snapshot about once a day, only of a database that passes the check."""
    while True:
        try:
            if db.snapshot_due() and db.check_file(config.DB_PATH) == "ok":
                db.snapshot()
        except Exception:
            traceback.print_exc()
        time.sleep(3600)


def main():
    state, message = db.init()
    removed = db.sweep()
    print(f"Database: {state}. Cleaned {removed} leftover file(s).", flush=True)
    if message:
        print(message, flush=True)
    threading.Thread(target=backup_loop, daemon=True).start()
    httpd = ThreadingHTTPServer((config.HOST, config.PORT), Handler)
    httpd.daemon_threads = True
    print(f"Notice board on http://localhost:{config.PORT}/display  (admin: /admin)  data: {config.DATA_DIR}",
          flush=True)
    sd_notify("READY=1")
    usec = os.environ.get("WATCHDOG_USEC")
    if usec:
        threading.Thread(target=watchdog_loop, args=(int(usec) / 1e6 / 3,), daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
