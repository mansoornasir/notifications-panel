"""Self-check: run with  python -m unittest discover -s tests  (uses a temp data dir, port chosen by OS)."""
import hashlib
import importlib.util
import http.client
import http.cookiejar
import io
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import date, timedelta
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="nb-test-")
os.environ["DATA_DIR"] = TMP
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import boardctl  # noqa: E402
import cms  # noqa: E402
import importer  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402
import examsheet  # noqa: E402
import push  # noqa: E402
import server  # noqa: E402
import qr  # noqa: E402

PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")
PDF = b"""%PDF-1.1
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]>>endobj
4 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]>>endobj
trailer<</Root 1 0 R>>
%%EOF
"""


def find_bash():
    """bash for the deploy script tests: on Windows Git's own (System32's bash.exe is WSL and drops PATH)."""
    if os.name != "nt":
        return shutil.which("bash")
    git = shutil.which("git")
    found = [p / "usr/bin/bash.exe" for p in Path(git).resolve().parents if (p / "usr/bin/bash.exe").exists()] if git else []
    return str(found[0]) if found else None


def fake_drive(drive, calls):
    """A stand-in for server.rclone: drive maps file names in the encrypted Drive folder to their bytes."""
    def rclone(*args, timeout=300):
        trash_off = args[0] == "--drive-use-trash=false"
        args = args[1:] if trash_off else args
        calls.append(args[0])
        remote = lambda a: a[len(config.CLOUD_REMOTE):]
        if args[0] == "lsf":
            return "".join(n + "\n" for n in sorted(drive))
        if args[0] == "size":
            data = drive[remote(args[-1])]
            return json.dumps({"count": 1, "bytes": 100 if isinstance(data, Exception) else len(data)})
        if args[0] == "copyto" and args[1].startswith(config.CLOUD_REMOTE):  # download
            data = drive[remote(args[1])]
            if isinstance(data, Exception):
                raise data
            Path(args[2]).write_bytes(data)
        elif args[0] == "copyto":
            drive[remote(args[2])] = Path(args[1]).read_bytes()
        elif args[0] == "deletefile":
            assert trash_off, "a deleted copy must skip Drive's Trash: trashed files still fill the 15 GB"
            drive.pop(remote(args[1]))
        return ""
    return rclone


class SelfCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init()
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        server.FAILS.clear()  # every test logs in from 127.0.0.1; earlier wrong passwords must not lock it out

    def req(self, method, path, body=None, raw=None, headers=None, opener=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=headers or {})
        if body is not None:
            r.add_header("Content-Type", "application/json")
        try:
            with (opener or self.opener).open(r) as resp:
                return resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def test_01_pure_helpers(self):
        self.assertIsNone(server.parse_range(None, 100))
        self.assertEqual(server.parse_range("bytes=0-9", 100), (0, 9))
        self.assertEqual(server.parse_range("bytes=90-", 100), (90, 99))
        self.assertEqual(server.parse_range("bytes=-10", 100), (90, 99))
        self.assertEqual(server.parse_range("bytes=50-500", 100), (50, 99))
        self.assertEqual(server.parse_range("bytes=100-", 100), "invalid")
        self.assertEqual(server.parse_range("bytes=0-1,5-6", 100), "invalid")
        self.assertTrue(server.magic_ok("image", ".png", PNG[:16]))
        self.assertFalse(server.magic_ok("image", ".jpg", b"MZ\x90\x00" + b"\0" * 12))
        h = server.hash_password("correct horse")
        self.assertTrue(server.check_password("correct horse", h))
        self.assertFalse(server.check_password("wrong", h))
        with self.assertRaises(server.ApiError):
            server.validate_item({"kind": "event", "title": "x"})  # no date
        with self.assertRaises(server.ApiError):
            server.validate_item({"kind": "notice", "title": "x", "starts_at": "not-a-date"})
        with self.assertRaises(server.ApiError):
            server.validate_item({"kind": "media", "media": ["../../etc/passwd"]})
        # "Flash to grab attention" only sticks to urgent items
        self.assertEqual(server.validate_item({"kind": "notice", "title": "x", "attention": True})["attention"], 0)
        for bad in ([], ["a.mp4"], ["x.jpg"] * (server.GALLERY_MAX + 1)):  # empty, a video, too many
            with self.assertRaises(server.ApiError):
                server.validate_item({"kind": "gallery", "title": "x", "media": bad})
        self.assertEqual(server.validate_item({"kind": "notice", "title": "x", "priority": "urgent", "attention": True})["attention"], 1)
        with self.assertRaises(server.ApiError):
            server.clean_settings({"motion": "wild"})

    def test_02_full_flow(self):
        anon = urllib.request.build_opener()
        st, body, _ = self.req("GET", "/api/me")
        self.assertTrue(json.loads(body)["needs_setup"])
        st, _, _ = self.req("POST", "/api/items", {"kind": "ticker", "title": "x"})
        self.assertEqual(st, 401)
        st, _, _ = self.req("POST", "/api/upload?name=a.png", raw=PNG, opener=anon)
        self.assertEqual(st, 401)
        st, _, _ = self.req("POST", "/api/setup", {"password": "short"})
        self.assertEqual(st, 400)
        st, _, _ = self.req("POST", "/api/setup", {"password": "s3cret-pass"})
        self.assertEqual(st, 200)
        st, _, _ = self.req("POST", "/api/setup", {"password": "another-pass"})
        self.assertEqual(st, 403)
        st, _, _ = self.req("POST", "/api/items", {"kind": "ticker", "title": "x"},
                            headers={"Origin": "http://evil.example"})
        self.assertEqual(st, 403)

        # Upload: good PNG accepted, disguised file rejected and not left on disk.
        st, body, _ = self.req("POST", "/api/upload?name=poster.png", raw=PNG)
        self.assertEqual(st, 200, body)
        png_name = json.loads(body)["files"][0]
        self.assertTrue((config.MEDIA_DIR / png_name).is_file())
        st, _, _ = self.req("POST", "/api/upload?name=evil.jpg", raw=b"MZ" + b"\0" * 100)
        self.assertEqual(st, 415)
        st, _, _ = self.req("POST", "/api/upload?name=evil.exe", raw=b"MZ" + b"\0" * 100)
        self.assertEqual(st, 415)
        self.assertEqual(list(config.TMP_DIR.iterdir()), [])

        # Create items and read them back from the public endpoint.
        st, body, _ = self.req("POST", "/api/items", {"kind": "media", "media": [png_name], "title": "Poster"})
        self.assertEqual(st, 200, body)
        media_id = json.loads(body)["id"]
        st, body, _ = self.req("POST", "/api/items", {"kind": "notice", "title": "امتحانات کا شیڈول", "body": "اردو متن"})
        self.assertEqual(st, 200, body)
        notice_id = json.loads(body)["id"]
        st, body, _ = self.req("GET", "/api/display", opener=anon)
        titles = [i["title"] for i in json.loads(body)["items"]]
        self.assertIn("امتحانات کا شیڈول", titles)

        # Notices and media share one rotation order; move swaps them.
        st, _, _ = self.req("POST", f"/api/items/{notice_id}/move", {"dir": "up"})
        self.assertEqual(st, 200)
        items = {i["id"]: i for i in json.loads(self.req("GET", "/api/items")[1])["items"]}
        self.assertLess(items[notice_id]["sort"], items[media_id]["sort"])

        # Range request for video seeking.
        st, body, hdr = self.req("GET", f"/media/{png_name}", headers={"Range": "bytes=0-7"}, opener=anon)
        self.assertEqual(st, 206)
        self.assertEqual(body, PNG[:8])
        self.assertEqual(hdr["Content-Range"], f"bytes 0-7/{len(PNG)}")

        # Static files cannot escape their folder.
        st, _, _ = self.req("GET", "/display/..%2F..%2Fserver.py", opener=anon)
        self.assertEqual(st, 404)

        # Deleting an item deletes its file.
        st, _, _ = self.req("DELETE", f"/api/items/{media_id}")
        self.assertEqual(st, 200)
        self.assertFalse((config.MEDIA_DIR / png_name).exists())

    def test_03_pdf_pages(self):
        if not shutil.which(config.PDFTOPPM) and not os.path.isfile(config.PDFTOPPM):
            self.skipTest("pdftoppm not installed")
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        st, body, _ = self.req("POST", "/api/upload?name=doc.pdf", raw=PDF)
        self.assertEqual(st, 200, body)
        self.assertEqual(len(json.loads(body)["files"]), 2)

    def test_04_sweep_after_crash(self):
        (config.TMP_DIR / "half-written").write_bytes(b"x" * 10)
        orphan = config.MEDIA_DIR / ("0" * 32 + ".png")
        orphan.write_bytes(PNG)
        db.sweep()
        self.assertEqual(list(config.TMP_DIR.iterdir()), [])
        self.assertFalse(orphan.exists())
        con = db.connect()
        self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(con.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        con.close()

    def test_05_display_skips_missing_files_and_backup_zip(self):
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        names = [json.loads(self.req("POST", "/api/upload?name=p.png", raw=PNG)[1])["files"][0] for _ in range(2)]
        for n in names:
            self.assertEqual(self.req("POST", "/api/items", {"kind": "media", "media": [n], "title": "P " + n})[0], 200)
        (config.MEDIA_DIR / names[0]).unlink()  # as after restoring an older backup
        st, body, _ = self.req("GET", "/api/display")
        shown = [m for i in json.loads(body)["items"] for m in i["media"]]
        self.assertIn(names[1], shown)
        self.assertNotIn(names[0], shown)
        self.assertTrue(json.loads(self.req("GET", "/api/settings")[1])["screens"])

        self.assertEqual(self.req("GET", "/api/backup", opener=urllib.request.build_opener())[0], 401)
        st, body, hdr = self.req("GET", "/api/backup")
        self.assertEqual((st, hdr["Content-Type"]), (200, "application/zip"))
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            self.assertIn("media/" + names[1], z.namelist())
            out = Path(TMP) / "unzipped.db"
            out.write_bytes(z.read("app.db"))
        self.assertEqual(db.check_file(out), "ok")
        self.assertEqual(list(config.TMP_DIR.iterdir()), [])

    def test_06_recovery_keeps_content_and_media(self):
        con = db.connect()
        n_items = len(db.list_items(con))
        con.close()
        media = sorted(p.name for p in config.MEDIA_DIR.iterdir())
        self.assertTrue(n_items and media)
        db.snapshot()

        def remove_db():
            for suffix in ("", "-wal", "-shm"):
                for _ in range(50):  # the server thread may still be closing its connection (Windows locks)
                    try:
                        Path(str(config.DB_PATH) + suffix).unlink(missing_ok=True)
                        break
                    except PermissionError:
                        time.sleep(0.05)

        def items_now():
            c = db.connect()
            try:
                return len(db.list_items(c))
            finally:
                c.close()

        # Damaged database file: set aside, restored from the snapshot, admin told, no media deleted.
        config.DB_PATH.write_bytes(b"garbage after power cut" * 100)
        state, msg = db.init()
        db.sweep()
        self.assertEqual(state, "recovered")
        self.assertIn("restored", msg)
        self.assertEqual(items_now(), n_items)
        self.assertEqual(sorted(p.name for p in config.MEDIA_DIR.iterdir()), media)
        self.assertTrue(list(config.DATA_DIR.glob("app.db.damaged-*")))
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        self.assertIn("restored", json.loads(self.req("GET", "/api/settings")[1])["recovery_note"])
        self.assertEqual(self.req("DELETE", "/api/recovery-note")[0], 200)
        self.assertEqual(json.loads(self.req("GET", "/api/settings")[1])["recovery_note"], "")

        # Missing database file: restored too.
        remove_db()
        self.assertEqual(db.init()[0], "recovered")
        self.assertEqual(items_now(), n_items)

        # Snapshot pruning keeps the newest BACKUP_KEEP, numbering keeps going up.
        for _ in range(config.BACKUP_KEEP + 2):
            last = db.snapshot()
        snaps = db.snapshots()
        self.assertEqual(len(snaps), config.BACKUP_KEEP)
        self.assertEqual(snaps[-1], last)

        # Database and every snapshot gone: start empty but never delete the uploads.
        for p in snaps:
            p.unlink()
        remove_db()
        state, msg = db.init()
        db.sweep()
        self.assertEqual(state, "recovered")
        self.assertIn("started empty", msg)
        self.assertEqual(sorted(p.name for p in config.MEDIA_DIR.iterdir()), media)
        # A later power cut must not delete them either, until the notice is acknowledged.
        self.assertEqual(db.init()[0], "ok")
        db.sweep()
        self.assertEqual(sorted(p.name for p in config.MEDIA_DIR.iterdir()), media)
        con = db.connect()
        db.set_settings(con, {"recovery_note": ""})
        con.close()
        db.init()
        db.sweep()
        self.assertEqual(list(config.MEDIA_DIR.iterdir()), [])

    def test_07_health_and_sleep_hours(self):
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})  # test 6 left a fresh database
        self.assertEqual(self.req("POST", "/api/login", {"password": "s3cret-pass"})[0], 200)
        self.assertEqual(self.req("GET", "/api/health")[0], 200)
        self.req("POST", "/api/items", {"kind": "ticker", "title": "t"})  # gives the clock check a reference
        self.assertEqual(self.req("PUT", "/api/settings", {"sleep_from": "25:00", "sleep_until": "07:00"})[0], 400)
        screen = lambda: json.loads(self.req("GET", "/api/screen")[1])["on"]  # noqa: E731
        self.req("PUT", "/api/settings", {"sleep_from": "", "sleep_until": "", "off_days": ""})  # the defaults may cover now
        self.assertTrue(screen())
        hm = lambda dt: time.strftime("%H:%M", time.localtime(time.time() + dt))  # noqa: E731
        # Window around now (crosses midnight if run at 23:59); one in the past for the "awake" case.
        self.assertEqual(self.req("PUT", "/api/settings", {"sleep_from": hm(-120), "sleep_until": hm(120)})[0], 200)
        self.assertFalse(screen())
        self.req("PUT", "/api/settings", {"emergency": "Fire drill"})
        self.assertTrue(screen())  # an alert always wakes the screen
        past = hm(-600)
        self.req("PUT", "/api/settings", {"emergency": "", "sleep_from": past, "sleep_until": hm(-300)})
        self.assertTrue(screen())
        self.assertEqual(json.loads(self.req("GET", "/api/display")[1])["settings"]["sleep_from"], past)
        self.req("PUT", "/api/settings", {"sleep_from": "", "sleep_until": ""})
        # Weekly off days and calendar holidays
        today_name = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[time.localtime().tm_wday]
        self.assertEqual(self.req("PUT", "/api/settings", {"exam_papers": "3"})[0], 400)  # papers on one exam slide: 4 to 20
        self.assertEqual(self.req("PUT", "/api/settings", {"exam_papers": "12"})[0], 200)
        self.assertEqual(self.req("PUT", "/api/settings", {"off_days": "mon,funday"})[0], 400)
        self.req("PUT", "/api/settings", {"off_days": today_name, "holiday_off": "1"})
        self.assertFalse(screen())
        self.req("PUT", "/api/settings", {"off_days": ""})
        self.assertTrue(screen())
        today = time.strftime("%Y-%m-%d")
        hol = json.loads(self.req("POST", "/api/items", {"kind": "calendar", "category": "holiday", "title": "Holiday",
                                                         "event_date": today, "end_date": today})[1])["id"]
        self.assertFalse(screen())
        self.req("PUT", "/api/settings", {"holiday_off": "0"})
        self.assertTrue(screen())
        self.req("DELETE", f"/api/items/{hol}")
        # Ticker style and the prayer times switch: off by default, only known values
        shown = json.loads(self.req("GET", "/api/display")[1])["settings"]
        self.assertEqual((shown["prayers"], shown["ticker_style"]), ("0", "scroll"))
        for bad in ({"ticker_style": "bounce"}, {"prayers": "yes"}, {"holiday_off": "maybe"}):
            self.assertEqual(self.req("PUT", "/api/settings", bad)[0], 400)
        self.assertEqual(self.req("PUT", "/api/settings", {"ticker_style": "static", "prayers": "1"})[0], 200)
        self.req("PUT", "/api/settings", {"ticker_style": "scroll", "prayers": "0"})
        # Lost & found: lost or found only, at most one photo, and the categories stay its own
        self.assertEqual(self.req("POST", "/api/items", {"kind": "lostfound", "title": "Wallet"})[0], 400)
        self.assertEqual(self.req("POST", "/api/items", {"kind": "calendar", "title": "x", "event_date": "2030-01-01",
                                                         "category": "lost"})[0], 400)
        code, body = self.req("POST", "/api/items", {"kind": "lostfound", "category": "found", "title": "Wallet",
                                                     "location": "Library", "body": "Student Affairs"})[:2]
        self.assertEqual(code, 200)
        self.assertIn("Wallet", [i["title"] for i in json.loads(self.req("GET", "/api/display")[1])["items"]])
        self.req("DELETE", f"/api/items/{json.loads(body)['id']}")

    def test_08_restore_from_backup(self):
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        png = json.loads(self.req("POST", "/api/upload?name=p.png", raw=PNG)[1])["files"][0]
        self.req("POST", "/api/items", {"kind": "media", "media": [png], "title": "Kept"})
        zip_bytes = self.req("GET", "/api/backup")[1]
        before = sorted(i["title"] for i in json.loads(self.req("GET", "/api/items")[1])["items"])

        # Change things after the backup: delete the poster (and its file), add a notice.
        for i in json.loads(self.req("GET", "/api/items")[1])["items"]:
            if i["title"] == "Kept":
                self.req("DELETE", f"/api/items/{i['id']}")
        self.req("POST", "/api/items", {"kind": "notice", "title": "Added later"})
        self.assertFalse((config.MEDIA_DIR / png).exists())

        # Bad uploads are refused and change nothing.
        def make_zip(entries):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                for name, data in entries:
                    z.writestr(name, data)
            return buf.getvalue()
        for bad in (b"not a zip", make_zip([("media/" + png, PNG)]),
                    make_zip([("app.db", b"junk"), ("media/" + png, PNG)]),
                    make_zip([("app.db", b""), ("../evil.py", b"x")])):
            self.assertEqual(self.req("POST", "/api/restore", raw=bad)[0], 400)
        self.assertEqual(self.req("POST", "/api/restore", raw=zip_bytes, opener=urllib.request.build_opener())[0], 401)
        self.assertIn("Added later", [i["title"] for i in json.loads(self.req("GET", "/api/items")[1])["items"]])

        st, body, _ = self.req("POST", "/api/restore", raw=zip_bytes)
        self.assertEqual(st, 200, body)
        self.assertEqual(self.req("GET", "/api/items")[0], 401)  # accounts come from the backup: log in again
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        st, body, _ = self.req("GET", "/api/items")
        self.assertEqual(st, 200)
        self.assertEqual(sorted(i["title"] for i in json.loads(body)["items"]), before)
        self.assertTrue((config.MEDIA_DIR / png).is_file())
        self.assertEqual(list(config.TMP_DIR.iterdir()), [])
        self.assertEqual(db.check_file(config.DB_PATH), "ok")

    def test_09_qr_codes(self):
        # Reed-Solomon and format bits against the published worked example / tables (thonky.com, 1-M).
        data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
        self.assertEqual(qr.rs_remainder(data, 10), [196, 35, 39, 119, 235, 215, 231, 226, 93, 23])
        m_formats = ["101010000010010", "101000100100101", "101111001111100", "101101101001011",
                     "100010111111001", "100000011001110", "100111110010111", "100101010100000"]
        self.assertEqual([format(qr.format_bits(k), "015b") for k in range(8)], m_formats)
        self.assertEqual([qr._data_capacity(v) for v in range(1, 7)], [16, 28, 44, 64, 86, 108])
        for n, size in ((10, 21), (20, 25), (60, 33), (84, 37), (100, 41)):
            m = qr.encode("x" * n)
            self.assertEqual(len(m), size)
            for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):  # finder centres are dark, rings light/dark
                self.assertTrue(m[cy][cx])
                self.assertFalse(m[cy][cx + 2])
                self.assertTrue(m[cy][cx + 3])
            self.assertTrue(m[size - 8][8])  # the always-dark module
        self.assertRaises(ValueError, qr.encode, "x" * 101)

        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        st, body, hdr = self.req("GET", "/api/qr?text=" + urllib.parse.quote("https://example.edu/form?a=1"))
        self.assertEqual((st, hdr["Content-Type"]), (200, "image/svg+xml"))
        self.assertTrue(body.startswith(b"<svg"))
        self.assertEqual(self.req("POST", "/api/items", {"kind": "notice", "title": "x", "link": "ftp://x"})[0], 400)
        self.assertEqual(self.req("POST", "/api/items", {"kind": "notice", "title": "x",
                                                          "link": "https://e.edu/" + "a" * 120})[0], 400)
        st, body, _ = self.req("POST", "/api/items", {"kind": "notice", "title": "Form", "link": "https://e.edu/f"})
        self.assertEqual(st, 200, body)

    def test_10_import_calendar_and_events(self):
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        csv_text = ("Title,Start date,End date,Type\nFinal examinations,15/12/2026,24/12/2026,Exam\n"
                    "امتحانات,2027-01-05,,\nBad row,31/31/2026,,\n")
        st, body, _ = self.req("POST", "/api/import?kind=calendar&name=c.csv", raw=csv_text.encode("utf-8-sig"))
        res = json.loads(body)
        self.assertEqual(st, 200, body)
        self.assertEqual(len(res["items"]), 2)
        self.assertEqual(res["items"][0]["event_date"], "2026-12-15")
        self.assertEqual(res["items"][0]["category"], "exam")
        self.assertEqual(len(res["errors"]), 1)
        self.assertIn("Row 4", res["errors"][0])
        n_before = len(json.loads(self.req("GET", "/api/items")[1])["items"])
        self.assertEqual(self.req("POST", "/api/import?kind=calendar&name=c.csv&commit=1",
                                  raw=csv_text.encode("utf-8-sig"))[0], 400)  # errors: nothing saved
        self.assertEqual(len(json.loads(self.req("GET", "/api/items")[1])["items"]), n_before)
        self.assertEqual(self.req("POST", "/api/import?kind=calendar&name=c.csv", raw=b"\xff\xfe\x00bad")[0], 400)

        try:
            import openpyxl
        except ImportError:
            self.skipTest("openpyxl not installed (only needed to build the test spreadsheet)")
        from datetime import datetime as dt, time as tm
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Event", "Date", "Time", "Venue"])
        ws.append(["Career fair", dt(2026, 12, 5), tm(10, 0), "Main auditorium"])
        ws.append(["Guest lecture", "09/12/2026", "2:30 PM", "CS-201"])
        ws.append(["سیمینار", dt(2026, 12, 20, 14, 30), None, ""])
        buf = io.BytesIO()
        wb.save(buf)
        st, body, _ = self.req("POST", "/api/import?kind=event&name=e.xlsx&commit=1", raw=buf.getvalue())
        self.assertEqual(st, 200, body)
        got = {i["title"]: i for i in json.loads(self.req("GET", "/api/items")[1])["items"] if i["kind"] == "event"}
        self.assertEqual(got["Career fair"]["event_date"], "2026-12-05T10:00")
        self.assertEqual(got["Guest lecture"]["event_date"], "2026-12-09T14:30")
        self.assertEqual(got["Career fair"]["location"], "Main auditorium")
        self.assertEqual(got["سیمینار"]["event_date"], "2026-12-20T14:30")

    def test_11_accounts_roles_approval_activity(self):
        admin = self.opener
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        ed = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.assertEqual(self.req("POST", "/api/users", {"username": "sara", "password": "editor-pass", "role": "editor"})[0], 200)
        self.assertEqual(self.req("POST", "/api/users", {"username": "SARA", "password": "editor-pass", "role": "editor"})[0], 400)
        self.assertEqual(self.req("POST", "/api/login", {"username": "sara", "password": "wrong-pass"}, opener=ed)[0], 401)
        self.assertEqual(self.req("POST", "/api/login", {"username": "sara", "password": "editor-pass"}, opener=ed)[0], 200)
        me = json.loads(self.req("GET", "/api/me", opener=ed)[1])["user"]
        self.assertEqual((me["username"], me["role"]), ("sara", "editor"))

        # Editors manage content, not settings, accounts, alerts or backups.
        for method, path, body in (("PUT", "/api/settings", {"emergency": "x"}), ("GET", "/api/users", None),
                                   ("GET", "/api/backup", None), ("GET", "/api/activity", None)):
            self.assertEqual(self.req(method, path, body, opener=ed)[0], 403, path)

        # With approval on, an editor's notice waits and is not on the public display.
        self.req("PUT", "/api/settings", {"require_approval": "1"}, opener=admin)
        st, body, _ = self.req("POST", "/api/items", {"kind": "notice", "title": "Editor notice"}, opener=ed)
        item_id = json.loads(body)["id"]
        self.assertEqual(json.loads(body)["status"], "pending")
        shown = lambda: [i["title"] for i in json.loads(self.req("GET", "/api/display")[1])["items"]]  # noqa: E731
        self.assertNotIn("Editor notice", shown())
        self.assertEqual(self.req("POST", f"/api/items/{item_id}/approve", opener=ed)[0], 403)
        self.assertEqual(self.req("POST", f"/api/items/{item_id}/approve", opener=admin)[0], 200)
        self.assertIn("Editor notice", shown())
        # Approved content: the editor can no longer change or delete it (an admin can).
        self.assertEqual(self.req("PUT", f"/api/items/{item_id}", {"kind": "notice", "title": "Changed"}, opener=ed)[0], 403)
        self.assertEqual(self.req("DELETE", f"/api/items/{item_id}", opener=ed)[0], 403)
        self.assertIn("Editor notice", shown())
        # Paused by an admin, it is still approved content: the editor can't delete or replace it either.
        self.assertEqual(self.req("POST", f"/api/items/{item_id}/pause", {"on": True}, opener=admin)[0], 200)
        self.assertEqual(self.req("DELETE", f"/api/items/{item_id}", opener=ed)[0], 403)
        self.assertEqual(self.req("PUT", f"/api/items/{item_id}", {"kind": "notice", "title": "Changed"}, opener=ed)[0], 403)
        self.assertEqual(self.req("POST", f"/api/items/{item_id}/pause", {"on": False}, opener=admin)[0], 200)
        self.req("PUT", "/api/settings", {"require_approval": "0"}, opener=admin)

        acts = json.loads(self.req("GET", "/api/activity", opener=admin)[1])["activity"]
        self.assertTrue(any(a["username"] == "sara" and a["action"].startswith("added") for a in acts))
        self.assertTrue(any(a["action"] == "approved" for a in acts))

        # The last admin can't be removed or demoted; a removed user's session ends at once.
        users = {u["username"]: u for u in json.loads(self.req("GET", "/api/users", opener=admin)[1])["users"]}
        self.assertEqual(self.req("DELETE", f"/api/users/{users['admin']['id']}", opener=admin)[0], 400)
        self.assertEqual(self.req("PUT", f"/api/users/{users['admin']['id']}", {"role": "editor"}, opener=admin)[0], 400)
        self.assertEqual(self.req("DELETE", f"/api/users/{users['sara']['id']}", opener=admin)[0], 200)
        self.assertEqual(self.req("GET", "/api/items", opener=ed)[0], 401)

    def test_12_screens_countdown_settings_migration(self):
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        self.assertEqual(self.req("PUT", "/api/settings", {"screen_names": "Library, cs-block"})[0], 200)
        self.assertEqual(json.loads(self.req("GET", "/api/settings")[1])["settings"]["screen_names"], "library,cs-block")
        self.assertEqual(self.req("PUT", "/api/settings", {"screen_names": "bad name!"})[0], 400)
        self.req("POST", "/api/items", {"kind": "ticker", "title": "Library only", "screens": ["library"]})
        self.req("POST", "/api/items", {"kind": "countdown", "title": "Finals", "event_date": "2027-01-10"})
        self.assertEqual(self.req("POST", "/api/items", {"kind": "countdown", "title": "No date"})[0], 400)
        titles = lambda q: [i["title"] for i in json.loads(self.req("GET", "/api/display" + q)[1])["items"]]  # noqa: E731
        self.assertIn("Library only", titles("?screen=library"))
        self.assertNotIn("Library only", titles("?screen=cs-block"))
        self.assertNotIn("Library only", titles(""))
        self.assertIn("Finals", titles("?screen=cs-block"))
        self.assertEqual(self.req("GET", "/api/display?screen=Bad!")[0], 400)
        names = {s["screen"] for s in json.loads(self.req("GET", "/api/settings")[1])["screens"]}
        self.assertTrue({"library", "cs-block", ""} <= names)
        self.req("GET", "/api/display?screen=preview-only&preview=1")
        names = {s["screen"] for s in json.loads(self.req("GET", "/api/settings")[1])["screens"]}
        self.assertNotIn("preview-only", names)

        for bad in ({"language": "fr"}, {"prayer_lat": "95"}, {"prayer_lon": "abc"}, {"jamaat_fajr": "5am"},
                    {"prayer_asr": "x"}, {"require_approval": "yes"}):
            self.assertEqual(self.req("PUT", "/api/settings", bad)[0], 400, bad)
        self.assertEqual(self.req("PUT", "/api/settings", {"language": "both", "prayer_lat": "31.52",
                                                           "prayer_lon": "74.36", "jamaat_zuhr": "13:30"})[0], 200)
        self.assertEqual(json.loads(self.req("GET", "/api/display")[1])["settings"]["jamaat_zuhr"], "13:30")

        # A database from the first release (one admin password, fewer columns) migrates in place.
        old = Path(TMP) / "old.db"
        con = sqlite3.connect(old, isolation_level=None)
        con.executescript("""
            CREATE TABLE items (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
              body TEXT NOT NULL DEFAULT '', media TEXT NOT NULL DEFAULT '[]', event_date TEXT, end_date TEXT,
              location TEXT NOT NULL DEFAULT '', category TEXT NOT NULL DEFAULT '', starts_at TEXT, ends_at TEXT,
              priority TEXT NOT NULL DEFAULT 'normal', duration_s INTEGER, sort INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL);
            CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, expires_at REAL NOT NULL);
            INSERT INTO items(kind, title, created_at) VALUES ('notice', 'Old notice', datetime('now'));
            INSERT INTO sessions VALUES ('abc', 9999999999);""")
        con.execute("INSERT INTO settings VALUES ('password_hash', ?)", (server.hash_password("old-password"),))
        con.row_factory = sqlite3.Row
        db.prepare(con)
        db.prepare(con)  # twice: nothing breaks
        item = db.list_items(con)[0]
        self.assertEqual((item["title"], item["status"], item["screens"], item["link"]), ("Old notice", "published", [], ""))
        admin = db.get_user(con, username="admin")
        self.assertTrue(server.check_password("old-password", admin["password_hash"]))
        self.assertEqual(admin["role"], "admin")
        self.assertNotIn("password_hash", db.get_settings(con))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)
        con.close()

    def test_13_backend_hardening(self):
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})
        fresh = lambda: urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

        # Login lockout: 5 failures from one address, then even the right password waits.
        o = fresh()
        for _ in range(5):
            self.assertEqual(self.req("POST", "/api/login", {"password": "wrong-pass"}, opener=o)[0], 401)
        self.assertEqual(self.req("POST", "/api/login", {"password": "wrong-pass"}, opener=o)[0], 429)
        self.assertEqual(self.req("POST", "/api/login", {"password": "s3cret-pass"}, opener=o)[0], 429)
        server.FAILS.clear()
        self.assertEqual(self.req("POST", "/api/login", {"password": "s3cret-pass"}, opener=o)[0], 200)
        # Parallel attempts can't slip past the limit: the attempt is counted before the password check.
        server.FAILS.clear()
        got = []
        ts = [threading.Thread(target=lambda: got.append(server.login_reserve("10.1.1.1", "admin")[0])) for _ in range(30)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sum(k is not None for k in got), config.LOGIN_MAX_FAILS)
        server.FAILS.clear()

        # Staff address list: the panel is refused elsewhere, the display keeps working.
        self.assertIsNone(server.parse_allow(""))
        nets = server.parse_allow("10.0.5.0/24, 10.0.6.12")
        self.assertTrue(any(server.ipaddress.ip_address("10.0.6.12") in n for n in nets))
        self.assertEqual(len(server.parse_allow("not-a-network")), 2)  # bad value: only the Pi itself
        server.ADMIN_NETS = [server.ipaddress.ip_network("10.99.0.0/16")]  # excludes 127.0.0.1
        try:
            self.assertEqual(self.req("GET", "/api/me", opener=o)[0], 403)
            self.assertEqual(self.req("POST", "/api/login", {"password": "s3cret-pass"}, opener=fresh())[0], 403)
            self.assertEqual(self.req("GET", "/admin")[0], 403)
            self.assertEqual(self.req("GET", "/api/display")[0], 200)
            self.assertEqual(self.req("GET", "/display")[0], 200)
        finally:
            server.ADMIN_NETS = None

        # ETag: an unchanged list is a 304, the screen still counts as checked in, a change gives a new tag.
        st, _, hd = self.req("GET", "/api/display?screen=etag-test")
        tag = hd["ETag"]
        self.assertEqual((st, hd["Cache-Control"]), (200, "no-cache"))
        server.SEEN.clear()
        st, _, hd = self.req("GET", "/api/display?screen=etag-test", headers={"If-None-Match": tag})
        self.assertEqual((st, hd["Content-Length"]), (304, None))
        self.assertTrue(any(name == "etag-test" for _, name in server.SEEN))
        self.req("POST", "/api/items", {"kind": "ticker", "title": "ETag change"}, opener=o)
        st, _, hd = self.req("GET", "/api/display?screen=etag-test", headers={"If-None-Match": tag})
        self.assertEqual(st, 200)
        self.assertNotEqual(hd["ETag"], tag)

        # Housekeeping removes expired sessions.
        con = db.connect()
        con.execute("INSERT INTO sessions(token_hash, expires_at, user_id) VALUES ('old', 1, 1)")
        server.housekeeping()
        self.assertIsNone(con.execute("SELECT 1 FROM sessions WHERE token_hash = 'old'").fetchone())
        con.close()

        # USB backup: valid zip, newest 3 kept, leftovers from a power cut removed, once a day.
        usb = Path(TMP) / "usb"
        usb.mkdir()
        (usb / ".nb-tmp-dead").write_bytes(b"half")
        for d in range(1, 5):
            (usb / f"notice-board-backup-2020-01-0{d}.zip").write_bytes(b"old")
        name = server.usb_backup(usb)
        self.assertEqual(sorted(p.name for p in usb.iterdir()),
                         ["notice-board-backup-2020-01-03.zip", "notice-board-backup-2020-01-04.zip", name, "recover.sh"])
        with zipfile.ZipFile(usb / name) as z:
            self.assertIn("app.db", z.namelist())
        self.assertIsNone(server.usb_backup(usb))
        # A copy dated ahead (clock was set ahead by mistake, then fixed) is replaced by one dated today.
        (usb / "notice-board-backup-2099-01-01.zip").write_bytes(b"ahead")
        self.assertEqual(server.usb_backup(usb), name)
        self.assertFalse((usb / "notice-board-backup-2099-01-01.zip").exists())
        self.assertEqual(len(list(usb.glob("*.zip"))), 3)
        self.assertIsNone(server.find_usb_folder(Path(TMP)))  # same drive as the data: never used

        # Google Drive backup: a fake rclone with a folder for the encrypted Drive folder.
        drive = {f"notice-board-backup-2020-01-0{d}.zip": b"old" for d in range(1, 9)}
        drive["notice-board-backup-2099-01-01.zip"] = b"ahead"
        calls = []
        real_rclone, server.rclone = server.rclone, fake_drive(drive, calls)
        key = cms.key()
        kname = lambda k: "cms-key-" + hashlib.sha256(k).hexdigest()[:12] + ".key"
        try:
            name = server.cloud_backup()
            self.assertEqual(sorted(drive), [kname(key)] + [f"notice-board-backup-2020-01-0{d}.zip" for d in range(3, 9)] + [name])
            self.assertEqual(drive[kname(key)], key)  # the student-card key goes up too (rclone encrypts it)
            with zipfile.ZipFile(io.BytesIO(drive[name])) as z:
                self.assertIn("app.db", z.namelist())
                self.assertFalse([n for n in z.namelist() if "cms" in n and "key" in n])  # never in a zip
            self.assertEqual(list(config.TMP_DIR.glob("cloud-*")), [])  # no zip left behind
            calls.clear()
            self.assertEqual(server.cloud_backup(), name)  # already there: only a listing
            self.assertEqual(calls, ["lsf"])
            # A new key (a rebuilt board) is uploaded beside the old one, never over it.
            cms.KEY_PATH.write_bytes(b"k" * 32)
            server.cloud_backup()
            self.assertEqual((drive[kname(key)], drive[kname(b"k" * 32)]), (key, b"k" * 32))
        finally:
            cms.KEY_PATH.write_bytes(key)
            server.rclone = real_rclone

        # HTTPS: needs openssl to make a test certificate.
        openssl = shutil.which("openssl")
        if not openssl:
            self.skipTest("openssl not found")
        cert, key, cnf = Path(TMP) / "cert.pem", Path(TMP) / "key.pem", Path(TMP) / "openssl.cnf"
        cnf.write_text("[req]\ndistinguished_name = dn\n[dn]\n")  # some openssl builds have no default config
        server.subprocess.run([openssl, "req", "-config", str(cnf), "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                               "-subj", "/CN=test", "-addext", "subjectAltName=IP:127.0.0.1",
                               "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
        ctx = server.ssl.SSLContext(server.ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        httpsd = server.TLSServer(("127.0.0.1", 0), server.Handler, ctx)
        threading.Thread(target=httpsd.serve_forever, daemon=True).start()
        server.TLS_ON = True
        try:
            client = server.ssl.create_default_context(cafile=str(cert))
            secure = urllib.request.build_opener(urllib.request.HTTPSHandler(context=client),
                                                 urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            r = urllib.request.Request(f"https://127.0.0.1:{httpsd.server_address[1]}/api/login", method="POST",
                                       data=json.dumps({"password": "s3cret-pass"}).encode(),
                                       headers={"Content-Type": "application/json"})
            with secure.open(r) as resp:
                self.assertIn("Secure", resp.headers["Set-Cookie"])
            # A broken client doesn't stop the listener.
            import socket
            with socket.create_connection(("127.0.0.1", httpsd.server_address[1])) as s:
                s.sendall(b"not tls\r\n\r\n")
            with secure.open(f"https://127.0.0.1:{httpsd.server_address[1]}/api/me") as resp:
                self.assertTrue(json.loads(resp.read())["authed"])
            # Plain HTTP now serves only the display.
            self.assertEqual(self.req("POST", "/api/login", {"password": "s3cret-pass"}, opener=fresh())[0], 403)
            no_redirect = urllib.request.build_opener(type("NoRedirect", (urllib.request.HTTPRedirectHandler,),
                                                           {"redirect_request": lambda *a: None}))
            st, _, hd = self.req("GET", "/admin", opener=no_redirect)
            self.assertEqual(st, 302)
            self.assertTrue(hd["Location"].startswith("https://127.0.0.1:"))
            self.assertEqual(self.req("GET", "/api/display")[0], 200)
        finally:
            server.TLS_ON = False
            httpsd.shutdown()
            httpsd.server_close()

    def test_14_recovery_bundle(self):
        # Each backup zip carries the whole app and the Pi's setup options, for deploy/recover.sh.
        conf = Path(TMP) / "conf"
        conf.mkdir()
        (conf / "setup-args").write_text("--admin-allow\n10.0.5.0/24, 10.0.6.12\n--https\n")
        (conf / "server.conf").write_text('ADMIN_ALLOW="10.0.5.0/24"\n')
        old, config.CONF_DIR = config.CONF_DIR, conf
        try:
            buf = io.BytesIO()
            server.write_backup_zip(buf)
        finally:
            config.CONF_DIR = old
        with zipfile.ZipFile(buf) as z:
            names = set(z.namelist())
            self.assertEqual(z.read("conf/setup-args"), (conf / "setup-args").read_bytes())
        # Every Python file and script of the app (push.sh once missed importer.py and qr.py).
        app = Path(config.APP_DIR)
        for p in [*app.glob("*.py"), *app.glob("deploy/**/*"), *app.glob("static/*/*")]:
            if p.is_dir():
                continue
            self.assertIn("app/" + p.relative_to(app).as_posix(), names)
        self.assertIn("conf/server.conf", names)
        self.assertFalse([n for n in names if n.startswith(("app/data/", "app/.")) or "__pycache__" in n
                          or n.startswith("conf/") and n not in ("conf/setup-args", "conf/server.conf")])
        # The panel's restore still takes it (app/ and conf/ are ignored there).
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        self.assertEqual(self.req("POST", "/api/restore", raw=buf.getvalue())[0], 200)
        # The USB folder gets the rebuild script, refreshed when the app's copy changes.
        usb = Path(TMP) / "usb2"
        usb.mkdir()
        (usb / "recover.sh").write_bytes(b"old")
        server.usb_backup(usb)
        self.assertEqual((usb / "recover.sh").read_bytes(), (app / "deploy" / "recover.sh").read_bytes())

    def test_15_laptop_backup_key(self):
        anon = lambda: urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        get = lambda key: self.req("GET", "/api/backup", headers={"Authorization": "Bearer " + key}, opener=anon())
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        self.assertEqual(self.req("GET", "/api/backup", opener=anon())[0], 401)  # no key, no login
        self.assertEqual(get("anything")[0], 401)  # no key set up yet

        st, body, _ = self.req("POST", "/api/laptop-backup")
        self.assertEqual(st, 200)
        script = json.loads(body)["script"]
        script.encode("ascii")  # Windows PowerShell 5.1 reads a file without a BOM as ANSI
        for ph in ("__BOARD__", "__KEY__", "__PIN__"):  # not a bare "__": the random key may contain one
            self.assertNotIn(ph, script)
        key = re.search(r"\$Key = '([^']+)'", script)[1]
        self.assertIn(f"$Board = 'http://127.0.0.1:{config.PORT}'", script)  # the board's port, from config
        self.assertIn("$Pin = ''", script)  # plain HTTP: nothing to pin

        st, body, _ = get(key)
        self.assertEqual(st, 200)
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            self.assertIn("app.db", z.namelist())
        self.assertEqual(get(key + "x")[0], 401)
        lb = json.loads(self.req("GET", "/api/settings")[1])["laptop_backup"]
        self.assertTrue(lb["on"])
        self.assertIn("from 127.0.0.1", lb["last"])
        # The key's hash is never shown, not even to admins.
        for path in ("/api/settings", "/api/display"):
            self.assertNotIn(b"laptop_key_hash", self.req("GET", path)[1])

        # Checked after require_staff(), so HTTPS-only (and the address allowlist, not testable from loopback) apply.
        try:
            server.TLS_ON = True
            self.assertEqual(get(key)[0], 403)
        finally:
            server.TLS_ON = False

        # A new script replaces the key; turning it off stops it.
        key2 = re.search(r"\$Key = '([^']+)'", json.loads(self.req("POST", "/api/laptop-backup")[1])["script"])[1]
        self.assertEqual(get(key)[0], 401)
        self.assertEqual(get(key2)[0], 200)
        self.assertEqual(self.req("DELETE", "/api/laptop-backup")[0], 200)
        self.assertEqual(get(key2)[0], 401)
        self.assertFalse(json.loads(self.req("GET", "/api/settings")[1])["laptop_backup"]["on"])

    def test_16_panel_warnings_and_clock(self):
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        today = time.strftime("%Y-%m-%d")
        tomorrow = time.strftime("%Y-%m-%d", time.localtime(time.time() + 86400))
        item = lambda **kw: {"kind": "notice", "title": "", "body": "", "starts_at": None, "ends_at": None,
                             "event_date": None, "screens": [], "programmes": [], "status": "published", **kw}
        fake = [item(title="Fee deadline", ends_at=tomorrow, screens=["lab"]), item(title="Lab only", screens=["lab"]),
                item(title="Old", ends_at="2020-01-01"), item(kind="countdown", title="Done", event_date="2020-05-01"),
                item(title="Pending", status="pending")]
        real_list, now = db.list_items, time.time()
        con = db.connect()
        try:
            db.list_items = lambda c: fake
            db.set_settings(con, {"screen_names": "lab,hall", "laptop_key_hash": "", "laptop_last": ""})
            server.USB_STATUS.update(folder="", error="")
            server.SEEN.update({("10.0.0.9", "lab"): now - 700, ("10.0.0.8", ""): now - 700})
            server.SEEN_SINCE.update({("10.0.0.9", "lab"): now - 5000, ("10.0.0.8", ""): now - 700})
            text = "\n".join(f"{lvl}: {t}" for lvl, t in server.panel_warnings(con, True))
            self.assertIn("info: Stop showing within 2 days: Fee deadline.", text)
            self.assertIn("'hall' screen has nothing", text)  # only the lab screen has items
            self.assertIn("The main screen has nothing", text)
            self.assertNotIn("'lab' screen", text)
            self.assertIn("Screen lab at 10.0.0.9 stopped checking in 11 minutes ago", text)
            self.assertNotIn("10.0.0.8", text)  # was only open for a moment: someone looked at /display
            server.SEEN[("10.0.0.6", "made-up")], server.SEEN_SINCE[("10.0.0.6", "made-up")] = now - 700, now - 5000
            self.assertNotIn("made-up", "\n".join(t for _, t in server.panel_warnings(con, True)))  # not in Settings
            server.SEEN[("10.0.0.5", "lab")] = server.SEEN_SINCE[("10.0.0.5", "lab")] = now - 650  # a quick look
            self.assertIn("Screen lab at 10.0.0.9 stopped", "\n".join(t for _, t in server.panel_warnings(con, True)))
            server.SEEN[("10.0.0.7", "lab")] = now  # the lab Pi came back on a new address
            self.assertNotIn("Screen lab", "\n".join(t for _, t in server.panel_warnings(con, True)))
            for k in [k for k in server.SEEN if k[1] == ""]:  # every screen has a name: no unnamed main screen
                server.SEEN.pop(k)
            self.assertNotIn("main screen", "\n".join(t for _, t in server.panel_warnings(con, True)))
            self.assertIn("All data is only on this Pi.", text)

            db.set_settings(con, {"laptop_key_hash": "x", "laptop_last": "2020-01-01 10:00 from 10.0.0.5"})
            text = "\n".join(t for _, t in server.panel_warnings(con, True))
            self.assertIn("laptop backup has not taken a copy since 2020-01-01", text)
            db.set_settings(con, {"laptop_last": "", "laptop_since": "2020-02-02"})  # set up, never ran
            self.assertIn("since 2020-02-02", " ".join(t for _, t in server.panel_warnings(con, True)))
            self.assertNotIn("All data is only", text)
            self.assertNotIn("laptop", "\n".join(t for _, t in server.panel_warnings(con, False)))  # editors: content only

            fake[:] = [item(title="Everywhere", starts_at=today)]
            self.assertNotIn("nothing to show", "\n".join(t for _, t in server.panel_warnings(con, False)))
        finally:
            db.list_items = real_list
            db.set_settings(con, {"screen_names": "", "laptop_key_hash": "", "laptop_last": ""})
            server.SEEN.clear()
            server.SEEN_SINCE.clear()
            con.close()

        # The panel gets the warnings and the board's time (it compares that with the staff computer's clock).
        st, body, _ = self.req("GET", "/api/settings")
        s = json.loads(body)
        self.assertIsInstance(s["warnings"], list)
        self.assertAlmostEqual(s["now"], time.time(), delta=5)
        self.assertAlmostEqual(json.loads(self.req("GET", "/api/health")[1])["now"], time.time(), delta=5)

        # Setting the clock: plausible times only, then the root helper through sudo -n.
        self.assertEqual(self.req("POST", "/api/clock", {"now": 1000})[0], 400)
        self.assertEqual(self.req("POST", "/api/clock", {"now": "x"})[0], 400)
        ms = int(time.time() * 1000)
        con = db.connect()
        con.execute("UPDATE items SET created_at = '2099-01-01 00:00:00' WHERE id = (SELECT MIN(id) FROM items)")
        self.assertFalse(server.clock_ok(con))  # content "made" in 2099: the clock was set ahead by mistake
        old_helper, old_run, calls = config.SET_CLOCK, server.subprocess.run, []
        try:
            config.SET_CLOCK = str(Path(TMP) / "no-such-helper")
            self.assertEqual(self.req("POST", "/api/clock", {"now": ms})[0], 501)  # not on a Pi
            config.SET_CLOCK = __file__
            server.subprocess.run = lambda args, **kw: calls.append(args)
            self.assertEqual(self.req("POST", "/api/clock", {"now": ms})[0], 200)
        finally:
            config.SET_CLOCK, server.subprocess.run = old_helper, old_run
        self.assertEqual(calls, [["sudo", "-n", __file__, str(ms // 1000)]])
        self.assertTrue(server.clock_ok(con))  # setting the clock brought that content back to now
        con.close()
        acts = json.loads(self.req("GET", "/api/activity")[1])["activity"]
        self.assertIn("set the board's clock", [a["action"] for a in acts])

    def test_17_video_check(self):
        box = lambda typ, *kids: struct.pack(">I", 8 + sum(map(len, kids))) + typ + b"".join(kids)
        def mp4(codec, w, h):
            hdlr = lambda kind: box(b"hdlr", b"\0" * 8, kind, b"\0" * 13)
            entry = box(codec, b"\0" * 24, struct.pack(">HH", w, h), b"\0" * 50)
            video = box(b"trak", box(b"mdia", hdlr(b"vide"), box(b"minf", box(b"stbl", box(b"stsd", b"\0\0\0\0\0\0\0\1", entry)))))
            audio = box(b"trak", box(b"mdia", hdlr(b"soun"), box(b"minf", box(b"stbl", box(b"stsd", b"\0" * 8, box(b"mp4a", b"\0" * 28))))))
            mdat = struct.pack(">I4sQ", 1, b"mdat", 16 + 64) + b"\0" * 64  # 64-bit size, moov at the end
            return box(b"ftyp", b"isom\0\0\0\0") + mdat + box(b"moov", audio, video)

        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        up = lambda data: self.req("POST", "/api/upload?name=clip.mp4", raw=data)
        st, body, _ = up(mp4(b"avc1", 1920, 1080))
        self.assertEqual(st, 200, body)
        self.assertEqual(up(mp4(b"avc1", 1080, 1920))[0], 200)  # portrait phone video
        for data, words in ((mp4(b"hvc1", 1920, 1080), "HEVC"), (mp4(b"avc1", 3840, 2160), "3840x2160"),
                            (mp4(b"mp4v", 640, 480), "MPEG-4 Part 2")):
            st, body, _ = up(data)
            self.assertEqual(st, 415)
            self.assertIn(words, json.loads(body)["error"])
        # A file whose layout we can't read still goes through (the old upload rule).
        self.assertEqual(up(b"\0\0\0\x10ftypisom\0\0\0\0" + b"\xff" * 100)[0], 200)
        self.assertEqual(list(config.TMP_DIR.iterdir()), [])

    def test_18_review_fixes(self):
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        con = db.connect()

        # First admin from another computer needs the code that only the Pi shows.
        con.execute("CREATE TABLE users_keep AS SELECT * FROM users")
        con.execute("DELETE FROM users")
        real_on_pi = server.on_pi
        try:
            server.on_pi = lambda addr: False
            (config.DATA_DIR / "setup-code").write_text("")  # emptied by a power cut: must not mean "no code"
            anon = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            me = json.loads(self.req("GET", "/api/me", opener=anon)[1])
            self.assertTrue(me["needs_setup"] and me["needs_code"])
            code = (config.DATA_DIR / "setup-code").read_text().strip()
            self.assertEqual(len(code), 10)
            new = {"username": "first", "password": "first-pass-1"}
            self.assertEqual(self.req("POST", "/api/setup", new, opener=anon)[0], 403)
            self.assertEqual(self.req("POST", "/api/setup", {**new, "code": "0" * 10}, opener=anon)[0], 403)
            self.assertEqual(self.req("POST", "/api/setup", {**new, "code": code.upper()}, opener=anon)[0], 200)
            self.assertFalse((config.DATA_DIR / "setup-code").exists())
        finally:
            server.on_pi = real_on_pi
            con.execute("DELETE FROM users")
            con.execute("INSERT INTO users SELECT * FROM users_keep")
            con.execute("DROP TABLE users_keep")
        self.assertTrue(server.on_pi("127.0.0.1") and server.on_pi("::ffff:127.0.0.1") and not server.on_pi("10.0.0.1"))

        # A negative Content-Length is refused instead of reading until the client stops.
        c = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=5)
        c.putrequest("POST", "/api/login")
        c.putheader("Content-Length", "-1")
        c.endheaders()
        self.assertEqual(c.getresponse().status, 413)
        c.close()

        # Students failing on purpose from many devices lock the account for unknown addresses only.
        server.FAILS.clear()
        for i in range(config.LOGIN_USER_MAX_FAILS):
            self.assertIsNotNone(server.login_reserve(f"10.9.9.{i}", "admin")[0])
        self.assertIsNone(server.login_reserve("10.8.8.8", "admin")[0])
        self.assertEqual(self.req("POST", "/api/login", {"password": "s3cret-pass"})[0], 200)  # 127.0.0.1 logged in before
        server.FAILS.clear()

        # The public display list has no scheduled or expired items and no staff names.
        future = time.strftime("%Y-%m-%d", time.localtime(time.time() + 3 * 86400))
        for title, extra in (("Later", {"starts_at": future}), ("Gone", {"ends_at": "2025-01-02"})):
            self.assertEqual(self.req("POST", "/api/items", {"kind": "notice", "title": title, **extra})[0], 200)
        shown = json.loads(self.req("GET", "/api/display")[1])["items"]
        self.assertFalse({"Later", "Gone"} & {i["title"] for i in shown})
        self.assertTrue(shown and all("created_by" not in i for i in shown))
        self.assertIn("Later", [i["title"] for i in json.loads(self.req("GET", "/api/items")[1])["items"]])

        # Made-up screen names can't grow the check-in list without end.
        server.SEEN.clear()
        for i in range(230):
            self.req("GET", f"/api/display?screen=fake-{i}")
        self.assertLessEqual(len(server.SEEN), 200)
        db.set_settings(con, {"screen_names": "lab"})
        self.req("GET", "/api/display?screen=lab")  # a real screen is still recorded while the list is full
        self.assertIn("lab", [n for _, n in server.SEEN])
        db.set_settings(con, {"screen_names": ""})
        server.SEEN.clear()
        server.SEEN_SINCE.clear()

        # Restore refuses a database with triggers, broken media lists or no account.
        good = self.req("GET", "/api/backup")[1]
        def altered(sql):
            path = Path(TMP) / "alter.db"
            with zipfile.ZipFile(io.BytesIO(good)) as z:
                path.write_bytes(z.read("app.db"))
                others = [(i, z.read(i)) for i in z.infolist() if i.filename != "app.db"]
            c2 = sqlite3.connect(path)
            c2.executescript(sql)
            c2.close()
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("app.db", path.read_bytes())
                for i, data in others:
                    z.writestr(i, data)
            path.unlink()
            return buf.getvalue()
        for sql, words in (("CREATE TRIGGER t AFTER INSERT ON activity BEGIN SELECT 1; END;", "not made by"),
                           ("UPDATE items SET media = 'oops';", "damaged"),
                           ("UPDATE items SET screens = '5';", "damaged"),
                           ("DELETE FROM users;", "no admin account"),
                           ("UPDATE users SET role = 'editor';", "no admin account")):
            st, body, _ = self.req("POST", "/api/restore", raw=altered(sql))
            self.assertEqual(st, 400, sql)
            self.assertIn(words, json.loads(body)["error"])
        self.assertEqual(self.req("GET", "/api/me")[0], 200)  # nothing was restored: still logged in
        con.close()

        # Spreadsheets: every part has a size limit, and far-away column letters don't make giant rows.
        import importer
        def xlsx(workbook, sheet=b""):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("xl/workbook.xml", workbook)
                z.writestr("xl/_rels/workbook.xml.rels",
                           '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                           '<Relationship Id="r1" Target="worksheets/sheet1.xml"/></Relationships>')
                z.writestr("xl/worksheets/sheet1.xml", sheet)
            return buf.getvalue()
        ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" ' \
             'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
        wb = f'<workbook {ns}><sheets><sheet name="a" r:id="r1"/></sheets></workbook>'
        with self.assertRaisesRegex(ValueError, "too large"):
            importer.read_table(xlsx(wb + " " * (6 << 20)), "big.xlsx")
        sheet = (f'<worksheet {ns}><sheetData><row><c r="A1" t="inlineStr"><is><t>Title</t></is></c>'
                 '<c r="ZZZZZZZZZZ1" t="inlineStr"><is><t>far</t></is></c></row></sheetData></worksheet>')
        self.assertEqual(importer.read_table(xlsx(wb, sheet), "c.xlsx"), [["Title"]])

    @unittest.skipUnless(cms.available(), "python3-cryptography not installed")
    def test_19_student_cards(self):
        # Page layouts as seen on the college CMS (synthetic people and numbers).
        tr = lambda *cells: "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"
        pages = {
            "dashboard": "<h3>Academics</h3><h3>Ali Khan BSSE-990001 Faculty of Numerical Sciences</h3>"
                         "<p>Academic Standings: CGPA: 1.95 Earned Cr : 100.0 Total Cr : 0.0</p><script>var CGPA = 9;</script>"
                         "<a><i>bell</i> 2 Notifications Alerts</a>",
            "results": "<table>" + tr("Term", "Grade Points", "Cumulative GP", "Attempted CH", "Earned CH", "Cumulative CH", "SGPA", "CGPA")
                       + tr("Fall 2024", "50", "50", "18", "18", "18", "2.10", "2.10")
                       + tr("Course", "Credit Hours", "Grade Pts", "Final Grade", "Obtained Marks", "GPA")
                       + tr("Calculus", "3.0", "0", "F", "40", "0") + tr("Physics", "3.0", "9", "B", "75", "3")
                       + tr("Spring 2025", "50", "100", "18", "18", "36", "1.80", "1.95")
                       + tr("Course", "Credit Hours", "Grade Pts", "Final Grade", "Obtained Marks", "GPA")
                       + tr("Statistics", "3.0", "0", "F", "45", "0")
                       + tr("Fall 2025", "", "", "15", "", "", "", "")
                       + tr("Course", "Credit Hours", "Grade Pts", "Final Grade", "Obtained Marks", "GPA")
                       + tr("Databases", "3.0", "0", "F", "", "0") + "</table>",  # term still running: not a fail
            "invoices": "<table>" + tr("Invoice Date", "Due Date", "Term", "Semester", "Challan Type", "Challan ID", "Scholarship %",
                                       "Payable Amount", "Status", "Print/Save", "Action", "Paid Date")
                        + tr("2026-01-01", "2026-01-30", "Fall 2025", "-", "Main", "1", "0.0", "40,000", "Cancel", "", "", "")
                        + tr("2026-02-01", "2026-03-01", "Fall 2025", "-", "Main", "2", "25.0", "30,000", "Unpaid", "", "", "") + "</table>",
            "reg_cards": "<h3>Main Registration access denied due to Fall 2025 Result awaiting!</h3>",
            "requests": "<table>" + tr("Reference No", "Category", "Subcategory", "Processing Type", "Subject", "Request Date", "Status", "Action", "")
                        + tr("R1", "Academic", "-", "Normal", "Transcript", "2026-02-02", "Approved", "", "") + "</table>",
            "attendance": "<h3>Attendance</h3>" + "".join(
                f'<h3 class="mt-3 uk-accordion-title" id="c{i}"><div><span>{name}</span><div><span>Attendance: {pct}%</span></div></div></h3>'
                '<div><ul><li><a href="#">Lecture</a></li></ul><b>Course :</b><span>x</span><table>'
                + tr("Sr. no", "Date", "Status", "Fine") + "".join(rows) + "</table></div>"
                for i, (name, pct, rows) in enumerate((
                    ("Algebra &amp; Logic", "75.0", [tr(n, "2026-02-0" + str(n), "Present", "-") for n in "123"] + [tr("4", "2026-02-05", "Absent", "-")]),
                    ("Networks", "25.0", [tr("1", "2026-02-01", "Present", "-")] + [tr(n, "2026-02-0" + str(n), "Absent", "-") for n in "234"]),
                    ("Networks (Lab)", "100.0", [tr("1", "2026-02-02", "Present", "-") + "</table><table>"
                                                 + tr("Sr. no", "Date", "Status", "Fine")]),  # a second tab, header only
                    ("Graphics", "100.0", ["<tr><td colspan=4>Attendance Not Marked</td></tr>"])))),
        }
        s = cms.summarise(pages, "BSSE-990001", True, {"cms_probation": "2.00", "cms_credits": "BSSE=136, *=130"},
                          today=__import__("datetime").date(2026, 2, 20))
        self.assertEqual(s["name"], "Ali Khan")
        self.assertEqual(s["grades"], {"cgpa": 1.95, "sgpa": 1.8, "term": "Spring 2025", "trend": "down", "probation": True})
        self.assertEqual(s["credits"], {"earned": 100.0, "total": 136})
        self.assertEqual(s["repeat"], ["Calculus", "Statistics"])
        self.assertEqual(s["fee"], {"due": "2026-03-01", "overdue": False})
        self.assertEqual(s["scholarship"], 25.0)
        self.assertIn("access denied", s["registration"])
        self.assertEqual(s["requests"], [{"what": "Transcript", "status": "Approved"}])
        self.assertEqual(s["notifications"], 2)
        self.assertEqual(s["attendance"], [{"course": "Algebra & Logic", "percent": 75},  # 3 of 4, one absence: no line
                                           {"course": "Networks", "percent": 25, "need": 8, "absent": 3},  # 9 of 12 after 8 more
                                           {"course": "Networks (Lab)", "percent": 100},
                                           {"course": "Graphics", "percent": None}])  # the CMS says 100% before any class
        # The grade is read by its column name, wherever the column is.
        moved = pages["results"].replace(tr("Calculus", "3.0", "0", "F", "40", "0"), tr("Calculus", "F", "3.0", "0", "40", "0")).replace(
            tr("Course", "Credit Hours", "Grade Pts", "Final Grade", "Obtained Marks", "GPA"),
            tr("Course", "Final Grade", "Credit Hours", "Grade Pts", "Obtained Marks", "GPA"), 1)
        self.assertEqual(cms.summarise({**pages, "results": moved}, "BSSE-990001", True, {})["repeat"], ["Calculus", "Statistics"])
        # Dates the board can't read: no absence line rather than a guess at their order.
        odd = pages["attendance"].replace("2026-02-0", "0", 99)
        self.assertNotIn("absent", cms.summarise({**pages, "attendance": odd}, "BSSE-990001", True, {})["attendance"][1])
        hidden = cms.summarise(pages, "BSSE-990001", False, {"cms_probation": "2.00", "cms_credits": "*=130"})
        self.assertIsNone(hidden["grades"])
        self.assertEqual(hidden["repeat"], [])
        self.assertEqual(hidden["credits"]["total"], 130)
        spec = "BSCS=133, BSSE=136, BSAI=134, MSCS=30, PHD=48"  # the five programmes, as the panel saves them
        for reg, total in (("BSCS-990001", 133), ("BSAI-990001", 134), ("MS-CS-230001", 30), ("MSCS-230001", 30),
                           ("PhD-CS-210001", 48), ("MPHIL-210001", None)):
            self.assertEqual(cms.credits_total(spec, reg), total, reg)
        only_dash = cms.summarise({"dashboard": pages["dashboard"]}, "BSSE-990001", True, {"cms_credits": ""})
        self.assertIsNone(only_dash["credits"])
        self.assertEqual(only_dash["grades"]["cgpa"], 1.95)
        self.assertIsNone(only_dash["attendance"])  # page missing: the board says so instead of showing nothing
        with self.assertRaises(ValueError):
            cms.parse_credits("BSSE=lots")

        # Settings: validated, and the private ones never reach the public display feed.
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        for bad in ({"cms_probation": "5"}, {"cms_credits": "BSSE"}, {"cms_seconds": "2"}, {"cms_enabled": "yes"},
                    {"cms_forget_days": "-1"}, {"cms_forget_days": "4000"}):
            self.assertEqual(self.req("PUT", "/api/settings", bad)[0], 400, bad)
        self.assertEqual(self.req("PUT", "/api/settings", {"cms_credits": "BSSE=136, *=130", "cms_probation": "2.00"})[0], 200)
        feed = json.loads(self.req("GET", "/api/display")[1])["settings"]
        self.assertIn("cms_enabled", feed)
        self.assertNotIn("cms_credits", feed)
        self.assertNotIn("cms_probation", feed)
        self.assertEqual(self.req("POST", "/api/tap", {"code": "BSSE-990001"})[0], 404)  # feature off

        # Enrolment checks the password with the CMS (stubbed here) and stores it only encrypted.
        real = (cms.Session.login, cms.Session.logout, cms.fetch)
        calls = []

        def fake_login(sess, reg_no, pw):
            if pw != "good-pass":
                raise cms.WrongPassword()
        try:
            cms.Session.login, cms.Session.logout = fake_login, lambda sess: None
            cms.fetch = lambda reg_no, pw: calls.append(pw) or pages
            enrol = {"reg_no": "BSSE-990001", "password": "good-pass", "consent": True}
            self.assertEqual(self.req("POST", "/api/cms/students", {**enrol, "consent": False})[0], 400)
            self.assertEqual(self.req("POST", "/api/cms/students", {**enrol, "password": "bad"})[0], 400)
            self.assertEqual(self.req("POST", "/api/cms/students", enrol)[0], 200)
            con = db.connect()
            row = con.execute("SELECT * FROM cms_students").fetchone()
            self.assertNotIn(b"good-pass", bytes(row["secret"]))
            self.assertNotIn("BSSE-990001", row["card_hash"])
            self.assertEqual(con.execute("SELECT detail FROM activity WHERE action = 'enrolled student'").fetchone()[0], "BSSE-990001")
            self.assertNotIn("good-pass", json.dumps([dict(r) for r in con.execute("SELECT * FROM activity")]))
            listed = json.loads(self.req("GET", "/api/cms/students")[1])["students"]
            self.assertEqual([s["reg_no"] for s in listed], ["BSSE-990001"])
            self.assertNotIn("secret", listed[0])

            # A tap works only from the board itself (or an admin's computer, below), and only while the feature is on.
            self.req("PUT", "/api/settings", {"cms_enabled": "1"})
            real_on_pi = server.on_pi
            server.on_pi = lambda addr: False
            stranger = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            try:
                self.assertEqual(self.req("POST", "/api/tap", {"code": "BSSE-990001"}, opener=stranger)[0], 403)
            finally:
                server.on_pi = real_on_pi
            self.assertEqual(self.req("POST", "/api/tap", {"code": "BSSE-000000"})[0], 404)
            st, body, _ = self.req("POST", "/api/tap", {"code": "bsse-990001 "})
            self.assertEqual(st, 200, body)
            self.assertEqual(json.loads(body)["grades"]["cgpa"], 1.95)
            self.assertEqual(calls, ["good-pass"])
            self.req("POST", "/api/tap", {"code": "BSSE-990001"})
            self.assertEqual(len(calls), 1)  # a second tap within 30 s shows the same answer without a new login

            # An admin testing taps on a laptop (/display, logged in): the summary, and a line in the activity log.
            self.assertEqual(self.req("POST", "/api/users", {"username": "tapper", "password": "editor-pass", "role": "editor"})[0], 200)
            editor = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            self.assertEqual(self.req("POST", "/api/login", {"username": "tapper", "password": "editor-pass"}, opener=editor)[0], 200)
            server.on_pi = lambda addr: False
            try:
                self.assertEqual(self.req("POST", "/api/tap", {"code": "BSSE-990001"}, opener=editor)[0], 403)
                st, body, _ = self.req("POST", "/api/tap", {"code": "BSSE-990001"})
            finally:
                server.on_pi = real_on_pi
            self.assertEqual((st, json.loads(body)["reg_no"]), (200, "BSSE-990001"))
            self.assertEqual(con.execute("SELECT detail FROM activity WHERE action = 'tested a card tap' "
                                         "ORDER BY id DESC").fetchone()[0], "BSSE-990001")

            # Show board taps here: while a panel asks, the board's next tap goes to it once, and the board says so.
            self.assertEqual(self.req("GET", "/api/cms/watch?after=-1", opener=editor)[0], 403)
            self.assertFalse(json.loads(self.req("POST", "/api/tap", {"code": "BSSE-990001"})[1]).get("watched"))
            self.assertEqual(self.req("POST", "/api/cms/watch", {})[0], 200)
            seq = json.loads(self.req("GET", "/api/cms/watch?after=-1")[1])["seq"]
            self.assertTrue(json.loads(self.req("POST", "/api/tap", {"code": "BSSE-990001"})[1])["watched"])
            w = json.loads(self.req("GET", f"/api/cms/watch?after={seq}")[1])
            self.assertEqual((w["status"], w["result"]["reg_no"]), (200, "BSSE-990001"))
            self.assertNotIn("watched", w["result"])
            self.assertIsNone(json.loads(self.req("GET", f"/api/cms/watch?after={w['seq']}")[1])["result"])  # once only
            self.assertEqual(con.execute("SELECT detail FROM activity WHERE action = 'saw a board tap' "
                                         "ORDER BY id DESC").fetchone()[0], "BSSE-990001")
            self.assertEqual(self.req("DELETE", "/api/cms/watch")[0], 200)
            self.assertFalse(json.loads(self.req("POST", "/api/tap", {"code": "BSSE-990001"})[1]).get("watched"))
            self.assertEqual(len(calls), 1)  # all of these came from the 30 s memory, not new CMS logins

            # CMS down: a message, nothing changes. Wrong password: marked, and never tried again.
            cms.RECENT.clear()
            cms.fetch = lambda reg_no, pw: (_ for _ in ()).throw(cms.Unreachable("down"))
            self.assertEqual(self.req("POST", "/api/tap", {"code": "BSSE-990001"})[0], 503)
            self.assertEqual(con.execute("SELECT status FROM cms_students").fetchone()[0], "ok")
            cms.fetch = lambda reg_no, pw: (_ for _ in ()).throw(cms.WrongPassword())
            self.assertEqual(self.req("POST", "/api/tap", {"code": "BSSE-990001"})[0], 409)
            self.assertEqual(con.execute("SELECT status FROM cms_students").fetchone()[0], "wrong-password")
            cms.RECENT.clear()
            cms.fetch = lambda reg_no, pw: calls.append(pw) or pages
            self.assertEqual(self.req("POST", "/api/tap", {"code": "BSSE-990001"})[0], 409)
            self.assertEqual(len(calls), 1)

            # Enrolling again fixes it. A different key (new SD card, restored backup) asks to enrol again.
            self.assertEqual(self.req("POST", "/api/cms/students", enrol)[0], 200)
            self.assertEqual(self.req("POST", "/api/tap", {"code": "BSSE-990001"})[0], 200)
            cms.RECENT.clear()
            old_key = cms.KEY_PATH.read_bytes()
            cms.KEY_PATH.write_bytes(b"\x01" * 32)
            self.assertEqual(self.req("POST", "/api/tap", {"code": "BSSE-990001"})[0], 404)  # card no longer matches
            listed = json.loads(self.req("GET", "/api/cms/students")[1])["students"]
            self.assertEqual(listed[0]["status"], "re-enrol")  # the panel says so, not "Active"
            cms.KEY_PATH.write_bytes(old_key)
            # The old key put back (the Drive copy): the student and their card work again, no enrolling.
            listed = json.loads(self.req("GET", "/api/cms/students")[1])["students"]
            self.assertEqual(listed[0]["status"], "ok")
            con.execute("UPDATE cms_students SET status = 're-enrol'")  # flagged by a tap instead of the panel
            con.commit()
            cms.RECENT.clear()
            saved = cms.CHECKS.pop("BSSE-990001", [])  # this extra tap must not use up the hourly limit
            self.assertEqual(self.req("POST", "/api/tap", {"code": "BSSE-990001"})[0], 200)
            cms.CHECKS["BSSE-990001"] = saved
            self.assertEqual(con.execute("SELECT status FROM cms_students").fetchone()[0], "ok")

            # The key never leaves the board in a backup.
            st, body, _ = self.req("GET", "/api/backup")
            self.assertEqual(st, 200)
            self.assertFalse([n for n in zipfile.ZipFile(io.BytesIO(body)).namelist() if "cms.key" in n])

            # A linked card replaces the roll number; enrolling again (new password) keeps the card.
            self.assertEqual(self.req("POST", "/api/cms/students", enrol)[0], 200)
            self.assertEqual(self.req("PUT", "/api/cms/students/BSSE-990001", {"card": "bad card!"})[0], 400)
            self.assertEqual(self.req("PUT", "/api/cms/students/BSSE-000000", {"card": "12345678"})[0], 404)
            self.assertEqual(self.req("PUT", "/api/cms/students/BSSE-990001", {"card": "0004571234"})[0], 200)
            self.assertEqual(self.req("POST", "/api/tap", {"code": "BSSE-990001"})[0], 404)
            self.assertEqual(self.req("POST", "/api/tap", {"code": "0004571234", "gap_ms": 10})[0], 200)
            self.assertEqual(self.req("POST", "/api/cms/students", enrol)[0], 200)
            self.assertEqual(self.req("POST", "/api/tap", {"code": "BSSE-990001"})[0], 404)
            self.assertEqual(self.req("POST", "/api/tap", {"code": "0004571234", "gap_ms": 10})[0], 200)
            self.assertEqual(self.req("POST", "/api/cms/students", {**enrol, "reg_no": "BSSE-990002", "card": "0004571234"})[0], 409)
            self.assertEqual(json.loads(self.req("GET", "/api/cms/students")[1])["students"][0]["card"], 1)
            self.assertNotIn("0004571234", json.dumps([dict(r) for r in con.execute("SELECT * FROM activity")]))
            # The panel lists the card number; the database keeps it only sealed. A card linked before numbers were
            # kept gets it at its next tap.
            self.assertEqual(json.loads(self.req("GET", "/api/cms/students")[1])["students"][0]["card_no"], "0004571234")
            self.assertNotIn(b"0004571234", bytes(con.execute("SELECT card_no FROM cms_students").fetchone()[0]))
            con.execute("UPDATE cms_students SET card_no = NULL")
            con.commit()
            self.assertIsNone(json.loads(self.req("GET", "/api/cms/students")[1])["students"][0]["card_no"])
            self.assertEqual(self.req("POST", "/api/tap", {"code": "0004571234", "gap_ms": 10})[0], 200)
            self.assertEqual(json.loads(self.req("GET", "/api/cms/students")[1])["students"][0]["card_no"], "0004571234")

            # A leaver hands the card back: look-up first (nothing deleted), then deregister, then reuse.
            handover = lambda body: self.req("POST", "/api/cms/handover", body)
            self.assertEqual(handover({"card": "BSSE-990001"})[0], 400)  # a roll number is not a card
            self.assertIsNone(json.loads(handover({"card": "11112222"})[1])["reg_no"])
            st, body, _ = handover({"card": "0004571234"})
            self.assertEqual((st, json.loads(body)["reg_no"]), (200, "BSSE-990001"))
            self.assertIsNotNone(con.execute("SELECT 1 FROM cms_students").fetchone())
            self.assertEqual(handover({"card": "0004571234", "reg_no": "BSSE-990002"})[0], 409)
            self.assertEqual(handover({"card": "0004571234", "reg_no": "BSSE-990001"})[0], 200)
            self.assertIsNone(con.execute("SELECT 1 FROM cms_students").fetchone())
            self.assertEqual(con.execute("SELECT detail FROM activity WHERE action = 'card handed back'").fetchone()[0], "BSSE-990001")
            self.assertEqual(self.req("POST", "/api/tap", {"code": "0004571234", "gap_ms": 10})[0], 404)  # no cached summary either
            self.assertIsNone(json.loads(handover({"card": "0004571234"})[1])["reg_no"])
            self.assertEqual(self.req("POST", "/api/cms/students", {**enrol, "reg_no": "BSSE-990002", "card": "0004571234"})[0], 200)
            self.assertEqual(self.req("POST", "/api/tap", {"code": "0004571234", "gap_ms": 10})[0], 200)

            # Lost or stolen: blocked at once, taps logged, the student stays but nothing opens their summary.
            lost = lambda reg: self.req("POST", f"/api/cms/students/{reg}/lost", {})
            self.assertEqual(lost("BSSE-000000")[0], 404)
            self.assertEqual(lost("BSSE-990002")[0], 200)
            self.assertEqual(lost("BSSE-990002")[0], 404)  # no card left to lose
            self.assertEqual(self.req("POST", "/api/tap", {"code": "0004571234", "gap_ms": 10})[0], 410)
            self.assertEqual(self.req("POST", "/api/tap", {"code": "0004571234", "gap_ms": 10})[0], 410)
            self.assertEqual(con.execute("SELECT COUNT(*), MAX(detail) FROM activity WHERE action = 'lost card tapped'").fetchone()[:],
                             (1, "BSSE-990002"))  # repeat taps within 30 s: logged once
            self.assertEqual(self.req("POST", "/api/tap", {"code": "BSSE-990002"})[0], 404)  # nor the roll number
            st, body, _ = self.req("GET", "/api/cms/students")
            self.assertEqual(json.loads(body)["students"][0]["card"], 2)
            self.assertTrue(json.loads(body)["students"][0]["lost_at"])
            # Enrolling again (new password) keeps the block; nobody else may take the lost card.
            self.assertEqual(self.req("POST", "/api/cms/students", {**enrol, "reg_no": "BSSE-990002"})[0], 200)
            self.assertEqual(self.req("POST", "/api/tap", {"code": "BSSE-990002"})[0], 404)
            self.assertEqual(self.req("POST", "/api/cms/students", {**enrol, "reg_no": "BSSE-990005", "card": "0004571234"})[0], 409)
            # A new card works; the old one stays blocked, then turns up and is freed for anyone.
            self.assertEqual(self.req("PUT", "/api/cms/students/BSSE-990002", {"card": "55556666"})[0], 200)
            self.assertEqual(self.req("POST", "/api/tap", {"code": "55556666", "gap_ms": 10})[0], 200)
            cms.RECENT.clear()
            self.assertEqual(self.req("POST", "/api/tap", {"code": "0004571234", "gap_ms": 10})[0], 410)
            self.assertEqual(json.loads(handover({"card": "0004571234"})[1])["lost_by"], "BSSE-990002")
            self.assertEqual(handover({"card": "0004571234", "found": True})[0], 200)
            self.assertEqual(json.loads(handover({"card": "0004571234"})[1]), {"reg_no": None, "lost_by": None, "lost_at": None})
            # Their own lost card can be linked back to them.
            self.assertEqual(lost("BSSE-990002")[0], 200)
            self.assertEqual(self.req("PUT", "/api/cms/students/BSSE-990002", {"card": "55556666"})[0], 200)
            self.assertEqual(self.req("POST", "/api/tap", {"code": "55556666", "gap_ms": 10})[0], 200)
            self.assertIsNone(con.execute("SELECT 1 FROM cms_lost_cards").fetchone())
            self.assertEqual(lost("BSSE-990002")[0], 200)

            self.assertEqual(self.req("DELETE", "/api/cms/students/BSSE-990002")[0], 200)
            self.assertIsNone(con.execute("SELECT 1 FROM cms_students").fetchone())
            # A leaver's roll number is not kept, but their lost card stays blocked.
            self.assertEqual(con.execute("SELECT reg_no FROM cms_lost_cards").fetchall()[0][0], "")
            self.assertEqual(self.req("POST", "/api/tap", {"code": "55556666", "gap_ms": 10})[0], 410)
            self.assertEqual(con.execute("SELECT detail FROM activity WHERE action = 'lost card tapped' ORDER BY id DESC").fetchone()[0],
                             "(a former student's card)")
            self.assertIn("a former student", json.loads(self.req("POST", "/api/cms/students", {**enrol, "card": "55556666"})[1])["error"])
            con.execute("DELETE FROM cms_lost_cards")

            # Leavers: removed after the set days unused, but never everyone at once (a clock set ahead).
            con.execute("INSERT INTO cms_students(reg_no, card_hash, secret, enrolled_at) "
                        "VALUES ('BSSE-990002', 'h2', x'00', datetime('now', '-200 days'))")
            self.assertEqual(cms.forget_unused(con, 180), [])
            con.execute("INSERT INTO cms_students(reg_no, card_hash, secret) VALUES ('BSSE-990003', 'h3', x'00')")
            self.assertEqual(cms.forget_unused(con, 180), ["BSSE-990002"])
            con.execute("DELETE FROM cms_students")
            con.close()
        finally:
            cms.Session.login, cms.Session.logout, cms.fetch = real
            cms.RECENT.clear()
            self.req("PUT", "/api/settings", {"cms_enabled": "0"})

    def test_20_cms_session_reuse(self):
        real = (cms.Session.login, cms.Session.page, cms.Session.logout)
        log, expired = [], []  # the sessions themselves: an id() can be reused once a session is gone

        def page(sess, path):
            if any(sess is e for e in expired):
                raise cms.Expired("back to the login page")
            return "<h1>x</h1>"
        try:
            cms.SESSIONS.clear()
            cms.Session.login = lambda sess, reg_no, pw: log.append("login")
            cms.Session.page, cms.Session.logout = page, lambda sess: log.append("logout")
            cms.fetch("BSSE-1", "pw")
            cms.fetch("bsse-1", "pw")
            self.assertEqual(log, ["login"])  # the second tap reuses the session
            expired.append(cms.SESSIONS["BSSE-1"][1])
            cms.fetch("BSSE-1", "pw")
            self.assertEqual(log, ["login", "logout", "login"])  # the CMS ended it: one new login
            t, s = cms.SESSIONS["BSSE-1"]
            cms.SESSIONS["BSSE-1"] = (t - cms.SESSION_S - 1, s)
            cms.fetch("BSSE-2", "pw")
            self.assertNotIn("BSSE-1", cms.SESSIONS)  # older than SESSION_S: logged out
            self.assertEqual(log.count("logout"), 2)
            cms.forget("BSSE-2")
            self.assertEqual((cms.SESSIONS, log.count("logout")), ({}, 3))
            cms.Session.page = lambda sess, path: "<h1>x</h1>" if path == cms.PAGES["dashboard"] else (
                (_ for _ in ()).throw(cms.Expired("this page sends students to the login page")))
            self.assertEqual(list(cms.fetch("BSSE-4", "pw")), ["dashboard"])  # only that page is left out
            self.assertEqual(log.count("login"), 4)
            cms.forget("BSSE-4")
            cms.Session.page = lambda sess, path: (_ for _ in ()).throw(cms.Unreachable("down"))
            with self.assertRaises(cms.Unreachable):
                cms.fetch("BSSE-3", "pw")
            self.assertEqual((cms.SESSIONS, log.count("logout")), ({}, 5))  # CMS down: nothing kept open
        finally:
            cms.Session.login, cms.Session.page, cms.Session.logout = real
            cms.SESSIONS.clear()

    def test_21_card_extras(self):
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        pages = {"dashboard": "<h3>Sara Ahmed BSSE_21-990007 Faculty</h3><p>CGPA: 3.10</p>"}
        real = (cms.Session.login, cms.Session.logout, cms.fetch)
        tap = lambda code, **kw: self.req("POST", "/api/tap", {"code": code, **kw})
        con = db.connect()
        try:
            cms.Session.login, cms.Session.logout = (lambda sess, reg_no, pw: None), (lambda sess: None)
            cms.fetch = lambda reg_no, pw: pages
            con.execute("DELETE FROM cms_tap_counts")  # test 19's taps
            self.req("PUT", "/api/settings", {"cms_enabled": "1", "cms_reader_ms": "80"})
            self.assertEqual(self.req("PUT", "/api/settings", {"cms_reader_ms": "fast"})[0], 400)
            enrol = lambda reg, **kw: self.req("POST", "/api/cms/students", {"reg_no": reg, "password": "pw", "consent": True, **kw})
            self.assertEqual(enrol("BSSE_21-990007", card="99887766")[0], 200)
            self.assertEqual(enrol("BSSE-210008")[0], 200)
            self.assertEqual(enrol("BSCS-210009")[0], 200)

            # 1. A linked card's number typed by hand is refused, even right after a real tap (cached answer).
            st, body, _ = tap("99887766", gap_ms=12)
            self.assertEqual(st, 200)
            self.assertNotIn("can_remove", json.loads(body))
            self.assertEqual(tap("99887766", gap_ms=400)[0], 403)
            self.assertEqual(tap("99887766")[0], 403)  # no timing at all: typed
            self.assertEqual(con.execute("SELECT COUNT(*), MAX(detail) FROM activity WHERE action = 'card number typed'").fetchone()[:],
                             (1, "BSSE_21-990007 (400 ms)"))
            st, body, _ = tap("BSSE-210008", gap_ms=400)  # a roll number may still be typed
            self.assertEqual(st, 200)

            # 8. A programme notice is hidden from the screens and shown on that programme's taps only.
            self.assertEqual(self.req("POST", "/api/items", {"kind": "event", "title": "x", "event_date": "2030-01-01",
                                                             "programmes": ["BSSE"]})[0], 400)
            self.assertEqual(self.req("POST", "/api/items", {"kind": "notice", "title": "x", "programmes": ["BS SE"]})[0], 400)
            self.assertEqual(self.req("POST", "/api/items", {"kind": "notice", "title": "BSSE viva list", "body": "Room 4",
                                                             "programmes": ["bsse"]})[0], 200)
            feed = json.loads(self.req("GET", "/api/display")[1])["items"]
            self.assertNotIn("BSSE viva list", [i["title"] for i in feed])
            cms.RECENT.clear()
            self.assertEqual(json.loads(tap("BSSE-210008")[1])["notices"], [{"title": "BSSE viva list", "body": "Room 4"}])
            self.assertEqual(json.loads(tap("BSCS-210009")[1])["notices"], [])
            self.assertEqual(json.loads(tap("BSSE-210008")[1])["notices"], [{"title": "BSSE viva list", "body": "Room 4"}])  # cached: not doubled

            # 2. A tap never removes a student, even when an older board page asks it to: only staff can, at the desk.
            cms.RECENT.clear()
            st, body, _ = tap("99887766", gap_ms=10, remove=True)
            self.assertEqual((st, json.loads(body)["reg_no"]), (200, "BSSE_21-990007"))
            self.assertIsNotNone(con.execute("SELECT 1 FROM cms_students WHERE reg_no = 'BSSE_21-990007'").fetchone())
            self.assertEqual(self.req("PUT", "/api/cms/students/BSCS-210009", {"card": "11223344"})[0], 200)
            self.assertEqual(self.req("POST", "/api/cms/students/BSCS-210009/lost", {})[0], 200)
            self.assertEqual(tap("11223344", gap_ms=10)[0], 410)
            self.assertEqual(tap("NOPE-1234", gap_ms=10)[0], 404)

            # 5 and 4. Usage per day and outcome, with no names or cards; lost cards counted for the stock.
            got = json.loads(self.req("GET", "/api/cms/students")[1])
            outcomes = {u["outcome"]: u["n"] for u in got["usage"]}
            self.assertEqual((outcomes["typed"], outcomes.get("removed"), outcomes["lost card"], outcomes["not enrolled"]), (2, None, 1, 1))
            self.assertEqual(got["lost_cards"], 1)
            dump = json.dumps([list(r) for r in con.execute("SELECT * FROM cms_tap_counts")])
            self.assertNotIn("BSSE", dump)
            self.assertNotIn("9988", dump)

            # 6. The enrolment list: who agreed when, and who watched; never a password or card.
            st, body, headers = self.req("GET", "/api/cms/students.csv")
            text = body.decode("utf-8-sig")
            self.assertEqual(st, 200)
            self.assertIn("BSSE_21-990007,", text)
            self.assertIn(",admin,linked,yes,", text)
            self.assertNotIn("99887766", text)
            self.assertNotIn(cms.card_hash("99887766"), text)

            # 7. A batch: listed first, removed only with the same count; "_" is a plain character.
            batch = lambda **kw: self.req("POST", "/api/cms/remove-batch", kw)
            self.assertEqual(batch(prefix="BS")[0], 400)
            self.assertEqual(json.loads(batch(prefix="bsse_")[1])["reg_nos"], ["BSSE_21-990007"])  # not BSSE-210008
            self.assertEqual(json.loads(batch(prefix="BSSE")[1])["reg_nos"], ["BSSE-210008", "BSSE_21-990007"])
            self.assertEqual(batch(prefix="BSSE", count=1)[0], 409)
            self.assertEqual(json.loads(batch(prefix="BSSE", count=2)[1])["removed"], 2)
            self.assertEqual([r[0] for r in con.execute("SELECT reg_no FROM cms_students")], ["BSCS-210009"])

            # 9. The board's reader as the desk reader: the next card read there goes to the waiting staff
            # computer instead of a summary, also with taps off; typed numbers and late taps do not.
            self.req("PUT", "/api/settings", {"cms_enabled": "0"})
            self.assertEqual(tap("55556666", gap_ms=10)[0], 404)  # nobody waiting: taps off
            cid = json.loads(self.req("POST", "/api/cms/capture", {})[1])["id"]
            wait = lambda: json.loads(self.req("GET", "/api/cms/capture/" + cid)[1])["code"]
            self.assertEqual(wait(), "")
            self.assertEqual(tap("55556666", gap_ms=400)[0], 404)  # typed by hand: not taken
            self.assertEqual(json.loads(tap("55556666", gap_ms=10)[1]), {"captured": True})
            self.assertEqual(tap("55557777", gap_ms=10)[0], 404)  # only one card per request
            self.assertEqual((wait(), wait()), ("55556666", None))  # handed over once
            old = json.loads(self.req("POST", "/api/cms/capture", {})[1])["id"]
            cid = json.loads(self.req("POST", "/api/cms/capture", {})[1])["id"]
            self.assertIsNone(json.loads(self.req("GET", "/api/cms/capture/" + old)[1])["code"])  # replaced
            cms.CAPTURE["until"] = 0  # the minute ran out
            self.assertEqual(tap("55556666", gap_ms=10)[0], 404)
            self.assertIsNone(wait())
            self.assertEqual(self.req("GET", "/api/cms/capture/" + "0" * 16)[0], 200)
        finally:
            cms.Session.login, cms.Session.logout, cms.fetch = real
            cms.RECENT.clear()
            con.execute("DELETE FROM cms_students")
            con.execute("DELETE FROM cms_lost_cards")
            con.execute("DELETE FROM items WHERE title = 'BSSE viva list'")
            con.close()
            self.req("PUT", "/api/settings", {"cms_enabled": "0"})

    @unittest.skipUnless(push.available(), "python3-cryptography not installed")
    def test_22_phone_notifications(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        # 1. Encryption matches RFC 8291, Appendix A, byte for byte.
        as_key = ec.derive_private_key(int.from_bytes(push.b64d("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
        out = push.encrypt(b"When I grow up, I want to be a watermelon",
                           "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                           "BTBZMqHH6r4Tts7J_aSIgg", server_key=as_key, salt=push.b64d("DGv6ra1nlYgDCS1FRnbzlw"))
        self.assertEqual(out, push.b64d("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8")
                         + push.b64d("8pfeW0KbunFT06SuDKoJH9Ql87S1QUrdirN6GcG7sFz1y1sqLgVi1VhjVkHsUoEsbI_0LpXMuGvnzQ"))

        def decrypt(body, ua_key, auth):  # what the phone does (RFC 8291 section 3)
            salt, idlen = body[:16], body[20]
            as_pub, ct = body[21:21 + idlen], body[21 + idlen:]
            ua_pub = push._raw_public(ua_key)
            secret = ua_key.exchange(ec.ECDH(), push._point(as_pub))
            ikm = push._hkdf(auth, secret, b"WebPush: info\0" + ua_pub + as_pub, 32)
            plain = AESGCM(push._hkdf(salt, ikm, b"Content-Encoding: aes128gcm\0", 16)).decrypt(
                push._hkdf(salt, ikm, b"Content-Encoding: nonce\0", 12), ct, None)
            self.assertEqual(plain[-1:], b"\x02")
            return json.loads(plain[:-1])

        # 2. Only real push services; never an address that could reach into the campus network.
        for url, ok in [("https://fcm.googleapis.com/fcm/send/abc", True), ("https://web.push.apple.com/x", True),
                        ("https://updates.push.services.mozilla.com/wpush/v2/x", True), ("https://wns2-par02p.notify.windows.com/w/?token=x", True),
                        ("http://fcm.googleapis.com/x", False), ("https://fcm.googleapis.com:8443/x", False),
                        ("https://fcm.googleapis.com.evil.example/x", False), ("https://u:p@fcm.googleapis.com/x", False),
                        ("https://192.168.1.1/x", False), ("https://localhost/x", False), ("https://[::1/x", False)]:
            self.assertEqual(push.endpoint_ok(url), ok, url)

        # 3. The public listener answers /push/ and nothing else: no board, no panel, no loopback-only routes.
        pushd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.PushHandler)
        threading.Thread(target=pushd.serve_forever, daemon=True).start()
        pbase = f"http://127.0.0.1:{pushd.server_address[1]}"
        anon = urllib.request.build_opener()

        def preq(method, path, body=None):
            r = urllib.request.Request(pbase + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                       headers={"Content-Type": "application/json"} if body is not None else {})
            try:
                with anon.open(r) as resp:
                    return resp.status, resp.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()

        for method, path in [("GET", "/display"), ("GET", "/admin"), ("GET", "/api/display"), ("POST", "/api/tap"),
                             ("GET", "/api/settings"), ("GET", "/media/x.png"), ("GET", "/push/../api/display"),
                             ("GET", "/push/index.html.bak"), ("POST", "/push/api/recent")]:
            self.assertEqual(preq(method, path, {} if method == "POST" else None)[0], 404, path)
        st, body = preq("GET", "/push/")
        self.assertEqual(st, 200)
        self.assertIn(b"Turn on notifications", body)
        self.assertEqual(preq("GET", "/push/sw.js")[0], 200)
        self.assertEqual(json.loads(preq("GET", "/push/manifest.json")[1])["scope"], "/push/")
        key = json.loads(preq("GET", "/push/api/info")[1])["key"]
        self.assertEqual(key, json.loads(preq("GET", "/push/api/info")[1])["key"])  # one key, kept
        self.assertEqual(len(push.b64d(key)), 65)

        # 4. Sign-up: junk refused, a real-looking subscription stored once.
        phones = [ec.generate_private_key(ec.SECP256R1()) for _ in range(2)]
        auths = [os.urandom(16) for _ in phones]

        def sub(n, endpoint):
            return {"endpoint": endpoint, "keys": {"p256dh": push.b64e(push._raw_public(phones[n])), "auth": push.b64e(auths[n])}}
        self.assertEqual(preq("POST", "/push/api/subscribe", sub(0, "https://evil.example/x"))[0], 400)
        self.assertEqual(preq("POST", "/push/api/subscribe", {"endpoint": "https://fcm.googleapis.com/x",
                                                               "keys": {"p256dh": "AAAA", "auth": "AAAA"}})[0], 400)
        self.assertEqual(preq("POST", "/push/api/subscribe", ["x"])[0], 400)

        # A fake push service: phone 0 takes messages, phone 1 has unsubscribed (410), "refuse" is refused (403).
        got, down = [], []

        class Fake(BaseHTTPRequestHandler):
            def do_POST(self):
                got.append((self.path, dict(self.headers), self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(500 if down else {"/phone0": 201, "/refuse": 403}.get(self.path, 410))
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass
        fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=fake.serve_forever, daemon=True).start()
        fbase = f"http://127.0.0.1:{fake.server_address[1]}"
        real_ok, real_port = push.endpoint_ok, config.PUSH_PORT
        push.endpoint_ok = lambda url: url.startswith(fbase)
        config.PUSH_PORT = 1
        con = db.connect()
        try:
            for n in (0, 1):
                self.assertEqual(preq("POST", "/push/api/subscribe", sub(n, f"{fbase}/phone{n}"))[0], 200)
            self.assertEqual(preq("POST", "/push/api/subscribe", sub(0, f"{fbase}/phone0"))[0], 200)
            self.assertEqual(push.subscriber_count(con), 2)

            # 5. Staff send a live notice; the phone decrypts it; the unsubscribed phone is forgotten.
            st, body, _ = self.req("POST", "/api/items", {"kind": "notice", "title": "Campus closed", "priority": "urgent",
                                                          "body": "**Tomorrow** no classes."})
            item_id = json.loads(body)["id"]
            st, body, _ = self.req("POST", "/api/items", {"kind": "notice", "title": "Later", "starts_at": "2099-01-01"})
            self.assertEqual(self.req("POST", f"/api/items/{json.loads(body)['id']}/push")[0], 400)  # not showing yet
            def send():
                st, body, _ = self.req("POST", f"/api/items/{item_id}/push")
                self.assertEqual(st, 200, body)
                for _ in range(100):
                    if not push.STATUS["running"]:
                        break
                    time.sleep(0.05)
                return push.STATUS["sent"], push.STATUS["gone"], push.STATUS["failed"]
            self.assertEqual(send(), (1, 1, 0))
            path, headers, data = next(g for g in got if g[0] == "/phone0")
            self.assertEqual(headers["Content-Encoding"], "aes128gcm")
            self.assertEqual(headers["Urgency"], "high")
            msg = decrypt(data, phones[0], auths[0])
            self.assertEqual((msg["title"], msg["body"]), ("Campus closed", "Tomorrow no classes."))

            # The VAPID token is signed by the board's key, for this push service, and not for long.
            t, k = re.fullmatch(r"vapid t=([^,]+), k=(.+)", headers["Authorization"]).groups()
            self.assertEqual(k, key)
            head, claims, sig = t.split(".")
            claims = json.loads(push.b64d(claims))
            self.assertEqual(claims["aud"], fbase)
            self.assertLess(claims["exp"] - time.time(), 24 * 3600 + 1)
            sig = push.b64d(sig)
            push._point(push.b64d(k)).verify(encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")),
                                             f"{head}.{t.split('.')[1]}".encode(), ec.ECDSA(hashes.SHA256()))

            self.assertEqual([r[0] for r in con.execute("SELECT endpoint FROM push_subs")], [f"{fbase}/phone0"])
            self.assertEqual(con.execute("SELECT pushed_n FROM items WHERE id = ?", (item_id,)).fetchone()[0], 1)
            st, body = preq("GET", "/push/api/recent")
            self.assertEqual([i["title"] for i in json.loads(body)["items"]], ["Campus closed"])  # only what was sent
            # Limited to some programmes after it was sent: it leaves this public page too
            con.execute("UPDATE items SET programmes = '[\"BSSE\"]' WHERE id = ?", (item_id,))
            self.assertEqual(json.loads(preq("GET", "/push/api/recent")[1])["items"], [])
            con.execute("UPDATE items SET programmes = '[]' WHERE id = ?", (item_id,))
            self.assertIn("sent to phones", con.execute("SELECT action FROM activity ORDER BY id DESC LIMIT 1").fetchone()[0])
            self.assertTrue(json.loads(self.req("GET", "/api/settings")[1])["push"]["on"])

            # An outage (push service or the board's internet down) never drops anyone, however often staff retry;
            # a phone refused while others get through is dropped after 5 sends.
            self.assertEqual(preq("POST", "/push/api/subscribe", sub(1, f"{fbase}/refuse"))[0], 200)
            down.append(1)
            for _ in range(6):
                self.assertEqual(send(), (0, 0, 2))
            self.assertEqual(push.subscriber_count(con), 2)
            down.clear()
            for _ in range(5):
                self.assertEqual(send(), (1, 0, 1))
            self.assertEqual([r[0] for r in con.execute("SELECT endpoint FROM push_subs")], [f"{fbase}/phone0"])

            # 6. Long Urdu text is cut by bytes to fit the push services' limit.
            long = push.payload({"id": 1, "kind": "notice", "title": "اطلاع", "body": "طلبہ کے لیے اہم اطلاع " * 400}, {})
            self.assertLessEqual(len(long), push.MAX_PAYLOAD)
            self.assertTrue(json.loads(long)["body"].endswith("…"))

            # 7. Turning it off on a phone removes it.
            self.assertEqual(preq("POST", "/push/api/unsubscribe", {"endpoint": f"{fbase}/phone0"})[0], 200)
            self.assertEqual(push.subscriber_count(con), 0)
        finally:
            push.endpoint_ok, config.PUSH_PORT = real_ok, real_port
            con.execute("DELETE FROM push_subs")
            con.execute("DELETE FROM items WHERE title IN ('Campus closed', 'Later')")
            con.close()
            fake.shutdown()
            fake.server_close()
            fake.server_close()
            pushd.shutdown()
            pushd.server_close()

    def test_23_slides_of_the_day(self):
        import datetime
        import daily
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})  # when run on its own
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        calls = []

        def fake_get(url, body=None):  # LeetCode only: hadith and verses are never downloaded
            calls.append(url)
            if fail_code:
                raise OSError("blocked")
            return {"data": {"activeDailyCodingChallengeQuestion": {"date": utc, "link": "/problems/two-sum/",
                    "question": {"title": "Two Sum", "difficulty": "Easy", "topicTags": [{"name": "Array"}]}}}}

        texts = daily.read_json(daily.TEXTS)
        self.assertGreater(len(texts["hadith"]), 40)
        self.assertGreater(len(texts["quran"]), 100)
        for h in texts["hadith"]:  # the saying itself, not the chain of narrators ("ہم سے ... نے بیان کیا")
            self.assertTrue(h["ref"].startswith(("Sahih al-Bukhari ", "Sahih Muslim ")), h["ref"])
            self.assertNotIn("بیان کیا", h["ur"][:60], h["ref"])
        self.assertEqual(len({t["ref"] for t in texts["hadith"] + texts["quran"]}),
                         len(texts["hadith"]) + len(texts["quran"]))
        self.assertIn("Al-Asr 103:1-3", [v["ref"] for v in texts["quran"]])  # a range is one slide

        utc = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        real_get, daily.get = daily.get, fake_get
        try:
            # Today's file from before the list changed: picked again from the list
            daily.write_json(daily.TODAY, {"date": datetime.date.today().isoformat(),
                                           "hadith": {"ref": "Sahih Muslim 3932", "en": "x", "ur": "y"}})
            fail_code = True
            self.assertFalse(daily.refresh())  # coding fails: hadith and verse still come, the error is reported
            self.assertIn("coding challenge", daily.STATUS["error"])
            d = daily.read_json(daily.TODAY)
            self.assertIn(d["hadith"], texts["hadith"])
            self.assertIn(d["quran"], texts["quran"])
            fail_code = False
            n = len(calls)
            self.assertTrue(daily.refresh())
            d = json.loads(self.req("GET", "/api/display")[1])["daily"]
            self.assertEqual(sorted(d), ["code", "hadith", "quran"])
            self.assertEqual(d["code"]["link"], "https://leetcode.com/problems/two-sum/")
            self.assertTrue(daily.refresh())
            self.assertEqual(len(calls), n + 1)  # done for today: no more requests
            # Each can be switched off
            self.assertEqual(self.req("PUT", "/api/settings", {"daily_code": "yes"})[0], 400)
            self.assertEqual(self.req("PUT", "/api/settings", {"daily_code": "0", "daily_hadith": "0"})[0], 200)
            self.assertEqual(list(json.loads(self.req("GET", "/api/display")[1])["daily"]), ["quran"])
            # A new day: new picks, only the coding question is fetched
            daily.refresh(today=datetime.date.today() + datetime.timedelta(days=1))
            self.assertEqual(len(calls), n + 2)
            self.assertNotEqual(daily.read_json(daily.TODAY)["hadith"], d.get("hadith"))
        finally:
            daily.get = real_get
            self.req("PUT", "/api/settings", {"daily_code": "1", "daily_hadith": "1"})

    def test_24_emergency_event(self):
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})  # when run on its own
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        code, body, _ = self.req("POST", "/api/items", {"kind": "notice", "title": "Exam moved to Hall B", "pinned": True})
        self.assertEqual(code, 200)
        nid = json.loads(body)["id"]
        tid = json.loads(self.req("POST", "/api/items", {"kind": "ticker", "title": "t", "pinned": True})[1])["id"]
        items = {i["id"]: i for i in json.loads(self.req("GET", "/api/display")[1])["items"]}
        self.assertEqual((items[nid]["pinned"], items[nid]["priority"]), (1, "urgent"))  # pinned is always red
        self.assertEqual(items[tid]["pinned"], 0)  # only main-area items can be pinned
        for i in (nid, tid):
            self.req("DELETE", f"/api/items/{i}")

    def test_25_pause_and_make_emergency(self):
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})  # when run on its own
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        nid = json.loads(self.req("POST", "/api/items", {"kind": "notice", "title": "Sports week"})[1])["id"]
        tid = json.loads(self.req("POST", "/api/items", {"kind": "ticker", "title": "t"})[1])["id"]
        shown = lambda: {i["id"]: i for i in json.loads(self.req("GET", "/api/display")[1])["items"]}

        self.assertEqual(self.req("POST", f"/api/items/{nid}/pause", {"on": True})[0], 200)
        self.assertNotIn(nid, shown())
        # Editing a paused item keeps it paused
        self.assertEqual(self.req("PUT", f"/api/items/{nid}", {"kind": "notice", "title": "Sports week!"})[0], 200)
        self.assertNotIn(nid, shown())
        self.req("POST", f"/api/items/{nid}/pause", {"on": False})
        self.assertIn(nid, shown())

        self.assertEqual(self.req("POST", f"/api/items/{nid}/emergency", {"on": True})[0], 200)
        i = shown()[nid]
        self.assertEqual((i["pinned"], i["priority"], i["ends_at"]), (1, "normal", time.strftime("%Y-%m-%dT23:59")))
        self.req("POST", f"/api/items/{nid}/emergency", {"on": False})
        self.assertEqual(shown()[nid]["pinned"], 0)
        self.assertEqual(self.req("POST", f"/api/items/{tid}/emergency", {"on": True})[0], 400)  # tickers never
        for i in (nid, tid):
            self.req("DELETE", f"/api/items/{i}")

    def test_28_screens_wake_on_changes(self):
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})  # when run on its own
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        time.sleep(0.2)  # the login's own wake-up runs just after its reply
        v = json.loads(self.req("GET", "/api/changes")[1])["v"]  # no version yet: answers at once
        got = {}
        waiter = threading.Thread(target=lambda: got.update(json.loads(self.req("GET", "/api/changes?since=" + v)[1])))
        waiter.start()
        time.sleep(0.3)
        self.assertTrue(waiter.is_alive())  # nothing saved: it waits
        nid = json.loads(self.req("POST", "/api/items", {"kind": "notice", "title": "Wake"})[1])["id"]
        waiter.join(5)
        self.assertFalse(waiter.is_alive())
        self.assertNotEqual(got["v"], v)
        v = got["v"]
        self.assertEqual(self.req("PUT", "/api/items/999999", {"kind": "notice", "title": "x"})[0], 404)
        self.assertEqual(server.changes_since(v, timeout=0.1), v)  # a failed write wakes nobody
        self.req("DELETE", f"/api/items/{nid}")
        self.assertNotEqual(server.changes_since(v, timeout=2), v)

    def test_29_counselling_hours(self):
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})  # when run on its own
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        add = lambda slots, kind="counsel": self.req("POST", "/api/items", {"kind": kind, "title": "Dr. Khan", "slots": slots})[0]
        for bad in ([], [{"d": 7, "from": "10:00", "to": "11:00"}], [{"d": True, "from": "10:00", "to": "11:00"}],
                    [{"d": 1, "from": "10:00"}], [{"d": 1, "from": "11:00", "to": "10:00"}], [{"d": 1, "from": "9:00", "to": "10:00"}]):
            self.assertEqual(add(bad), 400, bad)
        self.assertEqual(add([{"d": 1, "from": "10:00", "to": "11:00"}], "notice"), 400)  # slots belong to counselling only
        code, body = self.req("POST", "/api/items", {"kind": "counsel", "title": "Dr. Khan", "location": "Room 12",
                                                     "slots": [{"d": 0, "from": "09:00", "to": "10:00"}, {"d": 4, "from": "14:00", "to": "15:30"}]})[:2]
        self.assertEqual(code, 200)
        cid = json.loads(body)["id"]
        shown = {i["id"]: i for i in json.loads(self.req("GET", "/api/display")[1])["items"]}
        self.assertEqual(shown[cid]["slots"], [{"d": 4, "from": "14:00", "to": "15:30"}, {"d": 0, "from": "09:00", "to": "10:00"}])  # Monday first
        self.req("DELETE", f"/api/items/{cid}")

    def test_30_hadith_quran_controls(self):
        import daily
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})  # when run on its own
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        daily.refresh(code=False)
        today = lambda: json.loads(self.req("GET", "/api/display")[1])["daily"]
        d = json.loads(self.req("GET", "/api/daily")[1])
        self.assertGreater(len(d["texts"]["hadith"]), 40)
        h0 = today()["hadith"]["ref"]
        # Show a different one today: the next in the list, and it stays
        self.assertEqual(self.req("POST", "/api/daily/next", {"kind": "hadith"})[0], 200)
        h1 = today()["hadith"]["ref"]
        self.assertNotEqual(h1, h0)
        self.assertEqual(self.req("POST", "/api/daily/next", {"kind": "code"})[0], 400)
        # Leave today's text out: another one shows at once
        self.assertEqual(self.req("PUT", "/api/settings", {"daily_skip": h1})[0], 200)
        self.assertNotIn(today()["hadith"]["ref"], (h1,))
        self.assertEqual(json.loads(self.req("GET", "/api/daily")[1])["skip"], [h1])
        # an unknown ref (renamed or removed in daily-texts.json) is dropped, never blocks a save
        self.assertEqual(self.req("PUT", "/api/settings", {"daily_skip": h1 + "\nSahih Muslim 999999"})[0], 200)
        self.assertEqual(json.loads(self.req("GET", "/api/daily")[1])["skip"], [h1])
        # a left-out text is hidden from the screens even when no re-pick ran (the Pi's clock was wrong)
        cur = daily.read_json(daily.TODAY)
        daily.write_json(daily.TODAY, {**cur, "hadith": next(t for t in daily.read_json(daily.TEXTS)["hadith"] if t["ref"] == h1)})
        self.assertNotIn("hadith", today())
        daily.write_json(daily.TODAY, cur)
        # Seconds on screen, and pause
        self.assertEqual(self.req("PUT", "/api/settings", {"daily_quran_s": "4"})[0], 400)
        self.assertEqual(self.req("PUT", "/api/settings", {"daily_quran_s": "30", "daily_quran": "0"})[0], 200)
        shown = json.loads(self.req("GET", "/api/display")[1])
        self.assertEqual(shown["settings"]["daily_quran_s"], "30")
        self.assertNotIn("quran", shown["daily"])
        self.assertNotIn("daily_skip", shown["settings"])  # panel-only
        self.req("PUT", "/api/settings", {"daily_skip": "", "daily_quran_s": "", "daily_quran": "1"})

    def test_26_date_sheet_parser(self):
        # Word boxes laid out like the department's PDF (pdftotext -bbox-layout): 5 points a letter, 2.8 between
        # words of a cell; "^" joins a superscript to its number (1^st -> "1", "st" touching).
        def phrase(cx, y, text):
            toks = text.split(" ")
            w = sum(len(t.replace("^", "")) * 5 for t in toks) + 2.8 * (len(toks) - 1)
            x, out = cx - w / 2, []
            for t in toks:
                for n, part in enumerate(t.split("^")):
                    out.append((x, y + (-1 if n else 0), x + len(part) * 5, y + 11, part))
                    x += len(part) * 5 - 0.1
                x += 2.9
            return out
        cols = [300, 410, 520]
        page = phrase(380, 40, "Date sheet Mid Term Examinations Fall 2026") + phrase(600, 30, "Dated: 27/10/2025")
        page += phrase(80, 100, "Date") + phrase(180, 100, "Time")
        page += phrase(300, 100, "BSCS 1^st Section A") + phrase(410, 100, "BSCS 1^st Section B") + phrase(520, 100, "BSAI 1^st Exam Hall")
        page += phrase(300, 113, "Room 1") + phrase(410, 113, "Room 3")
        page += phrase(80, 130, "02-11-26") + sum((phrase(c, 130, "ICT") for c in cols), [])
        page += phrase(80, 143, "03-11-26") + phrase(300, 143, "Software") + phrase(410, 143, "Software") + phrase(520, 143, "Physics")
        page += phrase(300, 156, "Engineering") + phrase(410, 156, "Engineering")  # one cell on two lines
        page += phrase(180, 137, "8:30 – 10:00")  # merged over 02 and 03
        page += phrase(80, 169, "04-11-26") + phrase(355, 169, "Basic Math-I")  # one cell over two classes; BSAI grey
        page += phrase(80, 182, "05-11-26") + phrase(520, 182, "Deep Learning") + phrase(180, 176, "12:30 – 2:00")
        page += phrase(600, 300, "Internal Controller of Examination")
        r = examsheet.parse_pages([page])
        self.assertEqual(r["title"], "Mid Term Examinations Fall 2026")
        got = {(p["date"], p["class"]): p for p in r["papers"]}
        self.assertEqual(len(r["papers"]), 3 + 3 + 2 + 1)
        a, b, ai = "BSCS 1st Section A", "BSCS 1st Section B", "BSAI 1st"
        self.assertEqual((got["2026-11-02", a]["room"], got["2026-11-02", ai]["room"]), ("Room 1", "Exam Hall"))
        self.assertEqual(got["2026-11-03", b]["paper"], "Software Engineering")
        self.assertEqual([got["2026-11-04", c]["paper"] for c in (a, b)], ["Basic Math-I"] * 2)
        self.assertNotIn(("2026-11-04", ai), got)  # a grey cell: no paper
        self.assertEqual((got["2026-11-02", a]["start"], got["2026-11-02", a]["end"]), ("08:30", "10:00"))
        self.assertEqual((got["2026-11-05", ai]["start"], got["2026-11-05", ai]["end"]), ("12:30", "14:00"))  # no AM/PM: afternoon
        self.assertTrue(got["2026-11-03", a]["flag"] and got["2026-11-04", a]["flag"])  # next to a time change: check
        self.assertFalse(got["2026-11-02", a]["flag"])
        self.assertEqual(examsheet.parse_time("8:30 AM - 1:00 PM"), ("08:30", "13:00"))
        with self.assertRaises(ValueError):
            examsheet.validate([{"date": "2026-11-02", "start": "10:00", "end": "09:00", "class": "x", "paper": "y"}])

    def test_27_date_sheets(self):
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})  # when run on its own
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        today = time.strftime("%Y-%m-%d")
        later = time.strftime("%Y-%m-%d", time.localtime(time.time() + 9 * 86400))
        papers = [{"date": today, "start": "08:30", "end": "10:00", "class": "BSCS 1st Section A", "room": "Room 1", "paper": "ICT"},
                  {"date": later, "start": "08:30", "end": "10:00", "class": "BSCS 1st Section A", "room": "Room 1", "paper": "Physics"}]
        self.assertEqual(self.req("POST", "/api/datesheets", {"title": "", "papers": papers})[0], 400)
        code, body, _ = self.req("POST", "/api/datesheets", {"title": "Mid Term Examinations", "papers": papers})
        self.assertEqual(code, 200)
        sid = json.loads(body)["id"]
        shown = lambda: json.loads(self.req("GET", "/api/display")[1])
        self.assertEqual(shown()["exams"], [])  # a draft is not on the screens
        self.assertEqual(self.req("PUT", f"/api/datesheets/{sid}", {"title": "Mid Term Examinations", "papers": papers, "publish": True})[0], 200)
        d = shown()
        self.assertEqual([(p["paper"], p["room"]) for p in d["exams"]], [("ICT", "Room 1")])  # only around today
        cal = [i for i in d["items"] if i["id"] == -sid]
        self.assertEqual((cal[0]["category"], cal[0]["event_date"], cal[0]["end_date"]), ("exam", today, later))
        self.assertEqual(self.req("POST", "/api/datesheets/parse", raw=b"not a pdf")[0], 415)
        anon = urllib.request.build_opener()  # no session cookie
        self.assertEqual(self.req("POST", "/api/datesheets/parse", raw=b"%PDF-1.4", opener=anon)[0], 401)
        self.assertEqual(self.req("GET", "/api/datesheets", opener=anon)[0], 401)
        # A draft keeps the rows the reader was unsure of
        flagged = [dict(papers[0], flag="Check the time")]
        did = json.loads(self.req("POST", "/api/datesheets", {"title": "Draft", "papers": flagged})[1])["id"]
        sheets = json.loads(self.req("GET", "/api/datesheets")[1])["sheets"]
        self.assertEqual(next(s for s in sheets if s["id"] == did)["papers"][0]["flag"], "Check the time")
        self.req("DELETE", f"/api/datesheets/{did}")
        self.assertEqual(self.req("DELETE", f"/api/datesheets/{sid}")[0], 200)
        self.assertEqual(shown()["exams"], [])
        self.assertFalse([i for i in shown()["items"] if i["id"] == -sid])


    def test_31_notice_cards(self):
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})  # when run on its own
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        card = {"kind": "notice", "title": "ISPR Winter Internship", "event_date": "2099-12-14",
                "facts": {"type": "internship", "who": "All departments", "points": ["Not for past interns", "", "Own transport"],
                          "action": "Tell your department"}}
        for bad in ({"type": "party"}, {"points": ["a", "b", "c", "d"]}, {"colour": "red"}, ["x"]):
            self.assertEqual(self.req("POST", "/api/items", {**card, "facts": bad})[0], 400, bad)
        self.assertEqual(self.req("POST", "/api/items", {**card, "kind": "event"})[0], 400)  # key facts: notices and posters only
        code, body = self.req("POST", "/api/items", card)[:2]
        self.assertEqual(code, 200)
        cid = json.loads(body)["id"]
        shown = {i["id"]: i for i in json.loads(self.req("GET", "/api/display")[1])["items"]}[cid]
        self.assertEqual(shown["facts"]["points"], ["Not for past interns", "Own transport"])  # empty points dropped
        self.assertEqual(shown["ends_at"], "2099-12-14T23:59")  # the last date ends it
        self.assertIn("\u2022 Own transport", push.item_text(shown))  # phones and card taps get the facts too
        # The same picture again (here 8 of 256 bits differ): warned, but not about the item's own picture
        fp = "d:" + "f0" * 32 + "ff" * 32
        up = lambda q: json.loads(self.req("POST", "/api/upload?name=p.png&" + q, raw=PNG)[1])
        files = up("fp=" + fp)["files"]
        code, body = self.req("POST", "/api/items", {"kind": "media", "media": files, "fp": fp})[:2]
        self.assertEqual(code, 200)
        pid = json.loads(body)["id"]
        near = "d:0f" + "f0" * 31 + "ff" * 32
        self.assertEqual([d["id"] for d in up("fp=" + near)["duplicates"]], [pid])
        self.assertEqual(up(f"fp={near}&item={pid}")["duplicates"], [])  # re-uploading its own poster
        self.assertEqual(up("fp=d:" + "0f" * 32 + "ff" * 32)["duplicates"], [])  # a different picture
        self.assertEqual(self.req("POST", "/api/items", {"kind": "media", "media": files, "fp": "d:1234"})[0], 400)
        for i in (cid, pid):
            self.req("DELETE", f"/api/items/{i}")

    def test_32_student_features(self):
        """Class changes, help contacts, blood requests, achievements; the Islamic date and weather settings; weather.py."""
        import weather
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})  # when run on its own
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        add = lambda d: self.req("POST", "/api/items", d)[:2]
        day = time.strftime("%Y-%m-%d")
        bad = [
            {"kind": "classchange", "title": "BS CS 3", "event_date": day},  # no type
            {"kind": "classchange", "category": "lost", "title": "BS CS 3", "event_date": day},  # another kind's category
            {"kind": "classchange", "category": "room", "title": "BS CS 3"},  # no day
            {"kind": "helpline", "category": "committee", "title": "Dr. X"},  # no number
            {"kind": "helpline", "category": "helpline", "title": "Rescue", "body": "1122", "media": []} | {"category": "found"},
            {"kind": "blood", "category": "C+", "location": "LRH", "body": "0300"},
            {"kind": "blood", "category": "B-", "location": "LRH"},  # no contact
            {"kind": "achievement", "title": "Ayesha"},  # nothing achieved
            {"kind": "calendar", "title": "x", "event_date": "2030-01-01", "category": "B-"},  # blood groups stay blood's
        ]
        for d in bad:
            self.assertEqual(add(d)[0], 400, d)
        ids = []
        for d in ({"kind": "classchange", "category": "room", "title": "BS CS 3 · DS", "location": "CS", "body": "Room 14", "event_date": day},
                  {"kind": "helpline", "category": "helpline", "title": "Rescue", "body": "1122"},
                  {"kind": "blood", "category": "AB-", "location": "LRH", "body": "0300-0000000"},
                  {"kind": "achievement", "title": "Ayesha", "body": "First position"}):
            code, body = add(d)
            self.assertEqual(code, 200, (d, body))
            ids.append(json.loads(body)["id"])
        items = {i["id"]: i for i in json.loads(self.req("GET", "/api/items")[1])["items"]}
        self.assertEqual(items[ids[0]]["ends_at"], day + "T23:59")  # a class change leaves after its day
        shown = json.loads(self.req("GET", "/api/display")[1])
        self.assertTrue(set(ids) <= {i["id"] for i in shown["items"]})
        for i in ids:
            self.req("DELETE", f"/api/items/{i}")
        # Settings
        for d in ({"hijri_offset": "3"}, {"hijri": "yes"}, {"weather": "2"}):
            self.assertEqual(self.req("PUT", "/api/settings", d)[0], 400, d)
        self.assertEqual(self.req("PUT", "/api/settings", {"hijri_offset": "-1", "weather": "1"})[0], 200)
        self.req("PUT", "/api/settings", {"hijri_offset": "0"})
        # weather.py: parsing, odd air answers, and nothing older than 3 hours on the screens
        fc = {"current": {"temperature_2m": 9.6, "weather_code": 45}, "daily": {"temperature_2m_max": [17.4], "temperature_2m_min": [8.0]}}
        self.assertEqual(weather.parse(fc, {"current": {"us_aqi": 151}}), {"temp": 10, "code": 45, "max": 17, "min": 8, "aqi": 151})
        for air in ({}, {"current": {"us_aqi": None}}, {"current": {"us_aqi": -5}}, {"current": {"us_aqi": "x"}}):
            self.assertIsNone(weather.parse(fc, air)["aqi"], air)
        import daily
        daily.write_json(weather.FILE, {**weather.parse(fc, {}), "at": int(time.time())})
        self.assertEqual(json.loads(self.req("GET", "/api/display")[1])["weather"]["code"], 45)
        daily.write_json(weather.FILE, {**weather.parse(fc, {}), "at": int(time.time()) - 4 * 3600})
        self.assertIsNone(json.loads(self.req("GET", "/api/display")[1])["weather"])
        self.req("PUT", "/api/settings", {"weather": "0"})
        daily.write_json(weather.FILE, {**weather.parse(fc, {}), "at": int(time.time())})
        self.assertIsNone(json.loads(self.req("GET", "/api/display")[1])["weather"])  # switched off
        weather.FILE.unlink()
        self.req("PUT", "/api/settings", {"weather": "1"})

    def test_33_programmes(self):
        """The five programmes: roll number matching, credit hours, batch removal, the Students list; attendance
        fines and this term's credit hours on the tap screen; probation strictly below the CGPA set."""
        # 1. Programme from the roll number: dashes ignored, longest match; the panel has the same list.
        for reg, prog, year in (("BSSE-210123", "BSSE", "21"), ("bsai-24-001", "BSAI", "24"), ("MS-CS-230001", "MSCS", "23"),
                                ("MSCS-230001", "MSCS", "23"), ("PhD-CS-210001", "PHD", "21"), ("MPHIL-210001", "MPHIL", "21")):
            self.assertEqual((cms.programme(reg), cms.batch(reg)), (prog, year), reg)
        js = (config.STATIC_DIR / "admin" / "admin.js").read_text(encoding="utf-8")
        self.assertTrue("const PROGRAMMES = " + json.dumps([[k, v] for k, v in cms.PROGRAMMES.items()]) + ";" in js)
        self.assertIsNone(cms.credits_total("BSCS=133, MSCS=30", "MPHIL-210001"))
        self.assertEqual(cms.credits_total("BSCS=133, MSCS=30", "MS-CS-230001"), 30)

        # 2. Tap screen: a fine is yes/no, only for a number above 0; the running term's credit hours are summed.
        tr = lambda *cells: "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"
        course = lambda name, fines: (f'<h3 class="uk-accordion-title"><span>{name}</span><span>Attendance: 50.0%</span></h3><table>'
                                      + tr("Sr. no", "Date", "Status", "Fine")
                                      + "".join(tr(str(n), f"2026-02-0{n}", "Absent", f) for n, f in enumerate(fines, 1)) + "</table>")
        att = cms.attendance(course("Networks", ["0", "200.00"]) + course("Graphics", ["-", "Rs. 200", "0.00"]))
        self.assertEqual([a.get("fine") for a in att], [True, None])  # "Rs. 200" is not read as a fine: never guessed
        self.assertNotIn("200", json.dumps(att))
        results = ("<table>" + tr("Term", "Grade Points", "Cumulative GP", "Attempted CH", "Earned CH", "Cumulative CH", "SGPA", "CGPA")
                   + tr("Fall 2025", "50", "50", "18", "18", "18", "2.00", "2.00")
                   + tr("Course", "Credit Hours", "Grade Pts", "Final Grade", "Obtained Marks", "GPA") + tr("Calculus", "3.0", "6", "C", "60", "2")
                   + tr("Spring 2026", "", "", "", "", "", "", "")
                   + tr("Course", "Final Grade", "Credit Hours", "Grade Pts", "Obtained Marks", "GPA")
                   + tr("Databases", "", "3.0", "", "", "") + tr("Networks", "", "4.0", "", "", "") + "</table>")
        dash = {"dashboard": "<h3>Sara BSAI-240001 Faculty</h3><p>CGPA: 2.00 Earned Cr : 18.0</p>"}
        s = cms.summarise({**dash, "results": results}, "BSAI-240001", True, {"cms_probation": "2.00", "cms_credits": "BSAI=134"})
        self.assertEqual(s["term_credits"], 7.0)
        self.assertEqual(s["credits"], {"earned": 18.0, "total": 134})
        self.assertFalse(s["grades"]["probation"])  # exactly 2.00 is not below 2.00
        self.assertTrue(cms.summarise(dash, "BSAI-240001", True, {"cms_probation": "2.01"})["grades"]["probation"])
        done = results.replace(tr("Spring 2026", "", "", "", "", "", "", ""), tr("Spring 2026", "", "", "", "", "", "3.00", "2.50"))
        self.assertIsNone(cms.summarise({**dash, "results": done}, "BSAI-240001", True, {})["term_credits"])

        # 3. Students list and batch removal by programme and joining year; the typed start still works.
        if not cms.available():
            return
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})  # when run on its own
        con = db.connect()
        try:
            con.execute("DELETE FROM cms_students")
            for i, reg in enumerate(("BSSE-210001", "BSSE-220002", "MS-CS-210003", "MSCS-210004", "MPHIL-210005")):
                con.execute("INSERT INTO cms_students(reg_no, card_hash, secret) VALUES (?, ?, x'00')", (reg, f"p{i}"))
            rows = json.loads(self.req("GET", "/api/cms/students")[1])["students"]
            self.assertEqual({r["reg_no"]: r["programme"] for r in rows}["MS-CS-210003"], "MSCS")
            self.assertEqual({r["reg_no"]: r["programme"] for r in rows}["MPHIL-210005"], "MPHIL")  # the panel warns
            batch = lambda **kw: self.req("POST", "/api/cms/remove-batch", kw)
            for bad in ({"programme": "MPHIL", "batch": "21"}, {"programme": "BSSE", "batch": "2"}, {"programme": "BSSE"}):
                self.assertEqual(batch(**bad)[0], 400, bad)
            self.assertEqual(json.loads(batch(programme="MSCS", batch="21")[1])["reg_nos"], ["MS-CS-210003", "MSCS-210004"])
            self.assertEqual(batch(programme="MSCS", batch="21", count=1)[0], 409)
            self.assertEqual(json.loads(batch(programme="MSCS", batch="21", count=2)[1])["removed"], 2)
            self.assertEqual(json.loads(batch(prefix="MPHIL-21")[1])["reg_nos"], ["MPHIL-210005"])
            self.assertEqual(sorted(r[0] for r in con.execute("SELECT reg_no FROM cms_students")),
                             ["BSSE-210001", "BSSE-220002", "MPHIL-210005"])
            self.assertEqual(con.execute("SELECT detail FROM activity WHERE action = 'removed students' ORDER BY id DESC").fetchone()[0],
                             "MS CS batch 21: 2")
        finally:
            con.execute("DELETE FROM cms_students")
            con.close()

    def test_34_updates_from_github(self):
        # pull-update.sh installs the live branch when it moves, once; a version that does not start is put back
        # and not tried again. A local repository stands in for GitHub; stubs stand in for systemd, sudo and the
        # health check (it answers when the app folder has a file "ok").
        bash = find_bash()
        if not bash or not shutil.which("git"):
            self.skipTest("needs bash and git")
        root = Path(TMP) / "upd"
        nb, origin, stubs = root / "nb", root / "origin", root / "bin"
        for d in (nb / "app", nb / "data", origin / "deploy", stubs):
            d.mkdir(parents=True)
        (nb / "app" / "server.py").write_text("v0")
        (nb / "app" / "ok").write_text("")
        (nb / "update.conf").write_text(f"URL={origin.as_posix()}\nBRANCH=live\n")
        stub = {"sudo": '[ "$1" != -n ] || shift; exec "$@"', "systemctl": "exit 0", "journalctl": "exit 0", "flock": "exit 0", "sleep": "exit 0",
                "sync": "exit 0", "curl": '[ -f "$NB_DIR/app/ok" ]',
                "python3": 'printf "%s|%s\\n" "$3" "$4" >> "$NB_DIR/activity"'}
        for name, body in stub.items():
            (stubs / name).write_text(f"#!/bin/bash\n{body}\n", newline="\n")
            (stubs / name).chmod(0o755)
        shutil.copy(Path(config.APP_DIR) / "deploy" / "install-app.sh", origin / "deploy")
        shutil.copy(Path(config.APP_DIR) / "deploy" / "pull-update.sh", origin / "deploy")
        env = {**os.environ, "NB_DIR": nb.as_posix(), "PATH": str(stubs) + os.pathsep + os.environ["PATH"],
               "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        g = lambda *a: subprocess.run(["git", "-C", str(origin), *a], check=True, capture_output=True, env=env)
        script = (Path(config.APP_DIR) / "deploy" / "pull-update.sh").as_posix()
        run = lambda: subprocess.run([bash, script], capture_output=True, text=True, env=env).returncode
        activity = lambda: (nb / "activity").read_text().splitlines() if (nb / "activity").exists() else []
        seen = lambda: (nb / "update-seen").read_text().strip()
        g("init", "-q", "-b", "live")
        (origin / "server.py").write_text("v1")
        (origin / "ok").write_text("")
        (origin / ".gitignore").write_text("data/\n")
        g("add", "-A")
        g("commit", "-q", "-m", "first version")
        self.assertEqual(run(), 0)
        self.assertEqual((nb / "app" / "server.py").read_text(), "v1")
        self.assertFalse((nb / "app" / ".gitignore").exists())  # same files as push.sh
        self.assertEqual((nb / "app.old" / "server.py").read_text(), "v0")
        self.assertRegex(activity()[-1], r"^installed a new version\|[0-9a-f]{7} first version$")
        self.assertLess(abs(float((nb / "update-checked").read_text()) - time.time()), 60)  # for the panel's warning
        self.assertEqual(run(), 0)  # nothing new: nothing installed
        self.assertEqual(len(activity()), 1)
        (origin / "server.py").write_text("v2")
        g("rm", "-q", "ok")
        g("commit", "-qam", "broken version")
        self.assertEqual(run(), 1)
        self.assertEqual((nb / "app" / "server.py").read_text(), "v1")
        self.assertEqual((nb / "app.failed" / "server.py").read_text(), "v2")
        self.assertIn("new version failed|", activity()[-1])
        self.assertEqual(seen(), g("rev-parse", "HEAD").stdout.decode().strip())
        self.assertEqual(run(), 0)  # not tried again
        self.assertEqual((nb / "app" / "server.py").read_text(), "v1")
        self.assertEqual(len(activity()), 2)
        # A power cut while a version was being tried: it runs but does not answer. The next install keeps the
        # version before it (app.old) to go back to.
        shutil.copytree(nb / "app", nb / "app.old")
        (nb / "app" / "ok").unlink()
        (origin / "server.py").write_text("v3")
        (origin / "ok").write_text("")
        g("add", "-A")
        g("commit", "-qm", "fixed version")
        self.assertEqual(run(), 0)
        self.assertEqual((nb / "app" / "server.py").read_text(), "v3")
        self.assertEqual((nb / "app.old" / "server.py").read_text(), "v1")
        self.assertFalse((nb / "app.failed" / "ok").exists())
        # Update scripts that don't parse are never installed: no later version could install itself then.
        good = (origin / "deploy" / "pull-update.sh").read_bytes()
        (origin / "deploy" / "pull-update.sh").write_text("if then fi\n", newline="\n")
        g("commit", "-qam", "bad script")
        self.assertEqual(run(), 1)
        self.assertEqual((nb / "app" / "server.py").read_text(), "v3")
        (origin / "deploy" / "pull-update.sh").write_bytes(good)
        g("commit", "-qam", "good script")
        (nb / "update.conf").unlink()  # off
        self.assertEqual(run(), 0)

    def test_36_update_warnings(self):
        # Admins see in the panel when the newest version from GitHub did not start, or GitHub was not reached for a day.
        conf = Path(TMP) / "conf36"
        conf.mkdir()
        old, config.CONF_DIR = config.CONF_DIR, conf
        con = db.connect()
        try:
            warn = lambda admin=True: [w for _, w in server.panel_warnings(con, admin) if "GitHub" in w]
            db.log(con, "board", "new version failed", "abc1234 broken: it did not start, so the previous version runs")
            (conf / "update-checked").write_text(str(time.time() - 3 * 86400))
            self.assertEqual(warn(), [])  # updates are off
            (conf / "update.conf").write_text("URL=x\nBRANCH=live\n")
            w = warn()
            self.assertIn("abc1234 from GitHub did not start", w[0])
            self.assertIn("not reached GitHub for 3 days", w[1])
            self.assertEqual(warn(admin=False), [])
            db.log(con, "board", "installed a new version", "def5678 fixed")
            (conf / "update-checked").write_text(str(time.time() - 300))
            self.assertEqual(warn(), [])
            (conf / "update-checked").write_text("")  # emptied by a power cut: no warning, not an error
            self.assertEqual(warn(), [])
        finally:
            config.CONF_DIR = old
            con.close()

    def test_37_network_watchdog(self):
        # net-watchdog.sh: router silent 5 minutes, restart NetworkManager; 15 minutes, restart the Pi. Never when
        # the router has not answered since this boot (a power cut took it down too). Stubs stand in for the system.
        bash = find_bash()
        if not bash:
            self.skipTest("needs bash")
        root = Path(TMP) / "net"
        stubs, nb, state = root / "bin", root / "nb", root / "run"
        for d in (stubs, nb / "app", nb / "data"):
            d.mkdir(parents=True)
        (nb / "data" / "app.db").write_text("")
        stub = {"ip": '[ ! -f "$T/route" ] || cat "$T/route"', "ping": '[ -f "$T/ping-ok" ]', "arping": "exit 1",
                "nmcli": "exit 0", "journalctl": "exit 0", "sync": "exit 0", "stat": "echo rpi5",
                "systemctl": 'echo "$*" >> "$T/calls"',
                "runuser": 'shift $(($# - 2)); echo "$1|$2" >> "$T/activity"'}
        for name, body in stub.items():
            (stubs / name).write_text(f"#!/bin/bash\n{body}\n", newline="\n")
            (stubs / name).chmod(0o755)
        env = {**os.environ, "T": root.as_posix(), "NET_STATE": state.as_posix(), "NB_DIR": nb.as_posix(),
               "UPTIME_FILE": (root / "uptime").as_posix(), "PATH": str(stubs) + os.pathsep + os.environ["PATH"]}
        script = (Path(config.APP_DIR) / "deploy" / "net-watchdog.sh").as_posix()

        def run(uptime):
            (root / "uptime").write_text(f"{uptime}.42 100.00\n")
            r = subprocess.run([bash, script], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
        calls = lambda: (root / "calls").read_text().splitlines() if (root / "calls").exists() else []
        activity = lambda: (root / "activity").read_text().splitlines() if (root / "activity").exists() else []
        router = lambda on: (root / "ping-ok").write_text("") if on else (root / "ping-ok").unlink(missing_ok=True)

        for t in (60, 400, 1000, 2000):  # router off since boot (power cut): never acts
            run(t)
        (root / "route").write_text("default via 192.168.1.1 dev wlan0 proto dhcp src 192.168.1.5 metric 600\n")
        run(2100)  # route, but the router does not answer: still never up
        self.assertEqual(calls(), [])
        router(True)
        run(2160)
        self.assertTrue((state / "was-up").exists())
        router(False)
        for t in (3000, 3299):
            run(t)
        self.assertEqual(calls(), [])
        run(3300)
        self.assertEqual(calls(), ["restart NetworkManager"])
        self.assertEqual(activity(), ["restarted the network|the router did not answer for 5 minutes"])
        run(3600)  # once per drop
        self.assertEqual(calls(), ["restart NetworkManager"])
        run(3900)
        self.assertEqual(calls(), ["restart NetworkManager", "reboot"])
        self.assertEqual(activity()[-1], "restarted the Pi|the network was down for 15 minutes")
        router(True)  # back: the next drop starts again from nothing
        run(4000)
        self.assertFalse((state / "down").exists())
        router(False)
        run(4100)
        run(4399)
        self.assertEqual(len(calls()), 2)
        run(4400)
        self.assertEqual(calls()[-1], "restart NetworkManager")
        shutil.rmtree(state)  # the restart empties /run: a router still off never restarts the Pi again
        for t in (60, 1000, 2000):
            run(t)
        self.assertEqual(len(calls()), 3)
        (root / "route").unlink()  # no route at all (Wi-Fi gone) counts as down
        router(True)
        run(2100)
        self.assertFalse((state / "was-up").exists())

    def test_38_drive_waits_for_network_time(self):
        # After a power cut the clock can be an hour behind until network time syncs; Google then refuses the
        # backup. The hourly run waits for timesyncd's "synchronized" file (15 minutes at most), without a warning.
        sync = Path(TMP) / "timesync"
        sync.mkdir()
        conf = Path(TMP) / "rclone38.conf"
        conf.write_text("")
        drive, calls = {}, []
        old = config.TIMESYNC_DIR, config.CLOUD_CONF, server.rclone, server.UP_SINCE
        config.TIMESYNC_DIR, config.CLOUD_CONF, server.rclone = sync, conf, fake_drive(drive, calls)
        server.CLOUD_STATUS["error"] = ""
        try:
            server.UP_SINCE = time.monotonic()
            self.assertTrue(server.network_time_wait())
            self.assertTrue(server.housekeeping())  # run again in two minutes
            self.assertEqual((calls, server.CLOUD_STATUS["error"]), ([], ""))
            (sync / "synchronized").write_text("")
            self.assertFalse(server.housekeeping())
            self.assertIn("copyto", calls)
            self.assertEqual(len([n for n in drive if n.endswith(".zip")]), 1)
            (sync / "synchronized").unlink()
            server.UP_SINCE = time.monotonic() - 901  # network time blocked: after 15 minutes it tries anyway
            self.assertFalse(server.network_time_wait())
            config.TIMESYNC_DIR = Path(TMP) / "no-timesyncd"  # a PC, or chrony: no wait
            server.UP_SINCE = time.monotonic()
            self.assertFalse(server.network_time_wait())
        finally:
            config.TIMESYNC_DIR, config.CLOUD_CONF, server.rclone, server.UP_SINCE = old
            server.CLOUD_STATUS.update(on=False, error="")
            con = db.connect()
            db.set_settings(con, {"cloud_check": ""})
            con.close()

    def test_39_drive_restore_check(self):
        # Weekly the board downloads the newest Drive copy and checks it as a restore would, changing nothing.
        # Only a bad copy warns (a network failure retries); the result survives restarts in settings.
        buf = io.BytesIO()
        server.write_backup_zip(buf)
        good = buf.getvalue()
        name = "notice-board-backup-2026-01-02.zip"
        drive, calls = {"notice-board-backup-2026-01-01.zip": b"older", name: good}, []
        real, server.rclone = server.rclone, fake_drive(drive, calls)
        con = db.connect()
        warn = lambda: [w for _, w in server.panel_warnings(con, True) if "could not be restored" in w]
        check = lambda: db.get_settings(con)["cloud_check"].split("|")
        today = time.strftime("%Y-%m-%d")
        before = (sorted(p.name for p in config.MEDIA_DIR.iterdir()),
                  [tuple(r) for r in con.execute("SELECT * FROM items ORDER BY id")])
        server.CLOUD_STATUS["on"] = True
        try:
            db.set_settings(con, {"cloud_check": ""})
            self.assertEqual(server.cloud_check(con), "")
            self.assertEqual(check(), [today, name, ""])
            self.assertEqual(warn(), [])
            calls.clear()
            self.assertIsNone(server.cloud_check(con))  # checked this week
            self.assertEqual(calls, [])

            def due_again():
                db.set_settings(con, {"cloud_check": time.strftime("%Y-%m-%d", time.localtime(time.time() - 8 * 86400)) + f"|{name}|"})
            due_again()
            bad = bytearray(good)
            bad[good.index(b"SQLite format 3") + 500] ^= 0xFF  # one byte of the database changed
            drive[name] = bytes(bad)
            self.assertEqual(server.cloud_check(con), "the file app.db in it is damaged.")
            self.assertIn("The Google Drive copy 2026-01-02 could not be restored", warn()[0])
            self.assertIsNone(server.cloud_check(con))  # a fault is checked again the next day, not every hour
            for data, fault in ((b"junk", "it is not a readable zip file."),
                                (OSError("failed to authenticate decrypted block - bad password?"), "it cannot be decrypted")):
                due_again()
                drive[name] = data
                self.assertTrue(server.cloud_check(con).startswith(fault))
            due_again()
            drive[name] = OSError("couldn't connect: dial tcp: no such host")  # no internet: no verdict, no warning
            with self.assertRaises(OSError):
                server.cloud_check(con)
            self.assertEqual(check()[2], "")
            drive[name] = good
            self.assertEqual(server.cloud_check(con), "")
            self.assertEqual(warn(), [])
            self.assertEqual(list(config.TMP_DIR.glob("cloudcheck-*")), [])
            self.assertEqual(before, (sorted(p.name for p in config.MEDIA_DIR.iterdir()),
                                      [tuple(r) for r in con.execute("SELECT * FROM items ORDER BY id")]))
        finally:
            server.rclone = real
            server.CLOUD_STATUS["on"] = False
            db.set_settings(con, {"cloud_check": ""})
            con.close()

    def test_40_import_template_name(self):
        # Found by CodeQL: the template's kind went into the Content-Disposition header unchecked, so a CR/LF in
        # it could add a header (e.g. Set-Cookie) to the answer. Only the known kinds are used now.
        st, _, h = self.req("GET", "/api/import-template?kind=event")
        self.assertEqual((st, h["Content-Disposition"]), (200, 'attachment; filename="event-template.csv"'))
        st, _, h = self.req("GET", "/api/import-template?kind=x%0d%0aSet-Cookie:%20a=1")
        self.assertEqual((st, h["Content-Disposition"], h.get("Set-Cookie")),
                         (200, 'attachment; filename="calendar-template.csv"', None))

    def test_41_summary_kept(self):
        # A student's summary is kept in memory for hours (Card settings, 3 by default), so a later tap shows it at
        # once without asking the CMS; refusals and errors are kept only briefly.
        if not cms.available():
            return
        real = (cms.Session.login, cms.Session.logout, cms.fetch)
        calls = []
        con = db.connect()
        def age(code, s):  # as if the entry were s seconds older
            h = cms.card_hash(code)
            cms.RECENT[h] = (cms.RECENT[h][0] - s, cms.RECENT[h][1])
        try:
            cms.Session.login, cms.Session.logout = (lambda sess, reg_no, pw: None), (lambda sess: None)
            cms.fetch = lambda reg_no, pw: calls.append(reg_no) or {"dashboard": "<html><body></body></html>"}
            con.execute("DELETE FROM cms_students")
            cms.RECENT.clear()
            cms.CHECKS.clear()
            cms.enrol(con, "BSSE-990008", "pw", True)
            st, res = cms.tap(con, "BSSE-990008")
            self.assertEqual((st, calls), (200, ["BSSE-990008"]))
            self.assertLess(abs(res["checked"] - time.time()), 60)  # shown on the board as "From the CMS at ..."
            age("BSSE-990008", 2 * 3600)
            st, res2 = cms.tap(con, "BSSE-990008")
            self.assertEqual((st, len(calls), res2["checked"]), (200, 1, res["checked"]))  # 2 hours later: kept
            age("BSSE-990008", 3600 + 60)
            self.assertEqual(cms.tap(con, "BSSE-990008")[0], 200)
            self.assertEqual(len(calls), 2)  # over 3 hours: the CMS is asked again
            self.assertEqual(cms.tap(con, "BSSE-990009")[0], 404)  # not enrolled: repeated for 30 s only
            age("BSSE-990009", 31)
            cms.tap(con, "BSSE-990008")  # any tap tidies RECENT
            self.assertNotIn(cms.card_hash("BSSE-990009"), cms.RECENT)
            self.assertIn(cms.card_hash("BSSE-990008"), cms.RECENT)
            self.assertEqual(len(calls), 2)
            # Card settings: 0 hours keeps a summary only for the 30 s repeat; 1 hour, an hour.
            db.set_settings(con, {"cms_keep_hours": "0"})
            age("BSSE-990008", 31)
            cms.tap(con, "BSSE-990008")
            self.assertEqual(len(calls), 3)
            db.set_settings(con, {"cms_keep_hours": "1"})
            age("BSSE-990008", 3000)
            cms.tap(con, "BSSE-990008")
            self.assertEqual(len(calls), 3)
            self.req("POST", "/api/setup", {"password": "s3cret-pass"})  # when run on its own
            self.req("POST", "/api/login", {"password": "s3cret-pass"})
            for bad in ("25", "-1", "x", "1.5"):
                self.assertEqual(self.req("PUT", "/api/settings", {"cms_keep_hours": bad})[0], 400, bad)
            self.assertNotIn("cms_keep_hours", json.loads(self.req("GET", "/api/display")[1])["settings"])
        finally:
            db.set_settings(con, {"cms_keep_hours": "3"})
            cms.Session.login, cms.Session.logout, cms.fetch = real
            cms.RECENT.clear()
            cms.CHECKS.clear()
            con.execute("DELETE FROM cms_students")
            con.close()

    def test_35_tap_limits(self):
        # Card settings limit how often each student's taps ask the CMS, per hour and per calendar day.
        s = {"cms_per_hour": "2", "cms_per_day": "3"}
        cms.CHECKS.clear()
        t = time.mktime((2026, 12, 8, 10, 0, 0, 0, 0, -1))
        over = lambda dt, reg="BSSE-990001": cms._over_limit(reg, s, t + dt)
        self.assertIsNone(over(0))
        self.assertIsNone(over(600))
        self.assertIn("try again in 40 minutes", over(1230))  # the 10:00 check leaves the hour at 11:00
        self.assertIsNone(over(1230, "BSCS-990001"))  # another student has their own count
        self.assertIsNone(over(3601))
        self.assertIn("try again tomorrow", over(7300))  # 3 today
        self.assertIsNone(over(86400))  # a new day
        cms.CHECKS.clear()
        self.assertFalse([dt for dt in range(50) if cms._over_limit("BSSE-990001", {"cms_per_hour": "0", "cms_per_day": "0"}, t + dt)])
        cms.CHECKS.clear()

        # Saved from the panel; validated; never in the public display feed.
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})  # when run on its own
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        for bad in ("-1", "1001", "x", ""):
            self.assertEqual(self.req("PUT", "/api/settings", {"cms_per_hour": bad})[0], 400, bad)
        self.assertEqual(self.req("PUT", "/api/settings", {"cms_per_hour": "1", "cms_per_day": "0"})[0], 200)
        self.assertNotIn("cms_per_hour", json.loads(self.req("GET", "/api/display")[1])["settings"])

        # A tap over the limit asks nothing of the CMS, says when to try again, and counts as "limit".
        if not cms.available():
            return
        real = (cms.Session.login, cms.Session.logout, cms.fetch)
        calls = []
        con = db.connect()
        try:
            cms.Session.login, cms.Session.logout = (lambda sess, reg_no, pw: None), (lambda sess: None)
            cms.fetch = lambda reg_no, pw: calls.append(reg_no) or {"dashboard": "<html><body></body></html>"}
            con.execute("DELETE FROM cms_students")
            cms.enrol(con, "BSSE-990007", "pw", True)
            cms.RECENT.clear()
            self.assertEqual(cms.tap(con, "BSSE-990007")[0], 200)
            self.assertEqual(cms.tap(con, "BSSE-990007")[0], 200)  # within 30 s: the same answer, not counted
            cms.RECENT.clear()
            st, res = cms.tap(con, "BSSE-990007")
            self.assertEqual(st, 429)
            self.assertIn("in the last hour", res["error"])
            self.assertEqual(calls, ["BSSE-990007"])
            self.assertEqual(con.execute("SELECT n FROM cms_tap_counts WHERE outcome = 'limit' AND day = date('now', 'localtime')").fetchone()[0], 1)
        finally:
            cms.Session.login, cms.Session.logout, cms.fetch = real
            cms.RECENT.clear()
            cms.CHECKS.clear()
            con.execute("DELETE FROM cms_students")
            con.close()
            self.req("PUT", "/api/settings", {"cms_per_hour": "6", "cms_per_day": "20"})

    def test_42_board_control(self):
        # Board control: fixed buttons that act on the Pi itself (boardctl.py). Admins only, and nothing runs
        # anywhere but the board's own service: CI has passwordless sudo.
        get = lambda: json.loads(self.req("GET", "/api/system")[1])
        screen_on = lambda: json.loads(self.req("GET", "/api/screen")[1])["on"]
        if not boardctl.on_pi_service():  # this computer: every button off, and pressing one runs nothing
            self.assertEqual(set(get()["actions"].values()), {boardctl.NOT_PI})
            self.assertEqual(self.req("POST", "/api/system/reboot")[0], 409)
        anon = urllib.request.build_opener()
        self.assertEqual(self.req("GET", "/api/system", opener=anon)[0], 401)
        self.assertEqual(self.req("POST", "/api/system/screen", opener=anon)[0], 401)
        self.assertEqual(self.req("POST", "/api/users", {"username": "boardtest", "password": "editor-pass", "role": "editor"})[0], 200)
        ed = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.assertEqual(self.req("POST", "/api/login", {"username": "boardtest", "password": "editor-pass"}, opener=ed)[0], 200)
        self.assertEqual(self.req("GET", "/api/system", opener=ed)[0], 403)
        self.assertEqual(self.req("POST", "/api/system/reboot", opener=ed)[0], 403)
        self.assertEqual(self.req("POST", "/api/system/shutdown")[0], 404)  # not a button
        calls, delayed = [], []
        # sudo -l as on the Pi: the desktop user may run anything with a password, and the board's rules without.
        # sudo wraps a long rule over lines.
        old_rules = ("User rpi5 may run the following commands on rpi5:\n    (ALL : ALL) ALL\n"
                     "    (root) NOPASSWD: /usr/local/sbin/notice-board-set-clock, /usr/bin/systemctl restart notice-board")
        rules = [old_rules + ", /usr/bin/systemctl reboot,\n        /usr/bin/systemctl --no-block start notice-board-update.service,"
                 "\n        /usr/bin/systemctl --no-block start notice-board-os-update.service\n"]

        def fake_run(argv, timeout=20):
            calls.append(argv)
            if argv == ["sudo", "-n", "-l"]:
                return 0, rules[0]
            if argv[:2] == ["systemctl", "show"]:  # the Pi OS update service: installed, not running
                return 0, "LoadState=loaded\nActiveState=inactive\nResult=success\nInvocationID=\n"
            if argv[0] == "findmnt":
                return 0, "ext4\n"
            return (0, "== System\n  OK    Pi 5\n\n0 FAIL, 1 WARN\n") if argv[0] == "bash" else (0, "")
        keys = ("sleep_from", "sleep_until", "off_days", "holiday_off")
        s = json.loads(self.req("GET", "/api/settings")[1])["settings"]
        saved = {k: s[k] for k in keys}
        real = (boardctl.on_pi_service, boardctl.run, boardctl.later, config.CONF_DIR)
        conf = Path(TMP) / "conf42"
        conf.mkdir()
        con = db.connect()
        try:
            boardctl.on_pi_service, boardctl.run = (lambda: True), fake_run
            boardctl.later = lambda s, fn: delayed.append(s)  # never run: it would stop the tests or reboot
            config.CONF_DIR = conf
            self.req("PUT", "/api/settings", {"sleep_from": "", "sleep_until": "", "off_days": "", "holiday_off": "0"})
            self.assertEqual(get()["actions"]["update"], "Updates from GitHub are off on this board")
            (conf / "update.conf").write_text("URL=x\n")
            self.assertEqual({k: v for k, v in get()["actions"].items() if v}, {})
            st, body, _ = self.req("POST", "/api/system/check")
            self.assertEqual((st, json.loads(body)["report"].strip().splitlines()[-1]), (200, "0 FAIL, 1 WARN"))
            self.assertEqual(calls[-1], ["bash", str(boardctl.CHECK)])
            self.assertEqual(self.req("POST", "/api/system/update")[0], 200)
            self.assertEqual(calls[-1], ["sudo", "-n", *boardctl.UPDATE])
            self.assertEqual(self.req("POST", "/api/system/screen")[0], 200)
            self.assertEqual(calls[-1], ["pkill", "-TERM", "-f", "--", "--kiosk"])
            self.assertEqual(self.req("POST", "/api/system/app")[0], 200)
            # Screen test: kiosk.sh is told "off" (the night sleep's own path) until the time is up.
            self.assertTrue(screen_on())
            self.assertEqual(self.req("POST", "/api/system/screen-test")[0], 200)
            self.assertFalse(screen_on())
            t = get()
            self.assertGreater(t["screen_test"]["off"], 0)  # this Pi's kiosk asked and was told
            self.assertEqual(t["actions"]["screen-test"], "A screen test is running")
            boardctl.SCREEN_TEST["until"] = time.time() - 1
            self.assertTrue(screen_on())
            self.assertGreater(boardctl.SCREEN_TEST["on"], 0)
            # Reboots: 3 an hour, counted in the activity log (a reboot empties memory).
            con.execute("DELETE FROM activity WHERE action = ?", (boardctl.ACTIONS["reboot"],))
            for _ in range(3):
                self.assertEqual(self.req("POST", "/api/system/reboot")[0], 200)
            st, body, _ = self.req("POST", "/api/system/reboot")
            self.assertEqual(st, 409)
            self.assertIn("3 times in the last hour", json.loads(body)["error"])
            con.execute("UPDATE activity SET at = datetime('now', '-61 minutes') WHERE action = ?", (boardctl.ACTIONS["reboot"],))
            self.assertEqual(self.req("POST", "/api/system/reboot")[0], 200)
            self.assertEqual(delayed, [1, 2, 2, 2, 2])  # after the answer: the app restart, then 4 reboots
            acts = [a["action"] for a in json.loads(self.req("GET", "/api/activity")[1])["activity"]]
            self.assertEqual({a for k, a in boardctl.ACTIONS.items() if a not in acts and k != "os-update"}, set())  # test_43
            # A board set up before Board control: "sudo -l <command>" would say yes (with a password), but
            # only a NOPASSWD rule for the exact command line counts.
            rules[0] = old_rules + "\n"
            a = get()["actions"]
            self.assertEqual((a["reboot"], a["update"], a["os-update"]), (boardctl.NO_RULE,) * 3)
            self.assertEqual(self.req("POST", "/api/system/reboot")[0], 409)
            rules[0] = old_rules.replace("restart notice-board", "reboot now") + "\n"  # a similar command is not it
            self.assertEqual(get()["actions"]["reboot"], boardctl.NO_RULE)
            # The kiosk browser not running.
            boardctl.run = lambda argv, timeout=20: (1, "") if argv[0] == "pgrep" else fake_run(argv, timeout)
            a = get()["actions"]
            self.assertIn("not running", a["screen"] + a["screen-test"])
            n = len(calls)
            self.assertEqual(self.req("POST", "/api/system/screen")[0], 409)
            self.assertNotIn("pkill", [c[0] for c in calls[n:]])  # refused before anything ran
        finally:
            boardctl.on_pi_service, boardctl.run, boardctl.later, config.CONF_DIR = real
            boardctl.SCREEN_TEST.update(until=0.0, off=0.0, on=0.0)
            self.req("PUT", "/api/settings", saved)
            users = {u["username"]: u for u in json.loads(self.req("GET", "/api/users")[1])["users"]}
            self.req("DELETE", f"/api/users/{users['boardtest']['id']}")
            con.close()

    def test_43_pi_os_update(self):
        # Update Pi OS (Board control): a root service started through one exact sudo rule, never a child of the
        # server (a restart would kill it halfway). Refused without its service or rule, with the read-only root
        # on, and while it runs; a reboot waits for it too. Its state and log come from systemd and the journal.
        get = lambda: json.loads(self.req("GET", "/api/system")[1])
        if not boardctl.on_pi_service():
            self.assertIsNone(get()["os_update"])
        calls = []
        unit = {"LoadState": "loaded", "ActiveState": "inactive", "Result": "success", "InvocationID": ""}
        upd = {}  # the GitHub update unit, when it differs from the Pi OS one
        rules = ["    (ALL : ALL) ALL\n    (root) NOPASSWD: /usr/bin/systemctl reboot, "
                 "/usr/bin/systemctl --no-block start notice-board-os-update.service\n"]
        fs = ["ext4"]

        def fake_run(argv, timeout=20):
            calls.append(argv)
            if argv == ["sudo", "-n", "-l"]:
                return 0, rules[0]
            if argv[:2] == ["systemctl", "show"]:
                return 0, "".join(f"{k}={v}\n" for k, v in (upd if upd and argv[2] == boardctl.UPDATE_UNIT else unit).items())
            if argv[0] == "findmnt":
                return 0, fs[0] + "\n"
            if argv[0] == "journalctl" and "--output-fields=_SYSTEMD_INVOCATION_ID" in argv:
                return 0, "abc123\n"  # the newest run's id, for when systemd has forgotten it
            if argv[0] == "journalctl":
                return 0, "".join(json.dumps({"MESSAGE": m, "__REALTIME_TIMESTAMP": str(1796840000000000 + i * 10**6)}) + "\n"
                                  for i, m in enumerate(journal))
            return 0, ""
        # dpkg's progress counter uses \r, so the journal stores that line as bytes (a list of numbers in JSON).
        journal = ["== Installing updates", list(b"(Reading database ... 5%\r(Reading database ... 100%\r"),
                   "W: a warning", "OK    Pi OS is up to date. Reboot the board to use the new versions."]
        real = (boardctl.on_pi_service, boardctl.run, boardctl.later)
        self.assertEqual(self.req("POST", "/api/users", {"username": "ostest", "password": "editor-pass", "role": "editor"})[0], 200)
        ed = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.assertEqual(self.req("POST", "/api/login", {"username": "ostest", "password": "editor-pass"}, opener=ed)[0], 200)
        con = db.connect()
        try:
            boardctl.on_pi_service, boardctl.run = (lambda: True), fake_run
            boardctl.later = lambda s, fn: None
            con.execute("DELETE FROM activity WHERE action = ?", (boardctl.ACTIONS["reboot"],))
            self.assertEqual(get()["actions"]["os-update"], "")
            self.assertEqual(self.req("POST", "/api/system/os-update", opener=ed)[0], 403)
            unit["LoadState"] = "not-found"  # a board set up before the button
            self.assertEqual(get()["actions"]["os-update"], boardctl.NO_RULE)
            unit["LoadState"] = "loaded"
            rules[0] = rules[0].replace(", /usr/bin/systemctl --no-block start notice-board-os-update.service", "")
            self.assertEqual(get()["actions"]["os-update"], boardctl.NO_RULE)
            rules[0] += "    (root) NOPASSWD: /usr/bin/systemctl --no-block start notice-board-os-update.service\n"
            fs[0] = "overlay"  # the update would be lost at the next reboot
            self.assertIn("read-only root", get()["actions"]["os-update"])
            self.assertEqual(self.req("POST", "/api/system/os-update")[0], 409)
            fs[0] = "ext4"
            st, body, _ = self.req("POST", "/api/system/os-update")
            self.assertEqual(st, 200)
            self.assertEqual(calls[-1], ["sudo", "-n", *boardctl.OS_UPDATE])
            self.assertEqual(boardctl.OS_UPDATE, ["/usr/bin/systemctl", "--no-block", "start", "notice-board-os-update.service"])
            acts = [a["action"] for a in json.loads(self.req("GET", "/api/activity")[1])["activity"]]
            self.assertEqual(acts[0], boardctl.ACTIONS["os-update"])
            # While it runs: no second start, no reboot; the panel gets this run's log.
            unit.update(ActiveState="activating", InvocationID="abc123", ExecMainStartTimestamp="Wed 2026-12-09 23:30:00 PKT")
            s = get()
            self.assertEqual((s["actions"]["os-update"], s["actions"]["reboot"]), ("Pi OS is updating now", "Not while Pi OS is updating"))
            self.assertTrue(s["os_update"]["running"])
            self.assertIn("W: a warning", s["os_update"]["log"])
            self.assertIn("(Reading database ... 100%\n", s["os_update"]["log"])
            self.assertNotIn("5%", s["os_update"]["log"])
            self.assertIn("_SYSTEMD_INVOCATION_ID=abc123", calls[-1])
            self.assertEqual(self.req("POST", "/api/system/os-update")[0], 409)
            self.assertEqual(self.req("POST", "/api/system/reboot")[0], 409)
            unit.update(ActiveState="inactive", Result="exit-code", ExecMainExitTimestamp="Wed 2026-12-09 23:40:00 PKT")
            s = get()
            self.assertEqual((s["os_update"]["running"], s["os_update"]["result"]), (False, "exit-code"))
            self.assertEqual((s["actions"]["os-update"], s["actions"]["reboot"]), ("", ""))
            # Nor while a check for updates from GitHub runs: it may be swapping the app folder (install-app.sh).
            upd.update(unit, ActiveState="activating")
            self.assertIn("checks for a new version", get()["actions"]["reboot"])
            upd.clear()
            # A clean finish: systemd forgets the run (no id, no times, Result "success" even for no run at all).
            # The panel still gets the newest run's log, its times, and how it ended from its last line.
            unit.update(Result="success", InvocationID="", ExecMainStartTimestamp="", ExecMainExitTimestamp="")
            o = get()["os_update"]
            self.assertEqual((o["running"], o["result"]), (False, "success"))
            self.assertTrue(o["started"] and o["finished"] and o["started"] != o["finished"])
            self.assertIn("Pi OS is up to date", o["log"])
            journal[-1] = "FAIL  apt-get full-upgrade failed"
            self.assertEqual(get()["os_update"]["result"], "exit-code")
            journal[-1] = "Unpacking ffmpeg ..."  # cut short by a power cut
            self.assertEqual(get()["os_update"]["result"], "exit-code")
            journal.clear()  # never run on this board
            o = get()["os_update"]
            self.assertEqual((o["result"], o["started"], o["log"]), ("", "", ""))
        finally:
            boardctl.on_pi_service, boardctl.run, boardctl.later = real
            users = {u["username"]: u for u in json.loads(self.req("GET", "/api/users")[1])["users"]}
            self.req("DELETE", f"/api/users/{users['ostest']['id']}")
            con.close()

    def test_44_reading_time(self):
        # A new notice without its own seconds gets a time from its words; staff change it later in the editor.
        rs = lambda title="", body="", facts=None, usual=10: server.reading_seconds({"title": title, "body": body, "facts": facts or {}}, usual)
        self.assertIsNone(rs("Library closed", "The library is closed on Friday."))  # short: the usual time
        self.assertEqual(rs(body=" ".join(["word"] * 60)), 25)  # 4 + 60/3 = 24, rounded up to 5 s
        self.assertEqual(rs(body=" ".join(["لفظ"] * 60)), 35)  # Urdu: 4 + 60/2 = 34
        self.assertEqual(rs(body="word " * 1000), 60)  # at most a minute
        self.assertIsNone(rs(body=" ".join(["word"] * 60), usual=30))  # the usual time is longer already
        self.assertEqual(rs("**Bold** title", "- one\n- two", {"points": ["a b c"] * 3, "who": "x " * 20, "source": "y " * 200}), 15)
        made = []
        try:
            for extra in ({}, {"duration_s": "12"}):
                st, body, _ = self.req("POST", "/api/items", {"kind": "notice", "title": "Long notice", "body": "word " * 60, **extra})
                self.assertEqual(st, 200)
                made.append(json.loads(body)["id"])
            st, body, _ = self.req("POST", "/api/items", {"kind": "ticker", "title": "word " * 30})
            made.append(json.loads(body)["id"])
            items = {i["id"]: i for i in json.loads(self.req("GET", "/api/items")[1])["items"]}
            self.assertEqual([items[i]["duration_s"] for i in made], [25, 12, None])  # typed seconds win; only notices
        finally:
            for i in made:
                self.req("DELETE", f"/api/items/{i}")

    def test_45_imports_and_removal_list(self):
        # Counselling hours and Proud of you from Excel/CSV like events and the calendar; students removed from a
        # list of roll numbers. Each template imports without errors.
        imp = lambda kind, text, commit=False: self.req(
            "POST", f"/api/import?kind={kind}&name=f.csv" + ("&commit=1" if commit else ""), raw=text.encode("utf-8-sig"))
        for kind in importer.TEMPLATES:
            st, body, _ = self.req("GET", f"/api/import-template?kind={kind}")
            r = json.loads(imp(kind, body.decode("utf-8-sig"))[1])
            self.assertEqual((st, r["errors"], bool(r["items"])), (200, [], True), kind)
        counsel = lambda: sorted((i for i in json.loads(self.req("GET", "/api/items")[1])["items"] if i["kind"] == "counsel"),
                                 key=lambda i: i["title"])
        try:
            # 1. Counselling hours: a teacher's rows need not be together; one room per teacher; days and times checked.
            bad = "Teacher,Room,Day,From,To\nDr. A,R1,Monday,11:00,12:00\nDr. A,R2,Tuesday,11:00,12:00\nDr. B,R3,Funday,9:00,10:00\nDr. C,R4,Wed,soon,10:00\n"
            errs = json.loads(imp("counsel", bad)[1])["errors"]
            self.assertEqual(len(errs), 3)
            self.assertTrue("One room per teacher" in errs[0] and "Funday" in errs[1] and "soon" in errs[2], errs)
            self.assertEqual(imp("counsel", bad, commit=True)[0], 400)
            good = ("Teacher,Room,Day,From,To\nDr.  Test Khan,Room 12,Monday,11:00,12:00\nMr. Test Ali,Room 4,tue,10:00,11:30\n"
                    "Dr. Test Khan,,Wednesday,2:00 PM,3:00 PM\n")
            r = json.loads(imp("counsel", good)[1])
            self.assertEqual((r["errors"], r["updates"], len(r["items"])), ([], [], 2))
            self.assertEqual(r["items"][0]["slots"], [{"d": 1, "from": "11:00", "to": "12:00"}, {"d": 3, "from": "14:00", "to": "15:00"}])
            self.assertEqual(imp("counsel", good, commit=True)[0], 200)
            before = counsel()
            self.assertEqual([(i["title"], i["location"]) for i in before], [("Dr. Test Khan", "Room 12"), ("Mr. Test Ali", "Room 4")])
            # Next semester: a teacher already in the list gets the new times (a paused one stays paused), no copy.
            con = db.connect()
            con.execute("UPDATE items SET status = 'paused' WHERE id = ?", (before[1]["id"],))
            con.execute("UPDATE items SET screens = '[\"library\"]', ends_at = '2027-06-30T23:59' WHERE id = ?", (before[0]["id"],))
            con.close()
            again = "Teacher,Room,Day,From,To\ndr. test khan,Room 9,Thursday,09:00,10:00\nmr. test ali,,Friday,10:00,11:00\nMs. Test New,Room 1,Sat,10:00,11:00\n"
            self.assertEqual(sorted(json.loads(imp("counsel", again)[1])["updates"]), ["dr. test khan", "mr. test ali"])
            self.assertEqual(imp("counsel", again, commit=True)[0], 200)
            after = {i["id"]: i for i in counsel()}
            self.assertEqual(len(after), 3)
            self.assertEqual((after[before[0]["id"]]["location"], after[before[0]["id"]]["slots"]), ("Room 9", [{"d": 4, "from": "09:00", "to": "10:00"}]))
            self.assertEqual(after[before[1]["id"]]["status"], "paused")
            # Only the times (and a room the file gives) change: the name as typed, Show until and screens stay.
            k, a = after[before[0]["id"]], after[before[1]["id"]]
            self.assertEqual((k["title"], k["screens"], k["ends_at"], a["location"]), ("Dr. Test Khan", ["library"], "2027-06-30T23:59", "Room 4"))

            # 2. Proud of you: two weeks on screen, as in the editor; a row without the achievement is refused.
            r = json.loads(imp("achievement", "Name,Programme,Achievement\nTest Student,BS CS,Gold medal\nNo Award,BS CS,\n")[1])
            self.assertEqual(len(r["errors"]), 1)
            ok = "Student's name,Program,Achievement\nTest Student,BS CS,Gold medal\n"
            r = json.loads(imp("achievement", ok)[1])
            self.assertEqual(r["items"][0]["ends_at"], (date.today() + timedelta(days=14)).isoformat() + "T23:59")
            self.assertEqual(imp("achievement", ok, commit=True)[0], 200)
            self.assertIn("Gold medal", [i["body"] for i in json.loads(self.req("GET", "/api/items")[1])["items"] if i["kind"] == "achievement"])
        finally:
            for i in json.loads(self.req("GET", "/api/items")[1])["items"]:
                if i["kind"] in ("counsel", "achievement") and "Test" in i["title"]:
                    self.req("DELETE", f"/api/items/{i['id']}")

        # 3. Remove students from a list: roll numbers in any column, dashes, spaces and case ignored; dates and
        # phone numbers are not mistaken for roll numbers; the count must still match when removing.
        if not cms.available():
            return
        con = db.connect()
        try:
            con.execute("DELETE FROM cms_students")
            for i, reg in enumerate(("BSSE-210001", "BSSE-210002", "BSCS-220003")):
                con.execute("INSERT INTO cms_students(reg_no, card_hash, secret) VALUES (?, ?, x'00')", (reg, f"l{i}"))
            text = "Name,Roll No,Date,Phone\nA,bsse 210001,15/12/2026,0300-1234567\nB,BSCS-220003,16/12/2026,\nC,BSSE-999999,,\n"
            rl = lambda raw, q="": self.req("POST", "/api/cms/remove-list?name=struck-off.csv" + q, raw=raw.encode())
            r = json.loads(rl(text)[1])
            self.assertEqual((r["reg_nos"], r["not_enrolled"]), (["BSCS-220003", "BSSE-210001"], ["BSSE-999999"]))
            self.assertEqual(rl(text, "&count=3")[0], 409)
            self.assertEqual(json.loads(rl(text, "&count=2")[1])["removed"], 2)
            self.assertEqual([r[0] for r in con.execute("SELECT reg_no FROM cms_students")], ["BSSE-210002"])
            self.assertEqual(con.execute("SELECT detail FROM activity WHERE action = 'removed students' ORDER BY id DESC").fetchone()[0],
                             "list struck-off.csv: 2")
            self.assertEqual(json.loads(rl("BSSE-210002\n")[1])["reg_nos"], ["BSSE-210002"])  # pasted, one per line
            r = json.loads(rl("BSSE 210002\nBSSE 999998\n")[1])  # the panel sends a paste one per line, spaces kept
            self.assertEqual((r["reg_nos"], r["not_enrolled"]), (["BSSE-210002"], ["BSSE 999998"]))
            self.assertEqual(json.loads(rl("Note\nBSSE-210002 (struck off)\n")[1])["reg_nos"], ["BSSE-210002"])
            self.assertEqual(self.req("POST", "/api/users", {"username": "listtest", "password": "editor-pass", "role": "editor"})[0], 200)
            ed = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            self.assertEqual(self.req("POST", "/api/login", {"username": "listtest", "password": "editor-pass"}, opener=ed)[0], 200)
            self.assertEqual(self.req("POST", "/api/cms/remove-list?name=a.csv", raw=b"BSSE-210002\n", opener=ed)[0], 403)
            self.assertEqual(rl("\n".join(["BSSE-1"] * 600))[0], 400)  # at most 500 rows
        finally:
            con.execute("DELETE FROM cms_students")
            con.close()
            users = {u["username"]: u for u in json.loads(self.req("GET", "/api/users")[1])["users"]}
            if "listtest" in users:
                self.req("DELETE", f"/api/users/{users['listtest']['id']}")

    def test_46_office_pc_backup(self):
        # The office PC (deploy/pc-backup.py) gets the full backup with the board's keys, encrypted on the board.
        if not shutil.which(config.GPG) or os.name == "nt":  # Git's gpg on Windows can't start its agent for a C:\ path
            self.skipTest("needs gpg on Linux (the board's own system)")
        anon = lambda: urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        get = lambda key, path="/api/backup": self.req("GET", path, headers={"Authorization": "Bearer " + key}, opener=anon())
        conf = Path(TMP) / "conf46"
        (conf / "tls").mkdir(parents=True)
        (conf / "update-key").write_text("update key\n")
        (conf / "tls" / "key.pem").write_text("tls key\n")
        (conf / "tls" / "cert.pem").write_text("tls cert\n")
        # A stand-in for the root helper: Wi-Fi profiles as a tar, with two names that must not get in.
        fake = conf / "wifi-export.py"
        fake.write_text("import io, sys, tarfile\nt = tarfile.open(fileobj=sys.stdout.buffer, mode='w|')\n"
                        "for n in ('eduroam.nmconnection', '../evil.nmconnection', '.hidden.nmconnection'):\n"
                        "    d = b'type=wifi\\npassword=demo\\n'\n    i = tarfile.TarInfo(n)\n    i.size = len(d)\n"
                        "    t.addfile(i, io.BytesIO(d))\nt.close()\n")
        old = config.CONF_DIR, config.PC_PASS, config.WIFI_EXPORT
        config.CONF_DIR, config.PC_PASS, config.WIFI_EXPORT = conf, conf / "pc-backup.pass", [sys.executable, str(fake)]
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        try:
            # The password is made once and shown once; each setup makes a new key and stops the old one.
            r = json.loads(self.req("POST", "/api/pc-backup")[1])
            password = r["password"]
            self.assertRegex(password, r"^[a-km-z2-9]{5}(-[a-km-z2-9]{5}){3}$")
            self.assertEqual(config.PC_PASS.read_text().strip(), password)
            for ph in ("__BOARD__", "__KEY__", "__PIN__", "__NAME__", "__PCBACKUP__"):
                self.assertNotIn(ph, r["script"])
            self.assertTrue(r["script"].startswith("#!/bin/bash"))  # one file to run on the PC: the setup script
            key1 = re.search(r'^KEY = "([^"]+)"', r["script"], re.M)[1]
            r = json.loads(self.req("POST", "/api/pc-backup")[1])
            self.assertEqual(r["password"], password)  # shown again until the PC has taken a copy (the first answer can get lost)
            script = r["script"]
            key = re.search(r'^KEY = "([^"]+)"', script, re.M)[1]
            self.assertEqual(get(key1)[0], 401)
            self.assertEqual(get(key + "x")[0], 401)

            st, body, hdr = get(key)
            self.assertEqual(st, 200, body[:300])
            self.assertEqual((int(hdr["Content-Length"]), hdr["X-Backup-SHA256"]), (len(body), hashlib.sha256(body).hexdigest()))
            self.assertRegex(hdr["Content-Disposition"], r'notice-board-backup-\d{4}-\d\d-\d\d\.zip\.gpg"')
            self.assertNotIn(b"app.db", body)  # stored without compression: a clear zip would show its file names
            self.assertEqual(list(config.TMP_DIR.glob("pc-*")), [])  # no copy left on the board
            home = Path(TMP) / "gpg46"
            home.mkdir(mode=0o700)
            out = subprocess.run([config.GPG, "--homedir", str(home), "--batch", "--quiet", "--pinentry-mode", "loopback",
                                  "--passphrase", password, "--decrypt"], input=body, capture_output=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            with zipfile.ZipFile(io.BytesIO(out.stdout)) as z:
                names = set(z.namelist())
                self.assertEqual(z.read("secrets/cms.key"), cms.KEY_PATH.read_bytes())
                self.assertEqual(z.read("secrets/update-key"), b"update key\n")
                self.assertEqual(z.read("secrets/tls/key.pem"), b"tls key\n")
                # The password too: a board rebuilt from this copy keeps making copies the PC can open.
                self.assertEqual(z.read("secrets/pc-backup.pass").decode().strip(), password)
                # The Wi-Fi profiles (eduroam's password), and only plain names: nothing outside secrets/wifi/.
                self.assertEqual(z.read("secrets/wifi/eduroam.nmconnection"), b"type=wifi\npassword=demo\n")
                self.assertEqual([n for n in names if "nmconnection" in n], ["secrets/wifi/eduroam.nmconnection"])
                self.assertIn("app/deploy/recover.sh", names)
                server.backup_entries(z)  # the panel's restore takes it too (secrets/ ignored there)
            bad = subprocess.run([config.GPG, "--homedir", str(home), "--batch", "--quiet", "--pinentry-mode", "loopback",
                                  "--passphrase", "wrong", "--decrypt"], input=body, capture_output=True)
            self.assertNotEqual(bad.returncode, 0)
            # The panel's own download never carries a key.
            with zipfile.ZipFile(io.BytesIO(self.req("GET", "/api/backup")[1])) as z:
                self.assertFalse([n for n in z.namelist() if n.startswith("secrets/")])
            pb = json.loads(self.req("GET", "/api/settings")[1])["pc_backup"]
            self.assertTrue(pb["on"])
            self.assertIn("from 127.0.0.1", pb["last"])
            # The board lost its password (rebuilt from a plain zip): a clear refusal and a panel warning.
            config.PC_PASS.rename(conf / "pass.away")
            try:
                self.assertEqual(get(key)[0], 409)
                con = db.connect()
                try:
                    self.assertTrue([w for w in server.panel_warnings(con, True) if "no password" in w[1]])
                finally:
                    con.close()
            finally:
                (conf / "pass.away").rename(config.PC_PASS)
            # After the first copy, a new setup no longer shows the password; it makes a new key.
            r = json.loads(self.req("POST", "/api/pc-backup")[1])
            self.assertEqual(r["password"], "")
            # ...nor the next time: that setup cleared pc_last, but the password stays used
            r = json.loads(self.req("POST", "/api/pc-backup")[1])
            self.assertEqual(r["password"], "")
            # A board from before pc_pass_used: a copy taken (pc_last) counts as used, also after turning it off
            con = db.connect()
            try:
                con.execute("DELETE FROM settings WHERE key = 'pc_pass_used'")
                db.set_settings(con, {"pc_last": "2026-12-09 10:00 from 10.0.0.5"})
            finally:
                con.close()
            self.assertEqual(self.req("DELETE", "/api/pc-backup")[0], 200)
            for _ in range(2):
                r = json.loads(self.req("POST", "/api/pc-backup")[1])
                self.assertEqual(r["password"], "")
            script = r["script"]
            key = re.search(r'^KEY = "([^"]+)"', script, re.M)[1]
            self.assertEqual(get(key, "/api/backup/recover.sh")[1], (config.APP_DIR / "deploy" / "recover.sh").read_bytes())
            self.assertEqual(get(key1, "/api/backup/recover.sh")[0], 401)
            for path in ("/api/settings", "/api/display"):
                self.assertNotIn(b"pc_key_hash", self.req("GET", path)[1])
            # Optional: the office PC's address. The key then works only from there.
            self.assertEqual(self.req("PUT", "/api/pc-backup", {"allow": "not an address"})[0], 400)
            self.assertEqual(self.req("PUT", "/api/pc-backup", {"allow": "10.9.9.9"})[0], 200)
            self.assertEqual(get(key, "/api/backup/recover.sh")[0], 403)
            self.assertEqual(json.loads(self.req("GET", "/api/settings")[1])["pc_backup"]["allow"], "10.9.9.9")
            self.assertEqual(self.req("PUT", "/api/pc-backup", {"allow": "127.0.0.1"})[0], 200)
            self.assertEqual(get(key, "/api/backup/recover.sh")[0], 200)
            self.assertEqual(self.req("PUT", "/api/pc-backup", {"allow": ""})[0], 200)
            # Editors can't set it up (it shows the password), change or stop it.
            self.assertEqual(self.req("POST", "/api/users", {"username": "pctest", "password": "editor-pass", "role": "editor"})[0], 200)
            ed = anon()
            self.assertEqual(self.req("POST", "/api/login", {"username": "pctest", "password": "editor-pass"}, opener=ed)[0], 200)
            for method in ("POST", "PUT", "DELETE"):
                self.assertEqual(self.req(method, "/api/pc-backup", {}, opener=ed)[0], 403, method)

            # The PC's script: a whole copy, recover.sh beside it, one copy a day, old ones pruned.
            pcb = Path(TMP) / "pc46.py"
            pcb.write_text(script.split("<<'NB_PC_BACKUP_PY'\n", 1)[1].split("\nNB_PC_BACKUP_PY\n")[0], encoding="ascii")
            spec = importlib.util.spec_from_file_location("pc46", pcb)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            folder = Path(TMP) / "pc46-copies"
            mod.HOME = Path(TMP) / "pc46-home"
            mod.CONF = mod.HOME / "conf.json"
            mod.HOME.mkdir()
            mod.CONF.write_text(json.dumps({"board": self.base, "folder": str(folder), "keep": 2}))
            folder.mkdir()
            # 2099: once named by a board whose clock was wrong. File times, not names, say which is old.
            for d, t in (("2099-01-01", 50), ("2020-01-01", 100), ("2020-01-02", 200)):
                (folder / f"notice-board-backup-{d}.zip.gpg").write_bytes(b"old")
                os.utime(folder / f"notice-board-backup-{d}.zip.gpg", (t, t))
            # The copy is named by the PC's own date (2031 here), not the board's: a board clock that was ahead
            # once must not make an old copy the newest name, which recover.sh picks.
            real_time = mod.time
            mod.time = type("T", (), {n: staticmethod(getattr(time, n)) for n in ("time", "sleep", "monotonic", "localtime")})
            mod.time.strftime = staticmethod(lambda f, *a: "2031-01-01" if f == "%Y-%m-%d" else time.strftime(f, *a))
            try:
                self.assertEqual(mod.run(), 0)
            finally:
                mod.time = real_time
            copies = sorted(p.name for p in folder.glob("*.zip.gpg"))
            self.assertEqual(len(copies), 2)
            self.assertEqual(copies, ["notice-board-backup-2020-01-02.zip.gpg", "notice-board-backup-2031-01-01.zip.gpg"])
            self.assertNotIn("notice-board-backup-2099-01-01.zip.gpg", copies)
            self.assertTrue((folder / "recover.sh").is_file())
            self.assertIn("OK  notice-board-backup-", (folder / "backup-log.txt").read_text())
            self.assertEqual(mod.run(), 0)  # within the day: nothing downloaded
            self.assertEqual((folder / "backup-log.txt").read_text().count("OK  "), 1)
            self.assertFalse(list(folder.glob(".nb-tmp-*")))

            # Turned off: the key stops; the panel warns when the PC has taken no copy for 3 days.
            con = db.connect()
            try:
                db.set_settings(con, {"pc_last": "2020-01-01 10:00 from 10.0.0.9"})
                self.assertTrue([w for w in server.panel_warnings(con, True) if "office PC backup" in w[1]])
            finally:
                con.close()
            self.assertEqual(self.req("DELETE", "/api/pc-backup")[0], 200)
            self.assertEqual(get(key)[0], 401)
            self.assertFalse(json.loads(self.req("GET", "/api/settings")[1])["pc_backup"]["on"])
        finally:
            config.CONF_DIR, config.PC_PASS, config.WIFI_EXPORT = old
            users = {u["username"]: u for u in json.loads(self.req("GET", "/api/users")[1])["users"]}
            if "pctest" in users:
                self.req("DELETE", f"/api/users/{users['pctest']['id']}")

    def test_47_audit_fixes(self):
        # Fixes from the full audit of 2026-12-10.
        login = lambda: self.req("POST", "/api/login", {"password": "s3cret-pass"})  # noqa: E731
        login()
        # An empty database file is damaged, not "ok": after a power cut it would start empty and sweep all media.
        empty = Path(TMP) / "empty47.db"
        empty.write_bytes(b"")
        self.assertNotEqual(db.check_file(empty), "ok")

        # A damaged database goes into no backup: no download, and the USB stick keeps its good copies.
        usb = Path(TMP) / "usb47"
        usb.mkdir()
        for d in ("2020-01-01", "2020-01-02", "2020-01-03"):
            (usb / f"notice-board-backup-{d}.zip").write_bytes(b"good")
        real = db.check_file
        db.check_file = lambda path: "database disk image is malformed"
        try:
            st, body, _ = self.req("GET", "/api/backup")
            self.assertEqual(st, 500)
            self.assertIn(b"damaged", body)
            with self.assertRaises(server.ApiError):
                server.usb_backup(usb, keep=3)
            self.assertEqual(len(list(usb.glob("*.zip"))), 3)
        finally:
            db.check_file = real

        # A restore keeps the board's own backup keys: one turned off (a lost laptop) stays off.
        con = db.connect()
        db.set_settings(con, {"laptop_key_hash": "old-hash", "pc_allow": ""})
        con.close()
        zip_bytes = self.req("GET", "/api/backup")[1]
        con = db.connect()
        db.set_settings(con, {"laptop_key_hash": "", "pc_allow": "10.1.2.3"})
        con.close()
        self.assertEqual(self.req("POST", "/api/restore", raw=zip_bytes)[0], 200)
        con = db.connect()
        try:
            s = db.get_settings(con)
            self.assertEqual((s["laptop_key_hash"], s["pc_allow"]), ("", "10.1.2.3"))
            db.set_settings(con, {"pc_allow": ""})
        finally:
            con.close()
        login()  # a restore ends every session

        # Dates only in the forms the code compares as text.
        for bad in ("20261210", "2026-W50-4", "2026-12-10 10:00"):
            self.assertEqual(self.req("POST", "/api/items", {"kind": "notice", "title": "x", "starts_at": bad})[0], 400, bad)

        # Leavers: never more than half at once (one tap after the clock was set a year ahead).
        con = db.connect()
        try:
            con.execute("DELETE FROM cms_students")
            add = lambda n, age: con.execute("INSERT INTO cms_students(reg_no, card_hash, secret, enrolled_at) VALUES "  # noqa: E731
                                             "(?, ?, x'00', datetime('now', ?))", (f"BSSE-99047{n}", f"h47{n}", f"-{age} days"))
            add(1, 200), add(2, 200), add(3, 0)
            self.assertEqual(cms.forget_unused(con, 180), [])
            self.assertTrue([w for w in server.panel_warnings(con, True) if "removed nobody" in w[1]])  # staff are told
            add(4, 0)
            self.assertEqual(sorted(cms.forget_unused(con, 180)), ["BSSE-990471", "BSSE-990472"])
            self.assertEqual(cms.FORGET_HELD, 0)

            # A tap that was reading the CMS while staff cleared the tap cache (a card reported lost) is not cached.
            real_tap = cms._tap
            cms._tap = lambda con, h: (cms.RECENT.clear(), (200, {"reg_no": "x"}))[1]
            try:
                self.assertEqual(cms._cached_tap(con, "h47race")[0], 200)
                self.assertNotIn("h47race", cms.RECENT)
            finally:
                cms._tap = real_tap

            # Remove from a list: two roll numbers in one cell (a paste split on spaces only) are both found.
            con.execute("INSERT INTO cms_students(reg_no, card_hash, secret) VALUES ('BSSE-990475', 'h475', x'00')")
            r = json.loads(self.req("POST", "/api/cms/remove-list?name=a.csv",
                                    raw=b"BSSE-990473 BSSE-990475 BSSE-990479\nBSSE-990474 struck off\n")[1])
            self.assertEqual((r["reg_nos"], r["not_enrolled"]), (["BSSE-990473", "BSSE-990474", "BSSE-990475"], ["BSSE-990479"]))
        finally:
            con.execute("DELETE FROM cms_students")
            con.close()

        # Imports: a list over the limit is refused, not cut short; blank rows that only have borders don't count;
        # a broken file is a clear message, not a server error.
        rows = importer.read_table(("Title,Date\n" + "Exam,15/12/2026\n" * 600).encode(), "big.csv")
        self.assertEqual(len(rows), importer.MAX_ROWS + 2)
        self.assertEqual(importer.read_table(b"BSSE-990471\n,,\n,,\n", "a.csv"), [["BSSE-990471"]])
        # A gap after every entry: 300 entries are 600 lines, but all 300 are read
        items, errors = importer.to_items(importer.read_table(("Title,Date\n" + "Exam,15/12/2026\n,\n" * 300).encode(), "g.csv"), "event")
        self.assertEqual((len(items), errors), (300, []))
        # The same counselling row twice is one slot
        items, errors = importer.to_items([["Teacher", "Day", "From", "To"], ["Dr A", "Mon", "11:00", "12:00"],
                                           ["Dr A", "Mon", "11:00", "12:00"]], "counsel")
        self.assertEqual((len(items[0]["slots"]), errors), (1, []))
        # Exam dates only as YYYY-MM-DD: the display matches them as text
        paper = {"start": "09:00", "end": "12:00", "class": "BSSE-1", "paper": "Maths"}
        for bad in ("20261215", "2026-W50-4"):
            with self.assertRaisesRegex(ValueError, "date"):
                examsheet.validate([{**paper, "date": bad}])
        ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" ' \
             'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'

        def xlsx(sheet_rows):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("xl/workbook.xml", f'<workbook {ns}><sheets><sheet name="a" r:id="r1"/></sheets></workbook>')
                z.writestr("xl/_rels/workbook.xml.rels",
                           '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                           '<Relationship Id="r1" Target="worksheets/sheet1.xml"/></Relationships>')
                z.writestr("xl/worksheets/sheet1.xml", f"<worksheet {ns}><sheetData>{sheet_rows}</sheetData></worksheet>")
            return buf.getvalue()
        blank = "".join(f'<row><c r="A{n}" s="1"/></row>' for n in range(2, 700))
        self.assertEqual(importer.read_table(xlsx('<row><c r="A1" t="inlineStr"><is><t>BSSE-990471</t></is></c></row>' + blank),
                                             "a.xlsx"), [["BSSE-990471"]])
        for bad in ('<row><c r="A1" t="s"><v>7</v></c></row>', '<row><c r="A1"><v>x</v></c></row>'):
            with self.assertRaisesRegex(ValueError, "Could not read"):
                importer.read_table(xlsx(bad), "a.xlsx")

        # Logging out (anyone can call it) changes nothing on the screens, so a loop can't make them refetch.
        n = server.change_n
        self.assertEqual(self.req("POST", "/api/logout", opener=urllib.request.build_opener())[0], 200)
        time.sleep(0.2)
        self.assertEqual(server.change_n, n)

        # Static files: no backslash in the name (on Windows x\..\..\config.py climbs out of the folder).
        c = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=10)
        c.request("GET", "/display/x\\..\\..\\config.py")
        self.assertEqual(c.getresponse().status, 404)
        c.request("GET", "/fonts/C:config.py")  # on Windows a drive letter starts a path of its own
        self.assertEqual(c.getresponse().status, 404)
        c.close()

        # Without DATA_DIR the keys sit in the app folder: they stay out of the plain zip.
        old = config.PC_PASS
        config.PC_PASS = config.APP_DIR / "pc-backup.pass"
        try:
            config.PC_PASS.write_text("demo-pass\n")
            self.assertNotIn("pc-backup.pass", [rel for _, rel in server.app_files()])
        finally:
            config.PC_PASS.unlink(missing_ok=True)
            config.PC_PASS = old

        # Phones: at most SIGNUP_MAX new sign-ups an hour from one address.
        server.SIGNUPS.clear()
        self.assertTrue(all(server.signup_allowed("203.0.113.9") for _ in range(server.SIGNUP_MAX)))
        self.assertFalse(server.signup_allowed("203.0.113.9"))
        self.assertTrue(server.signup_allowed("203.0.113.10"))
        # IPv6: one phone owns a whole /64, so a new address in it for each sign-up is still the same phone
        for n in range(server.SIGNUP_MAX):
            self.assertTrue(server.signup_allowed(f"2001:db8:1:2::{n + 1:x}"))
        self.assertFalse(server.signup_allowed("2001:db8:1:2:ffff::9"))
        self.assertTrue(server.signup_allowed("2001:db8:1:3::1"))
        self.assertTrue(server.signup_allowed("not-an-address"))
        server.SIGNUPS.clear()

        # Drive full: after a failed upload the board waits 6 hours before writing the whole zip again.
        # The oldest copy went before the upload, so a Drive that holds 7 copies but not 8 has room next time.
        conf = Path(TMP) / "rclone47.conf"
        conf.write_text("")
        calls = []
        drive = {f"notice-board-backup-2020-01-0{d}.zip": b"old" for d in range(1, 8)}
        fake = fake_drive(drive, [])

        def full(*args, timeout=300):
            if args[0] == "copyto" and args[1].endswith(".zip"):  # the student-card key still goes up
                calls.append("zip")
                raise OSError("quota exceeded")
            return fake(*args, timeout=timeout)
        old = config.CLOUD_CONF, server.rclone
        config.CLOUD_CONF, server.rclone = conf, full
        try:
            with self.assertRaises(OSError):
                server.cloud_backup()
            with self.assertRaisesRegex(OSError, "later|quota"):
                server.cloud_backup()
            self.assertEqual(calls, ["zip"])
            # One big temporary zip at a time: while the office PC copy is made, Drive waits
            server.CLOUD_STATUS["retry_at"] = 0
            with server.BIG_ZIP:
                with self.assertRaisesRegex(OSError, "office PC"):
                    server.cloud_backup()
            self.assertEqual(calls, ["zip"])
            self.assertEqual(sorted(n for n in drive if n.endswith(".zip")),
                             [f"notice-board-backup-2020-01-0{d}.zip" for d in range(2, 8)])
        finally:
            config.CLOUD_CONF, server.rclone = old
            server.CLOUD_STATUS.update(retry_at=0, error="")

        # USB: a failed copy (over 4 GB of media on a FAT32 stick) is not tried again every hour
        usb_calls = []

        def too_big(folder, keep=None):
            usb_calls.append(folder)
            raise OSError("File too large")
        old = server.find_usb_folder, server.usb_backup
        server.find_usb_folder, server.usb_backup = (lambda *a: Path(TMP) / "usb47"), too_big
        try:
            server.USB_STATUS.update(folder="", error="", retry_at=0)
            server.housekeeping()
            server.housekeeping()
            self.assertEqual(len(usb_calls), 1)
            self.assertIn("File too large", server.USB_STATUS["error"])  # still shown while it waits
        finally:
            server.find_usb_folder, server.usb_backup = old
            server.USB_STATUS.update(folder="", error="", retry_at=0)

    def test_48_drive_sign_in_app(self):
        # setup-cloud-backup.sh: the college's own Google sign-in app (rclone's shared one hits Google's limit) is
        # passed to rclone, kept for the next sign-in, and its secret is never shown. Stubs stand in for rclone
        # (it "signs in" through xdg-open and writes rclone.conf like the real one), Chromium and openssl.
        bash = find_bash()
        if not bash:
            self.skipTest("needs bash")
        root = Path(TMP) / "cloud48"
        stubs = root / "bin"
        stubs.mkdir(parents=True)
        stub = {
            "rclone": '''conf="$2"; shift 2
case "$1 $2 $3" in
  "config create nb-drive")
    printf '%s\\n' "$*" >> "$NB_DIR/rclone-calls"
    xdg-open "https://accounts.example/sign-in"
    sleep 1
    { echo "[nb-drive]"; echo "type = drive"; for a in "${@:5}"; do echo "${a%%=*} = ${a#*=}"; done; } >> "$conf" ;;
  "config create nb-crypt")
    { echo "[nb-crypt]"; echo "type = crypt"; for a in "${@:5}"; do case "$a" in password=*) echo "password = ${a#*=}";; esac; done; } >> "$conf" ;;
  rcat*) cat >/dev/null ;;
esac
exit 0''',
            "chromium": "exec sleep 30", "openssl": "echo Pass0123456789", "sync": "exit 0"}
        for name, body in stub.items():
            (stubs / name).write_text(f"#!/bin/bash\n{body}\n", newline="\n")
            (stubs / name).chmod(0o755)
        script = (Path(config.APP_DIR) / "deploy" / "setup-cloud-backup.sh").as_posix()

        def run(nb, **extra):
            nb.mkdir(parents=True, exist_ok=True)
            env = {k: v for k, v in os.environ.items() if not k.startswith("NB_DRIVE_")}
            env.update(NB_DIR=nb.as_posix(), PATH=str(stubs) + os.pathsep + os.environ["PATH"], **extra)
            r = subprocess.run([bash, script], capture_output=True, text=True, env=env, timeout=120)
            calls = (nb / "rclone-calls").read_text().splitlines() if (nb / "rclone-calls").exists() else []
            return r, calls

        own = root / "own"
        r, calls = run(own, NB_DRIVE_CLIENT_ID="own-id.apps", NB_DRIVE_CLIENT_SECRET="s3cret-value")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("client_id=own-id.apps client_secret=s3cret-value", calls[-1])
        conf = (own / "rclone.conf").read_text()
        self.assertIn("client_id = own-id.apps", conf)
        self.assertIn("Pass0123456789", r.stdout)  # a new board: the encryption password is shown once
        self.assertNotIn("s3cret-value", r.stdout + r.stderr)
        # Signing in again without them keeps the app and the encryption password
        r, calls = run(own)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(calls), 2)
        self.assertIn("client_id=own-id.apps client_secret=s3cret-value", calls[-1])
        self.assertNotIn("Pass0123456789", r.stdout)
        self.assertIn("password = Pass0123456789", (own / "rclone.conf").read_text())
        # A new ID without its secret changes nothing (it never takes the old app's secret)
        before = (own / "rclone.conf").read_text()
        r, calls = run(own, NB_DRIVE_CLIENT_ID="other-id.apps")
        self.assertEqual(r.returncode, 1)
        self.assertIn("NB_DRIVE_CLIENT_SECRET is missing", r.stdout)
        self.assertEqual(len(calls), 2)
        self.assertEqual((own / "rclone.conf").read_text(), before)
        # Without an own app: rclone's built-in one, as before
        r, calls = run(root / "builtin")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("client_id", calls[-1])

    def test_49_health_alerts(self):
        # Health alerts: each report goes to the address in health-url: "OK" when all is well, the problems to
        # .../fail when not. No file, no report; never a non-web address. Power and heat come from vcgencmd's
        # "now" flags only, so an old under-voltage does not keep the alert on.
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from unittest import mock
        got = []

        class Fake(BaseHTTPRequestHandler):
            def do_POST(self):
                got.append((self.path, self.rfile.read(int(self.headers["Content-Length"])).decode()))
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass
        fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=fake.serve_forever, daemon=True).start()
        real_file, real_usb = config.HEALTH_URL_FILE, server.USB_STATUS["error"]
        config.HEALTH_URL_FILE = Path(TMP) / "health49" / "health-url"
        throttled = lambda value: mock.patch.object(server.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
            a, 0, stdout=f"throttled={value}\n"))
        try:
            self.assertIsNone(server.health_ping())  # off: nothing sent
            self.assertEqual(got, [])
            config.HEALTH_URL_FILE.parent.mkdir()
            config.HEALTH_URL_FILE.write_text(f"http://127.0.0.1:{fake.server_address[1]}/ping/abc\n")

            with mock.patch.object(server, "health_problems", lambda con: []):
                self.assertEqual(server.health_ping(), [])
            self.assertEqual(got.pop(), ("/ping/abc", "OK"))

            server.USB_STATUS["error"] = "No space left on device"
            with throttled("0x50005"):  # under-voltage and slowed down now (bits 0, 2), and since boot (16, 18)
                problems = server.health_ping()
            path, body = got.pop()
            self.assertEqual(path, "/ping/abc/fail")
            self.assertIn("USB backup failed: No space left on device", body)
            self.assertIn("too weak right now", body)
            self.assertIn("too hot", body)
            self.assertEqual(body, "\n".join(problems))
            con = db.connect()
            try:
                with throttled("0x50000"):  # since boot only: not a problem now
                    self.assertFalse([p for p in server.health_problems(con) if "power" in p or "hot" in p])
            finally:
                con.close()

            config.HEALTH_URL_FILE.write_text("file:///etc/passwd")
            with self.assertRaises(ValueError):
                server.health_ping()
            self.assertEqual(got, [])
        finally:
            config.HEALTH_URL_FILE, server.USB_STATUS["error"] = real_file, real_usb
            fake.shutdown()
            fake.server_close()

    def test_50_slack_deploy_messages(self):
        # pull-update.sh tells Slack what it installed: the address in slack-url, JSON {"text": ...}, Slack's
        # <...> escaped so a commit subject can't ping the channel. No file, no message; never another host;
        # a failed message never stops the update.
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import slack
        got = []

        class Fake(BaseHTTPRequestHandler):
            def do_POST(self):
                got.append((self.path, self.headers["Content-Type"],
                            json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass
        fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=fake.serve_forever, daemon=True).start()
        real_file, real_hooks = config.SLACK_URL_FILE, slack.HOOKS
        config.SLACK_URL_FILE = Path(TMP) / "slack50" / "slack-url"
        slack.HOOKS = f"http://127.0.0.1:{fake.server_address[1]}/"
        try:
            self.assertFalse(slack.post("x"))  # off: nothing sent
            config.SLACK_URL_FILE.parent.mkdir()
            config.SLACK_URL_FILE.write_text(slack.HOOKS + "services/T1/B2/abc\n")
            slack.deploy("installed a new version", "abc1234 Fix <!channel> & co")
            self.assertEqual(got.pop(), ("/services/T1/B2/abc", "application/json", {
                "text": ":white_check_mark: Notice board installed a new version: abc1234 Fix &lt;!channel&gt; &amp; co"}))
            slack.deploy("new version failed", "abc1234 x: it did not start, so the previous version runs")
            self.assertTrue(got.pop()[2]["text"].startswith(":x: Notice board new version failed: abc1234 x"))

            config.SLACK_URL_FILE.write_text("https://example.com/hook")
            with self.assertRaises(ValueError):
                slack.post("x")
            slack.deploy("installed a new version", "abc1234 x")  # logged, not raised
            self.assertEqual(got, [])
        finally:
            config.SLACK_URL_FILE, slack.HOOKS = real_file, real_hooks
            fake.shutdown()
            fake.server_close()


    def test_51_slack_board_messages(self):
        # The board tells Slack when the emergency alert or an emergency event goes on or off (not the first look,
        # not the alert's text), and sends a weekly report once a week from Monday 09:00. They go to slack-board-url
        # when it exists, else to slack-url.
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        got = []

        class Fake(BaseHTTPRequestHandler):
            def do_POST(self):
                got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))["text"]))
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})  # when run on its own
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=fake.serve_forever, daemon=True).start()
        conf = Path(TMP) / "slack51"
        conf.mkdir()
        real = config.SLACK_URL_FILE, config.SLACK_BOARD_URL_FILE, server.slack.HOOKS
        config.SLACK_URL_FILE, config.SLACK_BOARD_URL_FILE = conf / "slack-url", conf / "slack-board-url"
        server.slack.HOOKS = f"http://127.0.0.1:{fake.server_address[1]}/"
        config.SLACK_URL_FILE.write_text(server.slack.HOOKS + "deploys")
        sent = config.DATA_DIR / "slack-week"
        con = db.connect()
        nid = None
        try:
            last = []
            server.slack_emergency(con, last)
            self.assertEqual(got, [])  # the first look only notes the state
            self.req("PUT", "/api/settings", {"emergency": "Fire drill: leave by the east stairs"})
            server.slack_emergency(con, last)
            self.assertEqual(got.pop(), ("/deploys", ":rotating_light: Notice board: the full-screen emergency alert is on."))
            server.slack_emergency(con, last)
            self.assertEqual(got, [])  # no change, no message
            config.SLACK_BOARD_URL_FILE.write_text(server.slack.HOOKS + "board")
            nid = json.loads(self.req("POST", "/api/items", {"kind": "notice", "title": "Exam moved", "pinned": True})[1])["id"]
            self.req("PUT", "/api/settings", {"emergency": ""})
            server.slack_emergency(con, last)
            self.assertEqual(got, [("/board", "Notice board: the emergency alert is off again."),
                                   ("/board", ":pushpin: Notice board: an emergency event is on the screen.")])
            self.assertFalse(any("Fire drill" in text for _, text in got))
            got.clear()

            monday = lambda h: time.strptime(f"2026-12-07 {h:02d}:00", "%Y-%m-%d %H:%M")
            sent.unlink(missing_ok=True)
            server.slack_weekly(con, monday(8))
            self.assertEqual(got, [])  # not before 09:00
            server.slack_weekly(con, monday(9))
            path, text = got.pop()
            self.assertEqual(path, "/board")
            self.assertTrue(text.startswith("*Notice board: weekly report*"))
            self.assertIn("on screen: ", text)
            self.assertIn("Problems now: ", text)
            self.assertIn("Heat or power trouble: ", text)
            self.assertIn("Pi OS updates waiting: ", text)
            self.assertNotIn("Exam moved", text)
            self.assertEqual(sent.read_text(), "2026-W50")
            server.slack_weekly(con, time.strptime("2026-12-09 15:00", "%Y-%m-%d %H:%M"))
            self.assertEqual(got, [])  # once a week
        finally:
            if nid:
                self.req("DELETE", f"/api/items/{nid}")
            self.req("PUT", "/api/settings", {"emergency": ""})
            con.close()
            sent.unlink(missing_ok=True)
            config.SLACK_URL_FILE, config.SLACK_BOARD_URL_FILE, server.slack.HOOKS = real
            fake.shutdown()
            fake.server_close()

    def test_52_weekly_report_pi_lines(self):
        # Between two weekly reports the board notes the highest temperature and any heat or power trouble, and
        # keeps them over a server restart. A since-boot flag counts once per boot; a "now" flag every week.
        # The report also counts Pi OS updates waiting.
        d = Path(TMP) / "piweek52"
        d.mkdir()
        (d / "temp").write_text("61500\n")
        (d / "boot").write_text("boot-a\n")
        (d / "status").write_text("")
        (d / "lists").mkdir()
        (d / "lists" / "deb_trixie_InRelease").write_text("")
        names = "THERMAL", "BOOT_ID", "DPKG_STATUS", "APT_LISTS", "APT_UPGRADABLE", "throttled"
        real = {n: getattr(server, n) for n in names}
        flags = [0]
        server.THERMAL, server.BOOT_ID, server.DPKG_STATUS, server.APT_LISTS = (
            d / "temp", d / "boot", d / "status", d / "lists")
        server.APT_UPGRADABLE = [sys.executable, "-c", "print('Listing...'); "
                                 "print('a/trixie 2 arm64 [upgradable from: 1]'); print('b/trixie 2 all [upgradable from: 1]')"]
        server.throttled = lambda: flags[0]
        server.PI_WEEK.clear()
        server.pi_week_file().unlink(missing_ok=True)
        try:
            server.pi_sample()
            self.assertEqual(json.loads(server.pi_week_file().read_text())["temp"], 61)
            (d / "temp").write_text("59000\n")
            server.pi_sample()
            self.assertEqual(server.PI_WEEK["temp"], 61)  # the highest stays
            (d / "temp").write_text("75200\n")
            flags[0] = 0x50000  # since boot: under-voltage and slowed down
            server.pi_sample()
            server.PI_WEEK.clear()  # a server restart: read back from pi-week.json
            server.pi_sample()
            lines = server.pi_week_lines()
            self.assertIn("Highest temperature: 75 °C", lines[0])
            self.assertEqual(lines[1], "Heat or power trouble: under-voltage (power supply too weak), slowed down")
            self.assertTrue(lines[2].startswith("Pi OS updates waiting: 2 (package list from "), lines[2])
            self.assertIn("0 days ago", lines[2])

            server.pi_week_reset()  # the report was sent
            server.pi_sample()
            self.assertEqual(server.pi_week_lines()[1], "Heat or power trouble: none")  # counted already this boot
            flags[0] = 0x50008  # near the heat limit now
            server.pi_sample()
            self.assertEqual(server.pi_week_lines()[1], "Heat or power trouble: near the heat limit")
            server.pi_week_reset()
            (d / "boot").write_text("boot-b\n")  # after a reboot the since-boot flags count again
            flags[0] = 0x10000
            server.pi_sample()
            self.assertEqual(server.pi_week_lines()[1], "Heat or power trouble: under-voltage (power supply too weak)")

            server.APT_UPGRADABLE = ["no-such-apt-program"]
            self.assertEqual(server.pi_week_lines()[2], "Pi OS updates waiting: unknown")
        finally:
            for n, v in real.items():
                setattr(server, n, v)
            server.PI_WEEK.clear()
            server.pi_week_file().unlink(missing_ok=True)

    def test_53_powercut_inspect_over_stdin(self):
        # The pulled-plug test (tests/powercut.py --pi) checks the Pi's scratch board by piping powercut.py to
        # "python3 - inspect <folder>" over SSH: the same way here, against this suite's own data folder.
        src = Path(__file__).with_name("powercut.py").read_text(encoding="utf-8")
        r = subprocess.run([sys.executable, "-", "inspect", TMP], input=src, capture_output=True, text=True,
                           encoding="utf-8", cwd=tempfile.gettempdir(), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        seen = json.loads(r.stdout)
        self.assertEqual(seen["integrity"], "ok")
        con = sqlite3.connect(Path(TMP) / "app.db")
        try:
            notices = {str(i): t for i, t in con.execute("SELECT id, title FROM items WHERE kind = 'notice'")}
        finally:
            con.close()
        self.assertEqual(seen["notices"], notices)
        self.assertEqual(sorted(seen["files"]), sorted(p.name for p in (Path(TMP) / "media").iterdir()))
        self.assertIn(seen["tmp"], (True, False))

if __name__ == "__main__":
    unittest.main()
