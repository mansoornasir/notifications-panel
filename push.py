"""Web push: notices sent to students' phones as notifications, free and with no message limit.

Students open the public page (/push/ on config.PUSH_PORT, behind PUSH_URL) and allow notifications; their
browser gives us a subscription: a URL at Google's, Mozilla's, Apple's or Microsoft's push service plus two keys.
To send, the board encrypts the message for each phone (RFC 8291) and signs a token proving it is this board
(VAPID, RFC 8292). Needs python3-cryptography, like the student cards; without it the feature reports itself off.

The VAPID key is kept in the database settings, so backups carry it: a new key would silently cut off every
phone that subscribed with the old one."""
import base64
import json
import os
import struct
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import config
import db

# Push services of the browsers students use. A subscription is sent to us by anyone on the internet, so the
# board only ever posts to these hosts (anything else could make the Pi reach into the campus network).
HOSTS = ("fcm.googleapis.com", "web.push.apple.com")
HOST_SUFFIXES = (".push.services.mozilla.com", ".notify.windows.com")
MAX_SUBS = 20000      # about every student of the college, with room for second phones
MAX_PAYLOAD = 3000    # bytes of JSON; push services take about 4 KB after encryption
TTL = 3 * 24 * 3600   # a phone that is off for longer misses the message
WORKERS = 16
TIMEOUT = 10
SEND_LOCK = threading.Lock()
STATUS = {"running": False, "item": None, "sent": 0, "gone": 0, "failed": 0, "total": 0, "at": ""}


def available():
    try:
        from cryptography.hazmat.primitives.asymmetric import ec  # noqa: F401
        return True
    except ImportError:
        return False


def enabled():
    return bool(config.PUSH_PORT) and available()


def b64e(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def endpoint_ok(url):
    try:
        u = urlparse(url)
        host = (u.hostname or "").lower()
        port = u.port
    except ValueError:
        return False
    return (u.scheme == "https" and port in (None, 443) and not u.username and not u.password
            and (host in HOSTS or host.endswith(HOST_SUFFIXES)))


def _point(raw):
    from cryptography.hazmat.primitives.asymmetric import ec
    return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)


def _raw_public(key):
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    return key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def clean_subscription(data):
    """A browser's PushSubscription.toJSON() -> (endpoint, p256dh, auth), or ValueError."""
    keys = data.get("keys") if isinstance(data, dict) else None
    endpoint = data.get("endpoint") if isinstance(data, dict) else None
    if not (isinstance(endpoint, str) and len(endpoint) <= 1000 and endpoint_ok(endpoint) and isinstance(keys, dict)):
        raise ValueError("This browser's push service is not supported.")
    p256dh, auth = keys.get("p256dh"), keys.get("auth")
    if not (isinstance(p256dh, str) and isinstance(auth, str) and len(p256dh) < 100 and len(auth) < 40):
        raise ValueError("Bad subscription keys")
    try:
        if len(b64d(auth)) != 16:
            raise ValueError
        _point(b64d(p256dh))  # a valid P-256 point, or the browser sent junk
    except (ValueError, TypeError):
        raise ValueError("Bad subscription keys")
    return endpoint, p256dh, auth


def _hkdf(salt, ikm, info, length):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(plain, p256dh, auth, server_key=None, salt=None):
    """RFC 8291 message encryption (aes128gcm, one record). server_key and salt are fixed only by the self-check."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    ua_pub, auth = b64d(p256dh), b64d(auth)
    server_key = server_key or ec.generate_private_key(ec.SECP256R1())
    as_pub = _raw_public(server_key)
    secret = server_key.exchange(ec.ECDH(), _point(ua_pub))
    ikm = _hkdf(auth, secret, b"WebPush: info\0" + ua_pub + as_pub, 32)
    salt = salt or os.urandom(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\0", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\0", 12)
    return salt + struct.pack(">IB", 4096, len(as_pub)) + as_pub + AESGCM(cek).encrypt(nonce, plain + b"\x02", None)


def vapid_key(con):
    """This board's signing key, made on first use and kept in the settings (so in every backup)."""
    from cryptography.hazmat.primitives.asymmetric import ec
    row = con.execute("SELECT value FROM settings WHERE key = 'push_vapid'").fetchone()
    if row and row[0]:
        return ec.derive_private_key(int.from_bytes(b64d(row[0]), "big"), ec.SECP256R1())
    key = ec.generate_private_key(ec.SECP256R1())
    raw = b64e(key.private_numbers().private_value.to_bytes(32, "big"))
    con.execute("INSERT INTO settings(key, value) VALUES ('push_vapid', ?) ON CONFLICT(key) DO NOTHING", (raw,))
    return vapid_key(con)  # another request may have made one first: everyone uses the stored key


def public_key(con):
    return b64e(_raw_public(vapid_key(con)))


