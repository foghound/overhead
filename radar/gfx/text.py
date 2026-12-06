"""Obel Mono (and Antonio, for LCARS) text with letter-spacing and glow, cached.

Everything "light-emitting" (text, symbols, scale) is drawn on black and
added onto the frame with BLEND_RGB_ADD, like phosphor. Rendering text is
the slow part in pygame, so every distinct label is rendered once and kept.
"""

import logging
from collections import OrderedDict

import pygame

from .. import config
from .draw import with_glow

log = logging.getLogger(__name__)

WEIGHT_FILES = {
    "light": "ObelMono-Light.ttf",
    "regular": "ObelMono-Regular.ttf",
    "bold": "ObelMono-Bold.ttf",
    "extrabold": "ObelMono-ExtraBold.ttf",
    "masked": "ObelMonoMasked-Bold.ttf",   # passwords (see tools/build_masked_font.py)
    "cond": "Antonio-Regular.ttf",          # LCARS: tall condensed capitals
    "cond-bold": "Antonio-Bold.ttf",
}

ADD = pygame.BLEND_RGB_ADD


class Text:
    """A rendered label. `ascent` is the baseline's y inside `surf`."""

    __slots__ = ("surf", "ascent", "width", "cap", "pad")

    def __init__(self, surf, ascent, width, cap, pad):
        self.surf, self.ascent, self.width, self.cap, self.pad = surf, ascent, width, cap, pad

    def blit(self, dst, x, baseline, anchor="left", flags=ADD):
        if anchor == "center":
            x -= self.width / 2
        elif anchor == "right":
            x -= self.width
        dst.blit(self.surf, (round(x - self.pad), round(baseline - self.ascent)),
                     special_flags=flags)
        return pygame.Rect(round(x), round(baseline - self.cap), round(self.width), round(self.cap))

    def blit_middle(self, dst, x, cy, anchor="left", flags=ADD):
        """Place so the capitals are vertically centered on cy."""
        return self.blit(dst, x, cy + self.cap / 2, anchor, flags)


COND_WEIGHTS = ("cond", "cond-bold")


def local_lcars_font(local_dir=None):
    """A condensed font the owner dropped into fonts/ for LCARS, or None."""
    d = local_dir or config.LOCAL_FONT_DIR
    for name in config.LCARS_FONT_NAMES:
        if (d / name).is_file():
            return d / name
    return None


class Fonts:
    def __init__(self, font_dir=None, local_dir=None):
        self.dir = font_dir or config.FONT_DIR
        self.lcars_font = local_lcars_font(local_dir)
        if self.lcars_font:
            log.info("LCARS font: %s", self.lcars_font.name)
        self._fonts = {}
        self._cache = OrderedDict()
        self.max_cache = 900

    def font(self, size, weight="bold"):
        key = (size, weight)
        f = self._fonts.get(key)
        if f is None:
            path = self.dir / WEIGHT_FILES.get(weight, WEIGHT_FILES["bold"])
            if weight in COND_WEIGHTS and self.lcars_font:
                path = self.lcars_font     # one weight: used for both
            try:
                f = pygame.font.Font(str(path), size)
            except (OSError, FileNotFoundError):
                log.warning("font %s missing; using pygame default", path.name)
                f = pygame.font.Font(None, round(size * 1.3))
                f.set_bold(weight in ("bold", "extrabold", "cond-bold"))
            self._fonts[key] = f
        return f

    def text(self, s, size, color, weight="bold", tracking=0.0, glow=0, glow_strength=0.6):
        size = max(6, round(size))
        key = (s, size, tuple(color), weight, tracking, glow, glow_strength)
        hit = self._cache.get(key)
        if hit is not None:
            self._cache.move_to_end(key)
            return hit
        f = self.font(size, weight)
        surf, width = self._render(f, s, color, tracking)
        pad = 0
        if glow:
            surf, pad = with_glow(surf, glow, glow_strength)
        cap = f.metrics("H")[0][3] if f.metrics("H")[0] else size * 0.7
        t = Text(surf, f.get_ascent() + pad, width, cap, pad)
        self._cache[key] = t
        if len(self._cache) > self.max_cache:
            self._cache.popitem(last=False)
        return t

    @staticmethod
    def _render(f, s, color, tracking):
        h = f.get_height()
        if not s:
            return pygame.Surface((1, h), 0, 32), 0
        if not tracking:
            surf = _to32(f.render(s, True, color, (0, 0, 0)))
            return surf, surf.get_width()
        advances = [f.size(ch)[0] for ch in s]
        width = sum(advances) + tracking * (len(s) - 1)
        surf = pygame.Surface((max(1, int(width + 2)), h), 0, 32)
        surf.fill((0, 0, 0))
        x = 0.0
        for ch, adv in zip(s, advances):
            if ch != " ":
                surf.blit(f.render(ch, True, color, (0, 0, 0)), (round(x), 0),
                          special_flags=pygame.BLEND_RGB_MAX)
            x += adv + tracking
        return surf, width


def _to32(s):
    out = pygame.Surface(s.get_size(), 0, 32)
    out.blit(s, (0, 0))
    return out
