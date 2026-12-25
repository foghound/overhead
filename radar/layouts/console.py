"""Console layout (Direction B): a panel of recessed monitors with engraved
labels, mode keys with lamps and status lamps.

  COM-1  crew message: greeting plus a line about what's on screen
  MODE SELECT  FLIGHT · WEATHER · SETUP

  FLIGHT   TRK-1 scope with a phosphor sweep: all 360° (VIEW ROSE), or the
           100° fan the arc faces (VIEW ARC), swept side to side; the VIEW
           key above LOCK switches both radars
           ALR-2 transponder alerts (red for emergencies)
           ALT-3 traffic by altitude
           a tapped plane: TRK-2 selected track fills the right column
  WEATHER  WX-1 120° airborne-style weather fan (VIEW ARC), or all 360° on
           TRK-1's rings (VIEW ROSE)
           CUR-2 conditions now, FCST-3 chance of precip for 24 hours
           a tap on the radar: CUR-2 full conditions fills the right column
  SETUP    CFG-1 settings on the big monitor

Geometry follows the Console mockups (drawn at the panel's real size).
Wi-Fi, power, welcome setup and boot screens are shared with Cockpit.
"""

import math

import pygame

from .. import config
from .. import units as U
from ..gfx import draw as D
from ..gfx.text import ADD
from ..greeting import clock_text
from ..icons import ICON_CACHE, icon_for
from .base import (AIRPORT_TABS, DELEGATED, MENU_ROWS, Layout, airport_facts, airport_labels,
                   airport_symbols, board_empty, board_note, board_rows, fit_header, fit_lines,
                   menu_columns, nearest, ring_label)
from .cockpit import ARC_HALF, Cockpit, Geom

W, H = config.SCREEN_W, config.SCREEN_H

FACE = (27, 29, 31)
BEZEL = (11, 12, 13)
BEZEL_EDGE = (44, 47, 50)
SCREEN = (2, 9, 6)
ENGRAVE = (130, 137, 142)
KEY_HI, KEY_LO, KEY_EDGE = (66, 70, 74), (44, 47, 50), (17, 18, 19)
KEY_TEXT = (232, 234, 236)
INSET = 8
COM_SIZE = 30            # greeting and clock in COM-1

COM = pygame.Rect(14, 34, 600, 92)
TRK = pygame.Rect(14, 158, 600, 428)
TRK_WIDE = pygame.Rect(14, 158, 996, 428)   # side column hidden
ALR = pygame.Rect(628, 158, 382, 104)
ALT = pygame.Rect(628, 292, 382, 266)
CUR = pygame.Rect(628, 158, 382, 128)
FCST = pygame.Rect(628, 316, 382, 242)
TALL = pygame.Rect(628, 158, 382, 428)
MODE_KEYS = [("TFC", "FLIGHT", pygame.Rect(628, 34, 121, 90)),
             ("WX", "WEATHER", pygame.Rect(759, 34, 120, 90)),
             ("MENU", "SETUP", pygame.Rect(889, 34, 121, 90))]
LAMPS_X, LAMP_Y = (634, 759, 863, 956), 577
SCOPE_C, SCOPE_R = (314, 372), 188
FAN_O, FAN_R, FAN_HALF = (314, 507), 275, 60
WIDE_SCOPE_C = (512, 372)
WIDE_FAN_O, WIDE_FAN_R = (512, 552), 360
SWEEP_S = 4.0            # one turn of the sweep
TRAIL_DEG = 40
TAP_RADIUS = 40
FAR = 0.75               # beyond this share of the range: dim and unlabeled
BAR_FT, BAR_MAX = 32000, 160
LOCK_W, LOCK_H = 124, 46
POP_BAR_H = 70           # precip bar height at 100%
EMERGENCY_WORD = {"7700": "EMRG", "7600": "RADIO", "7500": "HIJACK"}
WX_NAMES = ("LIGHT", "MOD", "HEAVY", "EXTREME")
CELL_NAMES = {1: "LIGHT PRECIP", 2: "MODERATE CELL", 3: "HEAVY CELL", 4: "EXTREME CELL"}
COMPASS8 = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def inner(r):
    return r.inflate(-2 * INSET, -2 * INSET)


def strongest_cell(radar):
    """(level 1..4, bearing, distance NM) of the largest patch of the
    strongest echo on the radar image, or None when it's dry."""
    lv = radar.levels
    top = max(lv) if lv else 0
    if not top:
        return None
    n = radar.size
    rgba = bytearray(4 * n * n)
    rgba[3::4] = lv.translate(bytes(255 if i == top else 0 for i in range(256)))
    mask = pygame.mask.from_surface(pygame.image.frombuffer(bytes(rgba), (n, n), "RGBA"))
    cx, cy = mask.connected_component().centroid()
    dx, dy = cx + 0.5 - n / 2, n / 2 - (cy + 0.5)
    dist = math.hypot(dx, dy) / (n / 2) * radar.range_nm
    return top, math.degrees(math.atan2(dx, dy)) % 360, dist


def fan_rings(rng):
    """Dashed rings inside the weather fan: thirds, quarters or halves,
    whichever gives round numbers."""
    for n in (3, 4, 2):
        if rng % n == 0:
            return [rng * k / n for k in range(1, n)]
    return [rng / 2]


def cell_phrase(cell):
    if cell is None:
        return "NO PRECIP IN RANGE"
    level, brg, dist = cell
    name = CELL_NAMES.get(level, "PRECIP")
    if dist < 3:
        return f"{name} OVERHEAD"
    return f"{name} TO THE {COMPASS8[round(brg / 45) % 8]}"


