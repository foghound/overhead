"""Picks the greeting: birthday, then holiday, then time of day."""

import datetime as dt

try:  # optional; works offline
    import holidays as _holidays
except ImportError:  # pragma: no cover
    _holidays = None

try:
    from dateutil.easter import easter as _easter
except ImportError:  # pragma: no cover
    _easter = None

# Official holiday names (from the `holidays` package) we greet for.
# Anything not listed falls through to the time-of-day greeting.
HOLIDAY_GREETINGS = {
    "New Year's Day": "HAPPY NEW YEAR",
    "Independence Day": "HAPPY 4TH OF JULY",
    "Thanksgiving": "HAPPY THANKSGIVING",
    "Thanksgiving Day": "HAPPY THANKSGIVING",
    "Christmas Day": "MERRY CHRISTMAS",
    "Veterans Day": "HAPPY VETERANS DAY",
    "Labor Day": "HAPPY LABOR DAY",
}


def _nth_weekday(year, month, weekday, n):
    d = dt.date(year, month, 1)
    d += dt.timedelta(days=(weekday - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def custom_holidays(year):
    """Days the `holidays` package doesn't cover as public holidays."""
    out = {
        dt.date(year, 12, 24): "MERRY CHRISTMAS EVE",
        dt.date(year, 12, 31): "HAPPY NEW YEAR'S EVE",
        dt.date(year, 10, 31): "HAPPY HALLOWEEN",
        dt.date(year, 2, 14): "HAPPY VALENTINE'S DAY",
        dt.date(year, 3, 17): "HAPPY ST. PATRICK'S DAY",
        _nth_weekday(year, 6, 6, 3): "HAPPY FATHER'S DAY",   # third Sunday of June
    }
    if _easter is not None:
        out[_easter(year)] = "HAPPY EASTER"
    return out


def holiday_greeting(day, country="US"):
    custom = custom_holidays(day.year)
    if day in custom:
        return custom[day]
    if _holidays is None:
        return None
    try:
        cal = _holidays.country_holidays(country or "US", years=day.year)
    except Exception:
        return None
    name = cal.get(day)
    if not name:
        return None
    for part in str(name).split(";"):
        part = part.strip()
        if "observed" in part.lower():
            continue
        if part in HOLIDAY_GREETINGS:
            return HOLIDAY_GREETINGS[part]
    return None


def time_of_day_greeting(hour):
    if 4 <= hour < 12:
        return "GOOD MORNING"
    if 12 <= hour < 17:
        return "GOOD AFTERNOON"
    if 17 <= hour < 23:
        return "GOOD EVENING"
    return "UP LATE"


def parse_birthday(text):
    """'MM/DD' or 'MM-DD' -> (month, day) or None."""
    if not text:
        return None
    text = text.strip().replace("-", "/")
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


def pick_greeting(now, birthday="", country="US"):
    """Return (greeting, kind) where kind is birthday|holiday|time."""
    day = now.date()
    if is_birthday(day, birthday):
        return "HAPPY BIRTHDAY", "birthday"
    h = holiday_greeting(day, country)
    if h:
        return h, "holiday"
    return time_of_day_greeting(now.hour), "time"


def header_text(now, name="", birthday="", country="US", clock_ok=True):
    # without the real time, don't guess morning/evening, a birthday or a holiday
    greeting = pick_greeting(now, birthday, country)[0] if clock_ok else "HELLO"
    name = (name or "").strip().upper()
    return f"{greeting}, {name}" if name else greeting


def clock_text(now, fmt="24", clock_ok=True):
    """The time beside the greeting: "19:42" or "7:42 PM". Before the clock
    has synced (no Wi-Fi yet) it shows dashes rather than a wrong time."""
    if not clock_ok or now is None:
        return "--:--"
    if str(fmt) == "24":
        return f"{now:%H:%M}"
    h = now.hour % 12 or 12
    return f"{h}:{now:%M} {'AM' if now.hour < 12 else 'PM'}"
