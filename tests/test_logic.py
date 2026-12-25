import datetime as dt
import json
import threading
import time

import pytest

from radar import greeting, model, power, units, updater
from radar.data import aircraft as A
from radar.data import weather as WX
from radar.data.routes import short_airport_name
from radar.settings.store import DEFAULTS, Store, ValidationError, validate


# ---------------------------------------------------------------- greeting
@pytest.mark.parametrize("when,expected", [
    (dt.datetime(2026, 12, 25, 8), "MERRY CHRISTMAS"),
    (dt.datetime(2026, 12, 24, 20), "MERRY CHRISTMAS EVE"),
    (dt.datetime(2027, 1, 1, 10), "HAPPY NEW YEAR"),
    (dt.datetime(2026, 11, 26, 14), "HAPPY THANKSGIVING"),
    (dt.datetime(2027, 6, 20, 10), "HAPPY FATHER'S DAY"),
    (dt.datetime(2026, 11, 11, 10), "HONORING VETERANS TODAY"),
    (dt.datetime(2026, 9, 7, 10), "HAPPY LABOR DAY"),
    (dt.datetime(2026, 7, 4, 10), "HAPPY 4TH OF JULY"),
    (dt.datetime(2026, 4, 5, 10), "HAPPY EASTER"),
    (dt.datetime(2026, 5, 10, 10), "HAPPY MOTHER'S DAY"),
    (dt.datetime(2026, 12, 9, 16), "HAPPY HANUKKAH"),
    (dt.datetime(2026, 11, 8, 10), "HAPPY DIWALI"),
    (dt.datetime(2026, 9, 12, 10), "SHANAH TOVAH"),
    (dt.datetime(2026, 3, 20, 10), "EID MUBARAK"),
    (dt.datetime(2026, 2, 17, 10), "HAPPY LUNAR NEW YEAR"),
    (dt.datetime(2026, 10, 14, 7), "GOOD MORNING"),
    (dt.datetime(2026, 10, 14, 13), "GOOD AFTERNOON"),
    (dt.datetime(2026, 10, 14, 19), "GOOD EVENING"),
    (dt.datetime(2026, 10, 14, 1), "UP LATE"),
])
def test_greeting(when, expected):
    assert greeting.pick_greeting(when, surprises=False)[0] == expected


def test_independence_day_elsewhere_is_not_the_4th():
    # India's Independence Day (Aug 15) mustn't say "4TH OF JULY"
    assert greeting.pick_greeting(dt.datetime(2026, 8, 15, 10), country="IN",
                                  surprises=False)[1] == "time"


def test_mothers_and_fathers_day_follow_the_country():
    assert greeting.mothers_day(2026) == dt.date(2026, 5, 10)
    assert greeting.fathers_day(2026) == dt.date(2026, 6, 21)
    assert greeting.mothers_day(2026, "GB") == dt.date(2026, 3, 15)     # Mothering Sunday
    assert greeting.mothers_day(2026, "FR") == dt.date(2026, 5, 31)
    assert greeting.mothers_day(2023, "FR") == dt.date(2023, 6, 4)      # Pentecost moved it
    assert greeting.mothers_day(2026, "MX") == dt.date(2026, 5, 10)
    assert greeting.fathers_day(2026, "AU") == dt.date(2026, 9, 6)
    assert greeting.fathers_day(2026, "DE") == dt.date(2026, 5, 14)     # Ascension Day
    assert greeting.fathers_day(2026, "IT") == dt.date(2026, 3, 19)
    # not listed: the US days
    assert greeting.mothers_day(2026, "ZZ") == dt.date(2026, 5, 10)
    days = greeting.holiday_dates(2026, "GB")
    assert "mothers_day" in days[dt.date(2026, 3, 15)]
    assert "mothers_day" not in days.get(dt.date(2026, 5, 10), [])


def test_holidays_can_be_turned_off():
    when = dt.datetime(2026, 6, 21, 10)            # Father's Day
    assert greeting.pick_greeting(when, surprises=False)[0] == "HAPPY FATHER'S DAY"
    off = {"fathers_day": False}
    assert greeting.pick_greeting(when, holidays_on=off, surprises=False)[1] == "time"


def test_holidays_and_messages_get_half_the_day():
    for day, kind in ((dt.date(2026, 12, 25), "holiday"), (dt.date(2026, 11, 3), "special"),
                      (dt.date(2026, 2, 1), "special")):
        kinds = [greeting.pick(dt.datetime.combine(day, dt.time(h)), surprises=False).kind
                 for h in range(24)]
        assert kinds == [kind, "time"] * 12, day


def test_two_holidays_take_turns():
    # Christmas 2027 is also a day of Hanukkah
    seen = [greeting.pick_greeting(dt.datetime(2027, 12, 25, h), surprises=False)[0]
            for h in range(8, 16, 2)]
    assert seen[0] == seen[2] == "MERRY CHRISTMAS"
    assert {seen[1], seen[3]} <= {t.replace(", {name}", "").replace("{day}", "1")
                                  for t in greeting.LONG["hanukkah"]}


def test_ramadan_dates():
    days = sorted(d for d, ids in greeting.holiday_dates(2026).items() if "ramadan" in ids)
    assert (days[0], days[-1], len(days)) == (dt.date(2026, 2, 18), dt.date(2026, 3, 19), 30)
    assert greeting.holiday_day(dt.date(2026, 3, 19), "ramadan") == 30
    # Eid al-Fitr is the day after, not part of Ramadan
    assert greeting.holiday_dates(2026)[dt.date(2026, 3, 20)] == ["eid_al_fitr"]


def test_hanukkah_over_new_years_keeps_counting():
    assert greeting.holiday_day(dt.date(2027, 12, 25), "hanukkah") == 1
    assert greeting.holiday_day(dt.date(2028, 1, 1), "hanukkah") == 8
    assert "hanukkah" in greeting.holiday_dates(2028)[dt.date(2028, 1, 1)]


def test_long_holidays_have_several_greetings():
    texts = {greeting.pick(dt.datetime(2026, 12, 7, h), "dad").text for h in range(0, 24, 2)}
    assert texts == {"HAPPY HANUKKAH, DAD", "CHAG SAMEACH, DAD", "DAY 3 OF HANUKKAH",
                     "HAPPY FESTIVAL OF LIGHTS", "SPIN THE DREIDEL!", "PASS THE LATKES!"}


def test_ramadan_shares_the_day():
    picks = [greeting.pick(dt.datetime(2026, 3, 1, h), "dad", surprises=False) for h in range(8, 16)]
    assert [p.kind for p in picks] == ["holiday", "time"] * 4
    assert {p.text for p in picks if p.kind == "holiday"} == {
        "RAMADAN MUBARAK, DAD", "RAMADAN KAREEM, DAD", "WISHING YOU A BLESSED RAMADAN"}
    off = greeting.pick(dt.datetime(2026, 3, 1, 8), holidays_on={"ramadan": False},
                        surprises=False)
    assert off.kind == "time"


