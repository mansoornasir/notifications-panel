#!/usr/bin/env python3
"""Notice board: keep the board's encrypted daily backup on this Linux PC (the office PC or NUC).

Installed by the setup script from Settings > Backup > "Set up office PC backup" (which fills in the values
below), so download that rather than using this template. Python 3 standard library only.

The board's address can change (DHCP): when it no longer answers there, this PC looks for it by its name on the
local network and then through this PC's own network, and takes only the device that shows the board's own
HTTPS certificate, so nothing else can pose as the board.

Each copy is the whole board: content, accounts, the app, the setup options and the board's keys (student
cards, Google Drive sign-in, HTTPS certificate, GitHub update key). The board encrypts it with the password it
showed once at setup, before it leaves the board: this PC never holds a readable copy and cannot open one.
To rebuild a board from a copy: docs/backups.md, "If the SD card dies".

  python3 pc-backup.py --install [--folder DIR] [--keep N]                copy now, then every day by itself
  python3 ~/.local/share/notice-board-backup/pc-backup.py --run           one copy now (what the timer runs)
  python3 ~/.local/share/notice-board-backup/pc-backup.py --board https://NEW-ADDRESS:8443   board moved
  python3 ~/.local/share/notice-board-backup/pc-backup.py --find          look for the board now
  python3 ~/.local/share/notice-board-backup/pc-backup.py --uninstall     stop (the copies stay)
"""
import argparse
import hashlib
import http.client
import json
import os
import re
import ipaddress
import shutil
import socket
import ssl
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

try:
    import fcntl
except ImportError:  # not Linux: only the self-test runs this there
    fcntl = None

BOARD = "__BOARD__"   # e.g. https://192.168.1.50:8443
KEY = "__KEY__"       # secret: lets this PC download the encrypted copies, nothing else
PIN = "__PIN__"       # SHA-256 of the board's HTTPS certificate (empty for plain HTTP)
NAME = "__NAME__"     # the board's host name: NAME.local finds it after its address changed

HOME = Path.home() / ".local/share/notice-board-backup"
CONF = HOME / "conf.json"
TAG = "# notice-board-backup"
DAY_S = 20 * 3600  # one copy a day; hourly tries, so a PC that was off catches up within the hour


def copies(folder):
    """The copies, oldest first by this PC's own file times: the board's date in a name can be wrong once."""
    return sorted(Path(folder).glob("notice-board-backup-*.zip.gpg"), key=lambda p: p.stat().st_mtime)


def load():
    c = {"board": BOARD, "folder": str(Path.home() / "notice-board-backups"), "keep": 14}
    if CONF.is_file():
        c.update(json.loads(CONF.read_text()))
    return c


def put(path, data, mode=0o600):
    """Write a small file without ever leaving half of it: temp name, fsync, rename."""
    tmp = path.with_name(path.name + ".tmp")
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode), "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def log(folder, text):
    line = time.strftime("%Y-%m-%d %H:%M") + "  " + text
    print(line)
    p = Path(folder) / "backup-log.txt"
    old = p.read_text(errors="replace").splitlines()[-199:] if p.is_file() else []
    put(p, ("\n".join(old + [line]) + "\n").encode(), 0o644)


def connect(board, timeout=60):
    """A connection to the board that has checked its certificate against PIN before anything is sent,
    so a device posing as the board never sees the key."""
    u = urlparse(board)
    if u.scheme != "https":
        return http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE  # self-signed: the pin below is the check
    conn = http.client.HTTPSConnection(u.hostname, u.port or 443, context=ctx, timeout=timeout)
    conn.connect()
    if hashlib.sha256(conn.sock.getpeercert(True)).hexdigest().upper() != PIN:
        conn.close()
        raise RuntimeError("another device answers at the board's address, and the board was not found on this"
                           " network. If the board was rebuilt without its keys, set this PC up again.")
    return conn


