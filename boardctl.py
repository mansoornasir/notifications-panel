"""Board control: control panel buttons that act on the Pi itself (docs/pi-setup.md, "Board control"). Admins only.
A fixed list of commands: nothing from the request ever reaches a command line. Shutdown and running any
script were rejected (docs/HISTORY.md): a shut-down Pi stays off until someone presses its button, and
"any script" would give every admin login the whole Pi."""
import json
import os
import shutil
import signal
import subprocess
import threading
import time

import config

# Exactly as in the sudo rule setup-pi.sh writes: sudo compares the whole command line.
REBOOT = ["/usr/bin/systemctl", "reboot"]
# Through systemd, not as a child of the server: install-app.sh restarts the server, and that would kill it.
UPDATE_UNIT = "notice-board-update.service"
UPDATE = ["/usr/bin/systemctl", "--no-block", "start", UPDATE_UNIT]
# Every Pi OS package, as a root service (deploy/os-update.sh): it outlives a server restart, unlike a child.
OS_UNIT = "notice-board-os-update.service"
OS_UPDATE = ["/usr/bin/systemctl", "--no-block", "start", OS_UNIT]
OS_MIN_FREE = 1 << 30  # on the SD card (/), where the packages go
CHECK = config.APP_DIR / "deploy" / "check-pi.sh"
REBOOTS_PER_HOUR = 3  # counted in the activity log: a reboot empties memory
TEST_S = 180  # screen test: screen_awake() says "off" this long; kiosk.sh asks every 60 s
CHECK_S = 150
CHECK_MAX = 64 * 1024
CHECK_LOCK = threading.Lock()
SCREEN_TEST = {"until": 0.0, "off": 0.0, "on": 0.0}  # in memory: a restart ends a test (the screen comes back)

NOT_PI = "Only on the board itself (a Raspberry Pi running the notice-board service)"
NO_RULE = "Not set up on this board: it needs the sudo rule from setup-pi.sh (docs/pi-setup.md, Board control)"
ACTIONS = {"screen": "restarted the screen", "app": "restarted the app", "reboot": "rebooted the board",
           "update": "checked for updates now", "check": "ran the board check", "screen-test": "tested the screen",
           "os-update": "started a Pi OS update"}


def run(argv, timeout=20):
    """Runs one fixed command (no shell) in its own process group; tests replace this."""
    p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         start_new_session=True)
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)  # the whole group: check-pi.sh starts Chromium
        out, _ = p.communicate()
        return 124, out.decode("utf-8", "replace")
    return p.returncode, out.decode("utf-8", "replace")


def later(seconds, fn):
    """After the answer has reached the panel. Tests replace this."""
    threading.Timer(seconds, fn).start()


def on_pi_service():
    """The board's own service on a Pi. Not the dev PC, not the tests: CI has passwordless sudo, and a
    button there would reboot the runner."""
    if not os.environ.get("INVOCATION_ID"):  # set by systemd for every service it starts
        return False
    try:
        with open("/proc/device-tree/model", encoding="utf-8", errors="replace") as f:
            return "Raspberry Pi" in f.read()
    except OSError:
        return False


def allowed(argv):
    """A NOPASSWD sudo rule for exactly this command line. Not "sudo -l <command>": it also says yes when the
    command is allowed with a password (the desktop user's "(ALL : ALL) ALL"), and sudo -n then refuses it."""
    try:
        rc, out = run(["sudo", "-n", "-l"], 10)
    except OSError:
        return False
    if rc != 0:
        return False
    text = " ".join(out.split())  # sudo may wrap a long rule over lines
    want = " ".join(argv)
    for part in text.split("NOPASSWD:")[1:]:
        cmds = {c.strip() for c in part.split(" (")[0].split(",")}  # up to the next "(root) ..." rule
        if want in cmds or "ALL" in cmds:
            return True
    return False


def kiosk_running():
    try:
        return run(["pgrep", "-f", "--", "--kiosk"], 10)[0] == 0
    except OSError:
        return False


def reboots_last_hour(con):
    return con.execute("SELECT COUNT(*) FROM activity WHERE action = ? AND at > datetime('now', '-1 hour')",
                       (ACTIONS["reboot"],)).fetchone()[0]


def screen_test_on():
    return time.time() < SCREEN_TEST["until"]


def polled(on):
    """kiosk.sh on this Pi asked /api/screen: note when it was told off and on during a screen test."""
    t = SCREEN_TEST
    if t["until"] and not on and not t["off"]:
        t["off"] = time.time()
    elif t["off"] and on and not t["on"]:
        t["on"] = time.time()


def os_state(unit=OS_UNIT):
    """The Pi OS update service (or another unit) as systemd sees it: LoadState, ActiveState, Result, InvocationID, times."""
    rc, out = run(["systemctl", "show", unit, "-p",
                   "LoadState,ActiveState,Result,InvocationID,ExecMainStartTimestamp,ExecMainExitTimestamp"], 10)
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def os_updating(p):
    return p.get("ActiveState") in ("activating", "active", "deactivating")


def os_journal(inv):
    """One run's output lines and the times of its first and last line. dpkg's "(Reading database ... 5%\r"
    counter makes a line binary (journalctl -o cat prints "[615B blob data]"): keep what follows the last \r."""
    out = run(["journalctl", "--no-pager", "-o", "json", "-n", "2000", "_SYSTEMD_INVOCATION_ID=" + inv], 15)[1]
    lines, times = [], []
    for row in out.splitlines():
        try:
            d = json.loads(row)
        except ValueError:
            continue
        msg = d.get("MESSAGE")
        if isinstance(msg, list):
            msg = bytes(msg).decode("utf-8", "replace")
        if isinstance(msg, str):
            lines.append(msg.rstrip("\r").rsplit("\r", 1)[-1])
            times.append(int(d.get("__REALTIME_TIMESTAMP") or 0) / 1e6)
    return lines, times


