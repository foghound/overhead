"""LCARS layout: the flat, rounded panel style of starship computer
displays. Black screen, an elbow frame in orange, peach and lilac, sidebar
blocks for buttons, labels in tall condensed capitals.

  header   the greeting as the title (right-aligned), the crew line under
           it; the clock, date and stardate (stardate.py) in the top elbow
  sidebar  FLIGHT · WEATHER · RANGE − / + · LOCK · SETUP, then a filler
           block with the feed or weather status
  FLIGHT   a 360° sensor scope (VIEW ROSE), or the 100° fan the arc faces
           (VIEW ARC); the side column has TRANSPONDER and ALTITUDE, or a
           tapped plane's TRACK data
  WEATHER  a 120° weather fan (VIEW ARC) or all 360° (VIEW ROSE); the side column has CONDITIONS NOW and
           PRECIP, or the full conditions after a tap on the radar
  SETUP    every setting across the content area

The frame follows the reference "type 01" layout (louh/lcars on GitHub)
and the LCARSMANIA design guide: a top elbow that opens down-right into the
header bar, a bottom elbow that opens up-right into the content (header to
content about 1:3), one gap size everywhere, black text on every panel
color, standard buttons about 1:3, small number codes on the blocks. Text is
Antonio (SIL OFL), a free condensed face like the panels' Helvetica Ultra
Compressed; a copy of that font in fonts/ is used instead (gfx/text.py).

PALETTE picks one of its own palettes (themes.LCARS_PALETTES, setting
lcars_palette); weather keeps the usual radar colors. Tapping the lit FLIGHT or WEATHER block hides or shows
the side column, as on Console. Wi-Fi, power, welcome setup and boot screens
are shared with Cockpit, drawn in the LCARS colors.
"""

import types

import pygame

from .. import config
from .. import units as U
from ..gfx import draw as D
from ..greeting import clock_text
from ..icons import ICON_CACHE, icon_for
from ..stardate import stardate_text
from ..themes import DEFAULT_LCARS, LCARS_PALETTES, LCARS_SLOTS, LCARS_UI, rgb
from .base import (AIRPORT_TABS, DELEGATED, MENU_ROWS, airport_facts, board_empty, board_note,
                   board_rows, fit_header, fit_lines, menu_columns, ring_label)
from .cockpit import ARC_HALF, Cockpit, Geom
from .console import EMERGENCY_WORD, INSET, WX_NAMES, Console, fan_rings, inner

W, H = config.SCREEN_W, config.SCREEN_H
SUB = pygame.BLEND_RGB_SUB
INK = (255, 255, 255)    # "black" text: rendered white, subtracted from the block

BRACKET = rgb("#FFCC66")   # target brackets: pale yellow (red for an emergency)

# frame
X0, X1 = 10, 1014        # screen edges inside a small margin
SB_W = 150               # sidebar width
SB_R = X0 + SB_W         # sidebar right edge
BAR_H = 18               # horizontal bars
GAP = 6                  # one gap everywhere: blocks, bar segments, frames
R_OUT, R_IN = 56, 24     # elbow corners: outside, inside
TOP = (10, 140)          # top elbow: y from .. to (its bar is the last BAR_H)
BOT = (TOP[1] + GAP, 204)   # bottom elbow: bar on top, sidebar part down to here
BOT_Y1 = 590             # bottom of the sidebar
ROW_H = 60               # sidebar block height
CONTENT = pygame.Rect(178, BOT[0] + BAR_H + 12, X1 - 178, BOT_Y1 - BOT[0] - BAR_H - 12)
SIDE_X = 716             # side column: SIDE_X .. X1
SCOPE_BOX = pygame.Rect(CONTENT.x, CONTENT.y, SIDE_X - 16 - CONTENT.x, CONTENT.h)
TITLE_SIZE = 60
LABEL = 24               # sidebar block labels
FAN_HALF = 60
AXIS = 40                # scope bearing labels: every 30° on the outer ring

# sidebar rows below the bottom elbow: (key, label, palette slot, code). Small
# 2-digit codes on the blocks, like the panels' (the guide's 9, 16, 30 / 44, 6, 17)
ROWS = (("TFC", "FLIGHT", "a8", "09"), ("WX", "WEATHER", "a9", "16"), ("RNG", "RANGE", "a4", ""),
        ("LOCK", "LOCK", "a3", "30"), ("MENU", "SETUP", "a7", "44"))
TOP_SEGS = (520, 600)    # where the top bar's first two segments end
BOT_SEGS = (430, 540)    # and the bottom bar's
CODE = "FG HND"          # the panels' "XX XXX" letter code (here: the author's)
PILL = (162, 54)         # a standard button: about 1:3
VIEW_PILL = (116, 36)    # VIEW: smaller, tucked in the radar's corner
INK_PAD = 7              # every label sits this far above its bubble's bottom edge
SECTION_H = 32           # side column headings


def row_rect(i):
    y = BOT[1] + GAP + i * (ROW_H + GAP)
    return pygame.Rect(X0, y, SB_W, ROW_H)


def range_rects():
    """RANGE row split in two: − on the left, + on the right."""
    r = row_rect(2)
    half = (r.w - GAP) // 2
    return pygame.Rect(r.x, r.y, half, r.h), pygame.Rect(r.x + half + GAP, r.y, r.w - half - GAP, r.h)


FILLER = pygame.Rect(X0, row_rect(len(ROWS)).y, SB_W, BOT_Y1 - row_rect(len(ROWS)).y)


