"""Greetings about the weather, on the weather screen only: "DON'T FORGET AN
UMBRELLA!", "DE-ICERS ON DUTY.".

They come and go like the ones about planes (flyover.Interlude): one shows for
SHOW_S, then none for COOLDOWN_S, and the same line waits REPEAT_S.
"""

import math

from .flyover import Interlude

HOT = {"imperial": 85, "metric": 30}    # this warm or more counts as hot
RAIN_CHANCE = 50        # % in the 24 h forecast that calls for an umbrella
ON_RADAR = 0.002        # this much of the scope has echoes (less is usually noise)
OVERHEAD_NM = 1.0       # the circle around home that counts as overhead,
OVERHEAD_PART = 0.25    # and how much of it has echoes

CLEAR = {"CLEAR", "MAINLY CLR"}
CLOUDY = {"PTLY CLDY", "OVERCAST"}
WET = ("DRIZZLE", "RAIN", "SHOWERS", "SNOW", "TSTORM", "TSTM")


def coverage(radar, radius_nm):
    """The part (0..1) of a circle around home with precipitation in it."""
    n, mid = radar.size, (radar.size - 1) / 2
    r = max(1.0, min(n / 2, radius_nm * n / (2 * radar.range_nm)))
    wet = total = 0
    for row in range(n):
        dy = row - mid
        if abs(dy) > r:
            continue
        half = math.sqrt(r * r - dy * dy)
        a, b = math.ceil(mid - half), math.floor(mid + half) + 1
        total += b - a
        wet += (b - a) - radar.levels.count(0, row * n + a, row * n + b)
    return wet / total if total else 0.0


def nearest_flight(tracks):
    for t in sorted(tracks, key=lambda t: t.dist):
        if (t.ac.callsign or t.ac.reg) and not t.ac.on_ground and t.kind != "ground":
            return t.ac.callsign or t.ac.reg
    return None


def messages(cond, radar, tracks, name=""):
    """Every line that fits the weather now: [(id, full, short)]. cond or radar is
    None when there's no recent data; then nothing is said about it."""
    out = []

    def add(key, full, short=None):
        out.append((key, full, short or full))

    sky = cond.condition if cond else ""
    snow = "SNOW" in sky
    if sky in CLEAR and cond.is_day:
        add("flying", f"GREAT DAY FOR FLYING, {name}" if name else "GREAT DAY FOR FLYING",
            "GREAT DAY FOR FLYING")
        add("look", "WHO NEEDS ME WHEN YOU CAN JUST LOOK UP?")
        add("grass", "GREAT DAY TO TOUCH SOME GRASS!")
    if sky in CLOUDY:
        flight = nearest_flight(tracks)
        if flight:
            add("somewhere", f"{flight} IS UP THERE SOMEWHERE.")
    if sky == "OVERCAST":
        add("overcast", "OVERCAST. YOU'LL HAVE TO TRUST THE RADAR.")
    if sky.startswith(("TSTORM", "TSTM")):
        add("detour", "PLANES ARE TAKING THE LONG WAY.")
        add("bumpy", "BUMPY RIDE UP THERE. GLAD YOU'RE DOWN HERE.")
    if snow:
        add("deicers", "DE-ICERS ON DUTY.")
        if cond.temp is not None:
            high = "11,000 M" if cond.units == "metric" else "35,000 FT"
            add("colder", f"IT'S {round(cond.temp)}° OUT. COLDER AT {high}.")
        add("cocoa", "HOPE THE FLIGHT ATTENDANTS HAVE HOT COCOA!")
        add("brr", "BRRRRR")
    if cond and cond.temp is not None and cond.temp >= HOT.get(cond.units, HOT["imperial"]):
        add("hot", "HOT AIR RISES, AND SO DO PLANES")
    falling = any(w in sky for w in WET)
    if falling or (radar and coverage(radar, OVERHEAD_NM) >= OVERHEAD_PART):
        falling = True
        add("waterproof", "I'M NOT WATERPROOF!")
        add("windows", "HOPE YOUR WINDOWS AREN'T OPEN!")
    likely = cond and any((pop or 0) >= RAIN_CHANCE for _, _, pop in cond.forecast)
    if not snow and (falling or likely or (radar and coverage(radar, radar.range_nm) >= ON_RADAR)):
        add("umbrella", "DON'T FORGET AN UMBRELLA!")      # no use in the snow
    return out


class SkyWords(Interlude):
    def update(self, now, cond, radar, tracks, name=""):
        """(full, short) to show now, or None for the usual greeting."""
        return self.run(now, tracks, lambda: self._pick(now, cond, radar, tracks, name))

    def _pick(self, now, cond, radar, tracks, name):
        fresh = [m for m in messages(cond, radar, tracks, name) if m[0] not in self._greeted]
        if not fresh:
            return None
        key, full, short = self.rng.choice(fresh)
        self._greeted[key] = now
        return full, short
