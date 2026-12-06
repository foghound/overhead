"""Layout modules: Cockpit (Direction C, the default), Console
(Direction B) and LCARS. The phone page's STYLE setting, or MENU → STYLE,
picks one."""

from .cockpit import Cockpit
from .console import Console
from .lcars import Lcars

LAYOUTS = {"cockpit": Cockpit, "console": Console, "lcars": Lcars}
STYLE_NAMES = {"cockpit": "COCKPIT", "console": "CONSOLE", "lcars": "LCARS"}


def get_layout(style, fonts):
    return LAYOUTS.get(style, Cockpit)(fonts)
