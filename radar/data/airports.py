"""Airports near home, from OurAirports (ourairports.com, public domain).

The two CSV files (about 17 MB together) are downloaded once in the
background, cut down to the airports within 250 NM of home, and kept in
cache/airports.json. They're downloaded again when home moves or every
90 days.

Which airports: every large and medium one. Small ones only if they look
public. In the US that's an FAA code of 3 characters (3CK, PWK); private
strips get 4 (LL22, 7IS5). Elsewhere it's an ICAO code or a paved runway of
3,000 ft or more. Heliports, seaplane bases and closed fields are left out.

Each airport keeps what its side panel shows: full name, city, elevation
and runways, plus its ICAO and IATA codes for matching flight routes.
"""

import csv
import io
import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass, field

from .. import config
from . import http
from .aircraft import bearing_deg, haversine_nm

log = logging.getLogger(__name__)

AIRPORTS_URL = "https://davidmegginson.github.io/ourairports-data/airports.csv"
RUNWAYS_URL = "https://davidmegginson.github.io/ourairports-data/runways.csv"
CACHE_FILE = config.CACHE_DIR / "airports.json"
KEEP_NM = 250
MOVED_NM = 25
MAX_AGE_S = 90 * 86400
SIZES = {"large_airport": "large", "medium_airport": "medium", "small_airport": "small"}
PAVED = ("ASP", "CON", "PEM", "BIT", "TAR", "PAV", "COP")
SMALL_FROM_NM = 60    # at longer ranges only medium and large airports show
CACHE_VERSION = 2     # bump when Airport gains fields: older caches download again
MAX_RUNWAYS = 4


@dataclass(frozen=True)
class Airport:
    code: str      # what the radar prints: ORD, 3CK, EGLL
    size: str      # large | medium | small
    lat: float
    lon: float
    name: str = ""         # Chicago O'Hare International Airport
    city: str = ""         # CHICAGO, IL
    elev: float = None     # feet
    icao: str = ""         # KORD (matches adsbdb routes)
    iata: str = ""         # ORD
    runways: tuple = field(default=())   # (("10L/28R", 13001), ...) longest first

    def to_json(self):
        d = asdict(self)
        d["runways"] = [list(r) for r in self.runways]
        return d

    @classmethod
    def from_json(cls, d):
        d = dict(d)
        d["runways"] = tuple(tuple(r) for r in d.get("runways") or ())
        return cls(**d)


def _runway_info(runways_csv):
    """(airport id -> longest paved runway in feet,
        airport id -> [(ident, length ft)] of open runways, longest first)."""
    paved, lists = {}, {}
    for r in csv.DictReader(io.StringIO(runways_csv)):
        if r.get("closed") == "1":
            continue
        try:
            length = int(float(r.get("length_ft") or 0))
        except ValueError:
            continue
        aid = r.get("airport_ref")
        ident = "/".join(x for x in (r.get("le_ident"), r.get("he_ident")) if x)
        if ident and length:
            lists.setdefault(aid, []).append((ident, length))
        if (r.get("surface") or "").upper().startswith(PAVED):
            paved[aid] = max(paved.get(aid, 0), length)
    for aid in lists:
        lists[aid] = sorted(lists[aid], key=lambda rw: -rw[1])[:MAX_RUNWAYS]
    return paved, lists


def _paved_lengths(runways_csv):
    """airport id -> longest paved, open runway in feet."""
    return _runway_info(runways_csv)[0]


def city_for(row):
    """'CHICAGO, IL' in the US (state from the region code), 'LONDON, GB' elsewhere."""
    town = (row.get("municipality") or "").upper()
    region = row.get("iso_region") or ""
    country = row.get("iso_country") or ""
    where = region.split("-", 1)[1] if country == "US" and "-" in region else country
    return ", ".join(x for x in (town, where) if x)


def _elev(row):
    try:
        return float(row.get("elevation_ft"))
    except (TypeError, ValueError):
        return None


def code_for(row):
    if row.get("iso_country") == "US" and row.get("local_code"):
        return row["local_code"]
    return row.get("icao_code") or row.get("gps_code") or row.get("ident") or ""


def keep(row, paved):
    size = SIZES.get(row.get("type"))
    if size is None:
        return False
    if size != "small":
        return True
    if row.get("iso_country") == "US":
        return 0 < len(row.get("local_code") or "") <= 3
    return bool(row.get("icao_code")) or paved.get(row.get("id"), 0) >= 3000


def select(airports_csv, runways_csv, lat, lon, keep_nm=KEEP_NM):
    paved, runways = _runway_info(runways_csv)
    out = []
    for row in csv.DictReader(io.StringIO(airports_csv)):
        if not keep(row, paved):
            continue
        try:
            alat, alon = float(row["latitude_deg"]), float(row["longitude_deg"])
        except (KeyError, ValueError):
            continue
        if abs(alat - lat) > keep_nm / 60 + 1 or haversine_nm(lat, lon, alat, alon) > keep_nm:
            continue
        gps = row.get("gps_code") or ""
        out.append(Airport(code_for(row), SIZES[row["type"]], alat, alon,
                           name=row.get("name") or "", city=city_for(row), elev=_elev(row),
                           icao=row.get("icao_code") or (gps if len(gps) == 4 else ""),
                           iata=row.get("iata_code") or "",
                           runways=tuple(runways.get(row.get("id"), ()))))
    return out


def on_scope(airports, lat, lon, range_nm):
    """[(code, size, dist NM, bearing)] inside the range, nearest first."""
    out = []
    for a in airports:
        if a.size == "small" and range_nm >= SMALL_FROM_NM:
            continue
        d = haversine_nm(lat, lon, a.lat, a.lon)
        if d <= range_nm:
            out.append((a.code, a.size, d, bearing_deg(lat, lon, a.lat, a.lon)))
    out.sort(key=lambda t: t[2])
    return out


