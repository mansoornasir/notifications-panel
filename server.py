"""Notice board server: display page, control panel and JSON API. Python stdlib only."""
import csv
import hashlib
import hmac
import io
import ipaddress
import json
import math
import os
import re
import secrets
import shutil
import socket
import sqlite3
import ssl
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import traceback
import zipfile
from datetime import datetime
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
import urllib.request

import boardctl
import cms
import config
import daily
import examsheet
import db
import importer
import push
import qr
import slack
import weather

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
# Settings of the laptop and office PC backups: a restore keeps the board's own (a key turned off stays off)
BACKUP_KEY_SETTINGS = ("laptop_key_hash", "laptop_last", "laptop_since", "pc_key_hash", "pc_last", "pc_since", "pc_allow",
                       "pc_pass_used")
KINDS = {"notice", "media", "gallery", "countdown", "event", "calendar", "ticker", "lostfound", "counsel",
         "classchange", "helpline", "blood", "achievement"}
GALLERY_MAX = 60  # photos in one gallery (admin.js has the same number)
STARTED = secrets.token_hex(4)  # new on every start: screens reload to pick up updated pages
# Every successful change through the API bumps this; screens wait on /api/changes and fetch new content at once.
CHANGES = threading.Condition()
change_n = 0


def changes_since(since, timeout=25):
    """Wait until something changed after version `since` (or the timeout); returns the current version."""
    with CHANGES:
        CHANGES.wait_for(lambda: f"{STARTED}:{change_n}" != since, timeout)
        return f"{STARTED}:{change_n}"


def bump_changes():
    global change_n
    with CHANGES:
        change_n += 1
        CHANGES.notify_all()
CATEGORIES = {"", "exam", "holiday", "registration", "event", "other"}  # calendar types; the kinds below have their own
BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")
KIND_CATEGORIES = {"lostfound": ("lost", "found"), "classchange": ("cancelled", "room", "leave", "extra"),
                   "helpline": ("committee", "helpline"), "blood": BLOOD_GROUPS}
STATIC_ROOTS = {"display", "admin", "fonts"}
SEEN = {}  # (screen IP, screen name) -> last time it fetched /api/display (memory only)
SEEN_SINCE = {}  # same key -> first time seen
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


def mp4_video(path):
    """(codec, width, height) of the first video track of an MP4, or None if it can't be found."""
    with open(path, "rb") as f:
        def boxes(start, end):
            pos = start
            for _ in range(10000):  # a crafted file must not keep us busy
                if pos + 8 > end:
                    return
                f.seek(pos)
                size, typ = struct.unpack(">I4s", f.read(8))
                hdr = 8
                if size == 1:
                    size, hdr = struct.unpack(">Q", f.read(8))[0], 16
                elif size == 0:
                    size = end - pos
                if size < hdr or pos + size > end:
                    return
                yield typ, pos + hdr, pos + size
                pos += size

        def child(span, *path):
            for typ in path:
                span = next(((s, e) for t, s, e in boxes(*span) if t == typ), None) if span else None
            return span

        moov = child((0, os.fstat(f.fileno()).st_size), b"moov")
        for typ, s, e in boxes(*moov) if moov else ():
            hdlr = child((s, e), b"mdia", b"hdlr")
            stsd = child((s, e), b"mdia", b"minf", b"stbl", b"stsd")
            if not hdlr or not stsd:
                continue
            f.seek(hdlr[0] + 8)  # version+flags, pre_defined, then the handler type
            if typ != b"trak" or f.read(4) != b"vide":
                continue
            f.seek(stsd[0] + 8)  # version+flags, entry count, then the first sample entry
            entry = f.read(36)
            if len(entry) < 36:
                return None
            w, h = struct.unpack(">HH", entry[32:36])  # after size, codec, 6 reserved, index, 16 predefined
            return entry[4:8].decode("latin-1"), w, h
    return None


# Chromium on the Pi plays these; HEVC (iPhone "High Efficiency") and old MPEG-4 Part 2 it cannot.
PLAYABLE = {"avc1": "H.264", "avc3": "H.264", "vp09": "VP9", "vp08": "VP8", "av01": "AV1"}


def check_video(path):
    """Refuse an MP4 the screen can't play smoothly, with what to do instead."""
    try:
        info = mp4_video(path)
    except (OSError, struct.error):
        info = None
    if not info:
        return  # unusual layout: let it through rather than refuse a file that may play
    codec, w, h = info
    fix = "Export or convert it as MP4 (H.264) at 1080p, e.g. HandBrake's \"Fast 1080p30\" preset."
    if codec not in PLAYABLE:
        name = {"hvc1": "HEVC/H.265", "hev1": "HEVC/H.265", "mp4v": "MPEG-4 Part 2", "encv": "encrypted"}.get(codec, codec)
        raise ApiError(415, f"This video is {name}, which the screen cannot play. {fix}"
                            + (" On an iPhone: Settings > Camera > Formats > Most Compatible." if name.startswith("HEVC") else ""))
    if w * h > 1920 * 1088:  # 1088: H.264 stores 1080p as 1088 lines
        raise ApiError(415, f"This video is {w}x{h}; the Pi plays at most 1920x1080 smoothly. {fix}")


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


DUMMY_HASH = hash_password(secrets.token_hex(8))


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


fsync_dir = db.fsync_dir


DATE_FORM = re.compile(r"\d{4}-\d\d-\d\d(T\d\d:\d\d(:\d\d)?)?")


def clean_date(v, field):
    if v in (None, ""):
        return None
    # Only the forms the code compares as text: fromisoformat also takes 20261210 or 2026-W50-4, which sort wrong
    if not isinstance(v, str) or not DATE_FORM.fullmatch(v):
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


FINGERPRINT = re.compile(r"d:[0-9a-f]{128}|s:[0-9a-f]{64}")  # upload.js fingerprint(): picture dHash + mask | file SHA-256


def same_picture(a, b):
    """Two dHash fingerprints: of the block pairs both mark as clear, at most 12% differ. Re-sized and re-saved copies
    measured up to 10%; a plain picture with under 40 clear pairs in common is never called the same."""
    bits, mask = int(a[2:66], 16) ^ int(b[2:66], 16), int(a[66:], 16) & int(b[66:], 16)
    clear = bin(mask).count("1")
    return clear >= 40 and bin(bits & mask).count("1") <= 0.12 * clear


def same_upload(con, fp, own=""):
    """Up to 3 items whose first upload has this fingerprint (not item own, not galleries), to warn before a poster goes up twice."""
    if not FINGERPRINT.fullmatch(fp or ""):
        return []
    out = []
    for i in db.list_items(con):
        if str(i["id"]) == own or i["kind"] == "gallery" or not i["fp"] or i["fp"][0] != fp[0]:
            continue
        if i["fp"] == fp or fp[0] == "d" and same_picture(i["fp"], fp):
            out.append({"id": i["id"], "title": i["title"] or i["kind"], "status": i["status"], "ends_at": i["ends_at"]})
    return out[:3]


CARD_TYPES = ("general", "scholarship", "internship", "jobs", "training", "admission", "exam", "event")
FACT_LIMITS = {"type": 20, "who": 200, "action": 300, "contact": 200, "source": 200}


def clean_facts(facts, kind):
    """Key facts of a notice card or a poster (db.py ADDED_COLUMNS facts); {} when there are none."""
    if not facts:
        return {}
    if kind not in ("notice", "media") or not isinstance(facts, dict) or set(facts) - set(FACT_LIMITS) - {"points"}:
        raise ApiError(400, "Bad key facts")
    out = {k: v for k, n in FACT_LIMITS.items() if (v := clean_text(facts.get(k), k.capitalize(), n))}
    if out.get("type") and out["type"] not in CARD_TYPES:
        raise ApiError(400, "Unknown notice type")
    points = facts.get("points") or []
    if not isinstance(points, list) or len(points) > 3:
        raise ApiError(400, "Up to 3 key points")
    points = [p for p in (clean_text(p, "Key point", 200) for p in points) if p]
    if points:
        out["points"] = points
    return out


def clean_slots(slots, kind):
    """Counselling hours of one teacher: [{"d": weekday, 0 = Sunday, "from": "HH:MM", "to": "HH:MM"}], sorted."""
    slots = slots or []
    if kind != "counsel":
        if slots:
            raise ApiError(400, "Only counselling hours have weekly times")
        return []
    if not isinstance(slots, list) or not 1 <= len(slots) <= 14:
        raise ApiError(400, "Add at least one day and time (at most 14)")
    out = []
    for s in slots:
        if not isinstance(s, dict) or s.get("d") not in range(7) or isinstance(s.get("d"), bool):
            raise ApiError(400, "Choose a day for each time")
        a, b = s.get("from"), s.get("to")
        if not all(isinstance(t, str) and HHMM.fullmatch(t) for t in (a, b)):
            raise ApiError(400, "Give a start and an end time for each day")
        if b <= a:
            raise ApiError(400, "The end time must be after the start time")
        out.append({"d": s["d"], "from": a, "to": b})
    return sorted(out, key=lambda s: ((s["d"] + 6) % 7, s["from"]))  # Monday first


def reading_seconds(item, usual):
    """Seconds on screen for a new notice, from its words; None when the usual time is enough. Staff change it
    later in the editor. About 3 words a second, 2 for Urdu (Nastaliq reads slower on a screen), plus 4 s to
    find the start; rounded up to 5 s, at most 60. "Issued by" is left out: students don't read it."""
    f = item.get("facts") or {}
    text = " ".join([item["title"], item["body"], f.get("who", ""), f.get("action", ""), f.get("contact", ""), *f.get("points", [])])
    words = re.findall(r"[^\W_]+", text)
    urdu = sum(1 for w in words if re.search("[؀-ۿ]", w))
    s = min(60, math.ceil((4 + (len(words) - urdu) / 3 + urdu / 2) / 5) * 5)
    return s if s > usual else None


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
    out["pinned"] = 1 if kind in db.ROTATION and data.get("pinned") else 0
    if out["pinned"]:
        out["priority"] = "urgent"  # an emergency event is always red
    out["attention"] = 1 if out["priority"] == "urgent" and data.get("attention") else 0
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
    progs = data.get("programmes") or []
    if not isinstance(progs, list) or len(progs) > 20 or not all(
            isinstance(p, str) and re.fullmatch(r"[A-Za-z]{1,10}", p) for p in progs):
        raise ApiError(400, "Programmes: letters only, e.g. BSSE, BSCS")
    if progs and kind != "notice":
        raise ApiError(400, "Only a notice can be meant for some programmes")
    out["programmes"] = sorted({p.upper() for p in progs})
    if out["category"] not in KIND_CATEGORIES.get(kind, CATEGORIES):
        raise ApiError(400, {"lostfound": "Choose lost or found", "classchange": "Choose what changed",
                             "helpline": "Choose committee or helpline", "blood": "Choose the blood group"}.get(kind, "Unknown category"))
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
    if not isinstance(media, list) or len(media) > (GALLERY_MAX if kind == "gallery" else 20):
        raise ApiError(400, f"A gallery holds up to {GALLERY_MAX} photos" if kind == "gallery" else "Bad media list")
    for name in media:
        if not isinstance(name, str) or not MEDIA_NAME.match(name):
            raise ApiError(400, "Bad media file name")
        if not (config.MEDIA_DIR / name).is_file():
            raise ApiError(400, "An uploaded file is missing (server restarted?). Please upload it again.")
    out["media"] = media
    if kind in ("lostfound", "achievement") and (len(media) > 1 or any(not re.search(r"\.(jpe?g|png|webp|gif)$", m, re.I) for m in media)):
        raise ApiError(400, "Add one photo at most")
    if kind in ("classchange", "helpline", "blood") and media:
        raise ApiError(400, "This item has no photo")
    out["slots"] = clean_slots(data.get("slots"), kind)
    out["facts"] = clean_facts(data.get("facts"), kind)
    out["fp"] = data.get("fp") or ""
    if not (out["fp"] == "" or isinstance(out["fp"], str) and FINGERPRINT.fullmatch(out["fp"])):
        raise ApiError(400, "Bad fingerprint")
    if kind in ("notice", "media", "classchange") and out["event_date"]:  # a deadline or the day: it leaves after that day
        out["event_date"] = out["event_date"][:10]
        out["ends_at"] = out["ends_at"] or out["event_date"] + "T23:59"
    if kind in ("event", "calendar", "ticker", "countdown", "lostfound", "counsel", "classchange", "helpline", "achievement") and not out["title"]:
        raise ApiError(400, {"classchange": "Write the class or course", "achievement": "Write the student's name"}.get(kind, "Title is required"))
    if kind in ("event", "calendar", "countdown", "classchange") and not out["event_date"]:
        raise ApiError(400, "Date is required")
    if kind == "helpline" and not out["body"]:
        raise ApiError(400, "Write the phone number or contact")
    if kind == "blood" and not (out["location"] and out["body"]):
        raise ApiError(400, "Write the hospital and a contact number")
    if kind == "achievement" and not out["body"]:
        raise ApiError(400, "Write what the student achieved")
    if kind == "notice" and not (out["title"] or out["body"]):
        raise ApiError(400, "Write a title or some text")
    if kind == "media" and not media:
        raise ApiError(400, "Upload a file first")
    if kind == "gallery" and not media:
        raise ApiError(400, "Add at least one photo")
    if kind == "gallery" and any(not re.search(r"\.(jpe?g|png|webp|gif)$", m, re.I) for m in media):
        raise ApiError(400, "A gallery holds photos only (upload a PDF or video as a poster instead)")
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
            new[k] = clean_text(data[k], k, 20000 if k == "daily_skip" else 1000)
    if "slide_seconds" in new and not (new["slide_seconds"].isdigit() and 3 <= int(new["slide_seconds"]) <= 600):
        raise ApiError(400, "Slide seconds must be between 3 and 600")
    if "exam_papers" in new and not (new["exam_papers"].isdigit() and 4 <= int(new["exam_papers"]) <= 15):
        raise ApiError(400, "Papers on one slide must be between 4 and 15")
    for k in ("sleep_from", "sleep_until", "jamaat_fajr", "jamaat_zuhr", "jamaat_asr", "jamaat_maghrib", "jamaat_isha"):
        if new.get(k) and not HHMM.fullmatch(new[k]):
            raise ApiError(400, "Times must look like 22:00")
    if new.get("accent") and not re.fullmatch(r"#[0-9a-fA-F]{6}", new["accent"]):
        raise ApiError(400, "Accent must be a colour like #1f6feb")
    if new.get("logo") and not (MEDIA_NAME.match(new["logo"]) and (config.MEDIA_DIR / new["logo"]).is_file()):
        raise ApiError(400, "Logo file missing. Upload it again.")
    if "ticker_style" in new and new["ticker_style"] not in ("scroll", "static"):
        raise ApiError(400, "Unknown ticker style")
    if "motion" in new and new["motion"] not in ("lively", "calm", "off"):
        raise ApiError(400, "Unknown animation setting")
    if "language" in new and new["language"] not in ("en", "ur", "both"):
        raise ApiError(400, "Unknown language")
    if "off_days" in new and not set(filter(None, new["off_days"].split(","))) <= set(WEEKDAYS):
        raise ApiError(400, "Unknown day")
    if "holiday_off" in new and new["holiday_off"] not in ("0", "1"):
        raise ApiError(400, "Unknown holiday setting")
    if "prayers" in new and new["prayers"] not in ("0", "1"):
        raise ApiError(400, "Unknown prayer times setting")
    for k in ("daily_hadith", "daily_quran", "daily_code"):
        if k in new and new[k] not in ("0", "1"):
            raise ApiError(400, "Unknown setting for the slides of the day")
    for k in ("daily_hadith_s", "daily_quran_s", "daily_code_s"):
        if new.get(k) and not (new[k].isdigit() and 5 <= int(new[k]) <= 120):
            raise ApiError(400, "Seconds on screen must be between 5 and 120")
    if new.get("daily_skip"):
        texts = daily.read_json(daily.TEXTS)
        refs = {t["ref"] for k in daily.KINDS for t in texts.get(k) or []}
        # refs no longer in daily-texts.json (renamed or removed there) are dropped, so they can never block a save
        new["daily_skip"] = "\n".join(sorted(daily.skipped(new) & refs))
    for k in ("weather", "hijri"):
        if k in new and new[k] not in ("0", "1"):
            raise ApiError(400, "Unknown setting")
    if "hijri_offset" in new and new["hijri_offset"] not in ("-2", "-1", "0", "1", "2"):
        raise ApiError(400, "The Islamic date correction must be -2 to 2 days")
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
    if "cms_enabled" in new and new["cms_enabled"] not in ("0", "1"):
        raise ApiError(400, "Bad student card setting")
    if "cms_seconds" in new and not (new["cms_seconds"].isdigit() and 5 <= int(new["cms_seconds"]) <= 60):
        raise ApiError(400, "Student card seconds must be between 5 and 60")
    if "cms_probation" in new and not (re.fullmatch(r"[0-4](\.\d{1,2})?", new["cms_probation"])
                                       and float(new["cms_probation"]) <= 4):
        raise ApiError(400, "Probation CGPA must be a number from 0 to 4, e.g. 2.00")
    if "cms_credits" in new:
        try:
            cms.parse_credits(new["cms_credits"])
        except ValueError as e:
            raise ApiError(400, f"Credit hours not understood near \"{e}\": use whole numbers from 1 to 400")
    if "cms_reader_ms" in new and not (new["cms_reader_ms"].isdigit() and int(new["cms_reader_ms"]) <= 1000):
        raise ApiError(400, "Reader speed: a number of milliseconds up to 1000 (0 = off)")
    if "cms_cards_bought" in new and not (new["cms_cards_bought"].isdigit() and int(new["cms_cards_bought"]) <= 100000):
        raise ApiError(400, "Cards bought must be a number")
    for k in ("cms_per_hour", "cms_per_day"):
        if k in new and not (new[k].isdigit() and int(new[k]) <= 1000):
            raise ApiError(400, "Tap limits must be whole numbers from 0 to 1000 (0 = no limit)")
    if "cms_keep_hours" in new and not (new["cms_keep_hours"].isdigit() and int(new["cms_keep_hours"]) <= 24):
        raise ApiError(400, "Hours a summary is kept: a whole number from 0 to 24 (0 = not kept)")
    if "cms_forget_days" in new and not (new["cms_forget_days"].isdigit() and int(new["cms_forget_days"]) <= 3650):
        raise ApiError(400, "Days before an unused card is removed: 0 (never) to 3650")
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
        con = db.connect()
        try:  # a key turned off (lost laptop) must not come back with an older zip
            now = db.get_settings(con)
            keep = {k: now.get(k, "") for k in BACKUP_KEY_SETTINGS}
        finally:
            con.close()
        db.restore_from(dbtmp, keep)
        db.snapshot()
    except zipfile.BadZipFile:
        raise ApiError(400, "The backup zip is damaged.")
    finally:
        for p in config.TMP_DIR.glob(f"restore-{tok}*"):
            p.unlink(missing_ok=True)


