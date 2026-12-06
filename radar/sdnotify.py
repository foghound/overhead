"""Tell systemd we're alive (sd_notify protocol, no extra package).

The service sets WatchdogSec: if the main loop stops pinging, systemd kills
and restarts the app, so a frozen screen recovers on its own. Outside
systemd (a dev PC) NOTIFY_SOCKET isn't set and this does nothing.
"""

import os
import socket


def notify(message):
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr or not hasattr(socket, "AF_UNIX"):
        return False
    if addr.startswith("@"):
        addr = "\0" + addr[1:]  # abstract socket
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect(addr)
            s.sendall(message.encode())
        return True
    except OSError:
        return False
