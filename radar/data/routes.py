"""Route (origin/destination) lookup by callsign, cached.

ADS-B doesn't broadcast routes; these come from a community database and
are best guesses (hence the "ROUTE MAY VARY" note on screen). adsbdb.com is
the source: adsb.lol's routeset endpoint currently returns nothing.
"""

import collections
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
PACE_S = 0.3          # between lookups, so a screen full of planes doesn't flood adsbdb
SAVE_EVERY_S = 60     # write the cache file at most this often (it's on the SD card)
IDLE_EXIT_S = 30      # the lookup thread stops after this long with nothing to do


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
    airline: str = ""      # "United Airlines"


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
    return Route(o, d, (fr.get("airline") or {}).get("name") or "")


class RouteCache:
    """Look up routes in the background; `get()` never blocks.

    Lookups wait in one queue that a single thread works through: the
    plane someone tapped goes to the front, the INBOUND / OUTBOUND lists of
    an airport fill in behind it.
    """

    def __init__(self, path=CACHE_FILE, lookup=None):
        self.path = path
        self._lookup = lookup or lookup_adsbdb
        self._lock = threading.Lock()
        self._mem = {}       # callsign -> (expires, Route|None)
        self._pending = set()
        self._queue = collections.deque()
        self._wake = threading.Event()
        self._worker = None
        self._saved_at = 0.0
        self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                raw = json.load(f)
            now = time.time()
            for cs, (exp, r) in raw.items():
                if exp > now:
                    route = Route(Airport(**r["origin"]), Airport(**r["dest"]),
                                  r.get("airline") or "") if r else None
                    self._mem[cs] = (exp, route)
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save(self):
        self._saved_at = time.monotonic()
        try:
            os.makedirs(self.path.parent, exist_ok=True)
            data = {cs: (exp, asdict(r) if r else None) for cs, (exp, r) in self._mem.items()}
            tmp = f"{self.path}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, self.path)
        except OSError as e:
            log.info("route cache not saved: %s", e)

    def get(self, callsign, urgent=True):
        """Return ('ok', Route) | ('none', None) | ('pending', None).
        urgent: look it up before anything already waiting (a tapped plane)."""
        cs = (callsign or "").strip().upper()
        if not cs:
            return "none", None
        with self._lock:
            hit = self._mem.get(cs)
            if hit and hit[0] > time.time():
                return ("ok", hit[1]) if hit[1] else ("none", None)
            if cs not in self._pending:
                self._pending.add(cs)
                (self._queue.appendleft if urgent else self._queue.append)(cs)
            elif urgent and cs in self._queue and self._queue[0] != cs:
                self._queue.remove(cs)
                self._queue.appendleft(cs)
            if self._worker is None:
                self._worker = threading.Thread(target=self._run, daemon=True, name="routes")
                self._worker.start()
            self._wake.set()
        return "pending", None

    def _run(self):
        while True:
            with self._lock:
                cs = self._queue.popleft() if self._queue else None
                if cs is None:
                    self._wake.clear()
            if cs is None:
                if not self._wake.wait(IDLE_EXIT_S):
                    with self._lock:
                        if not self._queue:
                            self._worker = None
                            self._save()
                            return
                continue
            self._fetch(cs)
            time.sleep(PACE_S)

    def _fetch(self, cs):
        route, ttl = None, MISS_TTL
        try:
            route = self._lookup(cs)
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
            if not self._queue or time.monotonic() - self._saved_at > SAVE_EVERY_S:
                self._save()
