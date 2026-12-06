"""Phone settings page, served by the Pi on the home Wi-Fi.

The QR code on the radar's MENU screen carries a per-device key, so only
someone standing at the radar can open the page. The browser keeps the key
in a cookie afterwards.
"""

import http.cookies
import json
import logging
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .. import config
from ..data import geocode
from ..themes import LCARS_PALETTES, THEMES
from .store import FILTER_KEYS, ValidationError

log = logging.getLogger(__name__)

PAGE = config.PKG_DIR / "settings" / "page.html"
FONTS = {"ObelMono-Regular.ttf", "ObelMono-Bold.ttf", "ObelMono-ExtraBold.ttf"}
MAX_BODY = 64 * 1024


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

    def meta(self):
        u = self.updater
        return {
            "version": config.read_version(),
            "ranges": config.RANGES_NM,
            "themes": [[k, t.name] for k, t in THEMES.items()],
            "lcars_palettes": [[k, t.name] for k, t in LCARS_PALETTES.items()],
            "filters": FILTER_KEYS,
            "update": {"status": u.status, "busy": u.busy, "latest": u.latest,
                       "available": u.update_available},
        }

    def apply(self, patch):
        """Validate, geocode a new address, save. Returns (changed, errors)."""
        patch = dict(patch)
        patch.pop("web_key", None)
        addr = patch.get("address")
        if addr is not None and "lat" not in patch:
            addr = str(addr).strip()
            if addr and addr != self.store.get("address"):
                try:
                    lat, lon, label = geocode.geocode(addr)
                except LookupError:
                    return [], {"address": "address not found"}
                except Exception as e:
                    return [], {"address": f"lookup failed ({e.__class__.__name__}); try again"}
                patch.update(lat=lat, lon=lon, location_label=label)
            elif not addr:
                patch.update(lat=None, lon=None, location_label="")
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
            return self._forbidden()
        if path == "/":
            cookie = f"k={self.app.store.web_key}; Path=/; Max-Age=31536000; SameSite=Strict"
            self._send(200, PAGE.read_text(encoding="utf-8"), "text/html; charset=utf-8",
                       {"Set-Cookie": cookie})
        elif path == "/api/settings":
            self._send(200, {"settings": self.app.store.snapshot(public=True),
                             "meta": self.app.meta()})
        elif path == "/api/status":
            self._send(200, {"ok": True, "meta": self.app.meta()})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._key_ok():
            return self._send(403, {"error": "forbidden"})
        path = urlparse(self.path).path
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
