"""State of the Wi-Fi setup page and its on-screen keyboard (no drawing).

Modes:
  list   saved and nearby networks; tap one to join
  entry  typing a network name (OTHER) or a password
"""

from dataclasses import dataclass

MASK_CHAR = ""   # Obel Mono Masked's mask glyph (see tools/build_masked_font.py)
MAX_PASSWORD = 63      # WPA2 passphrase limit
MAX_SSID = 32
ROWS_PER_PAGE = 5

# Each key is (label, units); a row is 10 units wide. Special keys are
# upper-case words; everything else types its label.
LETTERS = [
    [(c, 1) for c in "1234567890"],
    [(c, 1) for c in "qwertyuiop"],
    [(c, 1) for c in "asdfghjkl"],
    [("SHIFT", 1.5)] + [(c, 1) for c in "zxcvbnm"] + [("BKSP", 1.5)],
    [("#+=", 2), ("-", 1), ("_", 1), ("SPACE", 4), (".", 1), ("@", 1)],
]
SYMBOLS = [
    [(c, 1) for c in "1234567890"],
    [(c, 1) for c in "!@#$%^&*()"],
    [(c, 1) for c in "~`+=[]{}\\"],
    [(c, 1) for c in ";:'\",<>?"] + [("BKSP", 2)],
    [("ABC", 2), ("/", 1), ("|", 1), ("SPACE", 4), (".", 1), ("_", 1)],
]
SPECIAL = {"SHIFT", "BKSP", "#+=", "ABC", "SPACE"}


@dataclass
class WifiUI:
    mode: str = "list"
    reason: str = "manual"      # manual (from MENU) | lost (opened automatically) | boot (no Wi-Fi at start) | setup (before the welcome)
    page: int = 0
    ssid: str = ""
    hidden: bool = False        # joining a network that doesn't broadcast its name
    field: str = "password"     # password | ssid
    text: str = ""
    show: bool = False          # password visible while typing
    shift: bool = False
    symbols: bool = False

    def rows(self):
        return SYMBOLS if self.symbols else LETTERS

    def label(self, key):
        """What a key shows (letters follow SHIFT)."""
        if key not in SPECIAL and self.shift and key.isalpha():
            return key.upper()
        return key

    def press(self, key):
        limit = MAX_SSID if self.field == "ssid" else MAX_PASSWORD
        if key == "SHIFT":
            self.shift = not self.shift
        elif key == "BKSP":
            self.text = self.text[:-1]
        elif key == "#+=":
            self.symbols = True
        elif key == "ABC":
            self.symbols = False
        elif key == "SPACE":
            if len(self.text) < limit:
                self.text += " "
        elif len(self.text) < limit:
            self.text += self.label(key)

    def start_join(self, ssid):
        self.mode, self.ssid, self.hidden, self.field = "entry", ssid, False, "password"
        self._clear()

    def start_other(self):
        self.mode, self.ssid, self.hidden, self.field = "entry", "", True, "ssid"
        self._clear()

    def next_field(self):
        """From the network name to its password."""
        self.ssid = self.text.strip()
        self.field = "password"
        self._clear()

    def back_to_list(self):
        self.mode = "list"
        self._clear()

    def take_password(self):
        pw, self.text = self.text, ""
        return pw

    def _clear(self):
        self.text, self.show, self.shift, self.symbols = "", False, False, False

    def display_text(self):
        if self.field == "password" and not self.show:
            return MASK_CHAR * len(self.text)
        return self.text

    def pages(self, n_networks):
        return max(1, -(-n_networks // ROWS_PER_PAGE))
