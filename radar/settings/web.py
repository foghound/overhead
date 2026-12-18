"""Phone settings page, served by the Pi on the home Wi-Fi.

The QR code on the radar's MENU screen carries a per-device key, so only
someone standing at the radar can open the page. The browser keeps the key
in a cookie afterwards.

A computer can't scan the QR code, so PHONE SETUP also shows a short code
(Pairing): typing it on the page's address gets that browser the same
cookie. A code works once, for 10 minutes, and stops after 5 wrong tries.
"""

import http.cookies
import json
import logging
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .. import config
from ..data import geocode
from ..greeting import HOLIDAYS
from ..themes import LCARS_PALETTES, THEMES
from .store import FILTER_KEYS, ValidationError

log = logging.getLogger(__name__)

PAGE = config.PKG_DIR / "settings" / "page.html"
FONTS = {"ObelMono-Regular.ttf", "ObelMono-Bold.ttf", "ObelMono-ExtraBold.ttf"}
MAX_BODY = 64 * 1024
COOKIE_MAX_AGE = 31536000

# Pairing codes: no 0/O, 1/I/L, 2/Z, 5/S or 8/B, so they're easy to read and type.
PAIR_ALPHABET = "ACDEFGHJKMNPQRTUVWXY34679"
PAIR_LEN = 6
PAIR_TTL_S = 600
PAIR_TRIES = 5
PAIR_FAIL_DELAY_S = 1.0


def normalize_code(text):
    """'k7m-4qx ' -> 'K7M4QX'."""
    return "".join(ch for ch in str(text or "").upper() if ch.isascii() and ch.isalnum())


class Pairing:
    """The short code the radar shows under PHONE SETUP for computers."""

    def __init__(self, clock=time.monotonic):
        self._lock = threading.Lock()
        self._clock = clock
        self.code = None
        self.expires = 0.0
        self.tries = 0

    def current(self):
        """The code to show, made when needed. Called while PHONE SETUP is on screen."""
        with self._lock:
            now = self._clock()
            if self.code is None or now >= self.expires:
                self.code = "".join(secrets.choice(PAIR_ALPHABET) for _ in range(PAIR_LEN))
                self.expires = now + PAIR_TTL_S
                self.tries = 0
            return self.code

    def check(self, text):
        """True once for the right code; a used, expired or over-guessed code is gone."""
        guess = normalize_code(text).encode()
        with self._lock:
            if self.code is None or self._clock() >= self.expires:
                return False
            if secrets.compare_digest(guess, self.code.encode()):
                self.code = None
                return True
            self.tries += 1
            if self.tries >= PAIR_TRIES:
                log.warning("settings page: %d wrong codes; that code no longer works", self.tries)
                self.code = None
            return False


PAIR_PAGE = """<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>Overhead</title>
<style>
@font-face{font-family:Obel;src:url(/fonts/ObelMono-Bold.ttf)}
body{background:#0B0E10;color:#3DFF9A;font:16px Obel,monospace;letter-spacing:.06em;
 max-width:440px;margin:0 auto;padding:40px 24px}
h1{font-size:22px;margin:0 0 18px}
p{color:#8FA3AD;line-height:1.6;margin:0 0 22px}
input{font:30px Obel,monospace;letter-spacing:.3em;width:100%;box-sizing:border-box;
 padding:12px 14px;background:#000;color:#3DFF9A;border:2px solid #2A3A40;
 text-transform:uppercase;outline:none}
input:focus{border-color:#3DFF9A}
button{margin-top:14px;font:18px Obel,monospace;letter-spacing:.1em;padding:12px 26px;
 background:#13251C;color:#3DFF9A;border:2px solid #3DFF9A;cursor:pointer}
#err{color:#FF6B6B;min-height:3em;margin-top:16px;line-height:1.5}
</style></head><body>
<h1>OVERHEAD SETTINGS</h1>
<p>ON THE RADAR, OPEN PHONE SETUP (UNDER MENU, OR SETUP) AND TYPE THE ACCESS CODE SHOWN THERE.</p>
<form id=f><input id=c autocomplete=off autocapitalize=characters spellcheck=false
 maxlength=9 placeholder="XXX XXX" aria-label="Code from the radar" autofocus>
<button>EXEC</button><div id=err role=alert></div></form>
<script>
document.getElementById("f").addEventListener("submit", async e => {
  e.preventDefault();
  const err = document.getElementById("err");
  err.textContent = "CHECKING . . .";
  try {
    const r = await fetch("/api/pair", {method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({code: document.getElementById("c").value})});
    if (r.ok) return location.replace("/");
    err.textContent = "WRONG OR EXPIRED CODE. CHECK THE RADAR FOR THE CURRENT ONE.";
  } catch (x) {
    err.textContent = "CAN'T REACH THE RADAR. CHECK THE WI-FI AND TRY AGAIN.";
  }
});
</script></body></html>
"""


