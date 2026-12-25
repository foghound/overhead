"""Welcome setup and START OVER screens for the Cockpit layout (Console and
LCARS show them too, in their own palettes).

Welcome: SETUP 1/4 name → 2/4 home address → 3/4 style + palette → 4/4 the
guide (HOW TO USE OVERHEAD, 4 pages, drawn w/ the chosen style's own symbols
and keys). START OVER (MENU): setup mode, or reset all settings.

The state lives in setup_ui.SetupUI; the app sends what it works out (the
choices, a preview of the radar, the saved home) in View.setup."""

import types

import pygame

from .. import units as U
from ..greeting import header_parts
from ..icons import ICON_CACHE
from ..setup_ui import GUIDE_PAGES, STEPS
from ..themes import LCARS_UI

W = 1024
LOOK_PREVIEW = pygame.Rect(560, 94, 448, 396)     # look step: the radar, right
PREVIEW_SIZE = (424, 248)                         # look step thumbnail (1024x600 shrunk)
GUIDE_SIZE = (480, 281)                           # guide 1: reading the radar
KEYS_SIZE = (512, 300)                            # guide 3: the screen at half size
KEYS_AT = (24, 136)
CALLOUT_X = 640
ROWS = (150, 204, 258, 312, 366)                  # guide 3 callout tops
LCARS_ROWS = (196, 242, 288, 334, 380)

GUIDE_TITLES = ("READING THE RADAR", "TAP AN AIRCRAFT", "THE KEYS", "GOOD TO KNOW")
GUIDE3 = {
    "cockpit": ("5 KEYS ALONG THE BOTTOM. VIEW SITS ABOVE TFC, LOCK ABOVE MENU.", [
        ("TFC · VIEW", "AIRCRAFT ON THE RADAR · VIEW: ARC OR ROSE"),
        ("WX", "WEATHER. TAP IT FOR NOW + 24 HRS"), ("RNG ▲ ▼", "ZOOM OUT / IN. PINCH WORKS TOO"), ("LOCK", "STAYS ON THIS SCREEN + ZOOM"),
        ("MENU", "SETTINGS, WI-FI, POWER")],
        "LIT KEY = THE SCREEN YOU'RE ON"),
    "console": ("3 KEYS, TOP RIGHT. VIEW AND LOCK ARE UNDER THE SCOPE.", [
        ("SETUP", "SETTINGS, RANGE, WI-FI, POWER"), ("WEATHER", "WEATHER. TAP IT FOR NOW + 24 HRS"),
        ("FLIGHT", "AIRCRAFT ON THE RADAR"),
        ("VIEW · LOCK", "ARC OR ROSE · STAYS ON THIS SCREEN + ZOOM")],
        "LIT = THE SCREEN YOU'RE ON. TAP IT AGAIN TO HIDE THE SIDE COLUMN. PINCH TO ZOOM."),
    "lcars": ("THE BLOCKS ON THE LEFT ARE THE BUTTONS. VIEW IS BOTTOM RIGHT OF THE RADAR.", [
        ("FLIGHT", "AIRCRAFT ON THE RADAR"), ("WEATHER", "WEATHER. TAP IT FOR NOW + 24 HRS"),
        ("- +", "RANGE. PINCH WORKS TOO"), ("LOCK", "STAYS ON THIS SCREEN + ZOOM"),
        ("SETUP", "SETTINGS, WI-FI, POWER")],
        "LIT = THE SCREEN YOU'RE ON. TAP IT AGAIN TO HIDE THE SIDE COLUMN"),
}

# Guide 2: a made-up aircraft for the sample panel.
SAMPLE_AC = types.SimpleNamespace(label="AAL1957", category="A3", type="A321", military=False,
                                  is_emergency=False)
SAMPLE = types.SimpleNamespace(ac=SAMPLE_AC, kind="large", color="large")


