"""Greetings about the weather, on the weather screen."""

import datetime as dt

import pytest

from radar import model
from radar.data.aircraft import Aircraft
from radar.data.weather import WMO, Conditions, WxRadar
from radar.flyover import COOLDOWN_S, REPEAT_S, SHOW_S
from radar.skywords import CLEAR, CLOUDY, SkyWords, coverage, messages

SIZE = 101


def radar(wet=lambda east, north: False, range_nm=50.0):
    mid, nm = (SIZE - 1) / 2, 2 * range_nm / SIZE
    return WxRadar(bytes(int(wet((c - mid) * nm, (mid - r) * nm))
                         for r in range(SIZE) for c in range(SIZE)), SIZE, range_nm)


def plane(callsign="UAL622", dist=8.0, **kw):
    ac = Aircraft(hex=callsign, callsign=callsign, dist=dist, alt=30000, **kw)
    return model.Track(ac, dist, 0.0, "large", "large", "other", False, False)


def ids(condition="", rad=None, tracks=(), pop=0, **kw):
    c = Conditions(condition=condition, forecast=(("12", 60, None), ("16", 60, pop)),
                   **{"temp": 60, "is_day": True, **kw})
    return {m[0] for m in messages(c, rad, tracks)}


def test_condition_names_match_the_weather_table():
    assert CLEAR | CLOUDY <= set(WMO.values())


@pytest.mark.parametrize("condition,expected", [
    ("CLEAR", {"flying", "look", "grass"}),
    ("PTLY CLDY", {"somewhere"}),
    ("OVERCAST", {"somewhere", "overcast"}),
    ("FOG", set()),
    ("LT RAIN", {"waterproof", "windows", "umbrella"}),
    ("TSTORM", {"detour", "bumpy", "waterproof", "windows", "umbrella"}),
    ("TSTM HAIL", {"detour", "bumpy", "waterproof", "windows", "umbrella"}),
    ("SNOW", {"deicers", "colder", "cocoa", "brr", "waterproof", "windows"}),
])
def test_which_lines_fit(condition, expected):
    assert ids(condition, radar(), [plane()]) == expected


def test_clear_at_night_is_not_sunny():
    assert ids("CLEAR", is_day=False) == ids("CLEAR", is_day=None) == set()


def test_rain_on_the_radar_or_in_the_forecast():
    assert ids(rad=radar(lambda e, n: e > 30)) == {"umbrella"}
    assert ids(rad=radar(lambda e, n: abs(e) < 5 and abs(n) < 5)) == \
        {"umbrella", "waterproof", "windows"}
    assert ids(rad=radar(lambda e, n: abs(e) > 45 and abs(n) > 45)) == set()   # off the scope
    assert ids(pop=60) == {"umbrella"}
    assert ids(pop=20) == set()
    assert coverage(radar(lambda e, n: e > 0), 50) == pytest.approx(0.5, abs=0.02)


def test_hot():
    assert "hot" in ids(temp=85) and "hot" not in ids(temp=84)
    assert "hot" in ids(temp=30, units="metric") and "hot" not in ids(temp=29, units="metric")


def test_words():
    def words(tracks=(), name="", **kw):
        return {k: (f, s) for k, f, s in messages(Conditions(**kw), None, tracks, name)}
    clear = {"condition": "CLEAR", "is_day": True}
    assert words(name="DAD", **clear)["flying"] == ("GREAT DAY FOR FLYING, DAD",
                                                    "GREAT DAY FOR FLYING")
    assert words(**clear)["flying"][0] == "GREAT DAY FOR FLYING"
    assert words(condition="SNOW", temp=27.6)["colder"][0] == "IT'S 28° OUT. COLDER AT 35,000 FT."
    assert "11,000 M" in words(condition="SNOW", temp=-3, units="metric")["colder"][0]
    assert "colder" not in words(condition="SNOW")
    sky = [plane("DAL1", 20.0), plane("UAL2", 9.0), plane("N1", 1.0, on_ground=True)]
    assert words(sky, condition="OVERCAST")["somewhere"][0] == "UAL2 IS UP THERE SOMEWHERE."
    assert "somewhere" not in words(condition="OVERCAST")     # nobody is
    assert messages(None, None, sky) == []


def test_cooldown_and_repeat():
    g, c = SkyWords(), Conditions(condition="PTLY CLDY")
    first = g.update(0, c, None, [plane()])
    assert first[0] == "UAL622 IS UP THERE SOMEWHERE."
    assert g.update(SHOW_S - 1, c, None, [plane("DAL1")]) == first      # holds still
    assert g.update(SHOW_S, c, None, [plane()]) is None
    assert g.update(SHOW_S + COOLDOWN_S, c, None, [plane("DAL1")]) is None   # the same line
    assert g.update(REPEAT_S, c, None, [plane()])
    assert SkyWords().update(0, c, None, [plane(squawk="7700")]) is None


def test_each_screen_has_its_own(tmp_path, monkeypatch):
    monkeypatch.setenv("OVERHEAD_DATA_DIR", str(tmp_path))
    import argparse
    from radar.main import App
    app = App(argparse.Namespace(demo=True, screenshot=None, windowed=True))
    s, when, sky = app.settings(), dt.datetime(2027, 4, 7, 12), [plane(dist=2.0)]
    usual = app.header(s, when)
    wet = {"I'M NOT WATERPROOF!", "HOPE YOUR WINDOWS AREN'T OPEN!", "DON'T FORGET AN UMBRELLA!"}
    app.screen = "weather"
    assert app.header_now(s, 0, when, sky)[0] in wet
    assert app.header_now(s, SHOW_S, when, sky)[0] == usual      # back to the hour's greeting
    app.screen = "flight"
    assert app.header_now(s, SHOW_S, when, sky)[0] not in wet | {usual}
    app.screen = "weather"
    assert app.header_now(s, SHOW_S + 1, when, sky)[0] == usual  # no plane lines here
    app.weather.cond_error = "offline"
    app.weather.radar = None
    assert app.header_now(s, 1000, when, sky)[0] == usual        # no data: nothing to say
