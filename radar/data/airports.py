"""Airports near home, from OurAirports (ourairports.com, public domain).

The two CSV files (about 17 MB together) are downloaded once in the
background, cut down to the airports within 250 NM of home, and kept in
cache/airports.json. They're downloaded again when home moves or every
90 days.

Which airports: every large and medium one. Small ones only if they look
public. In the US that's an FAA code of 3 characters (3CK, PWK); private
strips get 4 (LL22, 7IS5). Elsewhere it's an ICAO code or a paved runway of
3,000 ft or more. Heliports, seaplane bases and closed fields are left out.
"""

import csv
import io
import json
import logging
import os
import threading
import time
from dataclasses import dataclass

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


@dataclass(frozen=True)
class Airport:
    code: str      # what the radar prints: ORD, 3CK, EGLL
    size: str      # large | medium | small
    lat: float
    lon: float


def _paved_lengths(runways_csv):
    """airport id -> longest paved, open runway in feet."""
    out = {}
    for r in csv.DictReader(io.StringIO(runways_csv)):
        if r.get("closed") == "1":
            continue
        surface = (r.get("surface") or "").upper()
        if not surface.startswith(PAVED):
            continue
        try:
            length = int(float(r.get("length_ft") or 0))
        except ValueError:
            continue
        aid = r.get("airport_ref")
        out[aid] = max(out.get(aid, 0), length)
    return out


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
    paved = _paved_lengths(runways_csv)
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
        out.append(Airport(code_for(row), SIZES[row["type"]], alat, alon))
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
            self._airports = [Airport(*a) for a in d["airports"]]
            self._data = d
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _fresh_for(self, lat, lon):
        d = self._data
        return (d is not None and time.time() - d.get("time", 0) < MAX_AGE_S
                and haversine_nm(lat, lon, d["lat"], d["lon"]) < MOVED_NM)

    def scope(self, lat, lon, range_nm):
        return on_scope(self.near(lat, lon), lat, lon, range_nm)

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
            data = {"lat": lat, "lon": lon, "time": time.time(),
                    "airports": [[a.code, a.size, a.lat, a.lon] for a in found]}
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


# --demo: the airports around the sample scene (O'Hare)
SAMPLE = [Airport("ORD", "large", 41.9786, -87.9048), Airport("MDW", "large", 41.786, -87.7524),
          Airport("PWK", "medium", 42.1142, -87.9015), Airport("DPA", "medium", 41.9078, -88.2486),
          Airport("06C", "small", 41.9893, -88.1012), Airport("1C5", "small", 41.696, -88.1292),
          Airport("3CK", "small", 42.2068, -88.323), Airport("ARR", "small", 41.7719, -88.4757),
          Airport("C81", "small", 42.3246, -88.0741), Airport("LOT", "small", 41.6073, -88.0962),
          Airport("UGN", "small", 42.4222, -87.8679)]


SAMPLE_HOME = (42.05, -87.98)   # a few miles north-west of O'Hare


class SampleAirports:
    def scope(self, lat, lon, range_nm):
        return on_scope(SAMPLE, *SAMPLE_HOME, range_nm)
