"""Student card: a student taps their card (until one is linked: types their roll number) at the board, which logs in to the
college CMS (Odoo 15 with the AARSOL student portal) as that student and summarises a few portal pages.

The CMS password of each enrolled student is stored encrypted (AES-GCM, python3-cryptography). The key is
DATA_DIR/cms.key, which no plain backup zip holds (only the office PC's encrypted copy: server.secret_files), so a zip alone
reveals no password. Since 2026-12-10 the nightly Google Drive backup uploads the key beside the zips, encrypted
by rclone (server.cloud_backup), so a rebuilt board gets its students back once the key is put back; without it
they enrol again. Without
python3-cryptography the board runs as usual and this feature reports itself unavailable."""
import hashlib
import html as html_
import hmac
import http.cookiejar
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from html.parser import HTMLParser

import config
import db

BASE = os.environ.get("CMS_URL", "https://cms.icp.edu.pk")
DB_NAME = os.environ.get("CMS_DB", "icp_cms")
TIMEOUT = 8  # seconds per request: a slow CMS must never stall the board
KEY_PATH = config.DATA_DIR / "cms.key"
KEY_LOCK = threading.Lock()
REG_NO = re.compile(r"[A-Za-z0-9][A-Za-z0-9/_-]{2,30}")
CARD = re.compile(r"[A-Za-z0-9]{4,32}")  # what a USB card reader types, e.g. the 10 digits printed on an EM4100 card
PAGES = {  # name -> portal path; fetched in parallel on every tap
    "dashboard": "/student/dashboard",
    "results": "/student/results",
    "invoices": "/student/invoices",
    "reg_cards": "/student/enrollment/cards",
    "reg_schedule": "/student/enrollment/schedule",
    "requests": "/student/request/general",
    "card_requests": "/request/student/card/",
    "attendance": "/student/attendance",  # the slowest page (about 1 s more per tap), but the one students asked for
}


class WrongPassword(Exception):
    """The CMS refused the roll number and password."""


class Unreachable(Exception):
    """The CMS did not answer as expected (offline, timeout, Cloudflare page, changed layout)."""


class Expired(Unreachable):
    """The CMS sent a page request back to its login page: the session ended (timeout, password changed)."""


# ---------- secrets ----------

def available():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401
        return True
    except ImportError:
        return False


def key():
    """The 32-byte key, created on first use. Written like setup-code: temp file, fsync, rename, so a power cut
    leaves either no key or a whole one, never half."""
    with KEY_LOCK:
        if KEY_PATH.is_file():
            k = KEY_PATH.read_bytes()
            if len(k) == 32:
                return k
        k = secrets.token_bytes(32)
        tmp = config.TMP_DIR / ("cms-key-" + secrets.token_hex(4))
        tmp.write_bytes(k)
        if os.name == "posix":
            os.chmod(tmp, 0o600)
        db.fsync_file(tmp)
        os.replace(tmp, KEY_PATH)
        db.fsync_dir(config.DATA_DIR)
        return k


def card_hash(code):
    """Cards are stored as a keyed hash, so a copy of the database does not link card numbers to students."""
    return hmac.new(key(), code.strip().upper().encode(), hashlib.sha256).hexdigest()


def seal(password, reg_no):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(key()).encrypt(nonce, password.encode(), reg_no.upper().encode())


def seal_card(card, reg_no):
    """The card number, sealed like the password: shown in the panel, but a copy of the database or a backup
    (without cms.key) does not give card numbers to copy onto another card."""
    return seal(card.strip().upper(), reg_no) if card else None


