"""Aircraft type icons (radar/assets/icons/): which one a plane gets, and
the picture itself, tinted to a palette color.

The icons are white on a transparent background, 256 x 256. They come from
tar1090's markers (GPL-2.0-or-later) and Tabler Icons (MIT), not under the
repo's MIT license: see radar/assets/icons/LICENSES.txt.
"""

import logging

from . import config

log = logging.getLogger(__name__)

# ADS-B emitter category -> icon
CATEGORY_ICON = {
    "A1": "small_prop", "A2": "small_jet", "A3": "airliner", "A4": "airliner",
    "A5": "heavy", "A6": "fast_jet", "A7": "helicopter",
    "B1": "glider", "B2": "balloon", "B3": "glider", "B4": "ultralight", "B6": "drone",
    "C1": "ground_vehicle", "C2": "ground_vehicle", "C3": "ground_vehicle",
}
# No category to go by: the broad kind (data/aircraft.py kind()) decides
KIND_ICON = {
    "light": "small_prop", "large": "airliner", "heavy": "heavy", "military": "fast_jet",
    "rotor": "helicopter", "glider": "glider", "balloon": "balloon", "drone": "drone",
    "ground": "ground_vehicle", "unknown": "ufo_unknown",
}
# What the panel calls each one
ICON_LABEL = {
    "small_prop": "SMALL PROP", "small_jet": "SMALL JET", "airliner": "AIRLINER",
    "heavy": "HEAVY", "fast_jet": "FAST JET", "helicopter": "HELICOPTER", "glider": "GLIDER",
    "balloon": "BALLOON", "ultralight": "ULTRALIGHT", "drone": "DRONE",
    "ground_vehicle": "GROUND VEHICLE", "ufo_unknown": "UNKNOWN TYPE",
}
ICONS = tuple(ICON_LABEL)


def icon_for(ac, kind):
    """The icon name for an aircraft and its kind."""
    name = CATEGORY_ICON.get((ac.category or "").upper())
    return name or KIND_ICON.get(kind, "ufo_unknown")


def icon_label(ac, kind):
    """KIND · TYPE line under the callsign, e.g. "AIRLINER · A321"."""
    name = icon_for(ac, kind)
    word = "MILITARY" if ac.military and name in ("airliner", "heavy", "fast_jet") else \
        ICON_LABEL[name]
    return f"{word} · {ac.type}" if ac.type else word


class IconCache:
    """Icons loaded once, then scaled and tinted per (name, size, color)."""

    def __init__(self, icon_dir=None):
        self.dir = icon_dir or config.ICON_DIR
        self._raw = {}
        self._made = {}

    def _load(self, name):
        if name not in self._raw:
            import pygame
            try:
                img = pygame.image.load(str(self.dir / f"{name}.png"))
                try:
                    img = img.convert_alpha()
                except pygame.error:     # no display yet (tests): keep it as loaded
                    pass
                self._raw[name] = img
            except (OSError, pygame.error) as e:
                log.warning("icon %s: %s", name, e)
                self._raw[name] = None
        return self._raw[name]

    def get(self, name, size, color):
        """A size x size picture of the icon in `color`, or None if it's missing."""
        key = (name, size, tuple(color))
        if key in self._made:
            return self._made[key]
        import pygame
        raw = self._load(name)
        surf = None
        if raw is not None:
            surf = pygame.transform.smoothscale(raw, (size, size))
            # white * color = color; the alpha (the shape) stays as it is
            surf.fill((*color[:3], 255), special_flags=pygame.BLEND_RGBA_MULT)
        if len(self._made) > 64:
            self._made.clear()
        self._made[key] = surf
        return surf


ICON_CACHE = IconCache()