def test_equality_days_cant_be_turned_off():
    all_off = {h: False for h in greeting.HOLIDAY_IDS}
    for day in (dt.date(2026, 2, 1), dt.date(2026, 6, 1), dt.date(2026, 1, 19),
                dt.date(2026, 6, 19)):                # Feb 1, Jun 1, MLK Day, Juneteenth
        texts = {greeting.pick_greeting(dt.datetime.combine(day, dt.time(h)),
                                        holidays_on=all_off)[0] for h in (0, 2)}
        assert texts == set(greeting.EQUALITY), day
    # MLK Day and Juneteenth are US days
    assert greeting.special_messages(dt.date(2026, 1, 19), "GB") == ()


def test_election_day():
    assert greeting.election_day(2026) == dt.date(2026, 11, 3)
    assert greeting.election_day(2027) == dt.date(2027, 11, 2)
    g = {greeting.pick(dt.datetime(2026, 11, 3, h), "dad").text for h in (0, 2, 4)}
    assert g == {"DON'T FORGET TO VOTE!", "MAKE YOUR VOICE HEARD, DAD!", "I VOTED!"}
    g = {greeting.pick(dt.datetime(2026, 11, 3, h)).text for h in (0, 2, 4)}
    assert "MAKE YOUR VOICE HEARD!" in g


def test_election_day_in_odd_years_only_where_the_state_votes():
    day = greeting.election_day(2027)
    assert greeting.special_messages(day, "US", "VA") == greeting.VOTE
    assert greeting.special_messages(day, "US", "NJ") == greeting.VOTE
    assert greeting.special_messages(day, "US", "KY") == greeting.VOTE    # governor year
    for state in ("DC", "MD", "CA", ""):         # no statewide vote, or state unknown
        assert greeting.special_messages(day, "US", state) == (), state
    assert greeting.special_messages(greeting.election_day(2029), "US", "KY") == ()
    # even years: everywhere in the US, state known or not
    for state in ("DC", "MD", ""):
        assert greeting.special_messages(greeting.election_day(2028), "US", state) == \
            greeting.VOTE
    assert greeting.special_messages(greeting.election_day(2028), "GB", "ENG") == ()
    g = greeting.pick(dt.datetime.combine(day, dt.time(8)), state="VA")
    assert (g.kind, g.text) == ("special", "MAKE YOUR VOICE HEARD!")
    g = greeting.header_parts(dt.datetime.combine(day, dt.time(8)), state="DC")[1]
    assert g not in greeting.VOTE


def test_country_and_state_come_from_the_address(monkeypatch):
    from radar.data import geocode
    hit = [{"lat": "38.9", "lon": "-77.0", "display_name": "Somewhere, Washington, DC",
            "address": {"country_code": "us", "state": "District of Columbia",
                        "ISO3166-2-lvl4": "US-DC"}}]
    seen = {}

    def get_json(url, params=None, **kw):
        seen.update(params)
        return hit
    monkeypatch.setattr(geocode.http, "get_json", get_json)
    place = geocode.geocode("somewhere")
    assert seen["addressdetails"] == 1
    assert place == (38.9, -77.0, "Somewhere, Washington, DC", "US", "DC")
    assert geocode.where(place) == {"holiday_country": "US", "holiday_state": "DC"}
    hit[0]["address"] = {}                       # the map doesn't say: keep the country
    place = geocode.geocode("somewhere")
    assert (place.country, place.state) == ("", "")
    assert geocode.where(place) == {"holiday_state": ""}


def test_holiday_state_is_cleaned():
    assert validate({"holiday_state": " va "}, DEFAULTS) == {"holiday_state": "VA"}
    assert validate({"holiday_state": "US-VA"}, DEFAULTS) == {"holiday_state": ""}
    assert validate({"holiday_state": None}, DEFAULTS) == {"holiday_state": ""}


def test_long_greeting_has_a_short_form_without_the_name():
    g = greeting.pick(dt.datetime(2026, 11, 11, 10), "dad")
    assert (g.text, g.short) == ("HONORING VETERANS TODAY, DAD", "HONORING VETERANS TODAY")
    assert greeting.header_parts(dt.datetime(2026, 11, 11, 10), "dad", clock_ok=False) ==         ("HELLO, DAD", "HELLO")


def test_after_an_update():
    at = dt.datetime(2026, 10, 14, 9, 0)
    assert greeting.pick(at + dt.timedelta(minutes=30), updated_at=at).text == "NOW WITH FEWER BUGS!"
    assert greeting.pick(at + dt.timedelta(minutes=61), updated_at=at,
                         surprises=False).kind == "time"
    # a birthday still wins
    assert greeting.pick(at, birthday="10/14", updated_at=at, surprises=False).kind == "birthday"
    # and so does a holiday
    xmas = dt.datetime(2026, 12, 25, 10, 0)
    assert greeting.pick(xmas, updated_at=xmas).kind == "holiday"


def test_unknown_country_keeps_new_years_and_christmas():
    days = greeting.holiday_dates(2026, "ZZ")
    assert "new_year" in days[dt.date(2026, 1, 1)]
    assert "christmas" in days[dt.date(2026, 12, 25)]


def _year_of_picks(**kw):
    """{date: [24 greetings]} for 2027."""
    return {day: [greeting.pick(dt.datetime.combine(day, dt.time(h)), **kw) for h in range(24)]
            for day in (dt.date(2027, 1, 1) + dt.timedelta(days=i) for i in range(365))}


def _is_busy(day):
    return bool(greeting.holiday_dates(day.year).get(day) or greeting.special_messages(day))


def test_the_days_mix():
    from collections import Counter
    total, repeats, ordinary = Counter(), 0, 0
    for day, picks in _year_of_picks().items():
        c = Counter(p.kind for p in picks)
        if _is_busy(day):
            assert c["holiday"] + c["special"] == 12, day
            assert (c["fun"], c["travel"]) == (greeting.FUN_ON_BUSY_DAYS, 0), day
            continue
        ordinary += 1
        assert c["fun"] == greeting.FUN_A_DAY, day
        assert c["travel"] == greeting.travel_season(day), day
        awake = [picks[h].kind for h in greeting.AWAKE]
        total.update(awake)
        repeats += sum(a == b for a, b in zip(awake, awake[1:]))
        assert all(a.text != b.text for a, b in zip(picks, picks[1:])), day
    share = {k: n / sum(total.values()) for k, n in total.items()}
    assert 0.28 < share["time"] < 0.38
    assert 0.33 < share["hello"] < 0.45
    assert 0.20 < share["fun"] < 0.27
    assert repeats / ordinary < 1          # under one pair a day


def test_same_hour_same_greeting():
    when = dt.datetime(2027, 7, 9, 15, 5)
    first = greeting.pick(when)
    greeting._day_plan.cache_clear()       # after a restart too
    assert greeting.pick(when.replace(minute=55)) == first


def test_fun_lines_go_round_before_repeating():
    n = len(greeting.FUN)
    deal = [greeting.fun_line(i) for i in range(n * 40)]
    last = {}
    for i, text in enumerate(deal):
        assert i - last.get(text, -n) > n // 2 - 1
        last[text] = i
    assert all(set(deal[i:i + n]) == set(greeting.FUN) for i in range(0, len(deal), n))


