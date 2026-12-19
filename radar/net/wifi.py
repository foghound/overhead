"""Wi-Fi through NetworkManager (`nmcli`), the network stack on Raspberry Pi
OS Bookworm and later.

NetworkManager stores the saved networks and their passwords in
/etc/NetworkManager/system-connections (readable by root only) and
reconnects to them on its own. This app never writes credentials anywhere:
a password lives in memory only until nmcli has it.

All nmcli calls run on one worker thread; the display reads `state`.
"""

import logging
import queue
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field, replace

log = logging.getLogger(__name__)

POLL_S = 8
CONNECT_TIMEOUT_S = 45


@dataclass(frozen=True)
class Network:
    ssid: str
    signal: int = 0          # 0..100
    secure: bool = True
    in_use: bool = False
    saved: bool = False


@dataclass(frozen=True)
class WifiState:
    supported: bool = False
    checked: bool = False    # False until the first status check: "not connected" isn't known yet
    connected: bool = False
    ssid: str = ""
    networks: tuple = ()
    saved: dict = field(default_factory=dict)   # ssid -> connection name
    scanning: bool = False
    busy: str = ""           # "CONNECTING TO X" while working
    message: str = ""        # last result for the user
    error: bool = False
    disconnected_since: float = None  # monotonic time Wi-Fi went down


def split_terse(line):
    """Split one line of `nmcli -t` output (':' separated, '\\:' escaped)."""
    out, cur, esc = [], [], False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return out


def friendly_error(stderr):
    s = (stderr or "").lower()
    if "secrets were required" in s or "802-1x" in s or "psk" in s or "password" in s:
        return "WRONG PASSWORD"
    if "no network with ssid" in s or "not found" in s:
        return "NETWORK NOT FOUND"
    if "timeout" in s or "timed out" in s:
        return "NO ANSWER FROM NETWORK"
    if "not authorized" in s or "insufficient privileges" in s:
        return "NOT ALLOWED (SEE INSTALL.SH)"
    return "COULD NOT CONNECT"


class NmcliBackend:
    """The real thing. Each method blocks; WifiManager runs them in a thread."""

    def __init__(self):
        self.ok = shutil.which("nmcli") is not None
        self.iface = None

    def _run(self, *args, timeout=20):
        r = subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr

    def device(self):
        """(iface, connected, connection name) of the first Wi-Fi device."""
        code, out, _ = self._run("-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status")
        for line in out.splitlines():
            dev, typ, state, conn = (split_terse(line) + ["", "", "", ""])[:4]
            if typ == "wifi":
                self.iface = dev
                return dev, state == "connected", conn
        return None, False, ""

    def active_ssid(self):
        code, out, _ = self._run("-t", "-f", "ACTIVE,SSID", "device", "wifi", "list",
                                 "--rescan", "no")
        for line in out.splitlines():
            active, ssid = (split_terse(line) + [""])[:2]
            if active == "yes":
                return ssid
        return ""

    def saved(self):
        """{ssid: connection name} for saved Wi-Fi connections."""
        code, out, _ = self._run("-t", "-f", "NAME,TYPE", "connection", "show")
        result = {}
        for line in out.splitlines():
            name, typ = (split_terse(line) + [""])[:2]
            if typ in ("802-11-wireless", "wifi"):
                c2, o2, _ = self._run("-t", "-g", "802-11-wireless.ssid", "connection", "show",
                                      "id", name)
                ssid = o2.strip() or name
                result[ssid] = name
        return result

    def scan(self):
        code, out, _ = self._run("-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi",
                                 "list", "--rescan", "yes", timeout=30)
        best = {}
        for line in out.splitlines():
            in_use, ssid, signal, sec = (split_terse(line) + ["", "", "", ""])[:4]
            if not ssid:
                continue  # hidden networks are joined with OTHER
            try:
                sig = int(signal)
            except ValueError:
                sig = 0
            n = Network(ssid, sig, bool(sec.strip()) and sec.strip() != "--", in_use == "*")
            old = best.get(ssid)
            if old is None or n.in_use or (n.signal > old.signal and not old.in_use):
                best[ssid] = n
        return list(best.values())

    def connect_saved(self, name):
        code, _, err = self._run("connection", "up", "id", name, timeout=CONNECT_TIMEOUT_S)
        return code == 0, err

    def connect_new(self, ssid, password, hidden):
        # `nmcli device wifi connect` saves the network with autoconnect on.
        args = ["device", "wifi", "connect", ssid]
        if password:
            args += ["password", password]
        if hidden:
            args += ["hidden", "yes"]
        if self.iface:
            args += ["ifname", self.iface]
        code, _, err = self._run(*args, timeout=CONNECT_TIMEOUT_S)
        if code != 0:
            # don't keep a profile with a wrong password
            self._run("connection", "delete", "id", ssid)
        return code == 0, err

    def forget(self, name):
        code, _, err = self._run("connection", "delete", "id", name)
        return code == 0, err


