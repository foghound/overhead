"""Read the touchscreen straight from Linux (/dev/input/event*).

Used with the framebuffer display (radar.gfx.fbdev), where SDL isn't
driving the screen and so never sees the touches. Turns the kernel's touch
reports into objects shaped like pygame's FINGERDOWN / FINGERMOTION /
FINGERUP events (touch_id, finger_id, x and y from 0 to 1), so App.finger()
handles them exactly as it handles SDL's.

Handles both multi-touch panels (slots, so pinch works) and single-touch
ones (ABS_X / ABS_Y + BTN_TOUCH).
"""

import logging
import os
import struct
import time
from types import SimpleNamespace

log = logging.getLogger(__name__)

EV_SYN, EV_KEY, EV_ABS = 0x00, 0x01, 0x03
SYN_REPORT, SYN_DROPPED = 0, 3
BTN_TOUCH = 0x14A
ABS_X, ABS_Y = 0x00, 0x01
ABS_MT_SLOT, ABS_MT_POSITION_X, ABS_MT_POSITION_Y, ABS_MT_TRACKING_ID = 0x2F, 0x35, 0x36, 0x39

# struct input_event as this process sees it: (time sec, usec, type, code, value).
# A 32-bit process gets the 16-byte layout even on a 64-bit kernel.
EVENT = struct.Struct("llHHi")


def _ioc_read(nr, size):
    return (2 << 30) | (size << 16) | (ord("E") << 8) | nr


def abs_info(fd, code):
    """(value, min, max) of an absolute axis, from EVIOCGABS."""
    import fcntl  # Linux only; imported here so the parser still loads elsewhere
    buf = bytearray(24)
    fcntl.ioctl(fd, _ioc_read(0x40 + code, 24), buf)
    value, lo, hi, *_ = struct.unpack("6i", buf)
    return value, lo, hi


def abs_range(fd, code):
    return abs_info(fd, code)[1:]


REOPEN_S = 2.0   # how often to look for the touchscreen again after it disappears


def _bits(text, word_bits):
    """Set bit numbers in a sysfs capability mask ("1000 0 1f", most significant word first)."""
    out = set()
    for i, word in enumerate(reversed(text.split())):
        v = int(word, 16)
        for b in range(word_bits):
            if v >> b & 1:
                out.add(i * word_bits + b)
    return out


def find_device(root="/sys/class/input"):
    """The first event device that reports touch positions, or None."""
    word_bits = 64 if os.uname().machine in ("aarch64", "x86_64", "arm64") else 32
    try:
        names = sorted(n for n in os.listdir(root) if n.startswith("event"))
    except OSError:
        return None
    for n in sorted(names, key=lambda n: int(n[5:] or 0)):
        caps = f"{root}/{n}/device/capabilities"
        try:
            with open(f"{caps}/abs") as f:
                abs_bits = _bits(f.read(), word_bits)
            with open(f"{caps}/key") as f:
                key_bits = _bits(f.read(), word_bits)
        except OSError:
            continue
        mt = {ABS_MT_POSITION_X, ABS_MT_POSITION_Y} <= abs_bits
        st = {ABS_X, ABS_Y} <= abs_bits and BTN_TOUCH in key_bits
        if mt or st:
            return f"/dev/input/{n}", mt
    return None