def test_birthday_has_a_little_fun():
    for year in range(2026, 2036):
        kinds = [greeting.pick(dt.datetime(year, 12, 25, h), birthday="12/25").kind
                 for h in range(24)]
        assert (kinds.count("birthday"), kinds.count("fun")) == (22, 2)


@pytest.mark.parametrize("hour,line", [
    (0, "STILL UP?"), (2, "STILL UP?"), (4, "RISE AND SHINE"), (6, "RISE AND SHINE"),
    (7, "TRAY TABLES UP"), (11, "TRAY TABLES UP"), (12, "LUNCH IS NOW BEING SERVED"),
    (14, "TIME FOR A SNACK CART"), (17, "WELCOME HOME"), (21, "CABIN LIGHTS ARE DIMMED"),
    (23, "STILL UP?")])
def test_time_lines_fit_the_hour(hour, line):
    seen = {greeting.pick(dt.datetime(2027, 4, 1, hour) + dt.timedelta(days=i)).text
            for i in range(365)}
    assert line in seen
    assert greeting.time_of_day_greeting(hour) in seen      # the plain one still shows


def test_one_time_greeting_per_block():
    covered = sorted((start + i) % 24 for start, hours, _ in greeting.TIME_LINES
                     for i in range(hours))
    assert covered == list(range(24))
    year, plain = _year_of_picks(name="dad"), 0
    days = list(year)
    for day, after in zip(days, days[1:]):
        both = year[day] + year[after]
        for start, hours, lines in greeting.TIME_LINES:
            got = [p for p in both[start:start + hours] if p.kind == "time"]
            assert len(got) == 1, (day, start)
            plain += got[0].short.startswith(("GOOD ", "UP LATE"))
    assert 0.45 < plain / (364 * len(greeting.TIME_LINES)) < 0.55
    assert not any("{" in p.text + p.short or "DAD" in p.short
                   for picks in year.values() for p in picks)


def test_travel_season():
    assert greeting.travel_season(dt.date(2026, 11, 26))       # Thanksgiving
    assert greeting.travel_season(dt.date(2026, 12, 31))
    assert greeting.travel_season(dt.date(2026, 7, 15))
    assert not greeting.travel_season(dt.date(2026, 11, 25))
    assert not greeting.travel_season(dt.date(2027, 1, 2))


def test_holiday_settings():
    out = validate({"holidays": {"easter": False, "hanukkah": "true", "bogus": False}},
                   {"holidays": {"diwali": False}})
    assert out == {"holidays": {"easter": False, "diwali": False}}
    out = validate({"holidays": {"diwali": True}}, {"holidays": {"diwali": False}})
    assert out == {"holidays": {}}


def test_fit_header():
    from radar.layouts.base import fit_header
    measure = lambda t, size: len(t) * size          # noqa: E731
    full, short = "HONORING VETERANS TODAY, DAD", "HONORING VETERANS TODAY"
    assert fit_header(measure, full, short, 28 * 28, 28, 22, 16) == ([full], 28)
    assert fit_header(measure, full, short, 23 * 24, 28, 22, 16) == ([short], 24)
    lines, size = fit_header(measure, full, short, 17 * 22, 28, 22, 16, wrap=True)
    assert lines == ["HONORING VETERANS", "TODAY, DAD"] and size == 22
    assert fit_header(measure, full, short, 10, 28, 22, 16) == ([short], 16)
    cache = {}
    first = fit_header(measure, full, short, 600, 28, 22, 16, cache=cache)
    assert fit_header(lambda t, s: 1 / 0, full, short, 600, 28, 22, 16, cache=cache) == first


def test_birthday_beats_holiday():
    assert greeting.pick_greeting(dt.datetime(2026, 12, 25, 9), "12/25")[0] == "HAPPY BIRTHDAY"
    assert greeting.header_text(dt.datetime(2026, 3, 1, 9), "alex", "03/01") == \
        "HAPPY BIRTHDAY, ALEX"


def test_leap_day_birthday_in_non_leap_year():
    assert greeting.is_birthday(dt.date(2027, 2, 28), "02/29")
    assert not greeting.is_birthday(dt.date(2028, 2, 28), "02/29")


def test_observed_holiday_is_not_greeted():
    # July 4 2026 is a Saturday; Friday July 3 is only the observed day.
    assert greeting.pick_greeting(dt.datetime(2026, 7, 3, 12), surprises=False)[1] == "time"


# ---------------------------------------------------------------- settings
def test_validate_cleans_values():
    out = validate({"birthday": "3/7", "squawk_highlight": "4000, 5100 4000", "range_nm": "60",
                    "sleep_time": "7:05", "bogus": 1}, DEFAULTS)
    assert out == {"birthday": "03/07", "squawk_highlight": ["4000", "5100"], "range_nm": 60,
                   "sleep_time": "07:05"}


@pytest.mark.parametrize("patch", [{"birthday": "13/40"}, {"squawk_highlight": "8000"},
                                   {"range_nm": 42}, {"theme": "nope"}, {"lat": 95}])
def test_validate_rejects(patch):
    with pytest.raises(ValidationError):
        validate(patch, DEFAULTS)


def test_store_roundtrip_and_corrupt_file(tmp_path):
    p = tmp_path / "settings.json"
    s = Store(p)
    key = s.web_key
    assert s.update({"name": "Pop"}) == ["name"]
    assert Store(p).get("name") == "Pop" and Store(p).web_key == key
    assert "web_key" not in s.snapshot(public=True)
    p.write_text("{not json", encoding="utf-8")
    s2 = Store(p)
    assert s2.get("name") == DEFAULTS["name"]
    assert any(f.name.startswith("settings.json.bad") for f in tmp_path.iterdir())


# ---------------------------------------------------------------- aircraft + model
RAW = {"hex": "a445d9", "flight": "DAL2231 ", "r": "N3746H", "t": "B738", "alt_baro": 8125,
       "gs": 261.2, "track": 296.86, "baro_rate": 3904, "squawk": "6545", "emergency": "none",
       "category": "A3", "lat": 41.918987, "lon": -88.151614, "seen_pos": 0.4, "dst": 11.795,
       "dir": 252.0}


def test_parse_adsb_lol_record():
    ac = A.parse(RAW, 41.98, -87.90, now=100.0)
    assert (ac.callsign, ac.reg, ac.type, ac.alt, ac.dist, ac.bearing) == \
        ("DAL2231", "N3746H", "B738", 8125, 11.795, 252.0)
    assert ac.fix_time == pytest.approx(99.6)
    assert A.kind(ac) == "large"


def test_parse_computes_distance_without_dst():
    raw = {k: v for k, v in RAW.items() if k not in ("dst", "dir")}
    ac = A.parse(raw, 41.98, -87.90, now=0)
    assert ac.dist == pytest.approx(11.8, abs=0.1)
    assert ac.bearing == pytest.approx(252, abs=1)


def test_ground_and_local_readsb_format():
    data = {"aircraft": [dict(RAW, alt_baro="ground", hex="abc")]}
    acs = A.parse_response(data, 41.98, -87.9, 0)
    assert acs[0].on_ground and acs[0].alt is None


