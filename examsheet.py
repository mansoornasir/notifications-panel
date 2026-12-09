"""Read an exam date sheet PDF (a Word table printed to PDF) into papers: date, time, class, room, paper.

The result is only a proposal: the control panel shows it next to the PDF, and a person checks and publishes it.
Cells the rules are unsure of carry a "flag" with the reason, so the panel can point at them.

The layout this reads (Department of Computer Science date sheets):
  Date | Time | BSCS 1st Section A / Room 1 | ... | BSAI 1st Exam Hall
  02-11-26 | 8:30 - 10:00 (one merged cell for many days) | ICT | ICT | ...
Several such tables per page. A paper may span two class columns (one merged cell), a cell may wrap onto two
lines, a grey cell (no text) means no paper, and times have no AM/PM ("2:00" is 14:00).
"""
import datetime
import re
import subprocess
import xml.etree.ElementTree as ET

import config

WORD_GAP = 6.0  # points: spaces inside a cell are about 2.8, the gap between two cells at least 10
DATE_RE = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})$")
TIME_RE = re.compile(r"(\d{1,2})[:.](\d{2})\s*([ap]\.?m\.?)?", re.I)
ROOM_RE = re.compile(r"\s*\b((?:Room|Lab|Hall|Class\s*room)\s*[\w-]+|[\w-]+\s+(?:Hall|Lab|Auditorium))\s*$", re.I)
NS = "{http://www.w3.org/1999/xhtml}"


def words_from_pdf(path):
    """Pages of (x0, y0, x1, y1, text) word boxes, from poppler's pdftotext."""
    try:
        out = subprocess.run([config.PDFTOTEXT, "-bbox-layout", "-l", "20", str(path), "-"], capture_output=True,
                             timeout=60, check=True).stdout
    except FileNotFoundError:
        raise ValueError("Reading PDFs needs pdftotext (apt install poppler-utils)")
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        raise ValueError("Could not read this PDF")
    try:
        root = ET.fromstring(out)
    except ET.ParseError:
        raise ValueError("Could not read this PDF")
    return [[(float(w.get("xMin")), float(w.get("yMin")), float(w.get("xMax")), float(w.get("yMax")), w.text or "")
             for w in page.iter(NS + "word")] for page in root.iter(NS + "page")]


def lines_of(words):
    """Words grouped into lines, each line into phrases: runs of words closer than WORD_GAP (one table cell)."""
    lines = []
    for w in sorted(words, key=lambda w: (w[1], w[0])):
        if lines and abs(w[1] - lines[-1][0][1]) < 3:
            lines[-1].append(w)
        else:
            lines.append([w])
    out = []
    for ws in lines:
        ws.sort()
        phrases = []
        for w in ws:
            p = phrases[-1] if phrases else None
            if p and w[0] - p["x1"] < WORD_GAP:
                p["text"] += ("" if w[0] - p["x1"] < 1 else " ") + w[4]  # a superscript (1st) touches its number
                p["x1"], p["y1"] = w[2], max(p["y1"], w[3])
            else:
                phrases.append({"x0": w[0], "x1": w[2], "y0": w[1], "y1": w[3], "text": w[4]})
        out.append(phrases)
    return out


def mid(p):
    return (p["x0"] + p["x1"]) / 2


def to_time(h, m, ampm):
    h, m = int(h), int(m)
    if ampm:
        h = h % 12 + (12 if ampm.lower().startswith("p") else 0)
    elif h < 8:  # no AM/PM: papers are in the day, so 2:00 is 14:00 (and 12:30 stays 12:30)
        h += 12
    return f"{h:02d}:{m:02d}" if h < 24 and m < 60 else None


def parse_time(text):
    t = [to_time(*m) for m in TIME_RE.findall(text)]
    return (t[0], t[1]) if len(t) == 2 and all(t) else None


def parse_date(text):
    m = DATE_RE.match(text.strip())
    if not m:
        return None
    d, mo, y = int(m[1]), int(m[2]), int(m[3])
    try:
        return datetime.date(y + 2000 if y < 100 else y, mo, d).isoformat()
    except ValueError:
        return None


def split_header(text):
    """'BSCS 1st Section A Room 1' -> ('BSCS 1st Section A', 'Room 1'); 'BSAI 1st Exam Hall' -> ('BSAI 1st', 'Exam Hall')."""
    m = ROOM_RE.search(text)
    if not m:
        return text.strip(), ""
    return text[:m.start()].strip(), m[1].strip()


