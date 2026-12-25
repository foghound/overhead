"""What every layout module gets each frame, and what it must provide.

A layout (Cockpit, Console or LCARS) draws the same screens from the same
View: flight, flight + aircraft detail, weather, weather + conditions,
menu, and the boot greeting. It reports taps back as small action tuples.
"""

from dataclasses import dataclass, field

import pygame

from .. import units as U
from ..gfx import draw as D


@dataclass
class View:
    settings: dict
    theme: object
    screen: str = "flight"            # flight | weather | wifi | power | shutdown | setup | startover
    panel: str = None                 # None | aircraft | conditions | menu
    header: str = ""
    header_short: str = ""            # the greeting without the name, when the full one won't fit
    tracks: list = field(default_factory=list)
    selected: object = None           # model.Track
    selected_lost: bool = False
    route: tuple = ("none", None)
    feed_status: tuple = ("", "dim")  # (text, theme role)
    wx_radar: object = None
    wx_status: tuple = ("", "dim")
    conditions: object = None
    cond_status: str = ""
    menu: dict = field(default_factory=dict)
    flash_on: bool = True
    pressed: str = None               # soft key briefly highlighted
    wifi: object = None               # net.wifi.WifiState
    wifi_ui: object = None            # wifi_ui.WifiUI
    forget_pending: str = None        # ssid waiting for a second FORGET tap
    power_msg: str = ""               # power page note (e.g. shutdown failed)
    panel_page: int = 0               # aircraft panel page (0, 1)
    now: float = 0.0                  # time.monotonic()
    clock: object = None              # local datetime
    clock_ok: bool = True             # False until the time is synced
    locked: bool = False              # LOCK: no screen cycling, no zoom
    side_hidden: bool = False         # Console / LCARS: side column hidden
    airports: list = field(default_factory=list)   # [(code, size, dist NM, bearing)]
    airport: tuple = None             # (airports.Airport, dist NM, bearing): the airport panel
    board: object = None              # board.Board: its INBOUND / OUTBOUND lists
    selected_airport: str = None      # its code, drawn highlighted on the scope
    setup_ui: object = None           # setup_ui.SetupUI
    setup: dict = field(default_factory=dict)   # welcome setup: choices and preview
    startover: str = None             # START OVER page: choose | on | reset


@dataclass
class BootView:
    theme: object
    version: str
    greeting: str                     # "" = greeting turned off
    lines: list                       # [(text, status word, theme role)]
    t: float                          # seconds since boot screen started
    type_start: float = 1.2           # when typing the greeting starts
    char_time: float = 0.065


DOT_FRAMES = (".    ", ". .  ", ". . .")   # same width, so right-aligned text stays put
DOT_STEP_S = 0.35


def dots(t):
    """Animated ". . ." for something that's working: pass time.monotonic()."""
    return DOT_FRAMES[int(t / DOT_STEP_S) % len(DOT_FRAMES)]


def animate_dots(text, t):
    """"CHECKING..." -> "CHECKING . . ." with the dots moving."""
    if not text or not text.endswith("..."):
        return text
    head = text[:-3].rstrip()
    return f"{head} {dots(t)}" if head else dots(t)


# The setup menu, the same in every layout: (left column, right column).
# "own" is the layout's own first item (Cockpit and LCARS: VIEW; Console:
# RANGE, since it has no RNG keys, with VIEW on the scope instead). The
# update message goes under the left column.
MENU_GRID = (("own", "style", "theme", "glow", "startover"),
             ("wifi", "update", "power", "phone", "about"))
MENU_ROWS = 5

# Full screens every layout borrows from Cockpit.
DELEGATED = ("wifi", "power", "shutdown", "setup", "startover")


def menu_columns(items, own):
    """[(left items), (right items)] as (item, label, value, role) tuples,
    from the menu's {slot: line} dict."""
    return [[items[own if k == "own" else k] for k in col if (own if k == "own" else k) in items]
            for col in MENU_GRID]


class Layout:
    animated = False   # True: redraw at full rate even when nothing else moves
    side_toggle = False  # True: the active mode key hides / shows the side column
    PALETTE_SETTING = "theme"   # the setting PALETTE changes (LCARS keeps its own)

    @staticmethod
    def palettes():
        """{setting value: Theme} that PALETTE steps through."""
        from ..themes import THEMES
        return THEMES

    def theme(self, s):
        p = self.palettes()
        return p.get(s.get(self.PALETTE_SETTING)) or next(iter(p.values()))

    """Interface. Actions returned by hit_test():
    ("key", name) name in TFC WX RNG_UP RNG_DN LOCK MENU
    ("select", hex) | ("close",) | ("conditions",) | ("menu", item) | ("page",)
    ("airport", code) | ("tab", index)
    ("wifi_net", ssid) | ("wifi_forget", ssid) | ("kbd", key)
    ("setup_style", style) | ("setup_palette", key) | ("startover", "mode" | "reset")
    """

    def render(self, frame, view):
        raise NotImplementedError

    def render_boot(self, frame, boot):
        raise NotImplementedError

    def hit_test(self, pos, view):
        raise NotImplementedError


AIRPORT_SCALE = {"large": 1.0, "medium": 0.8, "small": 0.6}


