"""Self-check: run with  python -m unittest discover -s tests  (uses a temp data dir, port chosen by OS)."""
import http.cookiejar
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="nb-test-")
os.environ["DATA_DIR"] = TMP
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
import db  # noqa: E402
import server  # noqa: E402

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

    def test_1_pure_helpers(self):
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

    def test_2_full_flow(self):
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

    def test_3_pdf_pages(self):
        if not shutil.which(config.PDFTOPPM) and not os.path.isfile(config.PDFTOPPM):
            self.skipTest("pdftoppm not installed")
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})
        self.req("POST", "/api/login", {"password": "s3cret-pass"})
        st, body, _ = self.req("POST", "/api/upload?name=doc.pdf", raw=PDF)
        self.assertEqual(st, 200, body)
        self.assertEqual(len(json.loads(body)["files"]), 2)

    def test_4_sweep_after_crash(self):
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

    def test_5_display_skips_missing_files_and_backup_zip(self):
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

    def test_6_recovery_keeps_content_and_media(self):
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

    def test_7_health_and_sleep_hours(self):
        self.req("POST", "/api/setup", {"password": "s3cret-pass"})  # test 6 left a fresh database
        self.assertEqual(self.req("POST", "/api/login", {"password": "s3cret-pass"})[0], 200)
        self.assertEqual(self.req("GET", "/api/health")[0], 200)
        self.req("POST", "/api/items", {"kind": "ticker", "title": "t"})  # gives the clock check a reference
        self.assertEqual(self.req("PUT", "/api/settings", {"sleep_from": "25:00", "sleep_until": "07:00"})[0], 400)
        screen = lambda: json.loads(self.req("GET", "/api/screen")[1])["on"]  # noqa: E731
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

    def test_8_restore_from_backup(self):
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
        st, body, _ = self.req("GET", "/api/items")  # still logged in with the new session cookie
        self.assertEqual(st, 200)
        self.assertEqual(sorted(i["title"] for i in json.loads(body)["items"]), before)
        self.assertTrue((config.MEDIA_DIR / png).is_file())
        self.assertEqual(list(config.TMP_DIR.iterdir()), [])
        self.assertEqual(db.check_file(config.DB_PATH), "ok")


if __name__ == "__main__":
    unittest.main()