def unseal(blob, reg_no):
    """The password, or None when it cannot be decrypted (other key: a restored backup or a new SD card)."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    try:
        return AESGCM(key()).decrypt(blob[:12], blob[12:], reg_no.upper().encode()).decode()
    except (InvalidTag, ValueError):
        return None


# ---------- CMS session ----------

class Session:
    """One student's CMS login. Each has its own cookie jar, so no session ever carries over to another student."""

    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.opener.addheaders = [("User-Agent", "Mozilla/5.0 (notice board)")]

    def login(self, reg_no, password):
        body = json.dumps({"jsonrpc": "2.0", "method": "call",
                           "params": {"db": DB_NAME, "login": reg_no, "password": password}}).encode()
        req = urllib.request.Request(BASE + "/web/session/authenticate", body, {"Content-Type": "application/json"})
        try:
            with self.opener.open(req, timeout=TIMEOUT) as r:
                out = json.load(r)
        except (OSError, ValueError) as e:  # network errors, timeouts, HTTP errors, a non-JSON (Cloudflare) page
            raise Unreachable(str(e)) from None
        err = out.get("error") if isinstance(out, dict) else None
        if err:
            if (err.get("data") or {}).get("name") == "odoo.exceptions.AccessDenied":
                raise WrongPassword()
            raise Unreachable(str(err.get("message")))
        if not (out.get("result") or {}).get("uid"):
            raise Unreachable("no uid in login answer")

    def page(self, path):
        try:
            with self.opener.open(BASE + path, timeout=TIMEOUT) as r:
                if "/web/login" in r.geturl():
                    raise Expired("session not accepted")
                return r.read(2 * 1024 * 1024).decode("utf-8", "replace")
        except OSError as e:
            raise Unreachable(str(e)) from None

    def logout(self):
        """Ends the CMS session (else each tap leaves one open for 90 days). In the background: the CMS takes
        about 3 s, because it answers with its login page, and nobody needs to wait for that."""
        def run():
            try:
                self.opener.open(BASE + "/web/session/logout", timeout=TIMEOUT).close()
            except OSError:
                pass
        threading.Thread(target=run, daemon=True).start()


SESSIONS = {}  # reg_no (upper case) -> (login time, Session). Memory only: a restart logs everyone in afresh.
SESSION_S = 3600  # a session is reused this long after its login, so repeat taps skip the login (~1.4 s)


def _pages(s):
    """{page name: html}. A page that fails is left out; the summary then skips its sections."""
    def get(item):
        try:
            return item[0], s.page(item[1])
        except Expired:
            if item[0] == "dashboard":  # only the dashboard decides: one page may send students to the login page anyway
                raise
            return item[0], None
        except Unreachable:
            return item[0], None
    with ThreadPoolExecutor(len(PAGES)) as ex:
        pages = {k: v for k, v in ex.map(get, PAGES.items()) if v is not None}
    if "dashboard" not in pages:
        raise Unreachable("dashboard did not load")
    return pages


def fetch(reg_no, password):
    """The student's portal pages, through their open session if they have one, else after a fresh login."""
    expire_sessions()
    t, s = SESSIONS.pop(reg_no.upper(), (0, None))
    if s:
        try:
            pages = _pages(s)
            SESSIONS[reg_no.upper()] = (t, s)
            return pages
        except Expired:  # the CMS ended it: log in again below
            s.logout()
        except Unreachable:  # the CMS is down: a login now would only wait for the timeout again
            s.logout()
            raise
    s = Session()
    s.login(reg_no, password)
    try:
        pages = _pages(s)
    except Unreachable:
        s.logout()
        raise
    SESSIONS[reg_no.upper()] = (time.time(), s)
    return pages


def forget(reg_no):
    """Close the student's open session (removed, enrolled again)."""
    _, s = SESSIONS.pop(reg_no.upper(), (0, None))
    if s:
        s.logout()


def expire_sessions():
    """Log out sessions older than SESSION_S; else each would stay open on the CMS for 90 days."""
    now = time.time()
    for k in [k for k, (t, _) in list(SESSIONS.items()) if now - t > SESSION_S]:
        forget(k)


# ---------- parsing ----------

class _Page(HTMLParser):
    """Tables (rows of cell text), headings and the visible text of a portal page."""

    def __init__(self):
        super().__init__()
        self.tables, self.heads, self.text = [], [], []
        self.row = self.cell = self.head = None
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.head = []

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in ("td", "th") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if any(self.row):
                self.tables[-1].append(self.row)
            self.row = None
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6") and self.head is not None:
            t = " ".join("".join(self.head).split())
            if t:
                self.heads.append(t)
            self.head = None

    def handle_data(self, d):
        if self.skip:
            return
        self.text.append(d)
        if self.cell is not None:
            self.cell.append(d)
        if self.head is not None:
            self.head.append(d)


def parse(html):
    p = _Page()
    p.feed(html)
    p.text = " ".join(" ".join(p.text).split())
    return p


def table_with(page, *columns):
    """(header, rows as dicts) of the first table whose header has all the columns, else (None, [])."""
    for t in page.tables:
        if t and all(c in t[0] for c in columns):
            return t[0], [dict(zip(t[0], r)) for r in t[1:] if len(r) == len(t[0])]
    return None, []


def num(s):
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return None


def iso(s):
    s = (s or "").strip()[:10]
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


