"""State of the welcome setup and the START OVER page (no drawing).

The welcome setup runs after the boot screen while `setup_pending` is on.
MENU → START OVER → SETUP MODE turns it on and keeps every setting, so the
next start (or RESTART NOW) hands the radar to its new crew. RESET ALL
SETTINGS puts the settings back the way they shipped, then runs it too.
Finishing it turns `setup_pending` off.

Steps:
  name     typed on an on-screen keyboard (the greeting's name)
  address  home, found w/ the same lookup as the phone page; SKIP keeps it
  look     style and its palette on one page, w/ a preview of the radar
  guide    HOW TO USE OVERHEAD, 4 pages; SKIP GUIDE or START RADAR ends it
"""

from dataclasses import dataclass

STEPS = ("name", "address", "look", "guide")
GUIDE_PAGES = 4
MAX_NAME = 16          # settings/store.py keeps 16 characters
MAX_ADDRESS = 120

# One-line notes under each style's name on the look step.
STYLE_NOTES = {
    "cockpit": "1988 AIRLINER NAV DISPLAY",
    "console": "OLD MONITORS · RADAR SWEEP",
    "lcars": "STAR TREK PADD",
}

# Names and addresses show in upper case, so the keyboards have no SHIFT.
# Each key is (label, units) and a row is 10 units wide.
NAME_ROWS = [
    [(c, 1) for c in "1234567890"],
    [(c, 1) for c in "QWERTYUIOP"],
    [(c, 1) for c in "ASDFGHJKL"],
    [("-", 1)] + [(c, 1) for c in "ZXCVBNM"] + [("BKSP", 2)],
    [("'", 1), (".", 1), ("SPACE", 6), ("&", 1), ("!", 1)],
]
ADDRESS_ROWS = [
    [(c, 1) for c in "1234567890"],
    [(c, 1) for c in "QWERTYUIOP"],
    [(c, 1) for c in "ASDFGHJKL"] + [(",", 1)],
    [(c, 1) for c in "ZXCVBNM"] + [(".", 1), ("#", 1), ("BKSP", 2)],
    [("SPACE", 5)],
]


@dataclass
class SetupUI:
    step: int = 0
    guide_page: int = 0
    text: str = ""              # the name being typed
    address: str = ""           # the address being typed
    saved_address: str = ""     # what's saved now: NEXT on it needs no lookup
    # address lookup: "" (not tried) | finding | found | missing | failed
    find: str = ""
    found: tuple = ()           # (label, lat, lon) once found
    next_when_found: bool = False   # NEXT was pressed while it was still looking
    shift: bool = False         # the shared keyboard drawing asks; never on here

    @property
    def name(self):
        return STEPS[self.step]

    def start(self, name, address=""):
        self.step = 0
        self.guide_page = 0
        self.text = (name or "").strip().upper()[:MAX_NAME]
        self.address = self.saved_address = (address or "").strip().upper()[:MAX_ADDRESS]
        self.find, self.found, self.next_when_found = "", (), False

    # ---------------------------------------------------------------- keyboard
    def typing(self):
        """The step has a keyboard."""
        return self.name in ("name", "address")

    def rows(self):
        return ADDRESS_ROWS if self.name == "address" else NAME_ROWS

    @staticmethod
    def label(key):
        return key

    def press(self, key):
        """An on-screen key."""
        if key == "BKSP":
            self._set(self._get()[:-1])
        elif key == "SPACE":
            self.type(" ")
        else:
            self.type(key)

    def type(self, ch):
        """One character, from the on-screen keys or a real keyboard."""
        if not self.typing() or not ch or len(ch) != 1 or not ch.isprintable():
            return
        cur = self._get()
        if len(cur) >= (MAX_ADDRESS if self.name == "address" else MAX_NAME):
            return
        if ch == " " and (not cur or cur.endswith(" ")):
            return   # no leading or double spaces
        self._set(cur + ch.upper())

    def _get(self):
        return self.address if self.name == "address" else self.text

    def _set(self, value):
        if self.name != "address":
            self.text = value
            return
        if value != self.address and self.find != "finding":
            self.find, self.found = "", ()   # an old result no longer fits
        self.address = value

    def final_name(self):
        return self.text.strip()

    def final_address(self):
        return self.address.strip()

    def address_changed(self):
        """There's a new address that hasn't been looked up yet."""
        a = self.final_address()
        return bool(a) and a != self.saved_address and self.find != "found"

    # ---------------------------------------------------------------- steps
    def back(self):
        """One page back; False on the very first one."""
        self.next_when_found = False
        if self.name == "guide" and self.guide_page > 0:
            self.guide_page -= 1
            return True
        if self.step == 0:
            return False
        self.step -= 1
        return True

    def next(self):
        """One page on; True when the last guide page was already showing (done)."""
        self.next_when_found = False
        if self.name == "guide":
            if self.guide_page >= GUIDE_PAGES - 1:
                return True
            self.guide_page += 1
            return False
        self.step += 1
        self.guide_page = 0
        return False

    # ---------------------------------------------------------------- address
    def start_find(self):
        self.find, self.found = "finding", ()
        return self.final_address()

    def found_it(self, query, label, lat, lon):
        """The lookup for `query` came back. False if they've typed since."""
        if query != self.final_address():
            self.find = ""
            return False
        self.find, self.found = "found", (label, lat, lon)
        self.saved_address = query
        return True

    def not_found(self, failed=False):
        self.find, self.found = ("failed" if failed else "missing"), ()
        self.next_when_found = False

