"""Service entry point: undo an update that won't run, then start the radar.

systemd runs `python -m radar.guard`. After an update (see updater.py) there
is a trial file. Each start counts against it; a healthy new version clears
it after HEALTHY_AFTER_S. If the new version crashes, or hangs until the
systemd watchdog kills it, MAX_STARTS times in a row, the guard checks the
previous commit out again and starts that instead.

Keep this module small and standard-library only: it must work even when the
rest of a release is broken.
"""

import logging
import os
import subprocess
import sys

from . import config
from .updater import HISTORY, TRIAL, parse_version, read_json, write_json

log = logging.getLogger("radar.guard")

MAX_STARTS = 3


def git(*args):
    subprocess.run(["git", *args], cwd=config.REPO_DIR, check=True, capture_output=True,
                   text=True, timeout=60)


def check_trial(run_git=git):
    """Returns what happened: None (no update on trial), 'trial' or 'rolled_back'."""
    trial = read_json(TRIAL, None)
    if not isinstance(trial, dict) or trial.get("rolled_back") or trial.get("gave_up"):
        return None
    if parse_version(trial.get("to")) != parse_version(config.read_version()):
        log.info("stale update trial for %s; ignoring", trial.get("to"))
        TRIAL.unlink(missing_ok=True)
        return None
    trial["starts"] = int(trial.get("starts", 0)) + 1
    if trial["starts"] <= MAX_STARTS:
        write_json(TRIAL, trial)
        log.info("trying %s (start %d of %d)", trial["to"], trial["starts"], MAX_STARTS)
        return "trial"
    log.warning("%s failed %d starts in a row; rolling back to %s", trial["to"], MAX_STARTS,
                trial.get("from"))
    try:
        run_git("checkout", "--force", "--detach", trial["from_rev"])
    except Exception as e:  # keep the radar starting even if this goes wrong
        log.error("rollback failed: %s", e)
        trial["gave_up"] = True
        write_json(TRIAL, trial)
        return None
    hist = read_json(HISTORY, [])
    if hist and hist[-1] == trial["to"]:
        write_json(HISTORY, hist[:-1])
    trial["rolled_back"] = True
    write_json(TRIAL, trial)  # the app reads this and shows the message once
    return "rolled_back"


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        check_trial()
    except Exception as e:
        log.error("update check at start failed: %s", e)
    # Same process (keeps the PID systemd watches), fresh interpreter: after a
    # rollback this loads the old code.
    os.execv(sys.executable, [sys.executable, "-m", "radar", *sys.argv[1:]])


if __name__ == "__main__":
    main()
