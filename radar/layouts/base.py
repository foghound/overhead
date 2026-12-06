"""What every layout module gets each frame, and what it must provide.

A layout (Cockpit, Console or LCARS) draws the same screens from the same
View: flight, flight + aircraft detail, weather, weather + conditions,
menu, and the boot greeting. It reports taps back as small action tuples.
"""

from dataclasses import dataclass, field

import pygame

from ..gfx import draw as D


@dataclass
class View:
    settings: dict
    theme: object
    screen: str = "flight"            # flight | weather | wifi | power | shutdown
    panel: str = None                 # None | aircraft | conditions | menu
    header: str = ""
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
# "own" is the layout's own first item (Cockpit: VIEW; Console: RANGE, since
# it has no RNG keys). The left column's last row stays free for the update
# message.
MENU_GRID = (("own", "style", "theme", "glow"),
             ("wifi", "update", "power", "phone", "about"))
MENU_ROWS = 5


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
    ("wifi_net", ssid) | ("wifi_forget", ssid) | ("kbd", key)
    """

    def render(self, frame, view):
        raise NotImplementedError

    def render_boot(self, frame, boot):
        raise NotImplementedError

    def hit_test(self, pos, view):
        raise NotImplementedError


AIRPORT_SCALE = {"large": 1.0, "medium": 0.8, "small": 0.6}


def airport_symbols(frame, airports, xy, color, r, clip, taken, width=1):
    """Airports as hollow circles (like a nav display). Planes come first:
    an airport under a plane or its label is skipped until it moves on.
    Returns [(code, x, y, radius)] for airport_labels()."""
    out = []
    for code, size, dist, bearing in airports:
        x, y = xy(dist, bearing)
        rr = max(3.0, r * AIRPORT_SCALE.get(size, 0.6))
        box = pygame.Rect(round(x - rr - 1), round(y - rr - 1), round(2 * rr + 2), round(2 * rr + 2))
        if not clip.contains(box) or box.collidelist(taken) >= 0:
            continue
        D.arc(frame, color, x, y, rr, 0, 360, width)
        taken.append(box)
        out.append((code, x, y, rr))
    return out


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
