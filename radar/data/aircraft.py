"""Live aircraft near home, polled from adsb.lol and OpenSky (opensky.py)
and merged (or from a local readsb, via adsb_url).

Each source runs at the pace its free quota allows; together they update
the screen more often than either alone. The poller runs in its own thread
and publishes an immutable snapshot. On errors it backs off and keeps the
last good snapshot, so the screen never goes blank because an API hiccuped.
"""

import logging
import math
import re
import threading
import time
import urllib.parse
from dataclasses import dataclass, field, replace

from . import http

log = logging.getLogger(__name__)

EMERGENCY_SQUAWKS = {"7500": "HIJACK", "7600": "RADIO", "7700": "EMERG"}
EMERGENCY_STATES = {"general", "nordo", "unlawful", "downed"}
AIRLINE_CALLSIGN = re.compile(r"^[A-Z]{3}\d{1,4}[A-Z]{0,2}$")
EARTH_NM = 3440.065


def haversine_nm(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_NM * math.asin(min(1.0, math.sqrt(a)))


def bearing_deg(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(x, y)) % 360


@dataclass
class Aircraft:
    hex: str
    callsign: str = ""
    reg: str = ""
    type: str = ""
    category: str = ""
    alt: float = None           # barometric feet
    on_ground: bool = False
    gs: float = None            # knots
    track: float = None         # degrees true
    vrate: float = None         # feet per minute
    squawk: str = ""
    emergency: str = ""
    military: bool = False
    dist: float = 0.0           # NM from home at fix time
    bearing: float = 0.0        # degrees true from home at fix time
    fix_time: float = field(default=0.0, repr=False)  # time.monotonic() of the position

    @property
    def label(self):
        return self.callsign or self.reg or self.hex.upper()

    @property
    def is_emergency(self):
        return self.squawk in EMERGENCY_SQUAWKS or self.emergency in EMERGENCY_STATES

    def position_at(self, now, max_extrapolate=120.0):
        """(dist, bearing) dead-reckoned to `now` from speed and track, so
        planes keep gliding between updates (up to a minute or two apart
        on a free adsb.lol key)."""
        dt = now - self.fix_time
        if self.on_ground or not self.gs or self.track is None or dt <= 0:
            return self.dist, self.bearing
        dt = min(dt, max_extrapolate)
        b = math.radians(self.bearing)
        x, y = self.dist * math.sin(b), self.dist * math.cos(b)
        moved = self.gs * dt / 3600.0
        t = math.radians(self.track)
        x += moved * math.sin(t)
        y += moved * math.cos(t)
        return math.hypot(x, y), math.degrees(math.atan2(x, y)) % 360


def kind(ac):
    """Broad class used for both the filter and the color."""
    if ac.military:
        return "military"
    c = (ac.category or "").upper()
    if c in ("", "A0") and not ac.type:   # OpenSky only: guess from the callsign
        return "large" if AIRLINE_CALLSIGN.match(ac.callsign or "") else "unknown"
    if c == "A1":
        return "light"
    if c == "A2":
        return "large" if AIRLINE_CALLSIGN.match(ac.callsign or "") else "light"
    if c in ("A3", "A4"):
        return "large"
    if c == "A5":
        return "heavy"
    if c == "A6":
        return "military"
    if c == "A7":
        return "rotor"
    if c in ("B1", "B3", "B4"):
        return "glider"
    if c == "B2":
        return "balloon"
    if c == "B6":
        return "drone"
    if c.startswith("C") and c != "C0":
        return "ground"
    return "unknown"


FILTER_FOR_KIND = {"light": "small", "large": "airliners", "heavy": "airliners",
                   "rotor": "helicopters", "military": "military", "glider": "gliders",
                   "balloon": "balloons", "drone": "drones", "ground": "ground",
                   "unknown": "unknown"}
COLOR_FOR_KIND = {"light": "light", "large": "large", "heavy": "heavy", "rotor": "rotor",
                  "military": "military", "glider": "light", "balloon": "unknown",
                  "drone": "unknown", "ground": "unknown", "unknown": "unknown"}


def passes_filter(ac, filters):
    if ac.is_emergency:
        return True  # emergencies always shown
    if ac.on_ground and not filters.get("ground", False):
        return False  # parked and taxiing planes aren't overhead
    return bool(filters.get(FILTER_FOR_KIND[kind(ac)], True))


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse(raw, home_lat, home_lon, now):
    """Convert one readsb/adsb.lol record to an Aircraft, or None."""
    lat, lon = _num(raw.get("lat")), _num(raw.get("lon"))
    if lat is None or lon is None:
        return None
    alt_raw = raw.get("alt_baro", raw.get("alt_geom"))
    on_ground = alt_raw == "ground"
    alt = None if on_ground else _num(alt_raw)
    dist, brg = _num(raw.get("dst")), _num(raw.get("dir"))
    if dist is None or brg is None:
        dist = haversine_nm(home_lat, home_lon, lat, lon)
        brg = bearing_deg(home_lat, home_lon, lat, lon)
    seen_pos = _num(raw.get("seen_pos")) or 0.0
    vrate = _num(raw.get("baro_rate"))
    if vrate is None:
        vrate = _num(raw.get("geom_rate"))
    return Aircraft(
        hex=str(raw.get("hex", "")).lstrip("~").lower(),
        callsign=str(raw.get("flight") or "").strip().upper(),
        reg=str(raw.get("r") or "").strip().upper(),
        type=str(raw.get("t") or "").strip().upper(),
        category=str(raw.get("category") or "").upper(),
        alt=alt, on_ground=on_ground,
        gs=_num(raw.get("gs")), track=_num(raw.get("track", raw.get("true_heading"))),
        vrate=vrate,
        squawk=str(raw.get("squawk") or ""),
        emergency=str(raw.get("emergency") or "none").lower(),
        military=bool(int(_num(raw.get("dbFlags")) or 0) & 1),
        dist=dist, bearing=brg,
        fix_time=now - seen_pos,
    )


def parse_response(data, home_lat, home_lon, now, max_dist=None):
    rows = data.get("ac")
    if rows is None:
        rows = data.get("aircraft", [])  # local readsb aircraft.json
    out = []
    for raw in rows or []:
        if (_num(raw.get("seen_pos")) or 0) > 60:
            continue
        ac = parse(raw, home_lat, home_lon, now)
        if ac is None or not ac.hex:
            continue
        if max_dist is not None and ac.dist > max_dist:
            continue
        out.append(ac)
    return out


@dataclass(frozen=True)
class Snapshot:
    aircraft: tuple = ()
    ok_time: float = 0.0        # monotonic time of last success (0 = never)
    error: str = ""
    failures: int = 0


class QuotaExceeded(RuntimeError):
    def __init__(self, wait, source="adsb.lol"):
        super().__init__(f"{source} request limit reached")
        self.wait = wait


def key_headers(url, key):
    """Send the API key to adsb.lol only, never to another feed URL."""
    host = urllib.parse.urlsplit(url).hostname or ""
    if key and (host == "adsb.lol" or host.endswith(".adsb.lol")):
        return {"x-api-key": key}
    return {}


def _ints(header):
    out = []
    for part in (header or "").split(","):
        try:
            out.append(int(part.split(";")[0].strip()))
        except ValueError:
            pass
    return out


def quota_delay(headers):
    """Seconds between requests that spread what's left of the quota evenly
    until it resets, from adsb.lol's x-ratelimit-remaining/-reset headers.
    0 when the feed doesn't send them (a local receiver, say)."""
    pairs = zip(_ints(headers.get("x-ratelimit-remaining")), _ints(headers.get("x-ratelimit-reset")))
    return max((reset / max(1, left - 2) for left, reset in pairs), default=0.0)


def retry_after(headers, default=600):
    try:
        return max(30, min(3600, int(headers.get("Retry-After"))))
    except (TypeError, ValueError):
        return default


class Source:
    """One aircraft API, polled at its own pace."""
    name = ""

    def __init__(self):
        self.pace = 0.0          # seconds between requests its quota allows
        self.limited = False     # out of requests until the quota resets
        self.failures = 0
        self.error = ""
        self.ok_time = 0.0       # monotonic time of the last good fetch
        self.aircraft = ()
        self.due = 0.0           # monotonic time of the next fetch

    def enabled(self, s):
        return True

    def fetch(self, s, lat, lon, radius):
        raise NotImplementedError


class AdsbLol(Source):
    name = "adsb.lol"

    def fetch(self, s, lat, lon, radius):
        url = s["adsb_url"].format(lat=f"{lat:.4f}", lon=f"{lon:.4f}", radius=radius)
        r = http.session().get(url, headers=key_headers(url, s.get("adsb_key")),
                               timeout=http.TIMEOUT)
        if r.status_code == 429:
            raise QuotaExceeded(retry_after(r.headers))
        r.raise_for_status()
        self.pace = quota_delay(r.headers)
        return parse_response(r.json(), lat, lon, time.monotonic(), max_dist=radius)


DETAILS = ("type", "reg", "category", "military")


def merge(lists, known=None):
    """One Aircraft per hex from several sources: the freshest position wins,
    and blanks (type, registration, category) are filled from the other
    source or from `known`, details remembered from earlier adsb.lol data."""
    best = {}
    for acs in lists:
        for ac in acs:
            cur = best.get(ac.hex)
            if cur is None:
                best[ac.hex] = ac
                continue
            new, old = (ac, cur) if ac.fix_time > cur.fix_time else (cur, ac)
            fill = {k: getattr(old, k) for k in DETAILS if not getattr(new, k) and getattr(old, k)}
            if not new.emergency or new.emergency == "none":
                if old.emergency and old.emergency != "none":
                    fill["emergency"] = old.emergency
            best[ac.hex] = replace(new, **fill) if fill else new
    out = []
    for ac in best.values():
        info = (known or {}).get(ac.hex)
        if info:
            fill = {k: v for k, v in zip(DETAILS, info) if v and not getattr(ac, k)}
            if fill:
                ac = replace(ac, **fill)
        out.append(ac)
    return out


STALE_S = 180  # a source's planes are dropped if it hasn't answered for this long


class AircraftFeed(threading.Thread):
    """Polls the sources and merges them. Read `.snapshot` from any thread."""

    def __init__(self, store, sources=None):
        super().__init__(name="aircraft", daemon=True)
        self.store = store
        if sources is None:
            from .opensky import OpenSky
            sources = [AdsbLol(), OpenSky()]
        self.sources = sources
        self.snapshot = Snapshot()
        self.version = 0
        self.paused = False      # screen asleep: save the quotas for the day
        self._known = {}         # hex -> (type, reg, category, military), from adsb.lol
        self._wake = threading.Event()
        self._poked = False
        self._halt = threading.Event()

    def poke(self):
        """Fetch again now (e.g. after the location or range changed)."""
        self._poked = True
        self._wake.set()

    def stop(self):
        self._halt.set()
        self._wake.set()

    def _active(self, s=None):
        s = s or self.store.snapshot()
        return [src for src in self.sources if src.enabled(s)]

    @property
    def limited(self):
        act = self._active()
        return bool(act) and all(src.limited for src in act)

    @property
    def interval(self):
        """About how often fresh positions arrive: the fastest source, held to
        the REFRESH setting."""
        refresh = self.store.get("refresh_s", 10)
        return min((max(refresh, src.pace) for src in self._active()), default=refresh)

    def fetch_source(self, src, s):
        refresh = s.get("refresh_s", 10)
        try:
            lat, lon = s.get("lat"), s.get("lon")
            if lat is None or lon is None:
                raise RuntimeError("no home location set")
            radius = min(250, int(math.ceil(s.get("range_nm", 30) * 1.15)) + 1)
            src.aircraft = tuple(src.fetch(s, lat, lon, radius))
            src.ok_time, src.failures, src.limited, src.error = time.monotonic(), 0, False, ""
            delay = max(refresh, src.pace)
            if src.name == "adsb.lol":
                self._remember(src.aircraft)
        except QuotaExceeded as e:
            src.limited, src.error = True, str(e)
            delay = e.wait
            log.info("%s; next try in %d s", e, delay)
        except Exception as e:  # network, JSON, no location...
            src.failures += 1
            src.error = f"{src.name}: {str(e)[:100]}"
            delay = min(120, refresh * (2 ** min(src.failures, 4)))
            log.info("%s fetch failed (%d): %s", src.name, src.failures, e)
        src.due = time.monotonic() + delay

    def _remember(self, acs):
        for ac in acs:
            info = tuple(getattr(ac, k) for k in DETAILS)
            if any(info):
                self._known[ac.hex] = info
        if len(self._known) > 5000:
            for k in list(self._known)[:1000]:
                del self._known[k]

    def publish(self, active):
        now = time.monotonic()
        fresh = [src.aircraft for src in active if src.ok_time and now - src.ok_time < STALE_S]
        prev = self.snapshot
        ok = max((src.ok_time for src in active), default=0.0) or prev.ok_time
        failures = min((src.failures for src in active), default=0)
        error = "; ".join(src.error for src in active if src.error)
        acs = tuple(merge(fresh, self._known)) if fresh else prev.aircraft
        self.snapshot = Snapshot(acs, ok, error[:200], failures)
        self.version += 1

    def run(self):
        while not self._halt.is_set():
            if self.paused:
                self._wake.wait(30)
                self._wake.clear()
                continue
            if self._poked:
                self._poked = False
                for src in self.sources:
                    src.due = 0.0
            s = self.store.snapshot()
            active = self._active(s)
            now = time.monotonic()
            due = [src for src in active if src.due <= now]
            for src in due:
                self.fetch_source(src, s)
            if due:
                self.publish(active)
            nxt = min((src.due for src in active), default=now + 30)
            self._wake.wait(max(1.0, nxt - time.monotonic()))
            self._wake.clear()
