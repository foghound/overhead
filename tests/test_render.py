"""Smoke test: every screen, theme and view renders without errors, and taps
land where the mockups put things."""

import os
import sys

import pytest

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

pygame = pytest.importorskip("pygame")


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("OVERHEAD_DATA_DIR", str(tmp_path))
    for m in [m for m in sys.modules if m.startswith("radar")]:
        del sys.modules[m]  # re-read config with the temp data dir
    from radar.main import App, main  # noqa: F401
    import argparse
    args = argparse.Namespace(demo=True, screenshot="x.png", windowed=False, state="flight",
                              verbose=False)
    a = App(args)
    a.init_display()
    a.shift = (0, 0)
    yield a
    pygame.quit()


@pytest.mark.parametrize("theme", ["neon", "mono", "desert", "enterprise", "icing"])
@pytest.mark.parametrize("view", ["arc", "rose"])
def test_all_screens_render(app, theme, view):
    import time
    app.store.update({"theme": theme, "view": view, "arc_heading": 45 if view == "arc" else 0})
    s = app.settings()
    now = time.monotonic()
    wall = __import__("datetime").datetime(2026, 12, 25, 9)
    tracks = app.tracks(s, now)
    assert len(tracks) == 7
    for screen, panel, page in [("flight", None, 0), ("flight", "aircraft", 0),
                                ("flight", "aircraft", 1), ("weather", None, 0),
                                ("weather", "conditions", 0), ("flight", "menu", 0),
                                ("flight", "menu", "phone"), ("flight", "menu", "about")]:
        app.screen, app.panel = screen, panel
        app.selected_hex = tracks[0].hex if panel == "aircraft" else None
        app.panel_page = page if panel == "aircraft" else 0
        app.menu_page = page if panel == "menu" and page else None
        app.fade = 1.0
        app.render(s, now, wall, tracks)
        app.compose(0.5, dict(s, scanlines=True))
    app.screen = "boot"
    app.boot_start = now - 2
    app.render(s, now, wall, tracks)


def test_taps(app):
    import time
    s = app.settings()
    now = time.monotonic()
    wall = __import__("datetime").datetime(2026, 12, 25, 9)
    tracks = app.tracks(s, now)
    app.screen, app.fade = "flight", 1.0
    view = app.render(s, now, wall, tracks)
    # tap the AAL1957 diamond
    app.tap((603, 316), view)
    assert app.panel == "aircraft"
    assert app.selected_hex == next(t.hex for t in tracks if t.ac.callsign == "AAL1957")
    view = app.render(s, now, wall, tracks)
    app.tap((960, 132), view)          # page number: 1/2 -> 2/2
    assert app.panel_page == 1
    view = app.render(s, now, wall, tracks)
    app.tap((960, 132), view)
    assert app.panel_page == 0
    app.tap((590, 470), view)          # <RETURN
    assert app.panel is None
    view = app.render(s, now, wall, tracks)
    app.tap((313, 566), view)          # WX soft key
    assert app.screen == "weather"
    view = app.render(s, now, wall, tracks)
    app.tap((512, 300), view)          # tap radar -> conditions
    assert app.panel == "conditions"
    view = app.render(s, now, wall, tracks)
    app.tap((712, 566), view)          # RNG down
    assert app.settings()["range_nm"] == 20
    view = app.render(app.settings(), now, wall, tracks)
    app.tap((913, 566), view)          # MENU
    assert app.panel == "menu"
    view = app.render(app.settings(), now, wall, tracks)
    app.tap((900, 385), view)          # PHONE SETUP / MORE SETTINGS: QR code page
    assert app.menu_page == "phone"
    view = app.render(app.settings(), now, wall, tracks)
    app.tap((590, 470), view)          # <RETURN to the menu
    assert app.panel == "menu" and app.menu_page is None
    view = app.render(app.settings(), now, wall, tracks)
    app.tap((900, 450), view)          # ABOUT: QR code for the author's GitHub
    assert app.menu_page == "about"
    view = app.render(app.settings(), now, wall, tracks)
    app.tap((590, 470), view)          # <RETURN to the menu
    assert app.menu_page is None
    view = app.render(app.settings(), now, wall, tracks)
    app.tap((900, 320), view)          # POWER
    assert app.screen == "power"


def _frame(app):
    import time
    s = app.settings()
    now = time.monotonic()
    wall = __import__("datetime").datetime(2026, 12, 25, 9)
    return app.render(s, now, wall, app.tracks(s, now))