def setup_softkeys(ui):
    """(keys, lit key) for the welcome setup."""
    step = ui.name
    back = ("SETUP_BACK", "<BACK")
    nxt = ("SETUP_NEXT", "NEXT>", 2)
    if step == "name":
        keys = [("", "", 3), nxt]
    elif step == "address":
        find = "FINDING" if ui.find == "finding" else "FIND>"
        keys = [back, ("SETUP_SKIP", "SKIP"), ("", ""), ("SETUP_FIND", find), nxt[:2]]
    elif step == "look":
        keys = [back, ("", "", 2), nxt]
    elif ui.guide_page < GUIDE_PAGES - 1:
        keys = [back, ("SETUP_SKIP", "SKIP GUIDE", 2), nxt]
    else:
        keys = [back, ("SETUP_DONE", "START RADAR", 4, "go")]
    return keys, "SETUP_NEXT"


def startover_softkeys(page):
    if page == "on":
        return [("SO_OFF", "TURN OFF"), ("", ""), ("SO_RESTART", "RESTART NOW"), ("", ""),
                ("SO_DONE", "DONE")], "SO_RESTART"
    if page == "reset":
        return [("SO_CANCEL", "CANCEL", 2), ("", ""), ("SO_RESET", "RESET", 2, "danger")], None
    return [("SO_BACK", "<RETURN"), ("", "", 4)], None


def swatch(theme):
    """A few colors that tell one palette from another."""
    ui = LCARS_UI.get(theme.key)
    if ui:   # LCARS: its panel colors are the look
        return [ui[0], ui[2], ui[4], ui[6]]
    tr = theme.traffic
    return [theme.active, theme.label, tr.get("heavy", theme.warn), tr.get("rotor", theme.bug)]


def clock_range(a, b, clock):
    """("23:00", "06:00") -> "11 PM - 6 AM" (or "23:00 - 06:00" on a 24 h clock)."""
    if str(clock) == "24":
        return f"{a} - {b}"

    def twelve(hm):
        try:
            h, m = (int(x) for x in hm.split(":"))
        except ValueError:
            return hm
        h12 = h % 12 or 12
        return f"{h12}{f':{m:02d}' if m else ''} {'AM' if h < 12 else 'PM'}"
    return f"{twelve(a)} - {twelve(b)}"


