"""Unit conversion and the short, upper-case formats the display uses."""

FT_PER_M = 3.28084
KMH_PER_KT = 1.852
KM_PER_NM = 1.852


def metric(units):
    return units == "metric"


def altitude(ft, units, ground=False):
    if ground:
        return "GROUND"
    if ft is None:
        return "---"
    if metric(units):
        return f"{round(ft / FT_PER_M)} M"
    return f"{round(ft)} FT"


def altitude_tag(ft, units, ground=False):
    """TCAS-style tag: hundreds of feet (or tens of metres), signed."""
    if ground:
        return "GND"
    if ft is None:
        return "---"
    v = ft / FT_PER_M / 10 if metric(units) else ft / 100
    v = max(0, round(v))
    return f"+{v:03d}"


def speed(kt, units):
    if kt is None:
        return "---"
    if metric(units):
        return f"{round(kt * KMH_PER_KT)} KM/H"
    return f"{round(kt)} KT"


def vertical_speed(fpm, units):
    if fpm is None:
        return "---"
    if metric(units):
        ms = fpm / FT_PER_M / 60
        return f"{ms:+.1f} M/S"
    v = int(round(fpm / 100.0)) * 100
    return f"{v:+d} FPM" if v else "0 FPM"


def distance(nm, units):
    if nm is None:
        return "---"
    if metric(units):
        return f"{nm * KM_PER_NM:.1f} KM"
    return f"{nm:.1f} NM"


def range_label(nm, units):
    """Range for the subheader; the scale stays in NM like a real ND."""
    return f"{nm:g}"


def heading(deg):
    if deg is None:
        return "---"
    return f"{round(deg) % 360:03d}°"


def temp(t, units, suffix=True):
    if t is None:
        return "--"
    s = f"{round(t)}°"
    if suffix:
        s += "C" if metric(units) else "F"
    return s