def test_dead_reckoning_moves_along_track():
    ac = A.Aircraft(hex="x", dist=10, bearing=0, gs=360, track=90, fix_time=0)
    d, b = ac.position_at(10)  # 1 NM east in 10 s
    assert d == pytest.approx(10.05, abs=0.01)
    assert b == pytest.approx(5.7, abs=0.1)


def test_planes_glide_between_slow_updates_then_hold_still():
    ac = A.Aircraft(hex="x", dist=10, bearing=0, gs=360, track=0, fix_time=0)
    assert ac.position_at(90)[0] == pytest.approx(19)    # still moving 90 s after the fix
    assert ac.position_at(600) == ac.position_at(120)    # then holds still


@pytest.mark.parametrize("cat,cs,mil,expected", [
    ("A1", "N512TX", False, "light"), ("A2", "SKW5260", False, "large"),
    ("A2", "N12AB", False, "light"), ("A5", "BAW217", False, "heavy"),
    ("A7", "N1HX", False, "rotor"), ("A3", "RCH304", True, "military"), ("", "", False, "unknown"),
])
def test_kind(cat, cs, mil, expected):
    assert A.kind(A.Aircraft(hex="x", category=cat, callsign=cs, military=mil)) == expected


def _settings(**kw):
    s = json.loads(json.dumps(DEFAULTS))
    s.update(kw)
    return s


def test_tracks_filter_and_threat():
    acs = [
        A.Aircraft(hex="e", callsign="N88KD", category="A1", squawk="7700", alt=6500, dist=24,
                   bearing=0),
        A.Aircraft(hex="c", callsign="N512TX", category="A1", alt=3500, dist=3, bearing=0),
        A.Aircraft(hex="n", callsign="PAT21", category="A3", alt=1200, dist=11, bearing=0),
        A.Aircraft(hex="o", callsign="AAL1", category="A3", alt=30000, dist=20, bearing=0),
        A.Aircraft(hex="far", category="A3", alt=30000, dist=40, bearing=0),
        A.Aircraft(hex="g", category="A3", on_ground=True, dist=2, bearing=0),
        A.Aircraft(hex="b", category="B2", alt=2000, dist=5, bearing=0),
    ]
    tracks = model.build_tracks(acs, 0, _settings())
    by = {t.hex: t.threat for t in tracks}
    assert by == {"e": "emergency", "c": "close", "n": "near", "o": "other"}
    assert tracks[-1].hex == "e"  # emergencies drawn last (on top)
    # emergencies survive every filter
    off = {k: False for k in DEFAULTS["filters"]}
    assert [t.hex for t in model.build_tracks(acs, 0, _settings(filters=off))] == ["e"]


def test_alert_lines():
    acs = [A.Aircraft(hex="e", callsign="N88KD", squawk="7700", alt=6500, dist=24, bearing=0),
           A.Aircraft(hex="c", callsign="N512TX", category="A1", alt=3500, dist=3, bearing=0),
           A.Aircraft(hex="h", callsign="UAL9", category="A3", squawk="4000", alt=9000, dist=9,
                      bearing=0)]
    tracks = model.build_tracks(acs, 0, _settings(squawk_highlight=["4000"]))
    assert model.alerts(tracks, "imperial") == [
        ("SQK 7700 N88KD", "emergency"), ("TFC 3 NM N512TX", "alert"), ("SQK 4000 UAL9", "warn")]


def test_altitude_tag():
    t = model.Track(A.Aircraft(hex="x", alt=12400, vrate=1800), 0, 0, "large", "large", "other",
                    False, False)
    assert model.altitude_tag(t, "imperial") == "+124↑"
    assert units.altitude_tag(1200, "imperial") == "+012"


# ---------------------------------------------------------------- weather
def test_dbz_levels():
    assert [WX.level_for_dbz(d) for d in (5, 18, 29.5, 30, 45, 60)] == [0, 1, 1, 2, 3, 4]


def test_classify_uses_n0q_palette():
    from radar.data.n0q_palette import PALETTE_HEX
    def px(i, a=255):
        return bytes.fromhex(PALETTE_HEX[i * 6:i * 6 + 6]) + bytes([a])
    # index = (dBZ + 32.5) * 2
    rgba = px(85) + px(105) + px(135) + px(155) + px(175) + px(175, 0)  # 10,20,35,45,55 dBZ
    assert WX.classify_rgba(rgba) == bytes([0, 1, 2, 3, 4, 0])


def test_parse_open_meteo():
    hours = [f"2026-12-05T{h:02d}:00" for h in range(4, 24)] + \
            [f"2026-12-06T{h:02d}:00" for h in range(0, 24)]
    n = len(hours)
    data = {
        "current_units": {"visibility": "ft"},
        "current": {"time": "2026-12-05T07:15", "temperature_2m": 41.2, "weather_code": 61,
                    "relative_humidity_2m": 88, "pressure_msl": 1016.6, "wind_speed_10m": 12,
                    "wind_direction_10m": 310, "wind_gusts_10m": 18, "visibility": 31680,
                    "is_day": 1},
        "hourly": {"time": hours, "temperature_2m": list(range(n)),
                   "precipitation_probability": [10] * n, "precipitation": [0.08] * n,
                   "pressure_msl": [1018.0] * n},
        "daily": {"temperature_2m_max": [47], "temperature_2m_min": [36]},
    }
    c = WX.parse_conditions(data, "imperial")
    assert (c.condition, c.hi, c.lo, c.precip_1h, c.pressure_trend) == ("LT RAIN", 47, 36, 0.08,
                                                                         -1)
    assert c.is_day is True
    assert c.visibility_m == pytest.approx(9656, abs=2)
    assert [f[0] for f in c.forecast] == ["08", "12", "16", "20", "00", "04"]


# ---------------------------------------------------------------- power, updater, routes
def test_sleep_window_crosses_midnight():
    s, e = power.parse_hhmm("23:00"), power.parse_hhmm("06:00")
    assert power.in_window(dt.time(23, 30), s, e)
    assert power.in_window(dt.time(5, 59), s, e)
    assert not power.in_window(dt.time(6, 0), s, e)
    assert not power.in_window(dt.time(12, 0), s, e)


def test_power_dims_without_traffic_and_sleeps_on_schedule(monkeypatch):
    pm = power.PowerManager()
    monkeypatch.setattr(pm, "_set_panel", lambda on, s: None)
    s = _settings()
    pm.last_touch -= 1000
    noon, night = dt.datetime(2026, 12, 7, 12), dt.datetime(2026, 12, 7, 23, 30)
    assert pm.target(s, noon, has_traffic=False, screen="flight") == "dim"
    assert pm.target(s, noon, has_traffic=True, screen="flight") == "on"
    assert pm.target(s, night, has_traffic=True, screen="flight") == "sleep"
    pm.state = "sleep"
    assert pm.touch() is True  # tap wakes
    assert pm.target(s, night, has_traffic=True, screen="flight") == "on"


def test_version_tags():
    tags = ["v1.0.0", "v1.2", "v1.10.0", "junk", "v1.9.3"]
    assert updater.newest(tags) == "v1.10.0"
    assert updater.previous(tags, "1.9.3") == "v1.2"
    assert updater.parse_version("v1.2") == (1, 2, 0)


