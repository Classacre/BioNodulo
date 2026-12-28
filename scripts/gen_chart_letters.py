#!/usr/bin/env python3
"""Write the letters of the chart pictures: ``bionodulo/nodes/builtin/visualization_family/chart_letters.py``.

The charts draw their PNG without an imaging library, because the environments that run them have none.
This script, which needs Pillow, draws each letter once at a large size from DejaVu Sans, and
``bitmap_font.py`` makes it as small as a chart needs it.

Run it again only for another font or more letters. The font is DejaVu Sans 2.37
(https://dejavu-fonts.github.io), with the sha256 below; it is not in the repository.

Usage:  python scripts/gen_chart_letters.py path/to/DejaVuSans.ttf
"""

from __future__ import annotations

import base64
import hashlib
import sys
import textwrap
import zlib
from pathlib import Path

FONT_SHA256 = "7da195a74c55bef988d0d48f9508bd5d849425c1770dba5d7bfc6ce9ed848954"
FAMILY = Path(__file__).resolve().parent.parent / "bionodulo" / "nodes" / "builtin" / "visualization_family"
OUTPUT = FAMILY / "chart_letters.py"
EM = 64
ASCENT = 62
DESCENT = 16

LETTERS = "".join(
    [
        *(chr(code) for code in range(0x20, 0x7F)),
        *(chr(code) for code in range(0xA1, 0x180) if code != 0xAD),  # Latin
        "ȘșȚțẞƏəƒ",
        *(chr(code) for code in range(0x384, 0x3CF) if code not in (0x38B, 0x38D, 0x3A2)),  # Greek
        "ϑϕϵ",
        *(chr(code) for code in range(0x400, 0x460)),  # Cyrillic
        "–—‘’‚“”„†‡•…‰′″‹›⁰⁴⁵⁶⁷⁸⁹⁺⁻₀₁₂₃₄₅₆₇₈₉€℃™←↑→↓↔∂∆∑−√∞∩∪∫≈≠≤≥♀♂",
    ]
)


def main() -> None:
    from PIL import Image, ImageDraw, ImageFont

    font_path = Path(sys.argv[1])
    if hashlib.sha256(font_path.read_bytes()).hexdigest() != FONT_SHA256:
        raise SystemExit(f"{font_path} is not the DejaVuSans.ttf of DejaVu 2.37")
    font = ImageFont.truetype(str(font_path), EM, layout_engine=ImageFont.Layout.BASIC)
    widths = [round(font.getlength(letter)) for letter in LETTERS]
    strip = Image.new("L", (sum(widths), ASCENT + DESCENT), 0)
    left = 0
    for letter, width in zip(LETTERS, widths):
        x0, y0, x1, y1 = font.getbbox(letter, anchor="ls")
        if y0 < -ASCENT or y1 > DESCENT:
            raise SystemExit(f"{letter} does not fit into the rows")
        # A letter that reaches out of its width is moved inside, so that no neighbour covers it.
        cell = Image.new("L", (width, ASCENT + DESCENT), 0)
        shift = max(0, -x0) if x1 <= width else min(0, width - x1)
        ImageDraw.Draw(cell).text((shift, ASCENT), letter, font=font, fill=255, anchor="ls")
        strip.paste(cell, (left, 0))
        left += width
    bits = strip.point(lambda value: 255 if value >= 128 else 0).convert("1").tobytes()
    packed = base64.b85encode(zlib.compress(bytes(widths) + bits, 9)).decode("ascii")
    lines = [
        '"""The letters of the chart pictures, one row of black and white dots. Written by scripts/gen_chart_letters.py.',
        "",
        "Drawn from DejaVu Sans 2.37; terms in bionodulo/licenses/fonts/dejavu.txt.",
        '"""',
        "",
        f"EM = {EM}",
        f"ASCENT = {ASCENT}",
        f"DESCENT = {DESCENT}",
        f"CAPITAL = {-font.getbbox('H', anchor='ls')[1]}",
        "LETTERS = (",
        *(f"    {ascii(part)}" for part in (LETTERS[at : at + 16] for at in range(0, len(LETTERS), 16))),
        ")",
        "# The width of each letter as one byte, then the dots of all letters side by side, row by row.",
        "PACKED = (",
        *(f'    "{part}"' for part in textwrap.wrap(packed, 110)),
        ")",
        "",
    ]
    OUTPUT.write_text("\n".join(lines), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
