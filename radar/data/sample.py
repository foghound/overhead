"""Demo data that recreates the mockup scene. Used with --demo, for
development away from the Pi and for screenshots."""

import math
import random
import threading
import time

from .aircraft import Aircraft, Snapshot
from .routes import Airport, Route
from .weather import Conditions, WxRadar

# (callsign, reg, type, cat, bearing, dist NM, alt ft, gs, track, vrate, squawk, military)
# Spread around the compass and out to 120 NM, so every range and both the
# arc and 360° views have traffic. The 7 within 30 NM are the mockup's planes.
TRAFFIC = [
    ("AAL1957", "N912AN", "A321", "A3", 28.0, 15.0, 12400, 312, 284, 1800, "2741", False),
    ("PAT21", "", "C12", "A2", 345.0, 7.0, 1200, 160, 30, 0, "4523", False),
    ("N512TX", "N512TX", "C172", "A1", 15.0, 3.0, 3500, 95, 200, 0, "1200", False),
    ("N88KD", "N88KD", "PA28", "A1", 318.0, 22.0, 6500, 110, 150, -400, "7700", False),
    ("BAW217", "G-CIVE", "B744", "A5", 46.0, 23.0, 19800, 420, 230, -1500, "2210", False),
    ("UAL622", "N37502", "B38M", "A3", 235.0, 12.0, 8100, 250, 120, -900, "3315", False),
    ("RCH304", "05-5140", "C17", "A5", 160.0, 24.0, 24000, 380, 60, 1200, "6201", True),
    ("SWA1423", "N8710M", "B38M", "A3", 80.0, 44.0, 31000, 455, 265, 0, "5122", False),
    ("SKW5521", "N231SY", "E75L", "A3", 190.0, 58.0, 9500, 290, 10, -1100, "4417", False),
    ("DAL88", "N502DN", "A359", "A5", 285.0, 70.0, 36000, 480, 95, 0, "3603", False),
    ("FDX1207", "N116FE", "B763", "A5", 10.0, 96.0, 33000, 460, 185, 0, "2034", False),
    ("JBU611", "N623JB", "A320", "A3", 330.0, 112.0, 37000, 470, 140, 0, "1546", False),
]

# The emergency comes and goes, so the demo shows the calm screens too:
# N88KD squawks 7700 for the first 30 s of every three minutes, its own code otherwise.
EMERGENCY_ON_S, EMERGENCY_EVERY_S = 30, 180
CALM_SQUAWK = {"N88KD": "4521"}


def emergency_on(t):
    """Is the sample emergency on, t seconds after the feed started?"""
    return t % EMERGENCY_EVERY_S < EMERGENCY_ON_S


def squawk_of(cs, sq, emergency):
    return sq if emergency or cs not in CALM_SQUAWK else CALM_SQUAWK[cs]


ROUTES = {
    "AAL1957": Route(Airport("KDCA", "DCA", "Ronald Reagan Washington National Airport", "Washington"),
                     Airport("KORD", "ORD", "Chicago O'Hare International Airport", "Chicago"),
                     "American Airlines"),
    "UAL622": Route(Airport("KDEN", "DEN", "Denver International Airport", "Denver"),
                    Airport("KBOS", "BOS", "Boston Logan International Airport", "Boston"),
                    "United Airlines"),
    "BAW217": Route(Airport("EGLL", "LHR", "London Heathrow Airport", "London"),
                    Airport("KIAD", "IAD", "Washington Dulles International Airport", "Washington")),
    # so the airport panel has INBOUND and OUTBOUND traffic at O'Hare and Midway
    "FDX1207": Route(Airport("KMEM", "MEM", "Memphis International Airport", "Memphis"),
                     Airport("KORD", "ORD", "Chicago O'Hare International Airport", "Chicago")),
    "JBU611": Route(Airport("KJFK", "JFK", "John F Kennedy International Airport", "New York"),
                    Airport("KORD", "ORD", "Chicago O'Hare International Airport", "Chicago")),
    "SKW5521": Route(Airport("KORD", "ORD", "Chicago O'Hare International Airport", "Chicago"),
                     Airport("KMSP", "MSP", "Minneapolis-St Paul International Airport",
                             "Minneapolis")),
    "SWA1423": Route(Airport("KMDW", "MDW", "Chicago Midway International Airport", "Chicago"),
                     Airport("KBWI", "BWI", "Baltimore/Washington International Airport",
                             "Baltimore")),
}