def candidates(c):
    """Where the board may be now: its name on the local network, then every other address of this PC's /24.
    The /24 at most once a day: with the board switched off for days, hourly sweeps would look like a port scan."""
    out = []
    try:
        out.append(socket.gethostbyname(NAME + ".local"))
    except OSError:
        pass
    if time.time() - c.get("scanned", 0) > DAY_S:
        c["scanned"] = time.time()
        put(CONF, json.dumps(c, indent=1).encode())
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("192.0.2.1", 9))  # picks this PC's own address; a UDP connect sends nothing
                me = s.getsockname()[0]
            out += [str(h) for h in ipaddress.ip_network(me + "/24", strict=False).hosts() if str(h) != me]
        except OSError:
            pass
    return list(dict.fromkeys(out))


def find_board(c, hosts=None):
    """The board's new address (saved in the settings), or None. Only with HTTPS: without a certificate to
    check, any device could claim to be the board."""
    if not PIN:
        return None
    port = urlparse(c["board"]).port or 443

    def check(host):
        try:
            connect(f"https://{host}:{port}", timeout=3).close()
            return host
        except (OSError, RuntimeError, http.client.HTTPException):
            return None
    with ThreadPoolExecutor(64) as ex:
        found = [h for h in ex.map(check, candidates(c) if hosts is None else hosts) if h]  # in order: the name first
    if not found:
        return None
    c["board"] = f"https://{found[0]}:{port}"
    put(CONF, json.dumps(c, indent=1).encode())
    return c["board"]


def get(c, path):
    try:
        conn = connect(c["board"])
    except (OSError, RuntimeError) as e:
        if not find_board(c):
            raise RuntimeError(f"board not reachable at {c['board']}: {e}") if isinstance(e, OSError) else e
        conn = connect(c["board"])
    conn.request("GET", path, headers={"Authorization": "Bearer " + KEY})
    conn.sock.settimeout(3 * 3600)  # the board encrypts the whole copy before it answers
    r = conn.getresponse()
    if r.status == 401:
        raise RuntimeError("the backup key was changed or turned off. Set this PC up again from Settings > Backup.")
    if r.status == 403:
        raise RuntimeError("the board refused this PC (not in --admin-allow, or it now needs its https address).")
    if r.status != 200:
        raise RuntimeError(f"the board answered {r.status}: {r.read(300).decode(errors='replace')}")
    return r


def run():
    c = load()
    folder = Path(c["folder"])
    folder.mkdir(parents=True, exist_ok=True)
    lock = open(folder / ".nb-lock", "w")
    try:  # a big copy can take longer than the hour to the next try: never two downloads at once
        if fcntl:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0
    have = copies(folder)
    if have and time.time() - have[-1].stat().st_mtime < DAY_S:
        return 0
    tmp = folder / f".nb-tmp-{os.getpid()}.gpg"
    try:
        board = c["board"]
        r = get(c, "/api/backup")
        if c["board"] != board:
            log(folder, f"The board moved: found it at {c['board']}")
        sent = re.search(r'filename="notice-board-backup-\d{4}-\d\d-\d\d\.zip\.gpg"', r.getheader("Content-Disposition", ""))
        # Named by this PC's date, not the board's: recover.sh takes the newest name, and a board clock that
        # was ahead once would make an old copy win.
        name = f"notice-board-backup-{time.strftime('%Y-%m-%d')}.zip.gpg"
        size, want = int(r.getheader("Content-Length", "-1")), r.getheader("X-Backup-SHA256", "")
        if not sent or size < 0 or not want:
            raise RuntimeError("the board sent no copy (an older version of the board?)")
        if shutil.disk_usage(folder).free < size + (1 << 30):
            raise RuntimeError(f"not enough space here for the copy ({size >> 20} MB, and 1 GB to spare)")
        h, got = hashlib.sha256(), 0
        with open(tmp, "wb") as f:
            for block in iter(lambda: r.read(1 << 20), b""):
                f.write(block)
                h.update(block)
                got += len(block)
            f.flush()
            os.fsync(f.fileno())
        # The copy is encrypted, so it can't be opened here: its length and checksum show it arrived whole.
        if got != size or h.hexdigest() != want:
            raise RuntimeError(f"the download was cut off or damaged ({got} of {size} bytes)")
        os.replace(tmp, folder / name)
        fd = os.open(folder, os.O_RDONLY)
        os.fsync(fd)
        os.close(fd)
        # recover.sh rebuilds a board from these copies: keep the board's current one beside them.
        put(folder / "recover.sh", get(c, "/api/backup/recover.sh").read(), 0o755)
        # Old copies go only now that the new one is known to be whole.
        for old in copies(folder)[:-int(c["keep"])]:
            old.unlink()
        log(folder, f"OK  {name} ({size >> 20} MB)")
        return 0
    except (OSError, RuntimeError, http.client.HTTPException) as e:
        log(folder, f"FAILED  {e}")
        return 1
    finally:
        tmp.unlink(missing_ok=True)


