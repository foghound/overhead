"""Weather: NEXRAD reflectivity around home, plus current conditions.

Radar comes from the Iowa Environmental Mesonet WMS as one image covering
exactly the displayed range. Each pixel color maps back to dBZ through the
n0q palette, and dBZ maps to the four classic airborne levels.

Conditions and the 24 h outlook come from Open-Meteo (free, no key).
"""

import datetime as dt
import io
import logging
import math
import struct
import threading
import time
from dataclasses import dataclass, field

from . import http
from .n0q_palette import PALETTE_HEX, dbz_for_index

log = logging.getLogger(__name__)

WMS_URL = ("https://mesonet.agron.iastate.edu/cgi-bin/wms/nexrad/n0q.cgi?SERVICE=WMS"
           "&REQUEST=GetMap&VERSION=1.1.1&LAYERS=nexrad-n0q-900913&STYLES="
           "&SRS=EPSG:4326&BBOX={w:.5f},{s:.5f},{e:.5f},{n:.5f}&WIDTH={px}&HEIGHT={px}"
           "&FORMAT=image/png&TRANSPARENT=true")
META_URL = "https://mesonet.agron.iastate.edu/data/gis/images/4326/USCOMP/n0q_0.json"
FORECAST_N, FORECAST_STEP_H = 6, 4   # next 24 hours in 4-hour steps
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"

# Airborne levels: green light, yellow moderate, red heavy, magenta extreme.
LEVEL_DBZ = (18.0, 30.0, 40.0, 50.0)
RADAR_PX = 360          # requested image is RADAR_PX square, covering +/- range
RADAR_EVERY = 300
COND_EVERY = 600


def level_for_dbz(dbz):
    lvl = 0
    for i, t in enumerate(LEVEL_DBZ):
        if dbz >= t:
            lvl = i + 1
    return lvl