class FakeBackend:
    """For --demo and development on a PC. The password is 'radar1234'."""

    def __init__(self):
        self.ok = True
        self.connected = "HOME-NET"
        self.saved_nets = {"HOME-NET": "HOME-NET"}
        self.nets = [Network("HOME-NET", 82), Network("NEIGHBOR 5G", 54),
                     Network("ORBI-GUEST", 47, secure=False), Network("XFINITY", 31),
                     Network("DIRECT-PRINTER", 22), Network("SKYNET", 12)]

    def device(self):
        return "wlan0", bool(self.connected), self.connected or ""

    def active_ssid(self):
        return self.connected or ""

    def saved(self):
        return dict(self.saved_nets)

    def scan(self):
        time.sleep(0.6)
        return [replace(n, in_use=n.ssid == self.connected) for n in self.nets]

    def connect_saved(self, name):
        time.sleep(1.0)
        self.connected = name
        return True, ""

    def connect_new(self, ssid, password, hidden):
        time.sleep(1.5)
        known = {n.ssid: n for n in self.nets}
        n = known.get(ssid)
        if n is None and not hidden:
            return False, "No network with SSID found"
        if (n is None or n.secure) and password != "radar1234":
            return False, "Secrets were required, but not provided"
        self.connected = ssid
        self.saved_nets[ssid] = ssid
        if n is None:
            self.nets.append(Network(ssid, 60))
        return True, ""

    def forget(self, name):
        self.saved_nets = {s: c for s, c in self.saved_nets.items() if c != name}
        if self.connected == name:
            self.connected = None
        return True, ""

    def drop(self):
        """Dev helper: pretend the Wi-Fi went away."""
        self.connected = None


class WifiManager(threading.Thread):
    def __init__(self, backend=None):
        super().__init__(name="wifi", daemon=True)
        self.backend = backend or NmcliBackend()
        self.state = WifiState(supported=self.backend.ok)
        self.version = 0
        self._jobs = queue.Queue()
        self._halt = threading.Event()

    # -- requests from the display (never block)
    def rescan(self):
        self._jobs.put(("scan",))

    def connect(self, ssid, password="", hidden=False):
        self._set(busy=f"CONNECTING TO {ssid.upper()}", message="", error=False)
        self._jobs.put(("connect", ssid, password, hidden))

    def forget(self, ssid):
        self._jobs.put(("forget", ssid))

    def stop(self):
        self._halt.set()
        self._jobs.put(("stop",))

    # -- worker
    def _set(self, **kw):
        self.state = replace(self.state, **kw)
        self.version += 1

    def _poll(self):
        _, connected, conn = self.backend.device()
        ssid = self.backend.active_ssid() if connected else ""
        since = self.state.disconnected_since
        if connected:
            since = None
        elif since is None:
            since = time.monotonic()
        if (True, connected, ssid, since) != (self.state.checked, self.state.connected,
                                              self.state.ssid, self.state.disconnected_since):
            self._set(checked=True, connected=connected, ssid=ssid, disconnected_since=since)

    def _scan(self):
        self._set(scanning=True)
        try:
            saved = self.backend.saved()
            nets = self.backend.scan()
            nets = [replace(n, saved=n.ssid in saved) for n in nets]
            nets.sort(key=lambda n: (not n.in_use, not n.saved, -n.signal, n.ssid.lower()))
            self._set(networks=tuple(nets), saved=saved, scanning=False)
        except Exception as e:
            log.info("wifi scan failed: %s", e)
            self._set(scanning=False, message="SCAN FAILED", error=True)

    def _connect(self, ssid, password, hidden):
        saved = self.state.saved or self.backend.saved()
        try:
            if ssid in saved and not password:
                ok, err = self.backend.connect_saved(saved[ssid])
            else:
                ok, err = self.backend.connect_new(ssid, password, hidden)
        except subprocess.TimeoutExpired:
            ok, err = False, "timeout"
        password = None  # drop our only copy
        if ok:
            self._set(busy="", message=f"CONNECTED TO {ssid.upper()}", error=False)
        else:
            log.info("wifi connect to %s failed: %s", ssid, (err or "").strip()[:200])
            self._set(busy="", message=friendly_error(err), error=True)
        self._poll()
        self._scan()

    def _forget(self, ssid):
        name = (self.state.saved or {}).get(ssid, ssid)
        ok, _ = self.backend.forget(name)
        self._set(message=f"FORGOT {ssid.upper()}" if ok else "COULD NOT FORGET", error=not ok)
        self._poll()
        self._scan()

    def run(self):
        if not self.backend.ok:
            log.info("nmcli not found; Wi-Fi setup disabled")
            return
        next_poll = 0.0
        while not self._halt.is_set():
            now = time.monotonic()
            if now >= next_poll:
                try:
                    self._poll()
                except Exception as e:
                    log.info("wifi status failed: %s", e)
                next_poll = now + POLL_S
            try:
                job = self._jobs.get(timeout=max(0.1, next_poll - time.monotonic()))
            except queue.Empty:
                continue
            try:
                if job[0] == "scan":
                    self._scan()
                elif job[0] == "connect":
                    self._connect(*job[1:])
                elif job[0] == "forget":
                    self._forget(job[1])
                elif job[0] == "stop":
                    return
            except Exception as e:
                log.warning("wifi job %s failed: %s", job[0], e)
                self._set(busy="", scanning=False, message="WI-FI ERROR", error=True)
            next_poll = 0.0  # refresh status after every action
