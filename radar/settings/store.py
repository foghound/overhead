"""Load, validate and save settings.json (never committed to the repo).

The display loop and the web server share one Store. Writers go through
update(), which validates, saves atomically and bumps `revision` so the
display notices the change on its next frame.
"""

import copy
import json
import logging
import os
import re
import secrets
import threading
import time

from .. import config
from ..greeting import HOLIDAY_IDS, parse_birthday
from ..themes import LCARS_PALETTES, THEMES

log = logging.getLogger(__name__)

FILTER_KEYS = ["airliners", "small", "helicopters", "military", "balloons",
               "gliders", "drones", "ground", "unknown"]

DEFAULTS = {
    "name": "",               # shown after the greeting: "GOOD MORNING, <NAME>"
    "birthday": "",
    "greeting": True,
    "holiday_country": "US",  # set from the home address when it's found
    "holiday_state": "",      # likewise: "VA", "DC"... (Election Day greeting)
    "holidays": {},           # {holiday id: False} turns one off; missing means on
    "address": "",
    "lat": None,
    "lon": None,
    "location_label": "",
    "range_nm": 30,
    "view": "arc",            # arc (forward 100 deg, like the mockups) | rose (full 360)
    "arc_heading": 0,         # which way the arc faces, degrees true
    "style": "cockpit",       # cockpit | console | lcars
    "theme": "neon",
    "lcars_palette": "standard",   # the LCARS style's own PALETTE
    "refresh_s": 10,
    "units": "imperial",      # imperial | metric
    "clock": "24",            # 24 (19:42) | 12 (7:42 PM)
    "scanlines": False,
    "glow": "soft",           # off | soft | full
    "filters": {"airliners": True, "small": True, "helicopters": True, "military": True,
                "balloons": False, "gliders": False, "drones": False, "ground": False,
                "unknown": True},
    "squawk_show_all": False,
    "squawk_vfr": False,
    "squawk_highlight": [],
    "sleep_enabled": True,
    "sleep_time": "23:00",
    "wake_time": "06:00",
    "auto_dim": True,
    "dim_level": 40,          # percent brightness while dimmed
    "pixel_shift": True,
    "cycle_min": 5,           # swap radar and weather every N minutes (0 = off)
    "adsb_key": "",           # your own adsb.lol API key; never shown back, never logged
    "airports": True,         # airport symbols on the radar
    "opensky": True,          # also poll OpenSky and merge (anonymous without an account)
    "opensky_id": "",         # your own OpenSky API client ID and secret; same rules
    "opensky_secret": "",
    "seen_version": "",       # the version that last ran ("NOW WITH FEWER BUGS!" after an update)
    "setup_pending": False,   # True: the next start opens the welcome setup (MENU > START OVER)
    # Advanced, only editable in settings.json:
    "adsb_url": "https://api.adsb.lol/v2/point/{lat}/{lon}/{radius}",
    "screen_off_cmd": "",
    "screen_on_cmd": "",
}

PRIVATE_KEYS = {"web_key", "adsb_key", "opensky_id", "opensky_secret"}
# RESET ALL SETTINGS keeps these: the phone's pairing key, API keys, the
# settings.json-only ones, and which version last ran.
RESET_KEEPS = ("web_key", "seen_version", "adsb_key", "opensky_id", "opensky_secret", "adsb_url",
               "screen_off_cmd", "screen_on_cmd")
API_KEY_RE = re.compile(r"^[\x21-\x7e]{0,200}$")   # printable, no spaces


def key_hint(key):
    """What the phone page shows for a saved key: its last 4 characters."""
    if not key:
        return ""
    return "••••" + (key[-4:] if len(key) >= 12 else "")
REFRESH_CHOICES = (5, 10, 30)
DIM_CHOICES = (20, 40, 60)
CYCLE_CHOICES = (0, 1, 2, 5, 10, 15, 30)
SQUAWK_RE = re.compile(r"^[0-7]{4}$")
TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


class ValidationError(ValueError):
    def __init__(self, errors):
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


def _bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return bool(v)