def restore_files(z, tok, dbtmp):
    """Validate the zip's database into dbtmp and move its media files into place."""
    files, media = backup_entries(z)
    if shutil.disk_usage(config.DATA_DIR).free - sum(i.file_size for i in files) < config.MIN_FREE_BYTES:
        raise ApiError(507, "Not enough free storage to restore this backup.")
    check_backup_db(z, dbtmp)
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


def backup_entries(z):
    """The zip's files and its media files, or ApiError if it is not a notice board backup."""
    # app/ and conf/ hold the code and Pi settings for deploy/recover.sh; a restore here leaves them alone.
    files = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith(("app/", "conf/", "secrets/"))]
    media = [i for i in files if i.filename != "app.db"]
    if len(media) == len(files) or not all(
            i.filename.startswith("media/") and MEDIA_NAME.match(i.filename[6:]) for i in media):
        raise ApiError(400, "This zip is not a notice board backup.")
    return files, media


def check_backup_db(z, dbtmp):
    """Copy the zip's database to dbtmp and check it, or ApiError. Used by a restore and the Drive check."""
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
                # The board never makes triggers or views: in a crafted file they could re-create an
                # account after every change. Bad media lists would crash the display and the start-up sweep.
                if c.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger', 'view')").fetchone():
                    raise ApiError(400, "This backup's database was not made by a notice board.")
                for row in c.execute("SELECT media, screens FROM items"):
                    for v in map(json.loads, row):
                        if not isinstance(v, list) or not all(isinstance(n, str) for n in v):
                            raise ValueError
                # No account would leave the board open to whoever reaches the control panel first.
                accounts = c.execute("SELECT 1 FROM sqlite_master WHERE name = 'users'").fetchone() and \
                    c.execute("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1").fetchone()  # editors alone: no way back in
                if not accounts and not c.execute("SELECT 1 FROM settings WHERE key = 'password_hash'").fetchone():
                    raise ApiError(400, "This backup has no admin account.")
                ok = True
            finally:
                c.close()
    except (zipfile.BadZipFile, sqlite3.DatabaseError, ValueError, TypeError):  # ValueError: bad JSON
        pass
    if not ok:
        raise ApiError(400, "The database in this backup is damaged.")


def clock_ok(con):
    """Same rule as the display: the clock can't be earlier than the newest content was made."""
    newest = con.execute("SELECT MAX(created_at) FROM items").fetchone()[0] or ""
    return (time.localtime().tm_year >= 2025
            and newest <= time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() + 300)))


WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")  # time.tm_wday order


def holiday_today(con):
    """A published Academic calendar holiday covers today (display.js holidayToday applies the same rule)."""
    now = time.strftime("%Y-%m-%dT%H:%M")
    today = now[:10]
    rows = con.execute("SELECT * FROM items WHERE kind = 'calendar' AND category = 'holiday' AND status = 'published'")
    return any(r["event_date"][:10] <= today <= (r["end_date"] or r["event_date"])[:10] and is_live(r, now) for r in rows)


def screen_awake(con, test=True):
    """False during the nightly sleep hours, on weekly off days, on calendar holidays and during a screen
    test (Board control). Stays on with an emergency alert or a doubtful clock."""
    s = db.get_settings(con)
    if s.get("emergency", "").strip() or not clock_ok(con):
        return True
    if test and boardctl.screen_test_on():
        return False
    if WEEKDAYS[time.localtime().tm_wday] in s.get("off_days", "").split(","):
        return False
    if s.get("holiday_off") == "1" and holiday_today(con):
        return False
    start, end = s.get("sleep_from", ""), s.get("sleep_until", "")
    if not start or not end or start == end:
        return True
    now = time.strftime("%H:%M")
    asleep = start <= now < end if start < end else (now >= start or now < end)
    return not asleep


def minute(s, end=False):
    """A stored date or date-time as 'YYYY-MM-DDTHH:MM', to compare as text. A date alone covers its whole day."""
    s = s.replace(" ", "T")
    return (s + ("T23:59" if end else "T00:00") if len(s) == 10 else s)[:16]


def is_live(item, now):
    """Inside its 'show from' / 'show until' dates (the display applies the same rule, display.js isLive)."""
    return ((not item["starts_at"] or minute(item["starts_at"]) <= now)
            and (not item["ends_at"] or minute(item["ends_at"], True) >= now))


def update_warnings(con, t):
    """Updates from GitHub (deploy/pull-update.sh), for admins: the newest version did not start, or the board
    has not reached GitHub for a day (no internet, or a network that blocks ssh.github.com on port 443)."""
    if not (config.CONF_DIR / "update.conf").exists():
        return []
    out = []
    row = con.execute("SELECT action, detail FROM activity WHERE username = 'board' AND action IN "
                      "('installed a new version', 'new version failed') ORDER BY id DESC LIMIT 1").fetchone()
    if row and row["action"] == "new version failed":
        out.append(["warn", f"The new version {row['detail'][:7]} from GitHub did not start, so the board went back to"
                            " the previous version. It keeps that until a newer version is put on GitHub."])
    try:
        last = float((config.CONF_DIR / "update-checked").read_text())
    except (OSError, ValueError):
        return out  # not checked yet by this version of pull-update.sh
    hours = (t - last) / 3600
    if hours > 24 and clock_ok(con):
        ago = f"{int(hours // 24)} days" if hours >= 48 else f"{int(hours)} hours"
        out.append(["warn", f"The board has not reached GitHub for {ago}, so it gets no new versions. It needs internet,"
                            " and the network must allow ssh.github.com on port 443."])
    return out


def panel_warnings(con, admin):
    """Things staff should know without walking to the screen: [level, text] pairs for the panel's top.
    Level "warn" needs action; "info" is a reminder. The clock check is in admin.js (needs the browser's time)."""
    out = []
    t = time.time()
    now = time.strftime("%Y-%m-%dT%H:%M")
    soon = time.strftime("%Y-%m-%dT%H:%M", time.localtime(t + 2 * 86400))
    live = [i for i in db.list_items(con) if i["status"] == "published" and is_live(i, now)]

    s = db.get_settings(con)
    rotation = [i for i in live if not i["programmes"] and i["kind"] in ("notice", "media", "gallery")
                or (i["kind"] == "countdown" and i["event_date"] and minute(i["event_date"], True) >= now)]
    names = [n for n in s.get("screen_names", "").split(",") if n]
    # The unnamed screen only counts if there is one: with every Pi named, it would warn for ever.
    if not names or any(n == "" for _, n in SEEN.copy()):
        names.insert(0, "")
    for name in names:
        if not any(not i["screens"] or name in i["screens"] for i in rotation):
            who = f"The '{name}' screen" if name else "The main screen"
            out.append(["warn", f"{who} has nothing to show in its rotation (no live notice, poster or countdown)."])

    # Per screen name: quiet when any address with that name checked in lately (a Pi back on a new DHCP
    # address). Only the names set in Settings (and the unnamed main screen): made-up ?screen= names never warn.
    groups = {}
    for (ip, name), last in SEEN.copy().items():
        if name in names or name == "":
            groups.setdefault(name, []).append((last, ip))
    for name, seen in groups.items():
        # Only screens that ran for an hour: someone briefly opening /display in a browser is not a screen.
        ran = [(last, ip) for last, ip in seen if last - SEEN_SINCE.get((ip, name), last) > 3600]
        if ran and t - max(seen)[0] > 600:
            last, ip = max(ran)
            out.append(["warn", f"Screen {name or '(main)'} at {ip} stopped checking in {int((t - last) // 60)} minutes ago:"
                                " its Pi may be off or off the network. This goes away when it is back."])

    if shutil.disk_usage(config.DATA_DIR).free < 4 * config.MIN_FREE_BYTES:
        out.append(["warn", "Storage is almost full: delete old posters and videos (uploads stop below 500 MB free)."])

    if admin:
        laptop_on = bool(s.get("laptop_key_hash"))
        pc_on = bool(s.get("pc_key_hash"))
        if USB_STATUS["error"]:
            out.append(["warn", "USB backup failed: " + USB_STATUS["error"]])
        if not USB_STATUS["folder"]:  # after a boot the desktop mounts the stick after the server's first hourly look
            USB_STATUS["folder"] = str(find_usb_folder() or "")
        if CLOUD_STATUS["error"]:
            out.append(["warn", "Google Drive backup failed: " + CLOUD_STATUS["error"]])
        day, name, fault = (s.get("cloud_check", "").split("|") + ["", "", ""])[:3]
        if fault and CLOUD_STATUS["on"]:
            out.append(["warn", f"The Google Drive copy {name[20:30]} could not be restored when the board checked it"
                                f" on {day}: {fault} Older copies may still be good. Tell the person who looks after"
                                " the board. The board checks again tomorrow."])
        if not USB_STATUS["folder"] and not laptop_on and not pc_on and not CLOUD_STATUS["on"]:
            out.append(["warn", "All data is only on this Pi. Set up a USB, laptop or Google Drive backup (Settings > Backup)."])
        out += update_warnings(con, t)
        last = s.get("laptop_last", "")[:10] or s.get("laptop_since", "")  # never ran: count from the set-up day
        if laptop_on and last and last < time.strftime("%Y-%m-%d", time.localtime(t - 3 * 86400)):
            out.append(["warn", f"The laptop backup has not taken a copy since {last}. Is the laptop switched on and on"
                                " the campus network? Its backup-log.txt says why."])
        if cms.FORGET_HELD:
            out.append(["warn", f"{cms.FORGET_HELD} students' cards look unused, more than half of all students, so the"
                                " board removed nobody. Is the clock right? If they really left, remove them in"
                                " Student cards (A batch graduates)."])
        if pc_on and not config.PC_PASS.is_file():  # e.g. a board rebuilt from a plain zip: gpg can't encrypt
            out.append(["warn", "The office PC backup has no password on this board, so it can't make copies."
                                " Set up office PC backup again (Settings > Backup)."])
        last = s.get("pc_last", "")[:10] or s.get("pc_since", "")
        if pc_on and last and last < time.strftime("%Y-%m-%d", time.localtime(t - 3 * 86400)):
            out.append(["warn", f"The office PC backup has not taken a copy since {last}. Is the PC switched on and on"
                                " the campus network? Its backup-log.txt says why."])

    ending = [i for i in live if i["ends_at"] and minute(i["ends_at"], True) <= soon
              and i["kind"] not in ("classchange", "blood")]  # short-lived on purpose
    if ending:
        names = ", ".join((i["title"] or (i["body"] or "")[:40] or i["kind"]) for i in ending[:3])
        more = f" and {len(ending) - 3} more" if len(ending) > 3 else ""
        out.append(["info", f"Stop showing within 2 days: {names}{more}."])
    return out


def set_clock(epoch):
    """Set the Pi's time (control panel button, for a Pi without network time). Needs the helper that
    deploy/setup-pi.sh installs and allows through sudo."""
    if not os.path.exists(config.SET_CLOCK):
        raise ApiError(501, "Setting the clock only works on the Pi, after deploy/setup-pi.sh")
    try:
        subprocess.run(["sudo", "-n", config.SET_CLOCK, str(epoch)], check=True, timeout=20, capture_output=True)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as e:
        raise ApiError(500, f"Could not set the clock: {getattr(e, 'stderr', b'') or e}")