@pytest.mark.parametrize("theme", ["neon", "mono", "desert", "enterprise", "icing"])
def test_power_screens_render(app, theme):
    app.store.update({"theme": theme})
    app.screen, app.fade = "flight", 1.0
    app.menu_action("power")
    assert app.screen == "power"
    _frame(app)
    app.power_msg = "COULD NOT SHUT DOWN (SEE INSTALL.SH)"
    _frame(app)
    app.screen = "shutdown"
    _frame(app)


def test_power_page_keys(app, monkeypatch):
    import time
    app.screen, app.fade = "weather", 1.0
    app.open_power()
    view = _frame(app)
    app.tap((112, 566), view)                     # CANCEL
    assert app.screen == "weather"
    app.open_power()
    view = _frame(app)
    app.tap((512, 566), view)                     # an empty key does nothing
    assert app.screen == "power"
    app.tap((512, 190), view)                     # the SLEEP card
    assert app.screen == "weather" and app.power.forced

    app.power.forced = False
    app.open_power()
    view = _frame(app)
    app.tap((512, 390), view)                     # the SHUT DOWN card
    assert app.screen == "shutdown"
    app.tap((112, 566), _frame(app))              # no way back once started
    assert app.screen == "shutdown"
    app.check_shutdown(time.monotonic() + 5)      # demo: never really powers off
    assert app.screen == "power" and "DEMO" in app.power_msg

    import radar.power as P
    calls = []
    monkeypatch.setattr(P, "power_off", lambda dry_run: calls.append(dry_run) or (True, ""))
    app.demo = False
    app.power_key("SHUTDOWN")
    app.check_shutdown(time.monotonic() + 5)
    assert calls == [False] and app.screen == "shutdown"

    monkeypatch.setattr(P, "power_off", lambda dry_run: (False, "Access denied"))
    app.screen = "power"
    app.power_key("SHUTDOWN")
    app.check_shutdown(time.monotonic() + 5)
    assert app.screen == "power" and "COULD NOT" in app.power_msg


def test_power_off_dry_run_and_missing_systemctl(monkeypatch):
    from radar import power as P
    assert P.power_off(dry_run=True) == (False, "dry run")
    monkeypatch.setattr(P.shutil, "which", lambda name: None)
    assert P.power_off() == (False, "systemctl not found")


# ------------------------------------------------------------------ console
def _console(app, view="rose"):
    app.on_settings_changed(app.store.update({"style": "console", "view": view}))
    app.screen, app.fade = "flight", 1.0
    view = _frame(app)
    from radar.layouts.console import Console
    assert isinstance(app.layout, Console) and app.layout.animated
    return view


@pytest.mark.parametrize("theme", ["neon", "mono", "desert", "enterprise", "icing"])
def test_console_screens_render(app, theme):
    import time
    app.store.update({"theme": theme})
    _console(app)
    s = app.settings()
    now = time.monotonic()
    wall = __import__("datetime").datetime(2026, 12, 25, 9)
    tracks = app.tracks(s, now)
    for screen, panel, page in [("flight", None, 0), ("flight", "aircraft", 0),
                                ("weather", None, 0), ("weather", "conditions", 0),
                                ("weather", "aircraft", 0),
                                ("flight", "menu", 0), ("flight", "menu", "phone"),
                                ("flight", "menu", "about")]:
        app.screen, app.panel = screen, panel
        app.selected_hex = tracks[0].hex if panel == "aircraft" else None
        app.menu_page = page if panel == "menu" and page else None
        for t in (now, now + 1.3, now + 2.7):       # sweep at different angles
            app.render(s, t, wall, tracks)
        app.compose(0.5, dict(s, scanlines=True))
    app.panel, app.menu_page = None, None
    for screen in ("wifi", "power", "shutdown"):    # shared full-screen pages
        app.screen = screen
        app.render(s, now, wall, tracks)
    app.screen = "boot"
    app.boot_start = now - 2
    app.render(s, now, wall, tracks)


