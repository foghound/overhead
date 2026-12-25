"""Cockpit layout (Direction C): a 1988 glass-cockpit navigation display.

Geometry follows the mockups in mockups/cockpit-*, re-sized for the real
panel: a 5" 1024x600 screen is ~237 pixels per inch, so text is ~1.5x the
original mockups and the soft keys are 78 px (8 mm) tall.

Radar views have two scales: `s` for geometry (radius 430 = 1.0, the
original SVG), `ts` for text on the scale, and `ss` for traffic symbols.
"""

import datetime as dt
import math

import pygame

from .. import config, model
from .. import units as U
from ..gfx import draw as D
from ..gfx.text import ADD
from ..greeting import clock_text
from ..icons import ICON_CACHE, icon_for, icon_label
from .base import (AIRPORT_TABS, MENU_ROWS, Layout, airport_facts, airport_labels,
                   airport_symbols, board_empty, board_note, board_rows, fit_header, menu_columns,
                   nearest)
from .power_page import PowerPage, power_softkeys
from .setup_page import SetupPage, setup_softkeys, startover_softkeys
from .wifi_page import WifiPage, wifi_softkeys

W, H = config.SCREEN_W, config.SCREEN_H
PANEL = pygame.Rect(532, 100, 476, 398)      # CDU panel (right side)
PX0, PX1 = PANEL.x + 18, PANEL.right - 18    # panel content left/right
TITLE_Y = PANEL.y + 37                       # panel title baseline
# (name, label[, slots]) in a 5-slot row
KEYS = [("TFC", "TFC"), ("WX", "WX"), ("RNG_UP", "RNG ▲"), ("RNG_DN", "RNG ▼"), ("MENU", "MENU")]
KEY_SLOTS = 5
KEY_Y, KEY_H, KEY_GAP, KEY_X0 = 510, 78, 10, 16
KEY_W = (W - 2 * KEY_X0 - KEY_GAP * (KEY_SLOTS - 1)) / KEY_SLOTS
TAP_RADIUS = 44
RADAR_TOP = 96                               # radar area: below the header, above the keys
STATUS_X = 996
ARC_HALF = 50                                # arc spans heading +/- 50 deg
CARDINAL = {0: "N", 90: "E", 180: "S", 270: "W"}
WX_NAMES = ("LIGHT", "MOD", "HEAVY", "EXTREME")
MENU_Y0, MENU_PITCH = 172, 66                # menu rows (label baselines)
HEADER_SIZE = 28                             # greeting (top left) and time (top right)
GLOW_LEVELS = {"off": 0.0, "soft": 0.45, "full": 1.0}
ICON_SIZE = 96                               # aircraft panel: the type icon


class Geom:
    def __init__(self, cx, cy, r, mode, heading, clip, ts, ss, half=ARC_HALF):
        self.cx, self.cy, self.r, self.mode, self.heading = cx, cy, r, mode, heading
        self.half = half                              # arc mode: spans heading +/- half
        self.s = r / (430 if mode == "arc" else 212)   # geometry scale vs the mockup SVG
        self.ts, self.ss = ts, ss                     # text and symbol scale
        self.clip = clip
        self.key = (cx, cy, r, mode, heading, ts, half)

    def pos(self, bearing, dist, rng):
        return D.polar(self.cx, self.cy, dist / rng * self.r, bearing - self.heading)

    def heading_box(self):
        """The box with the heading in it, just above the scale."""
        box = pygame.Rect(0, 0, round(54 * self.ts), round(24 * self.ts))
        box.midbottom = (round(self.cx), round(self.top - 20 * self.s))
        return box

    @property
    def top(self):
        return self.cy - self.r


def ring_values(rng):
    if rng % 3 == 0:
        return [rng / 3, 2 * rng / 3]
    return [rng / 2]


def key_rect(i, span=1):
    w = span * KEY_W + (span - 1) * KEY_GAP
    return pygame.Rect(round(KEY_X0 + i * (KEY_W + KEY_GAP)), KEY_Y, round(w), KEY_H)


def lock_rect():
    """LOCK sits on its own, stacked right above MENU."""
    r = key_rect(KEY_SLOTS - 1)
    return r.move(0, -(KEY_H + KEY_GAP))


def view_rect():
    """VIEW sits on its own, stacked right above TFC (LOCK's twin on the left)."""
    return key_rect(0).move(0, -(KEY_H + KEY_GAP))


def key_rects(keys):
    """One rect per soft key; a key may span several of the 5 slots."""
    out, slot = [], 0
    for k in keys:
        span = k[2] if len(k) > 2 else 1
        out.append(key_rect(slot, span))
        slot += span
    return out