def describe(item):
    """Short label of an item for the activity log."""
    label = {"notice": "notice", "media": "poster/PDF/video", "gallery": "photo gallery", "countdown": "countdown", "event": "event",
             "calendar": "calendar entry", "ticker": "ticker message", "lostfound": "lost & found",
             "counsel": "counselling hours", "classchange": "class change", "helpline": "help contact",
             "blood": "blood needed", "achievement": "achievement"}.get(item["kind"], item["kind"])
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
        if ext == ".mp4":
            check_video(tmp)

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


# ---------- login limits, staff addresses ----------

# shortcut: failed logins are counted in memory, so a restart clears them; fine for one LAN board.
FAILS = {}  # ("ip", address) or ("user", name) -> [failure times]
FAILS_LOCK = threading.Lock()


def login_reserve(ip, username, known=False):
    """Count this attempt as a failure *before* the password check, so parallel guesses can't all slip
    under the limit. Returns (keys, 0) to go ahead, or (None, seconds_to_wait) if locked.
    known: this address logged in as this user before. The per-user limit (against guessing from many
    devices) does not apply to it, so students failing on purpose can't lock staff out of their own PCs."""
    now = time.time()
    limits = {("ip", ip): config.LOGIN_MAX_FAILS}
    if not known:
        limits[("user", username.lower())] = config.LOGIN_USER_MAX_FAILS
    with FAILS_LOCK:
        for k in list(FAILS):
            FAILS[k] = [t for t in FAILS[k] if now - t < config.LOGIN_WINDOW_S]
            if not FAILS[k]:
                del FAILS[k]
        for k, limit in limits.items():
            if len(FAILS.get(k, ())) >= limit:
                return None, FAILS[k][0] + config.LOGIN_WINDOW_S - now
        for k in limits:
            FAILS.setdefault(k, []).append(now)
    return list(limits), 0


SIGNUP_MAX = 300
SIGNUPS = {}  # address -> times of new phone sign-ups in the last hour (FAILS_LOCK)


def pc_pass_used(con):
    """"1" once the office PC has taken a copy with the current password: then it is never shown again.
    pc_last counts too, for boards from before pc_pass_used; both places that clear pc_last keep this."""
    s = db.get_settings(con)
    return "1" if s.get("pc_pass_used") == "1" or s.get("pc_last") else ""


def signup_allowed(addr):
    """At most SIGNUP_MAX new phones an hour from one address, so a script needs days, not minutes, to fill
    MAX_SUBS with made-up sign-ups and lock real students out. An IPv6 address counts by its /64: one phone
    owns a whole /64 and could change address for every sign-up. shortcut: a whole campus behind one address
    shares the limit; it is set high for a class signing up together. Lower it if made-up sign-ups show up."""
    try:
        if ipaddress.ip_address(addr).version == 6:
            addr = str(ipaddress.ip_network(addr + "/64", strict=False))
    except ValueError:
        pass  # a junk CF-Connecting-IP header: counted as it is
    now = time.time()
    with FAILS_LOCK:
        for k in list(SIGNUPS):
            SIGNUPS[k] = [t for t in SIGNUPS[k] if now - t < 3600]
            if not SIGNUPS[k]:
                del SIGNUPS[k]
        if len(SIGNUPS.get(addr, ())) >= SIGNUP_MAX:
            return False
        SIGNUPS.setdefault(addr, []).append(now)
    return True


def login_succeeded(keys):
    with FAILS_LOCK:
        for k in keys:
            FAILS.pop(k, None)


def parse_allow(text):
    """Networks allowed to use the control panel, or None for everyone. The Pi itself is always allowed.
    A bad value must not stop the server (screens depend on it): then only the Pi itself is allowed."""
    if not text.strip():
        return None
    nets = [ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128")]
    try:
        return nets + [ipaddress.ip_network(p.strip(), strict=False) for p in text.split(",") if p.strip()]
    except ValueError as e:
        print(f"ADMIN_ALLOW not understood ({e}). The control panel works only on the Pi itself until it is fixed.",
              flush=True)
        return nets


ADMIN_NETS = parse_allow(config.ADMIN_ALLOW)


def on_pi(addr):
    ip = ipaddress.ip_address(addr)
    return (ip.ipv4_mapped or ip).is_loopback if ip.version == 6 else ip.is_loopback


def setup_code(con):
    """While no account exists, creating the first admin from another computer needs this code, which only
    someone with access to the Pi can read (setup-pi.sh prints it). Otherwise a student on the same Wi-Fi
    could claim a new or emptied board before staff do. Returns "" once an account exists."""
    path = config.DATA_DIR / "setup-code"
    if con.execute("SELECT 1 FROM users LIMIT 1").fetchone():
        path.unlink(missing_ok=True)
        return ""
    code = path.read_text().strip() if path.exists() else ""
    if not re.fullmatch(r"[0-9a-f]{10}", code):  # a power cut can leave the file empty: "" would mean no code
        code = secrets.token_hex(5)
        db.write_atomic(path, code.encode(), config.TMP_DIR)
    return code
TLS_ON = False  # set by main() once the HTTPS listener is running


# ---------- full backup zip (download and USB) ----------

def app_files():
    """The app's own files: what deploy/push.sh copies (no data, hidden files or __pycache__)."""
    # Without DATA_DIR set (a dev PC or a test box) the board's keys sit in the app folder: never in a plain zip
    private = {p.resolve() for p, _ in secret_files()} | {(config.CONF_DIR / d).resolve() for d in ("gnupg", "tls")}
    for top, dirs, files in os.walk(config.APP_DIR):
        rel = Path(top).relative_to(config.APP_DIR)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__"
                         and not (rel == Path(".") and d == "data") and Path(top, d).resolve() != config.DATA_DIR
                         and Path(top, d).resolve() not in private)
        for f in sorted(files):
            if not f.startswith(".") and Path(top, f).resolve() not in private:
                yield Path(top, f), (rel / f).as_posix()


def secret_files():
    """(file, name in the zip) of the board's keys that exist: the student-card key, the Drive sign-in, the
    HTTPS certificate, the GitHub update key, the health alert and Slack addresses. Only the office PC copy carries them, and only encrypted
    (pc_backup_file), so recover.sh can put them back (decided 2026-12-10)."""
    # pc-backup.pass too: whoever opens the copy knows it already, and a rebuilt board then keeps making copies
    files = [(cms.KEY_PATH, "cms.key"), (config.CLOUD_CONF, "rclone.conf"), (config.PC_PASS, "pc-backup.pass")]
    files += [(config.CONF_DIR / n, n) for n in ("update-key", "update-key.pub", "update-known-hosts", "update.conf")]
    files += [(config.HEALTH_URL_FILE, "health-url"), (config.SLACK_URL_FILE, "slack-url"),
              (config.SLACK_BOARD_URL_FILE, "slack-board-url")]
    files += [(config.CONF_DIR / "tls" / n, "tls/" + n) for n in ("key.pem", "cert.pem", "openssl.cnf")]
    return [(p, "secrets/" + n) for p, n in files if p.is_file()]


def wifi_profiles():
    """(file name, bytes) of the Pi's Wi-Fi profiles, eduroam with its password, for the office PC copy, so a
    board rebuilt on campus joins the network by itself. [] off a Pi, or before the helper is set up."""
    if not os.path.exists(config.WIFI_EXPORT[-1]):
        return []
    try:
        r = subprocess.run(config.WIFI_EXPORT, capture_output=True, timeout=30)
        if r.returncode:
            print("Wi-Fi profiles not in the office PC copy:", r.stderr.decode(errors="replace").strip()[:200])
            return []
        with tarfile.open(fileobj=io.BytesIO(r.stdout)) as t:
            return [(m.name, t.extractfile(m).read()) for m in t.getmembers()
                    if m.isfile() and re.fullmatch(r"[\w .-]{1,100}\.nmconnection", m.name) and m.name[0] != "."]
    except (OSError, subprocess.TimeoutExpired, tarfile.TarError) as e:
        print("Wi-Fi profiles not in the office PC copy:", e)
        return []


def write_backup_zip(fileobj, keys=False):
    """Write a zip of a consistent database copy and all media to fileobj, plus the app (app/) and the Pi's
    setup options (conf/) so deploy/recover.sh can rebuild the board from it. Restore steps are in docs/backups.md.
    keys: add the board's keys (secrets/); only for a zip that streams straight into encryption."""
    snap = config.TMP_DIR / f"backup-{secrets.token_hex(8)}.db"
    try:
        db.copy_db(snap)
        with zipfile.ZipFile(fileobj, "w", zipfile.ZIP_STORED) as z:
            z.write(snap, "app.db")
            for p in sorted(config.MEDIA_DIR.iterdir()):
                if p.is_file():
                    z.write(p, "media/" + p.name)
            for p, rel in app_files():
                z.write(p, "app/" + rel)
            for name in ("setup-args", "screen.conf", "server.conf"):  # not the TLS key: only in secret_files()
                if (config.CONF_DIR / name).is_file():
                    z.write(config.CONF_DIR / name, "conf/" + name)
            for p, name in secret_files() if keys else ():
                z.write(p, name)
            for name, data in wifi_profiles() if keys else ():
                z.writestr("secrets/wifi/" + name, data)
    finally:
        snap.unlink(missing_ok=True)


def backup_size():
    """Bytes a full backup zip can take: the database and all media, plus room to spare."""
    return config.DB_PATH.stat().st_size + sum(p.stat().st_size for p in config.MEDIA_DIR.iterdir()) + (50 << 20)


def check_db():
    """A damaged database must not go into a backup: pruning would replace the good copies with it, day by day."""
    why = db.check_file(config.DB_PATH)
    if why != "ok":
        raise ApiError(500, f"No backup made: the database is damaged ({why}). Restore the newest good backup"
                            " (docs/backups.md).")


def pc_backup_file():
    """Today's full backup with the board's keys, encrypted with the office PC password (gpg, AES-256), as a
    file in TMP_DIR for the caller to send and delete. The clear zip only ever streams into gpg."""
    check_db()
    if not config.PC_PASS.is_file():
        raise ApiError(409, "The board has no office PC backup password. Set up office PC backup again (Settings > Backup).")
    need = backup_size()
    if shutil.disk_usage(config.TMP_DIR).free < need + config.MIN_FREE_BYTES:
        raise ApiError(507, f"Not enough space on the board for the backup (needs {need >> 20} MB free)")
    home = config.CONF_DIR / "gnupg"  # gpg's own folder; it holds no key
    home.mkdir(mode=0o700, exist_ok=True)
    out = config.TMP_DIR / f"pc-{secrets.token_hex(8)}.zip.gpg"  # db.sweep() removes it after a power cut
    with tempfile.TemporaryFile(dir=config.TMP_DIR) as err:
        try:
            p = subprocess.Popen([config.GPG, "--homedir", str(home), "--batch", "--yes", "--no-tty", "--quiet",
                                  "--pinentry-mode", "loopback", "--passphrase-file", str(config.PC_PASS),
                                  "--symmetric", "--cipher-algo", "AES256", "--compress-algo", "none",
                                  "--output", str(out)], stdin=subprocess.PIPE, stderr=err)
        except OSError:
            raise ApiError(500, "gpg is not installed on the board: sudo apt install gnupg")
        try:
            try:
                write_backup_zip(p.stdin, keys=True)
                p.stdin.close()
            except BrokenPipeError:
                pass  # gpg stopped: its exit code and message say why
            if p.wait(timeout=3 * 3600):
                err.seek(0)
                raise ApiError(500, "Encrypting the backup failed: " + (err.read().decode(errors="replace").strip()[-300:]
                                                                         or f"gpg exit {p.returncode}"))
        except BaseException:
            p.kill()
            out.unlink(missing_ok=True)
            raise
    return out


USB_STATUS = {"folder": "", "last": "", "error": "", "retry_at": 0}  # retry_at: time.monotonic(), as CLOUD_STATUS
TLS_ERROR = ""  # why HTTPS did not start, shown in Settings


def find_usb_folder(root=None):
    """A notice-board-backups folder at the top of a mounted drive under /media that is neither the data
    partition nor the system one, so a missing stick can never fill the SD card (or RAM, with overlayfs)."""
    root = root or config.USB_ROOT
    sd = {os.stat(config.DATA_DIR).st_dev, os.stat("/").st_dev}
    for d in sorted(root.glob("*/" + config.USB_FOLDER)) + sorted(root.glob("*/*/" + config.USB_FOLDER)):
        try:
            if d.is_dir() and os.path.ismount(d.parent) and os.stat(d).st_dev not in sd:
                return d
        except OSError:
            continue
    return None


def usb_backup(folder, keep=None):
    """Write today's backup zip into folder unless it is already there. Returns the new file name or None."""
    keep = keep or config.USB_KEEP
    for p in folder.glob(".nb-tmp-*"):  # left by a power cut during an earlier copy
        p.unlink(missing_ok=True)
    # The rebuild script sits next to the zips, so a dead SD card needs only this stick (docs/backups.md, "If the SD card dies").
    script = (config.APP_DIR / "deploy" / "recover.sh").read_bytes()
    if not (folder / "recover.sh").is_file() or (folder / "recover.sh").read_bytes() != script:
        db.write_atomic(folder / "recover.sh", script)  # its .nb-tmp-* name is swept above after a power cut
    name = f"notice-board-backup-{time.strftime('%Y-%m-%d')}.zip"
    zips = sorted(folder.glob("notice-board-backup-*.zip"))
    # Dated after today: made while the clock was set ahead by mistake (since fixed). recover.sh takes the
    # newest name and pruning keeps the newest names, so replace them with a copy dated today.
    ahead = [p for p in zips if p.name > name]
    if (folder / name).exists() and not ahead:
        return None
    check_db()  # before the pruning below
    for p in [p for p in zips if p.name < name][:-(keep - 1) or None]:
        p.unlink()  # make room first: keep-1 old copies plus the new one
    need = backup_size()
    if shutil.disk_usage(folder).free < need:
        raise OSError(f"Not enough space on the USB drive (needs {need >> 20} MB free)")
    tmp = folder / f".nb-tmp-{secrets.token_hex(4)}"
    try:
        with open(tmp, "wb") as f:
            write_backup_zip(f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, folder / name)
    finally:
        tmp.unlink(missing_ok=True)
    for p in ahead:  # only now that today's copy is safe
        p.unlink()
    try:
        db.fsync_dir(folder)
    except OSError:
        pass
    return name


CLOUD_STATUS = {"on": False, "last": "", "error": "", "retry_at": 0}


