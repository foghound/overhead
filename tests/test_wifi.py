"""Wi-Fi: nmcli parsing, the on-screen keyboard, the manager against the fake
backend, and the app's lost-Wi-Fi behaviour."""

import os
import sys

import pytest

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

from radar.net import wifi as wifimod  # noqa: E402
from radar.net.wifi import FakeBackend, WifiManager, friendly_error, split_terse  # noqa: E402
from radar.wifi_ui import MASK_CHAR, MAX_PASSWORD, WifiUI  # noqa: E402


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(wifimod.time, "sleep", lambda s: None)


# ------------------------------------------------------------------ parsing
def test_split_terse_unescapes_colons():
    assert split_terse("*:MY\\:NET:70:WPA2") == ["*", "MY:NET", "70", "WPA2"]
    assert split_terse(" :BACK\\\\SLASH:5:") == [" ", "BACK\\SLASH", "5", ""]


@pytest.mark.parametrize("stderr,expected", [
    ("Error: Connection activation failed: Secrets were required, but not provided",
     "WRONG PASSWORD"),
    ("Error: No network with SSID 'X' found.", "NETWORK NOT FOUND"),
    ("Error: Timeout expired (45 seconds)", "NO ANSWER FROM NETWORK"),
    ("Error: Not authorized to control networking.", "NOT ALLOWED (SEE INSTALL.SH)"),
    ("", "COULD NOT CONNECT"),
])
def test_friendly_error(stderr, expected):
    assert friendly_error(stderr) == expected


# ---------------------------------------------------------------- keyboard
def test_keyboard_typing_and_mask():
    ui = WifiUI()
    ui.start_join("NEIGHBOR 5G")
    for k in ["SHIFT", "a", "SHIFT", "b", "#+=", "!", "ABC", "SPACE", "1"]:
        ui.press(k)
    assert ui.text == "Ab! 1"
    assert ui.display_text() == MASK_CHAR * 5
    ui.show = True
    assert ui.display_text() == "Ab! 1"
    ui.press("BKSP")
    assert ui.text == "Ab! "


def test_keyboard_limits_and_clearing():
    ui = WifiUI()
    ui.start_join("X")
    for _ in range(MAX_PASSWORD + 5):
        ui.press("z")
    assert len(ui.text) == MAX_PASSWORD
    assert ui.take_password() == "z" * MAX_PASSWORD
    assert ui.text == ""
    ui.show, ui.shift = True, True
    ui.back_to_list()
    assert (ui.mode, ui.show, ui.shift) == ("list", False, False)


def test_other_network_name_is_not_masked():
    ui = WifiUI()
    ui.start_other()
    for k in "attic":
        ui.press(k)
    assert ui.display_text() == "attic"
    ui.next_field()
    assert (ui.ssid, ui.field, ui.hidden, ui.text) == ("attic", "password", True, "")


# ------------------------------------------------------------------ manager
def test_scan_sorts_connected_then_saved_then_signal():
    m = WifiManager(FakeBackend())
    m.backend.saved_nets["XFINITY"] = "XFINITY"
    m._poll()
    m._scan()
    names = [n.ssid for n in m.state.networks]
    assert names[:3] == ["HOME-NET", "XFINITY", "NEIGHBOR 5G"]
    assert m.state.connected and m.state.ssid == "HOME-NET"


def test_wrong_password_is_not_saved_right_one_is():
    m = WifiManager(FakeBackend())
    m._connect("NEIGHBOR 5G", "nope", False)
    assert m.state.message == "WRONG PASSWORD" and m.state.error
    assert "NEIGHBOR 5G" not in m.state.saved
    m._connect("NEIGHBOR 5G", "radar1234", False)
    assert m.state.ssid == "NEIGHBOR 5G" and not m.state.error
    assert "NEIGHBOR 5G" in m.state.saved


def test_hidden_network_and_forget():
    m = WifiManager(FakeBackend())
    m._connect("ATTIC", "radar1234", True)
    assert m.state.ssid == "ATTIC"
    m._forget("ATTIC")
    assert "ATTIC" not in m.state.saved and not m.state.connected
    assert m.state.disconnected_since is not None