@pytest.mark.parametrize("name,short", [
    ("Ronald Reagan Washington National Airport", "REAGAN WASHINGTON NATL"),
    ("Chicago O'Hare International Airport", "CHICAGO O'HARE INTL"),
    ("Dallas Fort Worth International Airport", "DALLAS FORT WORTH INTL"),
])
def test_airport_names(name, short):
    assert short_airport_name(name) == short


def test_clock_text_formats_and_unsynced():
    import datetime as dt
    from radar.greeting import clock_text
    t = dt.datetime(2026, 12, 25, 19, 5)
    assert clock_text(t) == "19:05"
    assert clock_text(t, "12") == "7:05 PM"
    assert clock_text(dt.datetime(2026, 12, 25, 0, 30), "12") == "12:30 AM"
    assert clock_text(dt.datetime(2026, 12, 25, 12, 0), "12") == "12:00 PM"
    assert clock_text(dt.datetime(2026, 12, 25, 7, 5)) == "07:05"
    assert clock_text(t, clock_ok=False) == "--:--"


def test_clock_setting_validates():
    import pytest
    from radar.settings.store import DEFAULTS, ValidationError, validate
    assert DEFAULTS["clock"] == "24"
    assert validate({"clock": 12}, DEFAULTS) == {"clock": "12"}
    with pytest.raises(ValidationError):
        validate({"clock": "13"}, DEFAULTS)


def test_store_saves_only_changed_settings(tmp_path):
    p = tmp_path / "settings.json"
    st = Store(str(p))
    st.update({"name": "Alex", "clock": "24"})       # clock is the default already
    saved = json.loads(p.read_text())
    assert saved["name"] == "Alex" and "web_key" in saved
    assert "clock" not in saved and "range_nm" not in saved
    assert Store(str(p)).get("clock") == "24"


def test_dots_animate_with_fixed_width():
    from radar.layouts.base import animate_dots, dots
    frames = {dots(t * 0.35 + 0.01) for t in range(3)}
    assert frames == {".    ", ". .  ", ". . ."}
    assert animate_dots("CHECKING...", 0.0) == "CHECKING .    "
    assert animate_dots("UP TO DATE", 5.0) == "UP TO DATE"
    assert animate_dots("...", 0.8) == ". . ."


def test_cycle_setting_validates():
    assert DEFAULTS["cycle_min"] == 5
    assert validate({"cycle_min": "10"}, DEFAULTS) == {"cycle_min": 10}
    with pytest.raises(ValidationError):
        validate({"cycle_min": 7}, DEFAULTS)


def test_style_setting_validates():
    for style in ("cockpit", "console", "lcars"):
        assert validate({"style": style}, DEFAULTS) == {"style": style}
    with pytest.raises(ValidationError):
        validate({"style": "holodeck"}, DEFAULTS)


def test_lcars_palette_setting_validates():
    from radar.themes import LCARS_PALETTES, LCARS_UI
    assert DEFAULTS["lcars_palette"] in LCARS_PALETTES
    for key, th in LCARS_PALETTES.items():
        assert validate({"lcars_palette": key}, DEFAULTS) == {"lcars_palette": key}
        assert len(LCARS_UI[th.key]) == 10          # a1 .. a9, locked
        assert th.emergency == (0xF5, 0x17, 0x3C)   # the red-alert red
        ui = LCARS_UI[th.key]
        assert ui[9] not in (ui[2], ui[4])           # LOCKED differs from LOCK and the lit block
    with pytest.raises(ValidationError):
        validate({"lcars_palette": "neon"}, DEFAULTS)


def test_sample_emergency_comes_and_goes():
    from radar.data import sample
    assert sample.emergency_on(0) and sample.emergency_on(29)
    assert not sample.emergency_on(30) and not sample.emergency_on(179)
    assert sample.emergency_on(180)
    on = {a.callsign: a for a in sample.make_aircraft(0, emergency=True)}
    off = {a.callsign: a for a in sample.make_aircraft(0, emergency=False)}
    assert on["N88KD"].is_emergency and on["N88KD"].squawk == "7700"
    assert not off["N88KD"].is_emergency and off["N88KD"].squawk == "4521"
    assert off["AAL1957"].squawk == on["AAL1957"].squawk


def test_sample_feed_switches_the_emergency_while_moving(monkeypatch):
    from radar.data import sample
    feed = sample.SampleFeed(moving=True)
    assert any(a.is_emergency for a in feed.snapshot.aircraft)       # starts with it on
    assert feed._emergency(feed._start + 15)
    assert not feed._emergency(feed._start + 90)
    still = sample.SampleFeed(moving=False)                            # screenshots: always on
    assert still._emergency(still._start + 90)


def test_stardate_follows_the_tng_era_and_the_sun():
    from radar.stardate import stardate, stardate_text
    utc = dt.timezone.utc
    # the 2026 March equinox (14:46 UTC) starts 41xxx, like TNG's first season
    assert stardate(dt.datetime(2026, 3, 20, 15, tzinfo=utc)) == pytest.approx(41000, abs=1)
    # the December solstice is about three quarters through (.756: the
    # seasons aren't quite equal)
    assert stardate(dt.datetime(2026, 12, 21, 20, 50, tzinfo=utc)) == pytest.approx(41756, abs=2)
    # 1000 a year, rolling over at the next equinox (2027-03-20 20:25 UTC)
    assert stardate(dt.datetime(2027, 3, 20, 20, tzinfo=utc)) < 42000
    assert stardate(dt.datetime(2027, 3, 21, tzinfo=utc)) > 42000
    # still under Picard's 78xxx for decades
    assert stardate(dt.datetime(2060, 1, 1, tzinfo=utc)) < 78000
    # tenths are cut, not rounded
    assert stardate_text(dt.datetime(2026, 3, 20, 14, 46, tzinfo=utc)) == "SD 41000.0"
    assert stardate_text(dt.datetime(2026, 12, 25, 9, 41)).startswith("SD 417")


def test_adsb_key_goes_to_adsb_lol_only_and_never_back_to_the_page(tmp_path):
    from radar.settings.store import Store, ValidationError
    assert A.key_headers("https://api.adsb.lol/v2/point/1/2/3", "k123") == {"x-api-key": "k123"}
    assert A.key_headers("http://192.168.1.5:8080/data/aircraft.json", "k123") == {}
    assert A.key_headers("https://evil-adsb.lol.example.com/", "k123") == {}
    assert A.key_headers("https://api.adsb.lol/v2/point/1/2/3", "") == {}
    st = Store(str(tmp_path / "settings.json"))
    st.update({"adsb_key": "abcdefgh-1234-WXYZ"})
    pub = st.snapshot(public=True)
    assert "adsb_key" not in pub and pub["adsb_key_hint"].endswith("WXYZ")
    assert "abcdefgh" not in str(pub)
    assert st.get("adsb_key") == "abcdefgh-1234-WXYZ"
    with pytest.raises(ValidationError):
        st.update({"adsb_key": "has a space"})
    st.update({"adsb_key": ""})
    assert st.snapshot(public=True)["adsb_key_hint"] == ""