def rclone(*args, timeout=300):
    r = subprocess.run([config.RCLONE, "--config", str(config.CLOUD_CONF), *args],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise OSError(((r.stderr or "").strip().splitlines() or ["rclone failed"])[-1][:300])
    return r.stdout


# The Drive zip and the office PC copy each need room for a whole backup on /data: one at a time, or the two
# could fill the stick together (database writes would fail until they are gone).
BIG_ZIP = threading.Lock()


def cloud_backup(keep=None):
    """Upload today's backup zip to Google Drive (rclone encrypts it) unless it is already there, and keep
    the newest `keep` copies. Returns today's file name."""
    if not BIG_ZIP.acquire(blocking=False):
        raise OSError("the office PC copy is being made; trying again later")
    try:
        return _cloud_backup(keep)
    finally:
        BIG_ZIP.release()


def _cloud_backup(keep):
    keep = keep or config.CLOUD_KEEP
    name = f"notice-board-backup-{time.strftime('%Y-%m-%d')}.zip"
    files = rclone("lsf", "--files-only", config.CLOUD_REMOTE).split()
    # The student-card key goes up too, encrypted like the zips (decided 2026-12-10: 400+ students can't enrol
    # again). Named by its hash and never deleted, so a new key on a rebuilt board can't replace the one the
    # restored students need. It stays out of plain zips: those also go to USB sticks and laptops unencrypted.
    if cms.KEY_PATH.is_file():
        kname = "cms-key-" + hashlib.sha256(cms.KEY_PATH.read_bytes()).hexdigest()[:12] + ".key"
        if kname not in files:
            rclone("copyto", str(cms.KEY_PATH), config.CLOUD_REMOTE + kname)
    have = sorted(n for n in files if n.startswith("notice-board-backup-") and n.endswith(".zip"))
    if name in have and not [n for n in have if n > name]:
        return name
    check_db()
    if time.monotonic() < CLOUD_STATUS["retry_at"]:  # the last upload failed (Drive full?): see below
        raise OSError(CLOUD_STATUS["error"] or "the last upload failed; trying again later")
    need = backup_size()
    if shutil.disk_usage(config.TMP_DIR).free < need + config.MIN_FREE_BYTES:
        raise OSError(f"Not enough space on the board for the backup zip (needs {need >> 20} MB free)")
    # The oldest go before the upload, down to keep - 1, so a Drive that holds 7 copies but not 8 doesn't stay
    # full for good. Deleted for good, not to Drive's Trash: trashed files count against the 15 GB for 30 days.
    gone = lambda n: rclone("--drive-use-trash=false", "deletefile", config.CLOUD_REMOTE + n)
    for n in [n for n in have if n < name][:-(keep - 1) or None]:
        gone(n)
    tmp = config.TMP_DIR / f"cloud-{secrets.token_hex(8)}.zip"  # db.sweep() removes it after a power cut
    try:
        with open(tmp, "wb") as f:
            write_backup_zip(f)
        try:
            rclone("copyto", str(tmp), config.CLOUD_REMOTE + name, timeout=3 * 3600)
        except Exception:
            # With Drive full, every hour would write the whole zip to the data stick again (gigabytes a day).
            # Wait 6 hours instead.
            CLOUD_STATUS["retry_at"] = time.monotonic() + 6 * 3600
            raise
        CLOUD_STATUS["retry_at"] = 0
    finally:
        tmp.unlink(missing_ok=True)
    # Dated after today (clock was set ahead by mistake) go only once today's copy is up, as on the USB stick.
    for n in [n for n in have if n > name]:
        gone(n)
    return name


UP_SINCE = time.monotonic()


def network_time_wait():
    """True while the board should wait for network time before the Drive backup: after a power cut the clock
    can be an hour behind until it syncs, and Google then refuses with "Invalid Credentials". Only where
    systemd-timesyncd runs (not on a PC, not with chrony), and only for 15 minutes after a start, so a network
    that blocks network time still gets its backup tried."""
    d = config.TIMESYNC_DIR
    return d.is_dir() and not (d / "synchronized").exists() and time.monotonic() - UP_SINCE < 900


def cloud_check(con):
    """Every CLOUD_CHECK_DAYS: download the newest Drive copy, decrypt it and check it as a restore would,
    changing nothing. The result is kept in settings (cloud_check = "day|file|fault", fault empty when it
    passed), so power cuts neither skip it nor repeat it; after a fault it is checked again the next day.
    A network or rclone failure raises, and is tried again the next hour: only a bad copy warns."""
    day, name, fault = (db.get_settings(con).get("cloud_check", "").split("|") + ["", "", ""])[:3]
    today = time.strftime("%Y-%m-%d")
    due = time.strftime("%Y-%m-%d", time.localtime(time.time() - (1 if fault else config.CLOUD_CHECK_DAYS) * 86400))
    if due < day <= today:
        return None
    have = sorted(n for n in rclone("lsf", "--files-only", config.CLOUD_REMOTE).split()
                  if n.startswith("notice-board-backup-") and n.endswith(".zip"))
    if not have:
        return None
    name = have[-1]
    size = json.loads(rclone("size", "--json", config.CLOUD_REMOTE + name))["bytes"]
    if shutil.disk_usage(config.TMP_DIR).free < 2 * size + config.MIN_FREE_BYTES:
        return None  # the backup itself warns about space
    tok = secrets.token_hex(8)
    zpath, dbtmp = config.TMP_DIR / f"cloudcheck-{tok}.zip", config.TMP_DIR / f"cloudcheck-{tok}.db"  # db.sweep() removes them after a power cut
    fault = ""
    try:
        try:
            rclone("copyto", config.CLOUD_REMOTE + name, str(zpath), timeout=3 * 3600)
        except OSError as e:
            if not re.search(r"decrypt|encrypted|bad password", str(e), re.I):
                raise
            fault = f"it cannot be decrypted ({e})."
        if not fault:
            try:
                with zipfile.ZipFile(zpath) as z:
                    backup_entries(z)
                    bad = z.testzip()  # reads every file and checks its checksum
                    if bad:
                        raise ApiError(400, f"the file {bad} in it is damaged.")
                    if "app/server.py" not in z.namelist():
                        raise ApiError(400, "it has no copy of the app, which deploy/recover.sh needs.")
                    check_backup_db(z, dbtmp)
            except (zipfile.BadZipFile, EOFError):
                fault = "it is not a readable zip file."
            except ApiError as e:
                fault = e.message[0].lower() + e.message[1:]
    finally:
        zpath.unlink(missing_ok=True)
        dbtmp.unlink(missing_ok=True)
    db.set_settings(con, {"cloud_check": f"{today}|{name}|{fault.replace('|', '/')}"})
    return fault


# ---------- HTTP ----------

class CountingReader:
    """The request body stream, counting what the handler read of it, so an error answer can skip the rest."""
    def __init__(self, f):
        self.f, self.n = f, 0

    def read(self, size=-1):
        data = self.f.read(size)
        self.n += len(data)
        return data

    def __getattr__(self, name):  # readline etc. for the next request on this connection
        return getattr(self.f, name)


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

    BUMPS = True  # successful writes wake the screens (bump_changes)

    def send_response(self, code, message=None):
        self.status = code
        super().send_response(code, message)

    def handle_any(self, method):
        url = urlparse(self.path)
        self.query = parse_qs(url.query)
        self.con = None
        self.status = 0
        self.rfile = CountingReader(getattr(self.rfile, "f", self.rfile))
        try:
            if method not in ("GET", "HEAD"):
                origin = self.headers.get("Origin")
                if origin and urlparse(origin).netloc != self.headers.get("Host"):
                    raise ApiError(403, "Cross-site request refused")
            self.route(method, url.path)
        except ApiError as e:
            self.skip_body()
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
            if self.BUMPS and method not in ("GET", "HEAD") and 200 <= self.status < 400:
                bump_changes()

    def skip_body(self):
        """Reads the unread rest of a refused request's body. Closing with it unread resets the connection, so
        the browser shows a network error instead of the message (e.g. "Please log in" on an upload)."""
        left = int(self.headers.get("Content-Length") or 0) - self.rfile.n
        if left > 256 * 1024 * 1024:
            self.close_connection = True  # too much to read for an error: the client may see a reset
            return
        try:
            while left > 0:
                chunk = self.rfile.read(min(1 << 20, left))
                if not chunk:
                    break
                left -= len(chunk)
        except OSError:
            self.close_connection = True

    @property
    def db(self):
        if not self.con:
            self.con = db.connect()
        return self.con

    # ----- responses -----

    def send_json(self, obj, code=200, extra_headers=(), etag=False):
        body = json.dumps(obj).encode()
        if etag:  # the browser may keep a copy but must ask each time; unchanged content costs a 304
            # Chrome only revalidates HTTP/1.1 responses; the connection still closes like every other reply.
            self.protocol_version = "HTTP/1.1"
            tag = '"' + hashlib.sha256(body).hexdigest()[:32] + '"'
            extra_headers = [*extra_headers, ("ETag", tag), ("Connection", "close")]
            if self.headers.get("If-None-Match") == tag:
                self.send_response(304)  # a 304 has no body and no Content-Length
                self.send_header("Cache-Control", "no-cache")
                self.send_header("ETag", tag)
                self.send_header("Connection", "close")
                self.end_headers()
                return
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache" if etag else "no-store")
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

    @property
    def tls(self):
        return isinstance(self.connection, ssl.SSLSocket)

    def https_url(self, path):
        host = urlparse("//" + self.headers.get("Host", "")).hostname or "localhost"
        if ":" in host:
            host = f"[{host}]"
        return f"https://{host}:{config.HTTPS_PORT}{path}"

    def require_staff(self):
        """The control panel only from allowed addresses, and only over HTTPS once HTTPS is on."""
        if ADMIN_NETS is not None:
            ip = ipaddress.ip_address(self.client_address[0])
            if ip.version == 6 and ip.ipv4_mapped:
                ip = ip.ipv4_mapped
            if not any(ip in n for n in ADMIN_NETS):
                raise ApiError(403, "The control panel can only be used from staff computers")
        if TLS_ON and not self.tls:
            raise ApiError(403, "Use the secure address: " + self.https_url("/admin"))

    def require_admin(self):
        if self.user["role"] != "admin":
            raise ApiError(403, "Only an admin can do this")

    def log(self, action, detail=""):
        db.log(self.db, self.user["username"], action, detail)

    def card_code(self, data, reg_no):
        """The card code sent with an enrolment or link ('' = none), refused when it opens another student
        (without a card: when this roll number is another student's card number)."""
        card = re.sub(r"\s", "", str(data.get("card") or ""))
        if card and not cms.CARD.fullmatch(card):
            raise ApiError(400, "Card number: 4 to 32 letters and digits")
        owner = cms.card_owner(self.db, card or reg_no)
        if owner and owner.upper() != reg_no.upper():
            raise ApiError(409, f"This card is already linked to {owner}")
        lost = card and cms.lost_card(self.db, card)
        if lost and lost["reg_no"].upper() != reg_no.upper():  # its owner may have it back; anyone else: free it first
            raise ApiError(409, f"This card was reported lost by {lost['reg_no'] or 'a former student'}. If it turned up, free it under Card handed back first.")
        return card

    def programme_notices(self, reg_no):
        """Live notices meant for this student's programme (title and text only), for their tap screen."""
        prog = cms.programme(reg_no)
        now = time.strftime("%Y-%m-%dT%H:%M") if clock_ok(self.db) else None
        return [{"title": i["title"], "body": push.item_text(i)} for i in db.list_items(self.db)
                if i["status"] == "published" and prog in i["programmes"] and (not now or is_live(i, now))][:3]

    def new_session_cookie(self, user_id):
        tok = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO sessions(token_hash, expires_at, user_id) VALUES (?, ?, ?)",
                        (token_hash(tok), time.time() + config.SESSION_DAYS * 86400, user_id))
        # Secure over HTTPS: cookies ignore ports, so without it the browser would also send it to plain-HTTP /display.
        return ("Set-Cookie", f"sid={tok}; HttpOnly; SameSite=Strict; Path=/; "
                              f"Max-Age={config.SESSION_DAYS * 86400}" + ("; Secure" if self.tls else ""))

    def needs_approval(self):
        return self.user["role"] != "admin" and db.get_settings(self.db).get("require_approval") == "1"

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= 1 << 20:  # -1 would read until the client stops sending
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

        if parts and parts[0] == "admin":
            if TLS_ON and not self.tls and method in ("GET", "HEAD"):
                return self.redirect(self.https_url("/admin"))
            self.require_staff()

        if method in ("GET", "HEAD"):
            if not parts:
                return self.redirect("/display")
            if parts[0] in ("display", "admin") and len(parts) == 1:
                return self.serve_file(config.STATIC_DIR / parts[0] / "index.html")
            # no backslash: on Windows (dev PC) x\..\..\data\app.db would climb out of the folder;
            # no colon: there C:server.py is a file in the working folder, wherever the path points
            if parts[0] in STATIC_ROOTS and len(parts) == 2 and not parts[1].startswith(".") and not set("\\:") & set(parts[1]):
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
            s = db.get_settings(self.db)
            if not self.query.get("preview"):  # the control panel's preview is not a screen
                key, t = (self.client_address[0], screen), time.time()
                if key not in SEEN and len(SEEN) >= 200:  # requests with made-up names must not fill memory
                    for k in [k for k, last in SEEN.copy().items() if t - last > 3600]:
                        SEEN.pop(k, None)
                        SEEN_SINCE.pop(k, None)
                # Screens named in Settings (and the unnamed one) get 200 more places than made-up names.
                known = screen in s.get("screen_names", "").split(",") + [""]
                if key in SEEN or len(SEEN) < (400 if known else 200):
                    SEEN[key] = t
                    SEEN_SINCE.setdefault(key, t)
            today_texts = daily.public(s)  # needs daily_skip, which is private: before the settings are cut down
            s = {k: s.get(k, "") for k in db.PUBLIC_SETTINGS}
            have = {p.name for p in config.MEDIA_DIR.iterdir()}
            if s["logo"] not in have:
                s["logo"] = ""
            items = []
            # Scheduled and expired items stay private (unless the clock is doubtful: then the display shows
            # everything rather than nothing). The screen picks up an item within 30 s of its start time.
            now = time.strftime("%Y-%m-%dT%H:%M") if clock_ok(self.db) else None
            for it in db.list_items(self.db):
                if it["status"] != "published" or (it["screens"] and screen not in it["screens"]) or it["programmes"]:
                    continue  # programme notices show only on those students' card taps
                if now and not is_live(it, now):
                    continue
                del it["created_by"]  # staff user names are not for the public
                it["media"] = [m for m in it["media"] if m in have]  # a restored backup may miss files
                if it["kind"] not in ("media", "gallery") or it["media"]:
                    items.append(it)
            # Exams: yesterday's to tomorrow's papers (the screen picks today's by its own clock), and each date
            # sheet's exam period in the Academic calendar, unless staff already added one there.
            t = time.time()
            days = [time.strftime("%Y-%m-%d", time.localtime(t + d * 86400)) for d in (-1, 0, 1)]
            papers, periods = db.exam_display(self.db, days)
            for p in periods:
                if not any(i["kind"] == "calendar" and i["category"] == "exam" and i["event_date"]
                           and i["event_date"][:10] <= p["last"] and (i["end_date"] or i["event_date"])[:10] >= p["first"]
                           for i in items):
                    items.append({"id": -p["id"], "kind": "calendar", "category": "exam", "title": p["title"],
                                  "event_date": p["first"], "end_date": p["last"], "starts_at": None, "ends_at": None,
                                  "media": [], "screens": [], "priority": "normal", "sort": 0})
            wx = weather.current() if s.get("weather") == "1" else None
            return self.send_json({"settings": s, "items": items, "daily": today_texts, "exams": papers, "weather": wx}, etag=True)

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
            # screens follow this clock, and reload when "started" changes (display.js)
            return self.send_json({"ok": True, "now": time.time(), "started": STARTED})

        if route == ("GET", "changes"):  # display.js waits here; no database, so a waiting screen costs a thread only
            return self.send_json({"v": changes_since((self.query.get("since") or [""])[0])})

        if route == ("GET", "screen"):  # polled by deploy/kiosk.sh to switch the HDMI output
            on = screen_awake(self.db)
            if self.client_address[0] in ("127.0.0.1", "::1"):  # this Pi's own kiosk: for the screen test
                boardctl.polled(on)
            return self.send_json({"on": on})

        # A card tap from the display on the Pi itself (the kiosk browser types the card code). Before
        # require_staff: the kiosk uses plain HTTP even when the panel is HTTPS-only. From any other
        # address it is refused, or anyone on the network could read a student's summary by roll number.
        # Except an admin testing taps: /display opened in a browser logged in to the panel, with a reader on that
        # computer. Every such tap goes to the activity log, as it shows a student's data on a staff computer.
        if route == ("POST", "tap"):
            tester = None
            if not on_pi(self.client_address[0]):
                self.require_staff()
                tester = self.current_user()
                if not tester or tester["role"] != "admin":
                    raise ApiError(403, "Cards work only on the board itself, or on a computer logged in to the panel as an admin")
            data = self.read_json()
            code = str(data.get("code") or "").strip()  # in the body: request paths can reach the log
            if not 3 <= len(code) <= 40:
                raise ApiError(400, "Bad card")
            gap = data.get("gap_ms")
            gap = gap if isinstance(gap, int) and not isinstance(gap, bool) and gap >= 0 else None
            if cms.capture_take(self.db, code, gap):  # staff are enrolling with this reader: works with taps off too
                return self.send_json({"captured": True})
            if db.get_settings(self.db).get("cms_enabled") != "1":
                raise ApiError(404, "Student cards are off")
            st, result = cms.tap(self.db, code, gap)  # a "remove" flag from an older board page is ignored
            if tester:
                db.log(self.db, tester["username"], "tested a card tap",
                       result.get("reg_no") or f"no summary ({result.get('error', st)})")
            if st == 200 and "reg_no" in result:
                result = {**result, "notices": self.programme_notices(result["reg_no"])}  # a copy: RECENT keeps the original
            if not tester and cms.watching():  # a staff computer shows board taps: the board says so to the student
                cms.watch_put(st, result)
                if st == 200:
                    result = {**result, "watched": True}
            return self.send_json(result, st)

        # Everything below is the control panel.
        self.require_staff()

        # The office PC (deploy/pc-backup.py) gets only encrypted copies with its own key, and recover.sh beside them.
        # The laptop backup task (deploy/laptop-backup.ps1) downloads with its key instead of a login.
        auth = self.headers.get("Authorization", "")
        if route in (("GET", "backup"), ("GET", "backup/recover.sh")) and auth.startswith("Bearer "):
            s, key = db.get_settings(self.db), token_hash(auth[7:].strip())
            if s.get("pc_key_hash") and hmac.compare_digest(key, s["pc_key_hash"]):
                if s.get("pc_allow") and self.client_address[0] != s["pc_allow"]:
                    raise ApiError(403, "This backup key works only from the office PC's address (Settings > Backup)")
                if route[1] == "backup/recover.sh":
                    return self.serve_file(config.APP_DIR / "deploy" / "recover.sh")
                return self.send_pc_backup()
            if route[1] != "backup" or not s.get("laptop_key_hash") or not hmac.compare_digest(key, s["laptop_key_hash"]):
                raise ApiError(401, "Wrong or old backup key")
            self.send_backup()
            if self.command != "HEAD":  # only reached when the whole zip was sent
                db.set_settings(self.db, {"laptop_last": f"{time.strftime('%Y-%m-%d %H:%M')} from {self.client_address[0]}"})
            return

        if route == ("GET", "me"):
            user = self.current_user()
            needs_setup = not self.db.execute("SELECT 1 FROM users LIMIT 1").fetchone()
            return self.send_json({"authed": bool(user), "needs_setup": needs_setup, "user": user,
                                   "needs_code": needs_setup and not on_pi(self.client_address[0])
                                   and bool(setup_code(self.db))})  # also makes sure the code file exists

        if route == ("POST", "setup"):
            data = self.read_json()
            username = (data.get("username") or "admin").strip()
            pw = data.get("password") or ""
            if not USERNAME.match(username):
                raise ApiError(400, "User name: 2-30 letters, digits, dots, dashes or underscores")
            if len(pw) < 8:
                raise ApiError(400, "Password must be at least 8 characters")
            code = setup_code(self.db)
            if code and not on_pi(self.client_address[0]) and not hmac.compare_digest(
                    str(data.get("code") or "").strip().lower().encode(), code.encode()):
                time.sleep(1)  # slow down guessing
                raise ApiError(403, "Wrong setup code. On the Pi: cat /data/notice-board/data/setup-code")
            self.db.execute("BEGIN IMMEDIATE")
            if self.db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                self.db.execute("ROLLBACK")
                raise ApiError(403, "Setup is already done")
            uid = self.db.execute("INSERT INTO users(username, password_hash, role) VALUES (?, ?, 'admin')",
                                  (username, hash_password(pw))).lastrowid
            db.log(self.db, username, "set up the board")
            self.db.execute("COMMIT")
            setup_code(self.db)  # removes the code file
            return self.send_json({"ok": True}, extra_headers=[self.new_session_cookie(uid)])

        if route == ("POST", "login"):
            self.BUMPS = False  # logging in or out changes nothing on the screens (and anyone can call logout)
            data = self.read_json()
            username = (data.get("username") or "admin").strip()
            known = self.db.execute(
                "SELECT 1 FROM activity WHERE username = ? COLLATE NOCASE AND action = 'logged in' AND detail = ?"
                " AND at > datetime('now', '-60 days') LIMIT 1", (username, self.client_address[0])).fetchone()
            keys, wait = login_reserve(self.client_address[0], username, bool(known))
            if not keys:
                raise ApiError(429, f"Too many failed logins. Try again in {int(wait // 60) + 1} minutes.")
            user = db.get_user(self.db, username=username)
            # a made-up hash for unknown names: the same scrypt time, so timing does not show which names exist
            if not check_password(data.get("password") or "", user["password_hash"] if user else DUMMY_HASH) or not user:
                time.sleep(1)  # slow down guessing
                raise ApiError(401, "Wrong user name or password")
            login_succeeded(keys)
            db.log(self.db, user["username"], "logged in", self.client_address[0])
            return self.send_json({"ok": True}, extra_headers=[self.new_session_cookie(user["id"])])

        if route == ("POST", "logout"):
            self.BUMPS = False
            tok = self.session_token()
            if tok:
                self.db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(tok),))
            return self.send_json({"ok": True}, extra_headers=[
                ("Set-Cookie", "sid=; Path=/; Max-Age=0" + ("; Secure" if self.tls else ""))])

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
            if item["kind"] == "notice" and item["duration_s"] is None:
                usual = db.get_settings(self.db).get("slide_seconds", "10")
                item["duration_s"] = reading_seconds(item, int(usual) if usual.isdigit() else 10)
            status = "pending" if self.needs_approval() else "published"
            item_id = db.create_item(self.db, item, status, me["username"])
            self.log("added" + (" (waiting for approval)" if status == "pending" else ""), describe(item))
            return self.send_json({"id": item_id, "status": status})

        # Exam date sheets: the PDF is read into a proposal, a person checks it in the panel, then saves it.
        if route == ("GET", "datesheets"):
            return self.send_json({"sheets": db.list_sheets(self.db)})
        if route == ("POST", "datesheets/parse"):
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= config.MAX_BYTES["pdf"]:
                raise ApiError(413, f"The PDF must be under {config.MAX_BYTES['pdf'] // 1024 // 1024} MB")
            tmp = config.TMP_DIR / ("sheet-" + secrets.token_hex(8))
            try:
                receive(self.rfile, length, tmp)
                with open(tmp, "rb") as f:
                    if not magic_ok("pdf", ".pdf", f.read(16)):
                        raise ApiError(415, "This is not a PDF file")
                return self.send_json(examsheet.parse_pdf(tmp))
            except ValueError as e:
                raise ApiError(400, str(e))
            finally:
                tmp.unlink(missing_ok=True)
        m = re.fullmatch(r"datesheets(?:/(\d+))?", api)
        if m and method in ("POST", "PUT", "DELETE") and bool(m[1]) == (method != "POST"):
            sheet_id = int(m[1]) if m[1] else None
            old = next((s for s in db.list_sheets(self.db) if s["id"] == sheet_id), None) if sheet_id else None
            if sheet_id and not old:
                raise ApiError(404, "Date sheet not found")
            if old and old["status"] == "published" and self.needs_approval():
                raise ApiError(403, "While approval is on, only an admin can change or delete a published date sheet")
            if method == "DELETE":
                db.delete_sheet(self.db, sheet_id)
                self.log("deleted date sheet", old["title"])
                return self.send_json({"ok": True})
            data = self.read_json()
            title = clean_text(data.get("title"), "Title", 120)
            if not title:
                raise ApiError(400, "Give the date sheet a title, e.g. Mid Term Examinations Fall 2026")
            try:
                papers = examsheet.validate(data.get("papers"))
            except ValueError as e:
                raise ApiError(400, str(e))
            status = ("pending" if self.needs_approval() else "published") if data.get("publish") else "draft"
            sheet_id = db.save_sheet(self.db, sheet_id, title, papers, status, me["username"])
            self.log(("edited" if old else "added") + " date sheet" + {"draft": " (draft)", "pending": " (waiting for approval)"}.get(status, ""),
                     f"{title}, {len(papers)} papers")
            return self.send_json({"id": sheet_id, "status": status})

        if route == ("POST", "import"):
            kind = (self.query.get("kind") or [""])[0]
            if kind not in importer.TEMPLATES:
                raise ApiError(400, "Import works for the calendar, events, counselling hours and Proud of you")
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
            # Counselling hours come again each semester: a teacher already in the list gets the new times and
            # room (a paused one stays paused), not a second entry. Matched by name, spaces and case ignored.
            same = lambda t: " ".join(t.split()).casefold()  # noqa: E731
            old = {}
            if kind == "counsel":
                for i in reversed(db.list_items(self.db)):
                    if i["kind"] == "counsel":
                        old[same(i["title"])] = i
            updates = [(old[same(i["title"])], i) for i in items if same(i["title"]) in old]
            for o, i in updates:
                if o["status"] in ("published", "paused") and self.needs_approval():
                    errors.append(f"{i['title']} is already in the list. While approval is on, only an admin can change it.")
            if self.query.get("commit"):
                if errors:
                    raise ApiError(400, "Fix the errors first")
                status = "pending" if self.needs_approval() else "published"
                # Only the times change, and the room when the file gives one: the name as typed in the panel,
                # Show from/until and the screens stay.
                keep = lambda o, i: {**{f: o[f] for f in db.FIELDS}, "slots": i["slots"], "location": i["location"] or o["location"]}  # noqa: E731
                db.create_items(self.db, [i for i in items if same(i["title"]) not in old], status, me["username"],
                                [(o["id"], keep(o, i), status if status == "pending" or o["status"] != "paused" else "paused")
                                 for o, i in updates])
                label = {"counsel": "counselling hours", "achievement": "achievement"}.get(kind, kind)
                self.log(f"imported {len(items)} {label} entries" + (f" ({len(updates)} updated)" if updates else ""), name)
            return self.send_json({"items": items, "errors": errors, "updates": [i["title"] for _, i in updates]})

        m = re.fullmatch(r"items/(\d+)(/move|/approve|/push|/pause|/emergency)?", api)
        if m:
            item_id = int(m[1])
            old = db.get_item(self.db, item_id)
            if not old:
                raise ApiError(404, "Item not found")
            if method == "POST" and m[2] == "/move":
                db.move_item(self.db, item_id, -1 if self.read_json().get("dir") == "up" else 1)
                return self.send_json({"ok": True})
            if method in ("PUT", "DELETE") and not m[2] and old["status"] in ("published", "paused") and self.needs_approval():
                # Otherwise an editor could take down (or, with its files, destroy) approved content unreviewed.
                raise ApiError(403, "While approval is on, only an admin can change or delete a published item."
                                    " Add a new one instead; an admin approves it and removes the old one.")
            if method == "POST" and m[2] == "/approve":
                self.require_admin()
                db.set_status(self.db, item_id, "published")
                self.log("approved", describe(old) + (f" by {old['created_by']}" if old["created_by"] else ""))
                return self.send_json({"ok": True})
            if method == "POST" and m[2] in ("/pause", "/emergency"):
                if self.needs_approval():  # like editing: it takes approved content off the screen unreviewed
                    raise ApiError(403, "While approval is on, only an admin can pause an item or make it an emergency")
                if old["status"] == "pending":
                    raise ApiError(400, "Approve it first")
                on = bool(self.read_json().get("on"))
                if m[2] == "/pause":
                    db.set_status(self.db, item_id, "paused" if on else "published")
                    self.log("paused" if on else "resumed", describe(old))
                    return self.send_json({"ok": True})
                if old["kind"] not in db.ROTATION:
                    raise ApiError(400, "Only a notice, poster, gallery or countdown can be an emergency event")
                if on:  # with no end date, only until the end of today, like the editor's checkbox (the display makes it red)
                    self.db.execute("UPDATE items SET pinned = 1, ends_at = COALESCE(ends_at, ?) "
                                    "WHERE id = ?", (time.strftime("%Y-%m-%dT23:59"), item_id))
                else:
                    self.db.execute("UPDATE items SET pinned = 0 WHERE id = ?", (item_id,))
                self.log("made an emergency event" if on else "ended the emergency event", describe(old))
                return self.send_json({"ok": True})
            if method == "POST" and m[2] == "/push":
                if not push.enabled():
                    raise ApiError(503, "Phone notifications are not set up on this board")
                if self.needs_approval():
                    raise ApiError(403, "While approval is on, only an admin can send to phones")
                if not clock_ok(self.db):  # push services refuse a board whose signed tokens carry the wrong time
                    raise ApiError(409, "The board's clock is wrong. Fix it first (see the warning at the top).")
                if old["status"] != "published" or not is_live(old, time.strftime("%Y-%m-%dT%H:%M")):
                    raise ApiError(400, "Only an item that is showing now can be sent to phones")
                if old["programmes"]:  # phones and the push page are for everyone, like the screens
                    raise ApiError(400, "A notice for some programmes can't be sent to phones: students see it when they tap their card")
                if not push.send_all(old, db.get_settings(self.db), me["username"]):
                    raise ApiError(409, "Another message is still being sent. Try again in a minute.")
                return self.send_json({"ok": True, "subscribers": push.subscriber_count(self.db)})
            if method == "PUT" and not m[2]:
                item = validate_item(self.read_json())
                status = "pending" if self.needs_approval() else "paused" if old["status"] == "paused" else "published"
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
            fp, own = (self.query.get("fp") or [""])[0], (self.query.get("item") or [""])[0]
            return self.send_json({"files": names, "duplicates": same_upload(self.db, fp, own)})

        if route == ("GET", "settings"):
            s = db.get_settings(self.db)
            du = shutil.disk_usage(config.DATA_DIR)
            now = time.time()
            screens = [{"ip": ip, "screen": name, "ago_s": int(now - t)}
                       for (ip, name), t in sorted(SEEN.copy().items(), key=lambda x: -x[1])]
            keys = list(db.PUBLIC_SETTINGS) + list(db.PRIVATE_SETTINGS)
            return self.send_json({"settings": {k: s.get(k, "") for k in keys},
                                   "disk_free": du.free, "disk_total": du.total, "screens": screens,
                                   "recovery_note": s.get("recovery_note", "") if me["role"] == "admin" else "",
                                   "usb_backup": dict(USB_STATUS, retry_at=None) if me["role"] == "admin" else None,
                                   "cloud_backup": dict(CLOUD_STATUS, retry_at=None, check=s.get("cloud_check", ""))
                                   if me["role"] == "admin" else None,
                                   "laptop_backup": {"on": bool(s.get("laptop_key_hash")), "last": s.get("laptop_last", "")}
                                   if me["role"] == "admin" else None,
                                   "pc_backup": {"on": bool(s.get("pc_key_hash")), "last": s.get("pc_last", ""),
                                                 "allow": s.get("pc_allow", "")}
                                   if me["role"] == "admin" else None,
                                   "https_error": TLS_ERROR if me["role"] == "admin" else "",
                                   "http_port": config.PORT, "now": time.time(), "daily": daily.status(),
                                   "weather": weather.STATUS,
                                   "push": {"on": True, "url": config.PUSH_URL + "/push/", "status": push.STATUS,
                                            "subscribers": push.subscriber_count(self.db)} if push.enabled() else {"on": False},
                                   "warnings": panel_warnings(self.db, me["role"] == "admin")})

        if route == ("GET", "import-template"):
            kind = (self.query.get("kind") or ["calendar"])[0]
            if kind not in importer.TEMPLATES:  # it goes into a header: a CR/LF in it would add headers
                kind = "calendar"
            body = importer.TEMPLATES[kind].encode("utf-8-sig")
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

        if route == ("POST", "clock"):
            ms = self.read_json().get("now")
            # 2025-01-01 .. 2100: the staff computer's clock must at least be plausible itself
            if not isinstance(ms, (int, float)) or not 1735689600000 <= ms < 4102444800000:
                raise ApiError(400, "This computer's clock looks wrong too")
            before = time.strftime("%Y-%m-%d %H:%M")
            set_clock(int(ms / 1000))
            # Undoing a clock that was set ahead by mistake: content "made in the future" would keep clock_ok
            # (and with it dates, sleep hours and backups) off until that day. The admin's setting wins.
            self.db.execute("UPDATE items SET created_at = ? WHERE created_at > ?",
                            (time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()),) * 2)
            self.log("set the board's clock", f"{before} -> {time.strftime('%Y-%m-%d %H:%M')}")
            return self.send_json({"ok": True})

        # Board control: buttons that act on the Pi itself (boardctl.py). Fixed commands only.
        def board_status():
            return boardctl.status(self.db, screen_awake(self.db, test=False),
                                   bool(db.get_settings(self.db).get("emergency", "").strip()), not clock_ok(self.db))
        if route == ("GET", "system"):
            return self.send_json({"actions": board_status(), "screen_test": dict(boardctl.SCREEN_TEST, now=time.time()),
                                   "os_update": boardctl.os_update_info()})
        if method == "POST" and api.startswith("system/") and api[7:] in boardctl.ACTIONS:
            action = api[7:]
            why = board_status()[action]
            if why:
                raise ApiError(409, why)
            # Logged before acting: a reboot or restart must not lose the row (and reboots are counted from it).
            if action != "check":
                self.log(boardctl.ACTIONS[action])
            try:
                message, report = boardctl.do(action)
            except (RuntimeError, OSError) as e:
                raise ApiError(500, str(e))
            if report is not None:  # with its last line, e.g. "0 FAIL, 2 WARN"
                self.log(boardctl.ACTIONS[action], (report.strip().splitlines() or [""])[-1])
            return self.send_json({"ok": True, "message": message, "report": report})

        if route == ("POST", "laptop-backup"):
            return self.send_json({"script": self.laptop_script()})

        if route == ("POST", "pc-backup"):
            return self.send_json(self.pc_script())

        if route == ("PUT", "pc-backup"):  # the office PC's address: its key then works only from there
            allow = str(self.read_json().get("allow") or "").strip()
            if allow:
                try:
                    allow = str(ipaddress.ip_address(allow))
                except ValueError:
                    raise ApiError(400, "Give the office PC's address like 10.1.2.3, or leave it empty")
            db.set_settings(self.db, {"pc_allow": allow})
            self.log("set the office PC's address", allow or "(any)")
            return self.send_json({"ok": True})

        if route == ("DELETE", "pc-backup"):
            db.set_settings(self.db, {"pc_key_hash": "", "pc_last": "", "pc_since": "", "pc_pass_used": pc_pass_used(self.db)})
            self.log("turned off office PC backup")
            return self.send_json({"ok": True})

        if route == ("DELETE", "laptop-backup"):
            db.set_settings(self.db, {"laptop_key_hash": "", "laptop_last": "", "laptop_since": ""})
            self.log("turned off laptop backup")
            return self.send_json({"ok": True})

        if route == ("POST", "restore"):
            length = self.headers.get("Content-Length")
            if length is None:
                raise ApiError(411, "Length required")
            restore_backup(self.rfile, int(length))
            cms.RECENT.clear()  # a card lost in the backup must not open from the old tap cache
            # Sessions and accounts now come from the backup: everyone logs in again.
            db.log(self.db, me["username"], "restored a backup")
            return self.send_json({"ok": True}, extra_headers=[
                ("Set-Cookie", "sid=; Path=/; Max-Age=0" + ("; Secure" if self.tls else ""))])

        if route == ("GET", "cms/students"):
            if cms.available():  # after a new SD card or a restore the key differs: their cards no longer match
                # "re-enrol" means only "this key can't open it": the old key put back from Drive undoes it.
                for r in self.db.execute("SELECT reg_no, secret, status FROM cms_students "
                                         "WHERE status IN ('ok', 're-enrol')").fetchall():
                    status = "ok" if cms.unseal(r["secret"], r["reg_no"]) is not None else "re-enrol"
                    if status != r["status"]:
                        self.db.execute("UPDATE cms_students SET status = ? WHERE reg_no = ?", (status, r["reg_no"]))
            rows = [dict(r) for r in self.db.execute(
                "SELECT reg_no, card, card_no, show_grades, status, enrolled_at, last_ok_at, "
                "(SELECT MAX(reported_at) FROM cms_lost_cards l WHERE l.reg_no = s.reg_no) AS lost_at "
                "FROM cms_students s ORDER BY reg_no").fetchall()]
            for r in rows:  # None: not known yet (linked before numbers were kept: filled in at the next tap)
                r["card_no"] = cms.unseal(r["card_no"], r["reg_no"]) if r["card_no"] and cms.available() else None
                r["programme"] = cms.programme(r["reg_no"])  # not in cms.PROGRAMMES: the panel warns
            usage = self.db.execute("SELECT day, outcome, n FROM cms_tap_counts WHERE day >= date('now', 'localtime', '-29 days') "
                                    "ORDER BY day DESC").fetchall()
            lost = self.db.execute("SELECT COUNT(*) FROM cms_lost_cards").fetchone()[0]
            return self.send_json({"available": cms.available(), "students": rows,
                                   "usage": [dict(r) for r in usage], "lost_cards": lost})

        if route == ("GET", "cms/students.csv"):
            # Proof for the college that each student opted in: who, when, who watched. Never a password or card.
            out = io.StringIO()
            w = csv.writer(out)
            w.writerow(["Roll number", "Enrolled and agreed (UTC)", "Enrolled by", "Card", "Grades shown", "Last tap (UTC)", "Status"])
            for r in self.db.execute("SELECT reg_no, enrolled_at, enrolled_by, card, show_grades, last_ok_at, status "
                                     "FROM cms_students ORDER BY reg_no"):
                w.writerow([r["reg_no"], r["enrolled_at"], r["enrolled_by"], ["roll number", "linked", "lost"][r["card"]],
                            "yes" if r["show_grades"] else "no", r["last_ok_at"] or "", r["status"]])
            body = out.getvalue().encode("utf-8-sig")  # the BOM makes Excel read it as UTF-8
            self.log("exported the enrolment list")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="student-cards-{time.strftime("%Y-%m-%d")}.csv"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return

        if route == ("POST", "cms/remove-batch"):
            # A graduating batch: a programme and the year it joined (BSSE, 21), or every roll number starting with
            # the prefix (for roll numbers that match no programme). Without count: only lists them.
            # With count: removes them, if the list still has that many (else someone enrolled in between).
            data = self.read_json()
            all_regs = [r[0] for r in self.db.execute("SELECT reg_no FROM cms_students ORDER BY reg_no")]
            if data.get("programme") is not None:
                prog, year = str(data["programme"]).upper(), str(data.get("batch") or "").strip()
                if prog not in cms.PROGRAMMES or not re.fullmatch(r"\d\d", year):
                    raise ApiError(400, "Choose the programme and type the year the batch joined, 2 digits, e.g. 21")
                prefix = f"{cms.PROGRAMMES[prog]} batch {year}"
                regs = [r for r in all_regs if cms.programme(r) == prog and cms.batch(r) == year]
            else:
                prefix = str(data.get("prefix") or "").strip().upper()
                if not re.fullmatch(r"[A-Z0-9][A-Z0-9/_-]{2,30}", prefix):
                    raise ApiError(400, "Type the start of the roll numbers, at least 3 characters, e.g. BSSE-21")
                # startswith in Python: in SQL LIKE, the "_" that roll numbers may contain would match any character
                regs = [r for r in all_regs if r.upper().startswith(prefix)]
                prefix += "*"
            if data.get("count") is None:
                return self.send_json({"reg_nos": regs})
            if data["count"] != len(regs):
                raise ApiError(409, "The list changed. Look it up again.")
            for reg_no in regs:
                cms.remove(self.db, reg_no)
            self.log("removed students", f"{prefix}: {len(regs)}")
            return self.send_json({"ok": True, "removed": len(regs)})

        if route == ("POST", "cms/remove-list"):
            # Students named in a list (struck off, transferred): an Excel or CSV file, or pasted roll numbers sent
            # as a CSV. Any cell can hold one; dashes, spaces and case are ignored. Without count: only lists them.
            # With count: removes them, if as many are still enrolled (else someone changed the list in between).
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= 5 * 1024 * 1024:
                raise ApiError(413, "File too large (max 5 MB)")
            name = (self.query.get("name") or [""])[0]
            try:
                rows = importer.read_table(self.rfile.read(length), name)
            except ValueError as e:
                raise ApiError(400, str(e))
            if len(rows) > importer.MAX_ROWS:
                raise ApiError(400, f"At most {importer.MAX_ROWS} rows at once: split the list into smaller files")
            key = lambda r: re.sub(r"[^A-Z0-9]", "", r.upper())  # noqa: E731
            enrolled = {key(r[0]): r[0] for r in self.db.execute("SELECT reg_no FROM cms_students")}
            found, missing = {}, {}

            def look(t):
                if key(t) in enrolled:
                    found[key(t)] = enrolled[key(t)]
                    return True
                c = t.replace(" ", "")
                if cms.REG_NO.fullmatch(c) and re.search(r"[A-Za-z]", c) and re.search(r"\d", c):
                    missing[key(c)] = t  # looks like a roll number (not a date or a phone number)
                    return True
                return False
            for cell in (importer._text(c) for row in rows for c in row):
                # Each word first: "BSSE-210001 BSSE-210002" or "BSSE-210001 (struck off)"; else the whole cell:
                # "BSSE 210001". sum(), not any(): every word is looked at.
                if len(cell.split()) > 1 and sum(look(w) for w in cell.split()):
                    continue
                if cell:
                    look(cell)
            regs = sorted(found.values())
            if self.query.get("count") is None:
                return self.send_json({"reg_nos": regs, "not_enrolled": sorted(missing.values())})
            if self.query["count"][0] != str(len(regs)):
                raise ApiError(409, "The list changed. Choose the file again.")
            for reg_no in regs:
                cms.remove(self.db, reg_no)
            self.log("removed students", f"list {name}: {len(regs)}")
            return self.send_json({"ok": True, "removed": len(regs)})

        if route == ("POST", "cms/students"):
            # The student types their own password here while staff are logged in; it is never shown or logged.
            data = self.read_json()
            reg_no, pw = str(data.get("reg_no") or "").strip(), str(data.get("password") or "")
            if not cms.available():
                raise ApiError(503, "Install python3-cryptography on the board first")
            if not cms.REG_NO.fullmatch(reg_no):
                raise ApiError(400, "Roll number looks wrong, e.g. BSSE-210123")
            if not pw or len(pw) > 200:
                raise ApiError(400, "Enter the student's CMS password")
            if data.get("consent") is not True:
                raise ApiError(400, "The student must agree first")
            card = self.card_code(data, reg_no)
            try:
                cms.enrol(self.db, reg_no, pw, bool(data.get("show_grades", True)), card)
                self.db.execute("UPDATE cms_students SET enrolled_by = ? WHERE reg_no = ?", (self.user["username"], reg_no))
            except cms.WrongPassword:
                raise ApiError(400, "The CMS refused this roll number and password")
            except cms.Unreachable:
                raise ApiError(503, "The CMS is not answering. Try again later.")
            self.log("enrolled student", reg_no + (" with a card" if card else ""))
            return self.send_json({"ok": True})

        if route == ("POST", "cms/capture"):
            return self.send_json({"id": cms.capture_start()})
        # Students → Show board taps here: the panel's board view asks every second for the board's newest tap.
        if route == ("POST", "cms/watch"):
            cms.watch_get(-1)
            self.log("started showing board taps here")
            return self.send_json({"ok": True})
        if route == ("DELETE", "cms/watch"):
            cms.watch_stop()
            self.log("stopped showing board taps here")
            return self.send_json({"ok": True})
        if route == ("GET", "cms/watch"):
            try:
                after = int((self.query.get("after") or ["-1"])[0])
            except ValueError:
                after = -1
            seq, st, result = cms.watch_get(after)
            if result is not None:
                self.log("saw a board tap", result.get("reg_no") or f"no summary ({result.get('error', st)})")
            return self.send_json({"seq": seq, "status": st, "result": result})

        m = re.fullmatch(r"cms/capture/([0-9a-f]{16})", api)
        if m and method == "GET":
            return self.send_json({"code": cms.capture_result(m[1])})

        m = re.fullmatch(r"cms/students/([^/]+)", api)
        if m and method == "PUT":
            reg_no = unquote(m[1])
            card = self.card_code(self.read_json(), reg_no)
            if not card:
                raise ApiError(400, "Tap the card on the reader, or type the number printed on it")
            if not cms.link(self.db, reg_no, card):
                raise ApiError(404, "Student not found")
            self.log("linked a card", reg_no)  # never the card number: it opens the student's summary
            return self.send_json({"ok": True})
        m2 = re.fullmatch(r"cms/students/([^/]+)/lost", api)
        if m2 and method == "POST":
            reg_no = unquote(m2[1])
            if not cms.report_lost(self.db, reg_no):
                raise ApiError(404, "This student has no card linked")
            self.log("card reported lost", reg_no)
            return self.send_json({"ok": True})
        if m and method == "DELETE":
            reg_no = unquote(m[1])
            if not cms.remove(self.db, reg_no):
                raise ApiError(404, "Student not found")
            self.log("removed student", reg_no)
            return self.send_json({"ok": True})

        if route == ("POST", "cms/handover"):
            # A leaver hands their card back. Without reg_no: only says whose card it is, so staff can check
            # before anything is deleted. With reg_no: removes that student and frees the card for reuse.
            data = self.read_json()
            card = re.sub(r"\s", "", str(data.get("card") or ""))
            if not cms.CARD.fullmatch(card):
                raise ApiError(400, "Tap the card on the reader, or type the number printed on it")
            row = cms.card_holder(self.db, card)
            if not row:
                lost = cms.lost_card(self.db, card)
                if lost and data.get("found") is True:
                    cms.card_found(self.db, card)
                    self.log("lost card found", lost["reg_no"])
                    return self.send_json({"ok": True})
                return self.send_json({"reg_no": None, "lost_by": lost and lost["reg_no"], "lost_at": lost and lost["reported_at"]})
            if data.get("reg_no") is None:
                return self.send_json(dict(row))
            if str(data["reg_no"]).upper() != row["reg_no"].upper():
                raise ApiError(409, "This card belongs to someone else now. Look it up again.")
            cms.remove(self.db, row["reg_no"])
            self.log("card handed back", row["reg_no"])
            return self.send_json({"ok": True, "reg_no": row["reg_no"]})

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
            if any(k.startswith("daily_") for k in changed) and clock_ok(self.db):  # a text left out leaves today's slide now
                daily.refresh(code=False, skip=daily.skipped({**old, **new}))
            return self.send_json({"ok": True})

        if route == ("GET", "daily"):  # Quran and Hadees page: every text, today's picks, what is left out
            texts = daily.read_json(daily.TEXTS)
            return self.send_json({"texts": {k: texts.get(k) or [] for k in daily.KINDS}, "today": daily.read_json(daily.TODAY),
                                   "skip": sorted(daily.skipped(db.get_settings(self.db))), "status": daily.status()})

        if route == ("POST", "daily/next"):
            k = self.read_json().get("kind")
            if k not in daily.KINDS:
                raise ApiError(400, "Unknown slide")
            new = daily.pick_next(k, daily.skipped(db.get_settings(self.db)))
            if not new:
                raise ApiError(400, "No other text to show: every other one is left out")
            self.log("changed today's " + ("hadees" if k == "hadith" else "Quran verse"), new["ref"])
            return self.send_json({"ok": True, "ref": new["ref"]})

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
                # One statement that checks and writes: two admins demoting each other at once can't leave none
                if not self.db.execute("UPDATE users SET role = ? WHERE id = ? AND (? = 'admin' OR EXISTS (SELECT 1 FROM users"
                                       " WHERE role = 'admin' AND id != ?))", (role, target["id"], role, target["id"])).rowcount:
                    raise ApiError(400, "There must be at least one admin")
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
                if not self.db.execute("DELETE FROM users WHERE id = ? AND (role != 'admin' OR EXISTS (SELECT 1 FROM users"
                                       " WHERE role = 'admin' AND id != ?))", (target["id"], target["id"])).rowcount:
                    raise ApiError(400, "There must be at least one admin")
                self.db.execute("DELETE FROM sessions WHERE user_id = ?", (target["id"],))
                self.log("removed user", target["username"])
                return self.send_json({"ok": True})

        raise ApiError(404, "Not found")

    def pc_script(self):
        """deploy/pc-backup.py filled in like the laptop script, with its own key (making one turns off any earlier
        one), and the password its copies are encrypted with: made on first use, and shown again until the PC has
        taken its first copy (the first answer can get lost). Never after that, even when set up again: pc_last
        is cleared by every setup, so pc_pass_used remembers it."""
        board, pin = self.backup_target()
        # Read first: a missing file must fail before a password nobody was shown is saved
        py = (config.APP_DIR / "deploy" / "pc-backup.py").read_text(encoding="ascii")
        sh = (config.APP_DIR / "deploy" / "setup-office-pc.sh").read_text(encoding="ascii")
        password, used = "", pc_pass_used(self.db)
        if config.PC_PASS.is_file():
            if not used:
                password = config.PC_PASS.read_text(encoding="ascii").strip()
        else:
            # 20 letters and digits that can't be misread (no 0/O, 1/l/I): about 100 bits, in groups of 5.
            abc = "abcdefghijkmnpqrstuvwxyz23456789"
            password = "-".join("".join(secrets.choice(abc) for _ in range(5)) for _ in range(4))
            # the temporary file in TMP_DIR, not next to it: a stray one in CONF_DIR would go into plain zips
            db.write_atomic(config.PC_PASS, (password + "\n").encode("ascii"), config.TMP_DIR, 0o600)
            used = ""  # a new password: show it until the PC takes a copy
        key = secrets.token_urlsafe(32)
        db.set_settings(self.db, {"pc_key_hash": token_hash(key), "pc_last": "", "pc_since": time.strftime("%Y-%m-%d"),
                                  "pc_pass_used": used})
        self.log("set up office PC backup", board)
        name = re.sub(r"[^A-Za-z0-9-]", "", socket.gethostname().split(".")[0]) or "raspberrypi"
        py = py.replace("__BOARD__", board).replace("__KEY__", key).replace("__PIN__", pin).replace("__NAME__", name)
        return {"script": sh.replace("__PCBACKUP__", py.rstrip("\n")), "password": password}

    def send_pc_backup(self):
        """The encrypted copy for the office PC, with its length and SHA-256, so the PC can tell a cut-off
        download from a whole one without the password."""
        if not clock_ok(self.db):  # as the USB and Drive copies: the PC names and keeps copies by this date
            raise ApiError(503, "The board's clock looks wrong (no network time yet): no copy until it is right")
        if not BIG_ZIP.acquire(blocking=False):
            raise ApiError(503, "The board is making its Google Drive backup: try again later")
        try:
            self.send_pc_copy()
        finally:
            BIG_ZIP.release()

    def send_pc_copy(self):
        path = pc_backup_file()
        try:
            h = hashlib.sha256()
            with open(path, "rb") as f:
                for block in iter(lambda: f.read(1 << 20), b""):
                    h.update(block)
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(path.stat().st_size))
            self.send_header("X-Backup-SHA256", h.hexdigest())
            self.send_header("Content-Disposition",
                             f'attachment; filename="notice-board-backup-{time.strftime("%Y-%m-%d")}.zip.gpg"')
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                with open(path, "rb") as f:
                    shutil.copyfileobj(f, self.wfile, 1 << 20)
                db.set_settings(self.db, {"pc_last": f"{time.strftime('%Y-%m-%d %H:%M')} from {self.client_address[0]}",
                                          "pc_pass_used": "1"})
        finally:
            path.unlink(missing_ok=True)

    def backup_target(self):
        """The board's address as this browser reached it, and the HTTPS certificate's SHA-256 (empty on HTTP)."""
        host = urlparse("//" + self.headers.get("Host", "")).hostname or ""
        if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
            raise ApiError(400, "Open the control panel by the board's IP address or name to set this up")
        pin = ""
        if TLS_ON:
            der = ssl.PEM_cert_to_DER_cert(open(config.TLS_CERT, encoding="ascii").read())
            pin = hashlib.sha256(der).hexdigest().upper()
            return f"https://{host}:{config.HTTPS_PORT}", pin
        return f"http://{host}:{config.PORT}", pin

    def laptop_script(self):
        """deploy/laptop-backup.ps1 filled in with this board's address, a new key and the HTTPS certificate's
        fingerprint. Making one turns off any earlier key."""
        board, pin = self.backup_target()
        key = secrets.token_urlsafe(32)
        db.set_settings(self.db, {"laptop_key_hash": token_hash(key), "laptop_last": "",
                                  "laptop_since": time.strftime("%Y-%m-%d")})
        self.log("set up laptop backup", board)
        text = (config.APP_DIR / "deploy" / "laptop-backup.ps1").read_text(encoding="ascii")
        return text.replace("__BOARD__", board).replace("__KEY__", key).replace("__PIN__", pin)

    def send_backup(self):
        """Stream a zip of the database and all media. Restore steps are in docs/backups.md."""
        check_db()  # before the headers: after them an error can only cut the zip short
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition",
                         f'attachment; filename="notice-board-backup-{time.strftime("%Y-%m-%d")}.zip"')
        self.send_header("Cache-Control", "no-store")
        self.end_headers()  # no Content-Length: the body ends when the connection closes (HTTP/1.0)
        if self.command != "HEAD":
            write_backup_zip(self.wfile)