def parse_table(lines):
    """One table: lines[0] is its Date | Time | classes header. Returns papers."""
    head = lines[0]
    time_h = next(p for p in head if p["text"].lower() == "time")
    cols = [{"x": mid(p), "text": p["text"]} for p in head if p["x0"] > time_h["x1"]]
    if not cols:
        return []
    first_row = next((n for n, ln in enumerate(lines) if n and any(parse_date(p["text"]) for p in ln)), len(lines))
    for ln in lines[1:first_row]:  # header cells on two lines: "BSCS 1st Section A" / "Room 1"
        for p in ln:
            if p["x0"] > time_h["x1"]:
                min(cols, key=lambda c: abs(c["x"] - mid(p)))["text"] += " " + p["text"]
    # Column edges halfway between header centres; the last column is as wide on the right as on the left.
    xs = [c["x"] for c in cols]
    edges = [(mid(time_h) + xs[0]) / 2] + [(a + b) / 2 for a, b in zip(xs, xs[1:])]
    edges.append(xs[-1] + (xs[-1] - edges[-1]))

    rows, times, last_y = [], [], lines[first_row - 1][0]["y1"] if first_row < len(lines) else 0
    for ln in lines[first_row:]:
        y0 = min(p["y0"] for p in ln)
        if y0 - last_y > 12:  # a wide gap: the table ended (the signature, the next table)
            break
        last_y = max(p["y1"] for p in ln)
        date = next((parse_date(p["text"]) for p in ln if p["x1"] < edges[0] and parse_date(p["text"])), None)
        if date:
            rows.append({"date": date, "y0": y0, "y1": last_y, "cells": []})
        elif not rows:
            continue
        rows[-1]["y1"] = last_y
        for p in ln:
            if mid(p) < edges[0]:
                t = parse_time(p["text"])
                if t:
                    times.append(((p["y0"] + p["y1"]) / 2, t))
            else:
                rows[-1]["cells"].append(p)

    # The time cell is usually merged over many days: each day takes the nearest time label. Where the time
    # changes, the position alone cannot tell which slot the days next to the change belong to: flag both.
    for r in rows:
        centre = (r["y0"] + r["y1"]) / 2
        r["time"] = min(times, key=lambda t: abs(t[0] - centre))[1] if times else ("", "")
        r["flag"] = "" if times else "No time found for this day"
    for a, b in zip(rows, rows[1:]):
        if a["time"] != b["time"]:
            a["flag"] = b["flag"] = "Check the time: the time slot changes next to this day"
    papers = []
    for r in rows:
        (start, end), flag = r["time"], r["flag"]
        by_span = {}
        for p in r["cells"]:
            span, why = best_span(mid(p), p["x1"] - p["x0"], edges)
            by_span.setdefault(span, []).append((p["y0"], p["x0"], p["text"], why))
        for (c0, c1), parts in sorted(by_span.items()):
            parts.sort()
            text = " ".join(t for _, _, t, _ in parts)
            why = next((w for *_, w in parts if w), "")
            for c in range(c0, c1 + 1):
                cls, room = split_header(cols[c]["text"])
                papers.append({"date": r["date"], "start": start, "end": end, "class": cls, "room": room,
                               "paper": text, "flag": flag or why or ("" if room else "No room in the column heading")})
    return papers


def best_span(x, width, edges):
    """The columns a cell covers: a merged cell is centred over the columns it joins."""
    n = len(edges) - 1
    found = []
    for c0 in range(n):
        for c1 in range(c0, min(n, c0 + 5)):
            left, right = edges[c0], edges[c1 + 1]
            if width <= right - left + 4:
                found.append((abs(x - (left + right) / 2), c1 - c0, right - left, (c0, c1)))
    if not found:
        return (0, n - 1), "Check which classes this paper is for"
    best = min(f[0] for f in found)
    # A cell centred in one column is also centred over that column and its two neighbours: the narrowest wins.
    off, _, w, span = min((f for f in found if f[0] <= best + 4), key=lambda f: f[1])
    return span, ("Check which classes this paper is for" if off > 0.2 * w else "")


def parse_pages(pages):
    """{'title', 'papers'} from the word boxes of each page."""
    title, papers = "", []
    for words in pages:
        lines = lines_of(words)
        heads = [n for n, ln in enumerate(lines)
                 if {"date", "time"} <= {p["text"].lower() for p in ln}]
        if not title:
            for ln in lines[:heads[0] if heads else len(lines)]:
                text = " ".join(p["text"] for p in ln)
                if re.search(r"exam|date\s*sheet", text, re.I) and not re.search(r"dated\s*:", text, re.I):
                    title = re.sub(r"^\s*date\s*sheet\s*", "", text, flags=re.I).strip() or text
        for a, b in zip(heads, heads[1:] + [len(lines)]):
            papers += parse_table(lines[a:b])
    return {"title": title, "papers": papers}


def parse_pdf(path):
    result = parse_pages(words_from_pdf(path))
    if not result["papers"]:
        raise ValueError("No exam table found in this PDF. It needs a table with Date and Time columns,"
                         " like the department's date sheet. A scanned (photographed) sheet cannot be read.")
    return result


def validate(papers):
    """Papers from the panel's review grid, cleaned for saving. Raises ValueError with a reason."""
    if not isinstance(papers, list) or not papers:
        raise ValueError("The date sheet has no papers")
    if len(papers) > 3000:
        raise ValueError("Too many papers")
    out = []
    for n, p in enumerate(papers, 1):
        if not isinstance(p, dict):
            raise ValueError("Bad paper")
        row = {k: str(p.get(k) or "").strip()[:120] for k in ("date", "start", "end", "class", "room", "paper", "flag")}
        if not row["paper"] and not row["class"]:
            continue  # an empty row left in the grid
        try:  # YYYY-MM-DD only: fromisoformat also takes 20261215, which the display's date match would never find
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", row["date"]):
                raise ValueError
            datetime.date.fromisoformat(row["date"])
        except ValueError:
            raise ValueError(f"Row {n}: the date is missing or wrong")
        for k in ("start", "end"):
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", row[k]):
                raise ValueError(f"Row {n}: the {k} time is missing or wrong")
        if row["end"] <= row["start"]:
            raise ValueError(f"Row {n}: the paper ends before it starts")
        if not row["paper"] or not row["class"]:
            raise ValueError(f"Row {n}: the class and the paper are needed")
        out.append(row)
    if not out:
        raise ValueError("The date sheet has no papers")
    return out
