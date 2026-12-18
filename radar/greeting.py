"""Picks the greeting for the hour.

A birthday has the day to itself, but for a couple of fun lines. Holidays and
the day's messages (Election Day, equality) get the even hours. Every other
hour follows a plan made for the whole day (_day_plan):
  time    one greeting in each block of the day, GOOD MORNING or a line
  fun     FUN_A_DAY of them, dealt from a shuffled deck (fewer on busy days)
  travel  one in the travel seasons
  hello   general hellos in the hours left over
so that the same kind seldom comes twice in a row. For an hour after an update
it says so instead.

Holidays can each be turned off on the phone page (setting "holidays":
{id: False}). The equality and Election Day messages, the travel-season
and after-update lines and the fun ones can't.

Every choice depends only on the date and the hour, so the greeting holds
still for the hour and changes on the hour.
"""

import datetime as dt
import functools
import hashlib
import logging
import random
import re
import warnings
from dataclasses import dataclass

try:  # optional; works offline
    import holidays as _holidays
except ImportError:  # pragma: no cover
    _holidays = None

try:
    from dateutil.easter import easter as _easter
except ImportError:  # pragma: no cover
    _easter = None

log = logging.getLogger(__name__)

# (id, name on the phone page, greeting), in calendar order. The greeting
# gets ", NAME" after it.
HOLIDAYS = [
    ("new_year", "NEW YEAR'S DAY", "HAPPY NEW YEAR"),
    ("lunar_new_year", "LUNAR NEW YEAR", "HAPPY LUNAR NEW YEAR"),
    ("valentines", "VALENTINE'S DAY", "HAPPY VALENTINE'S DAY"),
    ("ramadan", "RAMADAN", "RAMADAN MUBARAK"),
    ("holi", "HOLI", "HAPPY HOLI"),
    ("st_patricks", "ST. PATRICK'S DAY", "HAPPY ST. PATRICK'S DAY"),
    ("nowruz", "NOWRUZ", "HAPPY NOWRUZ"),
    ("eid_al_fitr", "EID AL-FITR", "EID MUBARAK"),
    ("passover", "PASSOVER", "HAPPY PASSOVER"),
    ("easter", "EASTER", "HAPPY EASTER"),
    ("vesak", "VESAK", "HAPPY VESAK"),
    ("mothers_day", "MOTHER'S DAY", "HAPPY MOTHER'S DAY"),
    ("eid_al_adha", "EID AL-ADHA", "EID MUBARAK"),
    ("fathers_day", "FATHER'S DAY", "HAPPY FATHER'S DAY"),
    ("independence", "4TH OF JULY", "HAPPY 4TH OF JULY"),
    ("labor_day", "LABOR DAY", "HAPPY LABOR DAY"),
    ("rosh_hashanah", "ROSH HASHANAH", "SHANAH TOVAH"),
    ("yom_kippur", "YOM KIPPUR", "G'MAR CHATIMAH TOVAH"),
    ("halloween", "HALLOWEEN", "HAPPY HALLOWEEN"),
    ("diwali", "DIWALI", "HAPPY DIWALI"),
    ("veterans", "VETERANS DAY", "HONORING VETERANS TODAY"),
    ("thanksgiving", "THANKSGIVING", "HAPPY THANKSGIVING"),
    ("hanukkah", "HANUKKAH", "HAPPY HANUKKAH"),
    ("christmas_eve", "CHRISTMAS EVE", "MERRY CHRISTMAS EVE"),
    ("christmas", "CHRISTMAS", "MERRY CHRISTMAS"),
    ("kwanzaa", "KWANZAA", "HAPPY KWANZAA"),
    ("new_years_eve", "NEW YEAR'S EVE", "HAPPY NEW YEAR'S EVE"),
]
HOLIDAY_IDS = [h[0] for h in HOLIDAYS]
HOLIDAY_TEXT = {h[0]: h[2] for h in HOLIDAYS}

# Public holidays, by their official name in the holiday country's calendar.
PUBLIC_NAMES = {
    "New Year's Day": "new_year",
    "Thanksgiving": "thanksgiving",
    "Thanksgiving Day": "thanksgiving",
    "Christmas Day": "christmas",
    "Veterans Day": "veterans",
    "Labor Day": "labor_day",
}