def test_feed_paces_itself_to_the_adsb_lol_quota():
    # 497 left, bucket resets in 8947 s: one request every ~18 s
    assert A.quota_delay({"x-ratelimit-remaining": "497", "x-ratelimit-reset": "8947"}) ==         pytest.approx(8947 / 495)
    # several windows: the tightest one wins
    assert A.quota_delay({"x-ratelimit-remaining": "40, 400", "x-ratelimit-reset": "60;w=60, 86400"})         == pytest.approx(86400 / 398)
    assert A.quota_delay({}) == 0  # a local receiver sends no quota
    assert A.retry_after({"Retry-After": "120"}) == 120
    assert A.retry_after({}) == 3600
    # over the daily limit: wait for that window, not an hour
    assert A.retry_after({"x-ratelimit-remaining": "20, 0", "x-ratelimit-reset": "30, 30000"}) == 30000
    assert A.day_floor({}) == pytest.approx(86400 / 850)            # a free key: 850 a day
    assert A.day_floor({"x-ratelimit-limit": "20, 120, 300, 5000"}) == pytest.approx(86400 / 4250)


def test_opensky_state_becomes_an_aircraft():
    from radar.data import opensky as OS
    st = ["a4b294", "RPA4434 ", "United States", 1000, 1001, -88.125, 41.5037, 4335.78, False,
          166.25, 202.76, 8.45, None, 4206.24, "3157", False, 0, 0]
    ac = OS.parse_state(st, 1004, 41.978, -87.904, now=500.0)
    assert (ac.hex, ac.callsign, ac.squawk, ac.category) == ("a4b294", "RPA4434", "3157", "")
    assert ac.alt == pytest.approx(14225, abs=1)        # metres -> feet
    assert ac.gs == pytest.approx(323, abs=1)           # m/s -> knots
    assert ac.vrate == pytest.approx(1663, abs=1)       # m/s -> ft/min
    assert ac.fix_time == pytest.approx(496.0)          # position 4 s old
    assert ac.dist == pytest.approx(30, abs=1) and 180 < ac.bearing < 240
    assert OS.parse_state(st, 1100, 41.978, -87.904, 0) is None     # over a minute old
    assert A.kind(ac) == "large"                        # airline callsign, no category


def test_opensky_box_stays_a_one_credit_query():
    from radar.data import opensky as OS
    for r in (10, 35, 139):
        lamin, lomin, lamax, lomax = OS.query_box(41.978, -87.904, r)
        assert (lamax - lamin) * (lomax - lomin) <= 25
    assert OS.opensky_delay({}, True) == pytest.approx(21.6)
    assert OS.opensky_delay({}, False) == pytest.approx(216)


def test_merge_keeps_the_freshest_position_and_fills_in_details():
    lol = A.Aircraft(hex="a1", callsign="N12AB", type="C172", reg="N12AB", category="A1",
                     dist=5, fix_time=10)
    sky = A.Aircraft(hex="a1", callsign="N12AB", dist=4, fix_time=40)
    only_sky = A.Aircraft(hex="b2", callsign="UAL9", fix_time=40)
    out = {a.hex: a for a in A.merge([[lol], [sky, only_sky]],
                                     known={"b2": ("B738", "N123UA", "A3", False)})}
    assert out["a1"].dist == 4 and out["a1"].type == "C172" and out["a1"].category == "A1"
    assert out["b2"].type == "B738" and A.kind(out["b2"]) == "large"


def test_feed_merges_sources_and_survives_one_failing():
    class Fake(A.Source):
        def __init__(self, name, acs=(), fail=False):
            super().__init__()
            self.name, self.acs, self.fail = name, acs, fail
        def fetch(self, s, lat, lon, radius):
            if self.fail:
                raise RuntimeError("down")
            return list(self.acs)

    class St:
        def snapshot(self):
            return {"lat": 41.978, "lon": -87.904, "range_nm": 30, "refresh_s": 10}
        def get(self, k, d=None):
            return self.snapshot().get(k, d)

    import time
    good = Fake("opensky", [A.Aircraft(hex="c3", fix_time=time.monotonic())])
    bad = Fake("adsb.lol", fail=True)
    feed = A.AircraftFeed(St(), sources=[bad, good])
    for src in feed.sources:
        feed.fetch_source(src, St().snapshot())
    feed.publish(feed.sources)
    assert [a.hex for a in feed.snapshot.aircraft] == ["c3"]
    assert feed.snapshot.failures == 0 and "adsb.lol" in feed.snapshot.error
    assert not feed.limited and feed.interval == 10


AIRPORTS_CSV = """id,ident,type,name,latitude_deg,longitude_deg,iso_country,icao_code,gps_code,local_code
1,KORD,large_airport,O'Hare,41.9786,-87.9048,US,KORD,KORD,ORD
2,K3CK,small_airport,Lake in the Hills,42.2068,-88.323,US,,K3CK,3CK
3,LL22,small_airport,Brookeridge Air Park,41.7325,-87.9989,US,,LL22,LL22
4,00IL,heliport,Some Hospital,41.9,-87.9,US,,00IL,00IL
5,KLAX,large_airport,Los Angeles,33.9425,-118.408,US,KLAX,KLAX,LAX
6,CA-1,small_airport,Paved Field,42.0,-87.95,CA,,,
7,CA-2,small_airport,Grass Strip,42.01,-87.95,CA,,,
"""
RUNWAYS_CSV = """id,airport_ref,length_ft,surface,closed
1,6,3200,ASPH,0
2,7,3200,TURF,0
"""


def test_airports_keeps_public_fields_near_home():
    from radar.data import airports as AP
    found = {a.code: a for a in AP.select(AIRPORTS_CSV, RUNWAYS_CSV, 41.978, -87.904)}
    assert set(found) == {"ORD", "3CK", "CA-1"}       # no private strip, heliport, LAX, turf
    scope = AP.on_scope(list(found.values()), 41.978, -87.904, 30)
    assert [c for c, *_ in scope] == ["ORD", "CA-1", "3CK"]      # nearest first
    assert [c for c, *_ in AP.on_scope(list(found.values()), 41.978, -87.904, 60)] == ["ORD"]


def _touch(multitouch):
    from radar import touch as T
    t = object.__new__(T.TouchInput)
    t.mt, t.down, t.motion, t.up = multitouch, "down", "motion", "up"
    t.xr, t.yr, t.fd = (0, 4095), (0, 4095), None
    t._reset()
    return t, T


def test_touch_recovers_from_dropped_events():
    t, T = _touch(True)
    feed = lambda *evs: [e for ev in evs for e in t.feed(*ev)]
    syn = (T.EV_SYN, T.SYN_REPORT, 0)
    down = lambda tid: feed((T.EV_ABS, T.ABS_MT_TRACKING_ID, tid),
                            (T.EV_ABS, T.ABS_MT_POSITION_X, 100), syn)
    assert [e.type for e in down(1)] == ["down"]
    # the queue overflowed while the finger lifted: it's lifted for the app
    assert [e.type for e in feed((T.EV_SYN, T.SYN_DROPPED, 0))] == ["up"]
    assert feed((T.EV_ABS, T.ABS_MT_TRACKING_ID, -1), syn) == []   # rest of the lost report
    assert [e.type for e in down(2)] == ["down"]                    # next tap works
    # a new finger in the slot before the old one's lift: lift, then land
    assert [e.type for e in down(3)] == ["up", "down"]
    # down and up inside one report still counts as a tap
    feed((T.EV_ABS, T.ABS_MT_TRACKING_ID, -1), syn)
    out = feed((T.EV_ABS, T.ABS_MT_TRACKING_ID, 4), (T.EV_ABS, T.ABS_MT_TRACKING_ID, -1), syn)
    assert [e.type for e in out] == ["down", "up"]
    assert t.slots == {}