def test_not_connected_is_only_known_after_the_first_check():
    m = WifiManager(FakeBackend())
    assert m.state.supported and not m.state.checked and not m.state.connected
    m._poll()
    assert m.state.checked and m.state.connected
    m.backend.drop()
    m._poll()
    assert m.state.checked and not m.state.connected


def test_thread_runs_jobs():
    m = WifiManager(FakeBackend())
    m.start()
    m.connect("ORBI-GUEST")
    m.stop()
    m.join(timeout=5)
    assert not m.is_alive()
    assert m.state.ssid == "ORBI-GUEST"


# ---------------------------------------------------------------------- app
pygame = pytest.importorskip("pygame")


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("OVERHEAD_DATA_DIR", str(tmp_path))
    for m in [m for m in sys.modules if m.startswith("radar")]:
        del sys.modules[m]
    from radar.main import App
    import radar.net.wifi as w
    monkeypatch.setattr(w.time, "sleep", lambda s: None)
    import argparse
    args = argparse.Namespace(demo=True, screenshot="x.png", windowed=False, state="flight",
                              verbose=False)
    a = App(args)
    a.init_display()
    a.shift = (0, 0)
    a.screen, a.fade = "flight", 1.0
    a.wifi._poll()
    a.wifi._scan()
    yield a
    pygame.quit()


def _render(app):
    import datetime
    import time
    s = app.settings()
    now = time.monotonic()
    return app.render(s, now, datetime.datetime(2026, 12, 25, 9), app.tracks(s, now))


def test_lost_wifi_opens_setup_and_returns(app):
    app.wifi.backend.drop()
    app.wifi._poll()
    t0 = app.wifi.state.disconnected_since
    app.check_wifi(t0 + 1)
    assert app.screen == "flight"                 # brief blip: stay on the radar
    app.check_wifi(t0 + app.wifi_lost_s + 1)
    assert app.screen == "wifi" and app.wifi_ui.reason == "lost"
    app.wifi._connect("HOME-NET", "", False)      # comes back on its own
    app.check_wifi(t0 + 100)
    assert app.screen == "wifi"                   # shows CONNECTED for a moment
    app.check_wifi(t0 + 103)
    assert app.screen == "flight"


def test_dismissed_setup_stays_closed_for_that_outage(app):
    app.wifi.backend.drop()
    app.wifi._poll()
    t0 = app.wifi.state.disconnected_since
    app.check_wifi(t0 + 60)
    app.wifi_key("RADAR")
    app.check_wifi(t0 + 120)
    assert app.screen == "flight"


@pytest.mark.parametrize("theme", ["neon", "mono", "desert", "enterprise", "icing"])
def test_wifi_screens_render(app, theme):
    app.store.update({"theme": theme})
    app.open_wifi("lost")
    app.wifi._scan()
    _render(app)
    app.wifi_join("NEIGHBOR 5G")
    assert app.wifi_ui.mode == "entry"
    app.wifi_ui.text = "sunshine42"
    _render(app)
    app.wifi_key("SHOW")
    _render(app)
    app.wifi_key("CANCEL")
    app.wifi_key("OTHER")
    _render(app)


def test_physical_keys_on_password_page(app):
    app.open_wifi("manual")
    app.wifi_join("NEIGHBOR 5G")

    def key(k, u=""):
        app.handle(pygame.event.Event(pygame.KEYDOWN, key=k, unicode=u, mod=0), None)

    key(pygame.K_a, "a")
    key(pygame.K_q, "q")          # types, doesn't quit
    key(pygame.K_BACKSPACE)
    assert app.wifi_ui.text == "a" and app.running
    key(pygame.K_ESCAPE, "\x1b")  # cancels, doesn't quit
    assert app.wifi_ui.mode == "list" and app.running
    key(pygame.K_ESCAPE, "\x1b")  # not windowed: still running
    assert app.running


def test_wifi_taps(app):
    app.open_wifi("manual")
    app.wifi._scan()
    view = _render(app)
    # second row is NEIGHBOR 5G (secure, not saved) -> password page
    app.tap((300, 152 + 62 + 31), view)
    assert app.wifi_ui.mode == "entry" and app.wifi_ui.ssid == "NEIGHBOR 5G"
    view = _render(app)
    app.tap((62, 191), view)          # top-left key: "1"
    assert app.wifi_ui.text == "1"
    app.tap((311, 566), view)         # SHOW soft key
    assert app.wifi_ui.show