class Lcars(Console):
    side_toggle = True
    PALETTE_SETTING = "lcars_palette"
    LABEL_FONT = (20, "cond-bold", 1)
    LABEL_GAP = (18, 23)
    AIRPORT_R = 8
    MARK_HALF = 12

    def __init__(self, fonts):
        super().__init__(fonts)
        self._chrome = {}
        self._shapes = {}
        self._marks = {}
        self.c = self._ui(LCARS_PALETTES[DEFAULT_LCARS])

    @staticmethod
    def palettes():
        return LCARS_PALETTES

    @staticmethod
    def _ui(theme):
        """The palette's panel colors as .a1 .. .a9 and .locked."""
        ui = LCARS_UI.get(theme.key) or LCARS_UI[LCARS_PALETTES[DEFAULT_LCARS].key]
        return types.SimpleNamespace(key=theme.key, **dict(zip(LCARS_SLOTS, ui)))

    def _geometry(self, wide):
        box = CONTENT if wide else SCOPE_BOX
        self.trk = box.inflate(2 * INSET, 2 * INSET)   # inner(trk) == box, for hit_test
        self.scope_c = (box.centerx, box.centery + 2)
        self.scope_r = 196 if not wide else 200
        self.fan_o = (box.centerx, box.bottom - 18)
        self.fan_r = 300 if not wide else 392

    @property
    def animated(self):
        return False   # no sweep: LCARS screens are still between updates

    # ------------------------------------------------------------------ text
    def _airport_text(self, code, color):
        return self.t(code, 17, color)

    def t(self, s, size, color, bold=True):
        return self.f.text(s, size, color, "cond-bold" if bold else "cond", 1)

    def ink(self, frame, s, size, x, baseline, anchor="right", track=1):
        """Black lettering on a block."""
        return self.f.text(s, size, INK, "cond-bold", track).blit(frame, x, baseline, anchor,
                                                                  SUB)

    # ------------------------------------------------------------------ frame
    def render(self, frame, v):
        if v.screen in DELEGATED:
            self._delegated = True
            self._cockpit.render(frame, v)
            return
        self._delegated = False
        self._buttons, self._hits, self._ap_hits = [], [], []
        if self.c.key != v.theme.key:
            self.c = self._ui(v.theme)
        wide = self._wide(v) or v.panel == "menu"
        self._geometry(wide)
        frame.fill((0, 0, 0))
        frame.blit(self._frame_chrome(), (0, 0))
        self._codes(frame)
        self._header(frame, v)
        self._sidebar(frame, v)
        if v.panel == "menu":
            self._setup(frame, v)
            return
        if v.screen == "weather":
            self._fan(frame, v)
        else:
            self._scope(frame, v)
        self._view_button(frame, v)
        if wide:
            if v.screen == "flight":
                self._alert_overlay(frame, v)
            return
        right = self._right(v)
        if right == "track":
            self._track(frame, v)
        elif right == "airport":
            self._airport_panel(frame, v)
        elif right == "weather":
            self._cond_now(frame, v)
        elif right == "conditions":
            self._cond_full(frame, v)
        else:
            self._alert(frame, v)
            self._alt_chart(frame, v)

    # ------------------------------------------------------------------ shapes
    def _frame_chrome(self):
        """The elbows, bars and status block, drawn at twice the size and
        scaled down once so the curves are smooth."""
        hit = self._chrome.get(self.c.key)
        if hit:
            return hit
        k = 2
        big = pygame.Surface((W * k, H * k), 0, 32)
        big.fill((0, 0, 0))
        for _name, _color, draw in self.chrome_parts():
            draw(big, k)
        surf = pygame.transform.smoothscale(big, (W, H))
        self._chrome[self.c.key] = surf
        return surf

    def chrome_parts(self):
        """The frame's pieces as [(name, color, draw(surface, scale))], so
        each can also be drawn on its own (mockups/psd_export.py)."""
        c = self.c

        def elbow(top, col, seg_end):
            def draw(big, k):
                y0, y1 = TOP if top else BOT
                side = pygame.Rect(X0 * k, y0 * k, SB_W * k, (y1 - y0) * k)
                if top:
                    pygame.draw.rect(big, col, side, border_bottom_left_radius=R_OUT * k)
                else:
                    pygame.draw.rect(big, col, side, border_top_left_radius=R_OUT * k)
                bar_y = y1 - BAR_H if top else y0
                pygame.draw.rect(big, col, pygame.Rect((SB_R - 1) * k, bar_y * k,
                                                       (seg_end - SB_R + 1) * k, BAR_H * k))
                # the small inside curve where the sidebar meets its bar
                ri, x = R_IN * k, SB_R * k
                y = (bar_y if top else bar_y + BAR_H) * k
                pygame.draw.rect(big, col, pygame.Rect(x, y - ri if top else y, ri, ri))
                pygame.draw.circle(big, (0, 0, 0), (x + ri, y - ri if top else y + ri), ri)
            return draw

        def segment(y, x0, x1, col, last):
            def draw(big, k):
                r = pygame.Rect(x0 * k, y * k, (x1 - x0) * k, BAR_H * k)
                rad = BAR_H * k // 2 if last else 0
                pygame.draw.rect(big, col, r, border_top_right_radius=rad,
                                 border_bottom_right_radius=rad)
            return draw

        def block(rect, col):
            def draw(big, k):
                pygame.draw.rect(big, col, pygame.Rect(rect.x * k, rect.y * k, rect.w * k,
                                                       rect.h * k))
            return draw

        (t1, t2), (b1, b2) = TOP_SEGS, BOT_SEGS
        ty, by = TOP[1] - BAR_H, BOT[0]
        return [("TOP ELBOW", c.a6, elbow(True, c.a6, t1)),
                ("TOP BAR 2", c.a3, segment(ty, t1 + GAP, t2, c.a3, False)),
                ("TOP BAR 3", c.a5, segment(ty, t2 + GAP, X1, c.a5, True)),
                ("BOTTOM ELBOW", c.a1, elbow(False, c.a1, b1)),
                ("BOTTOM BAR 2", c.a7, segment(by, b1 + GAP, b2, c.a7, False)),
                ("BOTTOM BAR 3", c.a2, segment(by, b2 + GAP, X1, c.a2, True)),
                ("STATUS BLOCK", c.a2, block(FILLER, c.a2))]

    def _codes(self, frame):
        """Number and letter codes in the bars' middle segments."""
        self.ink(frame, CODE, 15, TOP_SEGS[1] - 8, TOP[1] - 4, track=2)
        self.ink(frame, "047", 15, BOT_SEGS[1] - 8, BOT[0] + BAR_H - 4, track=2)

    def _pill(self, size, color, left=True, right=True):
        """A rounded button or header, smooth edges, cached."""
        key = (size, tuple(color), left, right)
        hit = self._shapes.get(key)
        if hit:
            return hit
        if len(self._shapes) > 64:
            self._shapes.clear()
        w, h = size
        big = pygame.Surface((2 * w, 2 * h), 0, 32)
        big.fill((0, 0, 0))
        rad = h if (left or right) else 0
        pygame.draw.rect(big, color, big.get_rect(),
                         border_top_left_radius=rad if left else 0,
                         border_bottom_left_radius=rad if left else 0,
                         border_top_right_radius=rad if right else 0,
                         border_bottom_right_radius=rad if right else 0)
        surf = pygame.transform.smoothscale(big, (w, h))
        self._shapes[key] = surf
        return surf

    def _button(self, frame, rect, label, action, color=None):
        color = color or self.c.a6
        frame.blit(self._pill(rect.size, color), rect.topleft)
        self.ink(frame, label, 24, rect.right - rect.h // 2, rect.bottom - INK_PAD)
        self._buttons.append((rect.inflate(8, 8), action))

    @staticmethod
    def _sym(frame, sym, cx, cy, arm=10, t=4):
        """A black minus or plus, drawn (crisper than the font's)."""
        pygame.draw.rect(frame, (0, 0, 0), pygame.Rect(cx - arm, cy - t // 2, 2 * arm, t))
        if sym == "+":
            pygame.draw.rect(frame, (0, 0, 0), pygame.Rect(cx - t // 2, cy - arm, t, 2 * arm))

    def _section(self, frame, y, label, color, x0=SIDE_X, x1=X1, h=SECTION_H):
        """A side column heading: a bar rounded on the left, black label."""
        frame.blit(self._pill((x1 - x0, h), color, left=True, right=False), (x0, y))
        self.ink(frame, label, 19, x1 - 10, y + h - INK_PAD)

    # ------------------------------------------------------------------ header
    def _header(self, frame, v):
        th = v.theme
        x0, x1 = SB_R + 20, X1
        # Antonio has no arrow
        full, short = (t.upper().replace("→", ">") for t in (v.header, v.header_short or v.header))
        (text,), size = fit_header(
            lambda t, sz: self.t(t, sz, th.active).width, full, short, x1 - x0, TITLE_SIZE, 36, 30,
            cache=self._fit_cache)
        self.t(text, size, th.active).blit(frame, x1, 70, "right")
        text, role = self._crew_line(v)
        line = self.t(text, 24, self._role(th, role) if role == "warn" else self.c.a8)
        line.blit(frame, x1, 106, "right")
        # the clock and date in the top elbow
        self.ink(frame, clock_text(v.clock, v.settings.get("clock", "24"), v.clock_ok), 48,
                 SB_R - 12, 64)
        if v.clock_ok and v.clock is not None:
            self.ink(frame, v.clock.strftime("%a %d %b").upper(), 19, SB_R - 12, 94)
            self.ink(frame, stardate_text(v.clock), 19, SB_R - 12, 116)

    # ------------------------------------------------------------------ sidebar
    def _sidebar(self, frame, v):
        th = v.theme
        rng = v.settings["range_nm"]
        self.ink(frame, f"{rng:g} NM", 24, SB_R - 12, BOT[1] - INK_PAD)
        active = "MENU" if v.panel == "menu" else ("WX" if v.screen == "weather" else "TFC")
        for i, (key, label, slot, code) in enumerate(ROWS):
            col = getattr(self.c, slot)
            if key == "RNG":
                lo, hi = range_rects()
                for r, name, sym in ((lo, "RNG_DN", "−"), (hi, "RNG_UP", "+")):
                    c = col
                    if v.locked:
                        c = D.fade(col, 0.45)
                    elif v.pressed == name:
                        c = D.mix(col, (255, 255, 255), 0.45)
                    pygame.draw.rect(frame, c, r)
                    self._sym(frame, sym, r.right - 22, r.bottom - 20)
                    self._buttons.append((r.inflate(4, 4), ("key", name)))
                continue
            r = row_rect(i)
            c = col
            if key == "LOCK" and v.locked:
                c, label = self.c.locked, "LOCKED"
            elif key == active:
                c = self.c.a5
            if v.pressed == key:
                c = D.mix(c, (255, 255, 255), 0.45)
            pygame.draw.rect(frame, c, r)
            self.ink(frame, label, LABEL, r.right - 12, r.bottom - INK_PAD)
            self.ink(frame, code, 16, r.x + 10, r.y + 20, "left")
            self._buttons.append((r.inflate(4, 4), ("key", key)))
        status = v.wx_status[0] if v.screen == "weather" else v.feed_status[0]
        if status:   # a long one (DAILY LIMIT · BACK 19:00) takes two lines
            lines = fit_lines(lambda t, sz: self.f.text(t, sz, INK, "cond-bold", 1),
                              status.replace(" · ", " "), FILLER.w - 24, 18)
            for i, ln in enumerate(reversed(lines)):
                ln.blit(frame, FILLER.right - 12, FILLER.bottom - INK_PAD - i * 20, "right", SUB)

    # ------------------------------------------------------------------ scope
    def _scope(self, frame, v):
        th = v.theme
        rng = v.settings["range_nm"]
        if self._arc_view(v):
            self._arc_scope(frame, v, rng)
            return
        frame.blit(self._rings(th), (0, 0), special_flags=pygame.BLEND_RGB_ADD)
        cx, cy, r = self.scope_c[0], self.scope_c[1], self.scope_r
        keepout = []
        for k in (1, 2):
            px, py = D.polar(cx, cy, r * k / 3, 135)
            num = self.t(ring_label(rng * k / 3), 17, self.c.a9)
            num.blit(frame, px + 4, py + 14)
            keepout.append(pygame.Rect(round(px - 6), round(py + 12 - num.cap),
                                       round(num.width + 16), round(num.cap + 4)))
        self._keepout = keepout  # ring numbers stay readable under target labels
        pygame.draw.polygon(frame, self.c.a5, [(cx, cy - 7), (cx - 6, cy + 6), (cx + 6, cy + 6)])
        self._targets(frame, v, rng)

    def _arc_scope(self, frame, v, rng):
        """VIEW ARC: the fan the arc faces, drawn like the weather fan."""
        heading = self._heading(v)
        box = inner(self.trk)
        ox, oy = self.fan_o
        r = self.fan_r
        D.arc(frame, self.c.a8, ox, oy, r, -ARC_HALF, ARC_HALF, 2)
        for b in (-ARC_HALF, ARC_HALF):
            D.line(frame, self.c.a8, (ox, oy), D.polar(ox, oy, r, b), 2)
        for b in range(-ARC_HALF, ARC_HALF + 1, 10):   # bearing ticks on the outer edge
            inner_r = r - (12 if b % 30 == 0 else 6)
            D.line(frame, self.c.a8 if b % 30 == 0 else D.fade(self.c.a8, 0.6),
                   D.polar(ox, oy, inner_r, b), D.polar(ox, oy, r, b))
        D.dashed_line(frame, D.fade(self.c.a9, 0.8), (ox, oy), (ox, oy - r + 16), 4, 6)
        values = fan_rings(rng)
        for val in values:
            D.dashed_arc(frame, D.fade(self.c.a9, 0.8), ox, oy, r * val / rng, -ARC_HALF,
                         ARC_HALF, 4, 6)
        keepout = []
        for val in values + [rng]:   # along the center line, just inside each ring
            num = self.t(f"{val:g}", 19, self.c.a8)
            keepout.append(num.blit(frame, ox + 7, oy - r * val / rng + 22).inflate(12, 6))
        self._keepout = keepout
        pygame.draw.polygon(frame, self.c.a5, [(ox, oy - 9), (ox - 9, oy + 8), (ox + 9, oy + 8)])
        if heading:
            self.t(f"FACING {heading:03d}°", 19, self.c.a8).blit(frame, box.x + 4, box.y + 22)
        self._targets(frame, v, rng)

    def _marker(self, frame, th, t, x, y, col, k, selected):
        """A target: ( ● ). The dot takes the plane's color, the brackets stay
        pale yellow; both go red for an emergency squawk."""
        surf = self._mark_sprite(*self._mark_colors(th, t, col, k), selected)
        w, h = surf.get_size()
        frame.blit(surf, (round(x - w / 2), round(y - h / 2)), special_flags=pygame.BLEND_RGB_MAX)

    @staticmethod
    def _mark_colors(th, t, col, k):
        """(dot, bracket) colors for a target."""
        bracket = th.emergency if t.threat == "emergency" else BRACKET
        return D.fade(col, k), D.fade(bracket, k)

    def _mark_sprite(self, dot, bracket, selected):
        key = (dot, bracket, selected)
        hit = self._marks.get(key)
        if hit:
            return hit
        if len(self._marks) > 96:
            self._marks.clear()
        R, th, dot_r = (14, 3, 6) if selected else (11, 3, 5)   # bracket radius, stroke, dot
        n = 2 * R + 4
        S = 4                                    # drawn 4x, scaled down: smooth curves
        big = pygame.Surface((n * S, n * S), 0, 32)
        big.fill((0, 0, 0))
        c = (n * S / 2, n * S / 2)
        pygame.draw.circle(big, bracket, c, R * S)
        pygame.draw.circle(big, (0, 0, 0), c, (R - th) * S)
        open_deg = 40                            # the gap above and below the dot
        for mid in (0, 180):                     # cut the top and bottom of the ring away
            pts = [c] + [D.polar(c[0], c[1], 2 * R * S, mid + a)
                         for a in range(-open_deg, open_deg + 1, 10)]
            pygame.draw.polygon(big, (0, 0, 0), pts)
        for b in (open_deg, 180 - open_deg, 180 + open_deg, 360 - open_deg):   # round ends
            pygame.draw.circle(big, bracket, D.polar(c[0], c[1], (R - th / 2) * S, b),
                               th * S / 2)
        pygame.draw.circle(big, dot, c, dot_r * S)
        surf = pygame.transform.smoothscale(big, (n, n))
        self._marks[key] = surf
        return surf

    def _rings(self, th):
        key = ("lcars", th.key, self.scope_c, self.scope_r)
        hit = self._rings_cache.get(key)
        if hit:
            return hit
        self._rings_cache.clear()
        surf = pygame.Surface((W, H), 0, 32)
        surf.fill((0, 0, 0))
        self._draw_rings(surf)
        self._rings_cache[key] = surf
        return surf

    def _draw_rings(self, surf):
        cx, cy, r = self.scope_c[0], self.scope_c[1], self.scope_r
        for k in (1, 2):
            D.arc(surf, D.fade(self.c.a9, 0.8), cx, cy, r * k / 3, 0, 360)
        D.arc(surf, self.c.a8, cx, cy, r, 0, 360, 2)
        for b in range(0, 360, 10):
            inner_r = r - (12 if b % 30 == 0 else 6)
            D.line(surf, self.c.a8 if b % 30 == 0 else D.fade(self.c.a8, 0.6),
                   D.polar(cx, cy, inner_r, b), D.polar(cx, cy, r, b))
        for b in (0, 90, 180, 270):
            D.dashed_line(surf, D.fade(self.c.a9, 0.7), D.polar(cx, cy, 14, b),
                          D.polar(cx, cy, r - 16, b), 4, 6)

    # ------------------------------------------------------------------ weather
    def _fan(self, frame, v):
        th = v.theme
        s = v.settings
        rng = s["range_nm"]
        heading = round(s.get("arc_heading") or 0) % 360
        box = inner(self.trk)
        if not self._arc_view(v):
            self._wx_rose(frame, v, rng, box)
            return
        ox, oy = self.fan_o
        if v.wx_radar is not None:
            g = Geom(ox, oy, self.fan_r, "arc", heading, box, ts=1.0, ss=1.0, half=FAN_HALF)
            frame.blit(self._cockpit._wx_layer(g, v.wx_radar, th, rng), (0, 0))
        D.arc(frame, self.c.a8, ox, oy, self.fan_r, -FAN_HALF, FAN_HALF, 2)
        for b in (-FAN_HALF, FAN_HALF):
            D.line(frame, self.c.a8, (ox, oy), D.polar(ox, oy, self.fan_r, b), 2)
        D.dashed_line(frame, D.fade(self.c.a9, 0.8), (ox, oy), (ox, oy - self.fan_r), 4, 6)
        values = fan_rings(rng)
        for val in values:
            D.dashed_arc(frame, D.fade(self.c.a9, 0.8), ox, oy, self.fan_r * val / rng, -FAN_HALF,
                         FAN_HALF, 4, 6)
        for val in values + [rng]:   # along the center line, just inside each ring
            self.t(f"{val:g}", 19, self.c.a8).blit(frame, ox + 7, oy - self.fan_r * val / rng + 22)
        pygame.draw.polygon(frame, self.c.a5, [(ox, oy - 9), (ox - 9, oy + 8), (ox + 9, oy + 8)])
        if heading:
            self.t(f"FACING {heading:03d}°", 19, self.c.a8).blit(frame, box.x + 4, box.y + 22)
        self._wx_legend(frame, th, box)

    def _wx_rose(self, frame, v, rng, box):
        """VIEW ROSE on WEATHER: all 360° on the flight scope's rings."""
        th = v.theme
        cx, cy, r = self.scope_c[0], self.scope_c[1], self.scope_r
        if v.wx_radar is not None:
            g = Geom(cx, cy, r, "rose", 0, box, ts=1.0, ss=1.0)
            frame.blit(self._cockpit._wx_layer(g, v.wx_radar, th, rng), (0, 0))
        frame.blit(self._rings(th), (0, 0), special_flags=pygame.BLEND_RGB_ADD)
        for k in (1, 2, 3):
            px, py = D.polar(cx, cy, r * k / 3, 135)
            self.t(ring_label(rng * k / 3), 17, self.c.a9).blit(frame, px + 4, py + 14)
        pygame.draw.polygon(frame, self.c.a5, [(cx, cy - 7), (cx - 6, cy + 6), (cx + 6, cy + 6)])
        self._wx_legend(frame, th, box)

    def _wx_legend(self, frame, th, box):
        """Small blocks, heaviest first, top right of the radar."""
        x = box.right - 4
        for n, i in enumerate((3, 2, 1, 0)):
            y = box.y + 4 + n * 26
            pygame.draw.rect(frame, th.wx[i], pygame.Rect(x - 14, y, 14, 18))
            self.t(WX_NAMES[i], 19, th.wx[i]).blit(frame, x - 22, y + 17, "right")

    # ------------------------------------------------------------------ side column
    def _alert(self, frame, v):
        th = v.theme
        self._section(frame, CONTENT.y, "TRANSPONDER", self.c.a9)
        y0 = CONTENT.y + SECTION_H + 8
        emer = sorted((t for t in v.tracks if t.threat == "emergency"), key=lambda t: t.dist)
        close = sorted((t for t in v.tracks if t.threat == "close"), key=lambda t: t.dist)
        hi = sorted((t for t in v.tracks if t.highlight and t.threat != "emergency"),
                    key=lambda t: t.dist)
        box = pygame.Rect(SIDE_X, y0, X1 - SIDE_X, 72)
        if emer or close:
            t = (emer or close)[0]
            small, big = self._alarm_words(v, t, bool(emer))
            col = th.emergency if emer else th.alert
            if emer and not v.flash_on:
                col = D.fade(col, 0.75)
            frame.blit(self._pill(box.size, col, left=True, right=False), box.topleft)
            self.ink(frame, small, 18, box.right - 12, box.y + 24)
            self.ink(frame, big, 34, box.right - 12, box.bottom - INK_PAD)
            return
        if hi:
            t = hi[0]
            small, big, col = f"SQUAWK {t.ac.squawk}", t.ac.label, th.warn
        else:
            small, big, col = "WATCHING", "NO ALERTS", th.dim
        self.t(small, 18, self.c.a8).blit(frame, box.right, box.y + 22, "right")
        self.t(big, 34, col).blit(frame, box.right, box.bottom - 8, "right")

    def _alarm_words(self, v, t, emergency):
        if emergency:
            sq = t.ac.squawk or "----"
            return f"SQUAWK {sq}", f"{t.ac.label} {EMERGENCY_WORD.get(sq, 'EMRG')}"
        metric = U.metric(v.settings["units"])
        d = t.dist * U.KM_PER_NM if metric else t.dist
        return f"TRAFFIC {d:.0f} {'KM' if metric else 'NM'}", f"{t.ac.label} CLOSE"

    def _alert_overlay(self, frame, v):
        """Side column hidden: an emergency or close traffic still shows, as
        a block in the top right of the content."""
        th = v.theme
        emer = sorted((t for t in v.tracks if t.threat == "emergency"), key=lambda t: t.dist)
        close = sorted((t for t in v.tracks if t.threat == "close"), key=lambda t: t.dist)
        if not emer and not close:
            return
        t = (emer or close)[0]
        small, big = self._alarm_words(v, t, bool(emer))
        col = th.emergency if emer else th.alert
        if emer and not v.flash_on:
            col = D.fade(col, 0.75)
        box = pygame.Rect(X1 - 300, CONTENT.y + 4, 300, 72)
        frame.blit(self._pill(box.size, col, left=True, right=False), box.topleft)
        self.ink(frame, small, 18, box.right - 12, box.y + 24)
        self.ink(frame, big, 34, box.right - 12, box.bottom - INK_PAD)

    def _alt_chart(self, frame, v):
        th = v.theme
        metric = U.metric(v.settings["units"])
        y = CONTENT.y + 128
        self._section(frame, y, f"ALTITUDE · 100 {'M' if metric else 'FT'}", self.c.a4)
        rows = [t for t in v.tracks
                if t.threat != "emergency" and not t.ac.on_ground and t.ac.alt is not None][:6]
        rows.sort(key=lambda t: -t.ac.alt)
        if not rows:
            self.t("NO AIRBORNE TRAFFIC", 22, th.dim).blit(frame, X1, y + 70, "right")
            return
        bar_x, bar_max = SIDE_X + 96, 140
        for i, t in enumerate(rows):
            base = y + 66 + i * 43
            col = th.alert if t.threat == "close" else th.traffic.get(t.color, th.text)
            self.t(t.ac.label[:8], 22, th.text).blit(frame, SIDE_X, base)
            n = min(1.0, max(0.0, t.ac.alt / 32000))
            bw = max(16, round(bar_max * n))
            frame.blit(self._pill((bw, 16), col, left=False, right=True), (bar_x, base - 16))
            val = t.ac.alt / U.FT_PER_M / 100 if metric else t.ac.alt / 100
            self.t(f"{round(val):03d}", 22, self.c.a8).blit(frame, X1, base, "right")

    def _track(self, frame, v):
        th, units = v.theme, v.settings["units"]
        t, ac = v.selected, v.selected.ac
        self._section(frame, CONTENT.y, "TRACK", self.c.a6)
        x0, x1, xc = SIDE_X, X1, SIDE_X + 150
        title = f"{ac.label} LOST" if v.selected_lost else ac.label
        icon = 56                        # its type icon, right of the callsign
        col = th.emergency if ac.is_emergency else th.traffic.get(t.color, th.text)
        img = ICON_CACHE.get(icon_for(ac, t.kind), icon, col)
        if img is not None:
            frame.blit(img, (x1 - icon, CONTENT.y + 42))
        size = 52
        tt = self.t(title, size, th.warn)
        while tt.width > x1 - x0 - icon - 10 and size > 30:
            size -= 2
            tt = self.t(title, size, th.warn)
        tt.blit(frame, x0, CONTENT.y + 92)
        status, route = v.route
        ry = CONTENT.y + 138
        if status == "ok" and route:
            a = self.t(self._code(route.origin), 30, th.active)
            a.blit(frame, x0, ry)
            ax0 = x0 + a.width + 12
            ax1 = ax0 + 46
            mid = ry - a.cap / 2
            D.line(frame, th.active, (ax0, mid), (ax1, mid), 2)
            D.line(frame, th.active, (ax1, mid), (ax1 - 7, mid - 5), 2)
            D.line(frame, th.active, (ax1, mid), (ax1 - 7, mid + 5), 2)
            b = self.t(self._code(route.dest), 30, th.active)
            b.blit(frame, ax1 + 14, ry)
            self.t("ROUTE MAY VARY", 16, self.c.a9).blit(frame, x1, ry, "right")
        else:
            note = "LOOKING UP ROUTE" if status == "pending" else "ROUTE UNAVAILABLE"
            self.t(note, 20, th.dim).blit(frame, x0, ry)
        sq_col = th.emergency if ac.is_emergency else (th.warn if t.highlight else th.text)
        cells = [(("TYPE", ac.type or "---", th.text), ("REG", ac.reg or "---", th.text)),
                 (("ALTITUDE", U.altitude(ac.alt, units, ac.on_ground), th.active),
                  ("GROUND SPD", U.speed(ac.gs, units), th.active)),
                 (("HEADING", U.heading(ac.track), th.text),
                  ("SQUAWK", ac.squawk or "----", sq_col))]
        for i, row in enumerate(cells):
            y = CONTENT.y + 178 + i * 62
            for x, (label, value, col) in zip((x0, xc), row):
                self.t(label, 17, self.c.a8).blit(frame, x, y)
                self.t(value, 28, col).blit(frame, x, y + 32)
        self._close(frame)

    def _airport_panel(self, frame, v):
        th = v.theme
        self._section(frame, CONTENT.y, "AIRPORT", self.c.a6)
        x0, x1, xc = SIDE_X, X1, SIDE_X + 120
        from ..data.routes import short_airport_name
        f = airport_facts(v)
        self.t(f["code"], 46, th.warn).blit(frame, x0, CONTENT.y + 80)
        self.t(f["where"], 18, self.c.a8).blit(frame, x1, CONTENT.y + 80, "right")
        self.t(short_airport_name(f["name"], 24), 22, th.text).blit(frame, x0, CONTENT.y + 110)
        self.t(f["city"], 18, self.c.a8).blit(frame, x0, CONTENT.y + 134)
        for x, label, value in ((x0, "ELEV", f["elev"]), (xc, "LONGEST RWY", f["rwy"])):
            self.t(label, 16, self.c.a8).blit(frame, x, CONTENT.y + 162)
            self.t(value, 22, th.text).blit(frame, x, CONTENT.y + 188)
        tab, rows, counts = board_rows(v)
        x = x0
        for i, name in enumerate(AIRPORT_TABS):
            on = i == tab
            t = self.t(f"{name} {counts[i]}", 22, th.active if on else self.c.a8)
            r = t.blit(frame, x, CONTENT.y + 228)
            if on:
                pygame.draw.rect(frame, th.active, pygame.Rect(r.x, CONTENT.y + 234, r.w, 4))
            self._buttons.append((r.inflate(20, 30), ("tab", i)))
            x = r.right + 24
        if not rows:
            self.t(board_empty(v, tab), 20, th.dim).blit(frame, x0, CONTENT.y + 270)
        for i, (hx, cs, other, gap, alt) in enumerate(rows[:4]):
            y = CONTENT.y + 266 + i * 28
            self.t(cs, 21, th.text).blit(frame, x0, y)
            self.t(other, 21, th.active).blit(frame, x0 + 88, y)
            self.t(gap, 19, self.c.a8).blit(frame, x0 + 134, y)
            self.t(alt, 19, th.text).blit(frame, x1, y, "right")
            self._buttons.append((pygame.Rect(x0 - 6, y - 21, x1 - x0 + 12, 28), ("select", hx)))
        self.t(board_note(v), 16, self.c.a9).blit(frame, x0, CONTENT.bottom - 18)
        self._close(frame)

    def _view_button(self, frame, v):
        """VIEW: a small button in the radar's bottom right corner, clear of
        the scope and the fan. ARC or ROSE."""
        label = "VIEW " + ("ARC" if self._arc_view(v) else "ROSE")
        col = D.mix(self.c.a3, (255, 255, 255), 0.45) if v.pressed == "view" else self.c.a3
        box = inner(self.trk)
        r = pygame.Rect(0, 0, *VIEW_PILL)
        r.bottomright = (box.right, box.bottom)
        frame.blit(self._pill(r.size, col), r.topleft)
        self.ink(frame, label, 20, r.right - r.h // 2, r.bottom - 6)
        self._buttons.append((r.inflate(12, 12), ("menu", "view")))

    def _close(self, frame):
        """CLOSE: a standard button, bottom right of the side column."""
        self._button(frame, pygame.Rect((X1 - PILL[0], CONTENT.bottom - PILL[1]), PILL), "CLOSE",
                     ("close",))

    def _cond_now(self, frame, v):
        th, units = v.theme, v.settings["units"]
        self._section(frame, CONTENT.y, "CONDITIONS NOW", self.c.a9)
        c = v.conditions
        if c is None:
            self.t(v.cond_status or "NO DATA", 24, th.warn).blit(frame, SIDE_X, CONTENT.y + 72)
            return
        big = self.t(U.temp(c.temp, units, False), 84, th.active)
        big.blit(frame, SIDE_X, CONTENT.y + 112)
        xt = SIDE_X + max(112, big.width + 22)
        lines = fit_lines(lambda t, sz: self.t(t, sz, th.text), (c.condition or "---").upper(),
                          X1 - xt, 26)
        two = len(lines) > 1      # a long one takes two lines, H / L moves down
        for ln, y in zip(lines, (62, 90) if two else (74,)):
            ln.blit(frame, xt, CONTENT.y + y)
        y = CONTENT.y + (126 if two else 108)
        h = self.t(f"H {U.temp(c.hi, units, False)}", 24, th.warn)
        h.blit(frame, xt, y)
        self.t(f"L {U.temp(c.lo, units, False)}", 24, th.label).blit(frame, xt + h.width + 16, y)
        y = CONTENT.y + 150
        self._section(frame, y, "PRECIP · 24 HRS", self.c.a4)
        self._precip_chart(frame, v, c, SIDE_X, X1, CONTENT.bottom - 92, bar_h=96)

    def _cond_full(self, frame, v):
        th, units = v.theme, v.settings["units"]
        self._section(frame, CONTENT.y, "CONDITIONS", self.c.a9)
        x0, x1, xc = SIDE_X, X1, SIDE_X + 150
        c = v.conditions
        if c is None:
            self.t(v.cond_status or "NO DATA", 24, th.warn).blit(frame, x0, CONTENT.y + 72)
        else:
            metric = U.metric(units)
            big = self.t(U.temp(c.temp, units), 60, th.active)
            big.blit(frame, x0, CONTENT.y + 94)
            xt = x0 + big.width + 16
            lines = fit_lines(lambda t, sz: self.t(t, sz, th.text),
                              (c.condition or "---").upper(), x1 - xt, 24)
            for ln, y in zip(lines, (70, 94) if len(lines) > 1 else (94,)):
                ln.blit(frame, xt, CONTENT.y + y)
            if c.precip_1h is None:
                pr = "---"
            else:
                pr = f"{c.precip_1h:.1f} MM" if metric else f"{c.precip_1h:.2f} IN"
            hum = "---" if c.humidity is None else f"{c.humidity:.0f}%"
            hilo = f"{U.temp(c.hi, units, False)} / {U.temp(c.lo, units, False)}"
            for i, row in enumerate(((("WIND", Cockpit._wind(c)), ("PRECIP 1H", pr)),
                                     (("HUMIDITY", hum), ("HI / LO", hilo)))):
                y = CONTENT.y + 116 + i * 56
                for x, (label, value) in zip((x0, xc), row):
                    self.t(label, 17, self.c.a8).blit(frame, x, y + 8)
                    self.t(value, 26, th.text).blit(frame, x, y + 38)
            self._precip_chart(frame, v, c, x0, x1, CONTENT.y + 300, bar_h=46, small=True)
        self._close(frame)

    def _precip_chart(self, frame, v, c, x0, x1, base, bar_h=80, small=False):
        """Chance of precip as rounded bars; temperature and hour under each.
        Hours warmer than now are in the warm color."""
        th = v.theme
        cols = c.forecast[:6]
        if not cols:
            self.t("NO FORECAST", 20, th.dim).blit(frame, x0, base)
            return
        cw = (x1 - x0) / len(cols)
        for i, (hh, tmp, pop) in enumerate(cols):
            cx = x0 + cw * (i + 0.5)
            p = None if pop is None else max(0, min(100, pop))
            bh = 4 if not p else max(4, round(bar_h * p / 100))
            pygame.draw.rect(frame, self.c.a8, pygame.Rect(round(cx - 12), base - bh, 24, bh),
                             border_top_left_radius=8, border_top_right_radius=8)
            self.t("--" if p is None else f"{p:.0f}%", 17, self.c.a9).blit(frame, cx, base - bh - 8,
                                                                  "center")
            warm = tmp is not None and c.temp is not None and round(tmp) > round(c.temp)
            self.t("--" if tmp is None else f"{round(tmp)}°", 20 if small else 24,
                   th.warn if warm else th.text).blit(frame, cx, base + 28, "center")
            self.t(hh, 17, self.c.a9).blit(frame, cx, base + (50 if small else 56), "center")

    # ------------------------------------------------------------------ setup
    def _setup(self, frame, v):
        th, m = v.theme, v.menu
        page = m.get("page")
        if page in ("phone", "about"):
            self._setup_qr(frame, v, page)
            return
        colors = (self.c.a8, self.c.a9, self.c.a4, self.c.a3, self.c.a6, self.c.a7, self.c.a2, self.c.a1, self.c.a8)
        n = 0
        col_x = (CONTENT.x, CONTENT.x + CONTENT.w // 2 + 10)
        col_w = CONTENT.w // 2 - 10
        pill_w, pill_h, pitch = 180, 54, 76
        for col, items in enumerate(menu_columns(m.get("items", {}), "view")):
            x = col_x[col]
            for i, (item, label, value, role) in enumerate(items):
                y = CONTENT.y + 12 + i * pitch
                r = pygame.Rect(x, y, pill_w, pill_h)
                color = colors[n % len(colors)]
                n += 1
                live = bool(item and value) and item != "range"
                frame.blit(self._pill(r.size, color if live or item == "range"
                                      else D.fade(color, 0.55)), r.topleft)
                label = label.split(" · ")[0]   # no long text in a button
                size = 20
                while self.t(label, size, INK).width > pill_w - 40 and size > 14:
                    size -= 1
                self.ink(frame, label, size, r.right - 22, r.bottom - INK_PAD)
                val, vsize = value.rstrip(">"), 28
                while self.t(val, vsize, INK).width > col_w - pill_w - 24 and vsize > 18:
                    vsize -= 1
                self.t(val, vsize, self._role(th, role)).blit(frame, r.right + 16, r.centery + 12)
                if item == "range":
                    for k, (sym, act) in enumerate((("−", "rng_dn"), ("+", "rng_up"))):
                        b = pygame.Rect(x + col_w - 2 * 58 + k * 58 + 6, y, 52, pill_h)
                        frame.blit(self._pill(b.size, self.c.a4), b.topleft)
                        self._sym(frame, sym, b.centerx, b.centery)
                        self._buttons.append((b.inflate(6, 6), ("menu", act)))
                elif live:
                    self._buttons.append((pygame.Rect(x, y - 6, col_w, pill_h + 12),
                                          ("menu", item)))
        msg = m.get("message")
        if msg:  # update status, under the left column
            self.t(msg, 20, th.warn).blit(frame, col_x[0],
                                          CONTENT.y + 12 + (MENU_ROWS - 1) * pitch + pill_h + 26)

    def _setup_qr(self, frame, v, page):
        th, m = v.theme, v.menu
        x0 = CONTENT.x + 10
        y_qr = CONTENT.y + 10
        x_text = x0 + 260
        if m.get("qr"):
            q = self._cockpit._qr_surface(m["qr"], th, 240)
            frame.blit(q, (x0, y_qr))
            x_text = x0 + q.get_width() + 36
        if page == "phone":
            self._section(frame, y_qr, "PHONE SETUP", self.c.a9, x_text, X1)
            lines = ["SCAN WITH A PHONE CAMERA", "OR GO TO"]
            link = m.get("url_short", "")
            foot = (m.get("home", ""), m.get("home_color") or th.grey)
        else:
            self._section(frame, y_qr, "ABOUT", self.c.a9, x_text, X1)
            lines = [f"OVERHEAD RADAR V{m.get('version', '')}", "MADE BY"]
            link = m.get("author", "")
            foot = (m.get("author_url", "").replace("https://", "").upper(), self.c.a9)
        self.t(lines[0], 30, th.text).blit(frame, x_text, y_qr + 82)
        self.t(lines[1], 20, self.c.a8).blit(frame, x_text, y_qr + 130)
        self.t(link, 30, th.active).blit(frame, x_text, y_qr + 170)
        foot_y = y_qr + 214
        if page == "phone" and m.get("pair_code"):
            label = self.t("ACCESS CODE", 20, self.c.a8)
            label.blit(frame, x_text, y_qr + 214)
            self.t(m["pair_code"], 30, th.warn).blit(frame, x_text + label.width + 16, y_qr + 216)
            foot_y = y_qr + 256
        self.t(foot[0], 22, foot[1], bold=False).blit(frame, x_text, foot_y)
        self._button(frame, pygame.Rect((x0, CONTENT.bottom - PILL[1]), PILL), "RETURN",
                     ("menu", "back"))