def locate(airports, code, lat, lon):
    """(Airport, distance NM, bearing from home) for a code on the scope, or None."""
    for a in airports:
        if a.code == code:
            return a, haversine_nm(lat, lon, a.lat, a.lon), bearing_deg(lat, lon, a.lat, a.lon)
    return None


class AirportCache:
    """`near(lat, lon)` never blocks; the first call starts the download."""

    def __init__(self, path=CACHE_FILE):
        self.path = path
        self._lock = threading.Lock()
        self._data = None        # {"lat", "lon", "time", "airports": [[code, size, lat, lon]]}
        self._airports = []
        self._busy = False
        self._retry_at = 0.0
        self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            if d.get("v") != CACHE_VERSION:
                return   # an older list without names: download it again
            self._airports = [Airport.from_json(a) for a in d["airports"]]
            self._data = d
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _fresh_for(self, lat, lon):
        d = self._data
        return (d is not None and time.time() - d.get("time", 0) < MAX_AGE_S
                and haversine_nm(lat, lon, d["lat"], d["lon"]) < MOVED_NM)

    def scope(self, lat, lon, range_nm):
        return on_scope(self.near(lat, lon), lat, lon, range_nm)

    def info(self, code, lat, lon):
        if lat is None or lon is None:
            return None
        return locate(self.near(lat, lon), code, lat, lon)

    def near(self, lat, lon):
        if lat is None or lon is None:
            return []
        with self._lock:
            if not self._fresh_for(lat, lon) and not self._busy and time.time() >= self._retry_at:
                self._busy = True
                threading.Thread(target=self._fetch, args=(lat, lon), daemon=True,
                                 name="airports").start()
            return self._airports

    def _fetch(self, lat, lon):
        try:
            airports_csv = http.get_bytes(AIRPORTS_URL, timeout=(6, 60)).decode("utf-8")
            runways_csv = http.get_bytes(RUNWAYS_URL, timeout=(6, 60)).decode("utf-8")
            found = select(airports_csv, runways_csv, lat, lon)
            data = {"v": CACHE_VERSION, "lat": lat, "lon": lon, "time": time.time(),
                    "airports": [a.to_json() for a in found]}
            os.makedirs(self.path.parent, exist_ok=True)
            tmp = f"{self.path}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, self.path)
            with self._lock:
                self._data, self._airports = data, found
            log.info("airports: %d within %d NM", len(found), KEEP_NM)
        except Exception as e:
            log.info("airport list not downloaded: %s", e)
            with self._lock:
                self._retry_at = time.time() + 3600
        finally:
            with self._lock:
                self._busy = False


# --demo: the airports around the sample scene (O'Hare). Runways and
# elevations are close to the real ones but only for show.
def _s(code, size, lat, lon, name, city, elev, icao, iata, *runways):
    return Airport(code, size, lat, lon, name, city, elev, icao, iata, tuple(runways))


SAMPLE = [
    _s("ORD", "large", 41.9786, -87.9048, "Chicago O'Hare International Airport", "CHICAGO, IL",
       680, "KORD", "ORD", ("10L/28R", 13001), ("9R/27L", 11260), ("10C/28C", 10801),
       ("4R/22L", 8075)),
    _s("MDW", "large", 41.786, -87.7524, "Chicago Midway International Airport", "CHICAGO, IL",
       620, "KMDW", "MDW", ("13C/31C", 6522), ("4R/22L", 6446), ("4L/22R", 5507)),
    _s("PWK", "medium", 42.1142, -87.9015, "Chicago Executive Airport", "WHEELING, IL", 647,
       "KPWK", "PWK", ("16/34", 5001), ("12/30", 4415)),
    _s("DPA", "medium", 41.9078, -88.2486, "DuPage Airport", "WEST CHICAGO, IL", 759, "KDPA",
       "DPA", ("2L/20R", 7571), ("2R/20L", 6451), ("10/28", 4751), ("15/33", 3401)),
    _s("06C", "small", 41.9893, -88.1012, "Schaumburg Regional Airport", "SCHAUMBURG, IL", 801,
       "", "", ("11/29", 3800)),
    _s("1C5", "small", 41.696, -88.1292, "Bolingbrook's Clow International Airport",
       "BOLINGBROOK, IL", 650, "", "", ("18/36", 3360)),
    _s("3CK", "small", 42.2068, -88.323, "Lake in the Hills Airport", "LAKE IN THE HILLS, IL",
       888, "", "", ("8/26", 3058)),
    _s("ARR", "small", 41.7719, -88.4757, "Aurora Municipal Airport", "AURORA, IL", 712, "KARR",
       "AUZ", ("18/36", 6501), ("9/27", 5503)),
    _s("C81", "small", 42.3246, -88.0741, "Campbell Airport", "GRAYSLAKE, IL", 788, "", "",
       ("9/27", 2614)),
    _s("LOT", "small", 41.6073, -88.0962, "Lewis University Airport", "ROMEOVILLE, IL", 679,
       "KLOT", "", ("6/24", 6500), ("2/20", 5697)),
    _s("UGN", "small", 42.4222, -87.8679, "Waukegan National Airport", "WAUKEGAN, IL", 727,
       "KUGN", "UGN", ("5/23", 6000), ("14/32", 3750)),
]


SAMPLE_HOME = (42.05, -87.98)   # a few miles north-west of O'Hare


class SampleAirports:
    def scope(self, lat, lon, range_nm):
        return on_scope(SAMPLE, *SAMPLE_HOME, range_nm)

    def info(self, code, lat, lon):
        return locate(SAMPLE, code, *SAMPLE_HOME)