TERM = re.compile(r"(Spring|Summer|Fall|Winter) \d{4}")
FAIL_GRADES = {"F"}  # shortcut: only F counts as "to repeat"; add codes like I/W once the college confirms them
ATTEND_MIN = 75  # per cent of classes a student must attend


def attendance(html):
    """[{course, percent, need?, absent?}] per current course, in page order. The page has one
    <h3 class="uk-accordion-title"> per course ("<name>" "Attendance: N%") followed by tables of dated rows
    (Sr. no, Date, Status, Fine), one per tab (Lecture, Lab); a course without classes yet has a single
    "Attendance Not Marked" row and the CMS still says 100%, so it shows as not marked (percent None).
    need: classes in a row to get back to ATTEND_MIN (how many a student "can miss" is not shown, on purpose).
    absent: the latest classes missed in a row, when 2 or more (only if every date reads as YYYY-MM-DD).
    fine: True when a class row's Fine cell is a number above 0; never the amount. shortcut: no account checked
    had a fine, so a non-zero cell has never been seen; anything that does not read as a number shows nothing.
    shortcut: only Present and Absent seen so far; the counts use the CMS's own % so other statuses (leave)
    follow its rules, check once a student has one."""
    out = []
    for chunk in re.split(r"<h3[^>]*uk-accordion-title[^>]*>", html)[1:]:
        name, _, rest = chunk.partition("</h3>")
        m = re.search(r"Attendance:\s*([\d.]+)\s*%", name)
        course = " ".join(html_.unescape(re.sub(r"<[^>]+>", " ", name[:m.start()] if m else "")).split())
        if not m or not course:
            continue
        tables = [rows for rows in parse(rest).tables
                  if len(rows) > 1 and rows[0][:3] == ["Sr. no", "Date", "Status"] and len(rows[1]) == len(rows[0])]
        classes = [(iso(r[1]), r[2].strip().lower()) for rows in tables for r in rows[1:] if len(r) == len(rows[0])]
        fined = any((num(r[rows[0].index("Fine")]) or 0) > 0 for rows in tables if "Fine" in rows[0]
                    for r in rows[1:] if len(r) == len(rows[0]))
        held = len(classes)
        pct = num(m[1])
        item = {"course": course, "percent": round(pct) if held and pct is not None else None}
        if item["percent"] is not None:
            present = round(pct * held / 100)
            if pct < ATTEND_MIN:
                item["need"] = -(-(ATTEND_MIN * held - 100 * present) // (100 - ATTEND_MIN))
            if all(d for d, _ in classes):  # newest last, Lecture and Lab together
                run = 0
                for _, status in sorted(classes, key=lambda c: c[0], reverse=True):
                    if status != "absent":
                        break
                    run += 1
                if run >= 2:
                    item["absent"] = run
        if fined:
            item["fine"] = True
        out.append(item)
    return out


def summarise(pages, reg_no, show_grades, settings, today=None):
    """The tap screen's content, from the portal pages. Only layouts seen on the real CMS are parsed; a section
    whose page is missing or looks different is left out rather than guessed."""
    today = today or date.today()
    out = {"reg_no": reg_no.upper(), "name": "", "grades": None, "credits": None, "term_credits": None, "repeat": [],
           "fee": None, "scholarship": None, "registration": None, "requests": [], "attendance": None, "notifications": 0}

    dash = parse(pages["dashboard"])
    for h in dash.heads:  # "<name> <roll no> Faculty of ..."
        i = h.upper().find(reg_no.upper())
        if i > 0:
            out["name"] = h[:i].strip()
            break
    m = re.search(r"CGPA\s*:\s*([\d.]+)", dash.text)
    cgpa = num(m[1]) if m else None
    m = re.search(r"Earned Cr\s*:\s*([\d.]+)", dash.text)
    earned = num(m[1]) if m else None
    # The header's bell: "<icon> N Notifications Alerts". shortcut: only 0 seen so far; check the text when one arrives.
    m = re.search(r"(\d+) Notifications Alerts", dash.text)
    out["notifications"] = int(m[1]) if m else 0
    total = credits_total(settings.get("cms_credits", ""), reg_no)
    if earned is not None and total:
        out["credits"] = {"earned": earned, "total": total}

    if "results" in pages:
        res = parse(pages["results"])
        terms, latest = [], {}  # terms: (name, SGPA, CGPA) in page order; latest: course -> its last grade
        running = {}  # term without an SGPA yet -> its courses' credit hours
        for t in res.tables:
            if not t or t[0][:1] != ["Term"]:
                continue
            cols, has_result = [], False  # the course heading above these rows; whether their term has an SGPA
            for r in t[1:]:
                if len(r) == 8 and TERM.fullmatch(r[0]):
                    terms.append((r[0], num(r[6]), num(r[7])))
                    has_result = num(r[6]) is not None
                    term = r[0]
                elif r[:1] == ["Course"]:
                    cols = r
                elif has_result and "Final Grade" in cols and len(r) == len(cols):
                    # By the column's name, not its place; a term still running (no SGPA) has no final grades yet.
                    latest[r[0]] = r[cols.index("Final Grade")].strip().upper()
                elif not has_result and terms and "Credit Hours" in cols and len(r) == len(cols):
                    # shortcut: assumes the running term's courses are listed here; seen only in made-up pages so far
                    running[term] = running.get(term, 0) + (num(r[cols.index("Credit Hours")]) or 0)
        graded = [t for t in terms if t[1] is not None]
        if terms and terms[-1][1] is None and running.get(terms[-1][0]):
            out["term_credits"] = running[terms[-1][0]]
        if cgpa is None and graded:
            cgpa = graded[-1][2]
        if show_grades:
            out["repeat"] = sorted(c for c, g in latest.items() if g in FAIL_GRADES)
            if graded:
                prev = graded[-2][1] if len(graded) > 1 else None
                trend = None if prev is None else "up" if graded[-1][1] > prev else "down" if graded[-1][1] < prev else "same"
                out["grades"] = {"cgpa": cgpa, "sgpa": graded[-1][1], "term": graded[-1][0], "trend": trend}
    if show_grades and cgpa is not None:
        out["grades"] = out["grades"] or {"cgpa": cgpa, "sgpa": None, "term": "", "trend": None}
        probation = num(settings.get("cms_probation", ""))
        out["grades"]["probation"] = probation is not None and cgpa < probation

    if "invoices" in pages:
        _, rows = table_with(parse(pages["invoices"]), "Due Date", "Status", "Payable Amount")
        live = [r for r in rows if not r["Status"].lower().startswith("cancel")]
        due = sorted(d for d in (iso(r["Due Date"]) for r in live if r["Status"].lower() != "paid") if d)
        if due:
            out["fee"] = {"due": due[0].isoformat(), "overdue": due[0] < today}
        elif live:
            out["fee"] = {"clear": True}
        if live and "Scholarship %" in live[-1] and (num(live[-1]["Scholarship %"]) or 0) > 0:
            out["scholarship"] = num(live[-1]["Scholarship %"])

    if "reg_cards" in pages:
        for h in parse(pages["reg_cards"]).heads:
            if re.search(r"denied|blocked|not allowed", h, re.I):
                out["registration"] = h.rstrip("!. ")
                break
    if not out["registration"] and "reg_schedule" in pages:
        _, rows = table_with(parse(pages["reg_schedule"]), "Name", "Start Date", "End Date")
        for r in rows:
            start, end = iso(r["Start Date"]), iso(r["End Date"])
            if start and end and start <= today <= end:
                out["registration"] = f"{r['Name']} open until {end.isoformat()}"
                break

    if "attendance" in pages:  # None (not []) when the page failed: the board then says it could not load it
        out["attendance"] = attendance(pages["attendance"])

    # Requests: newest entries' status. shortcut: rows of these tables not seen yet (no request on the test
    # account), so this reads the column names only; check against a student who has made a request.
    for key_, what in (("requests", ("Subject", "Category")), ("card_requests", ("Card Type",))):
        if key_ not in pages:
            continue
        _, rows = table_with(parse(pages[key_]), "Status")
        for r in rows[-3:]:
            label = next((r[c] for c in what if r.get(c)), "")
            if label and r["Status"]:
                out["requests"].append({"what": label, "status": r["Status"]})
    out["requests"] = out["requests"][-3:]
    return out


# The college's programmes (developer, 2026-12-08), by the roll number letters each starts with, and their names.
# static/admin/admin.js has the same list (PROGRAMMES); test 33 checks they match.
PROGRAMMES = {"BSCS": "BSCS", "BSSE": "BSSE", "BSAI": "BSAI", "MSCS": "MS CS", "PHD": "PhD"}


def credits_total(spec, reg_no):
    """Credit hours a degree needs, from the setting "BSSE=136, BSCS=133, MSCS=30, PHD=48" (key: the student's
    programme(); * for every other programme)."""
    table = parse_credits(spec)
    return table.get(programme(reg_no)) or table.get("*")


def programme(reg_no):
    """The degree programme, from the roll number's letters before its first digit, dashes and spaces ignored:
    BSSE-210123 is BSSE, MS-CS-230001 and MSCS-230001 are MSCS, PhD-CS-21001 is PHD (the longest of PROGRAMMES
    the letters start with). Letters that start no programme come back as they are, e.g. MPHIL."""
    letters = re.sub(r"[^A-Z]", "", re.match(r"\D*", reg_no.upper())[0])
    return next((p for p in sorted(PROGRAMMES, key=len, reverse=True) if letters.startswith(p)), letters)


def batch(reg_no):
    """The first two digits of the roll number: the year a student joined (BSSE-210123: 21)."""
    m = re.search(r"\d+", reg_no)
    return m[0][:2] if m else ""


def parse_credits(spec):
    """{"BSSE": 136, "*": 136}; ValueError when the text is not in that form."""
    out = {}
    for part in filter(None, (p.strip() for p in spec.split(","))):
        m = re.fullmatch(r"([A-Za-z]{1,10}|\*)\s*=\s*(\d{1,3})", part)
        if not m or not 1 <= int(m[2]) <= 400:
            raise ValueError(part)
        out[m[1].upper()] = int(m[2])
    return out


# ---------- taps ----------

TAP_LOCK = threading.Lock()  # one CMS visit at a time: the Pi is small and repeated logins could lock an account
class _Recent(dict):
    """A dict that counts its clear() calls: a tap that was reading the CMS while staff cleared it (a card
    reported lost) must not put its old answer back."""
    cleared = 0

    def clear(self):
        self.cleared += 1
        super().clear()


RECENT = _Recent()  # card hash -> (time, result): a repeat tap shows the same answer, without asking the CMS again
RECENT_S = 30  # how long a refusal or error is repeated
# shortcut: memory only, so a restart starts every student's count afresh; keep it in the database if students abuse that.
CHECKS = {}  # reg_no -> times (today) this student's taps asked the CMS, for the limits in Card settings
TYPED = {}  # card hash -> time a typed copy of it was last logged (once per RECENT_S)
OUTCOMES = {200: "ok", 403: "typed", 404: "not enrolled", 409: "enrol again", 410: "lost card", 429: "busy",
            503: "CMS down"}


def typed_card(con, h, gap_ms):
    """True when a card's number was typed by a person instead of read by the reader. A card number is not
    secret (any NFC phone reads it), but only a reader types it this fast. Roll numbers (no card yet) may
    still be typed. Off when cms_reader_ms is 0."""
    limit = int(db.get_settings(con).get("cms_reader_ms") or 0)
    if not limit or (gap_ms is not None and gap_ms <= limit):
        return False
    who = con.execute("SELECT reg_no FROM cms_students WHERE card_hash = ? AND card = 1 "
                      "UNION ALL SELECT reg_no FROM cms_lost_cards WHERE card_hash = ?", (h, h)).fetchone()
    if who and time.time() - TYPED.get(h, 0) > RECENT_S:
        TYPED[h] = time.time()
        # The pause is logged so a real reader refused here can be measured, and Reader speed set from it.
        db.log(con, "board", "card number typed", f"{who[0] or '(a former student lost card)'} ({gap_ms} ms)")
    return bool(who)


# The board's reader as the desk reader (only one reader for now): staff press "Use the board's reader" in the
# panel, and the next card tapped at the board within CAPTURE_S fills their field instead of opening a summary.
# In memory only, one at a time: a newer request replaces an older one.
CAPTURE = {"id": "", "until": 0.0, "code": ""}
CAPTURE_LOCK = threading.Lock()
CAPTURE_S = 60


def capture_start():
    with CAPTURE_LOCK:
        CAPTURE.update(id=secrets.token_hex(8), until=time.time() + CAPTURE_S, code="")
        return CAPTURE["id"]


def capture_take(con, code, gap_ms):
    """True when this tap was a card read for a waiting staff computer. Only a card the reader typed (fast
    keys), so a roll number typed at the board still goes to the summary."""
    limit = int(db.get_settings(con).get("cms_reader_ms") or 0)
    if not CARD.fullmatch(code) or (limit and (gap_ms is None or gap_ms > limit)):
        return False
    with CAPTURE_LOCK:
        if not CAPTURE["id"] or CAPTURE["code"] or time.time() >= CAPTURE["until"]:
            return False
        CAPTURE["code"] = code
        return True


def capture_result(cid):
    """The card read for this request: "" while waiting, None once it ran out or another request replaced it.
    The code is handed over once."""
    with CAPTURE_LOCK:
        if cid != CAPTURE["id"] or (not CAPTURE["code"] and time.time() >= CAPTURE["until"]):
            return None
        code = CAPTURE["code"]
        if code:
            CAPTURE.update(id="", code="")
        return code


# Staff watching the board's taps on their own computer (panel: Students → Show board taps here). In memory only:
# the last tap's answer, kept only while a panel asked within WATCH_S, so nothing is passed on once panels stop.
WATCH = {"seq": 0, "until": 0.0, "at": 0.0, "status": 0, "result": None}
WATCH_LOCK = threading.Lock()
WATCH_S = 10


def watching():
    return time.time() < WATCH["until"]


def watch_put(status, result):
    with WATCH_LOCK:
        if time.time() < WATCH["until"]:
            WATCH.update(seq=WATCH["seq"] + 1, at=time.time(), status=status, result=result)


def watch_get(after):
    """(seq, status, result): the newest board tap if it came after `after` and within 30 s, else status 0 and
    no result. after < 0 only reads seq (a panel that just started watching sees no earlier tap). Each call
    keeps the watch on for WATCH_S."""
    with WATCH_LOCK:
        now = time.time()
        WATCH["until"] = now + WATCH_S
        if 0 <= after < WATCH["seq"] and now - WATCH["at"] < 30:
            return WATCH["seq"], WATCH["status"], WATCH["result"]
        return WATCH["seq"], 0, None


def watch_stop():
    with WATCH_LOCK:
        WATCH.update(until=0.0, status=0, result=None)


def count(con, outcome):
    """Taps per day and outcome, for the panel. No roll number or card: only how often."""
    con.execute("INSERT INTO cms_tap_counts(day, outcome, n) VALUES (date('now', 'localtime'), ?, 1) "
                "ON CONFLICT(day, outcome) DO UPDATE SET n = n + 1", (outcome,))


def tap(con, code, gap_ms=None):
    """(http status, result) for a tap with this card code. gap_ms: the longest pause between the keys that
    typed it (None: unknown). A tap never removes anyone: only staff do that, at the desk."""
    if not available():
        return 503, {"error": "Student cards need python3-cryptography on the board"}
    h = card_hash(code)
    if typed_card(con, h, gap_ms):  # before RECENT: a typed copy must not get the real card's cached answer
        res = 403, {"error": "Please tap your card on the reader."}
    else:
        res = _cached_tap(con, h)
        # The reader typed it: keep the number for the panel, for cards linked before numbers were kept.
        row = con.execute("SELECT reg_no FROM cms_students WHERE card_hash = ? AND card = 1 AND card_no IS NULL", (h,)).fetchone()
        if row:
            con.execute("UPDATE cms_students SET card_no = ? WHERE reg_no = ?", (seal_card(code, row[0]), row[0]))
    count(con, "limit" if res[1].get("limit") else OUTCOMES.get(res[0], str(res[0])))
    return res


def summary_s(settings):
    """How long a student's summary is kept, in memory only (Card settings, whole hours): a later tap shows it
    at once instead of after 3-5 s. At least RECENT_S. Staff changes to students and cards clear it (RECENT.clear())."""
    return max(RECENT_S, int(settings.get("cms_keep_hours", "3") or 0) * 3600)


def _cached_tap(con, h):
    now, keep = time.time(), summary_s(db.get_settings(con))
    # list(): staff routes clear RECENT from other threads; iterating it live could raise mid-loop
    for k in [k for k, (t, res) in list(RECENT.items()) if now - t > (keep if res[0] == 200 else RECENT_S)]:
        RECENT.pop(k, None)
    hit = RECENT.get(h)
    if hit:
        return hit[1]
    if not TAP_LOCK.acquire(blocking=False):
        return 429, {"error": "One moment, the board is busy. Tap again."}
    try:
        cleared = RECENT.cleared
        res = _tap(con, h)
        # not the "CMS down" answer (that one may work on the next tap), nor one staff changes made old meanwhile
        if res[0] in (200, 404, 409, 410) and RECENT.cleared == cleared:
            RECENT[h] = (time.time(), res)
        return res
    finally:
        TAP_LOCK.release()


def _lost(con, h):
    lost = con.execute("SELECT reg_no FROM cms_lost_cards WHERE card_hash = ?", (h,)).fetchone()
    if lost:  # logged with the time, so the office can follow up a stolen card (repeat taps within RECENT_S: once)
        db.log(con, "board", "lost card tapped", lost[0] or "(a former student's card)")
    return bool(lost)


def _tap(con, h):
    if _lost(con, h):
        return 410, {"error": "This card was reported lost or stolen. Please hand it in at the office."}
    row = con.execute("SELECT * FROM cms_students WHERE card_hash = ?", (h,)).fetchone()
    if not row:
        return 404, {"error": "This card is not registered. Ask at the office to enrol it."}
    if row["status"] not in ("ok", "re-enrol"):
        return 409, {"error": "Your CMS password changed or the board was reset. Please enrol again at the office."}
    password = unseal(row["secret"], row["reg_no"])
    if password is None:
        con.execute("UPDATE cms_students SET status = 're-enrol' WHERE reg_no = ?", (row["reg_no"],))
        return 409, {"error": "Your CMS password changed or the board was reset. Please enrol again at the office."}
    if row["status"] == "re-enrol":  # the key was put back (from the Drive copy): the stored password opens again
        con.execute("UPDATE cms_students SET status = 'ok' WHERE reg_no = ?", (row["reg_no"],))
    settings = db.get_settings(con)
    over = _over_limit(row["reg_no"], settings)
    if over:
        return 429, {"error": over, "limit": True}
    try:
        pages = fetch(row["reg_no"], password)
    except WrongPassword:
        # Never retried: logging in again and again with a wrong password could lock the student's account.
        con.execute("UPDATE cms_students SET status = 'wrong-password' WHERE reg_no = ?", (row["reg_no"],))
        return 409, {"error": "Your CMS password changed or the board was reset. Please enrol again at the office."}
    except Unreachable:
        return 503, {"error": "The CMS is not answering right now. Please try again later."}
    con.execute("UPDATE cms_students SET last_ok_at = datetime('now') WHERE reg_no = ?", (row["reg_no"],))
    out = summarise(pages, row["reg_no"], bool(row["show_grades"]), settings)
    out["checked"] = int(time.time())  # the board says when the CMS was read: a kept summary can be hours old
    return 200, out


def _over_limit(reg_no, settings, now=None):
    """The message for a student whose taps already asked the CMS too often (Card settings), else None.
    Counts this tap when it may go ahead. Only taps that reach the CMS count: not one answered from RECENT."""
    now = time.time() if now is None else now
    today = date.fromtimestamp(now)
    times = CHECKS[reg_no] = [t for t in CHECKS.get(reg_no, ()) if date.fromtimestamp(t) == today]
    per_hour, per_day = int(settings.get("cms_per_hour") or 0), int(settings.get("cms_per_day") or 0)
    n = lambda k, word: f"{k} {word}" + ("" if k == 1 else "s")
    if per_day and len(times) >= per_day:
        return f"You have checked {n(per_day, 'time')} today, the most allowed. Please try again tomorrow."
    hour = [t for t in times if now - t < 3600]
    if per_hour and len(hour) >= per_hour:
        minutes = int((hour[-per_hour] + 3600 - now) // 60) + 1
        return f"You have checked {n(per_hour, 'time')} in the last hour. Please try again in {n(minutes, 'minute')}."
    times.append(now)
    return None


def card_owner(con, code):
    """Roll number of the student this card (or roll number) code opens, or None."""
    row = con.execute("SELECT reg_no FROM cms_students WHERE card_hash = ?", (card_hash(code),)).fetchone()
    return row and row[0]


def enrol(con, reg_no, password, show_grades, card=""):
    """Check the password with the CMS, then store it encrypted. The roll number is kept as typed (it is the CMS
    login). Without a card the roll number is the code typed at the board, except that enrolling again (new
    password) keeps a card linked earlier. Raises WrongPassword or Unreachable."""
    s = Session()
    s.login(reg_no, password)
    s.logout()
    forget(reg_no)
    con.execute("INSERT INTO cms_students(reg_no, card_hash, card, card_no, secret, show_grades) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(reg_no) DO UPDATE SET "
                "card_hash = CASE WHEN excluded.card OR NOT cms_students.card THEN excluded.card_hash "
                "ELSE cms_students.card_hash END, "
                "card_no = CASE WHEN excluded.card OR NOT cms_students.card THEN excluded.card_no "
                "ELSE cms_students.card_no END, card = CASE WHEN excluded.card THEN 1 ELSE cms_students.card END, "
                "secret = excluded.secret, show_grades = excluded.show_grades, status = 'ok', "
                "enrolled_at = datetime('now')",
                (reg_no, card_hash(card or reg_no), int(bool(card)), seal_card(card, reg_no), seal(password, reg_no),
                 int(show_grades)))
    RECENT.clear()  # an old "please enrol again" must not linger


def link(con, reg_no, card):
    """Link a card: from now on only the card opens this student's summary, no longer their roll number.
    Raises sqlite3.IntegrityError when another student has this card. False when the student is not enrolled."""
    ok = con.execute("UPDATE cms_students SET card_hash = ?, card = 1, card_no = ? WHERE reg_no = ?",
                     (card_hash(card), seal_card(card, reg_no), reg_no)).rowcount
    if ok:  # their own lost card turned up again
        con.execute("DELETE FROM cms_lost_cards WHERE card_hash = ? AND reg_no = ?", (card_hash(card), reg_no))
    RECENT.clear()  # the roll number's cached answer must stop working at once
    return bool(ok)


def report_lost(con, reg_no):
    """Block the student's card (lost or stolen): it stops working at once and its taps are logged. The student
    stays enrolled, and nothing opens their summary (not even the roll number) until a new card is linked.
    False when they have no linked card."""
    row = con.execute("SELECT card_hash FROM cms_students WHERE reg_no = ? AND card = 1", (reg_no,)).fetchone()
    if not row:
        return False
    con.execute("INSERT OR REPLACE INTO cms_lost_cards(card_hash, reg_no) VALUES (?, ?)", (row[0], reg_no))
    con.execute("UPDATE cms_students SET card_hash = ?, card = 2, card_no = NULL WHERE reg_no = ?",
                ("none:" + secrets.token_hex(16), reg_no))
    RECENT.clear()
    forget(reg_no)
    return True


def lost_card(con, code):
    """(reg_no, reported_at) when this card was reported lost, else None."""
    return con.execute("SELECT reg_no, reported_at FROM cms_lost_cards WHERE card_hash = ?", (card_hash(code),)).fetchone()


def card_found(con, code):
    """A lost card turned up: unblock it, free for any student. False when it was not on the lost list."""
    ok = con.execute("DELETE FROM cms_lost_cards WHERE card_hash = ?", (card_hash(code),)).rowcount
    RECENT.clear()
    return bool(ok)


FORGET_HELD = 0  # students forget_unused kept at its last run because they were more than half


def forget_unused(con, days):
    """Remove students whose card has not worked for `days` days: leavers, lost cards, passwords never fixed.
    Returns their roll numbers. Removes nobody when that would be more than half: more likely a clock set ahead
    (or a board nobody used for months) than half the college leaving. One tap after a clock set ahead by a year
    would otherwise let everyone else go."""
    stale = "COALESCE(last_ok_at, enrolled_at) < datetime('now', ?)"
    since = (f"-{int(days)} days",)
    gone = [r[0] for r in con.execute(f"SELECT reg_no FROM cms_students WHERE {stale}", since)]
    global FORGET_HELD
    FORGET_HELD = 0
    if len(gone) * 2 > con.execute("SELECT COUNT(*) FROM cms_students").fetchone()[0]:
        FORGET_HELD = len(gone)  # the panel warns: staff must not think leavers are being removed
        return []
    for reg_no in gone:
        remove(con, reg_no)
    return gone


def remove(con, reg_no):
    """Delete the student: their stored password goes, and their card is free to link to another student.
    False when they were not enrolled."""
    ok = con.execute("DELETE FROM cms_students WHERE reg_no = ?", (reg_no,)).rowcount
    # A leaver's roll number is not kept anywhere, but their lost card stays blocked (and counted as gone)
    con.execute("UPDATE cms_lost_cards SET reg_no = '' WHERE reg_no = ?", (reg_no,))
    RECENT.clear()  # a returned card tapped again must not show the cached summary
    forget(reg_no)
    return bool(ok)


def card_holder(con, code):
    """The student a linked card belongs to (reg_no, enrolled_at, last_ok_at), or None. A roll number never
    matches here: only a real card can be handed back."""
    return con.execute("SELECT reg_no, enrolled_at, last_ok_at FROM cms_students WHERE card_hash = ? AND card = 1",
                       (card_hash(code),)).fetchone()
