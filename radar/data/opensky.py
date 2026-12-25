"""OpenSky Network as a second aircraft source (opensky-network.org).

A free OpenSky account gets 4,000 API credits a day (anonymous: 400 per
IP), and a query box up to 25 square degrees costs 1 credit. Signing in is
OAuth2 client credentials: the owner creates an API client on their OpenSky
account page and pastes its ID and secret on the phone page. The token
lasts 30 minutes and is renewed here; neither it nor the secret is logged.

OpenSky's state vectors carry no aircraft type or registration and the
category is usually 0, so AircraftFeed fills those in from adsb.lol.
"""

import datetime
import logging
import math
import time

from . import http
from .aircraft import DAY_S, DAY_SHARE, Aircraft, QuotaExceeded, Source, bearing_deg, haversine_nm

log = logging.getLogger(__name__)

TOKEN_URL = ("https://auth.opensky-network.org/auth/realms/opensky-network/"
             "protocol/openid-connect/token")
STATES_URL = "https://opensky-network.org/api/states/all"
MAX_BOX_SQDEG = 24.9          # bigger boxes cost 2 to 4 credits a query
DAILY_CREDITS = {True: 4000, False: 400}   # signed in, anonymous

M_TO_FT = 3.28084
MS_TO_KT = 1.943844
MS_TO_FPM = 196.8504

# OpenSky's category numbers -> the ADS-B emitter categories adsb.lol uses
CATEGORY = {2: "A1", 3: "A2", 4: "A3", 5: "A4", 6: "A5", 7: "A6", 8: "A7",
            9: "B1", 10: "B2", 11: "B3", 12: "B4", 14: "B6", 15: "B7",
            16: "C1", 17: "C2", 18: "C3", 19: "C4", 20: "C5"}


def query_box(lat, lon, radius_nm):
    """lamin, lomin, lamax, lomax around home, shrunk to stay a 1-credit query."""
    dlat = radius_nm / 60.0
    dlon = radius_nm / (60.0 * max(0.2, math.cos(math.radians(lat))))
    area = (2 * dlat) * (2 * dlon)
    if area > MAX_BOX_SQDEG:
        k = math.sqrt(MAX_BOX_SQDEG / area)
        dlat, dlon = dlat * k, dlon * k
    return (round(max(-90.0, lat - dlat), 4), round(lon - dlon, 4),
            round(min(90.0, lat + dlat), 4), round(lon + dlon, 4))


def _f(v, k=1.0):
    return None if v is None else float(v) * k


def parse_state(st, resp_time, home_lat, home_lon, now):
    """One OpenSky state vector -> Aircraft, or None if it has no fresh position."""
    if not st or len(st) < 17 or st[5] is None or st[6] is None or st[3] is None:
        return None
    age = max(0.0, float(resp_time) - float(st[3]))
    if age > 60:
        return None
    lat, lon = float(st[6]), float(st[5])
    on_ground = bool(st[8])
    alt = None
    if not on_ground:
        alt = _f(st[7], M_TO_FT)
        if alt is None:
            alt = _f(st[13], M_TO_FT)
    return Aircraft(
        hex=str(st[0] or "").lower(),
        callsign=str(st[1] or "").strip().upper(),
        category=CATEGORY.get(st[17] if len(st) > 17 else None, ""),
        alt=alt, on_ground=on_ground,
        gs=_f(st[9], MS_TO_KT), track=_f(st[10]), vrate=_f(st[11], MS_TO_FPM),
        squawk=str(st[14] or ""),
        dist=haversine_nm(home_lat, home_lon, lat, lon),
        bearing=bearing_deg(home_lat, home_lon, lat, lon),
        fix_time=now - age,
    )


def parse_states(data, home_lat, home_lon, now, max_dist=None):
    out = []
    t = data.get("time") or time.time()
    for st in data.get("states") or []:
        ac = parse_state(st, t, home_lat, home_lon, now)
        if ac is None or not ac.hex:
            continue
        if max_dist is not None and ac.dist > max_dist:
            continue
        out.append(ac)
    return out


def seconds_to_utc_midnight(now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    nxt = (now + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return (nxt - now).total_seconds()


def opensky_delay(headers, signed_in):
    """Seconds between queries that make the day's credits last. OpenSky sends
    what's left (X-Rate-Limit-Remaining) but not when it refills, so this
    assumes midnight UTC; a 429 says how long to wait if that's wrong."""
    left = headers.get("X-Rate-Limit-Remaining")
    try:
        left = int(left)
    except (TypeError, ValueError):
        return 86400 / DAILY_CREDITS[signed_in]
    return seconds_to_utc_midnight() / max(1, left - 2)


class OpenSky(Source):
    name = "opensky"

    def __init__(self):
        super().__init__()
        self._token = None   # (client_id, token, monotonic expiry)

    def enabled(self, s):
        return bool(s.get("opensky", True))

    def _bearer(self, cid, secret):
        if self._token and self._token[0] == cid and time.monotonic() < self._token[2]:
            return self._token[1]
        r = http.session().post(TOKEN_URL, timeout=http.TIMEOUT, data={
            "grant_type": "client_credentials", "client_id": cid, "client_secret": secret})
        if r.status_code in (400, 401):
            raise RuntimeError("OpenSky client ID or secret not accepted")
        r.raise_for_status()
        j = r.json()
        life = max(60, int(j.get("expires_in") or 1800))
        self._token = (cid, j["access_token"], time.monotonic() + life - 30)
        return self._token[1]

    def fetch(self, s, lat, lon, radius):
        cid, secret = s.get("opensky_id") or "", s.get("opensky_secret") or ""
        signed_in = bool(cid and secret)
        headers = {"Authorization": f"Bearer {self._bearer(cid, secret)}"} if signed_in else {}
        lamin, lomin, lamax, lomax = query_box(lat, lon, radius)
        r = http.session().get(STATES_URL, headers=headers, timeout=http.TIMEOUT, params={
            "lamin": lamin, "lomin": lomin, "lamax": lamax, "lomax": lomax, "extended": 1})
        if r.status_code == 401 and signed_in:
            self._token = None   # expired early: sign in again next time
            raise RuntimeError("OpenSky sign-in expired")
        if r.status_code == 429:
            try:
                wait = int(r.headers.get("X-Rate-Limit-Retry-After-Seconds"))
            except (TypeError, ValueError):
                wait = 3600
            raise QuotaExceeded(max(30, min(6 * 3600, wait)), "OpenSky")
        r.raise_for_status()
        self.floor = DAY_S / (DAY_SHARE * DAILY_CREDITS[signed_in])   # pokes wait this long
        self.pace = max(opensky_delay(r.headers, signed_in), self.floor)
        return parse_states(r.json(), lat, lon, time.monotonic(), max_dist=radius)