def test_console_taps(app):
    view = _console(app)
    lay = app.layout
    assert lay.animated                # the sweep turns on the flight scope
    # tap a target on the scope -> TRK-2 selected track fills the right column
    hx, ax, ay = lay._hits[0]
    app.tap((ax, ay), view)
    assert app.panel == "aircraft" and app.selected_hex == hx
    view = _frame(app)
    app.tap((819, 537), view)          # CLOSE
    assert app.panel is None
    view = _frame(app)
    app.tap((819, 79), view)           # WEATHER mode key
    assert app.screen == "weather"
    view = _frame(app)
    assert not lay.animated            # the weather fan doesn't sweep
    app.tap((314, 400), view)          # tap the radar -> full conditions
    assert app.panel == "conditions"
    view = _frame(app)
    app.tap((819, 541), view)          # CLOSE
    assert app.panel is None
    view = _frame(app)
    app.tap((949, 79), view)           # SETUP mode key
    assert app.panel == "menu"
    view = _frame(app)
    rng = app.settings()["range_nm"]
    app.tap((290, 225), view)          # RANGE +
    assert app.settings()["range_nm"] > rng
    view = _frame(app)
    app.tap((224, 225), view)          # RANGE -
    assert app.settings()["range_nm"] == rng
    view = _frame(app)
    app.tap((500, 440), view)          # PHONE SETUP / MORE SETTINGS: QR code
    assert app.menu_page == "phone"
    view = _frame(app)
    app.tap((120, 548), view)          # RETURN to setup
    assert app.panel == "menu" and app.menu_page is None
    view = _frame(app)
    app.tap((500, 515), view)          # FOGHOUND / ABOUT
    assert app.menu_page == "about"
    view = _frame(app)
    app.tap((120, 548), view)
    view = _frame(app)
    app.tap((688, 79), view)           # FLIGHT mode key closes setup
    assert app.screen == "flight" and app.panel is None
    view = _frame(app)
    app.tap((949, 79), view)
    view = _frame(app)
    app.tap((500, 366), view)          # POWER
    assert app.screen == "power"
    view = _frame(app)
    app.tap((111, 549), view)          # CANCEL (the shared power page)
    assert app.screen == "flight"


def test_console_style_switch(app):
    view = _console(app)
    app.tap((949, 79), view)
    view = _frame(app)
    app.tap((100, 292), view)          # STYLE: on to LCARS
    app.finish_applying(float("inf"))
    assert app.settings()["style"] == "lcars"
    _frame(app)
    from radar.layouts.lcars import Lcars
    assert type(app.layout) is Lcars


def test_console_weather_helpers():
    from radar.data.weather import WxRadar
    from radar.layouts.console import cell_phrase, fan_rings, strongest_cell
    assert fan_rings(30) == [10, 20]
    assert fan_rings(20) == [5, 10, 15]
    assert fan_rings(10) == [5]
    n = 40
    lv = bytearray(n * n)
    for y in range(4, 10):            # heavy patch in the north-west corner
        for x in range(4, 10):
            lv[y * n + x] = 3
    for x in range(30, 36):           # bigger light patch to the east
        for y in range(15, 25):
            lv[y * n + x] = 1
    radar = WxRadar(bytes(lv), n, 20.0, None)
    level, brg, dist = strongest_cell(radar)
    assert level == 3 and 300 < brg < 330 and dist > 10
    assert cell_phrase((level, brg, dist)) == "HEAVY CELL TO THE NW"
    assert cell_phrase((2, 90, 1.0)) == "MODERATE CELL OVERHEAD"
    assert strongest_cell(WxRadar(bytes(n * n), n, 20.0, None)) is None
    assert cell_phrase(None) == "NO PRECIP IN RANGE"


def test_menus_match_between_styles(app):
    """Both styles show the same setup items in the same places."""
    from radar.layouts.base import menu_columns
    items = app.menu(app.settings())["items"]
    ck, con = menu_columns(items, "view"), menu_columns(items, "range")
    assert [i[0] for i in ck[1]] == [i[0] for i in con[1]] == ["wifi", "update", "power",
                                                               "phone", "about"]
    assert [i[0] for i in ck[0][1:]] == [i[0] for i in con[0][1:]] == ["style", "theme", "glow",
                                                                       "startover"]
    assert (ck[0][0][0], con[0][0][0]) == ("view", "range")


def test_cockpit_menu_style_toggle(app):
    import time
    app.screen, app.fade = "flight", 1.0
    app.panel = "menu"
    view = _frame(app)
    app.tap((600, 256), view)          # STYLE (left column, second row)
    assert app.settings()["style"] == "cockpit"     # . . . shows first
    assert app.menu(app.settings())["items"]["style"][2].startswith(".")
    app.finish_applying(float("inf"))
    assert app.settings()["style"] == "console"
    _frame(app)
    from radar.layouts.console import Console
    assert isinstance(app.layout, Console)


