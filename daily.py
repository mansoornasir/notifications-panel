"""Hadith, Quran verse and coding challenge of the day, shown as slides in the main rotation.

Hadith and verses come from daily-texts.json next to this file: hand-picked ones that are clear on their own, with no
story, occasion or ruling behind them that needs explaining (on character, kindness, knowledge and remembering Allah).
Sahih al-Bukhari and Sahih Muslim only; verses in Arabic with Jalandhry's Urdu and Sahih International's English.
The file says where each text was taken from. Nothing is downloaded for them, so they change every day offline.

Coding: LeetCode's daily question (title, difficulty, topics and link only; never the problem text). The endpoint
is unofficial: when it fails, the slide is hidden. Today's three are in daily.json, which /api/display serves.

The control panel (Quran and Hadees) can pause each slide, set its seconds, leave texts out (setting daily_skip: one
reference per line) and swap today's pick for the next one in the list (pick_next).
"""
import datetime
import json
import os
from pathlib import Path
import threading
import urllib.request

import config

TEXTS = Path(__file__).resolve().with_name("daily-texts.json")
TODAY = config.DATA_DIR / "daily.json"
LEETCODE_URL = "https://leetcode.com/graphql"
STATUS = {"error": ""}  # the last refresh problem, for the control panel
LOCK = threading.Lock()  # the daily loop and the control panel both write daily.json
KINDS = ("hadith", "quran")


def get(url, body=None):
    headers = {"User-Agent": "notice-board/1.0"}
    if body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=60) as r:
        return json.load(r)


def write_json(path, obj):
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def leetcode():
    q = "query{activeDailyCodingChallengeQuestion{date link question{title difficulty topicTags{name}}}}"
    d = get(LEETCODE_URL, {"query": q})["data"]["activeDailyCodingChallengeQuestion"]
    level = d["question"]["difficulty"]
    if level not in ("Easy", "Medium", "Hard") or not d["link"].startswith("/problems/"):
        raise ValueError("Unexpected LeetCode answer")
    return {"date": d["date"], "title": d["question"]["title"], "difficulty": level,
            "tags": [t["name"] for t in d["question"]["topicTags"]][:4], "link": "https://leetcode.com" + d["link"]}


def skipped(settings):
    """References the control panel left out."""
    return {r.strip() for r in (settings.get("daily_skip") or "").splitlines() if r.strip()}


def pick(texts, k, start, skip):
    """The first text of list k from index start on (wrapping round) that is not left out, or None."""
    items = texts.get(k) or []
    return next((items[(start + i) % len(items)] for i in range(len(items))
                 if items[(start + i) % len(items)]["ref"] not in skip), None)


def pick_next(k, skip=()):
    """Swap today's pick of k for the next one in the list (control panel). Returns the new pick or None."""
    with LOCK:
        today = datetime.date.today()
        if read_json(TODAY).get("date") != today.isoformat():  # still yesterday's file (just after midnight)
            _refresh(True, today, set(skip))
        texts, out = read_json(TEXTS), read_json(TODAY)
        if out.get("date") != today.isoformat():
            out = {"date": today.isoformat()}
        refs = [t["ref"] for t in texts.get(k) or []]
        cur = (out.get(k) or {}).get("ref")
        new = pick(texts, k, refs.index(cur) + 1 if cur in refs else 0, set(skip) | {cur})
        if new:
            out[k] = new
            write_json(TODAY, out)
        return new


def refresh(texts=True, code=True, today=None, skip=()):
    """Make today's daily.json if it is missing or incomplete. Returns True when nothing is left to fetch today."""
    # LeetCode's day starts at midnight UTC (05:00 in Pakistan): until then keep asking, for today's question.
    # Fetched outside the lock, so the control panel never waits for a slow or missing internet connection.
    today, cur = today or datetime.date.today(), read_json(TODAY)
    utc_today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    fetched, err = None, None
    if code and (cur.get("date") != today.isoformat() or (cur.get("code") or {}).get("date") != utc_today):
        try:
            fetched, err = leetcode(), ""
        except Exception as e:
            err = f"coding challenge: {e}"
    with LOCK:
        return _refresh(texts, today, set(skip), fetched, err)


def _refresh(texts, today, skip, fetched=None, err=None):
    """err None: the coding challenge was not tried this time, so its last error stays on the panel."""
    cur = read_json(TODAY)
    out = dict(cur) if cur.get("date") == today.isoformat() else {"date": today.isoformat()}
    errors = []
    texts_now = read_json(TEXTS)
    n = today.toordinal()  # the same picks all day, a different one each day, all of them before repeating
    for k, step in (("hadith", 7919), ("quran", 104729)):
        # again when the list changed after today's pick, or the panel left today's text out
        if texts and not (out.get(k) in texts_now.get(k, []) and out[k]["ref"] not in skip):
            try:
                new = pick(texts_now, k, n * step % len(texts_now[k]), skip)
            except (KeyError, ZeroDivisionError, TypeError) as e:
                errors.append(f"{k}: daily-texts.json is missing or broken ({e!r})")
                continue
            if new:
                out[k] = new
            else:
                out.pop(k, None)  # every text left out
    if fetched:
        out["code"] = fetched
    if err:
        errors.append(err)
    if out != cur and (out.get("hadith") or out.get("quran") or out.get("code")):
        write_json(TODAY, out)  # without internet, yesterday's file stays until a fetch works
    if err is not None or errors:
        STATUS["error"] = "; ".join(errors)
    return not errors


def public(settings):
    """Today's items that are switched on, for /api/display."""
    d, skip = read_json(TODAY), skipped(settings)
    return {k: d[k] for k in ("hadith", "quran", "code")
            if settings.get("daily_" + k) == "1" and d.get(k) and d[k].get("ref") not in skip}


def status():
    return {"date": read_json(TODAY).get("date", ""), "error": STATUS["error"]}
