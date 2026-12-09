"""Read academic-calendar, event, counselling-hours or achievement rows from a CSV or Excel (.xlsx) file.
Standard library only. The first row holds column names, e.g.
    Title | Start date | End date | Type        (calendar)
    Title | Date | Time | Location              (events)
    Teacher | Room | Day | From | To            (counselling hours: one row per day and time)
    Name | Programme | Achievement             (Proud of you)"""
import csv
import io
import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

MAX_COLS = 50
MAX_ROWS = 500
MAX_SHEET_BYTES = 5 * 1024 * 1024
MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"

COLUMNS = {  # column name (lower case, letters only) -> field
    "title": "title", "event": "title", "eventname": "title", "name": "title", "activity": "title",
    "description": "title", "subject": "title", "details": "title", "item": "title",
    "start": "start", "startdate": "start", "date": "start", "from": "start", "fromdate": "start", "begins": "start",
    "end": "end", "enddate": "end", "to": "end", "todate": "end", "until": "end", "ends": "end",
    "type": "type", "category": "type", "kind": "type",
    "time": "time", "starttime": "time",
    "location": "location", "venue": "location", "place": "location", "room": "location",
}
# Here "from" and "to" are times and "name" is a person, so these kinds have their own column names.
COUNSEL_COLUMNS = {
    "teacher": "title", "name": "title", "teachername": "title", "faculty": "title", "counsellor": "title",
    "counselor": "title", "advisor": "title", "adviser": "title",
    "room": "location", "where": "location", "location": "location", "office": "location", "place": "location", "venue": "location",
    "day": "day", "weekday": "day", "days": "day",
    "from": "from", "start": "from", "starttime": "from", "fromtime": "from", "time": "from",
    "to": "to", "end": "to", "endtime": "to", "totime": "to", "until": "to",
}
ACHIEVEMENT_COLUMNS = {
    "name": "title", "student": "title", "studentname": "title", "studentsname": "title",
    "programme": "location", "program": "location", "class": "location", "degree": "location", "department": "location",
    "achievement": "body", "achieved": "body", "whattheyachieved": "body", "award": "body", "details": "body",
    "description": "body", "position": "body",
}
DAYS = {"sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}
DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y",
                "%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%d-%B-%Y", "%d-%b-%y", "%b %d, %Y", "%B %d, %Y",
                "%b %d %Y", "%B %d %Y", "%a, %d %b %Y", "%A, %d %B %Y", "%A %d %B %Y")
TIME_FORMATS = ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I:%M%p", "%I %p", "%I%p", "%H.%M")