class TLSServer(ThreadingHTTPServer):
    """HTTPS listener. The TLS handshake happens in the request's own thread, so a slow or broken
    client can't hold up everyone else."""
    daemon_threads = True

    def __init__(self, addr, handler, ctx):
        self.ctx = ctx
        super().__init__(addr, handler)

    def finish_request(self, request, client_address):
        request.settimeout(Handler.timeout)
        try:
            tls = self.ctx.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            return
        try:
            super().finish_request(tls, client_address)
        finally:
            try:
                tls.unwrap()
            except (ssl.SSLError, OSError, ValueError):
                pass
            tls.close()


class PushHandler(Handler):
    """The public listener (config.PUSH_PORT) where students sign up for phone notifications. It reaches the
    internet through a tunnel or proxy, so it answers only /push/ and nothing of the board or control panel.
    Behind a tunnel on the Pi every request comes from 127.0.0.1: the loopback-only routes must stay unreachable."""
    FILES = {"push.js", "sw.js"}
    BUMPS = False  # public sign-ups change nothing on the screens

    def route(self, method, path):
        parts = [p for p in path.split("/") if p]
        if parts[:1] != ["push"]:
            raise ApiError(404, "Not found")
        sub = parts[1:]
        if method in ("GET", "HEAD"):
            if not sub:
                return self.serve_file(config.STATIC_DIR / "push" / "index.html")
            if len(sub) == 1 and sub[0] in self.FILES:
                return self.serve_file(config.STATIC_DIR / "push" / sub[0])
            s = db.get_settings(self.db)
            if sub == ["icon"] and MEDIA_NAME.match(s.get("logo") or ""):
                return self.serve_file(config.MEDIA_DIR / s["logo"], immutable=True)
            if sub == ["manifest.json"]:  # iPhones only allow notifications from a site added to the home screen
                icons = [{"src": "/push/icon", "sizes": "any"}] if s.get("logo") else []
                return self.send_json({"name": s.get("name") or "Notices", "short_name": "Notices", "start_url": "/push/",
                                       "scope": "/push/", "display": "standalone", "theme_color": s.get("accent") or "#29166f",
                                       "background_color": "#ffffff", "icons": icons})
            if sub == ["api", "info"]:
                return self.send_json({"key": push.public_key(self.db), "name": s.get("name", ""),
                                       "subtitle": s.get("subtitle", ""), "logo": bool(MEDIA_NAME.match(s.get("logo") or ""))})
            if sub == ["api", "recent"]:  # only what staff sent to phones, and only while it is still showing
                now = time.strftime("%Y-%m-%dT%H:%M")
                rows = [i for i in db.list_items(self.db) if i["pushed_at"] and i["status"] == "published" and not i["programmes"]
                        and is_live(i, now)]  # a notice later limited to some programmes leaves this public page
                rows.sort(key=lambda i: i["pushed_at"], reverse=True)
                return self.send_json({"items": [{"title": i["title"], "body": push.item_text(i), "kind": i["kind"],
                                                  "event_date": i["event_date"] if i["kind"] in ("event", "calendar", "countdown") else None,
                                                  "location": i["location"],
                                                  "priority": i["priority"], "sent": i["pushed_at"]} for i in rows[:20]]})
        if method == "POST" and sub == ["api", "subscribe"]:
            addr = self.client_address[0]
            if ipaddress.ip_address(addr).is_loopback:  # through the tunnel: Cloudflare names the phone's address
                addr = self.headers.get("CF-Connecting-IP") or addr
            try:
                push.subscribe(self.db, self.read_json(), lambda: signup_allowed(addr))
            except ValueError as e:
                raise ApiError(400, str(e))
            except OverflowError:
                raise ApiError(503, "Sign-up is full. Please tell the college office.")
            except PermissionError:
                raise ApiError(429, "Too many sign-ups from this network. Try again in an hour.")
            return self.send_json({"ok": True})
        if method == "POST" and sub == ["api", "unsubscribe"]:
            push.unsubscribe(self.db, self.read_json().get("endpoint", ""))
            return self.send_json({"ok": True})
        raise ApiError(404, "Not found")


