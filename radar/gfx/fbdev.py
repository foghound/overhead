"""Draw straight into the Linux framebuffer (/dev/fb0), skipping SDL's video.

On a Raspberry Pi 3 running current Raspberry Pi OS Lite, SDL's KMSDRM
driver opens the screen without an error but nothing it draws ever shows
(the 3D path it renders through doesn't reach the panel). The framebuffer
is what the boot text uses, so it always works: the radar renders into an
ordinary pygame Surface and copies it here once a frame.

pygame still runs, on SDL's "dummy" video driver, for fonts, surfaces and
its event queue; touch comes from radar.touch instead of SDL.
"""

import logging
import mmap
import os

import pygame

log = logging.getLogger(__name__)

SYS = "/sys/class/graphics/fb0"
DEV = "/dev/fb0"


def available():
    return os.path.exists(DEV) and os.path.exists(f"{SYS}/virtual_size")


def _read(name):
    with open(f"{SYS}/{name}") as f:
        return f.read().strip()


def masks_for(bpp):
    """pygame masks matching the framebuffer's pixel layout (little-endian)."""
    if bpp == 32:
        return (0x00FF0000, 0x0000FF00, 0x000000FF, 0)     # XRGB8888
    if bpp == 16:
        return (0xF800, 0x07E0, 0x001F, 0)                  # RGB565
    raise ValueError(f"unsupported framebuffer depth: {bpp} bpp")


class Framebuffer:
    """`surface` has the framebuffer's size and pixel format; draw on it, then present()."""

    def __init__(self):
        w, h = (int(v) for v in _read("virtual_size").split(","))
        self.bpp = int(_read("bits_per_pixel"))
        self.stride = int(_read("stride"))
        self.size = (w, h)
        self.surface = pygame.Surface((w, h), 0, self.bpp, masks_for(self.bpp))
        self._fd = os.open(DEV, os.O_RDWR)
        self._map = mmap.mmap(self._fd, self.stride * h)
        self._row = w * self.bpp // 8
        log.info("framebuffer %dx%d, %d bpp, stride %d", w, h, self.bpp, self.stride)

    def present(self):
        buf = self.surface.get_buffer()
        try:
            raw = buf.raw
        finally:
            del buf  # unlock the surface
        pitch = self.surface.get_pitch()
        if pitch == self.stride:
            self._map[:len(raw)] = raw
            return
        row, m = self._row, self._map
        for y in range(self.size[1]):
            m[y * self.stride:y * self.stride + row] = raw[y * pitch:y * pitch + row]

    def close(self):
        try:
            self._map.close()
            os.close(self._fd)
        except (OSError, ValueError):
            pass