def make_aircraft(now=None, emergency=True):
    now = time.monotonic() if now is None else now
    out = []
    for i, (cs, reg, typ, cat, brg, dist, alt, gs, trk, vr, sq, mil) in enumerate(TRAFFIC):
        sq = squawk_of(cs, sq, emergency)
        out.append(Aircraft(hex=f"a{i:05x}", callsign=cs, reg=reg, type=typ, category=cat,
                            alt=alt, gs=gs, track=trk, vrate=vr, squawk=sq,
                            emergency="general" if sq == "7700" else "none", military=mil,
                            dist=dist, bearing=brg, fix_time=now))
    return out


class SampleFeed:
    """Stands in for AircraftFeed. Planes fly on; positions reset every few
    minutes so the scene stays close to the mockup. The emergency comes and
    goes (emergency_on); without `moving` (screenshots, tests) it stays on."""

    def __init__(self, store=None, moving=True):
        self.moving = moving
        self.version = 1
        self._start = time.monotonic()
        self._reset()

    def _emergency(self, now):
        return not self.moving or emergency_on(now - self._start)

    def _reset(self):
        self._t0 = time.monotonic()
        self.snapshot = Snapshot(tuple(make_aircraft(self._t0, self._emergency(self._t0))),
                                 self._t0, "", 0)

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="sample").start()

    def _run(self):
        while True:
            time.sleep(5)
            if not self.moving:
                continue
            if time.monotonic() - self._t0 > 240:
                self._reset()
            else:
                now = time.monotonic()
                emer = self._emergency(now)
                base = {r[0]: r[10] for r in TRAFFIC}
                acs = []
                for a in self.snapshot.aircraft:
                    d, b = a.position_at(now)
                    sq = squawk_of(a.callsign, base.get(a.callsign, a.squawk), emer)
                    acs.append(Aircraft(**{**a.__dict__, "dist": d, "bearing": b, "fix_time": now,
                                           "squawk": sq,
                                           "emergency": "general" if sq == "7700" else "none"}))
                self.snapshot = Snapshot(tuple(acs), now, "", 0)
            self.version += 1

    def poke(self):
        pass

    def stop(self):
        pass


class SampleRoutes:
    def get(self, callsign, urgent=True):
        r = ROUTES.get(callsign)
        return ("ok", r) if r else ("none", None)


def make_radar(range_nm=30.0, size=240, seed=7):
    """Synthetic storm cells shaped roughly like the mockup."""
    rnd = random.Random(seed)
    # cells: (east NM, north NM, radius NM, peak dBZ)
    cells = [(-9.0, 20.0, 7.5, 56), (9.0, 22.0, 3.5, 26), (12.5, 9.0, 5.5, 36), (-0.6, 5.0, 2.2, 25)]
    from .weather import level_for_dbz
    out = bytearray(size * size)
    for row in range(size):
        north = range_nm * (1 - 2 * (row + 0.5) / size)
        for col in range(size):
            east = range_nm * (2 * (col + 0.5) / size - 1)
            dbz = 0.0
            for (cx, cy, r, peak) in cells:
                d2 = ((east - cx) ** 2 + (north - cy) ** 2) / (r * r)
                dbz = max(dbz, peak * math.exp(-d2 * 0.9))
            dbz += rnd.uniform(-1.0, 1.0)
            out[row * size + col] = level_for_dbz(dbz) if dbz > 0 else 0
    return WxRadar(bytes(out), size, range_nm, None, "SAMPLE DATA")


def make_conditions(units="imperial"):
    return Conditions(updated="23:00", temp=41, condition="LT RAIN", hi=47, lo=36, wind_dir=310,
                      wind=12, gust=18, precip_1h=0.08, humidity=88, pressure_hpa=1016.6,
                      pressure_trend=-1, visibility_m=9656,
                      forecast=(("00", 40, 70), ("04", 37, 40), ("08", 38, 10), ("12", 45, 0),
                                ("16", 46, 0), ("20", 41, 20)),
                      units=units)


class SampleWeather:
    def __init__(self, store=None):
        self.store = store
        self.version = 1
        self.radar_error = self.cond_error = ""
        self.radar_ok_time = time.monotonic()
        rng = store.get("range_nm", 30) if store else 30
        self.radar = make_radar(rng)
        self.conditions = make_conditions()
        self._rng = rng

    def start(self):
        pass

    def poke(self):
        rng = self.store.get("range_nm", 30) if self.store else 30
        if rng != self._rng:
            self._rng = rng
            self.radar = make_radar(rng)
            self.version += 1

    def stop(self):
        pass
