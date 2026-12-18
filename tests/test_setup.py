"""Welcome setup (name → home → look → the guide) and MENU > START OVER:
the step logic, the settings behind them, and (with pygame) the screens and
taps."""

import os
import sys
import time

import pytest

from radar.settings.store import DEFAULTS, RESET_KEEPS, Store, validate
from radar.setup_ui import GUIDE_PAGES, MAX_NAME, STEPS, SetupUI


# ---------------------------------------------------------------- logic
def test_setup_steps_forward_and_back():
    ui = SetupUI()
    ui.start("dad", "1 Main St")
    assert ui.text == "DAD" and ui.address == "1 MAIN ST" and ui.name == "name"
    assert not ui.back()                 # nothing before the first step
    assert not ui.next() and ui.name == "address"
    assert not ui.next() and ui.name == "look"
    assert not ui.next() and ui.name == "guide" and ui.guide_page == 0
    for page in range(1, GUIDE_PAGES):
        assert not ui.next() and ui.guide_page == page
    assert ui.next()                     # START RADAR on the last guide page
    assert ui.back() and ui.guide_page == GUIDE_PAGES - 2
    ui.guide_page = 0
    assert ui.back() and ui.name == "look"
    assert STEPS == ("name", "address", "look", "guide")


def test_setup_name_typing():
    ui = SetupUI()
    ui.start("")
    for k in ("SPACE", "B", "O", "B", "SPACE", "SPACE", "'", "S"):
        ui.press(k)
    assert ui.text == "BOB 'S"           # no leading or double spaces
    ui.press("BKSP")
    ui.press("BKSP")
    assert ui.text == "BOB "
    assert ui.final_name() == "BOB"
    ui.type("x")                         # a real keyboard: upper case
    assert ui.text == "BOB X"
    ui.type("\n")                        # not printable: ignored
    assert ui.text == "BOB X"
    for _ in range(30):
        ui.press("A")
    assert len(ui.text) == MAX_NAME


def test_setup_address_lookup_state():
    ui = SetupUI()
    ui.start("", "")
    ui.next()
    assert ui.name == "address" and not ui.address_changed()   # empty: nothing to find
    for k in "12 ELM":
        ui.press("SPACE" if k == " " else k)
    assert ui.address == "12 ELM" and ui.address_changed()
    q = ui.start_find()
    assert q == "12 ELM" and ui.find == "finding"
    assert ui.found_it(q, "Springfield", 39.8, -89.6)
    assert ui.find == "found" and not ui.address_changed()
    ui.press("BKSP")                     # typed since: the old answer no longer fits
    assert ui.find == "" and ui.found == () and ui.address_changed()
    q = ui.start_find()
    ui.press("X")                        # typed while it was looking
    assert not ui.found_it(q, "Springfield", 39.8, -89.6)
    ui.start_find()
    ui.not_found()
    assert ui.find == "missing"
    # what's saved already needs no lookup
    ui.start("", "1600 Pennsylvania Ave")
    ui.next()
    assert not ui.address_changed()


def test_setup_pending_setting(tmp_path):
    assert DEFAULTS["setup_pending"] is False
    assert validate({"setup_pending": "true"}, DEFAULTS) == {"setup_pending": True}
    st = Store(str(tmp_path / "settings.json"))
    st.update({"setup_pending": True})
    assert Store(str(tmp_path / "settings.json")).get("setup_pending") is True


def test_reset_keeps_keys_and_pairing(tmp_path):
    path = str(tmp_path / "settings.json")
    st = Store(path)
    key = st.web_key
    st.update({"name": "DAD", "style": "lcars", "range_nm": 60, "adsb_key": "abc123",
               "opensky_id": "me", "opensky_secret": "s3cret", "sleep_time": "22:00"})
    changed = st.reset()
    assert {"name", "style", "range_nm", "sleep_time"} <= set(changed)
    for k in ("name", "style", "range_nm", "sleep_time"):
        assert st.get(k) == DEFAULTS[k]
    assert st.web_key == key                      # the phone stays paired
    assert (st.get("adsb_key"), st.get("opensky_id"), st.get("opensky_secret")) == \
        ("abc123", "me", "s3cret")
    assert "web_key" in RESET_KEEPS
    again = Store(path)                           # and it's saved that way
    assert again.get("name") == "" and again.web_key == key and again.get("adsb_key") == "abc123"
    assert st.reset() == []                       # nothing left to change


# ---------------------------------------------------------------- screens
@pytest.fixture()
def app(tmp_path, monkeypatch):
    pytest.importorskip("pygame")
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
    monkeypatch.setenv("OVERHEAD_DATA_DIR", str(tmp_path))
    for m in [m for m in sys.modules if m.startswith("radar")]:
        del sys.modules[m]  # re-read config with the temp data dir
    import argparse
    import json
    (tmp_path / "settings.json").write_text(json.dumps({"setup_pending": True}))
    from radar.main import App
    args = argparse.Namespace(demo=True, screenshot="x.png", windowed=False, state="flight",
                              verbose=False)
    a = App(args)
    a.init_display()
    a.shift = (0, 0)
    yield a
    import pygame
    pygame.quit()


