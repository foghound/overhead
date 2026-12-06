"""Is the system clock right yet?

A Raspberry Pi has no clock battery. At boot the time is whatever was saved
at the last shutdown (fake-hwclock), which after a long power cut can be
hours or days off. Raspberry Pi OS sets the real time over the internet
(systemd-timesyncd) within seconds of the Wi-Fi coming up.

Until that has happened, the app ignores the sleep schedule (so the screen
can't go dark at noon) and greets with a plain HELLO instead of guessing the
time of day, a birthday or a holiday.
"""

import logging
import os
import shutil
import subprocess
import sys
import threading

log = logging.getLogger(__name__)

SYNC_FLAG = "/run/systemd/timesync/synchronized"   # touched by timesyncd once synced
POLL_S = 5


def check_synced():
    """True once the OS has set the clock from the network. On systems where
    we can't tell (a dev PC), assume the clock is right."""
    if not sys.platform.startswith("linux"):
        return True
    if os.path.exists(SYNC_FLAG):
        return True
    if not shutil.which("timedatectl"):
        return True
    try:
        r = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.stdout.strip() == "yes"


class ClockSync(threading.Thread):
    """Polls until the clock is synced, then stops. Read `synced`."""

    def __init__(self, assume_synced=False, check=check_synced):
        super().__init__(name="clock", daemon=True)
        self._check = check
        self._halt = threading.Event()
        self.synced = assume_synced or check()
        if not self.synced:
            log.info("clock not synced yet; sleep schedule and dated greetings wait for it")

    def run(self):
        while not self.synced and not self._halt.wait(POLL_S):
            if self._check():
                self.synced = True
                log.info("clock synced")

    def stop(self):
        self._halt.set()