def read_table(data, filename):
    """Rows of cells (str, or float for Excel numbers) from a .csv or .xlsx file."""
    name = (filename or "").lower()
    if name.endswith(".csv"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("Could not read this CSV. In Excel use Save As > 'CSV UTF-8', or upload the .xlsx file.")
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        try:
            rows = list(csv.reader(io.StringIO(text), dialect))
        except csv.Error:  # e.g. a field over 128 KB
            raise ValueError("Could not read this CSV. In Excel use Save As > 'CSV UTF-8', or upload the .xlsx file.")
        return _trim(rows)
    if name.endswith(".xlsx"):
        return _read_xlsx(data)
    raise ValueError("Upload a .xlsx or .csv file.")


def _read_xlsx(data):
    def read(name):  # every part, not just the sheet: a small zip can unpack to gigabytes
        if z.getinfo(name).file_size > MAX_SHEET_BYTES:
            raise ValueError("This spreadsheet is too large.")
        return z.read(name)

    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        wb = ET.fromstring(read("xl/workbook.xml"))
        pr = wb.find(MAIN + "workbookPr")
        date1904 = pr is not None and pr.get("date1904") in ("1", "true")
        rid = wb.find(f"{MAIN}sheets/{MAIN}sheet").get(REL + "id")
        rels = ET.fromstring(read("xl/_rels/workbook.xml.rels"))
        target = next(r.get("Target") for r in rels.iter(PKG + "Relationship") if r.get("Id") == rid)
        path = target.lstrip("/") if target.startswith("/") else "xl/" + target
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(read("xl/sharedStrings.xml")).iter(MAIN + "si"):
                shared.append(_si_text(si))
        sheet = ET.fromstring(read(path))
    except (zipfile.BadZipFile, KeyError, StopIteration, AttributeError, ET.ParseError):
        raise ValueError("Could not read this Excel file. Save it as .xlsx and try again.")

    try:
        rows = _sheet_rows(sheet, shared, date1904)
    except (IndexError, TypeError, ValueError):  # a shared string that isn't there, a number that isn't one
        raise ValueError("Could not read this Excel file. Save it as .xlsx and try again.")
    return _trim(rows)


def _trim(rows):
    """Without blank rows (Excel saves rows that only have borders or colours; a list may have a gap after
    each entry), and at most one row over MAX_ROWS plus the heading, so the "at most" checks can tell a list
    that is too long. Blank rows go first, so they don't count towards MAX_ROWS."""
    return [r for r in rows if any(str(c).strip() for c in r)][:MAX_ROWS + 2]


def _sheet_rows(sheet, shared, date1904):
    rows = []
    for row in sheet.iter(MAIN + "row"):
        cells = {}
        for c in row.iter(MAIN + "c"):
            col = _col_index(c.get("r") or "")
            if col is None:
                col = max(cells, default=-1) + 1
            if col >= MAX_COLS:  # the templates have a few columns; "ZZZZZZ1" must not make a huge row
                continue
            t, v = c.get("t"), c.find(MAIN + "v")
            if t == "s" and v is not None:
                val = shared[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(MAIN + "t"))
            elif t == "str":
                val = v.text or "" if v is not None else ""
            elif t == "b":
                val = "TRUE" if v is not None and v.text == "1" else "FALSE"
            elif t == "e" or v is None:
                val = ""
            else:
                val = float(v.text)
                if date1904:
                    val = ("1904", val)  # marker: serial counted from 1904
            cells[col] = val
        row = [cells.get(i, "") for i in range(max(cells) + 1)] if cells else []
        if any(str(c).strip() for c in row):  # a formatted blank row (_trim) is left out
            rows.append(row)
        if len(rows) > MAX_ROWS + 1:
            break
    return rows


def _si_text(si):
    """Text of a shared string: plain <t> or rich-text runs <r><t>, without phonetic hints <rPh>."""
    parts = []
    for child in si:
        if child.tag == MAIN + "t":
            parts.append(child.text or "")
        elif child.tag == MAIN + "r":
            t = child.find(MAIN + "t")
            parts.append(t.text or "" if t is not None else "")
    return "".join(parts)


def _col_index(ref):
    m = re.match(r"([A-Z]+)", ref)
    if not m:
        return None
    n = 0
    for ch in m[1]:
        n = n * 26 + ord(ch) - 64
    return n - 1


def _serial(v):
    """Excel serial number (or (1904, n)) -> datetime."""
    base = datetime(1899, 12, 30)
    if isinstance(v, tuple):
        base, v = datetime(1904, 1, 1), v[1]
    return base + timedelta(minutes=round(v * 1440))  # fractions of a day: 14:30 is stored as 0.6041666...


def parse_date(v):
    """'YYYY-MM-DD', or 'YYYY-MM-DDTHH:MM' when the cell carries a time. Day-first for 01/02/2026."""
    if isinstance(v, (float, tuple)):
        n = v[1] if isinstance(v, tuple) else v
        if not 1 <= n < 2958466:
            raise ValueError
        d = _serial(v)
        return d.strftime("%Y-%m-%dT%H:%M") if (d.hour or d.minute) else d.strftime("%Y-%m-%d")
    s = re.sub(r"\s+", " ", str(v).strip()).rstrip(".")
    s = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", s, flags=re.I)
    try:
        d = datetime.fromisoformat(s)
        return d.strftime("%Y-%m-%dT%H:%M") if (d.hour or d.minute) else d.strftime("%Y-%m-%d")
    except ValueError:
        pass
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(s, f).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError


def parse_time(v):
    if isinstance(v, (float, tuple)):
        n = v[1] if isinstance(v, tuple) else v
        minutes = round((n % 1) * 24 * 60)
        return f"{minutes // 60 % 24:02d}:{minutes % 60:02d}"
    s = re.sub(r"\s+", " ", str(v).strip().upper())
    for f in TIME_FORMATS:
        try:
            return datetime.strptime(s, f).strftime("%H:%M")
        except ValueError:
            continue
    raise ValueError


def guess_category(text):
    t = text.lower()
    for words, cat in ((("exam", "test", "quiz", "midterm", "final", "viva"), "exam"),
                       (("holiday", "vacation", "break", "eid", "day off", "closed"), "holiday"),
                       (("registration", "register", "enrol", "admission", "add/drop", "fee"), "registration"),
                       (("event", "ceremony", "convocation", "seminar", "workshop", "gala", "fair"), "event")):
        if any(w in t for w in words):
            return cat
    return "other"


def _text(v):
    if isinstance(v, tuple):
        v = v[1]
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else str(v)
    return str(v).strip()


def _columns(rows, names, need, example):
    """The rows without empty ones, and {field: column number} from the first row."""
    rows = [r for r in rows if any(_text(c) for c in r)]
    if not rows:
        raise ValueError("The file is empty.")
    header = [names.get(re.sub(r"[^a-z]", "", _text(h).lower())) for h in rows[0]]
    if not set(need) <= set(header):
        raise ValueError(f"The first row must name the columns, for example: {example}.")
    return rows, {f: header.index(f) for f in set(header) if f}


def _counsel(rows):
    """One item per teacher, with a slot for each row (day, from, to); a teacher's rows need not be together."""
    rows, col = _columns(rows, COUNSEL_COLUMNS, ("title", "day", "from", "to"), "Teacher, Room, Day, From, To")
    teachers, errors = {}, []
    for n, r in enumerate(rows[1:MAX_ROWS + 1], start=2):
        cell = lambda f: r[col[f]] if f in col and col[f] < len(r) else ""  # noqa: E731
        name = " ".join(_text(cell("title")).split())
        if not name:
            errors.append(f"Row {n}: the teacher's name is empty.")
            continue
        day = DAYS.get(re.sub(r"[^a-z]", "", _text(cell("day")).lower())[:3])
        if day is None:
            errors.append(f"Row {n} ({name}): day not understood: '{_text(cell('day'))}'. Use e.g. Monday or Mon.")
            continue
        try:
            start, end = parse_time(cell("from")), parse_time(cell("to"))
        except ValueError:
            errors.append(f"Row {n} ({name}): time not understood: '{_text(cell('from'))}' to '{_text(cell('to'))}'. "
                          "Use e.g. 11:00 or 2:30 PM.")
            continue
        room = _text(cell("location"))
        t = teachers.setdefault(name.casefold(), {"kind": "counsel", "title": name, "location": room, "slots": []})
        if room and t["location"] and room != t["location"]:
            errors.append(f"Row {n} ({name}): a different room from this teacher's other rows. One room per teacher.")
            continue
        t["location"] = t["location"] or room
        slot = {"d": day, "from": start, "to": end}
        if slot not in t["slots"]:  # the same row twice in the file: one slot
            t["slots"].append(slot)
    return list(teachers.values()), errors


def _achievements(rows):
    rows, col = _columns(rows, ACHIEVEMENT_COLUMNS, ("title", "body"), "Name, Programme, Achievement")
    until = (date.today() + timedelta(days=14)).isoformat() + "T23:59"  # two weeks on screen, as in the editor
    items, errors = [], []
    for n, r in enumerate(rows[1:MAX_ROWS + 1], start=2):
        cell = lambda f: _text(r[col[f]]) if f in col and col[f] < len(r) else ""  # noqa: E731
        name, what = cell("title"), cell("body")
        if not name:
            errors.append(f"Row {n}: the student's name is empty.")
        elif not what:
            errors.append(f"Row {n} ({name}): write what they achieved.")
        else:
            items.append({"kind": "achievement", "title": name, "location": cell("location"), "body": what, "ends_at": until})
    return items, errors


def to_items(rows, kind):
    """(items, errors). items are plain dicts ready for validate_item; errors name the row number."""
    if kind in ("counsel", "achievement"):
        items, errors = (_counsel if kind == "counsel" else _achievements)(rows)
        if len(rows) - 1 > MAX_ROWS:
            errors.append(f"Only the first {MAX_ROWS} rows can be imported at once.")
        return items, errors
    rows = [r for r in rows if any(_text(c) for c in r)]
    if not rows:
        raise ValueError("The file is empty.")
    header = [COLUMNS.get(re.sub(r"[^a-z]", "", _text(h).lower())) for h in rows[0]]
    if "title" not in header or "start" not in header:
        need = "Title, Start date, End date, Type" if kind == "calendar" else "Title, Date, Time, Location"
        raise ValueError(f"The first row must name the columns, for example: {need}.")
    col = {f: header.index(f) for f in set(header) if f}
    items, errors = [], []
    for n, r in enumerate(rows[1:MAX_ROWS + 1], start=2):
        cell = lambda f: r[col[f]] if f in col and col[f] < len(r) else ""  # noqa: E731
        title = _text(cell("title"))
        if not title:
            errors.append(f"Row {n}: the title is empty.")
            continue
        try:
            start = parse_date(cell("start"))
        except ValueError:
            errors.append(f"Row {n} ({title}): date not understood: '{_text(cell('start'))}'. Use e.g. 15/12/2026.")
            continue
        item = {"kind": kind, "title": title, "event_date": start}
        if kind == "calendar":
            end = cell("end")
            if _text(end):
                try:
                    item["end_date"] = parse_date(end)[:10]
                except ValueError:
                    errors.append(f"Row {n} ({title}): end date not understood: '{_text(end)}'.")
                    continue
            item["event_date"] = start[:10]
            typed = _text(cell("type"))
            item["category"] = guess_category(typed) if typed else guess_category(title)
        else:
            tm = cell("time")
            if _text(tm):
                try:
                    item["event_date"] = start[:10] + "T" + parse_time(tm)
                except ValueError:
                    errors.append(f"Row {n} ({title}): time not understood: '{_text(tm)}'. Use e.g. 14:30 or 2:30 PM.")
                    continue
            item["location"] = _text(cell("location"))
        items.append(item)
    if len(rows) - 1 > MAX_ROWS:
        errors.append(f"Only the first {MAX_ROWS} rows can be imported at once.")
    return items, errors


TEMPLATES = {
    "calendar": "Title,Start date,End date,Type\nFinal examinations,15/12/2026,24/12/2026,Exam\n"
                "Winter break,26/12/2026,10/01/2027,Holiday\nCourse registration,01/02/2027,06/02/2027,Registration\n",
    "event": "Title,Date,Time,Location\nCareer fair,05/12/2026,10:00,Main auditorium\n"
             "Guest lecture,09/12/2026,2:30 PM,Room CS-201\n",
    "counsel": "Teacher,Room,Day,From,To\nDr. Ayesha Khan,\"Room 12, CS Department\",Monday,11:00,12:00\n"
               "Dr. Ayesha Khan,\"Room 12, CS Department\",Wednesday,2:00 PM,3:00 PM\nMr. Bilal Ahmad,Room 4,Tuesday,10:00,11:30\n",
    "achievement": "Name,Programme,Achievement\nAyesha Bibi,\"BS Physics, 8th semester\",\"First position in the university, BS Physics 2026\"\n"
                   "Hamza Ali,BS CS 6th semester,Gold medal in the inter-college programming contest\n",
}
