"""Hadith, Quran verse and coding challenge of the day, shown as slides in the main rotation.

Hadith and verses come from daily-texts.json next to this file: hand-picked ones that are clear on their own, with no
story, occasion or ruling behind them that needs explaining (on character, kindness, knowledge and remembering Allah).
Sahih al-Bukhari and Sahih Muslim only; verses in Arabic with Jalandhry's Urdu and Sahih International's English.
The file says where each text was taken from. Nothing is downloaded for them, so they change every day offline.

Coding: LeetCode's daily question (title, difficulty, topics and link only; never the problem text). The endpoint
is unofficial: when it fails, the slide is hidden. Today's three are in daily.json, which /api/display serves.
"""
import datetime
import json
import os
from pathlib import Path
import urllib.request

import config

TEXTS = Path(__file__).resolve().with_name("daily-texts.json")
TODAY = config.DATA_DIR / "daily.json"
LEETCODE_URL = "https://leetcode.com/graphql"
STATUS = {"error": ""}  # the last refresh problem, for the control panel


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


def refresh(texts=True, code=True, today=None):
    """Make today's daily.json if it is missing or incomplete. Returns True when nothing is left to fetch today."""
    today = today or datetime.date.today()
    cur = read_json(TODAY)
    out = dict(cur) if cur.get("date") == today.isoformat() else {"date": today.isoformat()}
    errors = []
    texts_now = read_json(TEXTS)
    picked = lambda k: out.get(k) in texts_now.get(k, [])
    if texts and not (picked("hadith") and picked("quran")):  # also when the list changed after today's pick
        try:
            n = today.toordinal()  # the same picks all day, a different one each day, all of them before repeating
            out["hadith"] = texts_now["hadith"][n * 7919 % len(texts_now["hadith"])]
            out["quran"] = texts_now["quran"][n * 104729 % len(texts_now["quran"])]
        except (KeyError, ZeroDivisionError) as e:
            errors.append(f"hadith and Quran: daily-texts.json is missing or broken ({e!r})")
    # LeetCode's day starts at midnight UTC (05:00 in Pakistan): until then keep asking, for today's question
    utc_today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    if code and (out.get("code") or {}).get("date") != utc_today:
        try:
            out["code"] = leetcode()
        except Exception as e:
            errors.append(f"coding challenge: {e}")
    if out != cur and (out.get("hadith") or out.get("code")):
        write_json(TODAY, out)  # without internet, yesterday's file stays until a fetch works
    STATUS["error"] = "; ".join(errors)
    return not errors


def public(settings):
    """Today's items that are switched on, for /api/display."""
    d = read_json(TODAY)
    return {k: d[k] for k in ("hadith", "quran", "code") if settings.get("daily_" + k) == "1" and d.get(k)}


def status():
    return {"date": read_json(TODAY).get("date", ""), "error": STATUS["error"]}
