"""Color palettes. Each theme is a flat set of named roles; the layouts only
ever ask for roles, so a new palette is just a new entry in THEMES.

Red (`emergency`) is reserved for emergency squawks in every theme.
"""

from dataclasses import dataclass, field


def rgb(h):
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    bg: tuple
    panel_bg: tuple          # CDU panel fill
    panel_border: tuple
    key_bg: tuple            # soft key fill
    key_border: tuple
    key_text: tuple
    active: tuple            # greeting, active key, panel titles, good values
    label: tuple             # small labels, subheader, ring numbers
    text: tuple              # main values, callsigns
    dim: tuple               # secondary status text
    grey: tuple              # airport names, notes
    faint: tuple             # very low emphasis (0% POP)
    rule: tuple              # thin dividers
    scale: tuple             # compass arc, ticks, home symbol
    bug: tuple               # heading bug chevron
    selected: tuple          # selected aircraft + route airports
    warn: tuple              # highlight squawks, warm temps, offline
    alert: tuple             # close traffic (TA)
    emergency: tuple
    traffic: dict = field(default_factory=dict)   # category -> color
    wx: tuple = ()           # light, moderate, heavy, extreme
    wx_alpha: tuple = (217, 255, 255, 255)


def _t(key, name, c, traffic, wx):
    return Theme(key=key, name=name, traffic={k: rgb(v) for k, v in traffic.items()},
                 wx=tuple(rgb(x) for x in wx), **{k: rgb(v) for k, v in c.items()})


NEON = _t("neon", "DEFAULT NEON", dict(
    bg="#000000", panel_bg="#000000", panel_border="#4A5560",
    key_bg="#0B0E10", key_border="#4A5560", key_text="#E6E8EA",
    active="#3DFF9A", label="#46D2FF", text="#F8F9FA", dim="#7FB8A8",
    grey="#9AA1A8", faint="#5D6770", rule="#1C2228", scale="#F8F9FA",
    bug="#FF4FD8", selected="#FF4FD8", warn="#FFC83D", alert="#FFC83D",
    emergency="#FF4D3A"),
    traffic=dict(light="#3DFF9A", large="#46D2FF", heavy="#FFC83D", rotor="#FF4FD8",
                 military="#F8F9FA", unknown="#7FB8A8"),
    wx=("#3DFF9A", "#FFE53D", "#FF3B3B", "#FF4FD8"))

MONO = _t("mono", "MONO GREEN", dict(
    bg="#000000", panel_bg="#000000", panel_border="#1F5C33",
    key_bg="#03110A", key_border="#1F5C33", key_text="#9CF5B8",
    active="#3DFF7A", label="#2FCB63", text="#C8FFD8", dim="#2E8A4C",
    grey="#4FA86A", faint="#1F5C33", rule="#0E2A18", scale="#8CFFAE",
    bug="#3DFF7A", selected="#FFFFFF", warn="#B8FFCF", alert="#E8FFF0",
    emergency="#FF4D3A"),
    traffic=dict(light="#3DFF7A", large="#7DFFA6", heavy="#B8FFCF", rotor="#2FCB63",
                 military="#E8FFF0", unknown="#2E8A4C"),
    wx=("#1E7A3C", "#3DCC66", "#8CFFAE", "#E8FFF0"))

DESERT = _t("desert", "DESERT DUO", dict(
    bg="#0F0D09", panel_bg="#0F0D09", panel_border="#5A4E3C",
    key_bg="#1A160F", key_border="#5A4E3C", key_text="#EADBC0",
    active="#D9B97E", label="#A7C08A", text="#EADBC0", dim="#8A7B62",
    grey="#8A7B62", faint="#5A4E3C", rule="#2A241A", scale="#EADBC0",
    bug="#C7A0D8", selected="#C7A0D8", warn="#D9B97E", alert="#D9813D",
    emergency="#FF4D3A"),
    traffic=dict(light="#C9D9A0", large="#A7C08A", heavy="#D9B97E", rotor="#C7A0D8",
                 military="#EADBC0", unknown="#8A7B62"),
    wx=("#7FA05A", "#E0C060", "#D9813D", "#C7A0D8"))