def local_ip():
    """This machine's LAN address (no packets are sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        return None if ip.startswith("127.") else ip
    except OSError:
        return None
    finally:
        s.close()


class SettingsServer:
    def __init__(self, store, updater, port=config.WEB_PORT, on_change=None):
        self.store, self.updater, self.port = store, updater, port
        self.on_change = on_change or (lambda changed: None)
        self.httpd = None
        self.pairing = Pairing()

    def start(self):
        handler = type("Handler", (_Handler,), {"app": self})
        try:
            self.httpd = ThreadingHTTPServer(("0.0.0.0", self.port), handler)
        except OSError as e:
            log.warning("settings page not started on port %s: %s", self.port, e)
            return False
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name="web").start()
        log.info("settings page on port %s", self.port)
        return True

    def url(self):
        ip = local_ip()
        if not ip or not self.httpd:
            return None, None
        port = "" if self.port == 80 else f":{self.port}"
        return f"http://{ip}{port}/?k={self.store.web_key}", f"{ip}{port}"

    def pair_code(self):
        """'K7M 4QX' for the radar's PHONE SETUP screen ('' if the page isn't running)."""
        if not self.httpd:
            return ""
        c = self.pairing.current()
        return f"{c[:3]} {c[3:]}"

    def meta(self):
        u = self.updater
        return {
            "version": config.read_version(),
            "ranges": config.RANGES_NM,
            "themes": [[k, t.name] for k, t in THEMES.items()],
            "lcars_palettes": [[k, t.name] for k, t in LCARS_PALETTES.items()],
            "filters": FILTER_KEYS,
            "holidays": [[hid, label] for hid, label, _ in HOLIDAYS],
            "update": {"status": u.status, "busy": u.busy, "latest": u.latest,
                       "available": u.update_available},
        }

    def apply(self, patch):
        """Validate, geocode a new address, save. Returns (changed, errors)."""
        patch = dict(patch)
        patch.pop("web_key", None)
        patch.pop("seen_version", None)   # the radar keeps that one itself
        addr = patch.get("address")
        if addr is not None and "lat" not in patch:
            addr = str(addr).strip()
            if addr and addr != self.store.get("address"):
                try:
                    place = geocode.geocode(addr)
                except LookupError:
                    return [], {"address": "address not found"}
                except Exception as e:
                    return [], {"address": f"lookup failed ({e.__class__.__name__}); try again"}
                patch.update(lat=place.lat, lon=place.lon, location_label=place.label,
                             **geocode.where(place))
            elif not addr:
                patch.update(lat=None, lon=None, location_label="", holiday_state="")
        try:
            changed = self.store.update(patch)
        except ValidationError as e:
            return [], e.errors
        if changed:
            self.on_change(changed)
        return changed, {}


class _Handler(BaseHTTPRequestHandler):
    app = None
    server_version = "overhead"

    def log_message(self, fmt, *args):
        log.debug("web: " + fmt, *args)

    # -- helpers
    def _key_ok(self):
        want = self.app.store.web_key
        q = parse_qs(urlparse(self.path).query).get("k", [""])[0]
        if q and secrets.compare_digest(q, want):
            return True
        hdr = self.headers.get("X-Key", "")
        if hdr and secrets.compare_digest(hdr, want):
            return True
        c = http.cookies.SimpleCookie(self.headers.get("Cookie", ""))
        return "k" in c and secrets.compare_digest(c["k"].value, want)

    def _send(self, code, body, ctype="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _forbidden(self):
        self._send(403, "<!doctype html><meta name=viewport content='width=device-width'>"
                        "<body style='background:#0B0E10;color:#3DFF9A;font:16px monospace;"
                        "padding:24px'>SCAN THE QR CODE ON THE RADAR'S MENU SCREEN.</body>",
                   "text/html; charset=utf-8")

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("body too large")
        return json.loads(self.rfile.read(n) or b"{}")

    # -- routes
    def do_GET(self):
        path = urlparse(self.path).path
        if path.startswith("/fonts/"):
            name = path.rsplit("/", 1)[-1]
            if name in FONTS:
                self._send(200, (config.FONT_DIR / name).read_bytes(), "font/ttf",
                           {"Cache-Control": "max-age=86400"})
            else:
                self._send(404, {"error": "not found"})
            return
        if not self._key_ok():
            if path == "/":   # a computer (no QR code): ask for the code on the radar
                return self._send(200, PAIR_PAGE, "text/html; charset=utf-8")
            return self._forbidden()
        if path == "/":
            self._send(200, PAGE.read_text(encoding="utf-8"), "text/html; charset=utf-8",
                       {"Set-Cookie": self._cookie()})
        elif path == "/api/settings":
            self._send(200, {"settings": self.app.store.snapshot(public=True),
                             "meta": self.app.meta()})
        elif path == "/api/status":
            self._send(200, {"ok": True, "meta": self.app.meta()})
        else:
            self._send(404, {"error": "not found"})

    def _cookie(self):
        return (f"k={self.app.store.web_key}; Path=/; Max-Age={COOKIE_MAX_AGE}; "
                "SameSite=Strict; HttpOnly")

    def _pair(self):
        try:
            body = self._body()
        except ValueError as e:
            return self._send(400, {"error": str(e)})
        code = body.get("code") if isinstance(body, dict) else None
        if self.app.pairing.check(code):
            log.info("settings page: a browser at %s paired with the code", self.client_address[0])
            return self._send(200, {"ok": True}, extra={"Set-Cookie": self._cookie()})
        time.sleep(PAIR_FAIL_DELAY_S)   # slows down guessing
        self._send(403, {"ok": False, "error": "wrong or expired code"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/pair":
            return self._pair()
        if not self._key_ok():
            return self._send(403, {"error": "forbidden"})
        try:
            body = self._body()
        except ValueError as e:
            return self._send(400, {"error": str(e)})
        if path == "/api/settings":
            changed, errors = self.app.apply(body if isinstance(body, dict) else {})
            self._send(200 if not errors else 422,
                       {"ok": not errors, "changed": changed, "errors": errors,
                        "settings": self.app.store.snapshot(public=True),
                        "meta": self.app.meta()})
        elif path in ("/api/update/check", "/api/update/install", "/api/update/rollback"):
            action = path.rsplit("/", 1)[-1]
            started = getattr(self.app.updater, action)()
            self._send(200, {"ok": started, "meta": self.app.meta()})
        else:
            self._send(404, {"error": "not found"})
