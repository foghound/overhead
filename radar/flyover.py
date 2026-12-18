"""Greetings about a plane passing overhead: "LOOK UP! UNITED AIRLINES AT 8100 FT",
or taking off from an airport on the radar: "DUPAGE TRAFFIC SAYS HELLO!".

One shows for SHOW_S in place of the usual greeting, then none for
COOLDOWN_S however busy the sky is, and the same plane or airport isn't picked
again for REPEAT_S. The equality and Election Day messages and the
after-update line are never interrupted (greeting.INTERRUPTIBLE).
"""

import math
import random

from . import units as U
from .data.aircraft import AIRLINE_CALLSIGN
from .data.board import gap_nm, short_code
from .data.routes import short_airport_name
from .greeting import time_of_day_greeting
from .model import CLIMB_FPM

OVERHEAD_NM = 5.0       # this close to home counts as overhead
WAVE_FT = 10000         # low enough to wave at
TAKEOFF_NM = 4.0        # climbing this close to an airport,
TAKEOFF_FT = 3000       # and no higher than this above it: just took off
SHOW_S = 30
COOLDOWN_S = 10 * 60    # from the end of one to the start of the next
REPEAT_S = 60 * 60
ROUTE_WAIT_S = 10       # give the route lookup this long, then go without


def approaching(track):
    """Is it flying toward home (rather than away)?"""
    if track.ac.track is None:
        return False
    return math.cos(math.radians(track.ac.track - track.bearing)) < 0


def leaving(track, dist, bearing):
    """Is it flying away from the airport at (dist, bearing) from home? Right
    over the field any direction will do: it may still be above the runway."""
    if gap_nm(track.dist, track.bearing, dist, bearing) < 1.0:
        return True
    if track.ac.track is None:
        return False
    tb, ab, hdg = (math.radians(a) for a in (track.bearing, bearing, track.ac.track))
    east = track.dist * math.sin(tb) - dist * math.sin(ab)
    north = track.dist * math.cos(tb) - dist * math.cos(ab)
    return east * math.sin(hdg) + north * math.cos(hdg) > 0


def takeoffs(tracks, airports, info):
    """[(Airport, track)] for planes that look like they just took off: low,
    climbing and heading away from the nearest airport on the radar.
    airports: [(code, size, dist, bearing)]; info(code) -> Airport or None."""
    out = []
    if not airports:
        return out
    for t in tracks:
        ac = t.ac
        if (ac.on_ground or ac.alt is None or (ac.vrate or 0) <= CLIMB_FPM
                or t.kind in ("rotor", "ground")):
            continue
        gap, (code, _, dist, bearing) = min(
            ((gap_nm(t.dist, t.bearing, a[2], a[3]), a) for a in airports), key=lambda g: g[0])
        if gap > TAKEOFF_NM or not leaving(t, dist, bearing):
            continue
        airport = info(code)
        if airport is not None and ac.alt - (airport.elev or 0) <= TAKEOFF_FT:
            out.append((airport, t))
    return out


def airport_message(airport, hour, rng):
    """(full, short): the airport's name, or its code when that doesn't fit."""
    hellos = ["HELLO", "HI"]
    usual = time_of_day_greeting(hour)
    if usual.startswith("GOOD "):       # not UP LATE
        hellos.append(usual)
    says = f"TRAFFIC SAYS {rng.choice(hellos)}!"
    return f"{short_airport_name(airport.name) or airport.code} {says}", f"{airport.code} {says}"