def vapid_header(endpoint, key):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    u = urlparse(endpoint)
    head = b64e(json.dumps({"typ": "JWT", "alg": "ES256"}).encode())
    claims = b64e(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600,
                              "sub": config.PUSH_URL}).encode())  # Apple refuses a localhost or missing sub
    r, s = decode_dss_signature(key.sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
    sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")  # JWT wants raw r||s, not DER
    return f"vapid t={head}.{claims}.{b64e(sig)}, k={b64e(_raw_public(key))}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # a push service never redirects; following one could lead off the allowed hosts


OPENER = urllib.request.build_opener(_NoRedirect)


def send_one(sub, body, key, urgent):
    """Post one message. Returns 'sent', 'gone' (the phone unsubscribed: forget it), 'failed' (refused this
    phone's message) or 'error' (the network or the push service is down: says nothing about the phone)."""
    endpoint, p256dh, auth = sub
    if not endpoint_ok(endpoint):  # also re-checked here: a restored backup could carry any address
        return "gone"
    try:
        data = encrypt(body, p256dh, auth)
    except (ValueError, TypeError):
        return "gone"
    req = urllib.request.Request(endpoint, data=data, method="POST", headers={
        "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": str(TTL),
        "Urgency": "high" if urgent else "normal", "Authorization": vapid_header(endpoint, key)})
    try:
        with OPENER.open(req, timeout=TIMEOUT) as r:
            return "sent" if 200 <= r.status < 300 else "error"
    except urllib.error.HTTPError as e:
        return "gone" if e.code in (404, 410) else "error" if e.code == 429 or e.code >= 500 else "failed"
    except (OSError, ValueError):
        return "error"


def item_text(item):
    """A notice's text for phones and card taps: its key facts (notice card or poster) and then its body."""
    if item.get("kind") == "blood":
        return "\n".join(filter(None, [item.get("title"), "Hospital: " + item.get("location", ""), "Contact: " + item.get("body", "")]))
    f = item.get("facts") or {}
    deadline = item["event_date"][:10] if item.get("event_date") and item.get("kind") in ("notice", "media") else ""
    lines = [f.get("who") and "For: " + f["who"], *("• " + p for p in f.get("points") or []),
             f.get("action") and "What to do: " + f["action"], deadline and "Last date: " + deadline,
             f.get("contact") and "Contact: " + f["contact"], (item.get("body") or "").replace("**", "")]
    return "\n".join(filter(None, lines))


def payload(item, settings):
    """The notification: title and text, cut to fit the push services' size limit (Urdu is 2-3 bytes a letter)."""
    title = ("Blood needed: " + item["category"] if item["kind"] == "blood"
             else item.get("title") or settings.get("name") or "Notice").strip()
    text = item_text(item)
    if item["kind"] in ("event", "calendar", "countdown") and item.get("event_date"):
        text = " · ".join(filter(None, [item["event_date"].replace("T", " "), item.get("location"), text]))
    msg = {"title": title[:200], "body": text, "tag": f"item-{item['id']}", "url": "/push/"}
    while len(json.dumps(msg, ensure_ascii=False).encode()) > MAX_PAYLOAD:
        msg["body"] = msg["body"][:max(0, len(msg["body"]) - 100 - len(msg["body"]) // 10)].rstrip() + "…"
    return json.dumps(msg, ensure_ascii=False).encode()


def subscriber_count(con):
    return con.execute("SELECT COUNT(*) FROM push_subs").fetchone()[0]


def send_all(item, settings, user):
    """Send one item to every subscribed phone, in the background. Returns False if a send is already running."""
    if not SEND_LOCK.acquire(blocking=False):
        return False
    STATUS.update(running=True, item=item["id"], sent=0, gone=0, failed=0, total=0, at=time.strftime("%Y-%m-%d %H:%M"))
    threading.Thread(target=_send_all, args=(item, settings, user), daemon=True).start()
    return True


def _send_all(item, settings, user):
    con = db.connect()
    try:
        key = vapid_key(con)
        body = payload(item, settings)
        subs = con.execute("SELECT endpoint, p256dh, auth FROM push_subs").fetchall()
        STATUS["total"] = len(subs)
        gone, failed, sent = [], [], []
        with ThreadPoolExecutor(WORKERS) as pool:
            for sub, result in zip(subs, pool.map(lambda s: send_one(tuple(s), body, key, item["priority"] == "urgent"), subs)):
                STATUS["failed" if result == "error" else result] += 1
                {"gone": gone, "failed": failed, "sent": sent}.get(result, []).append(sub[0])
        con.execute("BEGIN IMMEDIATE")
        con.executemany("DELETE FROM push_subs WHERE endpoint = ?", [(e,) for e in gone])
        # A phone refused 5 sends in a row is dropped too, but only counted when others in the same send got
        # through: if none did, the board's internet or clock is at fault, and that must not wipe every phone.
        if STATUS["sent"]:
            con.executemany("UPDATE push_subs SET fails = fails + 1 WHERE endpoint = ?", [(e,) for e in failed])
            con.execute("DELETE FROM push_subs WHERE fails >= 5")
        con.executemany("UPDATE push_subs SET fails = 0 WHERE endpoint = ?", [(e,) for e in sent])
        con.execute("UPDATE items SET pushed_at = ?, pushed_n = ? WHERE id = ?",
                    (STATUS["at"], STATUS["sent"], item["id"]))
        con.execute("COMMIT")
        db.log(con, user, "sent to phones",
               f"{item.get('title') or item['kind']}: {STATUS['sent']} sent, {STATUS['failed']} failed, {STATUS['gone']} unsubscribed")
    except Exception:
        if con.in_transaction:
            con.execute("ROLLBACK")
        import traceback
        traceback.print_exc()
    finally:
        con.close()
        STATUS["running"] = False
        SEND_LOCK.release()


def subscribe(con, data, allowed=lambda: True):
    """allowed(): asked only for a new phone (server.signup_allowed); False raises PermissionError."""
    endpoint, p256dh, auth = clean_subscription(data)
    known = con.execute("SELECT 1 FROM push_subs WHERE endpoint = ?", (endpoint,)).fetchone()
    if not known and subscriber_count(con) >= MAX_SUBS:
        raise OverflowError
    if not known and not allowed():
        raise PermissionError
    con.execute("INSERT INTO push_subs(endpoint, p256dh, auth) VALUES (?, ?, ?) ON CONFLICT(endpoint) "
                "DO UPDATE SET p256dh = excluded.p256dh, auth = excluded.auth, fails = 0", (endpoint, p256dh, auth))


def unsubscribe(con, endpoint):
    con.execute("DELETE FROM push_subs WHERE endpoint = ?", (str(endpoint)[:1000],))
