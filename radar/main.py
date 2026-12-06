"""Overhead radar: app loop, screen states, touch input."""

import argparse
import datetime as dt
import logging
import math
import os
import sys
import time

from . import config, greeting, model, power
from .clock import ClockSync
from .data.routes import RouteCache
from .layouts.base import BootView, View, animate_dots, dots
from .net.wifi import FakeBackend, WifiManager
from .sdnotify import notify
from .settings.store import Store
from .settings.web import SettingsServer
from .updater import RESTART_EXIT_CODE, Updater
from .wifi_ui import WifiUI

log = logging.getLogger("radar")

W, H = config.SCREEN_W, config.SCREEN_H
FPS_ANIM, FPS_IDLE = 15, 5
PINCH_STEP = 1.3          # fingers spread or close this much: one range step
DEMO_CYCLE_S = 30         # --demo swaps radar and weather this often, to see it work
APPLY_SHOW_S = 0.6        # a setting that rebuilds the screen shows . . . this long first
SWIPE_PX = 40             # a finger that slides further isn't a tap
LOST_CLOSE_S = 60          # close the detail panel this long after a plane vanishes
BOOT_MIN_S, BOOT_MAX_S = 4.0, 14.0
FADE_S = 0.5
STATES = ("boot", "flight", "aircraft", "aircraft2", "weather", "conditions", "menu", "phone",
          "about", "wifi", "wifi_entry", "power", "shutdown")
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
        self.panel_page = 0          # aircraft panel page
        self.menu_page = None        # None | "phone" (QR code)
        self.selected_hex = None
        self.last_track = None
        self.lost_since = None
        self.pressed = (None, 0.0)
        self.boot_start = time.monotonic()
        self.boot_wait_for_data = True
        self.fade = 0.0
        self.fade_dir = 1          # +1 fading in, -1 fading out (boot -> radar)
        self.running = True
        self._settings_rev = -1
        self._settings = None
        self._header_key = None
        self._header = ""
        self._qr = (None, None)
        self._last_finger = 0.0
        self.fingers = {}               # (touch id, finger id) -> (x, y) on the frame
        self.pinch_d0 = None            # finger spread when the last zoom step happened
        self.tap_pending = None         # first finger's position, tapped when it lifts
        self._was_asleep = False
        self._dirty = True
        self.applying = None            # (setting, value, since): shows . . . first
        self.locked = False             # LOCK: stay on this screen, keep this zoom
        self.side_hidden = False        # Console / LCARS: side column hidden
        self.cycle_at = None            # when the screens swap next (None: restart timer)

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

    def header(self, s, wall):
        synced = self.clock.synced
        key = (wall.date(), wall.hour, s["name"], s["birthday"], s["holiday_country"], synced)
        if key != self._header_key:
            self._header = greeting.header_text(wall, s["name"], s["birthday"],
                                                s["holiday_country"], clock_ok=synced)
            self._header_key = key
        return self._header

    # ---------------------------------------------------------------- pygame
    def init_display(self):
        import pygame
        if self.args.screenshot:
            os.environ["SDL_VIDEODRIVER"] = "dummy"
        pygame.display.init()
        pygame.font.init()
        if self.args.windowed or self.args.screenshot:
            self.display = pygame.display.set_mode((W, H))
        else:
            self.display = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
            pygame.mouse.set_visible(False)
        pygame.display.set_caption("Overhead")
        dw, dh = self.display.get_size()
        self.origin = ((dw - W) // 2, (dh - H) // 2)
        if (dw, dh) != (W, H):
            log.warning("display is %dx%d; drawing %dx%d centered", dw, dh, W, H)
        self.frame = pygame.Surface((W, H)).convert()
        self.scan = pygame.Surface((W, H)).convert()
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
            return ("ADS-B LIMIT", "warn")
        if not snap.ok_time:
            return ("NO LINK", "warn") if snap.failures >= 2 else ("ACQUIRING", "dim")
        age = now - snap.ok_time
        if age > max(60, 3 * getattr(self.feed, "interval", s["refresh_s"])):
            return (f"OFFLINE {int(age // 60)} MIN", "warn")
        return ("ADS-B LIVE", "dim")

    def wx_status(self, s, now):
        w = self.weather
        if self.demo:
            return ("SAMPLE DATA", "dim")
        if s.get("lat") is None:
            return ("SET HOME: MENU", "warn")
        if w.radar is None:
            return ("WX OFFLINE", "warn") if w.radar_error else ("ACQUIRING", "dim")
        if now - w.radar_ok_time > 20 * 60:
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
        if self.args.screenshot:
            url, short = "http://192.168.1.50:8080/?k=demo-key", "192.168.1.50:8080"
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
            "url_short": short or "", "home": home, "home_color": home_color,
            # every menu item by slot; layouts/base.py MENU_GRID places them
            "items": {
                "view": ("view", "VIEW", "ROSE>" if s["view"] == "rose" else "ARC>", "text"),
                "range": ("range", "RANGE", f"{s['range_nm']:g} NM", "text"),
                "style": ("style", "STYLE", dots(t) if self.applying else
                          self.style_names().get(s.get("style"), "COCKPIT") + ">", "text"),
                "theme": ("theme", "PALETTE", self.theme(s).name + ">", "text"),
                "glow": ("glow", "GLOW", s.get("glow", "soft").upper() + ">", "text"),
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

    def build_view(self, s, now, wall, tracks):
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
        return View(
            settings=s, theme=theme, screen=self.screen if self.screen != "boot" else
            self.after_boot, panel=self.panel, header=self.header(s, wall), tracks=tracks,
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
            side_hidden=self.side_hidden, airports=airports)

    # ---------------------------------------------------------------- boot
    def boot_lines(self, s):
        snap = self.feed.snapshot
        lines = []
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
            self._boot_greeting = (self.header(s, wall) if s["greeting"] else "", at)
        g, chosen_at = self._boot_greeting or ("", t)
        return BootView(theme=self.theme(s), version=config.read_version(), greeting=g,
                        lines=self.boot_lines(s), t=t,
                        type_start=max(BootView.type_start, chosen_at))

    def boot_ready(self, b, s):
        snap = self.feed.snapshot
        data = (snap.ok_time > 0 or snap.failures >= 2 or s.get("lat") is None
                or not self.boot_wait_for_data)
        if self._boot_greeting is None:
            return b.t > BOOT_MAX_S  # still waiting for the clock
        typed = b.type_start + len(b.greeting) * b.char_time + 1.5 if b.greeting else 1.5
        return (b.t >= max(BOOT_MIN_S if b.greeting else 1.5, typed) and data) or b.t > BOOT_MAX_S

    def start_boot(self, wait_for_data):
        self.screen = "boot"
        self.boot_start = time.monotonic()
        self.boot_wait_for_data = wait_for_data
        self._boot_greeting = None
        self._boot_synced = self.clock.synced
        self.fade, self.fade_dir = 0.0, 1

    # ---------------------------------------------------------------- input
    def close_panel(self):
        self.panel = None
        self.panel_page = 0
        self.menu_page = None
        self.selected_hex = None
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
        self._last_finger = time.monotonic()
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
        elif kind == "page":
            self.panel_page = (self.panel_page + 1) % 2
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
        elif kind == "kbd":
            self.wifi_ui.press(action[1])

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
    def check_wifi(self, now):
        st = self.wifi.state
        if not st.supported or self.screen in ("boot", "power", "shutdown"):
            return
        lost = (not st.connected and st.disconnected_since is not None
                and now - st.disconnected_since > self.wifi_lost_s)
        if lost and self.screen != "wifi" and self.wifi_dismissed_for != st.disconnected_since:
            log.info("Wi-Fi lost; showing Wi-Fi setup")
            self.open_wifi("lost")
        elif (self.screen == "wifi" and self.wifi_ui.reason == "lost" and st.connected
              and self.wifi_ui.mode == "list" and not st.busy):
            # back online: show "CONNECTED" for a moment, then return to the radar
            if self.wifi_ok_since is None:
                self.wifi_ok_since = now
            elif now - self.wifi_ok_since > 2.5:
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

    def handle(self, ev, view):
        import pygame
        if ev.type == pygame.QUIT:
            self.running = False
        elif ev.type == pygame.KEYDOWN:
            typing = self.screen == "wifi" and self.wifi_ui.mode == "entry"
            ctrl = ev.mod & pygame.KMOD_CTRL
            if ctrl and ev.key in (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS):
                self.zoom(-1)                      # Ctrl + plus zooms in
            elif ctrl and ev.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                self.zoom(+1)
            elif self.screen == "power" and ev.key == pygame.K_ESCAPE:
                self.power_key("CANCEL")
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
        sx, sy = self.shift
        return (x - self.origin[0] - sx, y - self.origin[1] - sy)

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

    def compose(self, level, s):
        import pygame
        if level < 0.999:
            k = max(0, min(255, round(255 * level)))
            self.frame.fill((k, k, k), special_flags=pygame.BLEND_RGB_MULT)
        if s.get("scanlines"):
            self.frame.blit(self.scan, (0, 0), special_flags=pygame.BLEND_RGB_MULT)
        self.shift = power.pixel_shift(s.get("pixel_shift", True))
        self.display.fill((0, 0, 0))
        self.display.blit(self.frame, (self.origin[0] + self.shift[0],
                                       self.origin[1] + self.shift[1]))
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
            for ev in pygame.event.get():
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
                    pygame.display.flip()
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
        self.after_boot = "flight"
        self.render(s, now, wall, tracks)
        if self.panel == "aircraft":  # route lookups are async; render once more
            time.sleep(0.2)
            self.render(s, now, wall, tracks)
        self.compose(1.0, s)
        pygame.image.save(self.frame, path)
        pygame.quit()


def main(argv=None):
    p = argparse.ArgumentParser(prog="radar", description="Overhead radar display")
    p.add_argument("--windowed", action="store_true", help="run in a window (development)")
    p.add_argument("--demo", action="store_true", help="sample traffic and weather, no network")
    p.add_argument("--screenshot", metavar="PNG", help="render one frame to a file and exit")
    p.add_argument("--state", default="flight", choices=STATES, help="screen for --screenshot")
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