def airport_symbols(frame, airports, xy, color, r, clip, taken, width=1, selected=None,
                    sel_color=None):
    """Airports as hollow circles (like a nav display). Planes come first:
    an airport under a plane or its label is skipped until it moves on,
    except the selected one, which is always drawn, in sel_color.
    Returns [(code, x, y, radius)] for airport_labels() and tapping."""
    out = []
    for code, size, dist, bearing in airports:
        pos = xy(dist, bearing)
        if pos is None:   # off the scope (e.g. outside the arc)
            continue
        x, y = pos
        rr = max(3.0, r * AIRPORT_SCALE.get(size, 0.6))
        box = pygame.Rect(round(x - rr - 1), round(y - rr - 1), round(2 * rr + 2), round(2 * rr + 2))
        chosen = code == selected
        if not clip.contains(box) or (box.collidelist(taken) >= 0 and not chosen):
            continue
        if chosen:
            D.arc(frame, sel_color or color, x, y, rr + 1, 0, 360, width + 1)
            D.arc(frame, sel_color or color, x, y, rr * 0.35, 0, 360, width + 1)
        else:
            D.arc(frame, color, x, y, rr, 0, 360, width)
        taken.append(box)
        out.append((code, x, y, rr))
    return out


def nearest(points, pos, radius):
    """The key of the point nearest pos within radius: points are (key, x, y, ...)."""
    best, best_d = None, radius
    for key, x, y, *_ in points:
        d = ((x - pos[0]) ** 2 + (y - pos[1]) ** 2) ** 0.5
        if d < best_d:
            best, best_d = key, d
    return best


# ---------------------------------------------------------------- airport panel
AIRPORT_TABS = ("INBOUND", "OUTBOUND")


def airport_facts(v):
    """What the airport panel says about the airport itself."""
    ap, dist, brg = v.airport
    units = v.settings["units"]
    rwy = "---"
    if ap.runways:
        ident, length = ap.runways[0]
        rwy = f"{ident} {U.altitude(length, units)}"
    return {
        "code": ap.code,
        "name": ap.name.upper() or ap.code,
        "city": ap.city or "---",
        "where": f"{U.distance(dist, units)} {round(brg) % 360:03d}°",
        "elev": "---" if ap.elev is None else U.altitude(ap.elev, units),
        "rwy": rwy,
    }


def board_rows(v):
    """(tab, [(hex, callsign, from/to, distance, altitude)], (n inbound, n outbound))."""
    b = v.board
    units = v.settings["units"]
    tab = v.panel_page % 2
    rows = ((b.inbound, b.outbound)[tab] if b else [])
    out = [(r.track.hex, r.track.ac.label, r.other, U.distance(r.gap_nm, units),
            U.altitude(r.track.ac.alt, units, r.track.ac.on_ground)) for r in rows]
    counts = (len(b.inbound), len(b.outbound)) if b else (0, 0)
    return tab, out, counts


def board_note(v):
    b = v.board
    if b is not None and b.pending:
        return f"LOOKING UP {b.pending} ROUTE{'S' if b.pending != 1 else ''}"
    return "ROUTES MAY VARY"


def board_empty(v, tab):
    b = v.board
    if b is not None and b.pending:
        return "LOOKING UP ROUTES"
    return f"NO {AIRPORT_TABS[tab]} TRAFFIC"


def fit_header(measure, full, short, room, big, mid, small, wrap=False, cache=None):
    """How the greeting fits in `room` pixels: (lines, size).

    measure(text, size) gives a width. In order it tries: the full greeting
    from size `big` down to `mid`; the same without the name (`short`); with
    `wrap`, the full one and then the short one on two lines, from `mid` down
    to `small`; and last the short one at `small`, whatever its width.
    """
    key = (full, short, room, big, mid, small, wrap)
    if cache is not None and key in cache:
        return cache[key]
    out = None
    texts = [full] + ([short] if short and short != full else [])
    for text in texts:
        for size in range(big, mid - 1, -1):
            if measure(text, size) <= room:
                out = ([text], size)
                break
        if out:
            break
    if out is None and wrap:
        for text in texts:
            words = text.split()
            for size in range(mid, small - 1, -1):
                best = None
                for i in range(1, len(words)):
                    lines = [" ".join(words[:i]), " ".join(words[i:])]
                    w = max(measure(ln, size) for ln in lines)
                    if w <= room and (best is None or w < best[0]):
                        best = (w, lines)
                if best:
                    out = (best[1], size)
                    break
            if out:
                break
    if out is None:
        out = ([texts[-1]], small)
    if cache is not None:
        if len(cache) > 32:
            cache.clear()
        cache[key] = out
    return out


def ring_label(nm):
    """A ring's distance: whole numbers as they are, thirds to one decimal
    (20 NM rings read 6.7 and 13.3, not 6.66667)."""
    return f"{nm:g}" if abs(nm - round(nm)) < 0.05 else f"{nm:.1f}"


def fit_lines(make, text, room, size):
    """A short line of text that has to stay inside `room` pixels, like the
    weather beside the temperature: [rendered line, ...]. One line if it
    fits, otherwise two, split where they come out the narrowest. It never
    gets smaller, so it stays readable on a 5 inch screen. make(text, size)
    renders."""
    one = make(text, size)
    words = text.split()
    if one.width <= room or len(words) < 2:
        return [one]
    best = None
    for i in range(1, len(words)):
        lines = [make(" ".join(words[:i]), size), make(" ".join(words[i:]), size)]
        w = max(ln.width for ln in lines)
        if best is None or w < best[0]:
            best = (w, lines)
    return best[1]


def airport_labels(frame, marks, make_text, taken, clip):
    """Each airport's code beside its circle, drawn after the plane labels
    and only where it fits: plane labels always win the space."""
    for code, x, y, rr in marks:
        t = make_text(code)
        for lx, anchor in ((x + rr + 4, "left"), (x - rr - 4, "right")):
            left = lx if anchor == "left" else lx - t.width
            rect = pygame.Rect(round(left), round(y - t.cap / 2 - 1), round(t.width) + 1,
                               round(t.cap + 3))
            if not clip.contains(rect) or rect.collidelist(taken) >= 0:
                continue
            t.blit(frame, lx, y + t.cap / 2, anchor)
            taken.append(rect)
            break
