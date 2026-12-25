"""Overhead radar: app loop, screen states, touch input."""

import argparse
import dataclasses
import datetime as dt
import logging
import math
import os
import sys
import threading
import time

from . import config, greeting, model, power
from .clock import ClockSync
from .data import board as airport_board
from .data.routes import RouteCache
from .flyover import Flyover
from .layouts.base import BootView, View, animate_dots, dots
from .net.wifi import FakeBackend, WifiManager
from .sdnotify import notify
from .settings.store import Store
from .setup_ui import STEPS, STYLE_NOTES, SetupUI
from .skywords import SkyWords
from .settings.web import SettingsServer
from .updater import RESTART_EXIT_CODE, Updater, parse_version
from .wifi_ui import WifiUI

log = logging.getLogger("radar")

W, H = config.SCREEN_W, config.SCREEN_H
FPS_ANIM, FPS_IDLE = 15, 5
PINCH_STEP = 1.3          # fingers spread or close this much: one range step
STUCK_FINGER_S = 3.0      # a finger silent this long is assumed lifted
DEMO_CYCLE_S = 30         # --demo swaps radar and weather this often, to see it work
DEMO_FLYOVER_S = 60       # --demo talks about planes and weather this often
WX_STALE_S = 20 * 60      # a radar picture older than this is out of date
APPLY_SHOW_S = 0.6        # a setting that rebuilds the screen shows . . . this long first
SWIPE_PX = 40             # a finger that slides further isn't a tap
LOST_CLOSE_S = 60          # close the detail panel this long after a plane vanishes
BOOT_MIN_S, BOOT_MAX_S = 4.0, 14.0
FADE_S = 0.5
STATES = ("boot", "flight", "aircraft", "aircraft2", "airport", "airport2", "weather", "conditions", "menu", "phone",
          "about", "wifi", "wifi_entry", "power", "shutdown", "setup", "setup_address",
          "setup_look", "guide1", "guide2", "guide3", "guide4", "startover", "setup_mode",
          "reset")
SETUP_STATES = {"setup": ("name", 0), "setup_address": ("address", 0), "setup_look": ("look", 0),
                "guide1": ("guide", 0), "guide2": ("guide", 1), "guide3": ("guide", 2),
                "guide4": ("guide", 3)}
STARTOVER_STATES = {"startover": "choose", "setup_mode": "on", "reset": "reset"}
WIFI_LOST_S = 45          # Wi-Fi down this long -> show the Wi-Fi setup page
FORGET_CONFIRM_S = 4
SHUTDOWN_DELAY_S = 2.0    # show "SHUTTING DOWN" this long before powering off
CLOCK_WAIT_S = 8          # boot screen waits this long for the real time before greeting
HEALTHY_AFTER_S = 90      # running this long after a start means an update worked
WATCHDOG_PING_S = 10      # systemd kills us after 60 s without a ping


