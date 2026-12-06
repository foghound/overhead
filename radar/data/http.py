"""One shared requests session with a generic User-Agent and timeouts."""

import threading

import requests

from .. import config

_local = threading.local()
TIMEOUT = (6, 15)  # connect, read


def session():
    s = getattr(_local, "session", None)
    if s is None:
        s = requests.Session()
        s.headers["User-Agent"] = config.user_agent()
        _local.session = s
    return s


def get_json(url, **kw):
    kw.setdefault("timeout", TIMEOUT)
    r = session().get(url, **kw)
    r.raise_for_status()
    return r.json()


def get_bytes(url, **kw):
    kw.setdefault("timeout", TIMEOUT)
    r = session().get(url, **kw)
    r.raise_for_status()
    return r.content