# ------------------------------------------------------------------ zoom
def _finger(app, view, kind, fid, x, y):
    ev = pygame.event.Event(kind, touch_id=1, finger_id=fid, x=x / 1024, y=y / 600,
                            dx=0, dy=0, pressure=1)
    app.handle(ev, view)


def test_pinch_zooms_range_and_is_not_a_tap(app):
    app.screen, app.fade = "flight", 1.0
    app.display = pygame.display.get_surface()
    app.origin = (0, 0)
    view = _frame(app)
    assert app.settings()["range_nm"] == 30
    # spread two fingers apart: zoom in one step per 1.3x
    _finger(app, view, pygame.FINGERDOWN, 1, 450, 300)
    _finger(app, view, pygame.FINGERDOWN, 2, 550, 300)
    _finger(app, view, pygame.FINGERMOTION, 1, 440, 300)    # sets the baseline (110)
    _finger(app, view, pygame.FINGERMOTION, 1, 400, 300)    # 150: >1.3x -> 20 NM
    assert app.settings()["range_nm"] == 20
    _finger(app, view, pygame.FINGERMOTION, 2, 610, 300)    # 210: >1.3x -> 10 NM
    assert app.settings()["range_nm"] == 10
    _finger(app, view, pygame.FINGERUP, 1, 400, 300)
    _finger(app, view, pygame.FINGERUP, 2, 610, 300)
    assert app.panel is None and app.screen == "flight"      # no tap fired
    # pinch together: zoom out
    _finger(app, view, pygame.FINGERDOWN, 1, 300, 300)
    _finger(app, view, pygame.FINGERDOWN, 2, 700, 300)
    _finger(app, view, pygame.FINGERMOTION, 1, 300, 300)
    _finger(app, view, pygame.FINGERMOTION, 1, 450, 300)    # 400 -> 250: < 1/1.3
    assert app.settings()["range_nm"] == 20


def test_single_finger_taps_on_lift_unless_it_slides(app):
    app.screen, app.fade = "flight", 1.0
    app.display = pygame.display.get_surface()
    app.origin = (0, 0)
    view = _frame(app)
    _finger(app, view, pygame.FINGERDOWN, 1, 913, 566)      # MENU soft key
    assert app.panel is None                                 # not yet
    _finger(app, view, pygame.FINGERUP, 1, 913, 566)
    assert app.panel == "menu"
    app.close_panel()
    view = _frame(app)
    _finger(app, view, pygame.FINGERDOWN, 1, 913, 566)
    _finger(app, view, pygame.FINGERMOTION, 1, 700, 566)     # slid off: no tap
    _finger(app, view, pygame.FINGERUP, 1, 700, 566)
    assert app.panel is None


def test_ctrl_keys_and_wheel_zoom(app):
    app.screen, app.fade = "flight", 1.0
    view = _frame(app)

    def key(k):
        app.handle(pygame.event.Event(pygame.KEYDOWN, key=k, unicode="", mod=pygame.KMOD_LCTRL),
                   view)
    key(pygame.K_EQUALS)
    assert app.settings()["range_nm"] == 20
    key(pygame.K_MINUS)
    key(pygame.K_MINUS)
    assert app.settings()["range_nm"] == 60
    pygame.key.set_mods(pygame.KMOD_LCTRL)
    app.handle(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=1, flipped=False), view)
    assert app.settings()["range_nm"] == 30
    pygame.key.set_mods(0)
    app.handle(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=1, flipped=False), view)
    assert app.settings()["range_nm"] == 30                  # plain scroll does nothing
    app.panel = "menu"
    key(pygame.K_EQUALS)
    assert app.settings()["range_nm"] == 30                  # not over the menu


def test_style_switch_uses_current_settings_not_frame_snapshot(app):
    """The loop reads settings before handling taps; the layout switch must
    still use the style just stored (it used to lag one tap behind)."""
    import datetime
    import time
    app.screen, app.fade = "flight", 1.0
    stale = app.settings()
    assert stale["style"] == "cockpit"
    app.applying = ("style", "console", 0.0)
    now = time.monotonic()
    app.render(stale, now, datetime.datetime(2026, 12, 25, 9), app.tracks(stale, now))
    from radar.layouts.console import Console
    assert isinstance(app.layout, Console) and app.settings()["style"] == "console"



