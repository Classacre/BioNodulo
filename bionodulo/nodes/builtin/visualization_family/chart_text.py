"""The text of a chart picture: how large it is, where it stands, and what it may not cover."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from bionodulo.nodes.builtin.visualization_family import bitmap_font as font

INK = (17, 24, 39)
GREY = (51, 65, 85)
#: The ground of every plot.
PLOT = (248, 250, 252)

Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class AxisNames:
    """How the names along the lower edge of a chart are written."""

    names: list[str]
    upwards: bool
    size: int
    #: Only every n-th name is written when they are closer than a line of text.
    every: int
    room: int
    #: The pixels the names take below the edge.
    depth: int


class PictureText:
    """Writes text into one picture, in letters that fit its size, and remembers where it wrote."""

    def __init__(self, pixels: bytearray, width: int, height: int) -> None:
        self.pixels = pixels
        self.width = width
        self.height = height
        #: 14 pixels in a picture 960 wide, because a larger picture is shown smaller; less in a very low one.
        self.size = max(12, round(14 * min(width / 960, height / 200)))
        #: For names and numbers that stand close together, and the least where nothing else fits.
        self.small = max(font.SMALLEST, round(self.size * 0.7))
        self.smallest = font.SMALLEST
        #: Between a line and the text beside it.
        self.gap = round(self.size * 0.45)
        self.line = font.line_height(self.size)
        #: What a title needs above a plot, and the numbers and the name of an axis below it.
        self.top_room = 2 * self.line
        self.bottom_room = 2 * self.gap + round(2.3 * self.line)
        self._taken: list[Box] = []

    def wide(self, texts: Sequence[str], size: int | None = None) -> int:
        """The width of the longest text."""
        return max((font.text_width(text, size or self.size) for text in texts), default=0)

    def size_for(self, texts: Sequence[str], room: float, largest: int | None = None) -> int:
        """The largest size, up to ``largest``, at which every text fits into ``room`` pixels."""
        size = largest or self.size
        while size > font.SMALLEST and self.wide(texts, size) > room:
            size -= 1
        return size

    def keep_free(self, box: Box) -> None:
        self._taken.append(box)

    def write(
        self,
        x: float,
        y: float,
        text: str,
        colour: tuple[int, int, int] = GREY,
        *,
        size: int | None = None,
        anchor: str = "start",
        upwards: bool = False,
        room: float | None = None,
        if_free: bool = False,
        if_blank: bool = False,
    ) -> bool:
        """Write ``text`` inside the picture. True when it was written.

        ``if_free`` writes it only where no other text stands, ``if_blank`` only on the bare ground of a plot.

        ``anchor`` says which end of the text is at the point: its start, middle or end. Across the direction of
        writing the point is the middle of the capitals. ``upwards`` text reads from bottom to top.
        """
        size = size or self.size
        longest = self.height - 4 if upwards else self.width - 4
        text = font.cut(text, int(longest if room is None else min(room, longest)), size)
        length = font.text_width(text, size)
        shift = {"start": 0.0, "middle": 0.5, "end": 1.0}[anchor] * length
        across = font.capital_height(size) / 2
        if upwards:
            left, top = round(x - across), round(y - length + shift)
        else:
            left, top = round(x - shift), round(y - across)
        x0, y0, x1, y1 = font.text_box(left, top, text, size, upwards)
        left += max(2 - x0, 0) or min(self.width - 2 - x1, 0)
        top += max(2 - y0, 0) or min(self.height - 2 - y1, 0)
        box = font.text_box(left, top, text, size, upwards)
        if if_free and any(
            box[0] < taken[2] + 2 and taken[0] < box[2] + 2 and box[1] < taken[3] and taken[1] < box[3]
            for taken in self._taken
        ):
            return False
        if if_blank and not self._is_blank(box):
            return False
        font.draw_text(self.pixels, self.width, self.height, left, top, text, colour, size, upwards)
        self._taken.append(box)
        return True

    def _is_blank(self, box: Box) -> bool:
        x0, y0, x1, y1 = box
        bare = bytes(PLOT) * (x1 - x0)
        return all(
            self.pixels[(y * self.width + x0) * 3 : (y * self.width + x1) * 3] == bare for y in range(y0, y1)
        )

    def title(self, title: str, y: float) -> None:
        room = self.width - 4 * self.gap
        size = max(self.size, self.size_for([title], room, round(self.size * 1.4)))
        self.write(self.width / 2, y, title, INK, size=size, anchor="middle", room=room)

    def below(self, edge: float, lines: int = 0) -> float:
        """Where the text below a horizontal edge stands, ``lines`` lines further down."""
        return edge + self.gap + font.capital_height(self.size) / 2 + lines * self.line * 1.15

    # The value axis on the left: its name upright at the edge of the picture, its numbers beside the plot.

    def left_room(self, numbers: Sequence[str]) -> int:
        return self.line + self.gap + self.wide(numbers) + self.gap

    def left_name(self, name: str, top: float, bottom: float) -> None:
        self.write(2 + self.line / 2, (top + bottom) / 2, name, anchor="middle", upwards=True, room=self.height * 0.9)

    # The names along the lower edge.

    def names_below(self, names: list[str], band: float, most: float) -> AxisNames:
        """Side by side where they fit, or where upright, with ``most`` pixels, would show hardly more of them."""
        widest = self.wide(names)
        beside = band - self.gap
        if beside >= widest or (most < widest and beside * 1.5 >= most):
            return AxisNames(names, False, self.size, 1, max(1, int(beside)), self.gap + self.line)
        size = min(self.size, max(self.small, int(band / 1.1)))
        room = min(int(most), self.wide(names, size))
        every = max(1, math.ceil(size * 1.05 / band))
        return AxisNames(names, True, size, every, room, 2 * self.gap + room)

    def write_names(self, plan: AxisNames, centres: Sequence[float], edge: float) -> None:
        for index in range(0, len(plan.names), plan.every):
            if plan.upwards:
                self.write(
                    centres[index],
                    edge + self.gap,
                    plan.names[index],
                    size=plan.size,
                    anchor="end",
                    upwards=True,
                    room=plan.room,
                )
            else:
                self.write(centres[index], self.below(edge), plan.names[index], anchor="middle", room=plan.room)

    # The key: names the colours, to the right of the plot, so that it covers no value.

    def key_room(self, names: Sequence[str], sample: int | None = None) -> int:
        """The width of the key, at most three tenths of the picture; ``sample`` is the width of a colour."""
        wide = (sample or self.size) + 4 * self.gap + self.wide([*names, "+ 100 more"])
        return min(wide, int(self.width * 0.3))

    def key(
        self,
        names: Sequence[str],
        left: int,
        top: int,
        bottom: int,
        draw_sample: Callable[[int, int, int], None],
        sample: int | None = None,
    ) -> None:
        """``draw_sample`` gets the number of the entry, and the left end and the middle line of its colour."""
        step = max(1, round(self.line * 1.1))
        rows = max(1, (bottom - top) // step)
        shown = len(names) if len(names) <= rows else rows - 1
        first = left + 2 * self.gap
        for index in range(shown):
            middle = top + index * step + step // 2
            draw_sample(index, first, middle)
            start = first + (sample or self.size) + self.gap
            self.write(start, middle, names[index], room=self.width - self.gap - start)
        if shown < len(names):
            self.write(first, top + shown * step + step // 2, f"+ {len(names) - shown} more")