# Holidays on other calendars (Hebrew, Islamic, Chinese, Hindu, Buddhist,
# Persian), dated by the `holidays` package from a country that observes them:
# id -> (country, categories, official name, every day or only the first).
# Islamic dates are estimates: the month starts when the new moon is seen,
# so a day either way is possible.
WORLD = {
    "ramadan": ("MV", None, "First Day of Ramadan", "month"),   # to the day before Eid
    "lunar_new_year": ("SG", None, "Chinese New Year", "first"),
    "holi": ("IN", None, "Holi", "first"),
    "nowruz": ("IR", None, "Nowruz", "first"),
    "eid_al_fitr": ("TR", None, "Eid al-Fitr", "first"),
    "passover": ("IL", None, "Pesach", "first"),
    "vesak": ("SG", None, "Vesak Day", "first"),
    "eid_al_adha": ("TR", None, "Eid al-Adha", "first"),
    "rosh_hashanah": ("IL", None, "Rosh Hashanah", "all"),
    "yom_kippur": ("IL", None, "Yom Kippur", "all"),
    "diwali": ("IN", None, "Diwali", "first"),
    "hanukkah": ("IL", ("school",), "Hanukkah", "all"),   # all eight days
}

# Long holidays get several greetings, taking turns through the day.
# {day} is which day of the holiday it is.
LONG = {
    "hanukkah": ("HAPPY HANUKKAH, {name}", "CHAG SAMEACH, {name}", "DAY {day} OF HANUKKAH",
                 "HAPPY FESTIVAL OF LIGHTS", "SPIN THE DREIDEL!", "PASS THE LATKES!"),
    # no day count for Ramadan: its start is an estimate (moon sighting), and
    # communities can begin a day apart
    "ramadan": ("RAMADAN MUBARAK, {name}", "RAMADAN KAREEM, {name}",
                "WISHING YOU A BLESSED RAMADAN"),
}

# Days with their own messages; these can't be turned off.
EQUALITY = ("STAND UP FOR EQUALITY IN YOUR COMMUNITY!", "SUPPORT MARGINALIZED CREATORS!")
VOTE = ("DON'T FORGET TO VOTE!", "MAKE YOUR VOICE HEARD, {name}!", "I VOTED!")
TRAVEL = "NOW WITH MORE AIRPLANES!"
UPDATED = "NOW WITH FEWER BUGS!"
UPDATED_FOR = dt.timedelta(hours=1)
FUN = (
    "MOSTLY BUG FREE!",
    "100% WALNUT FREE!",
    "BEAM ME UP!",
    "0% SUGAR!",
    "FAT-FREE!",
    "MY MOM SAID THIS IS NEAT!",
    "PLEASE DON'T FEED THE AIRPLANES!",
    "HAVE YOU TRIED TURNING IT OFF AND ON AGAIN?",
    "GROUND CONTROL TO MAJOR {name}",
    "THERE'S A SNAKE IN MY CODE!",
    "SUPPORT YOUR LOCAL DEV!",
    "AWESOME!",
    "SPECTACULAR!",
    "TOTALLY RAD!",
    "MESSAGE LOADING. . .",
    "NOW WITH FEWER KLINGONS!",
    "NOW WITH MORE VULCANS!",
    "DON'T BLAME THE ENGINEER!",
    "DON'T BLAME THE DEVELOPER!",
    "HOME-COOKED CODE!",
)
AWAKE = range(6, 23)      # fun and travel lines keep to these hours
FUN_A_DAY = 4
FUN_ON_BUSY_DAYS = 2      # birthdays, holidays, Election Day and equality days
HELLOS = (
    "HELLO, {name}",
    "HI THERE, {name}",
    "WELCOME ABOARD, {name}",
    "HAPPY {weekday}, {name}",
    "ALL SYSTEMS GO, {name}",
    "THIS IS YOUR CAPTAIN SPEAKING",
)
# Lines for the time of day: (first hour, hours, lines). Each block gets one
# hour a day: one of these, or the plain GOOD MORNING and so on.
TIME_LINES = (
    (4, 3, ("RISE AND SHINE, {name}", "THE EARLY BIRD GETS THE RUNWAY", "BEAT THE SUN UP, {name}?",
            "FIRST FLIGHTS ARE ROLLING OUT")),
    (7, 5, ("CLEARED FOR TAKEOFF, {name}", "TRAY TABLES UP", "NOW BOARDING: TODAY")),
    (12, 2, ("LUNCH IS NOW BEING SERVED",)),
    (14, 3, ("NOW AT CRUISING ALTITUDE", "TIME FOR A SNACK CART", "HALFWAY THERE, {name}",
             "STRETCH YOUR LEGS, {name}")),
    (17, 4, ("WELCOME HOME, {name}", "BEGINNING OUR DESCENT INTO EVENING",
             "YOU'VE ARRIVED AT YOUR EVENING", "SIT BACK AND RELAX, {name}")),
    (21, 2, ("CABIN LIGHTS ARE DIMMED", "PREPARE FOR LANDING IN BED",
             "TIME TO POWER DOWN, {name}?")),
    (23, 5, ("ON THE RED-EYE, {name}?", "NIGHT SHIFT, {name}?", "STILL UP?",
             "THE TOWER'S STILL AWAKE TOO")),      # past midnight
)
PLAIN_ODDS = 2            # the plain one about 1 time in 2
# kinds a line about a plane or the weather may interrupt (flyover.py, skywords.py):
# not the equality and Election Day messages, or the after-update line
INTERRUPTIBLE = {"time", "hello", "fun", "travel", "holiday", "birthday"}