# ------------------------------------------------------------------ LOCK and cycling
def test_lock_key_stops_zoom_and_cycling(app):
    app.screen, app.fade = "flight", 1.0
    view = _frame(app)
    app.tap((913, 461), view)          # LOCK, stacked above MENU
    assert app.locked
    view = _frame(app)
    assert view.locked
    app.zoom(-1)
    app.tap((712, 566), view)          # RNG ▼ is held too
    assert app.settings()["range_nm"] == 30          # zoom held
    s = app.settings()
    app.check_cycle(0.0, s)
    app.check_cycle(10_000.0, s)
    assert app.screen == "flight"                    # no swapping while locked
    app.tap((913, 461), view)
    assert not app.locked


def test_screens_cycle_and_wait_for_panels(app):
    app.screen, app.fade = "flight", 1.0
    s = app.settings()
    assert app.cycle_interval(s) == 30                # demo: every 30 s
    app.check_cycle(100.0, s)                         # starts the timer
    app.check_cycle(129.0, s)
    assert app.screen == "flight"
    app.check_cycle(130.0, s)
    assert app.screen == "weather"
    app.panel = "conditions"                          # someone's looking: wait
    app.check_cycle(200.0, s)
    assert app.screen == "weather"
    app.panel = None
    app.check_cycle(229.0, s)
    assert app.screen == "weather"
    app.check_cycle(230.0, s)
    assert app.screen == "flight"
    app.store.update({"cycle_min": 0})
    app.check_cycle(10_000.0, app.settings())
    assert app.screen == "flight"
    app.demo = False
    assert app.cycle_interval(dict(s, cycle_min=10)) == 600


def test_console_lock_button(app):
    view = _console(app)
    app.tap((90, 543), view)           # LOCK, bottom left of the big monitor
    assert app.locked
    view = _frame(app)
    app.tap((819, 79), view)           # WEATHER still works by hand
    assert app.screen == "weather" and app.locked
    view = _frame(app)
    app.tap((90, 543), view)
    assert not app.locked


def test_console_side_column_hides_and_shows(app):
    view = _console(app)
    lay = app.layout
    app.tap((688, 79), view)           # FLIGHT again: hide the right column
    assert app.side_hidden and app.screen == "flight"
    view = _frame(app)
    assert lay.trk.width > 900         # the scope takes the whole width
    hx, ax, ay = lay._hits[0]
    app.tap((ax, ay), view)            # a target still opens TRK-2 ...
    assert app.panel == "aircraft" and app.selected_hex == hx
    view = _frame(app)
    assert lay.trk.width < 700         # ... which brings the column back
    app.tap((819, 537), view)          # CLOSE: wide again
    assert app.panel is None and app.side_hidden
    view = _frame(app)
    app.tap((819, 79), view)           # WEATHER: switching screens keeps it hidden
    assert app.screen == "weather" and app.side_hidden
    view = _frame(app)
    assert lay.trk.width > 900
    app.tap((900, 400), view)          # the wide fan is tappable on the far right
    assert app.panel == "conditions"
    view = _frame(app)
    app.tap((819, 541), view)
    view = _frame(app)
    app.tap((819, 79), view)           # WEATHER again: show the column
    assert not app.side_hidden
    _frame(app)
    assert lay.trk.width < 700


def test_cockpit_active_key_does_not_toggle_side(app):
    app.screen, app.fade = "flight", 1.0
    view = _frame(app)
    app.tap((112, 566), view)          # TFC on the flight screen: nothing to hide
    assert not app.side_hidden


# ------------------------------------------------------------------ LCARS
# sidebar block centers: see radar/layouts/lcars.py row_rect()
LC_FLIGHT, LC_WX, LC_RNG_DN, LC_RNG_UP = (85, 240), (85, 306), (46, 372), (124, 372)
LC_LOCK, LC_SETUP, LC_CLOSE = (85, 438), (85, 504), (933, 563)
LC_STYLE, LC_PALETTE = (260, 295), (260, 375)    # setup, left column rows 2 and 3


def _lcars(app, view="rose"):
    app.on_settings_changed(app.store.update({"style": "lcars", "view": view}))
    app.screen, app.fade = "flight", 1.0
    view = _frame(app)
    from radar.layouts.lcars import Lcars
    assert isinstance(app.layout, Lcars)
    return view


