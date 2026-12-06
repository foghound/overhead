"""Stardates for the LCARS clock.

TNG, DS9 and Voyager count 1000 stardate units a year, starting from 0 in
2323 (2364, TNG's first season, is 41xxx; DS9 runs 46379.1 to 52861.3 over
2369-2375). Here each real year lines up with a TNG-era one, 2026 with
2364, so today reads like the shows: 41xxx in 2026, 42xxx in 2027, still
under Picard's 78xxx until about 2063.

The year is the sun's (the tropical year, 365.24219 days), counted from the
March equinox: .000 falls on the equinox, about .254 on the June solstice,
.510 the September equinox and .756 the December solstice (the seasons
aren't quite equal). One unit is about 8.8 hours, so the tenths tick about
every 53 minutes.
"""

import datetime

TROPICAL_YEAR_DAYS = 365.24219
# the March equinox of 2000; later ones follow every tropical year
EQUINOX_2000 = datetime.datetime(2000, 3, 20, 7, 35, tzinfo=datetime.timezone.utc)
SHOW_YEAR_OFFSET = 1985      # real year + 1985 - 2323 ... 2026 -> 41xxx (TNG season 1)


def stardate(when):
    """Stardate for a datetime (naive means local time)."""
    if when.tzinfo is None:
        when = when.astimezone()
    days = (when - EQUINOX_2000).total_seconds() / 86400
    return 1000 * (2000 - SHOW_YEAR_OFFSET + days / TROPICAL_YEAR_DAYS)


def stardate_text(when):
    """"SD 41761.4"; the tenths are cut, not rounded, like a clock."""
    sd = stardate(when)
    return f"SD {int(sd * 10) / 10:.1f}"
