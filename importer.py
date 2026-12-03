"""Read academic-calendar or event rows from a CSV or Excel (.xlsx) file. Standard library only.
The first row holds column names, e.g.  Title | Start date | End date | Type  (calendar)
                                     or  Title | Date | Time | Location        (events)."""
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
        return list(csv.reader(io.StringIO(text), dialect))[:MAX_ROWS + 1]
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
        if cells:
            rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
        if len(rows) > MAX_ROWS:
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


def to_items(rows, kind):
    """(items, errors). items are plain dicts ready for validate_item; errors name the row number."""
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
}
