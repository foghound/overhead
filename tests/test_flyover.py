"""Greetings about planes overhead: which ones fit, and the cooldown."""

import datetime as dt
import random

import pytest

from radar import greeting, model
from radar.data.aircraft import Aircraft
from radar.data.airports import Airport as Field
from radar.data.routes import Airport, Route
from radar.flyover import COOLDOWN_S, REPEAT_S, ROUTE_WAIT_S, SHOW_S, Flyover, messages, takeoffs

ROUTE = Route(Airport("KDEN", "DEN", "", "Denver"), Airport("KBOS", "BOS", "", "Boston"),
              "United Airlines")


class Routes:
    def __init__(self, status="ok", route=ROUTE):
        self.answer, self.asked = (status, route), []

    def get(self, callsign, urgent=True):
        self.asked.append(callsign)
        return self.answer


def plane(hex="a1", callsign="UAL622", dist=2.0, alt=8100, **kw):
    kw = {"track": 180.0, "bearing": 0.0, "category": "A3", **kw}
    ac = Aircraft(hex=hex, callsign=callsign, dist=dist, alt=alt, **kw)
    return model.Track(ac, ac.dist, ac.bearing, "large", "large", "other", False, False)


def texts(track, route=ROUTE, hour=12, units="imperial"):
    return {key: (full, short) for key, full, short in messages(track, route, hour, units)}


def test_messages():
    t = texts(plane())
    assert t["look"] == ("LOOK UP! UNITED AIRLINES AT 8100 FT.", "LOOK UP! UAL622 AT 8100 FT.")
    assert t["hello"][0] == "UAL622 SAYS HELLO!"
    assert t["wave"][0] == "WAVE, THEY MIGHT SEE YOU."
    assert t["inbound"][0] == "INBOUND: DEN → BOS"
    assert t["dest"] == ("THAT ONE'S GOING TO BOSTON. JEALOUS?", "GOING TO BOS. JEALOUS?")
    assert "2469 M" in texts(plane(), units="metric")["look"][0]


def test_messages_leave_out_what_they_dont_know():
    assert set(texts(plane(), route=None)) == {"hello", "wave"}
    assert "inbound" not in texts(plane(track=0.0))      # flying away
    assert "wave" not in texts(plane(alt=35000))         # too high to see anyone
    assert texts(plane(callsign="", alt=None), route=None) == {}


@pytest.mark.parametrize("hour,key", [(2, "late"), (3, "early"), (7, "early"), (8, None),
                                      (19, None), (20, "late"), (0, "late")])
def test_early_and_late(hour, key):
    assert set(texts(plane(), hour=hour)) & {"early", "late"} == ({key} if key else set())


def test_cooldown_in_a_busy_sky():
    f, r = Flyover(rng=random.Random(1)), Routes()
    sky = [plane(hex=f"a{i}", callsign=f"UAL{i + 1}") for i in range(20)]
    first = f.update(100, 12, sky, r, "imperial")
    assert first and f.update(100 + SHOW_S - 1, 12, sky, r, "imperial") == first   # holds still
    assert f.update(100 + SHOW_S, 12, sky, r, "imperial") is None
    assert f.update(100 + SHOW_S + COOLDOWN_S - 1, 12, sky, r, "imperial") is None
    assert f.update(100 + SHOW_S + COOLDOWN_S, 12, sky, r, "imperial")


def test_same_plane_waits_longer():
    f, r = Flyover(), Routes()
    assert f.update(0, 12, [plane()], r, "imperial")
    assert f.update(SHOW_S + COOLDOWN_S, 12, [plane()], r, "imperial") is None
    assert f.update(REPEAT_S, 12, [plane()], r, "imperial")


def test_only_planes_overhead():
    for t in (plane(dist=6.0), plane(on_ground=True)):
        assert Flyover().update(0, 12, [t], Routes(), "imperial") is None


def test_emergency_stops_it():
    f, r = Flyover(), Routes()
    assert f.update(0, 12, [plane()], r, "imperial")
    far = plane(hex="b", dist=20.0, squawk="7700")
    assert f.update(1, 12, [plane(), far], r, "imperial") is None


def test_waits_a_moment_for_the_route():
    f, r = Flyover(), Routes("pending", None)
    assert f.update(0, 12, [plane()], r, "imperial") is None
    assert f.update(ROUTE_WAIT_S, 12, [plane()], r, "imperial")
    r = Routes()
    assert Flyover().update(0, 12, [plane(callsign="N512TX")], r, "imperial")
    assert r.asked == []        # private planes have no route to look up


# an airport 10 NM north of home, 750 ft up
DPA = Field("DPA", "medium", 0, 0, name="DuPage Airport", elev=750)
SCOPE = [("DPA", "medium", 10.0, 0.0)]


def departure(**kw):
    return plane(**{"dist": 12.0, "alt": 2000, "track": 0.0, "vrate": 1500, **kw})