class App:
    def __init__(self, args):
        self.args = args
        self.demo = args.demo
        self.store = Store()
        self.updater = Updater()
        if self.demo:
            from .data.airports import SampleAirports
            from .data.sample import SampleFeed, SampleRoutes, SampleWeather
            self.airports = SampleAirports()
            self.feed = SampleFeed(self.store, moving=not args.screenshot)
            self.weather = SampleWeather(self.store)
            self.routes = SampleRoutes()
        else:
            from .data.aircraft import AircraftFeed
            from .data.airports import AirportCache
            from .data.weather import WeatherFeed
            self.airports = AirportCache()
            self.feed = AircraftFeed(self.store)
            self.weather = WeatherFeed(self.store)
            self.routes = RouteCache()
        self.web = SettingsServer(self.store, self.updater, on_change=self.on_settings_changed)
        self.wifi = WifiManager(FakeBackend() if self.demo else None)
        if self.demo and getattr(args, "no_wifi", False):
            self.wifi.backend.drop()   # start offline, to try the Wi-Fi steps
        self.wifi_ui = WifiUI()
        self.wifi_prev = "flight"
        self.wifi_dismissed_for = None   # outage the user chose to close the page for
        self.wifi_ok_since = None
        self.forget_pending = (None, 0.0)
        self.power_prev = "flight"
        self.power_msg = ""
        self.shutdown_at = None
        self.wifi_lost_s = 6 if self.demo else WIFI_LOST_S
        self.power = power.PowerManager()
        self.clock = ClockSync(assume_synced=self.demo or bool(args.screenshot))
        self._boot_greeting = None   # (text, seconds into boot) once chosen
        self._boot_synced = self.clock.synced
        self.screen = "boot"
        self.after_boot = "flight"
        self.panel = None
        self.panel_page = 0          # aircraft panel page, airport panel tab
        self.menu_page = None        # None | "phone" (QR code)
        self.selected_hex = None
        self.selected_airport = None  # code of the airport panel's airport
        self.last_track = None
        self.lost_since = None
        self.pressed = (None, 0.0)
        self.boot_start = time.monotonic()
        self.boot_wait_for_data = True
        self.boot_wifi_at = None   # seconds into the boot when the Wi-Fi was up
        self.boot_fails = 0        # feed failures before then (they don't count)
        self.fade = 0.0
        self.fade_dir = 1          # +1 fading in, -1 fading out (boot -> radar)
        self.running = True
        self._settings_rev = -1
        self._settings = None
        self._header_key = None
        self._header = ""
        self._header_short = ""
        self._header_kind = ""
        often = (DEMO_FLYOVER_S, DEMO_FLYOVER_S) if self.demo else ()
        self.flyover, self.skywords = Flyover(*often), SkyWords(*often)
        self.updated_mono = self.note_version()   # when an update first ran, or None
        self._qr = (None, None)
        self._last_finger = 0.0
        self.fb = None                  # gfx.fbdev.Framebuffer when drawing to /dev/fb0
        self.touch = None               # touch.TouchInput alongside it
        self.fingers = {}               # (touch id, finger id) -> (x, y) on the frame
        self.pinch_d0 = None            # finger spread when the last zoom step happened
        self.tap_pending = None         # first finger's position, tapped when it lifts
        self._was_asleep = False
        self._dirty = True
        self.applying = None            # (setting, value, since): shows . . . first
        self.locked = False             # LOCK: stay on this screen, keep this zoom
        self.side_hidden = False        # Console / LCARS: side column hidden
        self.cycle_at = None            # when the screens swap next (None: restart timer)
        self.setup_ui = SetupUI()       # the welcome setup, after boot while setup_pending
        self.setup_prev = "flight"
        self.startover_page = "choose"  # MENU > START OVER: choose | on | reset
        self._found = None              # an address lookup's answer, from its thread
        self._previews = {}             # (style, palette, ..., size) -> small picture of the radar
        self._preview_layouts = {}      # style -> a layout just for drawing those
        if self.store.get("setup_pending") or getattr(args, "setup", False):
            self.after_boot = "setup"   # new crew: name, home, look and the guide first
            self.setup_ui.start(self.store.get("name"), self.store.get("address"))

    # ---------------------------------------------------------------- settings
    def settings(self):
        if self.store.revision != self._settings_rev:
            self._settings = self.store.snapshot()
            self._settings_rev = self.store.revision
        return self._settings

    def on_settings_changed(self, changed):
        """Called from the web thread or locally after a settings change."""
        if {"lat", "lon", "range_nm", "units", "adsb_url", "adsb_key", "refresh_s", "opensky",
             "opensky_id", "opensky_secret"} & set(changed):
            self.feed.poke()
            self.weather.poke()
        if "style" in changed:
            self._want_layout = True

    @staticmethod
    def style_names():
        from .layouts import STYLE_NAMES   # imports pygame: only once the app runs
        return STYLE_NAMES

    def theme(self, s):
        """The palette in use (LCARS has its own set)."""
        return self.layout.theme(s)

    def note_version(self):
        """Remember which version runs; if it's newer than the last one that
        ran, this start follows an update: returns the time (monotonic)."""
        now_v, seen = config.read_version(), self.store.get("seen_version") or ""
        if now_v == seen or self.args.screenshot:
            return None
        try:
            self.store.update({"seen_version": now_v})
        except Exception:      # a full SD card: carry on without it
            log.warning("couldn't save the version")
        new, old = parse_version(now_v), parse_version(seen)
        return time.monotonic() if new and old and new > old else None

    def header(self, s, wall):
        """The greeting at the top. Also sets self._header_short (no name)
        for screens where the full one doesn't fit."""
        synced = self.clock.synced
        updated_at = None
        if self.updated_mono is not None:
            ago = time.monotonic() - self.updated_mono
            if ago < greeting.UPDATED_FOR.total_seconds():
                updated_at = wall - dt.timedelta(seconds=ago)
        key = (wall.date(), wall.hour, s["name"], s["birthday"], s["holiday_country"],
               s.get("holiday_state", ""), tuple(sorted((s.get("holidays") or {}).items())),
               updated_at is not None, synced)
        if key != self._header_key:
            args = (wall, s["name"], s["birthday"], s["holiday_country"])
            kw = {"holidays_on": s.get("holidays"), "updated_at": updated_at,
                  "state": s.get("holiday_state", "")}
            self._header, self._header_short = greeting.header_parts(*args, clock_ok=synced, **kw)
            self._header_kind = greeting.pick(*args, **kw).kind if synced else ""
            self._header_key = key
        return self._header

    def header_now(self, s, now, wall, tracks, airports=()):
        """(full, short) for the top of the screen: the greeting, or now and
        then one about a plane (flight screen) or the weather (weather screen)."""
        usual = self.header(s, wall), self._header_short
        if (self.screen not in ("flight", "weather") or self.args.screenshot
                or self._header_kind not in greeting.INTERRUPTIBLE):
            return usual
        if self.screen == "weather":
            w = self.weather
            fresh = self.demo or now - w.radar_ok_time <= WX_STALE_S
            return self.skywords.update(
                now, None if w.cond_error else w.conditions, w.radar if fresh else None,
                tracks, (s["name"] or "").strip().upper()) or usual
        return self.flyover.update(
            now, wall.hour, tracks, self.routes, s["units"], airports,
            lambda code: (self.airports.info(code, s.get("lat"), s.get("lon")) or (None,))[0]
        ) or usual

    # ---------------------------------------------------------------- pygame
    def use_framebuffer(self):
        """Full screen on Linux draws straight into /dev/fb0 (gfx/fbdev.py)
        unless OVERHEAD_DISPLAY=sdl: SDL's KMSDRM output stays black on a Pi 3."""
        if self.args.windowed or self.args.screenshot or not sys.platform.startswith("linux"):
            return False
        if os.environ.get("OVERHEAD_DISPLAY", "fb").lower() != "fb":
            return False
        from .gfx import fbdev
        return fbdev.available()

    def init_display(self):
        import pygame
        fb = self.use_framebuffer()
        if self.args.screenshot or fb:
            os.environ["SDL_VIDEODRIVER"] = "dummy"
        pygame.display.init()
        pygame.font.init()
        if fb:
            from .gfx.fbdev import Framebuffer
            from .touch import TouchInput
            pygame.display.set_mode((W, H))      # dummy: only so convert() has a format
            self.fb = Framebuffer()
            self.display = self.fb.surface
            self.touch = TouchInput.open((pygame.FINGERDOWN, pygame.FINGERMOTION,
                                          pygame.FINGERUP))
        elif self.args.windowed or self.args.screenshot:
            self.display = pygame.display.set_mode(getattr(self.args, "size", None) or (W, H))
        else:
            self.display = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
            pygame.mouse.set_visible(False)
        pygame.display.set_caption("Overhead")
        dw, dh = self.display.get_size()
        # Everything is drawn at 1024x600. A smaller screen (an 800x480 DSI
        # panel) gets each frame shrunk to fit; a bigger one shows it centered.
        self.scale = min(1.0, dw / W, dh / H)
        sw, sh = round(W * self.scale), round(H * self.scale)
        self.origin = ((dw - sw) // 2, (dh - sh) // 2)
        if self.scale < 1.0:
            log.info("display is %dx%d; drawing %dx%d shrunk to %dx%d", dw, dh, W, H, sw, sh)
            # smoothscale needs 32-bit pixels, whatever the screen uses
            self.frame = pygame.Surface((W, H), 0, 32)
            self.scaled = pygame.Surface((sw, sh), 0, 32)
        else:
            if (dw, dh) != (W, H):
                log.warning("display is %dx%d; drawing %dx%d centered", dw, dh, W, H)
            self.frame = pygame.Surface((W, H)).convert()
            self.scaled = None
        self.scan = self.frame.copy()
        self.scan.fill((255, 255, 255))
        for y in range(0, H, 3):
            self.scan.fill((178, 178, 178), (0, y, W, 1))
        from .gfx.text import Fonts
        from .layouts import get_layout
        self.fonts = Fonts()
        self.layout = get_layout(self.settings()["style"], self.fonts)
        self._want_layout = False

    # ---------------------------------------------------------------- state
    def tracks(self, s, now):
        return model.build_tracks(self.feed.snapshot.aircraft, now, s)

    def selected_track(self, tracks, s, now):
        if not self.selected_hex:
            return None, False
        for t in tracks:
            if t.hex == self.selected_hex:
                self.last_track, self.lost_since = t, None
                return t, False
        # filtered out or past the range: still describe it if the feed has it
        for ac in self.feed.snapshot.aircraft:
            if ac.hex == self.selected_hex:
                d, b = ac.position_at(now)
                from .data.aircraft import COLOR_FOR_KIND, kind
                k = kind(ac)
                t = model.Track(ac, d, b, k, COLOR_FOR_KIND[k], model.threat(ac, d), False, False)
                self.last_track, self.lost_since = t, None
                return t, False
        if self.lost_since is None:
            self.lost_since = now
        if now - self.lost_since > LOST_CLOSE_S:
            self.close_panel()
            return None, False
        return self.last_track, True

    def feed_status(self, s, now):
        if self.demo:
            return ("SAMPLE DATA", "dim")
        if s.get("lat") is None:
            return ("SET HOME: MENU", "warn")
        snap = self.feed.snapshot
        if self.feed.limited:
            # every plane source is out of requests for today: say when it's back
            until = getattr(self.feed, "limited_until", None)
            if until is None:
                return ("DAILY LIMIT", "warn")
            back = dt.datetime.now() + dt.timedelta(seconds=max(0, until - now))
            return (f"DAILY LIMIT · BACK {greeting.clock_text(back, s.get('clock', '24'))}",
                    "warn")
        if not snap.ok_time:
            return ("NO LINK", "warn") if snap.failures >= 2 else ("ACQUIRING", "dim")
        age = now - snap.ok_time
        if age > max(60, 3 * getattr(self.feed, "interval", s["refresh_s"])):
            return (f"PLANES {int(age // 60)} MIN OLD", "warn")
        if getattr(self.feed, "on_backup", False):
            return ("BACKUP FEED: ADSB.FI", "dim")
        return ("ADS-B LIVE", "dim")

    def wx_status(self, s, now):
        w = self.weather
        if self.demo:
            return ("SAMPLE DATA", "dim")
        if s.get("lat") is None:
            return ("SET HOME: MENU", "warn")
        if w.radar is None:
            return ("WX OFFLINE", "warn") if w.radar_error else ("ACQUIRING", "dim")
        if now - w.radar_ok_time > WX_STALE_S:
            return ("WX STALE", "warn")
        return (w.radar.source, "dim")

    def qr(self, url):
        if url and self._qr[0] != url:
            try:
                import qrcode
                q = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_L)
                q.add_data(url)
                q.make(fit=True)
                self._qr = (url, q.get_matrix())
            except Exception as e:
                log.warning("QR code failed: %s", e)
                self._qr = (url, None)
        return self._qr[1] if url else None

    def menu(self, s):
        url, short = self.web.url()
        code = self.web.pair_code() if self.menu_page == "phone" and short else ""
        if self.args.screenshot:
            url, short = "http://192.168.1.50:8080/?k=demo-key", "192.168.1.50:8080"
            code = "K7M 4QX"
        u = self.updater
        t = time.monotonic()
        if u.busy:
            upd, role = f"WORKING {dots(t)}", "dim"
        elif u.update_available:
            upd, role = f"INSTALL {u.latest.upper()}>", "warn"
        else:
            upd, role = "CHECK UPDATE>", "text"
        if s.get("lat") is None:
            home, home_color = "HOME NOT SET", self.theme(s).warn
        else:
            home, home_color = f"HOME {s['lat']:.3f}, {s['lon']:.3f}", None
        qr_url = {"phone": url, "about": config.AUTHOR_URL}.get(self.menu_page)
        return {
            "page": self.menu_page,
            "version": config.read_version(), "qr": self.qr(qr_url) if qr_url else None,
            "author": config.AUTHOR, "author_url": config.AUTHOR_URL,
            "url_short": short or "", "pair_code": code, "home": home, "home_color": home_color,
            # every menu item by slot; layouts/base.py MENU_GRID places them
            "items": {
                "view": ("view", "VIEW", "ROSE>" if s["view"] == "rose" else "ARC>", "text"),
                "range": ("range", "RANGE", f"{s['range_nm']:g} NM", "text"),
                "style": ("style", "STYLE", dots(t) if self.applying else
                          self.style_names().get(s.get("style"), "COCKPIT") + ">", "text"),
                "theme": ("theme", "PALETTE", self.theme(s).name + ">", "text"),
                "glow": ("glow", "GLOW", s.get("glow", "soft").upper() + ">", "text"),
                "startover": ("startover", "START OVER", "SETUP / RESET>", "warn"),
                "phone": ("phone", "PHONE SETUP", "MORE SETTINGS>", "text"),
                "wifi": self.wifi_menu_line(),
                "update": ("update", f"SOFTWARE · V{config.read_version()}", upd, role),
                "power": ("power", "POWER", "SLEEP / OFF>", "text"),
                "about": ("about", config.AUTHOR, "ABOUT>", "text"),
            },
            "message": animate_dots(u.status, t),
        }

    def wifi_menu_line(self):
        st = self.wifi.state
        if not st.supported:
            return ("", "WI-FI", "N/A", "dim")
        if st.connected:
            return ("wifi", "WI-FI", st.ssid.upper()[:13] + ">", "text")
        return ("wifi", "WI-FI", "SET UP>", "warn")

    def build_view(self, s, now, wall, tracks, preview=False):
        sel, lost = (None, False)
        if self.panel == "aircraft":
            sel, lost = self.selected_track(tracks, s, now)
        route = ("none", None)
        if sel is not None and sel.ac.callsign:
            route = self.routes.get(sel.ac.callsign)
        theme = self.theme(s)
        airports = []
        if s.get("airports", True) and (self.screen if self.screen != "boot" else self.after_boot) == "flight":
            airports = self.airports.scope(s.get("lat"), s.get("lon"), s["range_nm"])
        airport, board = None, None
        if self.panel == "airport":
            airport = self.airports.info(self.selected_airport, s.get("lat"), s.get("lon"))
            if airport is None:
                self.close_panel()   # off the list (home moved, airports turned off)
            else:
                board = airport_board.build(airport[0], airport[1], airport[2], tracks,
                                            self.routes)
        header, header_short = self.header_now(s, now, wall, tracks, airports)
        return View(
            settings=s, theme=theme, screen=self.screen if self.screen != "boot" else
            self.after_boot, panel=self.panel, header=header,
            header_short=header_short, tracks=tracks,
            selected=sel, selected_lost=lost, route=route,
            feed_status=self.feed_status(s, now), wx_radar=self.weather.radar,
            wx_status=self.wx_status(s, now), conditions=self.weather.conditions,
            cond_status="WX OFFLINE" if self.weather.cond_error else "ACQUIRING",
            menu=self.menu(s) if self.panel == "menu" else {},
            flash_on=(now * 2.5) % 1 < 0.6,
            pressed=self.pressed[0] if now < self.pressed[1] else None,
            wifi=self.wifi.state, wifi_ui=self.wifi_ui,
            forget_pending=self.forget_pending[0]
            if now - self.forget_pending[1] < FORGET_CONFIRM_S else None,
            power_msg=self.power_msg, panel_page=self.panel_page,
            now=now, clock=wall, clock_ok=self.clock.synced, locked=self.locked,
            side_hidden=self.side_hidden, airports=airports, airport=airport, board=board,
            selected_airport=self.selected_airport if airport else None,
            setup_ui=self.setup_ui, startover=self.startover_page,
            setup=self.setup_info(s, now, wall, tracks)
            if self.screen == "setup" and not preview else {})

    # ---------------------------------------------------------------- boot
    def boot_lines(self, s):
        snap = self.feed.snapshot
        lines = []
        if self.boot_waits_for_wifi():
            if self.wifi.state.connected:
                lines.append(("WI-FI .............", "OK", "active"))
            elif time.monotonic() - self.boot_start > BOOT_MAX_S:
                lines.append(("WI-FI .............", "NOT CONNECTED", "warn"))
            else:
                lines.append(("WI-FI .............", dots(time.monotonic()), "dim"))
        if s.get("lat") is None and not self.demo:
            lines.append(("HOME LOCATION .....", "NOT SET", "warn"))
        if snap.ok_time:
            lines.append(("ADS-B LINK ........", "OK", "active"))
        elif snap.failures >= 2:
            lines.append(("ADS-B LINK ........", "OFFLINE", "warn"))
        else:
            lines.append(("ADS-B LINK ........", dots(time.monotonic()), "dim"))
        w = self.weather
        if w.radar is not None or w.conditions is not None:
            lines.append(("WX LINK ...........", "OK", "active"))
        elif w.radar_error and w.cond_error:
            lines.append(("WX LINK ...........", "OFFLINE", "warn"))
        else:
            lines.append(("WX LINK ...........", dots(time.monotonic()), "dim"))
        if self.clock.synced:
            lines.append(("CLOCK .............", "OK", "active"))
        elif time.monotonic() - self.boot_start > CLOCK_WAIT_S:
            lines.append(("CLOCK .............", "NOT SET", "warn"))
        else:
            lines.append(("CLOCK .............", dots(time.monotonic()), "dim"))
        return lines

    def boot_view(self, s, now, wall):
        t = now - self.boot_start
        if self._boot_greeting is None and (self.clock.synced or t > CLOCK_WAIT_S):
            # chosen once per boot, after the clock is set (or we gave up waiting);
            # typing starts late only if we had to wait
            at = 0.0 if self._boot_synced else t
            if self.after_boot == "setup":
                text = "WELCOME ABOARD"       # a new owner: the setup comes next
            else:
                text = self.header(s, wall) if s["greeting"] else ""
            self._boot_greeting = (text, at)
        g, chosen_at = self._boot_greeting or ("", t)
        return BootView(theme=self.theme(s), version=config.read_version(), greeting=g,
                        lines=self.boot_lines(s), t=t,
                        type_start=max(BootView.type_start, chosen_at))

    def boot_waits_for_wifi(self):
        """A normal start: Wi-Fi first, then the data. Replays and the welcome don't wait."""
        return self.boot_wait_for_data and self.after_boot != "setup" and self.wifi.state.supported

    def boot_ready(self, b, s):
        snap = self.feed.snapshot
        limit = BOOT_MAX_S
        if self.boot_waits_for_wifi():
            if not self.wifi.state.connected:
                return b.t > BOOT_MAX_S      # no Wi-Fi yet; after this, the Wi-Fi page
            if self.boot_wifi_at is None:
                # Wi-Fi just came up: load the data now, and give it its own time
                self.boot_wifi_at = b.t
                self.boot_fails = snap.failures
                if b.t > 1.0:
                    self.feed.poke()
                    self.weather.poke()
            limit = max(BOOT_MAX_S, self.boot_wifi_at + BOOT_MAX_S - BOOT_MIN_S)
            failed = snap.failures >= self.boot_fails + 2
        else:
            failed = snap.failures >= 2
        data = (snap.ok_time > 0 or failed or s.get("lat") is None
                or not self.boot_wait_for_data)
        if self._boot_greeting is None:
            return b.t > limit       # still waiting for the clock
        if self.after_boot == "setup" and self.needs_wifi() and b.t <= BOOT_MAX_S:
            return False             # give the Wi-Fi a moment before asking for it
        typed = b.type_start + len(b.greeting) * b.char_time + 1.5 if b.greeting else 1.5
        return (b.t >= max(BOOT_MIN_S if b.greeting else 1.5, typed) and data) or b.t > limit

    def start_boot(self, wait_for_data):
        self.screen = "boot"
        self.boot_start = time.monotonic()
        self.boot_wait_for_data = wait_for_data
        self.boot_wifi_at = None
        self._boot_greeting = None
        self._boot_synced = self.clock.synced
        self.fade, self.fade_dir = 0.0, 1

    # ---------------------------------------------------------------- input
    def close_panel(self):
        self.panel = None
        self.panel_page = 0
        self.menu_page = None
        self.selected_hex = None
        self.selected_airport = None
        self.last_track = None
        self.lost_since = None

    def change_range(self, step):
        s = self.settings()
        rs = config.RANGES_NM
        i = rs.index(s["range_nm"]) if s["range_nm"] in rs else rs.index(30)
        j = max(0, min(len(rs) - 1, i + step))
        if j != i:
            self.on_settings_changed(self.store.update({"range_nm": rs[j]}))

    def zoom(self, step):
        """Pinch, Ctrl + scroll or Ctrl + plus/minus: step the range on the
        radar screens. step -1 zooms in (smaller range), +1 zooms out."""
        if self.power.touch():
            return  # asleep: this only wakes the screen
        if self.screen not in ("flight", "weather") or self.panel == "menu":
            return
        self.step_range(step)

    def step_range(self, step):
        """Pinch or RNG ▲ ▼: one range step, unless LOCK holds the zoom."""
        if self.locked:
            self.pressed = ("LOCK", time.monotonic() + 0.4)   # show why nothing happened
            return
        self.cycle_at = None
        self.change_range(step)

    # ---------------------------------------------------------------- cycling
    def cycle_interval(self, s):
        """Seconds between swapping radar and weather (burn-in), or None."""
        minutes = s.get("cycle_min", 5)
        if not minutes:
            return None
        return DEMO_CYCLE_S if self.demo else minutes * 60

    def check_cycle(self, now, s):
        """Swap the flight and weather screens every few minutes, unless
        LOCK is on or someone is using a panel (which restarts the wait)."""
        interval = self.cycle_interval(s)
        if interval is None or self.locked or self.screen not in ("flight", "weather"):
            self.cycle_at = None
            return
        if self.panel is not None or self.cycle_at is None:
            self.cycle_at = now + interval
            return
        if now >= self.cycle_at:
            self.screen = "weather" if self.screen == "flight" else "flight"
            log.info("cycle: %s", self.screen)
            self.cycle_at = now + interval

    def toggle_lock(self):
        self.locked = not self.locked
        self.cycle_at = None
        log.info("lock %s", "on" if self.locked else "off")

    def finger(self, ev, view):
        """Touch: one finger taps when it lifts; two fingers pinch to zoom."""
        import pygame
        dw, dh = self.display.get_size()
        key = (ev.touch_id, ev.finger_id)
        pos = self._to_frame(ev.x * dw, ev.y * dh)
        now = time.monotonic()
        if self.fingers and now - self._last_finger > STUCK_FINGER_S:
            # a lift went missing: without this every later tap looks like a pinch
            self.fingers.clear()
            self.pinch_d0 = self.tap_pending = None
        self._last_finger = now
        if ev.type == pygame.FINGERDOWN:
            self.fingers[key] = pos
            if len(self.fingers) == 1:
                self.tap_pending = pos
            else:
                self.tap_pending = None     # a second finger: it's a pinch, not a tap
                self.pinch_d0 = None
        elif ev.type == pygame.FINGERMOTION:
            if key not in self.fingers:
                return
            self.fingers[key] = pos
            tp = self.tap_pending
            if tp and math.hypot(pos[0] - tp[0], pos[1] - tp[1]) > SWIPE_PX:
                self.tap_pending = None     # slid away: not a tap
            if len(self.fingers) == 2:
                (ax, ay), (bx, by) = self.fingers.values()
                d = math.hypot(ax - bx, ay - by)
                if self.pinch_d0 is None:
                    self.pinch_d0 = d
                elif d > self.pinch_d0 * PINCH_STEP:
                    self.zoom(-1)
                    self.pinch_d0 = d
                elif d < self.pinch_d0 / PINCH_STEP:
                    self.zoom(+1)
                    self.pinch_d0 = d
        elif ev.type == pygame.FINGERUP:
            self.fingers.pop(key, None)
            self.pinch_d0 = None
            if not self.fingers:
                tp, self.tap_pending = self.tap_pending, None
                if tp:
                    self.tap(tp, view)

    def tap(self, pos, view):
        if self.power.touch():
            return  # this tap only woke the screen
        self.cycle_at = None  # someone's using it: wait a full interval before swapping
        if self.screen == "boot":
            self.fade_dir = -1  # skip the greeting
            return
        action = self.layout.hit_test(pos, view)
        if not action:
            return
        log.debug("tap %s -> %s", pos, action)
        kind = action[0]
        now = time.monotonic()
        if kind == "key" and self.screen == "wifi":
            self.pressed = (action[1], now + 0.18)
            self.wifi_key(action[1])
        elif kind == "key" and self.screen in ("power", "shutdown"):
            self.pressed = (action[1], now + 0.18)
            self.power_key(action[1])
        elif kind == "key" and self.screen == "setup":
            self.pressed = (action[1], now + 0.18)
            self.setup_key(action[1])
        elif kind == "key" and self.screen == "startover":
            self.pressed = (action[1], now + 0.18)
            self.startover_key(action[1])
        elif kind == "key":
            name = action[1]
            self.pressed = (name, now + 0.18)
            if name in ("TFC", "WX"):
                target = "flight" if name == "TFC" else "weather"
                if (self.screen == target and self.panel is None
                        and getattr(self.layout, "side_toggle", False)):
                    self.side_hidden = not self.side_hidden   # the active key: hide / show
                else:
                    self.screen = target
                    self.close_panel()
            elif name == "RNG_UP":
                self.step_range(+1)
            elif name == "RNG_DN":
                self.step_range(-1)
            elif name == "LOCK":
                self.toggle_lock()
            elif name == "MENU":
                if self.panel == "menu":
                    self.close_panel()
                else:
                    self.close_panel()
                    self.panel = "menu"
        elif kind == "select":
            if action[1] != self.selected_hex:
                self.panel_page = 0
            self.selected_hex = action[1]
            self.lost_since = None
            self.panel = "aircraft"
        elif kind == "airport":
            self.close_panel()   # starts on INBOUND
            self.selected_airport = action[1]
            self.panel = "airport"
        elif kind == "page":
            self.panel_page = (self.panel_page + 1) % 2
        elif kind == "tab":
            self.panel_page = action[1]
        elif kind == "close":
            self.close_panel()
        elif kind == "conditions":
            self.panel = "conditions"
        elif kind == "menu":
            self.pressed = (action[1], now + 0.18)
            self.menu_action(action[1])
        elif kind == "wifi_net":
            self.wifi_join(action[1])
        elif kind == "wifi_forget":
            ssid = action[1]
            if self.forget_pending[0] == ssid and now - self.forget_pending[1] < FORGET_CONFIRM_S:
                self.wifi.forget(ssid)
                self.forget_pending = (None, 0.0)
            else:
                self.forget_pending = (ssid, now)
        elif kind == "kbd" and self.screen == "setup":
            self.setup_ui.press(action[1])
        elif kind == "kbd":
            self.wifi_ui.press(action[1])
        elif kind in ("setup_style", "setup_palette"):
            self.setup_pick(kind, action[1])
        elif kind == "startover":
            self.pressed = (f"SO_{action[1].upper()}", now + 0.18)
            self.startover_pick(action[1])

    # ---------------------------------------------------------------- wi-fi
    def open_wifi(self, reason):
        if self.screen in ("flight", "weather"):
            self.wifi_prev = self.screen
        self.close_panel()
        self.screen = "wifi"
        self.wifi_ui.reason = reason
        self.wifi_ui.page = 0
        self.wifi_ui.back_to_list()
        self.wifi_ok_since = None
        self.wifi.rescan()

    def close_wifi(self):
        st = self.wifi.state
        if not st.connected:
            self.wifi_dismissed_for = st.disconnected_since  # don't reopen for this outage
        self.wifi_ui.back_to_list()
        self.screen = self.wifi_prev

    def wifi_join(self, ssid):
        net = next((n for n in self.wifi.state.networks if n.ssid == ssid), None)
        if net is None or net.in_use:
            return
        if net.saved or not net.secure:
            self.wifi.connect(ssid)        # saved password (or none needed)
        else:
            self.wifi_ui.start_join(ssid)

    def wifi_key(self, name):
        ui = self.wifi_ui
        if name == "RESCAN":
            self.wifi.rescan()
        elif name == "OTHER":
            ui.start_other()
        elif name == "PG_UP":
            ui.page = max(0, ui.page - 1)
        elif name == "PG_DN":
            ui.page = min(ui.pages(len(self.wifi.state.networks)) - 1, ui.page + 1)
        elif name == "RADAR":
            self.close_wifi()
        elif name == "CANCEL":
            ui.back_to_list()
        elif name == "SHOW":
            ui.show = not ui.show
        elif name == "NEXT":
            if ui.text.strip():
                ui.next_field()
        elif name == "CONNECT":
            ssid, hidden = ui.ssid, ui.hidden
            self.wifi.connect(ssid, ui.take_password(), hidden=hidden)
            ui.back_to_list()

    # ---------------------------------------------------------------- welcome setup
    def boot_into_setup(self):
        """Replay the boot screen (WELCOME ABOARD), then the welcome setup."""
        s = self.settings()
        self.close_panel()
        self.setup_ui.start(s.get("name"), s.get("address"))
        self.after_boot = "setup"
        self.start_boot(wait_for_data=False)

    def setup_key(self, name):
        ui = self.setup_ui
        if name == "SETUP_BACK":
            ui.back()
        elif name == "SETUP_FIND" and ui.name == "address":
            self.find_address()
        elif name == "SETUP_SKIP":
            if ui.name == "address":
                ui.next()                 # home stays as it is; the phone page can set it
            elif ui.name == "guide":
                self.finish_setup()
        elif name == "SETUP_DONE":
            self.finish_setup()
        elif name == "SETUP_NEXT":
            if ui.name == "address" and (ui.find == "finding" or ui.address_changed()):
                ui.next_when_found = True  # on once it's found; it stays here if it isn't
                self.find_address()
            elif ui.next():
                self.finish_setup()

    def find_address(self):
        """Look the typed address up (the phone page's lookup), off the main loop."""
        ui = self.setup_ui
        if ui.find == "finding" or not ui.final_address():
            return
        query = ui.start_find()

        def work():
            from .data import geocode
            try:
                self._found = ("found", query, geocode.geocode(query))
            except LookupError:
                self._found = ("missing", query)
            except Exception as e:
                log.warning("address lookup failed: %s", e.__class__.__name__)
                self._found = ("failed", query)
        threading.Thread(target=work, name="setup-geocode", daemon=True).start()

    def check_setup(self):
        """An address lookup came back: save it as home, and go on if NEXT asked to."""
        res, self._found = self._found, None
        if res is None:
            return
        ui = self.setup_ui
        if res[0] != "found":
            if res[1] == ui.final_address():
                ui.not_found(failed=res[0] == "failed")
            else:
                ui.find = ""               # typed since: that answer is for an old address
            return
        from .data import geocode
        _, query, place = res
        if not ui.found_it(query, place.label, place.lat, place.lon):
            return
        try:
            self.on_settings_changed(self.store.update(
                {"address": query, "lat": place.lat, "lon": place.lon,
                 "location_label": place.label, **geocode.where(place)}))
        except Exception:      # a full SD card: carry on, the phone page can set it later
            log.warning("couldn't save the address")
        if ui.next_when_found and self.screen == "setup" and ui.name == "address":
            ui.next()

    def setup_pick(self, kind, key):
        """A style or palette tapped on the look step: used right away."""
        from .layouts import LAYOUTS
        s = self.settings()
        if kind == "setup_style":
            if key in LAYOUTS:
                self.on_settings_changed(self.store.update({"style": key}))
            return
        cls = LAYOUTS.get(s.get("style"), LAYOUTS["cockpit"])
        if key in cls.palettes():
            self.store.update({cls.PALETTE_SETTING: key})

    def finish_setup(self):
        """START RADAR (or SKIP GUIDE): keep the name, stop asking at start,
        then greet them by it."""
        try:
            self.on_settings_changed(self.store.update(
                {"name": self.setup_ui.final_name(), "setup_pending": False}))
        except Exception:      # a full SD card: carry on with what's saved
            log.warning("couldn't save the setup")
        self.after_boot = "flight"
        self.close_panel()
        self.screen = "flight"
        if self.settings()["greeting"]:
            self.start_boot(wait_for_data=False)   # "GOOD MORNING, <NAME>", then the radar

    def setup_info(self, s, now, wall, tracks):
        """What the setup screen lists, the saved home, and a small picture of
        the radar in the chosen style and palette (the size the page needs)."""
        from .layouts import LAYOUTS, STYLE_NAMES
        from .layouts.setup_page import GUIDE_SIZE, KEYS_SIZE, PREVIEW_SIZE
        ui = self.setup_ui
        style = s.get("style") if s.get("style") in LAYOUTS else "cockpit"
        cls = LAYOUTS[style]
        pals = cls.palettes()
        cur = s.get(cls.PALETTE_SETTING)
        cur = cur if cur in pals else next(iter(pals))
        size = None
        if ui.name == "look":
            size = PREVIEW_SIZE
        elif ui.name == "guide":
            size = {0: GUIDE_SIZE, 2: KEYS_SIZE}.get(ui.guide_page)
        home = None
        if s.get("lat") is not None and s.get("lon") is not None:
            home = (s.get("location_label") or s.get("address") or "HOME", s["lat"], s["lon"])
        return {
            "styles": [(k, n, STYLE_NOTES.get(k, "")) for k, n in STYLE_NAMES.items()],
            "style": style, "palettes": list(pals.items()), "palette": cur,
            "names": (STYLE_NAMES[style], pals[cur].name), "home": home,
            "preview": self.setup_preview(s, style, now, wall, tracks, size) if size else None,
        }

    def setup_preview(self, s, style, now, wall, tracks, size):
        """The flight screen in `style`, shrunk to `size`. Drawn once per
        choice: on a Pi it takes a moment, and planes moving in a thumbnail
        don't matter."""
        import pygame
        from .layouts import get_layout
        from .layouts.cockpit import GLOW_LEVELS
        key = (style, s.get("theme"), s.get("lcars_palette"), s.get("view"), s.get("glow"),
               s.get("arc_heading"), s.get("range_nm"), bool(tracks),   # again once planes show
               size)
        surf = self._previews.get(key)
        if surf is not None:
            return surf
        lay = self._preview_layouts.get(style)
        if lay is None:
            lay = self._preview_layouts[style] = get_layout(style, self.fonts)
        lay.glow_k = GLOW_LEVELS.get(s.get("glow"), GLOW_LEVELS["soft"])
        v = dataclasses.replace(
            self.build_view(s, now, wall, tracks, preview=True), screen="flight", panel=None,
            theme=lay.theme(s), menu={}, pressed=None, locked=False, side_hidden=False,
            selected=None, setup={})
        big = pygame.Surface((W, H), 0, 32)
        try:
            lay.render(big, v)
        except Exception:      # a preview must never stop the setup
            log.exception("setup preview failed")
            big.fill(v.theme.bg)
        surf = pygame.transform.smoothscale(big, size)
        if len(self._previews) > 12:
            self._previews.clear()
        self._previews[key] = surf
        return surf

    # ---------------------------------------------------------------- start over
    def open_startover(self):
        """MENU > START OVER: setup mode, or reset all settings."""
        if self.screen in ("flight", "weather"):
            self.setup_prev = self.screen
        self.close_panel()
        self.startover_page = "on" if self.settings().get("setup_pending") else "choose"
        self.screen = "startover"

    def startover_pick(self, what):
        if what == "mode":
            try:
                self.store.update({"setup_pending": True})
            except Exception:
                log.warning("couldn't turn setup mode on")
                return
            self.startover_page = "on"
        elif what == "reset":
            self.startover_page = "reset"   # asks first

    def startover_key(self, name):
        if name == "SO_BACK":               # back to the menu it came from
            self.screen = self.setup_prev
            self.panel = "menu"
        elif name == "SO_DONE":
            self.screen = self.setup_prev
        elif name == "SO_OFF":
            self.store.update({"setup_pending": False})
            self.startover_page = "choose"
        elif name == "SO_RESTART":
            self.boot_into_setup()
        elif name == "SO_CANCEL":
            self.startover_page = "choose"
        elif name == "SO_RESET":
            self.reset_all()

    def reset_all(self):
        """RESET: factory settings (Wi-Fi, the phone's pairing and API keys
        stay), then the welcome setup."""
        try:
            changed = self.store.reset()
            changed += self.store.update({"setup_pending": True})
        except Exception:
            log.exception("reset failed")
            self.startover_page = "choose"
            return
        self.on_settings_changed(changed)
        self.locked = False
        self.side_hidden = False
        self.cycle_at = None
        self.startover_page = "choose"
        self.boot_into_setup()

    # ---------------------------------------------------------------- power
    def open_power(self):
        if self.screen in ("flight", "weather"):
            self.power_prev = self.screen
        self.close_panel()
        self.power_msg = ""
        self.screen = "power"

    def power_key(self, name):
        if self.screen == "shutdown":
            return  # no way back once it has started
        if name == "CANCEL":
            self.screen = self.power_prev
        elif name == "SLEEP":
            self.screen = self.power_prev
            self.power.sleep_now()
        elif name == "SHUTDOWN":
            self.screen = "shutdown"
            self.power_msg = ""
            self.shutdown_at = time.monotonic() + SHUTDOWN_DELAY_S

    def check_shutdown(self, now):
        if self.shutdown_at is None or now < self.shutdown_at:
            return
        self.shutdown_at = None
        # never power off the computer the app is being developed on
        ok, why = power.power_off(dry_run=self.demo or self.args.windowed)
        if ok:
            return  # systemd stops us in a moment; keep showing the message
        self.screen = "power"
        if why == "dry run":
            self.power_msg = "DEMO: THE RADAR WOULD POWER OFF NOW"
        else:
            log.warning("power off failed: %s", why)
            self.power_msg = "COULD NOT SHUT DOWN (SEE INSTALL.SH)"

    # ---------------------------------------------------------------- wi-fi (lost)
    def needs_wifi(self):
        st = self.wifi.state
        return st.supported and not st.connected

    def check_wifi(self, now):
        st = self.wifi.state
        if not st.supported or self.screen in ("boot", "power", "shutdown", "setup", "startover"):
            return
        lost = (not st.connected and st.disconnected_since is not None
                and now - st.disconnected_since > self.wifi_lost_s)
        if lost and self.screen != "wifi" and self.wifi_dismissed_for != st.disconnected_since:
            log.info("Wi-Fi lost; showing Wi-Fi setup")
            self.open_wifi("lost")
        elif (self.screen == "wifi" and self.wifi_ui.reason in ("lost", "setup", "boot") and st.connected
              and self.wifi_ui.mode == "list" and not st.busy):
            # back online: show "CONNECTED" for a moment, then go back (or on to the welcome)
            if self.wifi_ok_since is None:
                self.wifi_ok_since = now
            elif now - self.wifi_ok_since > 2.5:
                if self.wifi_ui.reason == "boot":
                    self.wifi_ui.back_to_list()
                    self.start_boot(wait_for_data=True)   # back to the boot screen to load
                else:
                    self.close_wifi()

    def menu_action(self, item):
        s = self.settings()
        if item == "view":
            self.on_settings_changed(self.store.update(
                {"view": "rose" if s["view"] == "arc" else "arc"}))
        elif item == "theme":
            # the layout's palettes: LCARS has its own, kept in their own setting
            keys = list(self.layout.palettes())
            key = self.layout.PALETTE_SETTING
            cur = s.get(key)
            nxt = keys[(keys.index(cur) + 1) % len(keys)] if cur in keys else keys[0]
            self.store.update({key: nxt})
        elif item == "glow":
            order = ["off", "soft", "full"]
            cur = s.get("glow", "soft")
            self.store.update({"glow": order[(order.index(cur) + 1) % 3] if cur in order
                               else "soft"})
        elif item == "update":
            if self.updater.update_available:
                self.updater.install()
            else:
                self.updater.check()
        elif item == "power":
            self.open_power()
        elif item in ("phone", "about"):
            self.menu_page = item
        elif item == "back":
            self.menu_page = None
        elif item in ("rng_up", "rng_dn"):
            self.change_range(+1 if item == "rng_up" else -1)
        elif item == "style":
            # rebuilding the layout takes a moment on the Pi: show . . . first
            if not self.applying:
                order = list(self.style_names())
                cur = s.get("style")
                nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else order[0]
                self.applying = ("style", nxt, time.monotonic())
        elif item == "wifi":
            self.open_wifi("manual")
        elif item == "startover":
            self.open_startover()

    def handle(self, ev, view):
        import pygame
        if ev.type == pygame.QUIT:
            self.running = False
        elif ev.type == pygame.KEYDOWN:
            typing = self.screen == "wifi" and self.wifi_ui.mode == "entry"
            naming = self.screen == "setup" and self.setup_ui.typing()
            ctrl = ev.mod & pygame.KMOD_CTRL
            if ctrl and ev.key in (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS):
                self.zoom(-1)                      # Ctrl + plus zooms in
            elif ctrl and ev.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                self.zoom(+1)
            elif self.screen == "power" and ev.key == pygame.K_ESCAPE:
                self.power_key("CANCEL")
            elif self.screen == "setup" and ev.key == pygame.K_ESCAPE:
                self.setup_key("SETUP_BACK")
            elif self.screen == "startover" and ev.key == pygame.K_ESCAPE:
                self.startover_key({"choose": "SO_BACK", "on": "SO_DONE"}.get(
                    self.startover_page, "SO_CANCEL"))
            elif self.screen == "setup" and ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.setup_key("SETUP_NEXT")
            elif naming and ev.key == pygame.K_BACKSPACE:
                self.setup_ui.press("BKSP")
            elif naming and ev.unicode and ev.unicode.isprintable():
                self.setup_ui.type(ev.unicode)   # a PC (or Bluetooth) keyboard types too
            elif typing and ev.key == pygame.K_ESCAPE:
                self.wifi_key("CANCEL")
            elif typing and ev.key == pygame.K_BACKSPACE:
                self.wifi_ui.press("BKSP")
            elif typing and ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.wifi_key("NEXT" if self.wifi_ui.field == "ssid" else "CONNECT")
            elif typing and ev.unicode and ev.unicode.isprintable():
                limit = 32 if self.wifi_ui.field == "ssid" else 63
                if len(self.wifi_ui.text) < limit:
                    self.wifi_ui.text += ev.unicode  # a PC (or Bluetooth) keyboard types too
            elif ev.key in (pygame.K_ESCAPE, pygame.K_q) and self.args.windowed:
                self.running = False  # dev only: a keyboard on the Pi can't quit the radar
            elif ev.key == pygame.K_w and isinstance(self.wifi.backend, FakeBackend):
                self.wifi.backend.drop()  # demo: simulate losing Wi-Fi
                log.info("demo: Wi-Fi dropped")
            elif ev.key == pygame.K_F12:
                path = f"screenshot-{int(time.time())}.png"
                pygame.image.save(self.frame, path)
                log.info("saved %s", path)
        elif ev.type in (pygame.FINGERDOWN, pygame.FINGERMOTION, pygame.FINGERUP):
            self.finger(ev, view)
        elif ev.type == pygame.MOUSEWHEEL:
            if pygame.key.get_mods() & pygame.KMOD_CTRL and ev.y:
                self.zoom(-1 if ev.y > 0 else +1)   # Ctrl + wheel up zooms in
        elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
            if getattr(ev, "touch", False) or time.monotonic() - self._last_finger < 0.5:
                return  # already handled as a finger event
            self.tap(self._to_frame(*ev.pos), view)

    def _to_frame(self, x, y):
        """A point on the screen -> the same point on the 1024x600 frame."""
        sx, sy = self.shift
        k = self.scale
        return ((x - self.origin[0] - sx) / k, (y - self.origin[1] - sy) / k)

    # ---------------------------------------------------------------- loop
    def finish_applying(self, now):
        """Apply a setting held back so its . . . could show first."""
        if self.applying and now - self.applying[2] >= APPLY_SHOW_S:
            key, value, _ = self.applying
            self.applying = None
            self.on_settings_changed(self.store.update({key: value}))

    def render(self, s, now, wall, tracks):
        """Draw one frame into self.frame; returns the View (for taps)."""
        self.finish_applying(now)
        if self._want_layout:
            from .layouts import get_layout
            s = self.settings()   # the style as stored now, never an older snapshot
            self.layout = get_layout(s["style"], self.fonts)
            self._want_layout = False
        from .layouts.cockpit import GLOW_LEVELS
        self.layout.glow_k = GLOW_LEVELS.get(s.get("glow"), GLOW_LEVELS["soft"])
        view = self.build_view(s, now, wall, tracks)
        if self.screen == "boot":
            b = self.boot_view(s, now, wall)
            if self.fade_dir > 0 and self.boot_ready(b, s):
                self.fade_dir = -1
            self.layout.render_boot(self.frame, b)
        else:
            self.layout.render(self.frame, view)
        return view

    def step_fade(self, dt_s):
        self.fade = max(0.0, min(1.0, self.fade + self.fade_dir * dt_s / FADE_S))
        if self.screen == "boot" and self.fade_dir < 0 and self.fade <= 0.0:
            self.screen = self.after_boot
            self.fade_dir = 1
            if self.screen == "setup" and self.needs_wifi():
                self.open_wifi("setup")    # get online first, then the welcome
                self.wifi_prev = "setup"
            elif self.boot_waits_for_wifi() and not self.wifi.state.connected:
                self.open_wifi("boot")     # pick a network; then the boot screen again

    def compose(self, level, s):
        import pygame
        if level < 0.999:
            k = max(0, min(255, round(255 * level)))
            self.frame.fill((k, k, k), special_flags=pygame.BLEND_RGB_MULT)
        if s.get("scanlines"):
            self.frame.blit(self.scan, (0, 0), special_flags=pygame.BLEND_RGB_MULT)
        self.shift = power.pixel_shift(s.get("pixel_shift", True))
        out = self.frame
        if self.scaled is not None:
            pygame.transform.smoothscale(self.frame, self.scaled.get_size(), self.scaled)
            out = self.scaled
        self.display.fill((0, 0, 0))
        self.display.blit(out, (self.origin[0] + self.shift[0], self.origin[1] + self.shift[1]))
        self.present()

    def present(self):
        import pygame
        if self.fb is not None:
            self.fb.present()
        else:
            pygame.display.flip()

    def run(self):
        import pygame
        notify("WATCHDOG=1")
        self.init_display()
        self.shift = (0, 0)
        self.clock.start()
        self.feed.start()
        self.weather.start()
        self.wifi.start()
        self.web.start()
        clock = pygame.time.Clock()
        last = started = time.monotonic()
        next_ping, healthy = 0.0, False
        notify("READY=1")
        view = None
        black_drawn = False
        while self.running:
            now = time.monotonic()
            dt_s = min(0.5, now - last)
            last = now
            if now >= next_ping:
                notify("WATCHDOG=1")
                next_ping = now + WATCHDOG_PING_S
            if not healthy and now - started > HEALTHY_AFTER_S:
                healthy = True
                self.updater.mark_healthy()  # an update on trial passed
            s = self.settings()
            wall = dt.datetime.now()
            tracks = self.tracks(s, now)
            events = pygame.event.get()
            if self.touch is not None:
                events += self.touch.read()
            for ev in events:
                if view is not None or ev.type in (pygame.QUIT, pygame.KEYDOWN):
                    self.handle(ev, view)
            s = self.settings()   # a tap may have just changed a setting: draw it this frame
            if self.updater.restart_requested:
                log.info("restarting for update")
                self.running = False
                self.exit_code = RESTART_EXIT_CODE
                break
            level = self.power.update(s, wall, bool(tracks), self.screen, dt_s,
                                      clock_ok=self.clock.synced)
            if self.power.asleep:
                self.feed.paused = True   # no planes to show: don't spend the API quota
                if not black_drawn:
                    self.display.fill((0, 0, 0))
                    self.present()
                    black_drawn = True
                self._was_asleep = True
                clock.tick(4)
                continue
            black_drawn = False
            if self._was_asleep:
                self._was_asleep = False
                self.feed.paused = False
                self.feed.poke()
                if s["greeting"]:
                    self.start_boot(wait_for_data=False)  # good-morning replay
            self.check_wifi(now)
            self.check_setup()
            self.check_cycle(now, s)
            self.check_shutdown(now)
            self.step_fade(dt_s)
            view = self.render(s, now, wall, tracks)
            self.compose(level * self.fade, s)
            animating = (self.screen == "boot" or self.fade < 1.0 or view.pressed
                         or self.applying
                         or self.layout.animated
                         or self.power.fading
                         or any(t.threat == "emergency" for t in tracks)
                         or (view.selected is not None and view.selected.ac.is_emergency))
            clock.tick(FPS_ANIM if animating else FPS_IDLE)
        self.feed.stop()
        self.weather.stop()
        self.wifi.stop()
        self.clock.stop()
        pygame.quit()
        return getattr(self, "exit_code", 0)

    # ---------------------------------------------------------------- screenshot
    def screenshot(self, state, path):
        import pygame
        self.init_display()
        self.shift = (0, 0)
        s = self.settings()
        if not self.demo:  # live data: fetch once, synchronously
            from .data import aircraft, weather
            if s.get("lat") is not None:
                try:
                    acs = self.feed.fetch_once()
                    self.feed.snapshot = aircraft.Snapshot(tuple(acs), time.monotonic())
                except Exception as e:
                    log.warning("aircraft: %s", e)
                try:
                    self.weather.radar = weather.fetch_radar(s["lat"], s["lon"], s["range_nm"])
                    self.weather.radar_ok_time = time.monotonic()
                    self.weather.conditions = weather.fetch_conditions(s["lat"], s["lon"],
                                                                       s["units"])
                except Exception as e:
                    log.warning("weather: %s", e)
        now = time.monotonic()
        wall = dt.datetime.now().replace(hour=19, minute=30) if self.demo else dt.datetime.now()
        tracks = self.tracks(s, now)
        self.screen = "flight"
        self.fade = 1.0
        if state == "boot":
            self.screen = "boot"
            self.boot_start = now - 3.2
        elif state in ("aircraft", "aircraft2"):
            self.panel_page = 1 if state == "aircraft2" else 0
            self.panel, self.selected_hex = "aircraft", next(
                (t.hex for t in tracks if t.ac.callsign == "AAL1957"), tracks[0].hex if tracks
                else None)
        elif state in ("airport", "airport2"):
            self.panel, self.selected_airport = "airport", "ORD"
            self.panel_page = 1 if state == "airport2" else 0
        elif state in ("weather", "conditions"):
            self.screen = "weather"
            self.panel = "conditions" if state == "conditions" else None
        elif state in ("menu", "phone", "about"):
            self.panel = "menu"
            self.menu_page = None if state == "menu" else state
        elif state in ("wifi", "wifi_entry"):
            self.wifi._scan()  # fake backend in --demo: synchronous is fine
            self.wifi._poll()
            self.screen = "wifi"
            if state == "wifi_entry":
                self.wifi_ui.start_join("NEIGHBOR 5G")
                self.wifi_ui.text = "sunshine42"
        elif state in ("power", "shutdown"):
            self.screen = state
        elif state in SETUP_STATES:
            self.setup_ui.start(s["name"] or ("DAD" if self.demo else ""), s.get("address"))
            step, page = SETUP_STATES[state]
            self.setup_ui.step, self.setup_ui.guide_page = STEPS.index(step), page
            self.screen = "setup"
        elif state in STARTOVER_STATES:
            self.startover_page = STARTOVER_STATES[state]
            self.screen = "startover"
        self.after_boot = "flight"
        self.render(s, now, wall, tracks)
        if self.panel == "aircraft":  # route lookups are async; render once more
            time.sleep(0.2)
            self.render(s, now, wall, tracks)
        self.compose(1.0, s)
        # with --size, save what that screen would show; otherwise the frame itself
        pygame.image.save(self.display if getattr(self.args, "size", None) else self.frame, path)
        pygame.quit()