def start_push():
    if not config.PUSH_PORT:
        return
    if not push.available():
        print("Phone notifications need python3-cryptography; PUSH_PORT is ignored.", flush=True)
        return
    try:
        pushd = ThreadingHTTPServer((config.HOST, config.PUSH_PORT), PushHandler)
    except OSError as e:
        print(f"Phone notification page did not start: {e}", flush=True)
        return
    pushd.daemon_threads = True
    threading.Thread(target=pushd.serve_forever, daemon=True).start()
    print(f"Phone notification sign-up on port {config.PUSH_PORT}, public address {config.PUSH_URL}/push/", flush=True)


def start_https():
    global TLS_ON, TLS_ERROR
    if not (config.TLS_CERT and config.TLS_KEY):
        return
    try:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(config.TLS_CERT, config.TLS_KEY)
        httpsd = TLSServer((config.HOST, config.HTTPS_PORT), Handler, ctx)
    except (OSError, ssl.SSLError) as e:
        # Keep the board and the panel working; say loudly that the panel is not encrypted.
        TLS_ERROR = f"HTTPS did not start ({e}). The control panel is on plain, unencrypted HTTP until this is fixed."
        print(TLS_ERROR, flush=True)
        return
    threading.Thread(target=httpsd.serve_forever, daemon=True).start()
    TLS_ON = True
    print(f"Control panel on https://<this address>:{config.HTTPS_PORT}/admin", flush=True)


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