def test_takeoffs():
    def found(t, scope=SCOPE):
        return [a.code for a, _ in takeoffs([t], scope, lambda code: DPA)]
    assert found(departure()) == ["DPA"]
    assert found(departure(dist=10.2, track=180.0)) == ["DPA"]     # still over the runway
    assert found(departure(track=180.0)) == []                     # flying toward it
    assert found(departure(vrate=-700)) == []                      # landing
    assert found(departure(vrate=None)) == []
    assert found(departure(alt=3800)) == []                        # too high above the field
    assert found(departure(dist=15.0)) == []                       # too far from it
    assert found(departure(), []) == []                            # no airport on the radar


@pytest.mark.parametrize("hour,usual", [(9, "GOOD MORNING"), (14, "GOOD AFTERNOON"),
                                        (20, "GOOD EVENING"), (1, None)])
def test_airport_says_hello(hour, usual):
    seen = {Flyover(rng=random.Random(i)).update(0, hour, [departure()], Routes(), "imperial",
                                                 SCOPE, lambda code: DPA) for i in range(40)}
    assert seen == {(f"DUPAGE TRAFFIC SAYS {h}!", f"DPA TRAFFIC SAYS {h}!")
                    for h in ("HELLO", "HI", usual) if h}


def test_airport_shares_the_cooldown_and_takes_turns():
    f, step = Flyover(), SHOW_S + COOLDOWN_S

    def at(i):
        sky = [departure(hex=f"d{i}"), plane(hex=f"o{i}", alt=20000)]
        return f.update(i * step, 12, sky, Routes(), "imperial", SCOPE, lambda code: DPA)
    assert "TRAFFIC SAYS" in at(0)[0]
    assert f.update(step - 1, 12, [departure(hex="x")], Routes(), "imperial", SCOPE,
                    lambda code: DPA) is None
    assert "TRAFFIC SAYS" not in at(1)[0]
    assert "TRAFFIC SAYS" not in at(2)[0]       # the airport waits an hour too


def test_airport_greeting_reaches_the_header(tmp_path, monkeypatch):
    monkeypatch.setenv("OVERHEAD_DATA_DIR", str(tmp_path))
    import argparse
    from radar.data.airports import SAMPLE_HOME
    from radar.main import App
    app = App(argparse.Namespace(demo=True, screenshot=None, windowed=True))
    app.screen = "flight"
    scope = app.airports.scope(*SAMPLE_HOME, 30)
    code, _, dist, bearing = scope[0]
    sky = [departure(dist=dist, bearing=bearing)]
    full, short = app.header_now(app.settings(), 0, dt.datetime(2027, 4, 7, 12), sky, scope)
    assert short.startswith(f"{code} TRAFFIC SAYS ")


def test_airline_is_read_and_cached(tmp_path, monkeypatch):
    from radar.data import routes

    class Resp:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            ap = {"icao_code": "KDEN", "iata_code": "DEN", "name": "Denver", "municipality": "Denver"}
            return {"response": {"flightroute": {"origin": ap, "destination": ap,
                                                 "airline": {"name": "United Airlines"}}}}
    monkeypatch.setattr(routes.http, "session",
                        lambda: type("S", (), {"get": lambda *a, **k: Resp()})())
    path = tmp_path / "routes.json"
    cache = routes.RouteCache(path)
    cache._fetch("UAL622")
    cache._save()
    assert routes.RouteCache(path).get("UAL622")[1].airline == "United Airlines"


def test_which_greetings_a_plane_interrupts(tmp_path, monkeypatch):
    monkeypatch.setenv("OVERHEAD_DATA_DIR", str(tmp_path))
    import argparse
    from radar.main import App
    app = App(argparse.Namespace(demo=True, screenshot=None, windowed=True))
    s = dict(app.settings(), birthday="03/02", holidays={})
    sky, usual = [plane()], dt.datetime(2027, 4, 7, 12)
    app.screen = "flight"
    for day in (dt.datetime(2026, 11, 3, 12), dt.datetime(2027, 6, 1, 12)):   # vote, equality
        assert app.header_now(s, 0, day, sky)[0] == app.header(s, day)
    for day in (dt.datetime(2027, 3, 2, 12), dt.datetime(2026, 12, 25, 12)):  # birthday, holiday
        app.flyover = Flyover()
        assert app.header_now(s, 0, day, sky)[0] != app.header(s, day)
        assert app.header_now(s, SHOW_S, day, sky)[0] == app.header(s, day)   # and back
    app.flyover = Flyover()
    app.screen = "menu"
    assert app.header_now(s, 0, usual, sky)[0] == app.header(s, usual)
    app.screen = "flight"
    assert app.header_now(s, 0, usual, sky)[0] != app.header(s, usual)


def test_fun_lines_fill_in_the_name():
    line = "GROUND CONTROL TO MAJOR {name}"
    assert greeting._fun(line, "ALEX").text == "GROUND CONTROL TO MAJOR ALEX"
    assert greeting._fun(line, "").text == "GROUND CONTROL TO MAJOR TOM"