class Console(Layout):
    def __init__(self, fonts):
        self.f = fonts
        self._cockpit = Cockpit(fonts)   # Wi-Fi, power, shutdown and boot screens
        self._glow_k = self._cockpit.glow_k
        self._face_cache = {}
        self._rings_cache = {}
        self._key_cache = {}
        self._cell = (None, None)
        self._buttons = []
        self._hits = []
        self._ap_hits = []   # (code, x, y, r) of drawn airports
        self._fit_cache = {}
        self._delegated = False
        self._sweeping = True
        self._geometry(False)

    side_toggle = True   # the active mode key hides / shows the side column
    LABEL_FONT = (17, "bold", 1)   # target labels: size, weight, tracking
    LABEL_GAP = (16, 22)           # marker center to label: normal, selected
    AIRPORT_R = 7                  # airport circle radius (large airports)
    _keepout = ()                  # scope text that target labels must not cover
    MARK_HALF = 9                  # half the space a marker keeps clear of labels

    def _geometry(self, wide):
        self.trk = TRK_WIDE if wide else TRK
        self.scope_c, self.scope_r = (WIDE_SCOPE_C if wide else SCOPE_C), SCOPE_R
        self.fan_o, self.fan_r = (WIDE_FAN_O, WIDE_FAN_R) if wide else (FAN_O, FAN_R)

    @staticmethod
    def _wide(v):
        """Side column hidden: the big monitor spans the panel."""
        return v.side_hidden and v.panel is None and v.screen in ("flight", "weather")

    @property
    def animated(self):
        """The sweep turns on the flight scope: the app keeps the frame rate up."""
        return self._sweeping

    @property
    def glow_k(self):
        return self._glow_k

    @glow_k.setter
    def glow_k(self, k):
        self._glow_k = k
        self._cockpit.glow_k = k

    def _role(self, th, role):
        return getattr(th, role, th.dim)

    # ------------------------------------------------------------------ frame
    @staticmethod
    def _right(v):
        """What the right column shows: alert | weather | track | conditions."""
        if v.panel == "menu":
            return "alert"
        if v.panel == "aircraft" and v.selected is not None:
            return "track"
        if v.panel == "airport" and v.airport is not None:
            return "airport"
        if v.screen == "weather":
            return "conditions" if v.panel == "conditions" else "weather"
        return "alert"

    def render(self, frame, v):
        if v.screen in DELEGATED:
            self._delegated = True
            self._sweeping = False
            self._cockpit.render(frame, v)
            return
        self._delegated = False
        self._buttons, self._hits, self._ap_hits = [], [], []
        th = v.theme
        wide = self._wide(v)
        self._geometry(wide)
        right = "wide" if wide else self._right(v)
        frame.blit(self._face(th, right), (0, 0))
        self._mode_keys(frame, v)
        self._com(frame, v)
        self._sweeping = False
        if v.panel == "menu":
            self._setup(frame, v)
        elif v.screen == "weather":
            self._fan(frame, v)
        else:
            self._sweeping = True
            self._scope(frame, v)
        if right == "wide":
            if v.screen == "flight":
                self._alert_overlay(frame, v)
        elif right == "alert":
            self._alert(frame, v)
            self._alt_chart(frame, v)
        elif right == "weather":
            self._cond_now(frame, v)
        elif right == "track":
            self._track(frame, v)
        elif right == "airport":
            self._airport_panel(frame, v)
        else:
            self._cond_full(frame, v)
        if right in ("alert", "weather"):
            self._lamps(frame, v)

    def render_boot(self, frame, b):
        self._cockpit.render_boot(frame, b)

    # ------------------------------------------------------------------ panel face
    def _face(self, th, right):
        key = (th.key, right)
        hit = self._face_cache.get(key)
        if hit:
            return hit
        if len(self._face_cache) > 8:
            self._face_cache.clear()
        surf = pygame.Surface((W, H), 0, 32)
        surf.fill(FACE)
        monitors = {"alert": (ALR, ALT), "weather": (CUR, FCST), "wide": ()}.get(right, (TALL,))
        for r in (COM, TRK_WIDE if right == "wide" else TRK) + monitors:
            pygame.draw.rect(surf, BEZEL, r, border_radius=6)
            pygame.draw.rect(surf, BEZEL_EDGE, r, 1, border_radius=6)
            pygame.draw.rect(surf, SCREEN, inner(r))
        self._engrave(surf, "COM-1 · CREW MESSAGE", COM)
        self._engrave(surf, "MODE SELECT", MODE_KEYS[0][2])
        self._face_cache[key] = surf
        return surf

    def _engrave(self, surf, text, rect):
        self.f.text(text, 13, ENGRAVE, "bold", 2).blit(surf, rect.x + 2, rect.y - 8)

    def _key_body(self, size):
        """Raised key: light top fading down, dark lip along the bottom."""
        hit = self._key_cache.get(size)
        if hit:
            return hit
        w, h = size
        surf = pygame.Surface((w, h), 0, 32)
        surf.fill(KEY_EDGE)
        body = h - 5
        for y in range(body):
            pygame.draw.line(surf, D.mix(KEY_HI, KEY_LO, y / max(1, body - 1)), (0, y), (w - 1, y))
        pygame.draw.line(surf, D.mix(KEY_HI, (255, 255, 255), 0.12), (0, 0), (w - 1, 0))
        self._key_cache[size] = surf
        return surf

    def _mode_keys(self, frame, v):
        th = v.theme
        active = "MENU" if v.panel == "menu" else ("WX" if v.screen == "weather" else "TFC")
        for name, label, r in MODE_KEYS:
            body = r.move(0, 2) if v.pressed == name else r
            frame.blit(self._key_body(r.size), body.topleft)
            lamp = pygame.Rect(body.x + 13, body.y + 12, body.w - 26, 10)
            if name == active:
                if self.glow_k:
                    g = pygame.Surface((lamp.w + 28, lamp.h + 28), 0, 32)
                    g.fill((0, 0, 0))
                    pygame.draw.rect(g, D.fade(th.active, 0.8), lamp.move(14 - lamp.x, 14 - lamp.y))
                    frame.blit(D.blur(g, 7), (lamp.x - 14, lamp.y - 14), special_flags=ADD)
                pygame.draw.rect(frame, th.active, lamp, border_radius=2)
            else:
                pygame.draw.rect(frame, D.mix((20, 26, 23), th.active, 0.06), lamp,
                                 border_radius=2)
            self.f.text(label, 18, KEY_TEXT, "bold", 2).blit(frame, body.centerx,
                                                            body.bottom - 19, "center")
            self._buttons.append((r.inflate(6, 6), ("key", name)))

    def _button(self, frame, rect, label, action):
        frame.blit(self._key_body(rect.size), rect.topleft)
        self.f.text(label, 19, KEY_TEXT, "bold", 3).blit_middle(frame, rect.centerx,
                                                               rect.centery - 2, "center")
        self._buttons.append((rect.inflate(8, 8), action))

    # ------------------------------------------------------------------ COM-1
    def _com(self, frame, v):
        th = v.theme
        box = inner(COM)
        clock = self.f.text(clock_text(v.clock, v.settings.get("clock", "24"), v.clock_ok),
                            COM_SIZE, th.text, "bold", 2)
        clock.blit(frame, box.right - 18, box.y + 40, "right")
        room = box.w - 36 - clock.width - 24
        k = 0.6 * self.glow_k
        glow = round(10 * min(1.0, self.glow_k + 0.15)) if k else 0
        lines, size = fit_header(
            lambda t, sz: self.f.text(t, sz, th.active, "extrabold", 3 * sz / COM_SIZE).width,
            v.header, v.header_short, room, COM_SIZE, 22, 16, wrap=True, cache=self._fit_cache)
        ys = (40,) if len(lines) == 1 else (26, 48)
        for ln, y in zip(lines, ys):
            self.f.text(ln, size, th.active, "extrabold", 3 * size / COM_SIZE, glow, k).blit(
                frame, box.x + 18, box.y + y)
        text, role = self._crew_line(v)
        small = len(lines) > 1     # two-line greeting: a smaller crew line under it
        line = None if small else self.f.text(text, 16, self._role(th, role), "bold", 2)
        if line is None or line.width > box.w - 36:
            line = self.f.text(text, 14, self._role(th, role), "bold", 1)
        line.blit(frame, box.x + 18, box.y + (68 if small else 67))

    def _crew_line(self, v):
        if v.settings.get("lat") is None:
            return "SET HOME: SETUP > PHONE SETUP", "warn"
        if v.panel == "aircraft" and v.selected is not None:
            text = f"TRACKING {v.selected.ac.label}"
            status, route = v.route
            if status == "ok" and route:
                text += f" · {self._code(route.origin)} TO {self._code(route.dest)}"
            return text, "dim"
        if v.panel == "airport" and v.airport is not None:
            f = airport_facts(v)
            return f"AIRPORT {f['code']} · {f['city']} · {board_note(v)}", "dim"
        if v.screen == "weather":
            parts = []
            c = v.conditions
            if c is not None and c.condition:
                parts.append(c.condition.upper())
            if v.wx_radar is not None:
                parts.append(cell_phrase(self._strongest(v.wx_radar)))
            if parts:
                return " · ".join(parts), "dim"
            return v.wx_status[0] or "WEATHER", "warn" if "OFFLINE" in v.wx_status[0] else "dim"
        status, role = v.feed_status
        if role == "warn":
            return f"ADS-B {status}" if "OFFLINE" in status else status, "warn"
        n = len(v.tracks)
        return f"ALL SYSTEMS NOMINAL · {n:02d} TRACK{'S' if n != 1 else ''} IN RANGE", "dim"

    @staticmethod
    def _code(airport):
        return airport.iata or airport.icao or "---"

    def _strongest(self, radar):
        if self._cell[0] is not radar:
            self._cell = (radar, strongest_cell(radar))
        return self._cell[1]

    # ------------------------------------------------------------------ TRK-1 scope
    @staticmethod
    def _arc_view(v):
        """VIEW ARC: the flight scope shows the 100° fan the arc faces."""
        return v.settings.get("view") == "arc"

    @staticmethod
    def _heading(v):
        return round(v.settings.get("arc_heading") or 0) % 360

    def _scope_xy(self, v, dist, bearing, rng):
        """Where a plane or airport goes on the flight scope, or None when it's
        off it (out of range, or outside the arc)."""
        if self._arc_view(v):
            rel = (bearing - self._heading(v) + 180) % 360 - 180
            d = dist / rng * self.fan_r
            if abs(rel) > ARC_HALF or d > self.fan_r:
                return None
            return D.polar(self.fan_o[0], self.fan_o[1], d, rel)
        d = dist / rng * self.scope_r
        if d > self.scope_r:
            return None
        return D.polar(self.scope_c[0], self.scope_c[1], d, bearing)

    def _scope(self, frame, v):
        th = v.theme
        rng = v.settings["range_nm"]
        if self._arc_view(v):
            self._arc_scope(frame, v, rng)
            return
        self._keepout = ()
        self._engrave(frame, f"TRK-1 · SURVEILLANCE · RNG {rng:g} NM", self.trk)
        cx, cy, r = self.scope_c[0], self.scope_c[1], self.scope_r
        a = (v.now % SWEEP_S) / SWEEP_S * 360
        trail = pygame.Surface((2 * r + 4, 2 * r + 4), 0, 32)
        trail.fill((0, 0, 0))
        oc = r + 2
        steps = 8
        for i in range(steps):
            b0 = a - TRAIL_DEG + i * TRAIL_DEG / steps
            pts = [(oc, oc)] + D.arc_points(oc, oc, r, b0, b0 + TRAIL_DEG / steps + 0.6, 2.0)
            pygame.draw.polygon(trail, D.fade(th.active, 0.03 + 0.12 * (i + 1) / steps), pts)
        frame.blit(trail, (cx - oc, cy - oc), special_flags=ADD)
        frame.blit(self._rings(th), (0, 0), special_flags=ADD)
        D.line(frame, D.mix(th.active, (255, 255, 255), 0.65), (cx, cy), D.polar(cx, cy, r, a), 2)
        self._targets(frame, v, rng)
        box = inner(self.trk)
        self.f.text(v.feed_status[0], 13, th.dim, "bold", 2).blit(frame, box.right - 12,
                                                                 box.bottom - 12, "right")
        self._view_button(frame, v)
        self._lock_button(frame, v)

    def _arc_scope(self, frame, v, rng):
        """VIEW ARC on TRK-1: the fan the arc faces, drawn like WX-1, with the
        sweep swinging side to side across it."""
        th = v.theme
        heading = self._heading(v)
        facing = f" · FACING {heading:03d}°" if heading else ""
        self._engrave(frame, f"TRK-1 · SURVEILLANCE · RNG {rng:g} NM{facing}", self.trk)
        ox, oy = self.fan_o
        r = self.fan_r
        # the sweep: across and back once per SWEEP_S, its trail behind it
        p = (v.now % SWEEP_S) / SWEEP_S
        a = -ARC_HALF + (2 * p if p < 0.5 else 2 - 2 * p) * 2 * ARC_HALF
        back = -1 if p < 0.5 else 1          # the side the trail is on
        trail = pygame.Surface((2 * r + 4, r + 4), 0, 32)
        trail.fill((0, 0, 0))
        oc = r + 2
        steps = 8
        for i in range(steps):
            b0 = a + back * TRAIL_DEG * (1 - i / steps)
            b1 = a + back * TRAIL_DEG * (1 - (i + 1) / steps)
            b0, b1 = (max(-ARC_HALF, min(ARC_HALF, b)) for b in (b0, b1))
            if abs(b1 - b0) < 0.1:
                continue
            lo, hi = min(b0, b1), max(b0, b1)
            pts = [(oc, oc)] + D.arc_points(oc, oc, r, lo, hi + 0.6, 2.0)
            pygame.draw.polygon(trail, D.fade(th.active, 0.03 + 0.12 * (i + 1) / steps), pts)
        frame.blit(trail, (ox - oc, oy - oc), special_flags=ADD)
        edge = D.fade(th.active, 0.5)
        ring = D.fade(th.active, 0.42)
        D.arc(frame, edge, ox, oy, r, -ARC_HALF, ARC_HALF)
        for b in (-ARC_HALF, ARC_HALF):
            D.line(frame, edge, (ox, oy), D.polar(ox, oy, r, b))
        D.dashed_line(frame, D.fade(th.active, 0.35), (ox, oy), (ox, oy - r), 4, 6)
        keepout = []
        values = fan_rings(rng)
        for val in values:
            D.dashed_arc(frame, ring, ox, oy, r * val / rng, -ARC_HALF, ARC_HALF, 4, 6)
        for val in values + [rng]:
            px, py = D.polar(ox, oy, r * val / rng, -ARC_HALF)
            keepout.append(self.f.text(f"{val:g}", 16, th.grey, "bold").blit(
                frame, px - 4, py + 14, "right"))
        self._keepout = [k for k in keepout if k]
        D.line(frame, D.mix(th.active, (255, 255, 255), 0.65), (ox, oy), D.polar(ox, oy, r, a), 2)
        pygame.draw.polygon(frame, th.text, [(ox, oy - 9), (ox - 9, oy + 8), (ox + 9, oy + 8)])
        self._targets(frame, v, rng)
        box = inner(self.trk)
        self.f.text(v.feed_status[0], 13, th.dim, "bold", 2).blit(frame, box.right - 12,
                                                                 box.bottom - 12, "right")
        self._view_button(frame, v)
        self._lock_button(frame, v)

    def _rings(self, th):
        key = (th.key, self.scope_c)
        hit = self._rings_cache.get(key)
        if hit:
            return hit
        self._rings_cache.clear()
        surf = pygame.Surface((W, H), 0, 32)
        surf.fill((0, 0, 0))
        cx, cy, r = self.scope_c[0], self.scope_c[1], self.scope_r
        for k in (1, 2, 3):
            pygame.draw.circle(surf, D.fade(th.active, 0.5 if k == 3 else 0.4), (cx, cy),
                               round(r * k / 3), 1)
        axis = D.fade(th.active, 0.4)
        pygame.draw.line(surf, axis, (cx - r, cy), (cx + r, cy), 1)
        pygame.draw.line(surf, axis, (cx, cy - r), (cx, cy + r), 1)
        self._rings_cache[key] = surf
        return surf

    def _targets(self, frame, v, rng):
        th = v.theme
        sel = v.selected.hex if (v.panel == "aircraft" and v.selected) else None
        items = []
        for t in v.tracks:
            xy = self._scope_xy(v, t.dist, t.bearing, rng)
            if xy is None:
                continue
            x, y = xy
            self._hits.append((t.hex, x, y))
            far = t.dist > rng * FAR
            if t.hex == sel:
                col = th.warn
            elif t.threat == "emergency":
                col = th.emergency
            elif t.threat == "close":
                col = th.alert
            else:
                col = th.traffic.get(t.color, th.text)
            k = 1.0
            if t.hex != sel and t.threat != "emergency":
                if sel:
                    k = 0.4                     # a selected track stands out
                elif far:
                    k = 0.6
            items.append((t, x, y, col, far, k))
        m = self.MARK_HALF
        taken = [pygame.Rect(round(x - m), round(y - m), 2 * m, 2 * m) for _, x, y, *_ in items]
        taken += self._keepout
        clip = inner(self.trk)
        for t, x, y, col, far, k in items:
            if t.threat == "emergency" and not v.flash_on and t.hex != sel:
                continue
            self._marker(frame, th, t, x, y, col, k, t.hex == sel)
        # labels: selected and emergencies first (they're always drawn), then the rest
        for t, x, y, col, far, k in sorted(items, key=lambda it: (it[0].hex != sel,
                                                                  it[0].threat != "emergency")):
            if far and t.threat != "emergency" and t.hex != sel:
                continue  # the outer ring stays clean, like the mockup
            text = t.ac.label + (f" {t.ac.squawk}" if t.show_squawk else "")
            size, weight, track = self.LABEL_FONT
            lab = self.f.text(text, size, D.fade(col, k), weight, track)
            gap = self.LABEL_GAP[t.hex == sel]
            placed = None
            must = t.threat == "emergency" or t.hex == sel
            # beside the marker, right then left; then nudged up or down a little
            step = lab.cap * 0.6
            for lx, anchor, dy in ((x + gap, "left", 0), (x - gap, "right", 0),
                                   (x + gap, "left", -step), (x + gap, "left", step),
                                   (x - gap, "right", -step), (x - gap, "right", step)):
                left = lx if anchor == "left" else lx - lab.width
                ly = y + dy
                rect = pygame.Rect(round(left), round(ly - lab.cap / 2 - 1), round(lab.width),
                                   round(lab.cap + 3))
                if rect.left < clip.left + 4 or rect.right > clip.right - 4:
                    continue
                if must and dy == 0 or rect.collidelist(taken) < 0:
                    placed = (lx, anchor, ly, rect)
                    break
            if placed:
                lx, anchor, ly, rect = placed
                lab.blit(frame, lx, ly + lab.cap / 2, anchor)
                taken.append(rect)
        ap_col = D.fade(th.label, 0.4 if sel else 0.75)
        marks = airport_symbols(frame, v.airports,
                                lambda d, b: self._scope_xy(v, d, b, rng), ap_col,
                                self.AIRPORT_R, clip.inflate(-8, -8), taken,
                                selected=v.selected_airport, sel_color=th.warn)
        self._ap_hits = marks
        if not sel:
            airport_labels(frame, marks, lambda code: self._airport_text(code, ap_col), taken,
                           clip.inflate(-8, -8))

    def _airport_text(self, code, color):
        return self.f.text(code, 13, color, "bold", 1)

    @staticmethod
    def _marker(frame, th, t, x, y, col, k, selected):
        """A target: a filled square (bigger for emergencies), boxed when selected."""
        col = D.fade(col, k)
        q = 8 if t.threat == "emergency" else 7
        pygame.draw.rect(frame, col, pygame.Rect(round(x - q), round(y - q), 2 * q, 2 * q))
        if selected:
            pygame.draw.rect(frame, col, pygame.Rect(round(x - 17), round(y - 17), 34, 34), 2)

    # ------------------------------------------------------------------ WX-1 fan
    def _fan(self, frame, v):
        th = v.theme
        s = v.settings
        rng = s["range_nm"]
        heading = round(s.get("arc_heading") or 0) % 360
        if not self._arc_view(v):
            self._wx_rose(frame, v, rng)
            return
        facing = f" · FACING {heading:03d}°" if heading else ""
        self._engrave(frame, f"WX-1 · WEATHER RADAR · RNG {rng:g} NM{facing}", self.trk)
        box = inner(self.trk)
        ox, oy = self.fan_o
        if v.wx_radar is not None:
            g = Geom(ox, oy, self.fan_r, "arc", heading, box, ts=1.0, ss=1.0, half=FAN_HALF)
            frame.blit(self._cockpit._wx_layer(g, v.wx_radar, th, rng), (0, 0))
        edge = D.fade(th.active, 0.5)
        ring = D.fade(th.active, 0.42)
        D.arc(frame, edge, ox, oy, self.fan_r, -FAN_HALF, FAN_HALF)
        for b in (-FAN_HALF, FAN_HALF):
            D.line(frame, edge, (ox, oy), D.polar(ox, oy, self.fan_r, b))
        D.dashed_line(frame, D.fade(th.active, 0.35), (ox, oy), (ox, oy - self.fan_r), 4, 6)
        values = fan_rings(rng)
        for val in values:
            D.dashed_arc(frame, ring, ox, oy, self.fan_r * val / rng, -FAN_HALF, FAN_HALF, 4, 6)
        for val in values + [rng]:
            px, py = D.polar(ox, oy, self.fan_r * val / rng, -FAN_HALF)
            self.f.text(f"{val:g}", 16, th.grey, "bold").blit(frame, px - 4, py + 14, "right")
        pygame.draw.polygon(frame, th.text, [(ox, oy - 9), (ox - 9, oy + 8), (ox + 9, oy + 8)])
        self._wx_extras(frame, v, box)

    def _wx_rose(self, frame, v, rng):
        """VIEW ROSE on WX-1: all 360° on TRK-1's rings, north up."""
        th = v.theme
        self._engrave(frame, f"WX-1 · WEATHER RADAR · RNG {rng:g} NM", self.trk)
        box = inner(self.trk)
        cx, cy, r = self.scope_c[0], self.scope_c[1], self.scope_r
        if v.wx_radar is not None:
            g = Geom(cx, cy, r, "rose", 0, box, ts=1.0, ss=1.0)
            frame.blit(self._cockpit._wx_layer(g, v.wx_radar, th, rng), (0, 0))
        frame.blit(self._rings(th), (0, 0), special_flags=ADD)
        for k in (1, 2, 3):
            px, py = D.polar(cx, cy, r * k / 3, 135)    # clear of VIEW and LOCK
            self.f.text(ring_label(rng * k / 3), 16, th.grey, "bold").blit(frame, px + 6, py + 14)
        pygame.draw.polygon(frame, th.text, [(cx, cy - 9), (cx - 9, cy + 8), (cx + 9, cy + 8)])
        self._wx_extras(frame, v, box)

    def _wx_extras(self, frame, v, box):
        """WX-1's labels, legend, status and keys, in both views."""
        th = v.theme
        self.f.text("WX · GAIN CAL", 16, th.active, "bold", 2).blit(frame, box.x + 12,
                                                                    box.y + 25)
        x = box.right - 14
        for k, i in enumerate((3, 2, 1, 0)):
            y = box.y + 24 + k * 20
            pygame.draw.rect(frame, th.wx[i], pygame.Rect(x - 8, y - 9, 8, 8))
            self.f.text(WX_NAMES[i] if i != 1 else "MOD", 14, th.wx[i], "bold", 2).blit(
                frame, x - 16, y, "right")
        self.f.text(v.wx_status[0], 13, th.dim, "bold", 2).blit(frame, box.right - 12,
                                                               box.bottom - 12, "right")
        self._view_button(frame, v)
        self._lock_button(frame, v)

    @staticmethod
    def _view_rect(box):
        """VIEW sits right above LOCK, bottom left of the big monitor."""
        return pygame.Rect(box.x + 12, box.bottom - 12 - 2 * LOCK_H - 10, LOCK_W, LOCK_H)

    def _view_button(self, frame, v):
        """VIEW on the flight scope: ARC or ROSE, a tap switches."""
        th = v.theme
        r = self._view_rect(inner(self.trk))
        on = v.pressed == "view"
        pygame.draw.rect(frame, th.active if on else D.fade(th.active, 0.45), r, 2)
        col = th.active if on else D.mix(th.active, th.text, 0.35)
        label = "VIEW " + ("ARC" if self._arc_view(v) else "ROSE")
        self.f.text(label, 15, col, "bold", 2).blit_middle(frame, r.centerx, r.centery, "center")
        self._buttons.append((r.inflate(16, 8), ("menu", "view")))

    def _lock_button(self, frame, v):
        """LOCK, bottom left of the big monitor: lit in EXTREME's color while on."""
        th = v.theme
        box = inner(self.trk)
        r = pygame.Rect(box.x + 12, box.bottom - 12 - LOCK_H, LOCK_W, LOCK_H)
        if v.locked:
            lit = th.wx[3]
            if self.glow_k:
                g = pygame.Surface((r.w + 32, r.h + 32), 0, 32)
                g.fill((0, 0, 0))
                pygame.draw.rect(g, D.fade(lit, 0.5), r.move(16 - r.x, 16 - r.y), 2)
                frame.blit(D.blur(g, 7), (r.x - 16, r.y - 16), special_flags=ADD)
            pygame.draw.rect(frame, D.fade(lit, 0.22), r)
            pygame.draw.rect(frame, lit, r, 2)
            label, col = "LOCKED", lit
        else:
            on = v.pressed == "LOCK"
            pygame.draw.rect(frame, th.active if on else D.fade(th.active, 0.45), r, 2)
            label, col = "LOCK", th.active if on else D.mix(th.active, th.text, 0.35)
        self.f.text(label, 16, col, "bold", 3).blit_middle(frame, r.centerx, r.centery,
                                                           "center")
        self._buttons.append((r.inflate(16, 16), ("key", "LOCK")))

    # ------------------------------------------------------------------ ALR-2
    def _alert(self, frame, v):
        th = v.theme
        self._engrave(frame, "ALR-2 · TRANSPONDER", ALR)
        box = inner(ALR)
        tracks = v.tracks
        emer = sorted((t for t in tracks if t.threat == "emergency"), key=lambda t: t.dist)
        close = sorted((t for t in tracks if t.threat == "close"), key=lambda t: t.dist)
        hi = sorted((t for t in tracks if t.highlight and t.threat != "emergency"),
                    key=lambda t: t.dist)
        if emer:
            t = emer[0]
            sq = t.ac.squawk or "----"
            self._alarm_bg(frame, box, th.emergency, 1.0 if v.flash_on else 0.8)
            small, big = f"SQUAWK {sq}", f"{t.ac.label} {EMERGENCY_WORD.get(sq, 'EMRG')}"
            fg = (255, 240, 236)
        elif close:
            t = close[0]
            metric = U.metric(v.settings["units"])
            d = t.dist * U.KM_PER_NM if metric else t.dist
            self._alarm_bg(frame, box, th.alert, 0.55)
            small, big = f"TRAFFIC {d:.0f} {'KM' if metric else 'NM'}", f"{t.ac.label} CLOSE"
            fg = (255, 250, 236)
        elif hi:
            t = hi[0]
            small, big, fg = f"SQUAWK {t.ac.squawk}", t.ac.label, th.warn
        else:
            small, big, fg = "TRANSPONDER WATCH", "NO ALERTS", th.dim
        self.f.text(small, 15, fg, "bold", 3).blit(frame, box.x + 16, box.y + 30)
        self.f.text(big, 30, fg, "extrabold", 2).blit(frame, box.x + 16, box.y + 70)

    def _alert_overlay(self, frame, v):
        """Side column hidden: emergencies and close traffic still show, as a
        lit box in the top right of the big monitor."""
        th = v.theme
        emer = sorted((t for t in v.tracks if t.threat == "emergency"), key=lambda t: t.dist)
        close = sorted((t for t in v.tracks if t.threat == "close"), key=lambda t: t.dist)
        if not emer and not close:
            return
        box = inner(self.trk)
        r = pygame.Rect(box.right - 12 - 330, box.y + 12, 330, 78)
        if emer:
            t = emer[0]
            sq = t.ac.squawk or "----"
            self._alarm_bg(frame, r, th.emergency, 1.0 if v.flash_on else 0.8)
            small, big = f"SQUAWK {sq}", f"{t.ac.label} {EMERGENCY_WORD.get(sq, 'EMRG')}"
        else:
            t = close[0]
            metric = U.metric(v.settings["units"])
            d = t.dist * U.KM_PER_NM if metric else t.dist
            self._alarm_bg(frame, r, th.alert, 0.55)
            small, big = f"TRAFFIC {d:.0f} {'KM' if metric else 'NM'}", f"{t.ac.label} CLOSE"
        fg = (255, 245, 236)
        self.f.text(small, 14, fg, "bold", 3).blit(frame, r.x + 14, r.y + 26)
        self.f.text(big, 26, fg, "extrabold", 2).blit(frame, r.x + 14, r.y + 62)

    @staticmethod
    def _alarm_bg(frame, box, col, k):
        """Lit panel: brighter in the middle, like a backlit lens."""
        pygame.draw.rect(frame, D.fade(col, 0.42 * k), box)
        mid = box.inflate(-box.w // 4, -box.h // 3)
        g = pygame.Surface(box.size, 0, 32)
        g.fill((0, 0, 0))
        pygame.draw.rect(g, D.fade(col, 0.2 * k), mid.move(-box.x, -box.y))
        frame.blit(D.blur(g, 24), box.topleft, special_flags=ADD)

    # ------------------------------------------------------------------ ALT-3
    def _alt_chart(self, frame, v):
        th = v.theme
        metric = U.metric(v.settings["units"])
        self._engrave(frame, f"ALT-3 · TRAFFIC BY ALTITUDE (100 {'M' if metric else 'FT'})",
                      ALT)
        box = inner(ALT)
        rows = [t for t in v.tracks
                if t.threat != "emergency" and not t.ac.on_ground and t.ac.alt is not None][:6]
        rows.sort(key=lambda t: -t.ac.alt)
        if not rows:
            self.f.text("NO AIRBORNE TRAFFIC", 15, th.dim, "bold", 2).blit(frame, box.x + 14,
                                                                          box.y + 36)
            return
        for i, t in enumerate(rows):
            y = box.y + 24 + i * 43
            col = th.alert if t.threat == "close" else th.traffic.get(t.color, th.text)
            self.f.text(t.ac.label[:8], 16, th.text, "bold", 1).blit(frame, box.x + 14, y)
            n = min(1.0, max(0.0, t.ac.alt / BAR_FT))
            bw = max(4, round(BAR_MAX * n))
            pygame.draw.rect(frame, col, pygame.Rect(box.x + 116, y - 12, bw, 12))
            val = t.ac.alt / U.FT_PER_M / 100 if metric else t.ac.alt / 100
            self.f.text(f"{round(val):03d}", 16, th.text, "bold", 1).blit(
                frame, box.x + 116 + bw + 10, y)

    # ------------------------------------------------------------------ TRK-2
    def _track(self, frame, v):
        th, units = v.theme, v.settings["units"]
        t, ac = v.selected, v.selected.ac
        self._engrave(frame, "TRK-2 · SELECTED TRACK", TALL)
        box = inner(TALL)
        x0, x1, xc = box.x + 16, box.right - 16, box.x + 190
        rule = D.fade(th.active, 0.28)
        title = f"{ac.label} LOST" if v.selected_lost else ac.label
        icon = 52                        # its type icon, top right, in its traffic color
        col = th.emergency if ac.is_emergency else th.traffic.get(t.color, th.text)
        img = ICON_CACHE.get(icon_for(ac, t.kind), icon, col)
        if img is not None:
            frame.blit(img, (x1 - icon, box.y + 14))
        size = 36
        tt = self.f.text(title, size, th.warn, "extrabold", 2)
        while tt.width > x1 - x0 - icon - 12 and size > 22:
            size -= 2
            tt = self.f.text(title, size, th.warn, "extrabold", 2)
        tt.blit(frame, x0, box.y + 49)
        pygame.draw.line(frame, rule, (x0, box.y + 70), (x1, box.y + 70))
        status, route = v.route
        ry = box.y + 112
        if status == "ok" and route:
            a = self.f.text(self._code(route.origin), 28, th.active, "bold", 1)
            a.blit(frame, x0, ry)
            ax0 = x0 + a.width + 12
            ax1 = ax0 + 54
            mid = ry - a.cap / 2
            D.line(frame, th.active, (ax0, mid), (ax1, mid), 2)
            D.line(frame, th.active, (ax1, mid), (ax1 - 7, mid - 5), 2)
            D.line(frame, th.active, (ax1, mid), (ax1 - 7, mid + 5), 2)
            b = self.f.text(self._code(route.dest), 28, th.active, "bold", 1)
            b.blit(frame, ax1 + 16, ry)
            nx = ax1 + 16 + b.width + 14
            if nx + 90 <= x1:
                self.f.text("ROUTE MAY", 13, th.dim, "bold", 2).blit(frame, nx, ry - 20)
                self.f.text("VARY", 13, th.dim, "bold", 2).blit(frame, nx, ry)
        else:
            note = "LOOKING UP ROUTE" if status == "pending" else "ROUTE UNAVAILABLE"
            self.f.text(note, 16, th.dim, "bold", 2).blit(frame, x0, ry - 6)
        pygame.draw.line(frame, rule, (x0, box.y + 126), (x1, box.y + 126))
        sq_col = th.emergency if ac.is_emergency else (th.warn if t.highlight else th.text)
        cells = [(("TYPE", ac.type or "---", th.text), ("REG", ac.reg or "---", th.text)),
                 (("ALTITUDE", U.altitude(ac.alt, units, ac.on_ground), th.active),
                  ("GROUND SPD", U.speed(ac.gs, units), th.active)),
                 (("HEADING", U.heading(ac.track), th.text),
                  ("SQUAWK", ac.squawk or "----", sq_col))]
        for i, row in enumerate(cells):
            y = box.y + 154 + i * 61
            for x, (label, value, col) in zip((x0, xc), row):
                self.f.text(label, 14, th.dim, "bold", 2).blit(frame, x, y)
                self.f.text(value, 24, col, "bold", 1).blit(frame, x, y + 27)
        self._button(frame, pygame.Rect(x0, box.bottom - 68, x1 - x0, 54), "CLOSE", ("close",))

    # ------------------------------------------------------------------ APT-2
    def _airport_panel(self, frame, v):
        th = v.theme
        self._engrave(frame, "APT-2 · SELECTED AIRPORT", TALL)
        box = inner(TALL)
        x0, x1, xc = box.x + 16, box.right - 16, box.x + 150
        rule = D.fade(th.active, 0.28)
        from ..data.routes import short_airport_name
        f = airport_facts(v)
        self.f.text(f["code"], 36, th.warn, "extrabold", 2).blit(frame, x0, box.y + 49)
        self.f.text(f["where"], 15, th.dim, "bold", 1).blit(frame, x1, box.y + 49, "right")
        pygame.draw.line(frame, rule, (x0, box.y + 70), (x1, box.y + 70))
        self.f.text(short_airport_name(f["name"], 24), 18, th.text, "bold", 1).blit(
            frame, x0, box.y + 98)
        self.f.text(f["city"], 14, th.dim, "bold", 2).blit(frame, x0, box.y + 121)
        for x, label, value in ((x0, "ELEV", f["elev"]), (xc, "LONGEST RWY", f["rwy"])):
            self.f.text(label, 14, th.dim, "bold", 2).blit(frame, x, box.y + 152)
            self.f.text(value, 19, th.text, "bold", 1).blit(frame, x, box.y + 177)
        tab, rows, counts = board_rows(v)
        x = x0
        for i, name in enumerate(AIRPORT_TABS):
            on = i == tab
            t = self.f.text(f"{name} {counts[i]}", 17, th.active if on else th.dim, "bold", 2)
            r = t.blit(frame, x, box.y + 220)
            if on:
                pygame.draw.line(frame, th.active, (r.x, box.y + 227), (r.right, box.y + 227), 2)
            self._buttons.append((r.inflate(20, 28), ("tab", i)))
            x = r.right + 28
        pygame.draw.line(frame, rule, (x0, box.y + 234), (x1, box.y + 234))
        if not rows:
            self.f.text(board_empty(v, tab), 15, th.dim, "bold", 2).blit(frame, x0, box.y + 264)
        for i, (hx, cs, other, gap, alt) in enumerate(rows[:4]):
            y = box.y + 259 + i * 26
            self.f.text(cs, 17, th.text, "bold", 1).blit(frame, x0, y)
            self.f.text(other, 17, th.active, "bold", 1).blit(frame, x0 + 104, y)
            self.f.text(gap, 15, th.dim, "bold", 1).blit(frame, x0 + 160, y)
            self.f.text(alt, 15, th.text, "bold", 1).blit(frame, x1, y, "right")
            self._buttons.append((pygame.Rect(x0 - 6, y - 19, x1 - x0 + 12, 26), ("select", hx)))
        self._button(frame, pygame.Rect(x0, box.bottom - 68, x1 - x0, 54), "CLOSE", ("close",))

    # ------------------------------------------------------------------ CUR-2 / FCST-3
    def _cond_now(self, frame, v):
        th, units = v.theme, v.settings["units"]
        self._engrave(frame, "CUR-2 · CONDITIONS NOW", CUR)
        self._engrave(frame, "FCST-3 · CHANCE OF PRECIP · 24 HRS", FCST)
        box = inner(CUR)
        c = v.conditions
        if c is None:
            self._no_data(frame, v, box)
            return
        x0 = box.x + 16
        big = self.f.text(U.temp(c.temp, units, False), 62, th.active, "extrabold", 1)
        big.blit(frame, x0, box.y + 80)
        xt = max(box.x + 132, x0 + big.width + 26)
        lines = fit_lines(lambda t, sz: self.f.text(t, sz, th.text, "bold", 2 * sz / 20),
                          (c.condition or "---").upper(), box.right - 12 - xt, 20)
        two = len(lines) > 1      # a long one takes two lines, H / L moves down
        for ln, y in zip(lines, (36, 58) if two else (50,)):
            ln.blit(frame, xt, box.y + y)
        y = box.y + (84 if two else 77)
        h = self.f.text(f"H {U.temp(c.hi, units, False)}", 18, th.warn, "bold", 1)
        h.blit(frame, xt, y)
        self.f.text(f"L {U.temp(c.lo, units, False)}", 18, th.label, "bold", 1).blit(
            frame, xt + h.width + 14, y)
        fb = inner(FCST)
        self._precip_chart(frame, v, c, fb.x + 14, fb.right - 14, fb.y + 165)

    def _cond_full(self, frame, v):
        th, units = v.theme, v.settings["units"]
        self._engrave(frame, "CUR-2 · FULL CONDITIONS", TALL)
        box = inner(TALL)
        x0, x1, xc = box.x + 14, box.right - 14, box.x + 190
        c = v.conditions
        if c is None:
            self._no_data(frame, v, box)
        else:
            metric = U.metric(units)
            big = self.f.text(U.temp(c.temp, units), 56, th.active, "extrabold", 1)
            big.blit(frame, x0, box.y + 54)
            xt = x0 + big.width + 16
            lines = fit_lines(lambda t, sz: self.f.text(t, sz, th.text, "bold", 2 * sz / 20),
                              (c.condition or "---").upper(), x1 - xt, 20)
            for ln, y in zip(lines, (30, 52) if len(lines) > 1 else (52,)):
                ln.blit(frame, xt, box.y + y)
            if c.precip_1h is None:
                pr = "---"
            else:
                pr = f"{c.precip_1h:.1f} MM" if metric else f"{c.precip_1h:.2f} IN"
            hum = "---" if c.humidity is None else f"{c.humidity:.0f}%"
            hilo = f"{U.temp(c.hi, units, False)} / {U.temp(c.lo, units, False)}"
            for i, row in enumerate(((("WIND", Cockpit._wind(c)), ("PRECIP 1H", pr)),
                                     (("HUMIDITY", hum), ("HI / LO", hilo)))):
                y = box.y + 83 + i * 59
                for x, (label, value) in zip((x0, xc), row):
                    self.f.text(label, 15, th.dim, "bold", 2).blit(frame, x, y)
                    self.f.text(value, 24, th.text, "bold", 1).blit(frame, x, y + 30)
            pygame.draw.line(frame, D.fade(th.active, 0.28), (x0, box.y + 188),
                             (x1, box.y + 188))
            self._precip_chart(frame, v, c, x0, x1, box.y + 289)
        self._button(frame, pygame.Rect(x0, box.bottom - 62, x1 - x0, 50), "CLOSE", ("close",))

    def _no_data(self, frame, v, box):
        self.f.text(v.cond_status or "NO DATA", 16, v.theme.warn, "bold", 2).blit(
            frame, box.x + 16, box.y + 40)

    def _precip_chart(self, frame, v, c, x0, x1, base):
        """Chance of precip as bars, temperature and hour under each. Hours
        warmer than now are amber."""
        th = v.theme
        cols = c.forecast[:6]
        if not cols:
            self.f.text("NO FORECAST", 15, th.dim, "bold", 2).blit(frame, x0, base)
            return
        cw = (x1 - x0) / len(cols)
        for i, (hh, tmp, pop) in enumerate(cols):
            cx = x0 + cw * (i + 0.5)
            p = None if pop is None else max(0, min(100, pop))
            bh = 3 if not p else max(3, round(POP_BAR_H * p / 100))
            pygame.draw.rect(frame, th.label, pygame.Rect(round(cx - 11), base - bh, 22, bh))
            self.f.text("--" if p is None else f"{p:.0f}%", 15, th.dim, "bold").blit(
                frame, cx, base - bh - 8, "center")
            warm = tmp is not None and c.temp is not None and round(tmp) > round(c.temp)
            self.f.text("--" if tmp is None else f"{round(tmp)}°", 19,
                        th.warn if warm else th.text, "bold").blit(frame, cx, base + 23,
                                                                   "center")
            self.f.text(hh, 15, th.grey, "bold").blit(frame, cx, base + 48, "center")

    # ------------------------------------------------------------------ SETUP
    def _setup(self, frame, v):
        th, m = v.theme, v.menu
        page = m.get("page")
        self._engrave(frame, {"phone": "CFG-1 · PHONE SETUP", "about": "CFG-1 · ABOUT"}.get(
            page, "CFG-1 · SETUP"), self.trk)
        box = inner(self.trk)
        if page in ("phone", "about"):
            self._setup_qr(frame, v, box, page)
            return
        x0, x1 = box.x + 24, box.right - 24
        for col, items in enumerate(menu_columns(m.get("items", {}), "range")):
            x, anchor = (x0, "left") if col == 0 else (x1, "right")
            for i, (item, label, value, role) in enumerate(items):
                y = box.y + 44 + i * 74
                self.f.text(label, 13, th.dim, "bold", 3).blit(frame, x, y, anchor)
                self.f.text(value, 22, self._role(th, role), "bold", 1).blit(frame, x, y + 30,
                                                                             anchor)
                if item == "range":
                    for k, (sym, act) in enumerate((("-", "rng_dn"), ("+", "rng_up"))):
                        b = pygame.Rect(x0 + 150 + k * 66, y - 8, 56, 46)
                        pygame.draw.rect(frame, th.key_bg, b)
                        pygame.draw.rect(frame, th.active if v.pressed == act else th.key_border,
                                         b, 2)
                        self.f.text(sym, 26, th.key_text, "bold").blit_middle(
                            frame, b.centerx, b.centery, "center")
                        self._buttons.append((b.inflate(8, 8), ("menu", act)))
                    continue
                if item and value:
                    bx = box.x + 4 if col == 0 else box.centerx + 2
                    self._buttons.append((pygame.Rect(bx, y - 22, box.w // 2 - 6, 64),
                                          ("menu", item)))
        msg = m.get("message")
        if msg:  # update status, under the left column
            self.f.text(msg, 15, th.warn, "bold", 1).blit(
                frame, x0, box.y + 44 + (MENU_ROWS - 1) * 74 + 56)

    def _setup_qr(self, frame, v, box, page):
        th, m = v.theme, v.menu
        x0 = box.x + 24
        y_qr = box.y + 30
        x_text = x0 + 250
        if m.get("qr"):
            q = self._cockpit._qr_surface(m["qr"], th, 230)
            frame.blit(q, (x0, y_qr))
            x_text = x0 + q.get_width() + 30
        if page == "phone":
            lines = ["SCAN WITH", "A PHONE", "CAMERA"]
            sub = ("OR GO TO", m.get("url_short", ""))
            foot = (m.get("home", ""), m.get("home_color") or th.grey)
        else:
            lines = ["OVERHEAD", "RADAR", f"V{m.get('version', '')}"]
            sub = ("MADE BY", m.get("author", ""))
            foot = (m.get("author_url", "").replace("https://", "").upper(), th.grey)
        for i, line in enumerate(lines):
            self.f.text(line, 22, th.text, "bold", 1).blit(frame, x_text, y_qr + 30 + i * 32)
        self.f.text(sub[0], 13, th.dim, "bold", 3).blit(frame, x_text, y_qr + 150)
        self.f.text(sub[1], 19 if page == "about" else 16, th.active, "bold", 1).blit(
            frame, x_text, y_qr + 178)
        if page == "phone" and m.get("pair_code"):
            self.f.text("ACCESS CODE", 13, th.dim, "bold", 3).blit(frame, x_text, y_qr + 214)
            self.f.text(m["pair_code"], 26, th.warn, "extrabold", 3).blit(frame, x_text,
                                                                         y_qr + 246)
        self.f.text(foot[0], 15, foot[1], "regular", 1).blit(frame, x0, box.bottom - 84)
        self._button(frame, pygame.Rect(x0, box.bottom - 64, 220, 52), "RETURN",
                     ("menu", "back"))

    # ------------------------------------------------------------------ lamps
    def _lamps(self, frame, v):
        th = v.theme
        feed = v.feed_status[1]
        ads = th.active if feed != "warn" else th.emergency
        st = v.wifi
        net = None if st is None or not st.supported else (th.active if st.connected
                                                            else th.emergency)
        if v.wx_radar is not None:
            wx = th.active
        elif "OFFLINE" in (v.wx_status[0] or ""):
            wx = th.emergency
        else:
            wx = None
        alarm = any(t.threat in ("emergency", "close") or t.highlight for t in v.tracks)
        alrt = th.emergency if alarm else None
        for x, label, col in zip(LAMPS_X, ("ADS-B", "NET", "WX", "ALRT"), (ads, net, wx, alrt)):
            on = col is not None
            c = col if on else (58, 62, 66)
            if on and self.glow_k:
                g = pygame.Surface((30, 30), 0, 32)
                g.fill((0, 0, 0))
                pygame.draw.circle(g, D.fade(c, 0.7), (15, 15), 7)
                frame.blit(D.blur(g, 5), (x - 15, LAMP_Y - 15), special_flags=ADD)
            pygame.draw.circle(frame, c, (x, LAMP_Y), 6)
            self.f.text(label, 13, ENGRAVE, "bold", 2).blit(frame, x + 12, LAMP_Y + 5)

    # ------------------------------------------------------------------ taps
    def hit_test(self, pos, v):
        if self._delegated or v.screen in DELEGATED:
            return self._cockpit.hit_test(pos, v)
        for rect, action in self._buttons:
            if rect.collidepoint(pos):
                return action
        if v.panel == "menu" or not inner(self.trk).collidepoint(pos):
            return None
        if v.screen == "weather":
            return ("close",) if v.panel == "conditions" else ("conditions",)
        x, y = pos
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