def os_update_info():
    """For the panel: the state and the newest run's output, or None off the Pi."""
    if not on_pi_service():
        return None
    p = os_state()
    running = os_updating(p)
    inv, forgot = p.get("InvocationID", ""), False
    if not inv and not running:
        # systemd forgets a oneshot that finished cleanly, result and times too (and all runs at a reboot):
        # take the newest run from the journal.
        inv = run(["journalctl", "--no-pager", "-o", "cat", "--output-fields=_SYSTEMD_INVOCATION_ID", "-n", "1",
                   "_SYSTEMD_UNIT=" + OS_UNIT], 15)[1].strip()
        forgot = True
    lines, times = os_journal(inv) if inv.isalnum() else ([], [])
    stamp = lambda t: time.strftime("%a %Y-%m-%d %H:%M:%S %Z", time.localtime(t))
    result = p.get("Result", "")
    if forgot:  # the script's last line says how it ended; cut short (a power cut) counts as an error
        result = "" if not lines else "success" if lines[-1].startswith("OK    Pi OS is up to date") else "exit-code"
    return {"running": running, "result": result,
            "started": p.get("ExecMainStartTimestamp") or (stamp(times[0]) if times else ""),
            "finished": "" if running else p.get("ExecMainExitTimestamp") or (stamp(times[-1]) if times else ""),
            "log": "\n".join(lines[-300:])[-CHECK_MAX:]}


def status(con, awake_without_test, emergency, clock_wrong):
    """Each button: '' when it can be used now, else why not."""
    if not on_pi_service():
        return {k: NOT_PI for k in ACTIONS}
    kiosk = "" if kiosk_running() else "The kiosk browser is not running on this board"
    out = {"screen": kiosk, "app": "", "check": "" if CHECK.exists() else "deploy/check-pi.sh is missing"}
    os_p = os_state()
    updating = os_updating(os_p)
    out["os-update"] = NO_RULE if os_p.get("LoadState") != "loaded" or not allowed(OS_UPDATE) else \
        "Pi OS is updating now" if updating else \
        "The read-only root is on: turn it off first (docs/pi-setup.md, Power-cut hardening, step 3)" \
        if run(["findmnt", "-n", "-o", "FSTYPE", "/"], 10)[1].strip() == "overlay" else \
        "Less than 1 GB free on the SD card" if shutil.disk_usage("/").free < OS_MIN_FREE else ""
    # A reboot kills the update halfway: dpkg then needs repairing, and the Pi may not start.
    # Nor while a check for updates from GitHub runs: it may be putting a new version in place (install-app.sh).
    out["reboot"] = NO_RULE if not allowed(REBOOT) else "Not while Pi OS is updating" if updating else \
        "Not while the board checks for a new version: try again in a minute" if os_updating(os_state(UPDATE_UNIT)) else \
        f"Already rebooted {REBOOTS_PER_HOUR} times in the last hour" if reboots_last_hour(con) >= REBOOTS_PER_HOUR else ""
    out["update"] = "Updates from GitHub are off on this board" if not (config.CONF_DIR / "update.conf").exists() \
        else NO_RULE if not allowed(UPDATE) else ""
    # screen_awake() keeps the screen on with an alert or a doubtful clock, so the test would do nothing then.
    out["screen-test"] = kiosk or ("Not during an emergency alert" if emergency else
                                   "Not while the board's clock looks wrong" if clock_wrong else
                                   "A screen test is running" if screen_test_on() else
                                   "" if awake_without_test else "The screen is off now (sleep hours, off day or holiday)")
    return out


def do(action):
    """Runs a button the caller has checked with status(). Returns a message for the panel, and the
    board check's report."""
    if action == "screen":
        rc, out = run(["pkill", "-TERM", "-f", "--", "--kiosk"], 10)
        if rc != 0:
            raise RuntimeError("Could not close the browser: " + out.strip()[:200])
        return "The screen's browser restarts in about 5 seconds.", None
    if action == "app":
        later(1, lambda: os.kill(os.getpid(), signal.SIGTERM))  # systemd starts it again (Restart=always)
        return "The app restarts now; the screens carry on within a few seconds.", None
    if action == "reboot":
        later(2, lambda: run(["sudo", "-n", *REBOOT], 30))
        return "The board restarts now and is back in about a minute.", None
    if action == "update":
        rc, out = run(["sudo", "-n", *UPDATE], 20)
        if rc != 0:
            raise RuntimeError("Could not start the update check: " + out.strip()[:200])
        return "The board is checking GitHub now. A new version, if any, installs within a few minutes (see Activity).", None
    if action == "check":
        if not CHECK_LOCK.acquire(blocking=False):
            raise RuntimeError("The board check is already running")
        try:
            rc, out = run(["bash", str(CHECK)], CHECK_S)
        finally:
            CHECK_LOCK.release()
        if len(out) > CHECK_MAX:
            out = out[:CHECK_MAX] + "\n(cut short)"
        return ("The board check took too long and was stopped." if rc == 124 else "Board check done."), out
    if action == "os-update":
        rc, out = run(["sudo", "-n", *OS_UPDATE], 20)
        if rc != 0:
            raise RuntimeError("Could not start the Pi OS update: " + out.strip()[:200])
        return "Pi OS is updating. It takes 5 to 30 minutes, and this page shows its progress. Don't unplug the board meanwhile.", None
    if action == "screen-test":
        SCREEN_TEST.update(until=time.time() + TEST_S, off=0.0, on=0.0)
        return "The screen goes off within a minute and comes back about 3 to 4 minutes after you pressed.", None
    raise KeyError(action)
