"""An airport's INBOUND / OUTBOUND lists, from the planes on the radar.

No timetable: a plane is INBOUND when its route (from adsbdb, a best guess)
ends at the airport and OUTBOUND when it starts there. Planes without a
route, like most private and training flights, aren't on either list.
"""

import math
from dataclasses import dataclass, field


@dataclass
class BoardRow:
    track: object        # model.Track
    other: str           # where it's coming from (INBOUND) or going to (OUTBOUND)
    gap_nm: float        # distance from the airport


@dataclass
class Board:
    inbound: list = field(default_factory=list)
    outbound: list = field(default_factory=list)
    pending: int = 0     # routes still being looked up


def same_airport(route_ap, airport):
    """Does a route's airport (adsbdb: ICAO + IATA) match one on the scope?"""
    if route_ap is None:
        return False
    if airport.icao and route_ap.icao:
        return route_ap.icao.upper() == airport.icao.upper()
    return bool(airport.iata and route_ap.iata and route_ap.iata.upper() == airport.iata.upper())


def gap_nm(d1, b1, d2, b2):
    """Distance between two points given as (distance, bearing) from home.
    Flat-earth is plenty at radar ranges."""
    a = math.radians(b1 - b2)
    return math.sqrt(max(0.0, d1 * d1 + d2 * d2 - 2 * d1 * d2 * math.cos(a)))


def short_code(ap):
    return (ap.iata or ap.icao or "---") if ap else "---"


def build(airport, ap_dist, ap_bearing, tracks, routes):
    """Board for one airport. routes.get() queues lookups it doesn't have yet,
    behind any plane someone tapped."""
    board = Board()
    for t in tracks:
        if not t.ac.callsign:
            continue
        status, route = routes.get(t.ac.callsign, urgent=False)
        if status == "pending":
            board.pending += 1
            continue
        if status != "ok" or route is None:
            continue
        gap = gap_nm(t.dist, t.bearing, ap_dist, ap_bearing)
        if same_airport(route.dest, airport):
            board.inbound.append(BoardRow(t, short_code(route.origin), gap))
        elif same_airport(route.origin, airport):
            board.outbound.append(BoardRow(t, short_code(route.dest), gap))
    board.inbound.sort(key=lambda r: r.gap_nm)     # nearest the airport first
    board.outbound.sort(key=lambda r: r.gap_nm)
    return board