def test_lcars_screens_render_in_its_own_colors(app):
    import time
    from radar.themes import LCARS
    app.store.update({"theme": "mono"})      # PALETTE doesn't apply
    view = _lcars(app)
    assert view.theme is LCARS and not app.layout.animated
    s = app.settings()
    now = time.monotonic()
    wall = __import__("datetime").datetime(2026, 12, 25, 9)
    tracks = app.tracks(s, now)
    for screen, panel, page, hidden in [
            ("flight", None, 0, False), ("flight", None, 0, True), ("flight", "aircraft", 0, False),
            ("weather", None, 0, False), ("weather", None, 0, True),
            ("weather", "conditions", 0, False), ("flight", "menu", 0, False),
            ("flight", "menu", "phone", False), ("flight", "menu", "about", False)]:
        app.screen, app.panel, app.side_hidden = screen, panel, hidden
        app.selected_hex = tracks[0].hex if panel == "aircraft" else None
        app.menu_page = page if panel == "menu" and page else None
        app.render(s, now, wall, tracks)
        app.compose(0.5, dict(s, scanlines=True))
    app.panel, app.menu_page, app.side_hidden = None, None, False
    for screen in ("wifi", "power", "shutdown"):    # shared full-screen pages
        app.screen = screen
        assert app.render(s, now, wall, tracks).theme is LCARS
    app.screen = "boot"
    app.boot_start = now - 2
    app.render(s, now, wall, tracks)


def test_lcars_taps(app):
    view = _lcars(app)
    lay = app.layout
    hx, ax, ay = lay._hits[0]
    app.tap((ax, ay), view)            # a plane: TRACK in the side column
    assert app.panel == "aircraft" and app.selected_hex == hx
    view = _frame(app)
    app.tap(LC_CLOSE, view)
    assert app.panel is None
    view = _frame(app)
    rng = app.settings()["range_nm"]
    app.tap(LC_RNG_UP, view)
    assert app.settings()["range_nm"] > rng
    view = _frame(app)
    app.tap(LC_RNG_DN, view)
    assert app.settings()["range_nm"] == rng
    view = _frame(app)
    app.tap(LC_LOCK, view)
    assert app.locked
    view = _frame(app)
    app.tap(LC_RNG_UP, view)           # locked: the range holds
    assert app.settings()["range_nm"] == rng
    app.tap(LC_LOCK, _frame(app))
    assert not app.locked
    view = _frame(app)
    app.tap(LC_FLIGHT, view)           # the lit block: hide the side column
    assert app.side_hidden
    view = _frame(app)
    assert lay.trk.width > 800
    app.tap(LC_WX, view)
    assert app.screen == "weather" and app.side_hidden
    view = _frame(app)
    app.tap((600, 450), view)          # the radar: full conditions, column back
    assert app.panel == "conditions"
    view = _frame(app)
    assert lay.trk.width < 600
    app.tap(LC_CLOSE, view)
    assert app.panel is None
    view = _frame(app)
    app.tap(LC_WX, view)               # show the column again
    assert not app.side_hidden
    view = _frame(app)
    app.tap(LC_SETUP, view)
    assert app.panel == "menu"


def test_lcars_palettes_are_its_own_and_style_cycles(app):
    from radar.themes import LCARS_PALETTES
    view = _lcars(app)
    app.tap(LC_SETUP, view)
    view = _frame(app)
    assert app.menu(app.settings())["items"]["theme"][2] == "STANDARD>"
    theme = app.settings()["theme"]
    app.tap(LC_PALETTE, view)          # PALETTE steps through the LCARS palettes ...
    assert app.settings()["lcars_palette"] == list(LCARS_PALETTES)[1]
    assert app.settings()["theme"] == theme     # ... and leaves the others' alone
    view = _frame(app)
    assert view.theme is LCARS_PALETTES[app.settings()["lcars_palette"]]
    for _ in range(len(LCARS_PALETTES) - 1):    # every one draws, back to the first
        app.menu_action("theme")
        _frame(app)
    assert app.settings()["lcars_palette"] == "standard"
    view = _frame(app)
    app.tap(LC_STYLE, view)            # STYLE: LCARS -> COCKPIT
    app.finish_applying(float("inf"))
    assert app.settings()["style"] == "cockpit"
    _frame(app)
    from radar.layouts.cockpit import Cockpit
    from radar.themes import THEMES
    assert type(app.layout) is Cockpit
    assert app.menu(app.settings())["items"]["theme"][2] == THEMES[theme].name + ">"


