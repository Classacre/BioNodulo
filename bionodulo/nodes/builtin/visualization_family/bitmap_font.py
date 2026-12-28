"""Text for the PNG charts.

The chart renderers put their pixels into an RGB ``bytearray`` themselves, because the environments that run
them (the desktop app, the cloud worker, the hosted editor) have no imaging library. This module writes text
into such a buffer. It knows the Latin, Greek and Cyrillic letters of ``chart_letters.py`` and draws them at any
size, with soft edges. A letter it does not know is written as its code, ``[U+4E2D]``, so that two different
names never look the same.

A size is the height of the font in pixels, as in CSS. The ``y`` of a text is the top of its capitals: accents
reach above it and the tails of letters such as g reach below the line.
"""

from __future__ import annotations

import base64
import re
import unicodedata
import zlib
from functools import lru_cache
from itertools import accumulate

from bionodulo.nodes.builtin.visualization_family.chart_letters import ASCENT, CAPITAL, DESCENT, EM, LETTERS, PACKED

#: Text below this size cannot be read.
SMALLEST = 9
_ROWS = ASCENT + DESCENT


@lru_cache(maxsize=1)
def _letters() -> tuple[dict[str, tuple[int, int]], list[str]]:
    """Where each letter stands in the rows of dots, and the rows as texts of 0 and 1."""
    data = zlib.decompress(base64.b85decode(PACKED))
    widths, dots = data[: len(LETTERS)], data[len(LETTERS) :]
    starts = [0, *accumulate(widths)]
    stride = (starts[-1] + 7) // 8
    rows = [
        format(int.from_bytes(dots[row * stride : (row + 1) * stride], "big"), f"0{stride * 8}b")
        for row in range(_ROWS)
    ]
    return {letter: (starts[index], widths[index]) for index, letter in enumerate(LETTERS)}, rows


def capital_height(size: int) -> int:
    return max(1, round(size * CAPITAL / EM))


def line_height(size: int) -> int:
    """From one line of text to the next, with room for accents and tails."""
    return round(size * 1.25)


def readable(text: str) -> str:
    """``text`` in letters that can be drawn: unknown ones as their code, line breaks and tabs as blanks."""
    known, _ = _letters()
    drawn = []
    for letter in unicodedata.normalize("NFC", text):
        if letter in known:
            drawn.append(letter)
        elif letter.isspace():
            drawn.append(" ")
        elif unicodedata.category(letter) != "Cf":  # those have no picture of their own
            drawn.append(f"[U+{ord(letter):04X}]")
    return "".join(drawn)


@lru_cache(maxsize=4096)
def _advance(letter: str, size: int) -> int:
    return max(1, round(_letters()[0][letter][1] * size / EM))


@lru_cache(maxsize=4096)
def _ink(letter: str, size: int) -> tuple[tuple[int, int, int], ...]:
    """The dots of one letter as column, row (0 is the top of the capitals) and strength from 1 to 255."""
    known, rows = _letters()
    start, width = known[letter]
    columns = _advance(letter, size)
    # Capitals fill whole rows, which keeps small text sharp.
    down = CAPITAL / capital_height(size)
    top = ASCENT - CAPITAL
    dots = []
    for row in range(-round(top / down) - 1, round((_ROWS - top) / down) + 1):
        y0 = max(0, round(top + row * down))
        y1 = min(_ROWS, max(y0 + 1, round(top + (row + 1) * down)))
        if y0 >= y1:
            continue
        for column in range(columns):
            x0 = start + column * width // columns
            x1 = max(x0 + 1, start + (column + 1) * width // columns)
            count = sum(line.count("1", x0, x1) for line in rows[y0:y1])
            if count:
                dots.append((column, row, count * 255 // ((x1 - x0) * (y1 - y0))))
    return tuple(dots)


def text_width(text: str, size: int) -> int:
    return sum(_advance(letter, size) for letter in readable(text))


def cut(text: str, room: int, size: int) -> str:
    """``text`` as it can be drawn in ``room`` pixels; a shortened one ends in an ellipsis."""
    text = readable(text)
    if text_width(text, size) <= room:
        return text
    room -= _advance("…", size)
    kept = ""
    # A code stays whole or goes, because half of it would name another letter.
    for piece in re.findall(r"\[U\+[0-9A-F]+\]|.", text):
        room -= text_width(piece, size)
        if room < 0:
            break
        kept += piece
    return kept.rstrip() + "…"


def text_box(x: int, y: int, text: str, size: int, upwards: bool = False) -> tuple[int, int, int, int]:
    """Left, top, right and bottom of what ``draw_text`` covers for the same arguments."""
    width = text_width(text, size)
    rows = [row for letter in set(readable(text)) for _, row, _ in _ink(letter, size)]
    top, bottom = min(rows, default=0), max(rows, default=0) + 1
    return (x + top, y, x + bottom, y + width) if upwards else (x, y + top, x + width, y + bottom)


def draw_text(
    pixels: bytearray,
    width: int,
    height: int,
    x: int,
    y: int,
    text: str,
    color: tuple[int, int, int],
    size: int,
    upwards: bool = False,
) -> None:
    """Write ``text`` with the left end of its capitals at (x, y); what lies outside the picture is left out.

    With ``upwards`` it reads from bottom to top, and (x, y) is the top left corner of its last letter.
    """
    letters = readable(text)
    end = y + text_width(text, size) - 1
    offset = 0
    for letter in letters:
        for column, row, strength in _ink(letter, size):
            if upwards:
                px, py = x + row, end - offset - column
            else:
                px, py = x + offset + column, y + row
            if 0 <= px < width and 0 <= py < height:
                at = (py * width + px) * 3
                for channel in range(3):
                    under = pixels[at + channel]
                    pixels[at + channel] = under + (color[channel] - under) * strength // 255
        offset += _advance(letter, size)