RADAR_WX = ("#3DFF9A", "#FFE53D", "#FF3B3B", "#FF4FD8")   # light, mod, heavy, extreme

# From the Okudagrams color list (see LCARS below): the NX-01 set and the
# 29th-century set. Weather keeps the usual radar colors.
ENTERPRISE = _t("enterprise", "ENTERPRISE", dict(
    bg="#000000", panel_bg="#000000", panel_border="#4D6184",
    key_bg="#05090E", key_border="#4D6184", key_text="#E7FFFF",
    active="#BDEFFF", label="#009CCE", text="#E7FFFF", dim="#8AA6C8",
    grey="#9AA8BC", faint="#4D6184", rule="#1A2230", scale="#E7FFFF",
    bug="#DEFFB5", selected="#DEFFB5", warn="#DEFFB5", alert="#DEFFB5",
    emergency="#FF4D3A"),
    traffic=dict(light="#DEFFB5", large="#BDEFFF", heavy="#009CCE", rotor="#9C9CFF",
                 military="#E7FFFF", unknown="#8AA6C8"),
    wx=RADAR_WX)

ICING = _t("icing", "ICING", dict(
    bg="#000000", panel_bg="#000000", panel_border="#20788C",
    key_bg="#03100F", key_border="#20788C", key_text="#DDFFFF",
    active="#72E2E4", label="#31C9F4", text="#DDFFFF", dim="#24BEB2",
    grey="#BC956E", faint="#20788C", rule="#0E2A2E", scale="#DDFFFF",
    bug="#D19FA2", selected="#D19FA2", warn="#BC956E", alert="#BC956E",
    emergency="#FF4D3A"),
    traffic=dict(light="#72E2E4", large="#31C9F4", heavy="#BC956E", rotor="#D19FA2",
                 military="#DDFFFF", unknown="#24BEB2"),
    wx=RADAR_WX)

THEMES = {t.key: t for t in (NEON, MONO, DESERT, ENTERPRISE, ICING)}

# ---------------------------------------------------------------- LCARS
# The LCARS style has its own palettes (its PALETTE choices), from the
# Okudagrams color list (LCARSMANIA.COM, ver. 4.1). Each has nine panel
# colors for the frame and buttons (LCARS_UI, used by layouts/lcars.py):
#   a1 bottom elbow       a2 filler block       a3 LOCK, top bar middle
#   a4 RANGE              a5 the lit block      a6 top elbow, TRACK, CLOSE
#   a7 SETUP, bottom bar middle                 a8 FLIGHT, labels
#   a9 WEATHER, small labels                    locked: LOCK while on
# Text on the panel colors is always black. Weather keeps the usual radar
# colors so green / yellow / red / magenta keep their meaning. Emergencies
# are the list's red-alert red, F5173C, in every LCARS palette.
LCARS_UI = {}
LCARS_RED = "#F5173C"
LCARS_SLOTS = tuple(f"a{i}" for i in range(1, 10)) + ("locked",)


