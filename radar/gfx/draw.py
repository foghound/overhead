"""Drawing primitives: antialiased arcs and lines, dashes, blur and glow.

Angles are screen bearings in degrees: 0 points up, increasing clockwise,
matching compass bearings on a north-up display.
"""

import math

import pygame


def mix(a, b, t):
    """Blend color a toward b by t (0 = a, 1 = b)."""
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def fade(c, k):
    """Scale a color's brightness (opacity on a black, additive layer)."""
    return tuple(max(0, min(255, round(v * k))) for v in c[:3])


def polar(cx, cy, r, bearing):
    a = math.radians(bearing)
    return cx + r * math.sin(a), cy - r * math.cos(a)


def arc_points(cx, cy, r, b0, b1, step=1.0):
    n = max(2, int(abs(b1 - b0) / step) + 1)
    return [polar(cx, cy, r, b0 + (b1 - b0) * i / (n - 1)) for i in range(n)]


def line(surf, color, p0, p1, width=1):
    width = max(1, round(width))
    if width == 1:
        pygame.draw.aaline(surf, color, p0, p1)
    else:
        pygame.draw.line(surf, color, p0, p1, width)
        pygame.draw.aaline(surf, color, p0, p1)


def polyline(surf, color, pts, width=1, closed=False):
    width = max(1, round(width))
    if width > 1:
        pygame.draw.lines(surf, color, closed, pts, width)
    pygame.draw.aalines(surf, color, closed, pts)


def arc(surf, color, cx, cy, r, b0, b1, width=1):
    width = max(1, round(width))
    for k in range(width):  # concentric aalines make a smooth thick arc
        pygame.draw.aalines(surf, color, False, arc_points(cx, cy, r - k + (width - 1) / 2, b0, b1))


def dashed_arc(surf, color, cx, cy, r, b0, b1, dash, gap, width=1):
    if r <= 0:
        return
    total = math.radians(b1 - b0) * r
    s = 0.0
    while s < total:
        e = min(s + dash, total)
        a0 = b0 + math.degrees(s / r)
        a1 = b0 + math.degrees(e / r)
        if width <= 1.2:
            pygame.draw.aalines(surf, color, False, arc_points(cx, cy, r, a0, a1, 0.5))
        else:
            arc(surf, color, cx, cy, r, a0, a1, width)
        s += dash + gap


def dashed_line(surf, color, p0, p1, dash, gap, width=1):
    x0, y0 = p0
    x1, y1 = p1
    length = math.hypot(x1 - x0, y1 - y0)
    if length == 0:
        return
    ux, uy = (x1 - x0) / length, (y1 - y0) / length
    s = 0.0
    while s < length:
        e = min(s + dash, length)
        line(surf, color, (x0 + ux * s, y0 + uy * s), (x0 + ux * e, y0 + uy * e), width)
        s += dash + gap


def blur(surf, radius):
    """Cheap blur: shrink and grow with smoothscale, twice."""
    w, h = surf.get_size()
    f = max(2, int(radius))
    out = surf
    for _ in range(2):
        small = pygame.transform.smoothscale(out, (max(1, w // f), max(1, h // f)))
        out = pygame.transform.smoothscale(small, (w, h))
    return out


def with_glow(surf, radius, strength=0.6):
    """Return (surface with a soft halo, padding added on each side).

    Input and output are opaque surfaces drawn on black, for additive blits.
    """
    pad = int(radius * 2)
    w, h = surf.get_size()
    big = pygame.Surface((w + pad * 2, h + pad * 2), 0, 32)
    big.fill((0, 0, 0))
    big.blit(surf, (pad, pad))
    halo = blur(big, radius)
    k = max(0, min(255, round(255 * strength)))
    halo.fill((k, k, k), special_flags=pygame.BLEND_RGB_MULT)
    halo.blit(big, (0, 0), special_flags=pygame.BLEND_RGB_MAX)
    return halo, pad


def layer_glow(surf, radius=2, strength=0.55):
    """Glow a whole layer in place (same size), e.g. the compass scale."""
    halo = blur(surf, radius)
    k = max(0, min(255, round(255 * strength)))
    halo.fill((k, k, k), special_flags=pygame.BLEND_RGB_MULT)
    surf.blit(halo, (0, 0), special_flags=pygame.BLEND_RGB_MAX)
    return surf
