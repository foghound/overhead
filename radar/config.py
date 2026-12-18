"""Paths and fixed constants shared by the whole app."""

import os
from pathlib import Path

PKG_DIR = Path(__file__).resolve().parent
REPO_DIR = PKG_DIR.parent
ASSETS_DIR = PKG_DIR / "assets"
FONT_DIR = ASSETS_DIR / "fonts"
ICON_DIR = ASSETS_DIR / "icons"

# Where per-device files live (settings.json, caches). Defaults to the repo
# root, where .gitignore keeps them out of commits and git checkouts.
DATA_DIR = Path(os.environ.get("OVERHEAD_DATA_DIR", REPO_DIR))
SETTINGS_PATH = DATA_DIR / "settings.json"
CACHE_DIR = DATA_DIR / "cache"
# Fonts you supply yourself (not in the repo, kept through updates). The
# LCARS style uses the first of LCARS_FONT_NAMES found here instead of Antonio.
LOCAL_FONT_DIR = DATA_DIR / "fonts"
LCARS_FONT_NAMES = ("HelveticaLTStd-UltraComp.otf", "lcars.otf", "lcars.ttf")

VERSION_FILE = REPO_DIR / "VERSION"

# Everything is drawn at 1024x600 (the mockups too). Smaller screens, like an
# 800x480 DSI panel, get each frame shrunk to fit; see App.init_display.
SCREEN_W = 1024
SCREEN_H = 600

WEB_PORT = int(os.environ.get("OVERHEAD_WEB_PORT", "8080"))

# MENU → ABOUT shows a QR code for the author's GitHub profile.
AUTHOR = "FOGHOUND"
AUTHOR_URL = "https://github.com/foghound"

# Generic client name for public APIs. No personal details.
USER_AGENT = "overhead-radar/{} (home radar display)"

# Range steps for RNG up/down, in nautical miles.
RANGES_NM = [5, 10, 20, 30, 60, 120]


def read_version():
    try:
        return VERSION_FILE.read_text(encoding="utf-8").strip() or "0.0.0"
    except OSError:
        return "0.0.0"


def user_agent():
    return USER_AGENT.format(read_version())