def validate(patch, current):
    """Return a cleaned copy of `patch`; raise ValidationError on bad values.

    Unknown keys are dropped. Only keys present in the patch are returned.
    """
    out, err = {}, {}
    for key, val in patch.items():
        try:
            if key == "name":
                val = str(val).strip()[:16]
                out[key] = val
            elif key == "birthday":
                val = str(val or "").strip()
                if val and not parse_birthday(val):
                    raise ValueError("use MM/DD")
                if val:
                    m, d = parse_birthday(val)
                    val = f"{m:02d}/{d:02d}"
                out[key] = val
            elif key in ("greeting", "scanlines", "squawk_show_all", "squawk_vfr",
                         "sleep_enabled", "auto_dim", "pixel_shift", "opensky", "airports",
                         "setup_pending"):
                out[key] = _bool(val)
            elif key == "holiday_country":
                out[key] = str(val).strip().upper()[:2] or "US"
            elif key == "holiday_state":
                val = str(val or "").strip().upper()
                out[key] = val if val.isalnum() and len(val) <= 3 else ""
            elif key == "address":
                out[key] = str(val).strip()[:200]
            elif key in ("lat", "lon"):
                if val is None or val == "":
                    out[key] = None
                else:
                    f = float(val)
                    lim = 90 if key == "lat" else 180
                    if not -lim <= f <= lim:
                        raise ValueError("out of range")
                    out[key] = round(f, 5)
            elif key == "location_label":
                out[key] = str(val)[:120]
            elif key == "range_nm":
                v = int(val)
                if v not in config.RANGES_NM:
                    raise ValueError(f"choose one of {config.RANGES_NM}")
                out[key] = v
            elif key == "view":
                if val not in ("arc", "rose"):
                    raise ValueError("arc or rose")
                out[key] = val
            elif key == "arc_heading":
                out[key] = int(round(float(val))) % 360
            elif key == "style":
                if val not in ("cockpit", "console", "lcars"):
                    raise ValueError("cockpit, console or lcars")
                out[key] = val
            elif key == "theme":
                if val not in THEMES:
                    raise ValueError("unknown palette")
                out[key] = val
            elif key == "lcars_palette":
                if val not in LCARS_PALETTES:
                    raise ValueError("unknown LCARS palette")
                out[key] = val
            elif key == "refresh_s":
                v = int(val)
                if v not in REFRESH_CHOICES:
                    raise ValueError(f"choose one of {REFRESH_CHOICES}")
                out[key] = v
            elif key == "glow":
                if val not in ("off", "soft", "full"):
                    raise ValueError("off, soft or full")
                out[key] = val
            elif key == "cycle_min":
                v = int(val)
                if v not in CYCLE_CHOICES:
                    raise ValueError(f"choose one of {CYCLE_CHOICES}")
                out[key] = v
            elif key == "clock":
                val = str(val)
                if val not in ("12", "24"):
                    raise ValueError("12 or 24")
                out[key] = val
            elif key == "units":
                if val not in ("imperial", "metric"):
                    raise ValueError("imperial or metric")
                out[key] = val
            elif key == "filters":
                f = dict(current.get("filters", DEFAULTS["filters"]))
                for fk, fv in dict(val).items():
                    if fk in FILTER_KEYS:
                        f[fk] = _bool(fv)
                out[key] = f
            elif key == "holidays":
                h = dict(current.get("holidays") or {})
                for hk, hv in dict(val).items():
                    if hk in HOLIDAY_IDS:
                        h[hk] = _bool(hv)
                # only the ones turned off need keeping
                out[key] = {hk: False for hk in HOLIDAY_IDS if h.get(hk) is False}
            elif key == "seen_version":
                out[key] = str(val or "").strip()[:32]
            elif key == "squawk_highlight":
                if isinstance(val, str):
                    val = re.split(r"[\s,;]+", val.strip("[] "))
                codes = []
                for c in val:
                    c = str(c).strip()
                    if not c:
                        continue
                    if not SQUAWK_RE.match(c):
                        raise ValueError(f"'{c}' is not a squawk (4 digits 0-7)")
                    if c not in codes:
                        codes.append(c)
                out[key] = codes[:20]
            elif key in ("sleep_time", "wake_time"):
                m = TIME_RE.match(str(val).strip())
                if not m:
                    raise ValueError("use HH:MM")
                out[key] = f"{int(m.group(1)):02d}:{m.group(2)}"
            elif key == "dim_level":
                v = int(val)
                if not 5 <= v <= 100:
                    raise ValueError("5 to 100")
                out[key] = v
            elif key in ("adsb_key", "opensky_id", "opensky_secret"):
                v = str(val).strip()
                if not API_KEY_RE.match(v):
                    raise ValueError("doesn't look like an API key")
                out[key] = v
            elif key in ("adsb_url", "screen_off_cmd", "screen_on_cmd"):
                out[key] = str(val)
        except ValidationError:
            raise
        except (TypeError, ValueError) as e:
            err[key] = str(e) or "invalid"
    if err:
        raise ValidationError(err)
    return out