def _build_lut():
    """{0xRRGGBBAA (opaque): level} for every palette color at level >= 1."""
    lut = {}
    for i in range(len(PALETTE_HEX) // 6):
        lvl = level_for_dbz(dbz_for_index(i))
        if lvl:
            lut[(int(PALETTE_HEX[i * 6:i * 6 + 6], 16) << 8) | 0xFF] = lvl
    return lut


_LUT = _build_lut()


def classify_rgba(rgba):
    """RGBA bytes -> bytes of levels 0..4 (one per pixel)."""
    get = _LUT.get
    return bytes(get(v, 0) for (v,) in struct.iter_unpack(">I", rgba))


def bbox(lat, lon, range_nm):
    dlat = range_nm / 60.0
    dlon = range_nm / (60.0 * max(0.05, math.cos(math.radians(lat))))
    return dict(w=lon - dlon, s=lat - dlat, e=lon + dlon, n=lat + dlat)


@dataclass(frozen=True)
class WxRadar:
    levels: bytes           # size*size, row 0 = north edge
    size: int
    range_nm: float         # image spans +/- range_nm around home
    valid: dt.datetime = None   # scan time (UTC)
    source: str = "IEM NEXRAD"


@dataclass(frozen=True)
class Conditions:
    updated: str = ""       # local HH:MM of the observation
    temp: float = None
    condition: str = ""
    hi: float = None
    lo: float = None
    wind_dir: float = None
    wind: float = None
    gust: float = None
    precip_1h: float = None
    humidity: float = None
    pressure_hpa: float = None
    pressure_trend: int = 0
    visibility_m: float = None
    forecast: tuple = field(default=())   # (hour "HH", temp, pop)
    units: str = "imperial"
    is_day: bool = None     # None: not known


WMO = {0: "CLEAR", 1: "MAINLY CLR", 2: "PTLY CLDY", 3: "OVERCAST", 45: "FOG", 48: "FRZ FOG",
       51: "LT DRIZZLE", 53: "DRIZZLE", 55: "HVY DRIZZLE", 56: "FRZ DRIZZLE",
       57: "FRZ DRIZZLE", 61: "LT RAIN", 63: "RAIN", 65: "HVY RAIN", 66: "FRZ RAIN",
       67: "FRZ RAIN", 71: "LT SNOW", 73: "SNOW", 75: "HVY SNOW", 77: "SNOW GRAINS",
       80: "LT SHOWERS", 81: "SHOWERS", 82: "HVY SHOWERS", 85: "SNOW SHWRS",
       86: "HVY SNOW SHWR", 95: "TSTORM", 96: "TSTM HAIL", 99: "TSTM HAIL"}


def decode_png_rgba(data):
    import pygame  # image decoding only; no display needed
    surf = pygame.image.load(io.BytesIO(data), "radar.png")
    if surf.get_bitsize() != 32 or not surf.get_flags() & pygame.SRCALPHA:
        rgba = pygame.Surface(surf.get_size(), pygame.SRCALPHA, 32)
        rgba.fill((0, 0, 0, 0))
        rgba.blit(surf, (0, 0))
        surf = rgba
    return pygame.image.tostring(surf, "RGBA"), surf.get_width(), surf.get_height()


def fetch_radar(lat, lon, range_nm):
    url = WMS_URL.format(px=RADAR_PX, **bbox(lat, lon, range_nm))
    png = http.get_bytes(url)
    rgba, w, h = decode_png_rgba(png)
    if w != RADAR_PX or h != RADAR_PX:
        raise ValueError(f"unexpected radar image size {w}x{h}")
    valid = None
    try:
        meta = http.get_json(META_URL).get("meta", {})
        valid = dt.datetime.fromisoformat(meta["valid"].replace("Z", "+00:00"))
    except Exception:
        pass
    return WxRadar(classify_rgba(rgba), RADAR_PX, range_nm, valid)


def _closest_index(times, stamp, before=True):
    """Index of the last time <= stamp (before) or first time > stamp."""
    idx = None
    for i, t in enumerate(times):
        if before and t <= stamp:
            idx = i
        if not before and t > stamp:
            return i
    return idx


def parse_conditions(data, units):
    cur, hourly, daily = data["current"], data.get("hourly", {}), data.get("daily", {})
    now = cur["time"]                     # local ISO "YYYY-MM-DDTHH:MM"
    times = hourly.get("time", [])
    vis = cur.get("visibility")
    if vis is not None and data.get("current_units", {}).get("visibility") == "ft":
        vis = vis / 3.28084
    i_now = _closest_index(times, now)
    precip = None
    if i_now is not None and hourly.get("precipitation"):
        precip = hourly["precipitation"][i_now]
    trend = 0
    pres = cur.get("pressure_msl")
    if i_now is not None and i_now >= 3 and hourly.get("pressure_msl") and pres is not None:
        old = hourly["pressure_msl"][i_now - 3]
        if old is not None:
            trend = 1 if pres - old > 0.5 else (-1 if pres - old < -0.5 else 0)
    forecast = []
    i = _closest_index(times, now, before=False)
    while i is not None and i < len(times) and len(forecast) < FORECAST_N:
        hh = int(times[i][11:13])
        if hh % FORECAST_STEP_H == 0:
            forecast.append((f"{hh:02d}", hourly["temperature_2m"][i],
                             (hourly.get("precipitation_probability") or [None] * len(times))[i]))
            i += FORECAST_STEP_H
        else:
            i += 1
    return Conditions(
        updated=now[11:16], temp=cur.get("temperature_2m"),
        condition=WMO.get(cur.get("weather_code"), ""),
        hi=(daily.get("temperature_2m_max") or [None])[0],
        lo=(daily.get("temperature_2m_min") or [None])[0],
        wind_dir=cur.get("wind_direction_10m"), wind=cur.get("wind_speed_10m"),
        gust=cur.get("wind_gusts_10m"), precip_1h=precip,
        humidity=cur.get("relative_humidity_2m"), pressure_hpa=pres, pressure_trend=trend,
        visibility_m=vis, forecast=tuple(forecast), units=units,
        is_day=None if cur.get("is_day") is None else bool(cur["is_day"]))


def fetch_conditions(lat, lon, units):
    metric = units == "metric"
    params = {
        "latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}",
        "current": "temperature_2m,relative_humidity_2m,weather_code,pressure_msl,"
                   "wind_speed_10m,wind_direction_10m,wind_gusts_10m,visibility,is_day",
        "hourly": "temperature_2m,precipitation_probability,precipitation,pressure_msl",
        "daily": "temperature_2m_max,temperature_2m_min",
        "temperature_unit": "celsius" if metric else "fahrenheit",
        "wind_speed_unit": "kmh" if metric else "kn",
        "precipitation_unit": "mm" if metric else "inch",
        "timezone": "auto", "forecast_days": 2, "past_hours": 4,
    }
    return parse_conditions(http.get_json(OPEN_METEO, params=params), units)


class WeatherFeed(threading.Thread):
    def __init__(self, store):
        super().__init__(name="weather", daemon=True)
        self.store = store
        self.radar = None
        self.conditions = None
        self.radar_error = ""
        self.cond_error = ""
        self.radar_ok_time = 0.0
        self.version = 0
        self._wake = threading.Event()
        self._halt = threading.Event()
        self._next_radar = 0.0
        self._next_cond = 0.0

    def poke(self):
        self._next_radar = self._next_cond = 0.0
        self._wake.set()

    def stop(self):
        self._halt.set()
        self._wake.set()

    def run(self):
        while not self._halt.is_set():
            s = self.store.snapshot()
            lat, lon = s.get("lat"), s.get("lon")
            now = time.monotonic()
            if lat is not None and lon is not None:
                if now >= self._next_radar:
                    try:
                        self.radar = fetch_radar(lat, lon, s["range_nm"])
                        self.radar_error = ""
                        self.radar_ok_time = now
                        self._next_radar = now + RADAR_EVERY
                    except Exception as e:
                        self.radar_error = str(e)[:120]
                        self._next_radar = now + 90
                        log.info("radar fetch failed: %s", e)
                    self.version += 1
                if now >= self._next_cond:
                    try:
                        self.conditions = fetch_conditions(lat, lon, s["units"])
                        self.cond_error = ""
                        self._next_cond = now + COND_EVERY
                    except Exception as e:
                        self.cond_error = str(e)[:120]
                        self._next_cond = now + 120
                        log.info("conditions fetch failed: %s", e)
                    self.version += 1
            wait = max(5.0, min(self._next_radar, self._next_cond) - time.monotonic())
            self._wake.wait(wait)
            self._wake.clear()