@dataclass(frozen=True)
class Greeting:
    text: str      # with the name, if this kind takes one
    short: str     # without the name (when the full one doesn't fit)
    kind: str      # birthday | update | holiday | special | travel | fun | hello | time


def _nth_weekday(year, month, weekday, n):
    d = dt.date(year, month, 1)
    d += dt.timedelta(days=(weekday - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def _last_weekday(year, month, weekday):
    nxt = dt.date(year + month // 12, month % 12 + 1, 1)
    d = nxt - dt.timedelta(days=1)
    return d - dt.timedelta(days=(d.weekday() - weekday) % 7)


def _western_easter(year):
    """Easter Sunday (Gregorian), so these don't need the dateutil package."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    return dt.date(year, month, (h + l - 7 * m + 114) % 31 + 1)


# Mother's and Father's Day by country. A rule is ("sun", month, n): the nth
# Sunday (-1: the last); ("date", month, day); or ("easter", days after Easter).
# A country not listed gets the US days.
_SUN = 6
MOTHERS_DAY = {
    "US": ("sun", 5, 2),
    **{cc: ("easter", -21) for cc in ("GB", "IE")},     # Mothering Sunday
    **{cc: ("sun", 5, 1) for cc in ("ES", "PT", "HU", "LT", "RO")},
    **{cc: ("sun", 5, -1) for cc in ("SE", "DO")},
    "FR": "fr",                                          # last Sunday of May, or June after Pentecost
    "NO": ("sun", 2, 2),
    "RU": ("sun", 11, -1),
    "AR": ("sun", 10, 3),
    **{cc: ("date", 5, 10) for cc in ("MX", "GT", "SV")},
    "PL": ("date", 5, 26),
    "TH": ("date", 8, 12),
    "KR": ("date", 5, 8),                                # Parents' Day
    "ID": ("date", 12, 22),
    "CR": ("date", 8, 15),
    "PA": ("date", 12, 8),
    **{cc: ("date", 3, 21) for cc in ("EG", "JO", "LB", "SY", "IQ", "AE", "SA", "QA",
                                      "KW", "BH", "OM", "PS", "SD", "YE")},
}
FATHERS_DAY = {
    "US": ("sun", 6, 3),
    **{cc: ("sun", 9, 1) for cc in ("AU", "NZ", "PG", "FJ")},
    **{cc: ("sun", 11, 2) for cc in ("NO", "SE", "FI", "EE", "IS")},
    **{cc: ("date", 3, 19) for cc in ("IT", "ES", "PT", "HR", "BO", "HN")},
    **{cc: ("sun", 6, 2) for cc in ("AT", "BE", "PY")},
    "DE": ("easter", 39),                                # Ascension Day
    "CH": ("sun", 6, 1),
    "LT": ("sun", 6, 1),
    "DK": ("date", 6, 5),
    "BR": ("sun", 8, 2),
    "RU": ("sun", 10, 3),
    "UA": ("sun", 9, 3),
    "LV": ("sun", 9, 2),
    "RO": ("sun", 5, 2),
    "UY": ("sun", 7, 2),
    "DO": ("sun", 7, -1),
    "PL": ("date", 6, 23),
    "NI": ("date", 6, 23),
    **{cc: ("date", 6, 17) for cc in ("SV", "GT")},
    "TW": ("date", 8, 8),
    "TH": ("date", 12, 5),
    "KR": ("date", 5, 8),                                # Parents' Day
    "ID": ("date", 11, 12),
    **{cc: ("date", 6, 21) for cc in ("EG", "JO", "LB", "SY", "AE")},
}


def _family_day(rules, year, country):
    rule = rules.get((country or "US").upper(), rules["US"])
    if rule == "fr":
        d = _last_weekday(year, 5, _SUN)
        return d + dt.timedelta(weeks=1) if d == _western_easter(year) + dt.timedelta(days=49) \
            else d
    kind, a, b = (rule + (None,))[:3]
    if kind == "easter":
        return _western_easter(year) + dt.timedelta(days=a)
    if kind == "date":
        return dt.date(year, a, b)
    return _last_weekday(year, a, _SUN) if b == -1 else _nth_weekday(year, a, _SUN, b)


def mothers_day(year, country="US"):
    return _family_day(MOTHERS_DAY, year, country)


def fathers_day(year, country="US"):
    return _family_day(FATHERS_DAY, year, country)


def thanksgiving(year):
    return _nth_weekday(year, 11, 3, 4)          # fourth Thursday of November


def election_day(year):
    """US: the Tuesday after the first Monday in November."""
    return _nth_weekday(year, 11, 0, 1) + dt.timedelta(days=1)


@functools.lru_cache(maxsize=64)
def _calendar(country, year, categories=None):
    kw = {"years": year}
    if categories:
        kw["categories"] = categories
    with warnings.catch_warnings():     # "only available from 2001 to 2035": then it's skipped
        warnings.simplefilter("ignore")
        try:
            return _holidays.country_holidays(country, language="en_US", **kw)
        except TypeError:            # an older `holidays` without `language`
            return _holidays.country_holidays(country, **kw)


def _named(cal, name):
    """Dates whose holiday names include `name` (also '... (estimated)', but
    not '... (observed)')."""
    out = []
    for d, names in cal.items():
        if name in (re.sub(r"\s*\(estimated\)$", "", n.strip()) for n in str(names).split(";")):
            out.append(d)
    return sorted(out)


def _runs(dates):
    """Consecutive days grouped: [[d1, d2, ...], ...]."""
    runs = []
    for d in sorted(set(dates)):
        if runs and d - runs[-1][-1] == dt.timedelta(days=1):
            runs[-1].append(d)
        else:
            runs.append([d])
    return runs


def _world_runs(hid, year):
    """The holiday's runs of days that touch `year` (looking at the years
    either side too, so Hanukkah over New Year's still counts its days)."""
    cc, cats, name, which = WORLD[hid]
    dates = []
    for y in (year - 1, year, year + 1):
        dates += _named(_calendar(cc, y, cats), name)
    if which == "month":            # Ramadan: from its first day to the day before Eid
        eids = [r[0] for r in _world_runs("eid_al_fitr", year)] + \
               [r[0] for r in _world_runs("eid_al_fitr", year + 1)]
        runs = []
        for start in sorted(set(dates)):
            end = min((e for e in eids if e > start), default=None)
            if end is None or (end - start).days > 30:
                end = start + dt.timedelta(days=30)      # no Eid found: a month
            runs.append([start + dt.timedelta(days=i) for i in range((end - start).days)])
    else:
        runs = _runs(dates)
        if which == "first":
            runs = [r[:1] for r in runs]
    return [r for r in runs if any(d.year == year for d in r)]


@functools.lru_cache(maxsize=8)
def _year(year, country="US"):
    """({date: [holiday ids]}, {(date, id): day of the holiday}) for one year."""
    out, nums = {}, {}

    def add(day, hid, n=1):
        if day.year != year:
            return
        out.setdefault(day, [])
        if hid not in out[day]:
            out[day].append(hid)
        nums[(day, hid)] = n

    add(dt.date(year, 2, 14), "valentines")
    add(dt.date(year, 3, 17), "st_patricks")
    add(mothers_day(year, country), "mothers_day")       # US: second Sunday of May
    add(fathers_day(year, country), "fathers_day")       # US: third Sunday of June
    add(dt.date(year, 10, 31), "halloween")
    add(dt.date(year, 12, 24), "christmas_eve")
    add(dt.date(year, 12, 26), "kwanzaa")
    add(dt.date(year, 12, 31), "new_years_eve")
    if _easter is not None:
        add(_easter(year), "easter")
    public = False
    if _holidays is not None:
        try:
            for d, names in _calendar(country or "US", year).items():
                for n in str(names).split(";"):
                    n = n.strip()
                    if n in PUBLIC_NAMES:
                        add(d, PUBLIC_NAMES[n])
                    elif n == "Independence Day" and (country or "US") == "US":
                        add(d, "independence")
            public = True
        except Exception as e:      # e.g. a country code it doesn't know
            log.warning("no public holidays for %r in %d: %s", country, year, e)
    if not public:                  # keep at least the fixed-date ones
        add(dt.date(year, 1, 1), "new_year")
        add(dt.date(year, 12, 25), "christmas")
    if _holidays is None:
        return out, nums
    for hid in WORLD:
        try:
            runs = _world_runs(hid, year)
        except Exception:
            continue                 # this `holidays` doesn't know it: skip, don't guess
        for run in runs:
            for i, d in enumerate(run):
                add(d, hid, i + 1)
    return out, nums


def holiday_dates(year, country="US"):
    """{date: [holiday ids]} for one year."""
    return _year(year, country or "US")[0]


def holiday_day(day, hid, country="US"):
    """Which day of the holiday `day` is (1 = the first)."""
    return _year(day.year, country or "US")[1].get((day, hid), 1)


# States that vote statewide on Election Day in odd years too. Every other
# state (and DC) only does in even years; local-only races aren't counted.
#   VA, NJ: governor or legislature every odd year
#   PA: statewide judges every odd year
#   KY, MS: governor in the year before a presidential one (2027, 2031...)
ODD_YEAR_STATES = {"VA", "NJ", "PA"}
GOVERNOR_YEAR_STATES = {"KY", "MS"}


def votes_on(year, state=""):
    """Is there a statewide general election on Election Day this year? With
    no state known (an address saved before states were), even years only."""
    if year % 2 == 0:
        return True
    state = (state or "").upper()
    return state in ODD_YEAR_STATES or (state in GOVERNOR_YEAR_STATES and year % 4 == 3)


def special_messages(day, country="US", state=""):
    """The day's own messages (not switchable): equality days and Election Day."""
    us = (country or "US") == "US"
    y = day.year
    if day in (dt.date(y, 2, 1), dt.date(y, 6, 1)):
        return EQUALITY
    if us and day in (_nth_weekday(y, 1, 0, 3), dt.date(y, 6, 19)):   # MLK Day, Juneteenth
        return EQUALITY
    if us and day == election_day(y) and votes_on(y, state):
        return VOTE
    return ()


def travel_season(day):
    """Thanksgiving to New Year's Eve, and the summer."""
    return thanksgiving(day.year) <= day <= dt.date(day.year, 12, 31) or 6 <= day.month <= 8


def _roll(day, hour, salt):
    """A number fixed for this date, hour and purpose: 'random' but steady."""
    h = hashlib.sha256(f"{day.isoformat()}|{hour}|{salt}".encode()).digest()
    return int.from_bytes(h[:4], "big")


def time_of_day_greeting(hour):
    if 4 <= hour < 12:
        return "GOOD MORNING"
    if 12 <= hour < 17:
        return "GOOD AFTERNOON"
    if 17 <= hour < 23:
        return "GOOD EVENING"
    return "UP LATE"


@functools.lru_cache(maxsize=32)
def _time_slots(day, busy, busy_next):
    """{hour: text} for the blocks that start on `day`; past midnight the hours
    go on from 24. On a busy day the even hours are taken."""
    out, last = {}, None
    for start, hours, lines in TIME_LINES:
        free = [h for h in range(start, start + hours)
                if h % 2 or not (busy if h < 24 else busy_next)]
        # not right after the last one, nor right before tomorrow's first
        apart = [h for h in free if h - 1 != last and h != 27]
        free = apart or free
        last = free[_roll(day, start, "time hour") % len(free)]
        if _roll(day, start, "plain") % PLAIN_ODDS == 0:
            out[last] = time_of_day_greeting(last % 24) + ", {name}"
        else:
            out[last] = lines[_roll(day, start, "time line") % len(lines)]
    return out


def fun_line(n):
    """The nth fun line ever. Each pass through FUN is shuffled, in two halves
    that stay the same, so a line is never back soon after the last pass."""
    deck, i = divmod(n, len(FUN))
    rng = random.Random(f"fun {deck}")
    first, second = list(FUN[::2]), list(FUN[1::2])
    rng.shuffle(first)
    rng.shuffle(second)
    return (first + second)[i]


def _fun_hours(day, hours, count):
    """{hour: text} for the first `count` of `hours`, in the day's order."""
    return {h: fun_line(day.toordinal() * FUN_A_DAY + i)
            for i, h in enumerate(sorted(hours[:count]))}


@functools.lru_cache(maxsize=32)
def _birthday_fun(day):
    """{hour: text}: the fun lines on a birthday."""
    first = AWAKE[0] + 1 + _roll(day, 0, "birthday") % 7        # 7 to 13
    return _fun_hours(day, [first, first + 2 + _roll(day, 1, "birthday") % 7],
                      FUN_ON_BUSY_DAYS)


@functools.lru_cache(maxsize=32)
def _day_plan(day, busy_before, busy, busy_after):
    """[(kind, text)] for each hour. busy: a day with holidays or messages of
    its own, which take the even hours (then those are None)."""
    plan = [None] * 24
    for h, text in _time_slots(day, busy, busy_after).items():
        if h < 24:
            plan[h] = ("time", text)
    for h, text in _time_slots(day - dt.timedelta(days=1), busy_before, busy).items():
        if h >= 24:
            plan[h - 24] = ("time", text)
    open_hours = [h for h in range(24) if plan[h] is None and (h % 2 or not busy)]
    awake = [h for h in open_hours if h in AWAKE]
    fun = FUN_ON_BUSY_DAYS if busy else FUN_A_DAY
    travel = 1 if travel_season(day) and not busy else 0

    # deal the hours a number of ways and keep the one with the fewest
    # neighbours of the same kind
    rng, best = random.Random(f"plan {day.isoformat()}"), None
    for _ in range(100):
        rng.shuffle(awake)
        kinds = [p and p[0] for p in plan]
        for h in open_hours:
            kinds[h] = "hello"
        for i, h in enumerate(awake[:fun + travel]):
            kinds[h] = "fun" if i < fun else "travel"
        same = sum(kinds[h] == kinds[h + 1] for h in AWAKE[:-1])
        if best is None or same < best[0]:
            best = (same, list(awake))
        if same == 0:
            break
    awake = best[1]
    for h, text in _fun_hours(day, awake, fun).items():
        plan[h] = ("fun", text)
    for h in awake[fun:fun + travel]:
        plan[h] = ("travel", TRAVEL)
    weekday = day.strftime("%A").upper()
    n = _roll(day, 0, "hello")
    for h in open_hours:
        if plan[h] is None:
            n += 1
            plan[h] = ("hello", HELLOS[n % len(HELLOS)].replace("{weekday}", weekday))
    return plan


def _with_name(text, name):
    return f"{text}, {name}" if name else text


def _message(text, name):
    """A message that may have {name} in it."""
    if "{name}" not in text:
        return text, text
    short = text.replace(", {name}", "").replace(" {name}", "").replace("{name}", "")
    return (text.format(name=name) if name else short), short


def pick(now, name="", birthday="", country="US", holidays_on=None, updated_at=None,
         surprises=True, state=""):
    """The greeting for this hour. holidays_on: {id: False} turns holidays off.
    updated_at: when this version was first started after an update.
    state: the home address's state ("VA"), for Election Day in odd years.
    surprises: False is just birthdays, holidays, messages and GOOD MORNING
    and so on, for the setup screen and tests."""
    name = (name or "").strip().upper()
    day, hour = now.date(), now.hour
    if is_birthday(day, birthday):
        if surprises and hour in _birthday_fun(day):
            return _fun(_birthday_fun(day)[hour], name)
        return Greeting(_with_name("HAPPY BIRTHDAY", name), "HAPPY BIRTHDAY", "birthday")

    def messages(d):
        on = holidays_on or {}
        return [("holiday", hid) for hid in holiday_dates(d.year, country or "US").get(d, [])
                if on.get(hid, True)] + [("special", m) for m in special_messages(d, country, state)]
    todays = messages(day)
    if todays and hour % 2 == 0:
        turn = hour // 2
        kind, what = todays[turn % len(todays)]   # several: take turns
        if kind == "holiday" and what in LONG:
            n = holiday_day(day, what, country)
            texts = LONG[what]
            # its own turns go through its greetings, starting somewhere new each day
            text = texts[(turn // len(todays) + n - 1) % len(texts)].replace("{day}", str(n))
            full, short = _message(text, name)
            return Greeting(full, short, kind)
        if kind == "holiday":
            text = HOLIDAY_TEXT[what]
            return Greeting(_with_name(text, name), text, kind)
        full, short = _message(what, name)
        return Greeting(full, short, kind)
    # just updated: says so for an hour, but a holiday or special message comes first
    if updated_at is not None and dt.timedelta(0) <= now - updated_at < UPDATED_FOR:
        return Greeting(UPDATED, UPDATED, "update")
    if not surprises:
        text = time_of_day_greeting(hour)
        return Greeting(_with_name(text, name), text, "time")
    one = dt.timedelta(days=1)
    kind, text = _day_plan(day, bool(messages(day - one)), bool(todays),
                           bool(messages(day + one)))[hour]
    if kind == "fun":
        return _fun(text, name)
    full, short = _message(text, name)
    return Greeting(full, short, kind)


def _fun(text, name):
    # with no name set, Major Tom
    return Greeting(text.replace("{name}", name or "TOM"), text.replace("{name}", "TOM"), "fun")


def pick_greeting(now, birthday="", country="US", **kw):
    """(greeting without a name, kind)."""
    g = pick(now, "", birthday, country, **kw)
    return g.text, g.kind


def header_parts(now, name="", birthday="", country="US", clock_ok=True, **kw):
    """(full greeting, the same without the name) for the top of the screen."""
    # without the real time, don't guess morning/evening, a birthday or a holiday
    if not clock_ok:
        name = (name or "").strip().upper()
        return _with_name("HELLO", name), "HELLO"
    g = pick(now, name, birthday, country, **kw)
    return g.text, g.short


def header_text(now, name="", birthday="", country="US", clock_ok=True, **kw):
    return header_parts(now, name, birthday, country, clock_ok, **kw)[0]


def holiday_greeting(day, country="US"):
    """The first holiday greeting for a day, or None (all holidays on)."""
    ids = holiday_dates(day.year, country or "US").get(day, [])
    return HOLIDAY_TEXT[ids[0]] if ids else None


def parse_birthday(text):
    """'MM/DD', 'MM-DD' or 'MMDD' -> (month, day) or None."""
    if not text:
        return None
    text = text.strip().replace("-", "/")
    if len(text) == 4 and text.isdigit():   # a phone's number pad has no slash
        text = f"{text[:2]}/{text[2:]}"
    try:
        m, d = (int(x) for x in text.split("/")[:2])
        dt.date(2000, m, d)  # leap year, so 02/29 is allowed
        return m, d
    except (ValueError, TypeError):
        return None


def is_birthday(day, birthday):
    md = parse_birthday(birthday)
    if not md:
        return False
    m, d = md
    if (m, d) == (2, 29) and not _is_leap(day.year):
        return (day.month, day.day) == (2, 28)
    return (day.month, day.day) == (m, d)


def _is_leap(y):
    return y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)


def clock_text(now, fmt="24", clock_ok=True):
    """The time beside the greeting: "19:42" or "7:42 PM". Before the clock
    has synced (no Wi-Fi yet) it shows dashes rather than a wrong time."""
    if not clock_ok or now is None:
        return "--:--"
    if str(fmt) == "24":
        return f"{now:%H:%M}"
    h = now.hour % 12 or 12
    return f"{h}:{now:%M} {'AM' if now.hour < 12 else 'PM'}"