def _frame(app):
    import datetime
    s = app.settings()
    now = time.monotonic()
    return app.render(s, now, datetime.datetime(2026, 12, 25, 9), app.tracks(s, now))


def _key(view, name):
    """Where to tap a soft key on this screen."""
    from radar.layouts.cockpit import Cockpit, key_rects
    keys, _ = Cockpit.softkeys(view)
    for k, r in zip(keys, key_rects(keys)):
        if k[0] == name:
            return r.center
    raise AssertionError(f"no {name} key in {keys}")


def _press(app, name):
    view = _frame(app)
    app.tap(_key(view, name), view)


def _wait_lookup(app):
    for _ in range(200):
        if app._found:
            break
        time.sleep(0.01)
    app.check_setup()


def test_first_start_opens_setup(app):
    import datetime
    assert app.after_boot == "setup"
    s = app.settings()
    now = time.monotonic()
    app.boot_start = now - 10
    b = app.boot_view(s, now, datetime.datetime(2026, 12, 25, 9))
    assert b.greeting == "WELCOME ABOARD"
    app.fade_dir = -1
    app.fade = 0.0
    app.step_fade(0.1)
    assert app.screen == "setup" and app.setup_ui.name == "name"


def test_no_wifi_asks_for_wifi_before_setup(app):
    import datetime
    app.wifi.backend.connected = ""
    app.wifi._poll()
    s = app.settings()
    now = time.monotonic()
    app.boot_start = now - 6
    b = app.boot_view(s, now, datetime.datetime(2026, 12, 25, 9))
    assert not app.boot_ready(b, s)              # waits a bit for the Wi-Fi first
    app.fade_dir, app.fade = -1, 0.0
    app.step_fade(0.1)
    assert app.screen == "wifi" and app.wifi_ui.reason == "setup"
    from radar.layouts.wifi_page import wifi_softkeys
    assert ("RADAR", "SKIP") in wifi_softkeys(app.wifi_ui)
    _frame(app)
    app.wifi.backend.connected = "HOME-NET"      # it joins: on to the welcome
    app.wifi._poll()
    app.check_wifi(now)
    app.check_wifi(now + 3)
    assert app.screen == "setup"


def test_no_wifi_skip_goes_to_setup(app):
    app.wifi.backend.connected = ""
    app.wifi._poll()
    app.fade_dir, app.fade = -1, 0.0
    app.step_fade(0.1)
    assert app.screen == "wifi"
    app.wifi_key("RADAR")
    assert app.screen == "setup"


def test_normal_start_waits_for_wifi_then_asks(app):
    import datetime
    app.store.update({"setup_pending": False})
    app.after_boot = "flight"
    app.start_boot(wait_for_data=True)
    app.wifi.backend.connected = ""
    app.wifi._poll()
    s = app.settings()
    now = time.monotonic()
    wall = datetime.datetime(2026, 12, 25, 9)
    app.boot_start = now - 10
    b = app.boot_view(s, now, wall)
    assert any(line[0].startswith("WI-FI") for line in b.lines)
    assert not app.boot_ready(b, s)              # still giving the Wi-Fi time
    app.boot_start = now - 15
    b = app.boot_view(s, now, wall)
    assert app.boot_ready(b, s)                  # gave up: on to the Wi-Fi page
    app.fade_dir, app.fade = -1, 0.0
    app.step_fade(0.1)
    assert app.screen == "wifi" and app.wifi_ui.reason == "boot"
    _frame(app)
    app.wifi.backend.connected = "HOME-NET"      # connected: the boot screen again, to load
    app.wifi._poll()
    app.check_wifi(now)
    app.check_wifi(now + 3)
    assert app.screen == "boot" and app.boot_wait_for_data and app.after_boot == "flight"


def test_normal_start_with_wifi_skips_the_wifi_page(app):
    app.after_boot = "flight"
    app.start_boot(wait_for_data=True)
    app.fade_dir, app.fade = -1, 0.0
    app.step_fade(0.1)
    assert app.screen == "flight"


