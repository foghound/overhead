"""Updates by git tag. Releases are tags like v1.0.0; work in progress on
main never reaches the device.

check()    fetch tags and compare with the installed VERSION
install()  check out the newest tag, refresh dependencies, restart
rollback() go back to the tag that was installed before

Restarting is just exiting: systemd (Restart=always) starts us again.
settings.json and cache/ are untracked and ignored, so checkouts leave them.

Safety net: install() leaves cache/update_trial.json behind. radar.guard
(the service's entry point) counts starts against it; the new version
clears it with mark_healthy() after running fine for a while. If it crashes
or hangs on every start instead, the guard checks the old commit out again
and the failed tag is skipped from then on (cache/update_failed.json).
"""

import json
import logging
import os
import re
import subprocess
import sys
import threading

from . import config

log = logging.getLogger(__name__)

TAG_RE = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?$")
HISTORY = config.CACHE_DIR / "update_history.json"
TRIAL = config.CACHE_DIR / "update_trial.json"
FAILED = config.CACHE_DIR / "update_failed.json"
RESTART_EXIT_CODE = 75


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, data):
    """Atomic write that survives a power cut."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def remove(path):
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def parse_version(s):
    m = TAG_RE.match((s or "").strip())
    if not m:
        return None
    return tuple(int(x or 0) for x in m.groups())


def newest(tags):
    vs = sorted((v, t) for t in tags if (v := parse_version(t)))
    return vs[-1][1] if vs else None


def previous(tags, current):
    cur = parse_version(current)
    older = sorted((v, t) for t in tags if (v := parse_version(t)) and cur and v < cur)
    return older[-1][1] if older else None


class Updater:
    def __init__(self, repo=config.REPO_DIR):
        self.repo = repo
        self.status = ""          # short upper-case text for the screens
        self.latest = None        # newest tag found by the last check
        self.busy = False
        self.restart_requested = False
        self._lock = threading.Lock()
        self.failed = read_json(FAILED, [])   # tags the guard had to roll back
        trial = read_json(TRIAL, None)
        if trial and trial.get("rolled_back"):
            # the guard undid an update at this start; tell the user once
            log.warning("update to %s failed and was rolled back", trial.get("to"))
            self.status = f"{str(trial.get('to', 'UPDATE')).upper()} FAILED · ROLLED BACK"
            if trial.get("to") and trial["to"] not in self.failed:
                self.failed.append(trial["to"])
                write_json(FAILED, self.failed)
            remove(TRIAL)

    @property
    def current(self):
        return config.read_version()

    def _git(self, *args, timeout=90):
        r = subprocess.run(["git", *args], cwd=self.repo, capture_output=True, text=True,
                           timeout=timeout)
        if r.returncode != 0:
            lines = (r.stderr or r.stdout).strip().splitlines() or ["git failed"]
            raise RuntimeError(lines[-1])
        return r.stdout

    def _tags(self):
        return [t.strip() for t in self._git("tag", "-l", "v*").splitlines() if t.strip()]

    @property
    def update_available(self):
        lv, cv = parse_version(self.latest), parse_version(self.current)
        return bool(lv and cv and lv > cv)

    def _background(self, fn):
        with self._lock:
            if self.busy:
                return False
            self.busy = True

        def run():
            try:
                fn()
            except Exception as e:
                log.warning("update step failed: %s", e)
                self.status = "UPDATE FAILED"
            finally:
                self.busy = False

        threading.Thread(target=run, daemon=True, name="updater").start()
        return True

    def check(self):
        return self._background(self._check)

    def _check(self):
        self.status = "CHECKING..."
        self._git("fetch", "--tags", "--force", "--prune", "--prune-tags", "origin")
        self.latest = newest([t for t in self._tags() if t not in self.failed])
        if self.update_available:
            self.status = f"{self.latest.upper()} AVAILABLE"
        else:
            self.status = "UP TO DATE"

    def install(self):
        return self._background(self._install)

    def _install(self):
        self._check()
        if not self.update_available:
            return
        self._switch_to(self.latest)

    def rollback(self):
        return self._background(self._rollback)

    def _rollback(self):
        hist = self._history()
        target = hist[-2] if len(hist) >= 2 else previous(self._tags(), self.current)
        if not target:
            self.status = "NOTHING TO ROLL BACK TO"
            return
        self._switch_to(target, rollback=True)

    def _switch_to(self, tag, rollback=False):
        self.status = f"INSTALLING {tag.upper()}"
        before = self._git("rev-parse", "HEAD").strip()
        before_version = self.current
        old_reqs = self._file_at("HEAD", "requirements.txt")
        self._git("checkout", "--force", "--detach", tag)
        if self._file_at("HEAD", "requirements.txt") != old_reqs:
            self._pip_install()
        hist = self._history()
        if rollback and hist:
            hist = hist[:-1]
        else:
            if not hist:
                hist = [f"v{before_version}"]
            hist.append(tag)
        self._save_history(hist[-10:])
        if rollback:
            remove(TRIAL)  # going back to a version that already ran fine
        else:
            write_json(TRIAL, {"from_rev": before, "from": f"v{before_version}", "to": tag,
                               "starts": 0})
        log.info("switched %s -> %s", before[:8], tag)
        self.status = "RESTARTING"
        self.restart_requested = True

    def _file_at(self, rev, path):
        try:
            return self._git("show", f"{rev}:{path}", timeout=20)
        except RuntimeError:
            return ""

    def _pip_install(self):
        req = self.repo / "requirements.txt"
        if req.exists():
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(req)],
                           cwd=self.repo, timeout=900)

    def _history(self):
        return read_json(HISTORY, [])

    def _save_history(self, hist):
        write_json(HISTORY, hist)

    def mark_healthy(self):
        """Called once the app has run fine for a while after starting."""
        trial = read_json(TRIAL, None)
        if trial and not trial.get("rolled_back"):
            remove(TRIAL)
            log.info("update to %s is running fine", trial.get("to"))