class TouchInput:
    """Finger events from one touchscreen.

    Copes with the two ways a touch can go missing: the kernel dropping
    events because the radar was busy (SYN_DROPPED: every finger is lifted
    and tracking starts over) and the USB device resetting (it is looked for
    again every couple of seconds).
    """

    def __init__(self, path, multitouch, finger_types):
        self.down, self.motion, self.up = finger_types
        self.fd = None
        self._retry_at = 0.0
        self._attach(path, multitouch)

    def _attach(self, path, multitouch):
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        try:
            xa, ya = (ABS_MT_POSITION_X, ABS_MT_POSITION_Y) if multitouch else (ABS_X, ABS_Y)
            xr, yr = abs_range(fd, xa), abs_range(fd, ya)
        except OSError:
            os.close(fd)
            raise
        self.path, self.mt, self.fd, self.xr, self.yr = path, multitouch, fd, xr, yr
        self._reset()
        log.info("touch: %s (%s), x %s, y %s", path, "multi" if multitouch else "single", xr, yr)

    def _reset(self):
        self._pending = b""
        self.slot = 0
        self.slots = {}       # slot -> {"id", "x", "y", "changed", "new", "gone", "live"}
        self.st_down = False  # single-touch: finger on the glass
        self.st_was = False
        self.st_xy = [0, 0]
        self.dropping = False  # skipping events until the next SYN_REPORT

    @classmethod
    def open(cls, finger_types):
        found = find_device()
        if not found:
            log.warning("touch: no touchscreen found")
            return None
        try:
            return cls(found[0], found[1], finger_types)
        except OSError as e:
            log.warning("touch: can't read %s: %s", found[0], e)
            return None

    def _norm(self, v, rng):
        lo, hi = rng
        return min(1.0, max(0.0, (v - lo) / ((hi - lo) or 1)))

    def _event(self, kind, fid, x, y):
        return SimpleNamespace(type=kind, touch_id=0, finger_id=fid,
                               x=self._norm(x, self.xr), y=self._norm(y, self.yr))

    def release_all(self):
        """Lift every finger the app was told about, and forget them."""
        out = [self._event(self.up, slot, s["x"], s["y"])
               for slot, s in self.slots.items() if s["live"]]
        if self.st_was:
            out.append(self._event(self.up, 0, *self.st_xy))
        self.slots = {}
        self.st_down = self.st_was = False
        return out

    def _close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None

    def _reconnect(self):
        now = time.monotonic()
        if now < self._retry_at:
            return
        self._retry_at = now + REOPEN_S
        found = find_device()
        if found:
            try:
                self._attach(*found)
            except OSError:
                pass

    def read(self):
        """Finger events since the last call (never blocks)."""
        if self.fd is None:
            self._reconnect()
            return []
        try:
            data = self._pending + os.read(self.fd, EVENT.size * 64)
        except BlockingIOError:
            return []
        except OSError as e:
            log.warning("touch: lost %s (%s); looking for it again", self.path, e)
            self._close()
            self._retry_at = time.monotonic() + REOPEN_S
            return self.release_all()
        n = len(data) // EVENT.size * EVENT.size
        self._pending = data[n:]
        out = []
        for off in range(0, n, EVENT.size):
            _s, _u, typ, code, val = EVENT.unpack_from(data, off)
            out.extend(self.feed(typ, code, val))
        return out

    def feed(self, typ, code, val):
        """One kernel event in; finger events out (on each SYN_REPORT)."""
        if typ == EV_SYN and code == SYN_DROPPED:
            # the kernel's queue overflowed: some lifts may be gone. Start over;
            # a finger still on the glass is ignored until it lifts.
            self.dropping = True
            return self.release_all()
        if self.dropping:
            if typ == EV_SYN and code == SYN_REPORT:
                self.dropping = False
                if self.mt and self.fd is not None:
                    try:
                        self.slot = abs_info(self.fd, ABS_MT_SLOT)[0]
                    except OSError:
                        pass
            return []
        if self.mt:
            if typ == EV_ABS:
                if code == ABS_MT_SLOT:
                    self.slot = val
                    return []
                s = self.slots.setdefault(self.slot, {"id": None, "x": 0, "y": 0, "changed": False,
                                                      "new": False, "gone": False, "live": False})
                if code == ABS_MT_TRACKING_ID:
                    if val < 0:
                        s["gone"] = True
                    else:
                        s.update(id=val, new=True, gone=False)
                elif code == ABS_MT_POSITION_X:
                    s["x"] = val
                elif code == ABS_MT_POSITION_Y:
                    s["y"] = val
                s["changed"] = True
            elif typ == EV_SYN and code == SYN_REPORT:
                out = []
                for slot, s in list(self.slots.items()):
                    if not s["changed"]:
                        continue
                    s["changed"] = False
                    if s["id"] is None:          # a finger we never saw land
                        if s["gone"]:
                            del self.slots[slot]
                        continue
                    xy = (s["x"], s["y"])
                    if s["gone"]:
                        if not s["live"]:        # down and up in one report: still a tap
                            out.append(self._event(self.down, slot, *xy))
                        out.append(self._event(self.up, slot, *xy))
                        del self.slots[slot]
                    elif s["new"]:
                        if s["live"]:            # a new finger took the slot before the lift arrived
                            out.append(self._event(self.up, slot, *xy))
                        out.append(self._event(self.down, slot, *xy))
                        s.update(new=False, live=True)
                    else:
                        out.append(self._event(self.motion, slot, *xy))
                return out
            return []
        # single touch
        if typ == EV_KEY and code == BTN_TOUCH:
            self.st_down = bool(val)
        elif typ == EV_ABS and code in (ABS_X, ABS_Y):
            self.st_xy[code] = val
        elif typ == EV_SYN and code == SYN_REPORT:
            x, y = self.st_xy
            was, self.st_was = self.st_was, self.st_down
            if self.st_down and not was:
                return [self._event(self.down, 0, x, y)]
            if self.st_down:
                return [self._event(self.motion, 0, x, y)]
            if was:
                return [self._event(self.up, 0, x, y)]
        return []