def test_multitouch_slots_become_finger_events():
    t, T = _touch(True)
    feed = lambda *evs: [e for ev in evs for e in t.feed(*ev)]
    syn = (T.EV_SYN, T.SYN_REPORT, 0)
    out = feed((T.EV_ABS, T.ABS_MT_SLOT, 0), (T.EV_ABS, T.ABS_MT_TRACKING_ID, 7),
               (T.EV_ABS, T.ABS_MT_POSITION_X, 4095), (T.EV_ABS, T.ABS_MT_POSITION_Y, 0), syn)
    assert [(e.type, e.finger_id, round(e.x, 2), round(e.y, 2)) for e in out] == [("down", 0, 1.0, 0.0)]
    out = feed((T.EV_ABS, T.ABS_MT_SLOT, 1), (T.EV_ABS, T.ABS_MT_TRACKING_ID, 8),
               (T.EV_ABS, T.ABS_MT_POSITION_X, 0), (T.EV_ABS, T.ABS_MT_POSITION_Y, 2048), syn)
    assert [(e.type, e.finger_id) for e in out] == [("down", 1)]       # second finger: pinch
    out = feed((T.EV_ABS, T.ABS_MT_SLOT, 0), (T.EV_ABS, T.ABS_MT_POSITION_X, 3000), syn)
    assert [(e.type, e.finger_id) for e in out] == [("motion", 0)]
    out = feed((T.EV_ABS, T.ABS_MT_TRACKING_ID, -1), (T.EV_ABS, T.ABS_MT_SLOT, 1),
               (T.EV_ABS, T.ABS_MT_TRACKING_ID, -1), syn)
    assert sorted((e.type, e.finger_id) for e in out) == [("up", 0), ("up", 1)]


def test_single_touch_becomes_finger_events():
    t, T = _touch(False)
    syn = (T.EV_SYN, T.SYN_REPORT, 0)
    t.feed(T.EV_ABS, T.ABS_X, 2048); t.feed(T.EV_ABS, T.ABS_Y, 4095)
    t.feed(T.EV_KEY, T.BTN_TOUCH, 1)
    assert [(e.type, round(e.x, 1), e.y) for e in t.feed(*syn)] == [("down", 0.5, 1.0)]
    t.feed(T.EV_ABS, T.ABS_X, 100)
    assert [e.type for e in t.feed(*syn)] == ["motion"]
    t.feed(T.EV_KEY, T.BTN_TOUCH, 0)
    assert [e.type for e in t.feed(*syn)] == ["up"]
    assert t.feed(*syn) == []


def test_touch_capability_masks_and_framebuffer_formats():
    from radar import touch as T
    from radar.gfx import fbdev
    # ABS_MT_POSITION_X/Y are bits 53/54: the second 32-bit word
    assert {53, 54} <= T._bits("600000 3", 32) and 0 in T._bits("600000 3", 32)
    assert T._bits("60000000000003", 64) == {0, 1, 53, 54}
    assert fbdev.masks_for(32)[0] == 0xFF0000 and fbdev.masks_for(16)[1] == 0x07E0
    with pytest.raises(ValueError):
        fbdev.masks_for(24)


def test_small_screen_taps_map_back_to_the_frame():
    import argparse
    from radar import main as M
    app = object.__new__(M.App)
    # 800x480 DSI panel: the 1024x600 frame is shrunk to 800x469, 5 px down
    app.scale, app.origin, app.shift = 800 / 1024, (0, 5), (0, 0)
    assert app._to_frame(400, 5 + 469 / 2) == pytest.approx((512, 300), abs=0.5)
    assert app._to_frame(0, 5) == (0, 0)
    app.scale, app.origin = 1.0, (0, 0)          # 1024x600: unchanged
    assert app._to_frame(10, 20) == (10, 20)
    assert M._size("800x480") == (800, 480)
    with pytest.raises(argparse.ArgumentTypeError):
        M._size("big")


def test_birthday_typed_on_a_number_pad():
    from radar.greeting import parse_birthday
    assert parse_birthday("0315") == (3, 15)
    assert parse_birthday("03/15") == (3, 15) and parse_birthday("3-15") == (3, 15)
    assert parse_birthday("1345") is None and parse_birthday("315") is None


def test_airport_details_for_the_panel(tmp_path):
    from radar.data import airports as AP
    apt = ("id,ident,type,name,latitude_deg,longitude_deg,elevation_ft,iso_country,iso_region,"
           "municipality,icao_code,iata_code,gps_code,local_code\n"
           "1,KORD,large_airport,Chicago O'Hare International Airport,41.9786,-87.9048,680,US,"
           "US-IL,Chicago,KORD,ORD,KORD,ORD\n")
    rwy = ("id,airport_ref,length_ft,surface,closed,le_ident,he_ident\n"
           "1,1,7500,ASP,0,9L,27R\n2,1,13001,CON,0,10L,28R\n3,1,5000,ASP,1,14R,32L\n")
    (ord_,) = AP.select(apt, rwy, 41.978, -87.904)
    assert (ord_.name, ord_.city, ord_.elev, ord_.icao, ord_.iata) == (
        "Chicago O'Hare International Airport", "CHICAGO, IL", 680.0, "KORD", "ORD")
    assert ord_.runways == (("10L/28R", 13001), ("9L/27R", 7500))   # longest first, no closed
    assert AP.Airport.from_json(ord_.to_json()) == ord_             # survives the cache file
    cache = AP.AirportCache(tmp_path / "airports.json")
    cache._data = {"lat": 41.978, "lon": -87.904, "time": time.time()}
    cache._airports = [ord_]
    a, dist, brg = cache.info("ORD", 41.978, -87.904)
    assert a is ord_ and dist < 1
    assert cache.info("XXX", 41.978, -87.904) is None