def test_lcars_marker_colors(app):
    """( ● ): pale-yellow brackets, the dot in the plane's color; all red
    for an emergency squawk."""
    _lcars(app)
    from radar.layouts.lcars import BRACKET
    from radar.themes import LCARS
    lay = app.layout
    dot = LCARS.traffic["large"]

    def colors(dot_col, bracket_col):
        surf = lay._mark_sprite(dot_col, bracket_col, False)
        n = surf.get_width()
        c = n // 2
        return surf.get_at((c, c))[:3], surf.get_at((3, c))[:3]   # center, left bracket

    center, edge = colors(dot, BRACKET)
    assert center == dot
    assert max(abs(a - b) for a, b in zip(edge, BRACKET)) < 40
    center, edge = colors(LCARS.emergency, LCARS.emergency)
    assert center == LCARS.emergency and edge[0] > 200 and edge[1] < 120


def test_lcars_uses_a_supplied_font(tmp_path):
    import shutil
    from radar import config
    from radar.gfx.text import Fonts
    pygame.font.init()
    assert Fonts(local_dir=tmp_path).lcars_font is None          # Antonio by default
    shutil.copy(config.FONT_DIR / "Antonio-Regular.ttf", tmp_path / "lcars.ttf")
    f = Fonts(local_dir=tmp_path)
    assert f.lcars_font == tmp_path / "lcars.ttf"
    assert f.text("FLIGHT", 24, (255, 255, 255), "cond-bold").width > 0


def _menu_button(app, item):
    """Where the menu draws one item, from the layout's own buttons."""
    for rect, action in app.layout._buttons:
        if action == ("menu", item):
            return rect.center
    raise AssertionError(f"no {item} in the menu")


@pytest.mark.parametrize("style", ["cockpit", "console", "lcars"])
def test_view_toggles_in_every_style(app, style):
    """VIEW: in MENU on Cockpit and LCARS, on the scope on Console."""
    app.on_settings_changed(app.store.update({"style": style, "view": "rose"}))
    app.screen, app.fade = "flight", 1.0
    app.panel = None if style == "console" else "menu"
    view = _frame(app)
    assert app.menu(app.settings())["items"]["view"][2] == "ROSE>"
    app.tap(_menu_button(app, "view"), view)
    assert app.settings()["view"] == "arc"
    view = _frame(app)
    assert app.menu(app.settings())["items"]["view"][2] == "ARC>"
    app.tap(_menu_button(app, "view"), view)
    assert app.settings()["view"] == "rose"


@pytest.mark.parametrize("style", ["console", "lcars"])
@pytest.mark.parametrize("heading", [0, 45, 180, 300])
@pytest.mark.parametrize("hidden", [False, True])
def test_arc_scope_shows_only_the_arc(app, style, heading, hidden):
    """VIEW ARC on Console and LCARS: planes and airports only inside the
    100° the arc faces, none behind the origin."""
    import time
    from radar.layouts.cockpit import ARC_HALF
    app.on_settings_changed(app.store.update({"style": style, "view": "rose",
                                              "arc_heading": heading}))
    app.screen, app.fade, app.panel, app.side_hidden = "flight", 1.0, None, hidden
    s = app.settings()
    now = time.monotonic()
    wall = __import__("datetime").datetime(2026, 12, 25, 9)
    tracks = app.tracks(s, now)
    app.render(s, now, wall, tracks)
    lay = app.layout
    rose = len(lay._hits)
    app.store.update({"view": "arc"})
    s = app.settings()
    for t in (now, now + 1.3, now + 2.7):          # Console: the sweep at different angles
        app.render(s, t, wall, tracks)
    assert len(lay._hits) <= rose
    rng = s["range_nm"]
    inside = [t for t in tracks if t.dist <= rng
              and abs((t.bearing - heading + 180) % 360 - 180) <= ARC_HALF]
    assert {h for h, _, _ in lay._hits} == {t.hex for t in inside}
    ox, oy = lay.fan_o
    for _, x, y in lay._hits:
        assert y <= oy + 0.5 and (x - ox) ** 2 + (y - oy) ** 2 <= (lay.fan_r + 1) ** 2
    for _, x, y, _r in lay._ap_hits:
        assert y <= oy + 0.5
    app.panel = "aircraft"
    if inside:
        app.selected_hex = inside[0].hex
    app.render(s, now, wall, tracks)


