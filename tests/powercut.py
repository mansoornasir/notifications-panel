"""Kill the server again and again in the middle of work, and check nothing is lost or left behind.

    python tests/powercut.py [rounds]          (default 200; about 5 minutes per 100 rounds)

Each round starts the server on a scratch data folder, runs saves, uploads, deletes, backups and settings
changes in parallel, then kills the process at a random moment (like pulling the plug on the app) and checks
after the restart that:
  - the database is undamaged and was not rolled back to a snapshot,
  - every save the server confirmed is still there, and every confirmed delete is gone,
  - every file an item points to exists, and no half-written or orphaned files are left.
Limit: killing the process does not lose what the OS has cached but not yet written to the SD card, as a real
power cut can. The fsync calls cover that; only the pulled-plug test on the Pi proves it (docs/pi-setup.md, "Power-cut hardening").
"""
import json
import os
import random
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")
VIDEO = b"\0\0\0\x10ftypisom\0\0\0\0" + os.urandom(1 << 20) * 30  # 30 MB: big enough to be cut off mid-upload


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Board:
    def __init__(self, data):
        self.data, self.port = data, free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.cookie = ""

    def start(self):
        env = dict(os.environ, DATA_DIR=str(self.data), PORT=str(self.port), TLS_CERT="", TLS_KEY="",
                   ADMIN_ALLOW="", USB_ROOT=str(self.data / "no-usb"))
        self.log = open(self.data.parent / "server.log", "w")
        self.proc = subprocess.Popen([sys.executable, "server.py"], cwd=APP, env=env, stdout=self.log,
                                     stderr=subprocess.STDOUT)
        for _ in range(200):
            try:
                if self.call("GET", "/api/health")[0] == 200:
                    return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("server did not start: " + (self.data.parent / "server.log").read_text())

    def kill(self):
        self.proc.kill()  # SIGKILL / TerminateProcess: no cleanup code runs
        self.proc.wait()
        self.log.close()

    def call(self, method, path, body=None, raw=None, timeout=30):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Cookie": self.cookie, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                if r.headers.get("Set-Cookie"):
                    self.cookie = r.headers["Set-Cookie"].split(";")[0]
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()


def worker_items(board, state, stop):
    """Creates, edits and deletes notices, recording only what the server confirmed."""
    while not stop.is_set():
        try:
            alive = [i for i, t in state["items"].items() if t is not None]
            op = random.random()
            if op < 0.5 or not alive:
                title = f"n{random.randrange(10 ** 9)}"
                st, body = board.call("POST", "/api/items", {"kind": "notice", "title": title, "body": "x" * 2000})
                if st == 200:
                    state["items"][json.loads(body)["id"]] = title
            elif op < 0.8:
                i, title = random.choice(alive), f"e{random.randrange(10 ** 9)}"
                state["pending"][i] = title  # the edit may or may not land if we are cut off now
                if board.call("PUT", f"/api/items/{i}", {"kind": "notice", "title": title})[0] == 200:
                    state["items"][i] = title
                state["pending"].pop(i, None)
            else:
                i = random.choice(alive)
                state["pending"][i] = None
                if board.call("DELETE", f"/api/items/{i}")[0] == 200:
                    state["items"][i] = None
                state["pending"].pop(i, None)
        except OSError:
            return  # the server is gone


def worker_noise(board, stop):
    """Uploads (some large), poster items, settings, backups: everything else that writes."""
    while not stop.is_set():
        try:
            op = random.random()
            if op < 0.35:
                st, body = board.call("POST", "/api/upload?name=a.png", raw=PNG)
                if st == 200:
                    board.call("POST", "/api/items", {"kind": "media", "media": json.loads(body)["files"]})
            elif op < 0.55:
                st, body = board.call("POST", "/api/upload?name=v.mp4", raw=VIDEO, timeout=60)
                if st == 200 and random.random() < 0.5:
                    board.call("POST", "/api/items", {"kind": "media", "media": json.loads(body)["files"]})
            elif op < 0.8:
                board.call("PUT", "/api/settings", {"subtitle": f"s{random.randrange(1000)}"})
            else:
                board.call("GET", "/api/backup", timeout=60)
        except OSError:
            return


def check(board, state, rnd):
    """Restart after the kill and compare with what the server confirmed. Returns a list of problems."""
    problems = []
    board.start()
    log = (board.data.parent / "server.log").read_text()
    if "Database: ok." not in log:
        problems.append("database was not ok at start: " + log.splitlines()[0])
    con = sqlite3.connect(board.data / "app.db")
    try:
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            problems.append("integrity_check failed")
        rows = dict(con.execute("SELECT id, title FROM items WHERE kind = 'notice'"))
        media = [json.loads(m) for (m,) in con.execute("SELECT media FROM items")]
        logo = (con.execute("SELECT value FROM settings WHERE key = 'logo'").fetchone() or [""])[0]
    finally:
        con.close()
    for i, title in state["items"].items():
        if i in state["pending"]:  # cut off mid-request: either outcome is fine
            ok = rows.get(i) in (title, state["pending"][i])
        else:
            ok = rows.get(i) == title
        if not ok:
            problems.append(f"item {i}: expected {title!r}, found {rows.get(i)!r}")
    state["items"] = {i: t for i, t in rows.items()}  # what the next round starts from
    state["pending"].clear()
    files = {p.name for p in (board.data / "media").iterdir()}
    wanted = {n for m in media for n in m} | ({logo} if logo else set())
    if wanted - files:
        problems.append(f"items point to missing files: {sorted(wanted - files)[:3]}")
    if files - wanted:
        problems.append(f"orphaned media files after the start-up sweep: {len(files - wanted)}")
    if any((board.data / "tmp").iterdir()):
        problems.append("tmp folder not empty after start")
    return [f"round {rnd}: {p}" for p in problems]


def main():
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    work = Path(tempfile.mkdtemp(prefix="nb-powercut-"))
    board = Board(work / "data")
    board.start()
    assert board.call("POST", "/api/setup", {"username": "admin", "password": "powercut-1"})[0] == 200
    state, problems, started = {"items": {}, "pending": {}}, [], time.time()
    try:
        for rnd in range(1, rounds + 1):
            if board.call("GET", "/api/items")[0] != 200:
                board.call("POST", "/api/login", {"username": "admin", "password": "powercut-1"})
            stop = threading.Event()
            threads = [threading.Thread(target=worker_items, args=(board, state, stop))] + \
                      [threading.Thread(target=worker_noise, args=(board, stop)) for _ in range(3)]
            for t in threads:
                t.start()
            time.sleep(random.uniform(0.05, 2.5))
            board.kill()
            stop.set()
            for t in threads:
                t.join()
            problems += check(board, state, rnd)
            if rnd % 20 == 0:
                print(f"{rnd}/{rounds} rounds, {len(state['items'])} notices, {len(problems)} problems, "
                      f"{time.time() - started:.0f} s", flush=True)
    finally:
        board.kill()
    print("\n".join(problems) or f"OK: {rounds} kills, nothing lost, damaged or left behind.")
    shutil.rmtree(work, ignore_errors=True)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
