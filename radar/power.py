"""Sleep schedule, auto-dim, pixel shift and turning the panel on and off.

The Elecrow's backlight (PWM) isn't reachable from the Pi for now, so:
  * "dim" darkens the rendered image (always works),
  * "off" renders black and also tries, in order: a backlight in
    /sys/class/backlight, the screen_off_cmd/screen_on_cmd from
    settings.json, then `vcgencmd display_power`.
"""

import datetime as dt
import glob
import logging
import shlex
import shutil
import subprocess
import time

log = logging.getLogger(__name__)

WAKE_ON_TAP_S = 300        # a tap during sleep hours keeps the screen on this long
DIM_AFTER_TOUCH_S = 60     # don't auto-dim right after someone used it
SHIFT_EVERY_S = 180
SHIFT_PATTERN = [(0, 0), (2, 0), (2, 2), (0, 2), (-2, 2), (-2, 0), (-2, -2), (0, -2), (2, -2)]
FADE_PER_S = 0.8           # brightness change speed (fraction per second)


def parse_hhmm(s):
    h, m = s.split(":")
    return dt.time(int(h), int(m))


def in_window(now_t, start, end):
    """True if now_t falls in [start, end), which may cross midnight."""
    if start == end:
        return False
    if start < end:
        return start <= now_t < end
    return now_t >= start or now_t < end


class Backlight:
    def __init__(self):
        paths = glob.glob("/sys/class/backlight/*/brightness")
        self.path = paths[0] if paths else None
        self.max = 255
        if self.path:
            try:
                with open(self.path.replace("brightness", "max_brightness")) as f:
                    self.max = int(f.read().strip())
            except (OSError, ValueError):
                pass

    def set(self, frac):
        if not self.path:
            return False
        try:
            with open(self.path, "w") as f:
                f.write(str(max(0, min(self.max, round(self.max * frac)))))
            return True
        except OSError as e:
            log.info("backlight write failed: %s", e)
            self.path = None
            return False


class PowerManager:
    def __init__(self):
        self.backlight = Backlight()
        self.state = "on"            # on | dim | sleep
        self.level = 1.0             # current rendered brightness
        self.woken_until = 0.0
        self.last_touch = time.monotonic()
        self.forced = False          # manual "sleep now"
        self._prev_scheduled = False
        self._panel_on = True
        self.fading = False

    def touch(self):
        """Register a tap. Returns True if it only woke the screen."""
        now = time.monotonic()
        self.last_touch = now
        if self.state == "sleep":
            self.woken_until = now + WAKE_ON_TAP_S
            self.forced = False
            return True
        return False

    def sleep_now(self):
        """Manual sleep: lasts until a tap or the schedule's next wake time."""
        self.forced = True
        self.woken_until = 0.0

    def target(self, settings, wall, has_traffic, screen, clock_ok=True):
        now = time.monotonic()
        scheduled = False
        # an unsynced clock (just booted, no Wi-Fi yet) could put the screen
        # to sleep at noon: ignore the schedule until the time is known
        if clock_ok and settings.get("sleep_enabled", True):
            try:
                scheduled = in_window(wall.time(), parse_hhmm(settings["sleep_time"]),
                                      parse_hhmm(settings["wake_time"]))
            except (KeyError, ValueError):
                scheduled = False
        if self.forced and self._prev_scheduled and not scheduled:
            self.forced = False  # the scheduled wake time arrived
        self._prev_scheduled = scheduled
        sleeping = (scheduled or self.forced) and now >= self.woken_until
        if sleeping:
            return "sleep"
        if (settings.get("auto_dim", True) and screen == "flight" and not has_traffic
                and now - self.last_touch > DIM_AFTER_TOUCH_S):
            return "dim"
        return "on"

    def update(self, settings, wall, has_traffic, screen, dt_s, clock_ok=True):
        """Advance state; returns the brightness factor (0..1) to render at."""
        new = self.target(settings, wall, has_traffic, screen, clock_ok)
        if new != self.state:
            log.info("power: %s -> %s", self.state, new)
            self.state = new
        goal = {"on": 1.0, "dim": settings.get("dim_level", 40) / 100.0, "sleep": 0.0}[new]
        step = FADE_PER_S * dt_s
        if self.level < goal:
            self.level = min(goal, self.level + step)
        else:
            self.level = max(goal, self.level - step)
        self.fading = self.level != goal
        want_panel = not (new == "sleep" and self.level <= 0.001)
        if want_panel != self._panel_on:
            self._set_panel(want_panel, settings)
        return self.level

    def _set_panel(self, on, settings):
        self._panel_on = on
        if self.backlight.set(1.0 if on else 0.0):
            return
        cmd = settings.get("screen_on_cmd" if on else "screen_off_cmd")
        if cmd:
            _run(shlex.split(cmd))
            return
        if shutil.which("vcgencmd"):
            _run(["vcgencmd", "display_power", "1" if on else "0"])

    @property
    def asleep(self):
        return self.state == "sleep" and self.level <= 0.001


def pixel_shift(enabled, now=None):
    if not enabled:
        return (0, 0)
    now = time.time() if now is None else now
    return SHIFT_PATTERN[int(now // SHIFT_EVERY_S) % len(SHIFT_PATTERN)]


def power_off(dry_run=False):
    """Shut the Pi down cleanly. Power comes back only by unplugging it and
    plugging it in again. Returns (ok, reason)."""
    if dry_run:
        log.info("power off requested (demo/windowed: not really)")
        return False, "dry run"
    if not shutil.which("systemctl"):
        return False, "systemctl not found"
    log.warning("powering off at the user's request")
    try:
        # needs the polkit rule from install.sh (the service has no login session)
        r = subprocess.run(["systemctl", "poweroff"], capture_output=True, text=True,
                           timeout=20)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    if r.returncode != 0:
        return False, (r.stderr or "").strip()[:200]
    return True, ""


def _run(args):
    try:
        subprocess.run(args, timeout=5, capture_output=True)
    except (OSError, subprocess.SubprocessError) as e:
        log.info("%s failed: %s", args[0], e)