class SetupPage:
    """Mixin for Cockpit (uses self.f, self._buttons, self._blit_sprite, ...)."""

    # ------------------------------------------------------------------ pieces
    def _setup_head(self, frame, th, title, sub, right=None, right2=None, color=None):
        k = 0.5 * self.glow_k
        self.f.text(title, 30, color or th.active, "extrabold", 3, 8 if k else 0, k).blit(
            frame, 24, 44)
        self.f.text(sub, 18, th.label, "bold", 2).blit(frame, 24, 74)
        if right:
            self.f.text(right, 18, th.label, "bold", 2).blit(frame, W - 24, 38, "right")
        if right2:
            self.f.text(right2, 18, th.text, "bold", 2).blit(frame, W - 24, 64, "right")

    def _wrap(self, text, size, width, weight="bold", tracking=1):
        lines, cur = [], ""
        for word in text.split():
            trial = f"{cur} {word}".strip()
            if cur and self.f.text(trial, size, (0, 0, 0), weight, tracking).width > width:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        if cur:
            lines.append(cur)
        return lines

    def _para(self, frame, x, baseline, text, size, color, width, weight="bold", tracking=1,
              pitch=None):
        """Wrapped text; returns the baseline of its last line."""
        pitch = pitch or round(size * 1.4)
        y = baseline
        for i, line in enumerate(self._wrap(text, size, width, weight, tracking)):
            y = baseline + i * pitch
            self.f.text(line, size, color, weight, tracking).blit(frame, x, y)
        return y

    def _fit(self, text, size, width, weight="bold", tracking=1, color=(0, 0, 0), min_size=12):
        """Text shrunk to fit `width`; cut short w/ ... if even the smallest is too wide."""
        t = self.f.text(text, size, color, weight, tracking)
        while t.width > width and size > min_size:
            size -= 1
            t = self.f.text(text, size, color, weight, tracking)
        cut = text
        while t.width > width and len(cut) > 1:
            cut = cut[:-1].rstrip(" ,·")
            t = self.f.text(cut + "...", size, color, weight, tracking)
        return t

    def _setup_keyboard(self, frame, th, ui, y0, kh, gap=6, unit=82):
        for r, row in enumerate(ui.rows()):
            units = sum(u for _, u in row)
            x = (W - (units * unit + (units - 1) * gap)) / 2
            y = y0 + r * (kh + gap)
            for key, u in row:
                w = u * unit + (u - 1) * gap
                rect = pygame.Rect(round(x), y, round(w), kh)
                pygame.draw.rect(frame, th.key_bg, rect)
                pygame.draw.rect(frame, th.key_border, rect, 2)
                self.f.text(key, 18 if len(key) > 1 else 22, th.key_text, "bold",
                            2 if len(key) > 1 else 0).blit_middle(
                    frame, rect.centerx, rect.centery, "center")
                self._buttons.append((rect.inflate(gap, gap), ("kbd", key)))
                x += w + gap

    def _text_box(self, frame, th, rect, label, value, size):
        self.f.text(label, 15, th.label, "bold", 2).blit(frame, rect.x, rect.y - 8)
        pygame.draw.rect(frame, th.key_bg, rect)
        pygame.draw.rect(frame, th.active, rect, 2)
        room = rect.w - 48
        shown = value
        t = self.f.text(shown, size, th.text, "bold", 2)
        while t.width > room and len(shown) > 1:   # long address: keep the end in view
            shown = shown[1:]
            t = self.f.text("..." + shown, size, th.text, "bold", 2)
        tx = rect.x + 14
        t.blit_middle(frame, tx, rect.centery)
        if (pygame.time.get_ticks() // 530) % 2 == 0:
            cx = tx + t.width + (6 if value else 0)
            pygame.draw.rect(frame, th.active, pygame.Rect(round(cx), rect.centery - 16, 13, 32))

    def _lead(self, frame, col, pts):
        """A leader line: a dot on the key, an arrow at the callout."""
        pts = [(round(x), round(y)) for x, y in pts]
        pygame.draw.lines(frame, col, False, pts, 2)
        pygame.draw.circle(frame, col, pts[0], 4)
        x, y = pts[-1]
        pygame.draw.polygon(frame, col, [(x, y), (x - 8, y - 5), (x - 8, y + 5)])

    # ------------------------------------------------------------------ welcome
    def _render_setup(self, frame, v):
        th, ui, info = v.theme, v.setup_ui, v.setup or {}
        frame.fill(th.bg)
        step = ui.name
        n = f"SETUP {ui.step + 1}/{len(STEPS)}"
        if step == "name":
            self._setup_head(frame, th, "WELCOME ABOARD", "WHAT SHOULD I CALL YOU?", n)
            self._setup_name(frame, v)
        elif step == "address":
            self._setup_head(frame, th, "WHERE'S HOME?", "THE RADAR CENTERS ON THIS ADDRESS", n)
            self._setup_address(frame, v, info)
        elif step == "look":
            self._setup_head(frame, th, "PICK A LOOK", "STYLE + PALETTE · PREVIEW ON THE RIGHT", n)
            self._setup_look(frame, th, info)
        else:
            page = ui.guide_page
            self._setup_head(frame, th, "HOW TO USE OVERHEAD", GUIDE_TITLES[page], n,
                             f"GUIDE {page + 1}/{GUIDE_PAGES}")
            (self._guide_radar, self._guide_tap, self._guide_keys, self._guide_tips)[page](
                frame, v, info)

    def _setup_name(self, frame, v):
        th, ui, s = v.theme, v.setup_ui, v.settings
        self._text_box(frame, th, pygame.Rect(24, 116, 537, 48), "NAME", ui.text, 30)
        if v.clock is not None:
            full, _ = header_parts(v.clock, ui.final_name(), s.get("birthday", ""),
                                   s.get("holiday_country", "US"), clock_ok=v.clock_ok,
                                   holidays_on=s.get("holidays"),
                                   state=s.get("holiday_state", ""),
                                   surprises=False)   # one with the name in it
            self.f.text("GREETING", 15, th.label, "bold", 2).blit(frame, 590, 128)
            self._fit(full, 22, W - 24 - 590, "bold", 2, th.active).blit(frame, 590, 160)
        self._setup_keyboard(frame, th, ui, 180, 50)

    def _setup_address(self, frame, v, info):
        th, ui = v.theme, v.setup_ui
        self._text_box(frame, th, pygame.Rect(24, 116, 977, 48), "ADDRESS", ui.address, 24)
        strip = pygame.Rect(24, 176, 977, 44)
        pygame.draw.rect(frame, th.bg, strip)
        pygame.draw.rect(frame, th.rule, strip, 1)
        x, y = strip.x + 12, strip.y + 29
        hint = "OR SKIP + SET IT ON THE PHONE"
        home = info.get("home")    # (label, lat, lon) saved now, or None
        if ui.find == "finding":
            word, line, col = "LOOKING", "FINDING IT" + " ." * (1 + (pygame.time.get_ticks()
                                                                   // 400) % 3), th.text
        elif ui.find == "found" and ui.found:
            label, lat, lon = ui.found
            word, line, col = "FOUND", f"{label.upper()} · {lat:.3f}, {lon:.3f}", th.active
        elif ui.find == "missing":
            word, line, col = "NOT FOUND", "CHECK THE SPELLING, OR ADD THE CITY", th.warn
            hint = ""
        elif ui.find == "failed":
            word, line, col = "NO LUCK", "COULDN'T REACH THE LOOKUP. CHECK WI-FI OR SKIP", th.warn
            hint = ""
        elif home and not ui.address_changed():
            label, lat, lon = home
            word, line, col = "HOME", f"{label.upper()} · {lat:.3f}, {lon:.3f}", th.active
        else:
            word, line, col = "", "TYPE AN ADDRESS, THEN FIND", th.dim
        r = self.f.text(word, 17, th.warn if col == th.warn else th.label, "bold", 2).blit(
            frame, x, y) if word else pygame.Rect(x - 16, y, 0, 0)
        h = self.f.text(hint, 14, th.dim, "regular", 1) if hint else None
        room = strip.right - 12 - (r.right + 16) - (h.width + 24 if h else 0)
        self._fit(line, 17, room, "bold", 1, col).blit(frame, r.right + 16, y)
        if h:
            h.blit(frame, strip.right - 12, y, "right")
        self._setup_keyboard(frame, th, ui, 230, 46)

    def _setup_look(self, frame, th, info):
        self.f.text("STYLE", 15, th.label, "bold", 2).blit(frame, 24, 110)
        for i, (key, name, note) in enumerate(info.get("styles", [])):
            r = pygame.Rect(24, 118 + i * 58, 516, 50)
            on = key == info.get("style")
            pygame.draw.rect(frame, th.key_bg, r)
            pygame.draw.rect(frame, th.active if on else th.key_border, r, 2)
            self.f.text(name, 22, th.active if on else th.text, "extrabold", 2).blit(
                frame, r.x + 16, r.y + 25)
            self.f.text(note, 13, th.grey, "regular", 1).blit(frame, r.x + 16, r.y + 43)
            if on:
                self.f.text("<SEL>", 16, th.active, "bold", 1).blit_middle(
                    frame, r.right - 16, r.centery, "right")
            self._buttons.append((r, ("setup_style", key)))
        self.f.text("PALETTE", 15, th.label, "bold", 2).blit(frame, 24, 314)
        pals = info.get("palettes", [])
        cols = 2 if len(pals) > 5 else 1
        per = -(-len(pals) // cols)
        cw = (516 - 8 * (cols - 1)) // cols
        pitch = min(36, (498 - 322) // max(1, per))
        for i, (key, pal) in enumerate(pals):
            c, row = divmod(i, per)
            r = pygame.Rect(24 + c * (cw + 8), 322 + row * pitch, cw, pitch - 4)
            on = key == info.get("palette")
            pygame.draw.rect(frame, th.key_bg, r)
            pygame.draw.rect(frame, th.active if on else th.rule, r, 2)
            sw = swatch(pal)[:4 if cols == 1 else 3]
            sw_x = r.right - 10 - len(sw) * 26
            self._fit(pal.name, 18 if cols == 1 else 15, sw_x - r.x - 22, "bold", 2,
                      pal.active).blit_middle(frame, r.x + 12, r.centery)
            for k, col in enumerate(sw):
                pygame.draw.rect(frame, col, pygame.Rect(sw_x + k * 26, r.centery - 8, 20, 16))
            self._buttons.append((r, ("setup_palette", key)))
        # the radar as it'll look
        p = LOOK_PREVIEW
        pygame.draw.rect(frame, th.bg, p)
        pygame.draw.rect(frame, th.key_border, p, 2)
        self.f.text("PREVIEW", 15, th.label, "bold", 2).blit(frame, p.x + 12, p.y + 28)
        box = pygame.Rect(p.x + 12, p.y + 44, *PREVIEW_SIZE)
        img = info.get("preview")
        if img is not None:
            frame.blit(img, box.topleft)
        pygame.draw.rect(frame, th.panel_border, box.inflate(4, 4), 1)
        names = info.get("names", ("", ""))
        self.f.text(names[0], 24, th.active, "extrabold", 2).blit(frame, box.x, box.bottom + 46)
        self.f.text(names[1], 18, th.text, "bold", 2).blit(frame, box.x, box.bottom + 78)

    # ------------------------------------------------------------------ guide
    def _guide_symbol(self, frame, th, style, kind, col, x, y):
        """One traffic symbol, as the chosen style draws it."""
        if style == "console":
            q = 10 if kind == "emergency" else 8
            pygame.draw.rect(frame, col, pygame.Rect(x - q, y - q, 2 * q, 2 * q))
        elif style == "lcars":       # ( ● )
            bracket = th.emergency if kind == "emergency" else (255, 255, 156)
            rect = pygame.Rect(x - 14, y - 14, 28, 28)
            pygame.draw.arc(frame, bracket, rect, 2.3, 3.98, 3)       # (
            pygame.draw.arc(frame, bracket, rect, 5.44, 0.84 + 6.283, 3)   # )
            pygame.draw.circle(frame, col, (x, y), 6)
        else:
            shape = {"traffic": "diamond", "near": "diamond_fill", "close": "circle",
                     "emergency": "square"}[kind]
            self._blit_sprite(frame, shape, col, 1.2, x, y)

    def _guide_radar(self, frame, v, info):
        th, s = v.theme, v.settings
        style = info.get("style", "cockpit")
        box = pygame.Rect(24, 104, *GUIDE_SIZE)
        img = info.get("preview")
        if img is not None:
            frame.blit(img, box.topleft)
        pygame.draw.rect(frame, th.panel_border, box.inflate(4, 4), 1)
        self.f.text("YOUR RADAR, RIGHT NOW", 15, th.label, "bold", 2).blit(
            frame, box.x, box.bottom + 30)
        x0 = 532
        hdg = int(s.get("arc_heading", 0) or 0) % 360
        orient = "NORTH UP" if hdg == 0 else f"HDG {hdg:03d} UP"
        self.f.text("1 SYMBOL = 1 AIRCRAFT.", 17, th.text, "bold", 1).blit(frame, x0, 120)
        if style == "cockpit":        # home is the open triangle at the bottom
            cx, cy = x0 + 8, 140
            pygame.draw.lines(frame, th.text, True, [(cx, cy - 13), (cx + 7, cy + 1),
                                                     (cx - 7, cy + 1)], 2)
            self.f.text(f"= HOME. {orient}.", 17, th.text, "bold", 1).blit(frame, x0 + 24, 146)
        else:
            self.f.text(f"HOME IS THE CENTER. {orient}.", 17, th.text, "bold", 1).blit(
                frame, x0, 146)
        tr = th.traffic.get("large", th.label)
        if style == "cockpit":
            rows = [("traffic", tr, "TRAFFIC", "IN RANGE", th.text),
                    ("near", tr, "NEARBY", "A FEW NM FROM HOME", th.text),
                    ("close", th.alert, "CLOSE", "PRETTY MUCH OVERHEAD", th.alert),
                    ("emergency", th.emergency, "EMERGENCY",
                     "FLASHES · SQUAWK 7700 / 7600 / 7500", th.emergency)]
        else:
            rows = [("traffic", tr, "TRAFFIC", "IN RANGE · COLORED BY TYPE", th.text),
                    ("close", th.alert, "CLOSE", "PRETTY MUCH OVERHEAD", th.alert),
                    ("emergency", th.emergency, "EMERGENCY",
                     "FLASHES · SQUAWK 7700 / 7600 / 7500", th.emergency)]
        for i, (kind, col, title, desc, tcol) in enumerate(rows):
            y = 196 + i * 72
            self._guide_symbol(frame, th, style, kind, col, x0 + 18, y + 18)
            self.f.text(title, 24, tcol, "extrabold", 2).blit(frame, x0 + 52, y + 20)
            self._fit(desc, 16, W - 24 - x0 - 52, "regular", 1, th.label).blit(
                frame, x0 + 52, y + 46)

    def _guide_tap(self, frame, v, info):
        th, units = v.theme, v.settings.get("units", "imperial")
        style = info.get("style", "cockpit")
        close = "<RETURN" if style == "cockpit" else "CLOSE"
        steps = [("TAP ANY AIRCRAFT", "ANYWHERE ON THE RADAR"),
                 ("READ THE PANEL", "FROM, TO, HOW HIGH, HOW FAST"),
                 (close, "OR TAP THE RADAR AGAIN")]
        y = 136
        k = 0.5 * self.glow_k
        for i, (title, desc) in enumerate(steps):
            self.f.text(str(i + 1), 40, th.active, "extrabold", 0, 8 if k else 0, k).blit(
                frame, 24, y + 4)
            self.f.text(title, 22, th.text, "extrabold", 2).blit(frame, 70, y)
            y = self._para(frame, 70, y + 30, desc, 17, th.label, 430, "regular") + 52
        pygame.draw.line(frame, th.rule, (24, 400), (520, 400))
        ufo = ICON_CACHE.get("ufo_unknown", 52, th.dim)
        if ufo is not None:
            frame.blit(ufo, (24, 414))
        self._para(frame, 90, 436, "UFO = TYPE UNKNOWN. PROBABLY NOT ALIENS.", 18, th.label, 420,
                   "regular")
        # a sample of the real panel
        from .cockpit import PANEL, PX1
        self._panel_frame(frame, th)
        self._aircraft_heading(frame, th, SAMPLE, SAMPLE_AC.label)
        self._pair(frame, th, 246, "ORIGIN", "DEST", "KDCA", "KORD", th.selected, th.selected)
        self._pair(frame, th, 310, "ALTITUDE", "GROUND SPD", U.altitude(12400, units),
                   U.speed(312, units), th.active, th.active)
        self._pair(frame, th, 374, "HEADING", "SQUAWK", U.heading(287), "4521")
        self.f.text("SAMPLE DATA", 15, th.grey, "regular", 2).blit(
            frame, PX1, PANEL.bottom - 22, "right")

    def _guide_keys(self, frame, v, info):
        th = v.theme
        style = info.get("style", "cockpit")
        intro, rows, note = GUIDE3.get(style, GUIDE3["cockpit"])
        self.f.text(intro, 19, th.text, "bold", 1).blit(frame, 24, 120)
        ax, ay = KEYS_AT
        k = KEYS_SIZE[0] / W
        box = pygame.Rect(ax, ay, *KEYS_SIZE)
        img = info.get("preview")
        if img is not None:
            frame.blit(img, box.topleft)
        pygame.draw.rect(frame, th.key_border, box.inflate(4, 4), 2)

        def m(x, y):
            return ax + x * k, ay + y * k

        col = th.label
        tip = CALLOUT_X - 10
        ly = [r + 14 for r in ROWS]
        if style == "console":
            from .console import INSET, LOCK_H, LOCK_W, MODE_KEYS, TRK
            keys = {label: r for _, label, r in MODE_KEYS}
            for row, label in ((1, "SETUP"), (2, "WEATHER"), (3, "FLIGHT")):
                r = keys[label]
                x, y = m(r.centerx, r.bottom)
                self._lead(frame, col, [(x, y), (x, ly[row]), (tip, ly[row])])
            lock = pygame.Rect(TRK.x + INSET + 12, TRK.bottom - INSET - 12 - LOCK_H, LOCK_W, LOCK_H)
            view = lock.move(0, -(LOCK_H + 10))
            for r in (view, lock):          # both into the last callout
                x, y = m(r.right, r.centery)
                self._lead(frame, col, [(x, y), (615, y), (615, ly[4]), (tip, ly[4])])
            callout_rows = [ROWS[i + 1] for i in range(len(rows))]
        elif style == "lcars":
            from .lcars import ROWS as LROW_KEYS
            from .lcars import row_rect
            for i in range(len(LROW_KEYS)):
                r = row_rect(i)
                x, y = m(r.right, r.centery)
                ex = 560 + 10 * i
                y2 = LCARS_ROWS[i] + 14
                self._lead(frame, col, [(x + 2, y), (ex, y), (ex, y2), (tip, y2)])
            callout_rows = list(LCARS_ROWS)
        else:
            from .cockpit import KEY_SLOTS, key_rect, lock_rect
            top = m(0, key_rect(0).y)[1]
            xs = [m(key_rect(i).centerx, 0)[0] for i in range(KEY_SLOTS)]
            for row in range(3):
                self._lead(frame, col, [(xs[row], top), (xs[row], ly[row]), (tip, ly[row])])
            pygame.draw.line(frame, col, (round(xs[3]), round(top)), (round(xs[3]), ly[2]), 2)
            pygame.draw.circle(frame, col, (round(xs[3]), round(top)), 4)
            for row, r, bend in ((3, lock_rect(), 600), (4, key_rect(KEY_SLOTS - 1), 615)):
                x, y = m(r.right, r.centery)
                self._lead(frame, col, [(x, y), (bend, y), (bend, ly[row]), (tip, ly[row])])
            callout_rows = list(ROWS)
        for (label, desc), y in zip(rows, callout_rows):
            self.f.text(label, 19, th.active, "extrabold", 1).blit(frame, CALLOUT_X, y + 19)
            self._fit(desc, 15, W - 16 - CALLOUT_X, "regular", 1, th.text).blit(
                frame, CALLOUT_X, y + 42)
        pygame.draw.line(frame, th.rule, (24, 446), (W - 24, 446))
        self._fit(note, 16, W - 48, "bold", 1, th.label).blit(frame, 24, 474)

    def _guide_tips(self, frame, v, info):
        th, s = v.theme, v.settings
        menu = "MENU" if info.get("style", "cockpit") == "cockpit" else "SETUP"
        if s.get("sleep_enabled", True):
            span = clock_range(s.get("sleep_time", "23:00"), s.get("wake_time", "06:00"),
                               s.get("clock", "24"))
            sleep = f"SCREEN SLEEPS {span}. TAP IT TO WAKE IT UP."
        else:
            sleep = "NIGHT SLEEP IS OFF. TURN IT ON IN PHONE SETUP. TAP TO WAKE IT ANY TIME."
        dims = ("DIMS WHEN THE SKY'S EMPTY. PERKS BACK UP WHEN AN AIRCRAFT SHOWS."
                if s.get("auto_dim", True) else "AUTO DIM IS OFF, SO IT STAYS BRIGHT.")
        cards = [("SLEEPS AT NIGHT", sleep, th.label, th.key_border),
                 ("DIMS WHEN QUIET", dims, th.label, th.key_border),
                 ("FLASHING RED", "EMERGENCY SQUAWK. ALWAYS SHOWS, FILTERS OR NOT.", th.emergency,
                  th.emergency),
                 ("CHANGE ANYTHING", f"{menu} > PHONE SETUP. SCAN THE CODE W/ YOUR PHONE.",
                  th.active, th.key_border)]
        cw, ch = (W - 48 - 16) // 2, 190
        for i, (title, desc, tcol, bcol) in enumerate(cards):
            r = pygame.Rect(24 + (i % 2) * (cw + 16), 100 + (i // 2) * (ch + 16), cw, ch)
            pygame.draw.rect(frame, th.key_bg, r)
            pygame.draw.rect(frame, bcol, r, 2)
            self.f.text(title, 22, tcol, "extrabold", 2).blit(frame, r.x + 18, r.y + 38)
            self._para(frame, r.x + 18, r.y + 82, desc, 19, th.text, cw - 36, "bold", 1, 28)

    # ------------------------------------------------------------------ start over
    def _render_startover(self, frame, v):
        th, page = v.theme, v.startover or "choose"
        frame.fill(th.bg)
        if page == "on":
            self._setup_head(frame, th, "SETUP MODE ON",
                             "THE WELCOME SETUP OPENS AT THE NEXT START")
            r = pygame.Rect(24, 104, 976, 196)
            pygame.draw.rect(frame, th.key_bg, r)
            pygame.draw.rect(frame, th.active, r, 2)
            self._para(frame, 48, 150, "SETTINGS KEPT. RESTART IT (OR UNPLUG IT + PLUG IT BACK "
                       "IN) AND THE NEW CREW GETS THE WELCOME SETUP.", 22, th.text, 920)
            return
        if page == "reset":
            self._setup_head(frame, th, "RESET EVERYTHING?", "THIS CAN'T BE UNDONE",
                             color=th.emergency)
            r = pygame.Rect(24, 104, 976, 276)
            pygame.draw.rect(frame, th.key_bg, r)
            pygame.draw.rect(frame, th.emergency, r, 2)
            self.f.text("GOES BACK TO DEFAULT", 16, th.label, "bold", 2).blit(frame, 48, 140)
            for i, line in enumerate(("NAME AND GREETINGS", "HOME ADDRESS AND RANGE",
                                      "STYLE, COLORS AND GLOW", "FILTERS, SLEEP AND WAKE TIMES")):
                self.f.text("· " + line, 20, th.text, "bold", 1).blit(frame, 48, 176 + i * 34)
            self.f.text("WI-FI STAYS CONNECTED", 16, th.active, "bold", 2).blit(frame, 48, 322)
            self.f.text("THEN THE WELCOME SETUP RUNS.", 20, th.label, "bold", 1).blit(
                frame, 48, 352)
            return
        self._setup_head(frame, th, "START OVER", "RUN THE WELCOME AGAIN OR WIPE IT CLEAN")
        opts = [("mode", "SETUP MODE>", "KEEPS EVERY SETTING. NEXT BOOT RUNS THE WELCOME SETUP: "
                 "NAME, HOME, LOOK + THE GUIDE.", th.active, th.key_border),
                ("reset", "RESET ALL SETTINGS>", "BACK TO FACTORY SETTINGS, THEN THE WELCOME "
                 "SETUP. ASKS FIRST.", th.emergency, th.emergency)]
        for i, (action, title, desc, tcol, bcol) in enumerate(opts):
            r = pygame.Rect(24, 104 + i * 196, 976, 180)
            on = v.pressed == f"SO_{action.upper()}"
            pygame.draw.rect(frame, th.key_bg, r)
            pygame.draw.rect(frame, bcol, r, 3 if on else 2)
            self.f.text(title, 28, tcol, "extrabold", 2).blit(frame, 48, r.y + 52)
            self._para(frame, 48, r.y + 100, desc, 20, th.text, 900)
            self._buttons.append((r, ("startover", action)))