def messages(track, route, hour, units):
    """Every greeting that fits this plane now: [(id, full, short)]. The short
    one is for when the full one doesn't fit the screen."""
    ac = track.ac
    out = []
    flight = ac.callsign or ac.reg
    if flight:
        out.append(("hello", f"{flight} SAYS HELLO!"))
        if 3 <= hour < 8:
            out.append(("early", f"UP EARLY? SO IS {flight}."))
        elif hour >= 20 or hour < 3:
            out.append(("late", f"UP LATE? SO IS {flight}."))
    if ac.alt is not None and ac.alt <= WAVE_FT:
        out.append(("wave", "WAVE, THEY MIGHT SEE YOU."))
    out = [(key, text, text) for key, text in out]
    if route is not None:
        if route.airline and ac.alt is not None:
            alt = U.altitude(ac.alt, units)
            out.append(("look", f"LOOK UP! {route.airline.upper()} AT {alt}.",
                        f"LOOK UP! {flight} AT {alt}."))
        origin, dest = short_code(route.origin), short_code(route.dest)
        if "---" not in (origin, dest) and approaching(track):
            text = f"INBOUND: {origin} → {dest}"
            out.append(("inbound", text, text))
        if dest != "---":
            city = (route.dest.city or dest).upper()
            out.append(("dest", f"THAT ONE'S GOING TO {city}. JEALOUS?",
                        f"GOING TO {dest}. JEALOUS?"))
    return out


class Interlude:
    """A greeting that shows for SHOW_S now and then, with a cooldown after it.
    Times are time.monotonic() seconds."""

    def __init__(self, cooldown=COOLDOWN_S, repeat=REPEAT_S, rng=None):
        self.cooldown, self.repeat = cooldown, repeat
        self.rng = rng or random.Random()
        self._shown = None        # (full, short) on screen now
        self._until = 0.0
        self._next = 0.0          # no new one before this
        self._greeted = {}        # plane hex or "airport ORD", or a weather line's id -> when

    def run(self, now, tracks, pick):
        """(full, short) to show now, or None for the usual greeting.
        pick() chooses the next one; it's only called when one may start."""
        if any(t.ac.is_emergency for t in tracks):
            self._shown = None    # not the time for jokes
            return None
        if self._shown and now < self._until:
            return self._shown
        self._shown = None
        if now < self._next:
            return None
        self._greeted = {h: at for h, at in self._greeted.items() if now - at < self.repeat}
        self._shown = pick()
        if self._shown:
            self._until = now + SHOW_S
            self._next = self._until + self.cooldown
        return self._shown


class Flyover(Interlude):
    """Picks the plane and the words."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self._wait_since = None   # waiting for a route since
        self._last = None         # id of the last message, so it doesn't repeat

    def update(self, now, hour, tracks, routes, units, airports=(), airport_info=None):
        """(full, short) to show now, or None for the usual greeting.
        airports, airport_info: the ones on the radar, see takeoffs()."""
        return self.run(now, tracks, lambda: self._pick(
            now, hour, tracks, routes, units, airports, airport_info))

    def _pick(self, now, hour, tracks, routes, units, airports, airport_info):
        # next to a busy airport both kinds always fit, so they take turns
        kinds = [lambda: self._airport(now, hour, tracks, airports, airport_info),
                 lambda: self._overhead(now, hour, tracks, routes, units)]
        for kind in reversed(kinds) if self._last == "airport" else kinds:
            shown = kind()
            if shown:
                self._wait_since = None
                return shown
        return None

    def _airport(self, now, hour, tracks, airports, info):
        for airport, t in takeoffs(tracks, airports, info):
            key = f"airport {airport.code}"
            if key not in self._greeted:
                self._greeted[key] = self._greeted[t.hex] = now
                self._last = "airport"
                return airport_message(airport, hour, self.rng)
        return None

    def _overhead(self, now, hour, tracks, routes, units):
        near = [t for t in tracks if t.dist <= OVERHEAD_NM and not t.ac.on_ground
                and t.kind != "ground" and t.hex not in self._greeted]
        for t in sorted(near, key=lambda t: t.dist):
            route = None
            if AIRLINE_CALLSIGN.match(t.ac.callsign or ""):   # others have no known route
                status, route = routes.get(t.ac.callsign, urgent=False)
                if status == "pending":
                    if self._wait_since is None:
                        self._wait_since = now
                    if now - self._wait_since < ROUTE_WAIT_S:
                        return None
            options = messages(t, route, hour, units)
            if not options:
                continue
            fresh = [m for m in options if m[0] != self._last] or options
            self._last, full, short = self.rng.choice(fresh)
            self._greeted[t.hex] = now
            return full, short
        self._wait_since = None
        return None