@pytest.mark.parametrize("style", ["cockpit", "console", "lcars"])
def test_setup_walkthrough(app, style, monkeypatch):
    from radar.data import geocode
    monkeypatch.setattr(geocode, "geocode",
                        lambda q: geocode.Place(38.898, -77.037, "Washington, DC", "US", "DC"))
    app.store.update({"style": style})
    app._want_layout = True
    app.screen, app.fade = "setup", 1.0
    app.setup_ui.start("", "")
    # 1/4 name
    _frame(app)
    for k in ("D", "A", "D"):
        app.setup_ui.press(k)
    _press(app, "SETUP_NEXT")
    assert app.setup_ui.name == "address"
    # 2/4 home: NEXT on a new address looks it up first, then goes on
    for k in "1600 PENN":
        app.setup_ui.press("SPACE" if k == " " else k)
    _press(app, "SETUP_NEXT")
    assert app.setup_ui.find == "finding" and app.setup_ui.name == "address"
    _wait_lookup(app)
    s = app.settings()
    assert (s["lat"], s["lon"], s["address"]) == (38.898, -77.037, "1600 PENN")
    assert (s["holiday_country"], s["holiday_state"]) == ("US", "DC")
    assert app.setup_ui.name == "look"
    # 3/4 look: CONSOLE, then its second palette
    view = _frame(app)
    assert view.setup["preview"] is not None
    app.tap((270, 201), view)
    assert app.settings()["style"] == "console"
    view = _frame(app)
    app.tap((270, 372), view)
    assert app.settings()["theme"] == "mono"
    _press(app, "SETUP_NEXT")
    # 4/4 the guide, every page
    for page in range(GUIDE_PAGES - 1):
        assert app.setup_ui.name == "guide" and app.setup_ui.guide_page == page
        _press(app, "SETUP_NEXT")
    _press(app, "SETUP_DONE")                  # START RADAR
    s = app.settings()
    assert s["name"] == "DAD" and s["setup_pending"] is False
    assert app.screen == "boot" and app.after_boot == "flight"   # greets him, then the radar


def test_address_not_found_stays(app, monkeypatch):
    from radar.data import geocode

    def nope(q):
        raise LookupError(q)
    monkeypatch.setattr(geocode, "geocode", nope)
    app.screen, app.fade = "setup", 1.0
    app.setup_ui.start("", "")
    app.setup_ui.next()
    app.setup_ui.press("Q")
    _press(app, "SETUP_FIND")
    _wait_lookup(app)
    assert app.setup_ui.find == "missing" and app.setup_ui.name == "address"
    assert app.settings()["lat"] is None
    _frame(app)                                # the NOT FOUND line draws
    _press(app, "SETUP_SKIP")                  # SKIP: home stays unset, on to the look
    assert app.setup_ui.name == "look"


def test_skip_guide_finishes(app):
    app.screen, app.fade = "setup", 1.0
    app.setup_ui.start("", "")
    app.setup_ui.step = STEPS.index("guide")
    _press(app, "SETUP_SKIP")
    assert app.settings()["setup_pending"] is False and app.after_boot == "flight"


def test_start_over_setup_mode(app):
    app.after_boot = "flight"
    app.store.update({"setup_pending": False, "name": "SAM"})
    app.screen, app.fade, app.panel = "flight", 1.0, "menu"
    view = _frame(app)
    assert view.menu["items"]["startover"][1] == "START OVER"
    app.menu_action("startover")
    assert app.screen == "startover" and app.startover_page == "choose"
    view = _frame(app)
    app.tap((512, 194), view)                  # SETUP MODE
    assert app.startover_page == "on" and app.settings()["setup_pending"] is True
    assert app.settings()["name"] == "SAM"     # settings kept
    _press(app, "SO_OFF")
    assert app.startover_page == "choose" and app.settings()["setup_pending"] is False
    view = _frame(app)
    app.tap((512, 194), view)
    _press(app, "SO_RESTART")
    assert app.screen == "boot" and app.after_boot == "setup"
    assert app.setup_ui.name == "name" and app.setup_ui.text == "SAM"


def test_start_over_reset(app):
    app.after_boot = "flight"
    app.store.update({"setup_pending": False, "name": "SAM", "style": "lcars",
                      "adsb_key": "abc123"})
    app._want_layout = True
    app.screen, app.fade = "flight", 1.0
    key = app.store.web_key
    app.open_startover()
    view = _frame(app)
    app.tap((512, 390), view)                  # RESET ALL SETTINGS: asks first
    assert app.startover_page == "reset" and app.settings()["name"] == "SAM"
    _press(app, "SO_CANCEL")
    assert app.startover_page == "choose"
    view = _frame(app)
    app.tap((512, 390), view)
    _press(app, "SO_RESET")
    s = app.settings()
    assert s["name"] == "" and s["style"] == "cockpit" and s["setup_pending"] is True
    assert app.store.web_key == key and s["adsb_key"] == "abc123"
    assert app.screen == "boot" and app.after_boot == "setup"
    _frame(app)                                # the new (Cockpit) layout draws


@pytest.mark.parametrize("style", ["cockpit", "console", "lcars"])
@pytest.mark.parametrize("state", ["setup", "setup_address", "setup_look", "guide1", "guide2",
                                   "guide3", "guide4", "startover", "setup_mode", "reset"])
def test_setup_screenshot_states(app, style, state, tmp_path):
    app.store.update({"style": style})
    app._want_layout = True
    app.screenshot(state, str(tmp_path / f"{state}.png"))
    assert (tmp_path / f"{state}.png").exists()


def test_clock_range():
    pytest.importorskip("pygame")
    from radar.layouts.setup_page import clock_range
    assert clock_range("23:00", "06:00", "12") == "11 PM - 6 AM"
    assert clock_range("23:00", "06:30", "12") == "11 PM - 6:30 AM"
    assert clock_range("23:00", "06:00", "24") == "23:00 - 06:00"
