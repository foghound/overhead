"""Route (origin/destination) lookup by callsign, cached.

ADS-B doesn't broadcast routes; these come from a community database and
are best guesses (hence the "ROUTE MAY VARY" note on screen). adsbdb.com is
the source: adsb.lol's routeset endpoint currently returns nothing.
"""

import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass

from .. import config
from . import http

log = logging.getLogger(__name__)

CACHE_TTL = 12 * 3600
MISS_TTL = 3600
CACHE_FILE = config.CACHE_DIR / "routes.json"


@dataclass
class Airport:
    icao: str = ""
    iata: str = ""
    name: str = ""
    city: str = ""


@dataclass
class Route:
    origin: Airport = None
    dest: Airport = None


ABBREV = [("INTERNATIONAL", "INTL"), ("NATIONAL", "NATL"), ("REGIONAL", "RGNL"),
          ("MUNICIPAL", "MUNI"), ("COUNTY", "CO"), ("FIELD", "FLD"), ("MEMORIAL", "MEM"),
          ("AIR FORCE BASE", "AFB"), ("EXECUTIVE", "EXEC"), ("METROPOLITAN", "METRO")]


def short_airport_name(name, limit=22):
    """'Chicago O'Hare International Airport' -> "CHICAGO O'HARE INTL".

    Too long? Drop words from the front, which are usually a person's name:
    'Ronald Reagan Washington National Airport' -> 'WASHINGTON NATL'.
    """
    n = (name or "").upper().replace(" AIRPORT", "").replace("AIRPORT ", "").strip()
    for long, short in ABBREV:
        n = n.replace(long, short)
    words = n.split()
    while len(" ".join(words)) > limit and len(words) > 1:
        words = words[1:]
    return " ".join(words)[:limit].rstrip()


def _airport(d):
    if not d:
        return None
    return Airport(icao=d.get("icao_code") or "", iata=d.get("iata_code") or "",
                   name=d.get("name") or "", city=d.get("municipality") or "")


def lookup_adsbdb(callsign):
    url = f"https://api.adsbdb.com/v0/callsign/{callsign}"
    r = http.session().get(url, timeout=http.TIMEOUT)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    resp = r.json().get("response")
    if not isinstance(resp, dict):
        return None  # "unknown callsign"
    fr = resp.get("flightroute") or {}
    o, d = _airport(fr.get("origin")), _airport(fr.get("destination"))
    if not o or not d:
        return None
    return Route(o, d)


class RouteCache:
    """Look up routes in the background; `get()` never blocks."""

    def __init__(self, path=CACHE_FILE):
        self.path = path
        self._lock = threading.Lock()
        self._mem = {}       # callsign -> (expires, Route|None)
        self._pending = set()
        self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                raw = json.load(f)
            now = time.time()
            for cs, (exp, r) in raw.items():
                if exp > now:
                    route = Route(Airport(**r["origin"]), Airport(**r["dest"])) if r else None
                    self._mem[cs] = (exp, route)
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save(self):
        try:
            os.makedirs(self.path.parent, exist_ok=True)
            data = {cs: (exp, asdict(r) if r else None) for cs, (exp, r) in self._mem.items()}
            tmp = f"{self.path}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, self.path)
        except OSError as e:
            log.info("route cache not saved: %s", e)

    def get(self, callsign):
        """Return ('ok', Route) | ('none', None) | ('pending', None)."""
        cs = (callsign or "").strip().upper()
        if not cs:
            return "none", None
        with self._lock:
            hit = self._mem.get(cs)
            if hit and hit[0] > time.time():
                return ("ok", hit[1]) if hit[1] else ("none", None)
            if cs not in self._pending:
                self._pending.add(cs)
                threading.Thread(target=self._fetch, args=(cs,), daemon=True,
                                 name=f"route-{cs}").start()
        return "pending", None

    def _fetch(self, cs):
        route, ttl = None, MISS_TTL
        try:
            route = lookup_adsbdb(cs)
            ttl = CACHE_TTL if route else MISS_TTL
        except Exception as e:
            log.info("route lookup for %s failed: %s", cs, e)
            ttl = 120  # network trouble: retry soon
        with self._lock:
            self._mem[cs] = (time.time() + ttl, route)
            self._pending.discard(cs)
            # keep the cache small
            if len(self._mem) > 2000:
                for k, _ in sorted(self._mem.items(), key=lambda kv: kv[1][0])[:500]:
                    del self._mem[k]
            self._save()