class Cockpit(Layout, WifiPage, PowerPage, SetupPage):
    def __init__(self, fonts):
        self.f = fonts
        self.glow_k = GLOW_LEVELS["soft"]   # set by the app from settings each frame
        self._scale_cache = {}
        self._wx_cache = {}
        self._fit_cache = {}
        self._sub_y = 81          # the line under the greeting (lower when it takes two)
        self._key_cache = {}
        self._sprite_cache = {}
        self._hits = []       # (hex, x, y) of drawn aircraft
        self._ap_hits = []    # (code, x, y, r) of drawn airports
        self._scale_rects = []  # where the scale's numbers are (labels avoid them)
        self._buttons = []    # (rect, action)
        self._qr_cache = {}

    # ------------------------------------------------------------------ geometry
    def geom(self, v):
        hdg = int(v.settings.get("arc_heading", 0)) % 360
        panel = v.panel is not None
        full = pygame.Rect(0, RADAR_TOP, W, KEY_Y - 4 - RADAR_TOP)
        left = pygame.Rect(0, RADAR_TOP, PANEL.x - 8, KEY_Y - 4 - RADAR_TOP)
        if v.settings.get("view") == "rose":
            if panel:
                return Geom(262, 302, 172, "rose", hdg, left, ts=1.0, ss=0.75)
            return Geom(512, 302, 192, "rose", hdg, full, ts=1.4, ss=0.95)
        if panel:
            return Geom(263, 487, 255, "arc", hdg, left, ts=0.9, ss=0.65)
        return Geom(512, 488, 390, "arc", hdg, full, ts=1.5, ss=1.0)

    # ------------------------------------------------------------------ frame
    def render(self, frame, v):
        th = v.theme
        self._buttons = []
        if v.screen == "wifi":
            self._hits = []
            self._render_wifi(frame, v)
            self._draw_keys(frame, v)
            return
        if v.screen in ("power", "shutdown"):
            self._hits = []
            self._render_power(frame, v)
            self._draw_keys(frame, v)
            return
        if v.screen in ("setup", "startover"):
            self._hits = []
            if v.screen == "setup":
                self._render_setup(frame, v)
            else:
                self._render_startover(frame, v)
            self._draw_keys(frame, v)
            return
        frame.fill(th.bg)
        g = self.geom(v)
        rng = v.settings["range_nm"]
        if v.screen == "weather" and v.wx_radar is not None:
            frame.blit(self._wx_layer(g, v.wx_radar, th, rng), (0, 0))
        frame.blit(self._scale_layer(g, th, rng), (0, 0), special_flags=ADD)
        drawn = 0
        self._ap_hits = []
        if v.screen == "flight":
            drawn = self._draw_traffic(frame, v, g, rng)
        else:
            self._hits = []
        self._draw_header(frame, v, drawn)
        if v.panel is None:
            self._draw_status(frame, v)
        elif v.panel == "aircraft":
            self._panel_aircraft(frame, v)
        elif v.panel == "airport":
            self._panel_airport(frame, v)
        elif v.panel == "conditions":
            self._panel_conditions(frame, v)
        elif v.panel == "menu":
            self._panel_menu(frame, v)
        self._draw_keys(frame, v)

    # ------------------------------------------------------------------ scale
    def _scale_layer(self, g, th, rng):
        key = (g.key, th.key, rng, self.glow_k)
        hit = self._scale_cache.get(key)
        if hit:
            surf, self._scale_rects = hit
            return surf
        if len(self._scale_cache) > 6:
            self._scale_cache.clear()
        rects = []
        surf = pygame.Surface((W, H), 0, 32)
        surf.fill((0, 0, 0))
        s, cx, cy, r, hdg = g.s, g.cx, g.cy, g.r, g.heading
        sc = th.scale
        if g.mode == "arc":
            b0, b1 = -ARC_HALF, ARC_HALF
            D.arc(surf, sc, cx, cy, r, b0, b1, 2 * s)
        else:
            b0, b1 = 0, 360
            D.arc(surf, sc, cx, cy, r, 0, 360, 2 * s)
        # ticks every 5 deg (true), long at 10s
        first = math.ceil((hdg + b0) / 5) * 5
        for tb in range(first, hdg + b1 + 1, 5):
            if g.mode == "rose" and tb >= hdg + 360:
                break
            rel = tb - hdg
            long_tick = tb % 10 == 0
            inner = r - (18 if long_tick else 10) * s
            D.line(surf, sc, D.polar(cx, cy, r, rel), D.polar(cx, cy, inner, rel), 2 * s)
        # bearing labels
        step = 10 if g.mode == "arc" else 30
        first = math.ceil((hdg + b0) / step) * step
        for tb in range(first, hdg + b1 + 1, step):
            rel = tb - hdg
            if g.mode == "arc" and abs(rel) < 5:
                continue  # the heading box shows this one
            if g.mode == "rose" and tb >= hdg + 360:
                break
            deg = tb % 360
            txt = CARDINAL.get(deg, str(deg // 10))
            t = self.f.text(txt, 16 * g.ts, sc, "bold")
            x, y = D.polar(cx, cy, r - 20 * s - 13 * g.ts, rel)
            if g.mode == "arc":
                rects.append(t.blit(surf, x, y, "center"))
            else:
                rects.append(t.blit_middle(surf, x, y, "center"))
        # range rings and their labels
        ring_col = D.fade(sc, 0.7)
        for val in ring_values(rng):
            rr = r * val / rng
            D.dashed_arc(surf, ring_col, cx, cy, rr, b0, b1, 6 * s, 8 * s, 1.5 * s)
            lb = -ARC_HALF if g.mode == "arc" else 225
            px, py = D.polar(cx, cy, rr, lb)
            rects.append(self.f.text(f"{val:g}", 14 * g.ts, th.label, "bold").blit(
                surf, px - 5 * g.ts, py + 6 * g.ts, "right"))
        # heading box + bug
        top = g.top
        box = g.heading_box()
        pygame.draw.rect(surf, sc, box, max(1, round(2 * s)))
        self.f.text(f"{hdg:03d}", 14 * g.ts, sc, "extrabold").blit_middle(surf, cx, box.centery,
                                                                           "center")
        D.polyline(surf, th.bug, [(cx - 8 * s, top - 16 * s), (cx, top - 4 * s),
                                  (cx + 8 * s, top - 16 * s)], 3 * s)
        # lubber line and home symbol
        lubber_top = top + (18 if g.mode == "arc" else 52) * s  # rose: clear of the N
        D.dashed_line(surf, D.fade(sc, 0.45), (cx, lubber_top), (cx, cy - 30 * s),
                      2 * s, 10 * s, 1)
        D.polyline(surf, sc, [(cx, cy - 28 * s), (cx + 12 * s, cy), (cx - 12 * s, cy)],
                   2.5 * s, closed=True)
        if self.glow_k:
            D.layer_glow(surf, 2, 0.5 * self.glow_k)
        self._scale_rects = [r.inflate(4, 4) for r in rects]
        self._scale_cache[key] = (surf, self._scale_rects)
        return surf

    # ------------------------------------------------------------------ weather
    def _wx_layer(self, g, radar, th, rng):
        key = (g.key, th.key, rng)
        hit = self._wx_cache.get(key)
        if hit and hit[0] is radar:
            return hit[1]
        # keep full + detail views of the current radar image; drop older images
        self._wx_cache = {k: v for k, v in self._wx_cache.items() if v[0] is radar}
        lut = [bytes((0, 0, 0, 0))]
        for i in range(4):
            c = th.wx[i]
            lut.append(bytes((c[0], c[1], c[2], th.wx_alpha[i])))
        n = radar.size
        raw = b"".join(lut[v] for v in radar.levels)
        img = pygame.image.frombuffer(raw, (n, n), "RGBA").copy()
        size = max(2, round(2 * radar.range_nm * g.r / rng))
        img = pygame.transform.smoothscale(img, (size, size))
        img = D.blur(img, max(2, round(size / n * 1.5)))  # soften pixel steps into cells
        if g.heading:
            img = pygame.transform.rotate(img, g.heading)
        layer = pygame.Surface((W, H), pygame.SRCALPHA, 32)
        layer.fill((0, 0, 0, 0))
        rect = img.get_rect(center=(round(g.cx), round(g.cy)))
        layer.blit(img, rect)
        mask = pygame.Surface((W, H), pygame.SRCALPHA, 32)
        mask.fill((0, 0, 0, 0))
        if g.mode == "arc":
            pts = [(g.cx, g.cy)] + D.arc_points(g.cx, g.cy, g.r, -g.half, g.half)
            pygame.draw.polygon(mask, (255, 255, 255, 255), pts)
        else:
            pygame.draw.circle(mask, (255, 255, 255, 255), (round(g.cx), round(g.cy)), round(g.r))
        layer.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        self._wx_cache[key] = (radar, layer)
        return layer

    # ------------------------------------------------------------------ traffic
    def _sprite(self, shape, color, s):
        key = (shape, tuple(color), s, self.glow_k)
        hit = self._sprite_cache.get(key)
        if hit:
            return hit
        size = int(math.ceil(30 * s)) | 1
        surf = pygame.Surface((size, size), 0, 32)
        surf.fill((0, 0, 0))
        c = size / 2
        if shape in ("diamond", "diamond_fill"):
            pts = [(c, c - 12 * s), (c + 10 * s, c), (c, c + 12 * s), (c - 10 * s, c)]
            if shape == "diamond_fill":
                pygame.draw.polygon(surf, color, pts)
                pygame.draw.aalines(surf, color, True, pts)
            else:
                D.polyline(surf, color, pts, 2 * s, closed=True)
        elif shape == "circle":
            pygame.draw.circle(surf, color, (c, c), 10 * s)
        elif shape == "square":
            q = 10 * s
            pygame.draw.rect(surf, color, pygame.Rect(round(c - q), round(c - q), round(2 * q),
                                                      round(2 * q)))
        if self.glow_k:
            surf, pad = D.with_glow(surf, 2, 0.55 * self.glow_k)
        else:
            pad = 0
        res = (surf, size / 2 + pad)
        self._sprite_cache[key] = res
        return res

    def _blit_sprite(self, frame, shape, color, s, x, y):
        surf, half = self._sprite(shape, color, s)
        frame.blit(surf, (round(x - half), round(y - half)), special_flags=ADD)

    def _draw_traffic(self, frame, v, g, rng):
        th, s = v.theme, g.ss
        units = v.settings["units"]
        detail = v.panel is not None
        sel_hex = v.selected.hex if v.selected else None
        self._hits = []
        items, sel_draw = [], None
        for t in v.tracks:
            x, y = g.pos(t.bearing, t.dist, rng)
            if not g.clip.collidepoint(x, y):
                continue
            self._hits.append((t.hex, x, y))
            if t.hex == sel_hex and v.panel == "aircraft":
                sel_draw = (t, x, y)
            else:
                items.append(self._style(t, x, y, th, g, rng, detail))
        taken = []
        if not detail:
            # most urgent, then nearest, traffic claims label space first
            for it in items:
                it["box"] = pygame.Rect(round(it["x"] - 12 * s), round(it["y"] - 13 * s),
                                        round(24 * s), round(26 * s))
            taken = [it["box"] for it in items] + list(self._scale_rects)
            for it in sorted(items, key=lambda it: (-model.THREAT_ORDER[it["t"].threat],
                                                    it["t"].dist)):
                it["labels"] = self._place_labels(it, taken, g, s)
        ap_col = D.fade(th.label, 0.45 if detail else 0.8)
        marks = airport_symbols(frame, v.airports, lambda d, b: g.pos(b, d, rng), ap_col,
                                8 * s, g.clip, taken, max(1, round(1.5 * s)),
                                v.selected_airport, th.selected)
        self._ap_hits = marks
        for it in items:  # symbols in z-order (alerts last, on top)
            if it["t"].threat != "emergency" or v.flash_on:
                self._blit_sprite(frame, it["shape"], it["col"], s, it["x"], it["y"])
        for it in items:
            for text, lx, base, anchor in it.get("labels", ()):
                text.blit(frame, lx, base, anchor)
        if not detail:
            airport_labels(frame, marks, lambda code: self.f.text(code, 11 * g.ts, ap_col, "bold"),
                           taken, g.clip)
        if sel_draw:
            t, x, y = sel_draw
            col = th.selected
            self._blit_sprite(frame, "diamond_fill", col, s, x, y)
            self._selection_box(frame, col, x, y, s)
            self._label(frame, t.ac.label, col, x + 28 * s, y + 8 * s, g, size=22 * g.ts,
                        weight="extrabold", flip_dx=56 * s)
        return len(self._hits)

    def _style(self, t, x, y, th, g, rng, detail):
        """Symbol and label for one track (TCAS-style). Altitude is in the
        aircraft panel: at this size, tags on every plane crowd the scope."""
        far = 0.7 if t.dist > rng * 2 / 3 else 1.0
        size = 13 * g.ts
        it = {"t": t, "x": x, "y": y, "cs": None}
        if t.threat == "emergency":
            it.update(shape="square", col=th.emergency)
            lab = t.ac.label + (f" {t.ac.squawk}" if t.ac.squawk else "")
            it["cs"] = self.f.text(lab, size, th.emergency, "bold")
            return it
        if t.threat == "close":
            col, shape, lab_col = th.alert, "circle", th.alert
        else:
            col = th.traffic.get(t.color, th.text)
            shape = "diamond_fill" if t.threat == "near" else "diamond"
            lab_col = th.text
        if detail:
            it.update(shape=shape, col=D.fade(col, 0.55))
            return it
        col = D.fade(col, far)
        lab_col = D.fade(th.warn if t.highlight else lab_col, far)
        lab = t.ac.label + (f" {t.ac.squawk}" if t.show_squawk else "")
        it.update(shape=shape, col=col, cs=self.f.text(lab, size, lab_col, "bold"))
        return it

    def _place_labels(self, it, taken, g, s):
        """Callsign right of the symbol (or left). Returns [] if both spots
        collide with labels already placed."""
        x, y, cs = it["x"], it["y"], it["cs"]
        first = None
        for side in ("right", "left"):
            out, rects = [], []
            if cs is not None:
                base = y + cs.cap / 2
                if side == "right":
                    lx, anchor, left = x + 18 * s, "left", x + 18 * s
                    if left + cs.width > g.clip.right - 2:
                        continue
                else:
                    lx, anchor, left = x - 18 * s, "right", x - 18 * s - cs.width
                    if left < g.clip.left + 2:
                        continue
                out.append((cs, lx, base, anchor))
                rects.append(pygame.Rect(round(left), round(base - cs.cap - 1),
                                         round(cs.width), round(cs.cap + 4)))
            others = [q for q in taken if q is not it["box"]]  # own symbol is fine
            if all(r.collidelist(others) < 0 for r in rects):
                taken.extend(rects)
                return out
            if first is None:
                first = (out, rects)
        if it["t"].threat == "emergency" and first:  # always labelled, even if crowded
            taken.extend(first[1])
            return first[0]
        return []

    def _label(self, frame, text, color, x, baseline, g, size, weight="bold", flip_dx=0):
        """Label to the right of a symbol, or to its left near the right edge."""
        t = self.f.text(text, size, color, weight)
        if x + t.width > g.clip.right - 4:
            t.blit(frame, x - flip_dx, baseline, "right")
        else:
            t.blit(frame, x, baseline)

    @staticmethod
    def _selection_box(frame, col, x, y, s):
        """Dashed square like the mockup's stroke-dasharray 10 20, offset 5."""
        half, dash, period, off = 20 * s, 10 * s, 30 * s, 5 * s
        side = 2 * half
        corners = [(x - half, y - half), (x + half, y - half), (x + half, y + half),
                   (x - half, y + half), (x - half, y - half)]
        width = max(1, round(3 * s))
        k = 0
        while k * period - off < 4 * side:
            a, b = max(0.0, k * period - off), min(4 * side, k * period - off + dash)
            k += 1
            for i in range(4):  # split the dash across the sides it touches
                s0, s1 = max(a, i * side), min(b, (i + 1) * side)
                if s1 <= s0:
                    continue
                (ax, ay), (bx, by) = corners[i], corners[i + 1]
                t0, t1 = (s0 - i * side) / side, (s1 - i * side) / side
                pygame.draw.line(frame, col, (ax + (bx - ax) * t0, ay + (by - ay) * t0),
                                 (ax + (bx - ax) * t1, ay + (by - ay) * t1), width)

    # ------------------------------------------------------------------ header / status
    def _draw_header(self, frame, v, drawn):
        th = v.theme
        self._header_text(frame, v)
        rng = v.settings["range_nm"]
        hdg = int(v.settings.get("arc_heading", 0)) % 360
        orient = "NORTH UP" if hdg == 0 else f"HDG {hdg:03d} UP"
        if v.screen == "flight":
            sub = f"TFC {drawn:02d} · RNG {rng:g} · {orient}"
        else:
            sub = f"WX · RNG {rng:g} · {orient}"
        self._sub_header(frame, th, sub)

    def _sub_header(self, frame, th, text, role="label"):
        self.f.text(text, 18, self._role(th, role), "bold", 2).blit(frame, 28, self._sub_y)

    def _header_text(self, frame, v, max_w=560):
        """Greeting top left, the time top right (the arc's heading box sits
        between them). A long greeting shrinks, then drops the name, then
        takes two lines."""
        th = v.theme
        self.f.text(clock_text(v.clock, v.settings.get("clock", "24"), v.clock_ok),
                    HEADER_SIZE, th.text, "bold", 2).blit(frame, STATUS_X, 51, "right")
        room = max_w
        if v.screen in ("flight", "weather"):
            box = self.geom(v).heading_box()
            if box.top < 86:             # full-screen scale: the box is up here too
                room = min(room, box.left - 28 - 16)
        glow, k = round(10 * min(1.0, self.glow_k + 0.15)), 0.6 * self.glow_k
        lines, size = fit_header(
            lambda t, sz: self.f.text(t, sz, th.active, "extrabold", 2).width,
            v.header, v.header_short, room, HEADER_SIZE, 22, 16, wrap=True,
            cache=self._fit_cache)
        ys = (51,) if len(lines) == 1 else (38, 62)
        for line, y in zip(lines, ys):
            self.f.text(line, size, th.active, "extrabold", 2, glow if k else 0, k).blit(frame, 28, y)
        self._sub_y = 81 if len(lines) == 1 else 86

    def _role(self, th, role):
        return getattr(th, role, th.dim)

    def _draw_status(self, frame, v):
        th = v.theme
        lines = []
        if v.screen == "flight":
            lines = list(model.alerts(v.tracks, v.settings["units"]))
            lines.append(v.feed_status)
        else:
            lines = [("WX  GAIN CAL", "active")]
            if v.wx_radar is not None and v.wx_radar.valid is not None:
                local = v.wx_radar.valid.astimezone()
                lines.append((f"SCAN {local:%H:%M}", "label"))
            lines.append(v.wx_status)
        y = 81                       # under the time, level with the sub-header
        for text, role in lines:
            if not text:
                continue
            dim = role == "dim"
            self.f.text(text, 15 if dim else 19, self._role(th, role), "regular" if dim else "bold",
                        2).blit(frame, STATUS_X, y, "right")
            y += 25
        if v.screen == "weather":
            y = max(y + 4, 160)
            for i in range(3, -1, -1):
                self.f.text(f"{WX_NAMES[i]} ■", 17, th.wx[i], "bold", 2).blit(frame, STATUS_X, y,
                                                                             "right")
                y += 28

    # ------------------------------------------------------------------ panels
    def _panel_frame(self, frame, th):
        pygame.draw.rect(frame, th.panel_bg, PANEL)
        pygame.draw.rect(frame, th.panel_border, PANEL, 2)

    def _title(self, frame, th, left, right=None, right_role="label"):
        t = self.f.text(left, 26, th.active, "extrabold", 2)
        t.blit(frame, PX0, TITLE_Y)
        if right:
            return self.f.text(right, 15, self._role(th, right_role), "bold", 2).blit(
                frame, PX1, TITLE_Y, "right")
        return None

    def _label_text(self, frame, th, text, x, y, anchor="left"):
        self.f.text(text, 15, th.label, "regular", 2).blit(frame, x, y, anchor)

    def _pair(self, frame, th, y, l_label, r_label, l_val, r_val, l_col=None, r_col=None):
        """Label row at baseline y, values 38 px below (CDU style, left/right)."""
        self._label_text(frame, th, l_label, PX0, y)
        self._label_text(frame, th, r_label, PX1, y, "right")
        self.f.text(l_val, 30, l_col or th.text, "bold", 1).blit(frame, PX0, y + 38)
        self.f.text(r_val, 30, r_col or th.text, "bold", 1).blit(frame, PX1, y + 38, "right")

    def _return_key(self, frame, th, action=("close",), top_right=False):
        t = self.f.text("<RETURN", 22, th.text, "bold", 1)
        if top_right:
            r = t.blit(frame, PX1, TITLE_Y, "right")
        else:
            r = t.blit(frame, PX0, PANEL.bottom - 22)
        self._buttons.append((r.inflate(48, 36), action))

    def _panel_aircraft(self, frame, v):
        """Two pages (tap the page number): the basics, then the rest."""
        th, units = v.theme, v.settings["units"]
        self._panel_frame(frame, th)
        t = v.selected
        if t is None:
            self._title(frame, th, "NO TRAFFIC")
            self._return_key(frame, th)
            return
        ac = t.ac
        page = v.panel_page % 2
        title = f"{ac.label} LOST" if v.selected_lost else ac.label
        status, route = v.route
        if page == 0:
            # the aircraft's icon, its callsign and what it is, then the numbers
            self._aircraft_heading(frame, th, t, title)
            self.f.text("1/2 >", 15, th.label, "bold", 2).blit(frame, PX1, TITLE_Y, "right")
        else:
            self._title(frame, th, title, "2/2 >")
        self._buttons.append((pygame.Rect(PANEL.centerx, PANEL.y + 2, PANEL.w // 2 - 2, 56),
                              ("page",)))
        if page == 0:
            if status == "ok" and route:
                o, d = route.origin, route.dest
                self._pair(frame, th, 246, "ORIGIN", "DEST", o.icao or o.iata, d.icao or d.iata,
                           th.selected, th.selected)
            else:
                self._pair(frame, th, 246, "ORIGIN", "DEST", "----", "----", th.faint, th.faint)
            self._pair(frame, th, 310, "ALTITUDE", "GROUND SPD",
                       U.altitude(ac.alt, units, ac.on_ground), U.speed(ac.gs, units),
                       th.active, th.active)
            sq_col = th.emergency if ac.is_emergency else (th.warn if t.highlight else th.text)
            self._pair(frame, th, 374, "HEADING", "SQUAWK", U.heading(ac.track),
                       ac.squawk or "----", None, sq_col)
        else:
            self._pair(frame, th, 162, "VERT SPD", "DISTANCE", U.vertical_speed(ac.vrate, units),
                       U.distance(t.dist, units))
            self._pair(frame, th, 226, "REG", "BEARING", ac.reg or "---",
                       f"{round(t.bearing) % 360:03d}°")
            from ..data.routes import short_airport_name
            ok = status == "ok" and route
            for y, label, ap in ((290, "FROM", route.origin if ok else None),
                                 (354, "TO", route.dest if ok else None)):
                self._label_text(frame, th, label, PX0, y)
                name = short_airport_name(ap.name, 26) if ap else "---"
                self.f.text(name, 24, th.selected if ap else th.faint, "bold", 1).blit(
                    frame, PX0, y + 34)
        if ac.is_emergency and v.flash_on:
            why = {"7500": "HIJACK", "7600": "RADIO FAILURE", "7700": "EMERGENCY"}.get(
                ac.squawk, "EMERGENCY")
            self.f.text(why, 19, th.emergency, "bold", 2).blit(frame, PX0, 444 if page == 0 else 428)
        self._return_key(frame, th)
        note = {"ok": "ROUTE MAY VARY", "pending": "LOOKING UP ROUTE"}.get(status,
                                                                         "ROUTE UNAVAILABLE")
        self.f.text(note, 15, th.grey, "regular", 2).blit(frame, PX1, PANEL.bottom - 22, "right")

    def _aircraft_heading(self, frame, th, t, title, x0=None, y0=None):
        """Top of the aircraft panel: its type icon in its traffic color, the
        callsign beside it, and KIND · TYPE under that (as in the mockup)."""
        x0 = PANEL.x if x0 is None else x0
        y0 = PANEL.y if y0 is None else y0
        ac = t.ac
        col = th.emergency if ac.is_emergency else th.traffic.get(t.color, th.text)
        img = ICON_CACHE.get(icon_for(ac, t.kind), ICON_SIZE, col)
        if img is not None:
            frame.blit(img, (x0 + 12, y0 + 10))
        tx = x0 + 22 + ICON_SIZE
        size = 30
        room = PX1 - 70 - tx            # leave the page number room
        tt = self.f.text(title, size, th.active, "extrabold", 2)
        while tt.width > room and size > 20:
            size -= 2
            tt = self.f.text(title, size, th.active, "extrabold", 2)
        tt.blit(frame, tx, y0 + 50)
        line = icon_label(ac, t.kind)
        sub = self.f.text(line, 17, th.label, "bold", 2)
        if sub.width > PX1 - tx:
            sub = self.f.text(line, 15, th.label, "bold", 1)
        sub.blit(frame, tx, y0 + 82)
        pygame.draw.line(frame, th.rule, (PX0 - 4, y0 + 118), (PX1 + 4, y0 + 118))

    def _panel_airport(self, frame, v):
        """The airport: name, where it is, its longest runway, then the planes
        on the radar flying to it (INBOUND) or from it (OUTBOUND)."""
        th = v.theme
        self._panel_frame(frame, th)
        if v.airport is None:
            self._title(frame, th, "NO AIRPORT")
            self._return_key(frame, th)
            return
        from ..data.routes import short_airport_name
        f = airport_facts(v)
        self._title(frame, th, f["code"], f["city"])
        self.f.text(short_airport_name(f["name"], 30), 22, th.selected, "bold", 1).blit(
            frame, PX0, 172)
        self._label_text(frame, th, f"ELEV {f['elev']}", PX0, 204)
        self._label_text(frame, th, f["where"], PX1, 204, "right")
        self._label_text(frame, th, f"RWY {f['rwy']}", PX0, 228)
        tab, rows, counts = board_rows(v)
        x = PX0
        for i, name in enumerate(AIRPORT_TABS):
            on = i == tab
            t = self.f.text(f"{name} {counts[i]}", 19, th.active if on else th.label, "bold", 2)
            r = t.blit(frame, x, 270)
            if on:
                pygame.draw.line(frame, th.active, (r.x, 278), (r.right, 278), 2)
            self._buttons.append((r.inflate(24, 30), ("tab", i)))
            x = r.right + 36
        pygame.draw.line(frame, th.panel_border, (PX0, 286), (PX1, 286))
        if not rows:
            self.f.text(board_empty(v, tab), 17, th.faint, "bold", 2).blit(frame, PX0, 322)
        for i, (hx, cs, other, gap, alt) in enumerate(rows[:5]):
            y = 316 + i * 30
            self.f.text(cs, 20, th.text, "bold", 1).blit(frame, PX0, y)
            self.f.text(other, 20, th.selected, "bold", 1).blit(frame, PX0 + 132, y)
            self.f.text(gap, 18, th.label, "regular", 1).blit(frame, PX0 + 200, y)
            self.f.text(alt, 18, th.active, "bold", 1).blit(frame, PX1, y, "right")
            self._buttons.append((pygame.Rect(PX0 - 8, y - 22, PX1 - PX0 + 16, 30),
                                  ("select", hx)))
        self._return_key(frame, th)
        self.f.text(board_note(v), 15, th.grey, "regular", 2).blit(frame, PX1, PANEL.bottom - 22,
                                                                   "right")

    def _panel_conditions(self, frame, v):
        th, units = v.theme, v.settings["units"]
        metric = U.metric(units)
        self._panel_frame(frame, th)
        c = v.conditions
        self._title(frame, th, "WX NOW")
        self._return_key(frame, th, top_right=True)
        if c is None:
            self.f.text(v.cond_status or "NO DATA", 19, th.warn, "bold", 2).blit(frame, PX0, 180)
            return
        self._label_text(frame, th, "TEMP", PX0, 173)
        self._label_text(frame, th, "CONDITION", PX1, 173, "right")
        self.f.text(U.temp(c.temp, units), 42, th.active, "bold", 1).blit(frame, PX0, 221)
        size = 30
        cond = self.f.text(c.condition or "---", size, th.text, "bold", 1)
        while cond.width > 250 and size > 18:
            size -= 1
            cond = self.f.text(c.condition or "---", size, th.text, "bold", 1)
        cond.blit(frame, PX1, 212, "right")
        # hi / lo, wind
        self._label_text(frame, th, "HI / LO", PX0, 248)
        self._label_text(frame, th, "WIND", PX1, 248, "right")
        x = PX0
        for txt, col in ((U.temp(c.hi, units, False), th.warn), ("/", th.text),
                         (U.temp(c.lo, units, False), th.label)):
            tt = self.f.text(txt, 30, col, "bold", 1)
            tt.blit(frame, x, 286)
            x += tt.width + 1
        self.f.text(self._wind(c), 30, th.text, "bold", 1).blit(frame, PX1, 286, "right")
        # precip, humidity
        if c.precip_1h is None:
            pr = "---"
        else:
            pr = f"{c.precip_1h:.1f} MM" if metric else f"{c.precip_1h:.2f} IN"
        hum = "---" if c.humidity is None else f"{c.humidity:.0f}%"
        self._pair(frame, th, 312, "PRECIP 1H", "HUMIDITY", pr, hum)
        pygame.draw.line(frame, th.panel_border, (PX0, 368), (PX1, 368), 1)
        self._label_text(frame, th, "NEXT 24 HRS", PX0, 390)
        temps = [f[1] for f in c.forecast if f[1] is not None]
        warm = max(temps) - 2 if temps and max(temps) - min(temps) > 4 else None
        cols = c.forecast[:6]
        col_w = (PX1 - PX0 - 64) / max(1, len(cols))
        rows = (("HR", 418), ("°C" if metric else "°F", 450), ("POP", 482))
        for label, y in rows:
            self.f.text(label, 15, th.label, "bold", 2).blit(frame, PX0, y)
        for i, (hh, tmp, pop) in enumerate(cols):
            cx = PX0 + 64 + col_w * (i + 0.5)
            self.f.text(hh, 22, th.grey, "bold").blit(frame, cx, 418, "center")
            tcol = th.warn if warm is not None and tmp is not None and tmp >= warm else th.text
            self.f.text("--" if tmp is None else f"{round(tmp)}", 22, tcol, "bold").blit(
                frame, cx, 450, "center")
            if pop is None:
                pcol, ptxt = th.faint, "--"
            else:
                pcol = th.label if pop >= 50 else (th.text if pop >= 20 else th.faint)
                ptxt = f"{round(pop)}"
            self.f.text(ptxt, 22, pcol, "bold").blit(frame, cx, 482, "center")

    @staticmethod
    def _wind(c):
        if c.wind is None:
            return "---"
        if c.wind < 1:
            return "CALM"
        s = f"{round(c.wind_dir or 0) % 360:03d}°/{round(c.wind):02d}"
        if c.gust is not None and c.gust >= c.wind + 5:
            s += f"G{round(c.gust):02d}"
        return s

    @staticmethod
    def _vis(c, metric):
        if c.visibility_m is None:
            return "---"
        if metric:
            km = c.visibility_m / 1000
            return "10+ KM" if km >= 10 else f"{km:.0f} KM" if km >= 3 else f"{km:.1f} KM"
        mi = c.visibility_m / 1609.34
        return "10+ SM" if mi >= 10 else f"{mi:.0f} SM" if mi >= 3 else f"{mi:.1f} SM"

    def _qr_surface(self, matrix, th, box):
        key = (id(matrix), box)
        hit = self._qr_cache.get(key)
        if hit:
            return hit
        self._qr_cache.clear()
        n = len(matrix)
        cell = max(1, box // n)
        surf = pygame.Surface((n * cell, n * cell))
        surf.fill((244, 246, 247))
        for y, row in enumerate(matrix):
            for x, on in enumerate(row):
                if on:
                    surf.fill((0, 0, 0), (x * cell, y * cell, cell, cell))
        self._qr_cache[key] = surf
        return surf

    def _panel_menu(self, frame, v):
        """CDU-style page: line select items down both sides. PHONE SETUP opens
        the QR code on its own page."""
        th, m = v.theme, v.menu
        self._panel_frame(frame, th)
        if m.get("page") == "phone":
            self._menu_phone(frame, v)
            return
        if m.get("page") == "about":
            self._menu_about(frame, v)
            return
        self._title(frame, th, "MENU")
        self._return_key(frame, th, top_right=True)
        for col, items in enumerate(menu_columns(m.get("items", {}), "view")):
            x, anchor = (PX0, "left") if col == 0 else (PX1, "right")
            for i, (item, label, value, role) in enumerate(items):
                y = MENU_Y0 + i * MENU_PITCH
                self._label_text(frame, th, label, x, y, anchor)
                self.f.text(value, 22, self._role(th, role), "bold", 1).blit(frame, x, y + 30,
                                                                             anchor)
                if item:
                    bx = PANEL.x + 4 if col == 0 else PANEL.centerx + 2
                    self._buttons.append((pygame.Rect(bx, y - 20, PANEL.w // 2 - 6, 60),
                                          ("menu", item)))
        msg = m.get("message")
        if msg:  # update status, under the left column
            self.f.text(msg, 15, th.warn, "bold", 1).blit(
                frame, PX0, MENU_Y0 + (MENU_ROWS - 1) * MENU_PITCH + 56)

    def _menu_about(self, frame, v):
        th, m = v.theme, v.menu
        self._title(frame, th, "ABOUT", f"V{m.get('version', '')}")
        y_qr, x_text = 152, PX0 + 220
        if m.get("qr"):
            q = self._qr_surface(m["qr"], th, 200)
            frame.blit(q, (PX0, y_qr))
            x_text = PX0 + q.get_width() + 22
        self.f.text("OVERHEAD", 19, th.text, "bold", 1).blit(frame, x_text, y_qr + 24)
        self.f.text("RADAR", 19, th.text, "bold", 1).blit(frame, x_text, y_qr + 52)
        self._label_text(frame, th, "MADE BY", x_text, y_qr + 100)
        self.f.text(m.get("author", ""), 22, th.active, "bold", 1).blit(frame, x_text, y_qr + 130)
        url = m.get("author_url", "").replace("https://", "").upper()
        self.f.text(url, 15, th.grey, "regular", 1).blit(frame, PX0, 420)
        self._return_key(frame, th, action=("menu", "back"))

    def _menu_phone(self, frame, v):
        th, m = v.theme, v.menu
        self._title(frame, th, "PHONE SETUP")
        y_qr = 152
        x_text = PX0
        if m.get("qr"):
            q = self._qr_surface(m["qr"], th, 230)
            frame.blit(q, (PX0, y_qr))
            x_text = PX0 + q.get_width() + 22
        else:
            self.f.text("NO WI-FI", 22, th.warn, "bold", 1).blit(frame, PX0, y_qr + 40)
            x_text = PX0 + 200
        for i, line in enumerate(("SCAN WITH", "A PHONE", "CAMERA")):
            self.f.text(line, 19, th.text, "bold", 1).blit(frame, x_text, y_qr + 24 + i * 28)
        url = m.get("url_short", "")
        if url:
            self._label_text(frame, th, "OR GO TO", x_text, y_qr + 130)
            self.f.text(url, 15, th.text, "bold", 0).blit(frame, x_text, y_qr + 154)
        if m.get("pair_code"):
            self._label_text(frame, th, "ACCESS CODE", x_text, y_qr + 190)
            self.f.text(m["pair_code"], 26, th.active, "extrabold", 3).blit(frame, x_text,
                                                                           y_qr + 222)
        self.f.text(m.get("home", ""), 15, m.get("home_color") or th.grey, "regular", 1).blit(
            frame, PX0, 420)
        self._return_key(frame, th, action=("menu", "back"))

    # ------------------------------------------------------------------ soft keys
    @staticmethod
    def softkeys(v):
        """(keys, active key name) for the current screen."""
        if v.screen == "wifi":
            return wifi_softkeys(v.wifi_ui), None
        if v.screen in ("power", "shutdown"):
            return power_softkeys(v.screen), None
        if v.screen == "setup":
            return setup_softkeys(v.setup_ui)
        if v.screen == "startover":
            return startover_softkeys(v.startover)
        if v.panel == "menu":
            return KEYS, "MENU"
        return KEYS, "WX" if v.screen == "weather" else "TFC"

    def _draw_keys(self, frame, v):
        keys, active = self.softkeys(v)
        key = (tuple(keys), active, v.pressed, v.theme.key, v.locked)
        surf = self._key_cache.get(key)
        if surf is None:
            if len(self._key_cache) > 16:
                self._key_cache.clear()
            surf = self._render_keys(v.theme, keys, active, v.pressed, v.locked)
            self._key_cache[key] = surf
        frame.blit(surf, (0, KEY_Y - 6))
        if self._lock_shown(v):
            self._key(frame, v.theme, lock_rect(), "LOCKED" if v.locked else "LOCK",
                      v.locked or v.pressed == "LOCK", v.theme.wx[3] if v.locked else None)
            view = "ROSE" if v.settings.get("view") == "rose" else "ARC"
            self._key(frame, v.theme, view_rect(), f"VIEW {view}", v.pressed == "view")

    @staticmethod
    def _lock_shown(v):
        """On the radar screens, while no panel covers that corner."""
        return v.screen in ("flight", "weather") and v.panel is None

    def _key(self, surf, th, r, label, on, lit=None, fill=None):
        if fill is not None:   # a key that acts at once (START RADAR) or can't be undone (RESET)
            pygame.draw.rect(surf, D.mix(fill, th.text, 0.25) if on else fill, r)
            self.f.text(label, 21, (255, 255, 255), "extrabold", 2).blit_middle(
                surf, r.centerx, r.centery, "center", pygame.BLEND_RGB_SUB)   # dark lettering
            return
        lit = lit or th.active
        pygame.draw.rect(surf, th.key_bg, r)
        if on:
            for j, a in enumerate((0.30, 0.18, 0.09, 0.04)):
                pygame.draw.rect(surf, D.mix(th.key_bg, lit, a), r.inflate(-4 - 2 * j, -4 - 2 * j), 2)
        pygame.draw.rect(surf, lit if on else th.key_border, r, 2)
        self.f.text(label, 21, lit if on else th.key_text, "bold", 2).blit_middle(
            surf, r.centerx, r.centery, "center")

    def _render_keys(self, th, keys, active, pressed, locked=False):
        surf = pygame.Surface((W, KEY_H + 12), 0, 32)
        surf.fill(th.bg)
        for k, rect in zip(keys, key_rects(keys)):
            name, label = k[0], k[1]
            r = rect.move(0, -(KEY_Y - 6))
            if not name:  # unused position: an empty, darker key
                pygame.draw.rect(surf, D.mix(th.key_bg, th.bg, 0.5), r)
                pygame.draw.rect(surf, D.mix(th.key_border, th.bg, 0.55), r, 2)
                continue
            fill = {"go": th.warn, "danger": th.emergency}.get(k[3] if len(k) > 3 else "")
            self._key(surf, th, r, label, name == active or name == pressed, fill=fill)
        return surf

    # ------------------------------------------------------------------ boot
    def render_boot(self, frame, b):
        th = b.theme
        frame.fill(th.bg)
        x, y = 60, 140
        self.f.text(f"OVERHEAD RADAR V{b.version}", 19, th.dim, "regular", 2).blit(frame, x, y)
        y += 44
        for i, (text, word, role) in enumerate(b.lines):
            if b.t < 0.25 + i * 0.3:
                break
            self.f.text(text, 19, th.label, "bold", 2).blit(frame, x, y)
            if word:
                self.f.text(word, 19, self._role(th, role), "bold", 2).blit(frame, x + 440, y)
            y += 34
        if not b.greeting:
            return
        n = int(max(0, b.t - b.type_start) / b.char_time)
        shown = b.greeting[:n]
        k = 0.65 * self.glow_k
        glow = round(12 * min(1.0, self.glow_k + 0.15)) if k else 0
        size = 54
        while size > 26 and self.f.text(b.greeting, size, th.active, "extrabold", 4).width > W - 2 * x - 40:
            size -= 2
        t = self.f.text(shown, size, th.active, "extrabold", 4, glow, k)
        gy = 410
        t.blit(frame, x, gy)
        cursor_on = (b.t * 2.2) % 1 < 0.6 or n < len(b.greeting)
        if cursor_on:
            cx = x + (t.width + 8 if shown else 0)
            pygame.draw.rect(frame, th.active, pygame.Rect(round(cx), round(gy - size * 0.72),
                                                           round(size * 0.52), round(size * 0.86)))

    # ------------------------------------------------------------------ taps
    def hit_test(self, pos, v):
        x, y = pos
        keys, _ = self.softkeys(v)
        for k, rect in zip(keys, key_rects(keys)):
            if k[0] and rect.inflate(0, 12).collidepoint(pos):
                return ("key", k[0])
        if self._lock_shown(v) and lock_rect().inflate(0, 8).collidepoint(pos):
            return ("key", "LOCK")
        if self._lock_shown(v) and view_rect().inflate(0, 8).collidepoint(pos):
            return ("menu", "view")
        for rect, action in self._buttons:
            if rect.collidepoint(pos):
                return action
        if v.panel is not None and PANEL.collidepoint(pos):
            return None
        in_radar = y < KEY_Y - 4 and (v.panel is None or x < PANEL.x - 8)
        if not in_radar:
            return None
        if v.screen == "flight":
            best, best_d = None, TAP_RADIUS
            for hx, ax, ay in self._hits:
                d = math.hypot(ax - x, ay - y)
                if d < best_d:
                    best, best_d = hx, d
            if best:
                return ("select", best)
            code = nearest(self._ap_hits, pos, TAP_RADIUS * 0.75)   # planes win a close call
            if code:
                return ("airport", code)
            return ("close",) if v.panel else None
        if v.screen == "weather":
            return ("close",) if v.panel else ("conditions",)
        return None