class Store:
    def __init__(self, path=None):
        self.path = path or config.SETTINGS_PATH
        self._lock = threading.RLock()
        self.revision = 0
        self._data = self._load()
        if not self._data.get("web_key"):
            self._data["web_key"] = secrets.token_urlsafe(9)
            self._save()

    def _load(self):
        data = copy.deepcopy(DEFAULTS)
        try:
            with open(self.path, encoding="utf-8") as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                raise ValueError("settings.json is not an object")
        except FileNotFoundError:
            return data
        except (OSError, ValueError) as e:
            bad = f"{self.path}.bad-{int(time.time())}"
            log.warning("settings.json unreadable (%s); keeping a copy at %s", e, bad)
            try:
                os.replace(self.path, bad)
            except OSError:
                pass
            return data
        key = raw.pop("web_key", None)
        try:
            data.update(validate(raw, data))
        except ValidationError as e:
            log.warning("ignoring bad settings: %s", e)
            for k in list(raw):
                try:
                    data.update(validate({k: raw[k]}, data))
                except ValidationError:
                    pass
        if key:
            data["web_key"] = str(key)
        return data

    def _save(self):
        # Only what differs from the defaults, so a default changed in a later
        # release still reaches settings nobody picked by hand.
        out = {k: v for k, v in self._data.items() if k not in DEFAULTS or v != DEFAULTS[k]}
        tmp = f"{self.path}.tmp"
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            try:
                os.chmod(tmp, 0o600)  # holds API keys: owner only
            except OSError:
                pass
            json.dump(out, f, indent=2, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)

    def get(self, key, default=None):
        with self._lock:
            v = self._data.get(key, default)
            return copy.deepcopy(v)

    def snapshot(self, public=False):
        with self._lock:
            d = copy.deepcopy(self._data)
        if public:
            d["adsb_key_hint"] = key_hint(d.get("adsb_key"))
            d["opensky_hint"] = key_hint(d.get("opensky_secret")) if d.get("opensky_id") else ""
            for k in PRIVATE_KEYS:
                d.pop(k, None)
        return d

    def update(self, patch):
        """Validate and apply `patch`; returns the changed keys."""
        with self._lock:
            clean = validate(patch, self._data)
            changed = [k for k, v in clean.items() if self._data.get(k) != v]
            if changed:
                self._data.update(clean)
                self._save()
                self.revision += 1
            return changed

    def reset(self, keep=RESET_KEEPS):
        """Back to DEFAULTS, keeping the `keep` keys; returns the changed keys."""
        with self._lock:
            new = copy.deepcopy(DEFAULTS)
            for k in keep:
                if k in self._data:
                    new[k] = copy.deepcopy(self._data[k])
            new["web_key"] = self._data["web_key"]
            changed = sorted(k for k in set(self._data) | set(new)
                             if self._data.get(k) != new.get(k))
            if changed:
                self._data = new
                self._save()
                self.revision += 1
            return changed

    @property
    def web_key(self):
        return self._data["web_key"]