def test_airport_board_inbound_and_outbound():
    from radar import model
    from radar.data import board as B
    from radar.data.aircraft import Aircraft
    from radar.data.airports import SAMPLE
    from radar.data.routes import Airport, Route
    ord_ = SAMPLE[0]
    kord, kden = Airport("KORD", "ORD"), Airport("KDEN", "DEN")

    def track(cs, dist, brg):
        ac = Aircraft(hex=cs.lower(), callsign=cs, dist=dist, bearing=brg, alt=5000)
        return model.Track(ac, dist, brg, "large", "large", "none", False, False)

    class Routes:
        table = {"IN1": Route(kden, kord), "IN2": Route(Airport("", "DEN"), Airport("", "ORD")),
                 "OUT1": Route(kord, kden), "OTHER": Route(kden, Airport("KMDW", "MDW"))}

        def get(self, cs, urgent=True):
            assert urgent is False            # the board never jumps the queue
            if cs == "WAIT":
                return "pending", None
            r = self.table.get(cs)
            return ("ok", r) if r else ("none", None)

    tracks = [track("IN1", 20, 90), track("IN2", 6, 90), track("OUT1", 3, 0),
              track("OTHER", 5, 0), track("WAIT", 8, 0), track("N123AB", 2, 0)]
    b = B.build(ord_, 5.0, 90.0, tracks, Routes())
    assert [r.track.ac.callsign for r in b.inbound] == ["IN2", "IN1"]   # nearest the airport first
    assert [(r.track.ac.callsign, r.other) for r in b.outbound] == [("OUT1", "DEN")]
    assert b.inbound[0].other == "DEN" and b.pending == 1
    assert B.gap_nm(5, 90, 5, 90) == 0 and round(B.gap_nm(3, 0, 4, 90)) == 5


def test_route_lookups_queue_with_taps_first(tmp_path):
    from radar.data import routes as R
    order, gate = [], threading.Event()

    def lookup(cs):
        gate.wait(5)
        order.append(cs)
        return None

    cache = R.RouteCache(tmp_path / "routes.json", lookup=lookup)
    for cs in ("A1", "A2", "A3"):
        assert cache.get(cs, urgent=False) == ("pending", None)
    time.sleep(0.05)                     # the worker has taken A1 and waits on the gate
    cache.get("TAP", urgent=True)        # a tapped plane jumps ahead of A2 and A3
    gate.set()
    deadline = time.time() + 5
    while len(order) < 4 and time.time() < deadline:
        time.sleep(0.05)
    assert order == ["A1", "TAP", "A2", "A3"]
    assert cache.get("A2") == ("none", None)


def test_tapping_an_airport_opens_it_but_planes_win():
    pygame = pytest.importorskip("pygame")
    pygame.font.init()
    from radar.gfx.text import Fonts
    from radar.layouts.base import View
    from radar.layouts.console import Console, TRK, inner
    from radar.themes import THEMES
    c = Console(Fonts())
    v = View(settings={"units": "imperial"}, theme=next(iter(THEMES.values())))
    x, y = inner(TRK).center
    c._buttons, c._hits, c._ap_hits = [], [], [("ORD", x, y, 7)]
    assert c.hit_test((x + 5, y + 5), v) == ("airport", "ORD")
    c._hits = [("abc123", x + 12, y)]                 # a plane right next to it
    assert c.hit_test((x + 5, y + 5), v) == ("select", "abc123")


def test_pairing_codes():
    from radar.settings import web as Wb
    t = [0.0]
    p = Wb.Pairing(clock=lambda: t[0])
    code = p.current()
    assert len(code) == 6 and set(code) <= set(Wb.PAIR_ALPHABET)
    assert p.current() == code                        # same code while it's valid
    assert p.check(f" {code[:3].lower()}-{code[3:]} ")  # case, spaces and dashes don't matter
    assert not p.check(code)                           # used once
    code = p.current()
    for _ in range(Wb.PAIR_TRIES):
        p.check("AAAAAA" if code != "AAAAAA" else "CCCCCC")
    assert not p.check(code)                           # too many wrong tries: gone
    code = p.current()
    t[0] += Wb.PAIR_TTL_S
    assert not p.check(code)                           # expired


def test_computer_pairs_with_the_code(tmp_path, monkeypatch):
    import urllib.error
    import urllib.request
    from types import SimpleNamespace
    from radar.settings import web as Wb
    monkeypatch.setattr(Wb, "PAIR_FAIL_DELAY_S", 0)
    store = Store(tmp_path / "settings.json")
    upd = SimpleNamespace(status="", busy=False, latest=None, update_available=False)
    srv = Wb.SettingsServer(store, upd, port=0)
    assert srv.start()
    base = f"http://127.0.0.1:{srv.httpd.server_address[1]}"

    def req(path, data=None, cookie=None):
        r = urllib.request.Request(base + path, data=json.dumps(data).encode() if data else None,
                                   headers={"Content-Type": "application/json",
                                            **({"Cookie": cookie} if cookie else {})})
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, resp.headers, resp.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read().decode()

    try:
        status, _, body = req("/")
        assert status == 200 and "ACCESS CODE" in body      # the code page, not the settings
        assert req("/api/settings")[0] == 403
        code = srv.pair_code()
        assert req("/api/pair", {"code": "WRONG1"})[0] == 403
        status, headers, _ = req("/api/pair", {"code": code.lower()})
        assert status == 200
        cookie = headers["Set-Cookie"].split(";")[0]
        assert cookie == f"k={store.web_key}" and "HttpOnly" in headers["Set-Cookie"]
        assert req("/api/settings", cookie=cookie)[0] == 200
        assert req("/api/pair", {"code": code})[0] == 403      # a code works once
    finally:
        srv.httpd.shutdown()


def _feed_with(*sources):
    class St:
        def snapshot(self):
            return {"lat": 41.978, "lon": -87.904, "range_nm": 30, "refresh_s": 10}

        def get(self, k, d=None):
            return self.snapshot().get(k, d)
    return A.AircraftFeed(St(), sources=list(sources)), St().snapshot()


class _Src(A.Source):
    def __init__(self, name, fail=False, limited=False, fallback=False, floor=0.0):
        super().__init__()
        self.name, self.fail, self.quota, self.fallback, self.floor = name, fail, limited, fallback, floor
        self.calls = 0

    def fetch(self, s, lat, lon, radius):
        import time
        self.calls += 1
        if self.quota:
            raise A.QuotaExceeded(30000)
        if self.fail:
            raise RuntimeError("down")
        return [A.Aircraft(hex=self.name, fix_time=time.monotonic())]


def test_backup_feed_only_while_the_others_are_down():
    lol, sky, fi = _Src("lol"), _Src("sky"), _Src("fi", fallback=True)
    feed, s = _feed_with(lol, sky, fi)
    assert fi not in feed._active(s)
    lol.quota = True
    sky.fail = True
    for src in (lol, sky, sky):
        feed.fetch_source(src, s)
    assert fi in feed._active(s)
    feed.fetch_source(fi, s)
    feed.publish(feed._active(s))
    assert [a.hex for a in feed.snapshot.aircraft] == ["fi"] and feed.on_backup
    assert not feed.limited


def test_limit_is_waited_out_and_pokes_respect_the_floor():
    import time
    lol = _Src("lol", limited=True)
    feed, s = _feed_with(lol)
    feed.fetch_source(lol, s)
    assert lol.limited and lol.due > time.monotonic() + 20000      # the window's reset
    assert feed.limited and feed.limited_until == lol.due
    due = lol.due
    feed.ask_sooner()
    assert lol.due == due                                          # a poke doesn't break the wait
    ok = _Src("ok", floor=100)
    feed2, s2 = _feed_with(ok)
    feed2.fetch_source(ok, s2)
    ok.due = ok.last_try + 500
    feed2.ask_sooner()
    assert ok.due == pytest.approx(ok.last_try + 100)              # not sooner than its floor
