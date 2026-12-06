"""Fallbacks: an unsynced clock, and an update that won't start."""

import datetime as dt
import subprocess
import sys

import pytest

from radar import greeting, power
from radar.clock import ClockSync


# --------------------------------------------------------------------- clock
def test_unsynced_clock_greets_plainly():
    bday = dt.datetime(2026, 3, 1, 9)
    assert greeting.header_text(bday, "alex", "03/01") == "HAPPY BIRTHDAY, ALEX"
    assert greeting.header_text(bday, "alex", "03/01", clock_ok=False) == "HELLO, ALEX"
    assert greeting.header_text(bday, "", "", clock_ok=False) == "HELLO"


def test_unsynced_clock_ignores_sleep_schedule():
    pm = power.PowerManager()
    s = {"sleep_enabled": True, "sleep_time": "23:00", "wake_time": "06:00", "auto_dim": False}
    night = dt.datetime(2026, 12, 25, 2)
    assert pm.target(s, night, True, "flight", clock_ok=False) == "on"
    assert pm.target(s, night, True, "flight", clock_ok=True) == "sleep"


def test_clock_sync_polls_until_synced(monkeypatch):
    import radar.clock as clock
    monkeypatch.setattr(clock, "POLL_S", 0.01)
    answers = iter([False, False, True])
    c = clock.ClockSync(check=lambda: next(answers))
    assert not c.synced
    c.start()
    c.join(timeout=5)
    assert c.synced and not c.is_alive()


def test_clock_assumed_right_off_linux(monkeypatch):
    import radar.clock as clock
    monkeypatch.setattr(clock.sys, "platform", "win32")
    assert clock.check_synced()


# -------------------------------------------------------------------- update
def run(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "advice.detachedHead=false", *args],
                   cwd=cwd, check=True, capture_output=True, text=True)


def release(origin, version):
    (origin / "VERSION").write_text(version + "\n", encoding="utf-8")
    run(origin, "add", "VERSION")
    run(origin, "commit", "-q", "-m", version)
    run(origin, "tag", "v" + version)


@pytest.fixture()
def device(tmp_path, monkeypatch):
    """A 'radar' clone on v0.1.0 of a repo that has v0.2.0 available."""
    if subprocess.run(["git", "--version"], capture_output=True).returncode:
        pytest.skip("git not installed")
    origin, dev = tmp_path / "origin", tmp_path / "device"
    origin.mkdir()
    run(origin, "init", "-q")
    release(origin, "0.1.0")
    release(origin, "0.2.0")
    run(tmp_path, "clone", "-q", str(origin), str(dev))
    run(dev, "checkout", "-q", "v0.1.0")
    monkeypatch.setenv("OVERHEAD_DATA_DIR", str(tmp_path / "data"))
    for m in [m for m in sys.modules if m.startswith("radar")]:
        del sys.modules[m]  # re-read config with the temp data dir
    from radar import config, guard, updater
    monkeypatch.setattr(config, "REPO_DIR", dev)
    monkeypatch.setattr(config, "VERSION_FILE", dev / "VERSION")
    return origin, dev, updater, guard


def test_update_that_keeps_crashing_is_rolled_back(device):
    origin, dev, updater, guard = device
    u = updater.Updater(repo=dev)
    u._install()
    assert u.restart_requested and (dev / "VERSION").read_text().strip() == "0.2.0"
    assert updater.TRIAL.exists()
    for _ in range(guard.MAX_STARTS):   # crashes before mark_healthy, each time
        assert guard.check_trial() == "trial"
    assert guard.check_trial() == "rolled_back"
    assert (dev / "VERSION").read_text().strip() == "0.1.0"
    assert guard.check_trial() is None  # nothing more to do

    u2 = updater.Updater(repo=dev)        # the old version starts up
    assert u2.status == "V0.2.0 FAILED · ROLLED BACK"
    assert u2.failed == ["v0.2.0"] and not updater.TRIAL.exists()
    u2._check()
    assert not u2.update_available          # the broken release isn't offered again
    release(origin, "0.3.0")
    u2._check()
    assert u2.latest == "v0.3.0" and u2.update_available


def test_healthy_update_is_kept(device):
    origin, dev, updater, guard = device
    u = updater.Updater(repo=dev)
    u._install()
    assert guard.check_trial() == "trial"
    updater.Updater(repo=dev).mark_healthy()  # ran 90 s without trouble
    assert not updater.TRIAL.exists()
    for _ in range(5):                         # later crashes are not the update's fault
        assert guard.check_trial() is None
    assert (dev / "VERSION").read_text().strip() == "0.2.0"


def test_manual_rollback_starts_no_trial(device):
    origin, dev, updater, guard = device
    u = updater.Updater(repo=dev)
    u._install()
    updater.Updater(repo=dev).mark_healthy()
    u._rollback()
    assert (dev / "VERSION").read_text().strip() == "0.1.0"
    assert not updater.TRIAL.exists()


def test_failed_rollback_gives_up_instead_of_looping(device):
    origin, dev, updater, guard = device
    updater.Updater(repo=dev)._install()

    def broken_git(*args):
        raise RuntimeError("disk full")

    for _ in range(guard.MAX_STARTS):
        guard.check_trial(broken_git)
    assert guard.check_trial(broken_git) is None
    assert updater.read_json(updater.TRIAL, {}).get("gave_up")
    assert guard.check_trial(broken_git) is None