def _size(text):
    try:
        w, h = (int(v) for v in text.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError("use WIDTHxHEIGHT, e.g. 800x480")
    if w < 320 or h < 200:
        raise argparse.ArgumentTypeError("too small")
    return w, h


def main(argv=None):
    p = argparse.ArgumentParser(prog="radar", description="Overhead radar display")
    p.add_argument("--windowed", action="store_true", help="run in a window (development)")
    p.add_argument("--demo", action="store_true", help="sample traffic and weather, no network")
    p.add_argument("--screenshot", metavar="PNG", help="render one frame to a file and exit")
    p.add_argument("--state", default="flight", choices=STATES, help="screen for --screenshot")
    p.add_argument("--size", type=_size, metavar="WxH",
                   help="window/screenshot size, e.g. 800x480 to preview a smaller screen")
    p.add_argument("--setup", action="store_true",
                   help="open the welcome setup after the boot screen, as on a first start")
    p.add_argument("--no-wifi", action="store_true",
                   help="with --demo: start with the Wi-Fi down (the password is radar1234)")
    p.add_argument("--verbose", action="store_true")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    app = App(args)
    if args.screenshot:
        app.screenshot(args.state, args.screenshot)
        return 0
    return app.run()


if __name__ == "__main__":
    sys.exit(main())
