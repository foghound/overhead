"""Build radar/assets/fonts/ObelMonoMasked-Bold.ttf from the official
Obel Mono Masked 1.004 static Bold.

Obel Mono Masked only veils text it recognises as a secret (and keeps the
first four characters), and its mask glyphs have no character codes, so a
renderer can't draw them directly. This copy maps the font's own mask glyph
(`secret.mask.value`) to the private-use character U+E000 so the radar can
draw a fully masked password with it. Nothing else changes.

The OFL allows modified versions; Obel Mono declares no Reserved Font Name.

    pip install fonttools
    python tools/build_masked_font.py path/to/ObelMonoMasked-Bold.ttf
"""

import sys
from pathlib import Path

from fontTools.ttLib import TTFont

MASK_GLYPH = "secret.mask.value"
MASK_CODEPOINT = 0xE000
OUT = Path(__file__).resolve().parent.parent / "radar" / "assets" / "fonts" / "ObelMonoMasked-Bold.ttf"


def main(src):
    font = TTFont(src)
    if MASK_GLYPH not in font.getGlyphOrder():
        sys.exit(f"{MASK_GLYPH} not found in {src}")
    for table in font["cmap"].tables:
        if table.isUnicode():
            table.cmap[MASK_CODEPOINT] = MASK_GLYPH
    font.save(OUT)
    print(f"wrote {OUT} (U+{MASK_CODEPOINT:04X} -> {MASK_GLYPH})")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