def test_fit_lines_wraps_without_shrinking():
    from types import SimpleNamespace
    from radar.layouts.base import fit_lines

    def make(t, sz):
        return SimpleNamespace(text=t, size=sz, width=len(t) * sz)
    assert [ln.text for ln in fit_lines(make, "LT RAIN", 200, 20)] == ["LT RAIN"]
    two = fit_lines(make, "HVY SNOW SHWR", 200, 20)
    assert [ln.text for ln in two] == ["HVY SNOW", "SHWR"]
    assert all(ln.size == 20 for ln in two)       # same size, just more lines
    assert len(fit_lines(make, "WORD", 10, 20)) == 1


@pytest.mark.parametrize("style", ["console", "lcars"])
@pytest.mark.parametrize("panel", [None, "conditions"])
def test_long_weather_stays_on_its_panel(app, style, panel, monkeypatch):
    """The weather beside the temperature never runs off its panel, even
    with a three-character temperature."""
    import dataclasses
    import time
    from radar.gfx import text as T
    app.on_settings_changed(app.store.update({"style": style}))
    app.weather.conditions = dataclasses.replace(app.weather.conditions,
                                                 condition="HVY SNOW SHWR", temp=-12)
    drawn = []
    real = T.Text.blit if hasattr(T, "Text") else None
    if real is None:
        pytest.skip("no Text class to watch")

    def watch(self, dst, x, baseline, anchor="left", flags=T.ADD):
        r = real(self, dst, x, baseline, anchor, flags)
        drawn.append(r)
        return r
    monkeypatch.setattr(T.Text, "blit", watch)
    app.screen, app.panel, app.fade = "weather", panel, 1.0
    s = app.settings()
    now = time.monotonic()
    app.render(s, now, __import__("datetime").datetime(2026, 12, 25, 9), app.tracks(s, now))
    if style == "lcars":        # the side column, out to the screen edge
        mine = [r for r in drawn if r.left >= 716]
        right = 1014
    else:                       # inside CUR-2's monitor (the lamps sit lower down)
        mine = [r for r in drawn if r.left >= 628 and 158 < r.top < 286 + 300 * bool(panel)
                and r.bottom < 560]
        right = 1010 - 8
    assert mine and all(r.right <= right for r in mine)


@pytest.mark.parametrize("style", ["cockpit", "console", "lcars"])
def test_view_key_on_the_radar_in_every_style(app, style):
    """VIEW is a key on the flight screen in every style, no menu needed."""
    app.on_settings_changed(app.store.update({"style": style, "view": "rose"}))
    app.screen, app.fade, app.panel = "flight", 1.0, None
    view = _frame(app)
    if style == "cockpit":
        from radar.layouts.cockpit import view_rect
        at = view_rect().center
    else:
        at = next(r.center for r, a in app.layout._buttons if a == ("menu", "view"))
    app.tap(at, view)
    assert app.settings()["view"] == "arc" and app.panel is None
    view = _frame(app)
    app.tap(at, view)
    assert app.settings()["view"] == "rose"


def test_lcars_ring_numbers_are_rounded():
    from radar.layouts.lcars import ring_label
    assert [ring_label(20 * k / 3) for k in (1, 2)] == ["6.7", "13.3"]
    assert [ring_label(30 * k / 3) for k in (1, 2)] == ["10", "20"]
    assert ring_label(2.5) == "2.5"


@pytest.mark.parametrize("style", ["cockpit", "console", "lcars"])
@pytest.mark.parametrize("hidden", [False, True])
def test_view_key_switches_the_weather_radar_too(app, style, hidden):
    app.on_settings_changed(app.store.update({"style": style, "view": "arc"}))
    app.screen, app.fade, app.panel, app.side_hidden = "weather", 1.0, None, hidden
    view = _frame(app)
    if style == "cockpit":
        from radar.layouts.cockpit import view_rect
        at = view_rect().center
    else:
        at = next(r.center for r, a in app.layout._buttons if a == ("menu", "view"))
    app.tap(at, view)
    assert app.settings()["view"] == "rose" and app.screen == "weather" and app.panel is None
    _frame(app)                       # the weather in rose renders
    app.panel = "conditions"
    _frame(app)