def housekeeping():
    """Hourly: daily database snapshot, expired sessions, daily backup to a USB drive if one is plugged in, and
    to Google Drive. Returns True to be run again in two minutes: the Drive backup waits for network time."""
    try:
        if db.snapshot_due() and db.check_file(config.DB_PATH) == "ok":
            db.snapshot()
    except Exception:
        traceback.print_exc()
    try:
        con = db.connect()
        try:
            con.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))
            cms.expire_sessions()
            con.execute("DELETE FROM cms_tap_counts WHERE day < date('now', 'localtime', '-400 days')")
            s = db.get_settings(con)
            days = int(s.get("cms_forget_days") or 0)
            # Not while taps are off: nobody could have used their card. A clock set years ahead would make
            # every card look unused: forget_unused never removes everyone.
            if days and s.get("cms_enabled") == "1" and clock_ok(con):
                for reg_no in cms.forget_unused(con, days):
                    db.log(con, "board", "removed student", f"{reg_no} (card not used for {days} days)")
        finally:
            con.close()
    except Exception:
        traceback.print_exc()
    clock = False
    try:
        con = db.connect()
        try:
            clock = clock_ok(con)
        finally:
            con.close()
    except Exception:
        traceback.print_exc()
    try:
        folder = find_usb_folder()
        if str(folder or "") != USB_STATUS["folder"]:  # another stick: try it at once
            USB_STATUS.update(folder=str(folder or ""), error="", retry_at=0)
        if folder and not clock:  # dated file names would sort wrong and the newest copy could be pruned
            USB_STATUS["error"] = "skipped: the Pi's clock looks wrong (no network time yet)"
        elif folder and time.monotonic() >= USB_STATUS["retry_at"]:  # else: the last error stays on show
            USB_STATUS["error"] = ""
            try:
                usb_backup(folder)
            except Exception:
                # e.g. over 4 GB of media on a FAT32 stick: don't write and delete gigabytes every hour
                USB_STATUS["retry_at"] = time.monotonic() + 6 * 3600
                raise
            done = sorted(folder.glob("notice-board-backup-*.zip"))
            USB_STATUS["last"] = done[-1].name if done else ""
        elif not folder:
            USB_STATUS["error"] = ""
    except Exception as e:
        USB_STATUS["error"] = str(e)
        traceback.print_exc()
    CLOUD_STATUS["on"] = config.CLOUD_CONF.is_file()
    if CLOUD_STATUS["on"]:
        try:
            if not clock:  # same reason as the USB copy
                CLOUD_STATUS["error"] = "skipped: the Pi's clock looks wrong (no network time yet)"
            elif network_time_wait():
                return True  # no warning: this clears itself within minutes
            else:
                CLOUD_STATUS.update(last=cloud_backup(), error="")
                try:
                    con = db.connect()
                    try:
                        cloud_check(con)
                    finally:
                        con.close()
                except Exception:  # no internet, Drive busy: the next hour tries again
                    traceback.print_exc()
        except Exception as e:
            CLOUD_STATUS["error"] = str(e) or type(e).__name__
            traceback.print_exc()
    return False