def crontab(lines):
    """Replace this script's lines in the user's crontab (cron runs them with nobody logged in)."""
    old = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout.splitlines()
    new = [l for l in old if not l.endswith(TAG)] + lines
    subprocess.run(["crontab", "-"], input="".join(l + "\n" for l in new), text=True, check=True)


def main():
    a = argparse.ArgumentParser(description="Notice board: encrypted daily backup on this PC")
    a.add_argument("--install", action="store_true")
    a.add_argument("--run", action="store_true")
    a.add_argument("--uninstall", action="store_true")
    a.add_argument("--find", action="store_true", help="look for the board on this network now")
    a.add_argument("--board", help="the board's new address, e.g. https://192.168.1.50:8443")
    a.add_argument("--folder", help="where to keep the copies (default ~/notice-board-backups)")
    a.add_argument("--keep", type=int, help="how many daily copies to keep (default 14)")
    args = a.parse_args()
    if "__" in BOARD + PIN + NAME or KEY.startswith("__KEY"):
        sys.exit("This is the template. Download your copy from Settings > Backup > Set up office PC backup.")
    if args.run:
        sys.exit(run())
    if args.uninstall:
        crontab([])
        sys.exit(f"Stopped. The copies are still in {load()['folder']}.")
    if args.find:
        c = load()
        c["scanned"] = 0  # asked for: look through the whole network now
        found = find_board(c)
        sys.exit(f"Found the board at {found}" if found else "The board was not found on this network (or it has no HTTPS).")
    c = load()
    if args.board:
        if not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d+)?", args.board):
            sys.exit("Give the address like https://192.168.1.50:8443")
        c["board"] = args.board
    if args.folder:
        c["folder"] = str(Path(args.folder).expanduser().resolve())
    if args.keep:
        c["keep"] = max(1, args.keep)
    if not (args.install or args.board or args.folder or args.keep):
        a.print_help()
        return
    HOME.mkdir(parents=True, exist_ok=True)
    os.chmod(HOME, 0o700)
    put(CONF, json.dumps(c, indent=1).encode())
    if args.install:
        me = HOME / "pc-backup.py"
        put(me, Path(__file__).read_bytes(), 0o700)  # holds the key: only this user may read it
        py = sys.executable or "/usr/bin/python3"
        # Every hour, and 2 minutes after a start (a power cut): only one copy a day is downloaded.
        crontab([f"@reboot sleep 120; {py} {me} --run >/dev/null 2>&1 {TAG}",
                 f"{time.localtime().tm_min} * * * * {py} {me} --run >/dev/null 2>&1 {TAG}"])
        print(f"Installed. Copies go to {c['folder']} (newest {c['keep']} kept); backup-log.txt there says how it went.")
        print("Making the first copy now (the board encrypts it first, so this can take a few minutes)...")
        sys.exit(run())
    print(f"Saved: board {c['board']}, folder {c['folder']}, keep {c['keep']}.")


if __name__ == "__main__":
    main()
