"""Aircraft type icons: which plane gets which, and that the files are there."""

from types import SimpleNamespace

import pytest

from radar import config
from radar.data.aircraft import kind
from radar.icons import ICON_LABEL, ICONS, icon_for, icon_label


def ac(category="", type_="", military=False, callsign=""):
    return SimpleNamespace(category=category, type=type_, military=military, callsign=callsign)


@pytest.mark.parametrize("cat,icon", [
    ("A1", "small_prop"), ("A2", "small_jet"), ("A3", "airliner"), ("A4", "airliner"),
    ("A5", "heavy"), ("A6", "fast_jet"), ("A7", "helicopter"), ("B1", "glider"),
    ("B2", "balloon"), ("B4", "ultralight"), ("B6", "drone"), ("C1", "ground_vehicle"),
])
def test_icon_by_category(cat, icon):
    a = ac(cat, "X")
    assert icon_for(a, kind(a)) == icon


def test_icon_without_a_category():
    assert icon_for(ac(), "unknown") == "ufo_unknown"
    assert icon_for(ac(), "large") == "airliner"          # OpenSky: guessed from the callsign
    assert icon_for(ac(military=True), "military") == "fast_jet"
    assert icon_for(ac("A7", military=True), "military") == "helicopter"   # still a helicopter


def test_icon_label():
    assert icon_label(ac("A3", "A321"), "large") == "AIRLINER · A321"
    assert icon_label(ac("A7"), "rotor") == "HELICOPTER"
    assert icon_label(ac("A5", "C17", military=True), "military") == "MILITARY · C17"


def test_icon_files_are_there():
    for name in ICONS:
        assert (config.ICON_DIR / f"{name}.png").is_file(), name
    assert (config.ICON_DIR / "LICENSES.txt").is_file()
    assert len(ICON_LABEL) == 12


def test_icon_tinting():
    pygame = pytest.importorskip("pygame")
    from radar.icons import IconCache
    c = IconCache()
    img = c.get("airliner", 96, (255, 0, 0))
    assert img.get_size() == (96, 96)
    px = [img.get_at((x, y)) for x in range(96) for y in range(96)]
    solid = [p for p in px if p.a > 200]
    assert solid and all(p.g == 0 and p.b == 0 for p in solid)   # white became red
    assert c.get("no_such_icon", 96, (255, 0, 0)) is None
    assert pygame
