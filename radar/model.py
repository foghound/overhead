"""Turns raw aircraft into what the display shows: filtered tracks with a
TCAS-style threat level, plus the alert lines for the top-right corner.
Pure logic, no pygame, so it can be tested anywhere."""

from dataclasses import dataclass

from . import units as U
from .data.aircraft import COLOR_FOR_KIND, EMERGENCY_SQUAWKS, kind, passes_filter

# Traffic symbol rules for a ground observer (TCAS thresholds don't apply).
CLOSE_NM, CLOSE_FT = 4.0, 6000       # amber circle ("TA")
NEAR_NM, NEAR_FT = 12.0, 10000       # filled diamond ("proximate")
CLIMB_FPM = 500                      # arrow on the altitude tag beyond this

THREAT_ORDER = {"other": 0, "near": 1, "close": 2, "emergency": 3}


@dataclass
class Track:
    ac: object
    dist: float
    bearing: float
    kind: str
    color: str          # theme traffic key
    threat: str         # other | near | close | emergency
    show_squawk: bool
    highlight: bool

    @property
    def hex(self):
        return self.ac.hex


def threat(ac, dist):
    if ac.is_emergency:
        return "emergency"
    if ac.on_ground:
        return "other"
    alt = ac.alt if ac.alt is not None else 99999
    if dist <= CLOSE_NM and alt <= CLOSE_FT:
        return "close"
    if dist <= NEAR_NM and alt <= NEAR_FT:
        return "near"
    return "other"


def build_tracks(aircraft, now, settings):
    rng = settings["range_nm"]
    filters = settings["filters"]
    highlight = set(settings.get("squawk_highlight") or [])
    out = []
    for ac in aircraft:
        dist, brg = ac.position_at(now)
        if dist > rng:
            continue
        if not passes_filter(ac, filters):
            continue
        k = kind(ac)
        sq = ac.squawk
        show = bool(sq) and (settings.get("squawk_show_all") or ac.is_emergency or sq in highlight
                             or (settings.get("squawk_vfr") and sq == "1200"))
        out.append(Track(ac, dist, brg, k, COLOR_FOR_KIND[k], threat(ac, dist), show,
                         sq in highlight))
    # draw order: far/benign first, alerts on top
    out.sort(key=lambda t: (THREAT_ORDER[t.threat], -t.dist))
    return out


def alerts(tracks, units, limit=3):
    """Top-right lines: [(text, role)], most urgent first."""
    lines = []
    for t in sorted((t for t in tracks if t.threat == "emergency"), key=lambda t: t.dist):
        code = t.ac.squawk if t.ac.squawk in EMERGENCY_SQUAWKS else "EMRG"
        lines.append((f"SQK {code} {t.ac.label}", "emergency"))
    close = sorted((t for t in tracks if t.threat == "close"), key=lambda t: t.dist)
    if close:
        t = close[0]
        d = t.dist * U.KM_PER_NM if U.metric(units) else t.dist
        unit = "KM" if U.metric(units) else "NM"
        lines.append((f"TFC {d:.0f} {unit} {t.ac.label}", "alert"))
    for t in sorted((t for t in tracks if t.highlight and t.threat != "emergency"),
                    key=lambda t: t.dist):
        lines.append((f"SQK {t.ac.squawk} {t.ac.label}", "warn"))
    return lines[:limit]


def altitude_tag(track, units):
    ac = track.ac
    tag = U.altitude_tag(ac.alt, units, ac.on_ground)
    if ac.vrate is not None and not ac.on_ground:
        if ac.vrate > CLIMB_FPM:
            tag += "↑"
        elif ac.vrate < -CLIMB_FPM:
            tag += "↓"
    return tag