def daily_loop():
    """Fetch the slides of the day. Every 10 minutes until today's are in: after a power cut the network
    often comes up minutes after the Pi."""
    while True:
        try:
            con = db.connect()
            try:
                s, ok = db.get_settings(con), clock_ok(con)
            finally:
                con.close()
            texts, code = "1" in (s.get("daily_hadith"), s.get("daily_quran")), s.get("daily_code") == "1"
            if ok and (texts or code):  # a wrong clock would file today's picks under another day
                daily.refresh(texts, code, skip=daily.skipped(s))
        except Exception:
            traceback.print_exc()
        time.sleep(600)


def weather_loop():
    """Weather and air quality for the header (weather.py), every 30 minutes while it is switched on."""
    while True:
        ok = True
        try:
            con = db.connect()
            try:
                s, ok = db.get_settings(con), clock_ok(con)
            finally:
                con.close()
            if ok and s.get("weather") == "1" and s.get("prayer_lat") and s.get("prayer_lon"):
                weather.refresh(s["prayer_lat"], s["prayer_lon"])
        except Exception:
            traceback.print_exc()
        # After a power cut the clock is wrong until NTP syncs: check again in a minute, not 30.
        time.sleep(60 if not ok else 600 if weather.STATUS["error"] else 1800)  # sooner after a failure: the network is often late after a power cut


def throttled():
    """vcgencmd get_throttled as a number: bits 0-3 now, 16-19 the same since boot. 0 when not a Pi."""
    try:
        r = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=10)
        return int(r.stdout.strip().split("=")[1], 16)
    except (OSError, IndexError, ValueError, subprocess.TimeoutExpired):
        return 0


def health_problems(con):
    """What a health report lists (health_ping): the panel's warnings for admins, plus what only the Pi knows."""
    out = [text for level, text in panel_warnings(con, True) if level == "warn"]
    if not clock_ok(con):
        out.append("The Pi's clock looks wrong (no network time?).")
    # The flags for "now" only (bits 0-3): since-boot ones would keep the alert on until a reboot
    flags = throttled()
    if flags & 0x1:
        out.append("The power supply is too weak right now (under-voltage): use the official 27 W supply.")
    if flags & 0xE:
        out.append("The Pi is too hot and has slowed down: give it air or a heatsink.")
    return out


def health_ping():
    """One report to the health alert service: OK, or the problems as text to .../fail. Returns the problems,
    or None when health alerts are off (no address in HEALTH_URL_FILE)."""
    try:
        url = config.HEALTH_URL_FILE.read_text().strip()
    except OSError:
        return None
    if not url.startswith(("https://", "http://")):  # never file:// or other schemes urllib would open
        raise ValueError(f"{config.HEALTH_URL_FILE.name} does not hold a web address")
    con = db.connect()
    try:
        problems = health_problems(con)
    finally:
        con.close()
    body = "\n".join(problems) or "OK"
    req = urllib.request.Request(url.rstrip("/") + ("/fail" if problems else ""), data=body.encode())
    urllib.request.urlopen(req, timeout=30).close()
    return problems


def health_loop():
    while True:
        # First report after one interval: right after a power cut the screen and network time are still starting.
        time.sleep(config.HEALTH_EVERY_S)
        try:
            health_ping()
        except Exception as e:  # never the address in the log: it is the key to this board's reports
            print("Health report not sent:", type(e).__name__, getattr(e, "reason", "") or getattr(e, "code", ""),
                  flush=True)


# Slack messages from the board (slack.py, docs/pi-setup.md "Slack messages"). Never the alert's text or a staff name.
EMERGENCY_TEXT = {
    (0, True): ":rotating_light: Notice board: the full-screen emergency alert is on.",
    (0, False): "Notice board: the emergency alert is off again.",
    (1, True): ":pushpin: Notice board: an emergency event is on the screen.",
    (1, False): "Notice board: no emergency event is on the screen any more.",
}


def emergency_state(con):
    """(the full-screen emergency alert is on, an emergency event is live), as the main screen shows them."""
    now = time.strftime("%Y-%m-%dT%H:%M")
    return (bool(db.get_settings(con).get("emergency", "").strip()),
            any(i["pinned"] and i["status"] == "published" and not i["programmes"] and is_live(i, now)
                for i in db.list_items(con)))


def slack_emergency(con, last):
    """Posts what changed since last (a list, updated in place; empty = the first look, which posts nothing)."""
    state = emergency_state(con)
    if not last:
        last[:] = state
    for i, on in enumerate(state):
        if on != last[i]:
            slack.post(EMERGENCY_TEXT[i, on], board=True)  # raises: tried again next minute
            last[i] = on


# The Pi between two weekly reports: highest temperature and heat or power trouble. Saved in DATA_DIR/pi-week.json
# only when it changes (a few times a week, not every minute), so restarts for updates do not lose it.
THERMAL = Path("/sys/class/thermal/thermal_zone0/temp")
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
DPKG_STATUS = Path("/var/lib/dpkg/status")
APT_LISTS = Path("/var/lib/apt/lists")
APT_UPGRADABLE = ["apt", "list", "--upgradable"]
TROUBLE = ((0x1, "under-voltage (power supply too weak)"), (0x2, "speed capped"), (0x4, "slowed down"),
           (0x8, "near the heat limit"))
PI_WEEK = {}


def pi_week_file():
    return config.DATA_DIR / "pi-week.json"


def pi_sample():
    """Once a minute (slack_loop): notes a new highest temperature and new trouble flags."""
    w = PI_WEEK
    if not w:
        try:
            w.update(json.loads(pi_week_file().read_text()))
        except (OSError, ValueError):
            pass
        for k, v in (("temp", None), ("temp_at", ""), ("flags", 0), ("boot", ""), ("boot_seen", 0)):
            w.setdefault(k, v)
    try:
        boot = BOOT_ID.read_text().strip()
    except OSError:
        boot = ""
    changed = w["boot"] != boot
    if changed:  # a new boot clears the since-boot flags
        w["boot"], w["boot_seen"] = boot, 0
    f = throttled()
    # Since-boot flags (16-19) catch a short dip between two samples, but stay on until a reboot: count each once
    # per boot. The "now" flags count every week they are seen.
    since_boot = (f >> 16) & 0xF & ~w["boot_seen"]
    new = since_boot | (f & 0xF)
    if new & ~w["flags"] or since_boot:
        w["flags"] |= new
        w["boot_seen"] |= since_boot
        changed = True
    try:
        t = int(THERMAL.read_text()) // 1000
    except (OSError, ValueError):
        t = None
    if t is not None and (w["temp"] is None or t > w["temp"]):
        w["temp"], w["temp_at"], changed = t, time.strftime("%a %d %b %H:%M"), True
    if changed:
        db.write_atomic(pi_week_file(), json.dumps(w).encode(), config.TMP_DIR)


def pi_week_lines():
    """The weekly report's lines about the Pi since the last report, and about Pi OS updates."""
    w = PI_WEEK
    out = []
    if w.get("temp") is not None:
        out.append(f"Highest temperature: {w['temp']} °C ({w['temp_at']})")
    trouble = [text for bit, text in TROUBLE if w.get("flags", 0) & bit]
    out.append("Heat or power trouble: " + (", ".join(trouble) if trouble else "none"))
    try:
        day = lambda t: time.strftime("%a %d %b", time.localtime(t))
        changed = DPKG_STATUS.stat().st_mtime
        lists = max((p.stat().st_mtime for p in APT_LISTS.glob("*Release")), default=0)
        r = subprocess.run(APT_UPGRADABLE, capture_output=True, text=True, timeout=120,
                           env={**os.environ, "LC_ALL": "C"})
        waiting = sum("[upgradable from" in line for line in r.stdout.splitlines())
        out.append(f"Pi OS updates waiting: {waiting} (package list from {day(lists) if lists else 'never'});"
                   f" packages last changed {day(changed)}, {int((time.time() - changed) // 86400)} days ago")
    except (OSError, subprocess.TimeoutExpired):
        out.append("Pi OS updates waiting: unknown")
    return out


def pi_week_reset():
    """After a sent report: the next one starts from here (the since-boot flags already counted stay counted)."""
    PI_WEEK.update(temp=None, temp_at="", flags=0)
    if "boot" in PI_WEEK:
        db.write_atomic(pi_week_file(), json.dumps(PI_WEEK).encode(), config.TMP_DIR)


def weekly_report(con):
    """The weekly message: counts and states only, no notice text, no names."""
    now = time.strftime("%Y-%m-%dT%H:%M")
    live = [i for i in db.list_items(con) if i["status"] == "published" and i["kind"] in db.ROTATION
            and not i["programmes"] and is_live(i, now)]
    installs = con.execute("SELECT detail FROM activity WHERE username = 'board' AND action = 'installed a new version'"
                           " AND at >= datetime('now', '-7 days') ORDER BY id").fetchall()
    try:  # the Pi's start: the last power cut or restart
        up = float(Path("/proc/uptime").read_text().split()[0])
        since = time.strftime("%a %d %b %H:%M", time.localtime(time.time() - up))
    except (OSError, ValueError, IndexError):
        since = "unknown"
    drive = (CLOUD_STATUS["last"] or "none since the server started") if CLOUD_STATUS["on"] else "off"
    problems = health_problems(con)
    lines = ["*Notice board: weekly report*",
             f"Notices, posters, galleries and countdowns on screen: {len(live)}",
             f"Versions installed from GitHub this week: {len(installs)}"
             + (f" (newest {installs[-1]['detail'][:7]})" if installs else ""),
             f"Pi running since: {since}",
             f"Free space for data: {shutil.disk_usage(config.DATA_DIR).free / 1e9:.1f} GB",
             f"Newest Google Drive copy: {drive}",
             f"Newest USB copy: {USB_STATUS['last'] or 'none'}",
             *pi_week_lines(),
             "Problems now: " + ("none" if not problems else "")]
    return "\n".join(lines + ["- " + p for p in problems])


def slack_weekly(con, t=None):
    """The weekly report, once each week from Monday 09:00 (or the first minute after, if the board was off)."""
    t = t or time.localtime()
    week, sent = time.strftime("%G-W%V", t), config.DATA_DIR / "slack-week"
    if time.strftime("%u%H", t) < "109" or (sent.read_text() if sent.exists() else "") == week:
        return
    if slack.post(weekly_report(con), board=True):
        db.write_atomic(sent, week.encode(), config.TMP_DIR)
        pi_week_reset()


def slack_loop():
    last = []
    while True:
        try:
            if slack.url_file(board=True).is_file():
                con = db.connect()
                try:
                    if clock_ok(con):  # a wrong clock makes dated items look expired, and the week unknown
                        slack_emergency(con, last)
                        pi_sample()  # before the report, which reads (and then clears) what it noted
                        slack_weekly(con)
                finally:
                    con.close()
        except Exception as e:
            slack.failed(e)
        time.sleep(60)


def backup_loop():
    while True:
        time.sleep(120 if housekeeping() else 3600)


def main():
    state, message = db.init()
    removed = db.sweep()
    print(f"Database: {state}. Cleaned {removed} leftover file(s).", flush=True)
    if message:
        print(message, flush=True)
    con = db.connect()
    try:
        code = setup_code(con)
    finally:
        con.close()
    if code:
        print(f"No admin account yet. Setup code for the control panel: {code}", flush=True)
    threading.Thread(target=backup_loop, daemon=True).start()
    threading.Thread(target=daily_loop, daemon=True).start()
    threading.Thread(target=weather_loop, daemon=True).start()
    threading.Thread(target=health_loop, daemon=True).start()
    threading.Thread(target=slack_loop, daemon=True).start()
    httpd =ThreadingHTTPServer((config.HOST, config.PORT), Handler)
    httpd.daemon_threads = True
    start_https()
    start_push()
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
