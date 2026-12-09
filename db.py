"""SQLite storage. Every write is a committed transaction with synchronous=FULL,
so a power cut loses at most the request that was in flight, never existing data."""
import json
import os
import secrets
import shutil
import sqlite3
import time
from pathlib import Path

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,              -- notice | media | gallery | countdown | event | calendar | ticker | lostfound | counsel
                                 --   | classchange | helpline | blood | achievement
  title TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL DEFAULT '',
  media TEXT NOT NULL DEFAULT '[]',-- JSON list of file names in MEDIA_DIR
  event_date TEXT,                 -- event / calendar start, countdown target (YYYY-MM-DD[THH:MM])
  end_date TEXT,                   -- calendar end
  location TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL DEFAULT '',
  starts_at TEXT,                  -- show from (null = now)
  ends_at TEXT,                    -- hide after (null = never)
  priority TEXT NOT NULL DEFAULT 'normal',
  duration_s INTEGER,              -- slide seconds (null = default)
  sort INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'editor',  -- admin | editor
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS activity (
  id INTEGER PRIMARY KEY,
  at TEXT NOT NULL DEFAULT (datetime('now')),
  username TEXT NOT NULL,
  action TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS cms_students (  -- student card (cms.py)
  reg_no TEXT PRIMARY KEY COLLATE NOCASE,  -- CMS login, as the student typed it
  card_hash TEXT NOT NULL UNIQUE,          -- keyed hash of the card code (the roll number until a card is linked)
  card INTEGER NOT NULL DEFAULT 0,         -- 0 roll number, 1 card linked, 2 card reported lost (nothing works until a new card)
  secret BLOB NOT NULL,                    -- nonce + AES-GCM of the CMS password; the key (DATA_DIR/cms.key) is in no plain zip, only in the encrypted Drive and office PC copies
  show_grades INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'ok',       -- ok | wrong-password | re-enrol
  enrolled_at TEXT NOT NULL DEFAULT (datetime('now')),
  last_ok_at TEXT
);
CREATE TABLE IF NOT EXISTS cms_lost_cards (  -- cards reported lost or stolen: refused at the board until found
  card_hash TEXT PRIMARY KEY,
  reg_no TEXT NOT NULL COLLATE NOCASE,     -- whose card it was ('' once that student was removed)
  reported_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS cms_tap_counts (  -- taps per day and outcome (ok, CMS down...): no names, no cards
  day TEXT NOT NULL,
  outcome TEXT NOT NULL,
  n INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, outcome)
);
CREATE TABLE IF NOT EXISTS push_subs (  -- phones that asked for notifications (push.py); no names
  endpoint TEXT PRIMARY KEY,             -- the browser's push service address for this phone
  p256dh TEXT NOT NULL,
  auth TEXT NOT NULL,
  fails INTEGER NOT NULL DEFAULT 0,      -- failed sends in a row; dropped at 5
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS date_sheets (  -- exam date sheets (examsheet.py): today's papers show on the display
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,                     -- e.g. Mid Term Examinations Fall 2026
  status TEXT NOT NULL DEFAULT 'draft',    -- draft (being checked) | pending (waiting for an admin) | published
  created_by TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS exam_papers (
  id INTEGER PRIMARY KEY,
  sheet_id INTEGER NOT NULL,
  date TEXT NOT NULL,                      -- YYYY-MM-DD
  start TEXT NOT NULL,                     -- HH:MM, 24-hour
  end TEXT NOT NULL,
  class TEXT NOT NULL,                     -- e.g. BSCS 1st Section A
  room TEXT NOT NULL DEFAULT '',
  paper TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS exam_papers_date ON exam_papers(date);
"""

# Columns added after the first release. prepare() adds them to older databases and backups.
ADDED_COLUMNS = {
    "items": {
        "link": "TEXT NOT NULL DEFAULT ''",             # URL shown as a QR code
        "screens": "TEXT NOT NULL DEFAULT '[]'",        # JSON list of screen names ([] = all screens)
        "status": "TEXT NOT NULL DEFAULT 'published'",  # published | pending (waiting for an admin) | paused (kept, not shown)
        "created_by": "TEXT NOT NULL DEFAULT ''",
        "attention": "INTEGER NOT NULL DEFAULT 0",      # 1: urgent item flashes to grab attention
        "programmes": "TEXT NOT NULL DEFAULT '[]'",     # JSON list, e.g. ["BSSE"]: a notice shown only on those students' card taps
        "pushed_at": "TEXT NOT NULL DEFAULT ''",        # last time it was sent to phones (push.py)
        "pushed_n": "INTEGER NOT NULL DEFAULT 0",       # phones it reached that time
        "pinned": "INTEGER NOT NULL DEFAULT 0",         # 1: emergency event, shown alone in the main area (no rotation)
        "slots": "TEXT NOT NULL DEFAULT '[]'",          # counselling hours: JSON [{"d": 1, "from": "10:00", "to": "11:00"}], d = 0 Sunday .. 6 Saturday
        # notice card / poster key facts: JSON {"type", "who", "points": [up to 3], "action", "contact", "source"};
        # their deadline is event_date (a notice or poster has no other use for it)
        "facts": "TEXT NOT NULL DEFAULT '{}'",
        "fp": "TEXT NOT NULL DEFAULT ''",               # fingerprint of the first upload, to warn about the same poster twice
    },
    "sessions": {"user_id": "INTEGER NOT NULL DEFAULT 0"},
    "exam_papers": {"flag": "TEXT NOT NULL DEFAULT ''"},  # why the reader was unsure ('' = checked), kept with drafts
    "cms_students": {"card": "INTEGER NOT NULL DEFAULT 0",
                     "enrolled_by": "TEXT NOT NULL DEFAULT ''",  # staff user who watched the student enrol
                     "card_no": "BLOB"},  # the linked card's number, sealed like the password (cms.py), for the panel
}

FIELDS = ["kind", "title", "body", "media", "event_date", "end_date", "location",
          "category", "starts_at", "ends_at", "priority", "duration_s", "link", "screens",
          "attention", "programmes", "pinned", "slots", "facts", "fp"]
JSON_FIELDS = ("media", "screens", "programmes", "slots", "facts")
ACTIVITY_KEEP = 2000

DEFAULT_SETTINGS = {
    "name": "Islamia College Peshawar",
    "subtitle": "اسلامیہ کالج پشاور",
    "logo": "",
    "slide_seconds": "10",
    "accent": "#29166f",  # Islamia College navy (its crest); display.css adds the college red as a stripe
    "emergency": "",
    "ticker_style": "scroll",  # updates bar: scroll (one moving line) | static (one message at a time, standing still)
    "motion": "calm",  # display animations: lively | calm | off (calm: about a fifth of the CPU, so a cooler Pi)
    "sleep_from": "17:00",   # HH:MM screen goes dark each night ("" = never); college hours are 8 to 4
    "sleep_until": "07:30",  # HH:MM it wakes again
    "off_days": "sat,sun",  # screen off all day on these weekdays (mon..sun, comma-separated)
    "holiday_off": "1",  # 1 = screen off all day on Academic calendar entries of type holiday
    "language": "en",   # display labels: en | ur | both
    "prayers": "0",  # prayer times panel on the screens: 1 = shown, off by default
    "daily_hadith": "1", "daily_quran": "1", "daily_code": "1",  # slides of the day (daily.py): 1 = shown
    "daily_hadith_s": "", "daily_quran_s": "", "daily_code_s": "",  # their seconds on screen ("" = 20, 20, 12)
    "exam_papers": "10",  # at most this many papers on one Today's papers slide (4 to 15)
    "prayer_lat": "34.0151",   # Peshawar; the prayer times panel is hidden when the location is cleared
    "prayer_lon": "71.5249",
    "prayer_asr": "hanafi",  # hanafi | standard
    "hijri": "1",  # Islamic date under the clock, and the Ramadan sehri/iftar slide (uses the prayer location)
    "hijri_offset": "0",  # days added to the Umm al-Qura date to match Pakistan's moon sighting (-2..2)
    "weather": "1",  # weather and air quality in the header (weather.py, needs internet; hidden without it)
    "jamaat_fajr": "", "jamaat_zuhr": "", "jamaat_asr": "", "jamaat_maghrib": "", "jamaat_isha": "",
    "cms_enabled": "0",   # 1 = students can tap a card (for now: type their roll number) to see their CMS summary
    "cms_seconds": "15",  # how long the summary stays on screen
    # shortcut: 80 ms is a guess until the reader arrives; set it from a real reader's timing (Card settings).
    "cms_reader_ms": "80",  # a linked card's number counts as read by the reader only when no two keys are further apart; 0 = typed numbers allowed
}
PUBLIC_SETTINGS = list(DEFAULT_SETTINGS)
PRIVATE_SETTINGS = {
    "daily_skip": "",  # hadith and verses left out in the panel (Quran and Hadees): one reference per line
    "require_approval": "0",  # "1": editors' changes wait for an admin before they show
    "screen_names": "",       # comma-separated names, for /display?screen=<name>
    "cms_probation": "2.00",  # placeholder until the college confirms: CGPA below this shows a probation warning
    "cms_credits": "*=136",   # credit hours per degree, by cms.programme(); the panel saves BSCS=..., BSSE=..., BSAI=..., MSCS=..., PHD=...
    "cms_forget_days": "180",  # students whose card has not worked for this many days are removed (leavers); 0 = never
    "cms_cards_bought": "0",  # cards the college has bought, for the "free cards" count; 0 = not counted
    "cms_per_hour": "6",   # most taps per student that ask the CMS in any 60 minutes; 0 = no limit
    "cms_per_day": "20",   # and per calendar day; taps answered from cms.RECENT are free
    "cms_keep_hours": "3",  # a student's summary is kept in memory this long, so a later tap shows it at once; 0 = not kept
}
ROTATION = ("notice", "media", "gallery", "countdown")  # shown in the main area, one after another


def group(kind):
    """Kinds that share one ordering (everything in the main rotation sorts together)."""
    return ROTATION if kind in ROTATION else (kind,)


def connect():
    con = sqlite3.connect(config.DB_PATH, timeout=10, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA synchronous=FULL")
    con.execute("PRAGMA busy_timeout=10000")
    return con


def fsync_file(path):
    with open(path, "r+b") as f:  # writable handle: Windows refuses fsync on read-only
        os.fsync(f.fileno())


def fsync_dir(path):
    if os.name == "posix":  # Windows cannot open directories; NTFS journals renames itself
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def write_atomic(path, data, tmp_dir=None, mode=None):
    """Write bytes to path the power-cut-safe way: temporary file, fsync, rename, fsync the folder.
    tmp_dir must be on the same drive as path; mode (e.g. 0o600) is set before anything is written."""
    tmp = Path(tmp_dir or Path(path).parent) / f".nb-tmp-{secrets.token_hex(4)}"
    try:
        with open(tmp, "wb") as f:
            if mode is not None and os.name == "posix":
                os.fchmod(f.fileno(), mode)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    try:
        fsync_dir(Path(path).parent)
    except OSError:
        pass  # the rename is done; some USB stick filesystems refuse a folder sync


def check_file(path):
    """'ok', or the reason the database file at path is damaged. Other errors (locked, unreadable) raise."""
    if Path(path).stat().st_size == 0:  # SQLite calls an empty file "ok"; after a power cut it means all is lost
        return "the file is empty"
    try:
        con = sqlite3.connect(path, timeout=10)
        try:
            return con.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            con.close()
    except sqlite3.DatabaseError as e:
        if "not a database" in str(e) or "malformed" in str(e):
            return str(e)
        raise


def snapshots():
    """Snapshot files, oldest first. Numbered, not dated, because the Pi's clock can be wrong."""
    return sorted(config.BACKUP_DIR.glob("snap-*.db"), key=lambda p: int(p.stem[5:]))


def snapshot():
    """Copy the live database into BACKUP_DIR and keep the newest BACKUP_KEEP copies."""
    old = snapshots()
    n = int(old[-1].stem[5:]) + 1 if old else 1
    tmp = config.TMP_DIR / f"snap-{n}-{secrets.token_hex(4)}.db"  # the hourly snapshot and a restore may run at once
    copy_db(tmp)
    dest = config.BACKUP_DIR / f"snap-{n:06d}.db"
    os.replace(tmp, dest)
    fsync_dir(config.BACKUP_DIR)
    for p in (old + [dest])[:-config.BACKUP_KEEP]:
        p.unlink(missing_ok=True)
    return dest


def copy_db(dest):
    """Consistent copy of the live database (WAL included) to dest, fsync'd."""
    src, dst = connect(), sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    fsync_file(dest)


def snapshot_due(hours=20):
    s = snapshots()
    if not s:
        return True
    age = time.time() - s[-1].stat().st_mtime
    return age > hours * 3600 or age < 0  # negative: clock went backwards, take a fresh one


def recover():
    """The database is missing or damaged: set it aside and restore the newest good snapshot.
    Returns a message for the admin."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    damaged = config.DB_PATH.exists()
    for suffix in ("", "-wal", "-shm"):  # an old -wal next to a restored db would be replayed into it
        p = Path(str(config.DB_PATH) + suffix)
        if p.exists():
            os.replace(p, config.DATA_DIR / f"app.db{suffix}.damaged-{stamp}")
    for snap in reversed(snapshots()):
        if check_file(snap) == "ok":
            tmp = config.TMP_DIR / "restore.db"
            shutil.copyfile(snap, tmp)
            fsync_file(tmp)
            os.replace(tmp, config.DB_PATH)
            fsync_dir(config.DATA_DIR)
            what = "was damaged" if damaged else "was missing"
            return (f"The database {what} after a restart and was restored from the backup of "
                    f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(snap.stat().st_mtime))}. "
                    "Changes made after that time are lost; please check your content.")
    if damaged:
        return ("The database was damaged and no good backup was found, so the board started empty. "
                f"The damaged file was kept as app.db.damaged-{stamp}.")
    return "The database was missing and no good backup was found, so the board started empty."


def init():
    """Open (repairing if needed) and prepare the database.
    Returns (state, message): state is 'ok', 'new' or 'recovered'; message is for the admin or None."""
    for d in (config.DATA_DIR, config.MEDIA_DIR, config.TMP_DIR, config.BACKUP_DIR):
        d.mkdir(parents=True, exist_ok=True)
    state, message = "ok", None
    if not config.DB_PATH.exists() or check_file(config.DB_PATH) != "ok":
        # An empty file with no snapshots is a first start cut short, not a loss (media then decides below)
        if (config.DB_PATH.exists() and config.DB_PATH.stat().st_size) or snapshots():
            state, message = "recovered", recover()
        else:
            state = "new"
            if any(config.MEDIA_DIR.iterdir()):
                state, message = "recovered", "The database was missing, so the board started empty."
    con = connect()
    try:
        con.execute("PRAGMA journal_mode=WAL")
        prepare(con)
        con.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))
        if message:
            message += (" Uploaded files are kept until you confirm below; after that, files no item uses"
                        " are deleted at the next restart.")
            con.execute("INSERT INTO settings(key, value) VALUES ('recovery_note', ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (message,))
    finally:
        con.close()
    return state, message


def prepare(con):
    """Create missing tables, columns and settings, also for databases from older backups.
    Safe to run any number of times."""
    con.executescript(SCHEMA)
    con.execute("BEGIN IMMEDIATE")
    try:
        for table, cols in ADDED_COLUMNS.items():
            have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
            for name, decl in cols.items():
                if name not in have:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
        for k, v in {**DEFAULT_SETTINGS, **PRIVATE_SETTINGS}.items():
            con.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))
        # Before accounts there was one admin password: it becomes the user "admin".
        old = con.execute("SELECT value FROM settings WHERE key = 'password_hash'").fetchone()
        if old:
            if not con.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                con.execute("INSERT INTO users(username, password_hash, role) VALUES ('admin', ?, 'admin')", (old[0],))
            con.execute("DELETE FROM settings WHERE key = 'password_hash'")
        con.execute("DELETE FROM sessions WHERE user_id = 0")
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


def restore_from(path, keep=None):
    """Replace the live database with the one at path. SQLite's backup API writes it as one transaction,
    so open connections and a power cut mid-way are both safe. keep: settings that stay as they are now.
    path is a temporary copy: it is changed first."""
    src, dst = sqlite3.connect(path, isolation_level=None), connect()
    try:
        # All changes go into the copy first, so no moment (or power cut) has the backup's old logins,
        # its recovery note or its old backup keys live.
        prepare(src)
        set_settings(src, {**(keep or {}), "recovery_note": ""})
        src.execute("DELETE FROM sessions")
        src.backup(dst)
    finally:
        src.close()
        dst.close()


def referenced_media(con):
    names = set()
    for (m,) in con.execute("SELECT media FROM items"):
        names.update(json.loads(m))
    logo = get_settings(con).get("logo")
    if logo:
        names.add(logo)
    return names


def sweep():
    """Remove half-written uploads and files no item points to (left by a crash between steps).
    While a recovery notice is unacknowledged, media is kept: 'unreferenced' files are then real uploads."""
    removed = 0
    for p in config.TMP_DIR.iterdir():
        if p.is_file():
            p.unlink(missing_ok=True)
            removed += 1
    con = connect()
    try:
        if get_settings(con).get("recovery_note"):
            return removed
        keep = referenced_media(con)
    finally:
        con.close()
    for p in config.MEDIA_DIR.iterdir():
        if p.is_file() and p.name not in keep:
            p.unlink(missing_ok=True)
            removed += 1
    return removed


def row_to_item(r):
    d = dict(r)
    for f in JSON_FIELDS:
        d[f] = json.loads(d[f])
    return d


def encode(data):
    return [json.dumps(data[f]) if f in JSON_FIELDS else data[f] for f in FIELDS]


def list_items(con):
    rows = con.execute("SELECT * FROM items ORDER BY kind, sort, id").fetchall()
    return [row_to_item(r) for r in rows]


def get_item(con, item_id):
    r = con.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    return row_to_item(r) if r else None


def create_items(con, datas, status="published", user="", updates=()):
    """Insert items in one transaction (all or none), with updates [(id, data, status)] to existing ones in the
    same transaction. Returns the new ids."""
    ids = []
    con.execute("BEGIN IMMEDIATE")
    try:
        for item_id, data, st in updates:
            update_item(con, item_id, data, st)
        for data in datas:
            g = group(data["kind"])
            sort = con.execute(f"SELECT COALESCE(MAX(sort), 0) + 1 FROM items WHERE kind IN ({', '.join('?' * len(g))})",
                               g).fetchone()[0]
            cur = con.execute(
                f"INSERT INTO items ({', '.join(FIELDS)}, sort, status, created_by, created_at) "
                f"VALUES ({', '.join('?' * len(FIELDS))}, ?, ?, ?, datetime('now'))",
                encode(data) + [sort, status, user])
            ids.append(cur.lastrowid)
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return ids


def create_item(con, data, status="published", user=""):
    return create_items(con, [data], status, user)[0]


def update_item(con, item_id, data, status="published"):
    sets = ", ".join(f"{f} = ?" for f in FIELDS)
    con.execute(f"UPDATE items SET {sets}, status = ? WHERE id = ?", encode(data) + [status, item_id])


def set_status(con, item_id, status):
    con.execute("UPDATE items SET status = ? WHERE id = ?", (status, item_id))


def delete_item(con, item_id):
    con.execute("DELETE FROM items WHERE id = ?", (item_id,))


def move_item(con, item_id, direction):
    """Swap with the neighbour of the same kind and renumber. direction: -1 up, +1 down."""
    con.execute("BEGIN IMMEDIATE")
    try:
        me = con.execute("SELECT kind FROM items WHERE id = ?", (item_id,)).fetchone()
        if me:
            g = group(me["kind"])
            ids = [r[0] for r in con.execute(
                f"SELECT id FROM items WHERE kind IN ({', '.join('?' * len(g))}) ORDER BY sort, id", g)]
            i = ids.index(item_id)
            j = i + direction
            if 0 <= j < len(ids):
                ids[i], ids[j] = ids[j], ids[i]
                con.executemany("UPDATE items SET sort = ? WHERE id = ?",
                                [(n, x) for n, x in enumerate(ids)])
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


# ---------- users and activity ----------

def get_user(con, user_id=None, username=None):
    if user_id is not None:
        r = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    else:
        r = con.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    return dict(r) if r else None


def list_users(con):
    return [dict(r) for r in con.execute("SELECT id, username, role, created_at FROM users ORDER BY username")]


def count_admins(con):
    return con.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]


def log(con, username, action, detail=""):
    con.execute("INSERT INTO activity(username, action, detail) VALUES (?, ?, ?)", (username, action, detail[:300]))
    con.execute("DELETE FROM activity WHERE id <= (SELECT MAX(id) FROM activity) - ?", (ACTIVITY_KEEP,))


def list_activity(con, limit=300):
    return [dict(r) for r in con.execute("SELECT * FROM activity ORDER BY id DESC LIMIT ?", (limit,))]


def list_sheets(con):
    """Date sheets, newest first, each with its papers (in date, time and column order) and first/last day."""
    sheets = [dict(r) for r in con.execute("SELECT * FROM date_sheets ORDER BY id DESC")]
    for s in sheets:
        s["papers"] = [dict(r) for r in con.execute(
            "SELECT date, start, end, class, room, paper, flag FROM exam_papers WHERE sheet_id = ? ORDER BY date, start, id",
            (s["id"],))]
        s["first"] = min((p["date"] for p in s["papers"]), default="")
        s["last"] = max((p["date"] for p in s["papers"]), default="")
    return sheets


def save_sheet(con, sheet_id, title, papers, status, user=""):
    """Create (sheet_id None) or replace a date sheet and all its papers, in one transaction. Returns its id."""
    con.execute("BEGIN IMMEDIATE")
    try:
        if sheet_id is None:
            sheet_id = con.execute("INSERT INTO date_sheets(title, status, created_by) VALUES (?, ?, ?)",
                                   (title, status, user)).lastrowid
        else:
            con.execute("UPDATE date_sheets SET title = ?, status = ? WHERE id = ?", (title, status, sheet_id))
            con.execute("DELETE FROM exam_papers WHERE sheet_id = ?", (sheet_id,))
        con.executemany("INSERT INTO exam_papers(sheet_id, date, start, end, class, room, paper, flag) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        [(sheet_id, p["date"], p["start"], p["end"], p["class"], p["room"], p["paper"], p["flag"]) for p in papers])
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return sheet_id


def delete_sheet(con, sheet_id):
    con.execute("BEGIN IMMEDIATE")
    try:
        con.execute("DELETE FROM exam_papers WHERE sheet_id = ?", (sheet_id,))
        con.execute("DELETE FROM date_sheets WHERE id = ?", (sheet_id,))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


def exam_display(con, days):
    """For /api/display: papers of published sheets on the given days, and each sheet's exam period."""
    papers = [dict(r) for r in con.execute(
        "SELECT p.date, p.start, p.end, p.class, p.room, p.paper, s.title FROM exam_papers p JOIN date_sheets s "
        f"ON s.id = p.sheet_id WHERE s.status = 'published' AND p.date IN ({', '.join('?' * len(days))}) "
        "ORDER BY p.date, p.start, p.id", days)]
    periods = [dict(r) for r in con.execute(
        "SELECT s.id, s.title, MIN(p.date) AS first, MAX(p.date) AS last FROM date_sheets s JOIN exam_papers p "
        "ON s.id = p.sheet_id WHERE s.status = 'published' GROUP BY s.id")]
    return papers, periods


def get_settings(con):
    return {k: v for k, v in con.execute("SELECT key, value FROM settings")}


def set_settings(con, values):
    con.execute("BEGIN IMMEDIATE")
    try:
        for k, v in values.items():
            con.execute("INSERT INTO settings(key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, v))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