def _lcars(key, name, ui, roles, traffic, locked):
    ui = tuple(rgb(c) for c in ui) + (rgb(locked),)
    r = {k: rgb(v) for k, v in roles.items()}
    th = Theme(
        key="lcars-" + key, name=name, bg=(0, 0, 0), panel_bg=(0, 0, 0),
        panel_border=ui[8], key_bg=(0, 0, 0), key_border=ui[8], key_text=r["text"],
        active=r["active"], label=r["label"], text=r["text"], dim=r["dim"], grey=r["grey"],
        faint=tuple(v // 2 for v in r["dim"]), rule=tuple(v // 4 for v in r["label"]),
        scale=ui[1], bug=ui[5], selected=r["warn"], warn=r["warn"], alert=r["alert"],
        emergency=rgb(LCARS_RED), traffic={k: rgb(v) for k, v in traffic.items()},
        wx=NEON.wx)
    LCARS_UI[th.key] = ui         # a1 .. a9, locked
    return key, th


LCARS_PALETTES = dict((
    _lcars("standard", "STANDARD",
           ("FF9C00", "FFCC99", "CD6363", "FF9C63", "FFFF9C", "CC99CC", "646DCC", "9C9CFF",
            "99CCFF"),
           dict(active="FF9C00", text="FFCC99", label="9C9CFF", dim="B1957A", grey="ED884C",
                warn="FFFF9C", alert="FFFF33"),
           dict(light="99CCFF", large="9C9CFF", heavy="FF9C00", rotor="CC99CC",
                military="FFFFCC", unknown="B1957A"),
           locked="3399FF"),
    _lcars("mauve", "MAUVE",
           ("C67825", "B28452", "B46757", "AE697D", "C2B74B", "C198B0", "97587B", "BEBCDF",
            "C198B0"),
           dict(active="C67825", text="BEBCDF", label="C198B0", dim="B28452", grey="AE697D",
                warn="C2B74B", alert="C2B74B"),
           dict(light="BEBCDF", large="C198B0", heavy="C67825", rotor="AE697D",
                military="F1DFBF", unknown="B28452"),
           locked="C67825"),
    _lcars("blue", "BLUE",
           ("3786FF", "87EEFF", "ACA98A", "A89B35", "D45F10", "3786FF", "DFAF71", "87EEFF",
            "4BB0FF"),
           dict(active="DFAF71", text="87EEFF", label="4BB0FF", dim="ACA98A", grey="A89B35",
                warn="DFAF71", alert="DFAF71"),
           dict(light="87EEFF", large="4BB0FF", heavy="D45F10", rotor="A89B35",
                military="E7FFFF", unknown="ACA98A"),
           locked="A35A1A"),
    _lcars("future", "29TH CENTURY",
           ("24BEB2", "72E2E4", "BC956E", "31C9F4", "D19FA2", "2062EE", "20788C", "72E2E4",
            "24BEB2"),
           dict(active="31C9F4", text="DDFFFF", label="72E2E4", dim="BC956E", grey="D19FA2",
                warn="D19FA2", alert="D19FA2"),
           dict(light="72E2E4", large="31C9F4", heavy="BC956E", rotor="D19FA2",
                military="DDFFFF", unknown="24BEB2"),
           locked="2062EE"),
    _lcars("redalert", "RED ALERT",
           ("F5173C", "9E9993", "A30E24", "9E9993", "F1DFBF", "BF2D42", "BF2D42", "D9D5B8",
            "BF2D42"),
           dict(active="F5173C", text="F1DFBF", label="D9D5B8", dim="9E9993", grey="9E9993",
                warn="F1DFBF", alert="F1DFBF"),
           dict(light="D9D5B8", large="F1DFBF", heavy="FFFF9C", rotor="9E9993",
                military="FFFFFF", unknown="9E9993"),
           locked="F5173C"),
    _lcars("pale", "PALE BLUE",
           ("009CCE", "4D6184", "E7FFFF", "4D6184", "CD6363", "BDEFFF", "DEFFB5", "BDEFFF",
            "009CCE"),
           dict(active="BDEFFF", text="E7FFFF", label="BDEFFF", dim="009CCE", grey="009CCE",
                warn="DEFFB5", alert="DEFFB5"),
           dict(light="BDEFFF", large="009CCE", heavy="DEFFB5", rotor="9C9CFF",
                military="FFFFFF", unknown="4D6184"),
           locked="009CCE"),
    _lcars("classic", "23RD CENTURY",
           ("6666FF", "66CCFF", "66CCFF", "99FF66", "FFCC33", "99CCFF", "009900", "99CCFF",
            "6666FF"),
           dict(active="FFCC33", text="99CCFF", label="66CCFF", dim="6666FF", grey="009900",
                warn="FFCC33", alert="FFCC33"),
           dict(light="99FF66", large="66CCFF", heavy="FFCC33", rotor="6666FF",
                military="FFFFFF", unknown="009900"),
           locked="6666FF"),
))
DEFAULT_LCARS = "standard"
LCARS = LCARS_PALETTES[DEFAULT_LCARS]
DEFAULT_THEME = "neon"


def get_theme(key):
    return THEMES.get(key) or THEMES[DEFAULT_THEME]
