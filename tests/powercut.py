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

The pulled-plug test, from a computer on the Pi's network:

    python tests/powercut.py --pi rpi5@<pi-address> [--key ~/.ssh/<key>] [rounds]      (default 10)

The same work runs against a scratch board on the Pi (/data/notice-board/plugtest, on the data drive; it has none of the
board's keys, so it sends no Slack or health messages and makes no Drive or USB copies), reached through an SSH
tunnel. You pull the Pi's plug each round and put it back. The list of confirmed saves stays on this computer,
so a drive that loses its last writes cannot hide that by losing the list too. A round counts as a power cut only
when the Pi's boot id changed. After each start it also checks that the real board answers /api/health with ok.
"""
import argparse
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
from pathlib import Path, PurePosixPath

APP = Path(__file__).resolve().parent.parent
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")
VIDEO = b"\0\0\0\x10ftypisom\0\0\0\0" + os.urandom(1 << 20) * 30  # 30 MB: big enough to be cut off mid-upload
PI_DIR = PurePosixPath("/data/notice-board/plugtest")  # scratch board on the Pi's data drive, its own keyless parent
PI_APP = "/data/notice-board/app"
PI_PORT = 8097


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Board:
    def __init__(self, data, work, host=None, key=None):
        """host (user@address): run the server on that Pi over SSH, its log and the checks' records stay here."""
        self.data, self.port, self.host = data, free_port(), host
        self.logpath = work / "server.log"
        self.base = f"http://127.0.0.1:{self.port}"
        self.cookie = ""
        self.ssh_opts = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "ServerAliveInterval=2",
                         "-o", "ServerAliveCountMax=3"] + (["-i", os.path.expanduser(key)] if key else [])
        # Kills only our scratch server: the pid file may be stale after a reboot and name another process.
        self.kill_remote = (f'p=$(cat {PI_DIR}/pid 2>/dev/null) && grep -qz "^DATA_DIR={data}$" /proc/$p/environ '
                            f'2>/dev/null && kill -9 $p && sleep 1; true')

    def ssh(self, command, stdin=None, timeout=60):
        return subprocess.run(["ssh", *self.ssh_opts, self.host, command], input=stdin, capture_output=True,
                              text=True, encoding="utf-8", timeout=timeout)

    def start(self):
        self.log = open(self.logpath, "w")
        if self.host:
            remote = (f"{self.kill_remote}; mkdir -p {PI_DIR} && echo $$ > {PI_DIR}/pid && cd {PI_APP} && "
                      f"exec env DATA_DIR={self.data} PORT={PI_PORT} HOST=127.0.0.1 TLS_CERT= TLS_KEY= ADMIN_ALLOW= "
                      f"PUSH_PORT=0 USB_ROOT={PI_DIR}/no-usb python3 server.py")
            argv = ["ssh", *self.ssh_opts, "-o", "ExitOnForwardFailure=yes", "-L",
                    f"{self.port}:127.0.0.1:{PI_PORT}", self.host, remote]
            self.proc = subprocess.Popen(argv, stdout=self.log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        else:
            env = dict(os.environ, DATA_DIR=str(self.data), PORT=str(self.port), TLS_CERT="", TLS_KEY="",
                       ADMIN_ALLOW="", USB_ROOT=str(self.data / "no-usb"))
            self.proc = subprocess.Popen([sys.executable, "server.py"], cwd=APP, env=env, stdout=self.log,
                                         stderr=subprocess.STDOUT)
        deadline = time.time() + 60
        while time.time() < deadline and self.proc.poll() is None:
            try:
                if self.call("GET", "/api/health")[0] == 200:
                    return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("server did not start: " + self.logpath.read_text())

    def kill(self):
        self.proc.kill()  # SIGKILL / TerminateProcess: no cleanup code runs (with --pi: only the SSH tunnel)
        self.proc.wait()
        self.log.close()
        if self.host:
            self.ssh(self.kill_remote)

    def inspect(self):
        if not self.host:
            return inspect(self.data)
        r = self.ssh(f"python3 - inspect {self.data}", stdin=Path(__file__).read_text(encoding="utf-8"))
        if r.returncode:
            raise RuntimeError("inspect on the Pi failed: " + r.stderr)
        out = json.loads(r.stdout)
        out["notices"] = {int(i): t for i, t in out["notices"].items()}
        return out

    def boot_id(self):
        """The Pi's boot id, or None while it is unreachable."""
        try:
            r = self.ssh("cat /proc/sys/kernel/random/boot_id", timeout=20)
        except subprocess.TimeoutExpired:
            return None
        return r.stdout.strip() if r.returncode == 0 else None

    def real_board_problems(self):
        """After a power cut: the real board must answer ok within 3 minutes, start with its database ok (not
        restored from a backup), and the kernel must have logged no file system errors."""
        try:
            r = self.ssh("for i in $(seq 36); do curl -s -m 5 localhost:8080/api/health | grep -q '\"ok\": true' "
                         "&& break; sleep 5; done; h=$(curl -s -m 5 localhost:8080/api/health); "
                         "d=$(journalctl -u notice-board -b -q --no-pager | grep 'Database:' | tail -n 1); "
                         "e=$(journalctl -k -b -q --no-pager | grep -c 'EXT4-fs error'); "
                         "printf '%s\\n' \"$h\" \"$d\" \"$e\"", timeout=420)
        except subprocess.TimeoutExpired:
            return ["the real board did not answer within 7 minutes"]
        health, database, errors = (r.stdout.split("\n") + ["", "", ""])[:3]
        problems = [] if '"ok": true' in health else [f"the real board is not ok: {health[:200]}"]
        if "Database: ok." not in database:
            problems.append(f"the real board's database was not ok at start: {database.strip()[:200]}")
        if errors.strip() not in ("", "0"):
            problems.append(f"{errors.strip()} file system error(s) in the kernel log")
        return problems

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


def inspect(data):
    """What check() compares, read from a board's data folder. On the Pi: python3 - inspect <folder>."""
    data = Path(data)
    con = sqlite3.connect(data / "app.db")
    try:
        out = {"integrity": con.execute("PRAGMA integrity_check").fetchone()[0],
               "notices": dict(con.execute("SELECT id, title FROM items WHERE kind = 'notice'")),
               "media": [json.loads(m) for (m,) in con.execute("SELECT media FROM items")],
               "logo": (con.execute("SELECT value FROM settings WHERE key = 'logo'").fetchone() or [""])[0]}
    finally:
        con.close()
    out["files"] = [p.name for p in (data / "media").iterdir()]
    out["tmp"] = any((data / "tmp").iterdir())
    return out


def check(board, state, rnd):
    """Restart after the kill and compare with what the server confirmed. Returns a list of problems."""
    problems = []
    board.start()
    log = board.logpath.read_text()
    if "Database: ok." not in log:
        problems.append("database was not ok at start: " + log.splitlines()[0])
    seen = board.inspect()
    if seen["integrity"] != "ok":
        problems.append("integrity_check failed")
    rows, media, logo = seen["notices"], seen["media"], seen["logo"]
    for i, title in state["items"].items():
        if i in state["pending"]:  # cut off mid-request: either outcome is fine
            ok = rows.get(i) in (title, state["pending"][i])
        else:
            ok = rows.get(i) == title
        if not ok:
            problems.append(f"item {i}: expected {title!r}, found {rows.get(i)!r}")
    state["items"] = {i: t for i, t in rows.items()}  # what the next round starts from
    state["pending"].clear()
    files = set(seen["files"])
    wanted = {n for m in media for n in m} | ({logo} if logo else set())
    if wanted - files:
        problems.append(f"items point to missing files: {sorted(wanted - files)[:3]}")
    if files - wanted:
        problems.append(f"orphaned media files after the start-up sweep: {len(files - wanted)}")
    if seen["tmp"]:
        problems.append("tmp folder not empty after start")
    return [f"round {rnd}: {p}" for p in problems]


def wait_for_pi(board):
    """Wait until the Pi answers SSH again; returns its boot id."""
    while True:
        boot = board.boot_id()
        if boot:
            return boot
        time.sleep(3)


def main():
    if sys.argv[1:2] == ["inspect"]:  # run on the Pi by Board.inspect
        print(json.dumps(inspect(sys.argv[2])))
        return
    ap = argparse.ArgumentParser(description="Kill the board again and again mid-work; check nothing is lost.")
    ap.add_argument("rounds", type=int, nargs="?")
    ap.add_argument("--pi", metavar="USER@ADDRESS", help="pulled-plug test on this Pi: you pull the plug each round")
    ap.add_argument("--key", help="SSH key for --pi")
    a = ap.parse_args()
    rounds = a.rounds or (10 if a.pi else 200)
    work = Path(tempfile.mkdtemp(prefix="nb-powercut-"))
    if a.pi:
        global VIDEO
        VIDEO = VIDEO[:4 << 20]  # spares the Pi's drive and the Wi-Fi; still long enough to be cut mid-upload
        board = Board(PI_DIR / "data", work, a.pi, a.key)
        r = board.ssh(f"{board.kill_remote}; rm -rf {PI_DIR}")
        if r.returncode:
            sys.exit(f"Cannot reach {a.pi} over SSH: {r.stderr.strip()}")
    else:
        board = Board(work / "data", work)
    board.start()
    assert board.call("POST", "/api/setup", {"username": "admin", "password": "powercut-1"})[0] == 200
    state, problems, started, cuts = {"items": {}, "pending": {}}, [], time.time(), 0
    try:
        for rnd in range(1, rounds + 1):
            if board.call("GET", "/api/items")[0] != 200:
                board.call("POST", "/api/login", {"username": "admin", "password": "powercut-1"})
            stop = threading.Event()
            threads = [threading.Thread(target=worker_items, args=(board, state, stop))] + \
                      [threading.Thread(target=worker_noise, args=(board, stop)) for _ in range(3)]
            for t in threads:
                t.start()
            if a.pi:
                boot = board.boot_id()
                time.sleep(3)
                print(f"Round {rnd}/{rounds}: saving. Pull the Pi's plug now, wait 5 s, put it back.", flush=True)
                board.proc.wait()  # SSH ends when the Pi goes dark
                stop.set()
                for t in threads:
                    t.join()
                print("Connection lost. Waiting for the Pi to start again...", flush=True)
                new_boot = wait_for_pi(board)
                board.kill()  # also stops the scratch server if the Pi did not restart
                if new_boot == boot:
                    print("The Pi did not restart (the connection dropped): this round was only a kill.", flush=True)
                else:
                    cuts += 1
                    problems += [f"round {rnd}: {p}" for p in board.real_board_problems()]
            else:
                time.sleep(random.uniform(0.05, 2.5))
                board.kill()
                stop.set()
                for t in threads:
                    t.join()
            before = len(problems)
            problems += check(board, state, rnd)
            if a.pi:
                print("\n".join(problems[before:]) or f"Round {rnd}: OK, {len(state['items'])} notices kept.", flush=True)
            elif rnd % 20 == 0:
                print(f"{rnd}/{rounds} rounds, {len(state['items'])} notices, {len(problems)} problems, "
                      f"{time.time() - started:.0f} s", flush=True)
    finally:
        try:
            board.kill()
        except (OSError, subprocess.SubprocessError):
            pass  # the Pi is off; its scratch server is gone with it
    if a.pi:
        word = "OK" if cuts == rounds else f"Not a full test ({rounds - cuts} round(s) without a power cut)"
        print("\n".join(problems) or f"{word}: {rounds} rounds, {cuts} of them real power cuts; nothing lost, "
                                     f"damaged or left behind.")
        if not problems:
            board.ssh(f"rm -rf {PI_DIR}")  # kept after a problem, to look at
    else:
        print("\n".join(problems) or f"OK: {rounds} kills, nothing lost, damaged or left behind.")
    shutil.rmtree(work, ignore_errors=True)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
