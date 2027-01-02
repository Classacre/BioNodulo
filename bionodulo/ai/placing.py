"""Where the steps go that the assistant adds together.

From left to right along their links, in columns of one width, as the
canvas's own Arrange does it (web/src/utils/packLayout.ts). Nothing that is on
the canvas moves: the new steps go to the right of the steps they read from,
or to the left of those that read from them, and to the nearest place where
they lie on nothing.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import NamedTuple

from bionodulo.workflow.graph import EdgeRef, topological_order
from bionodulo.workflow.node_size import NODE_WIDTH

#: The room between two columns, between two steps of a column, and between parts that no link joins.
_COLUMN_GAP, _ROW_GAP, _PART_GAP = 80, 40, 60
_STRIDE = NODE_WIDTH + _COLUMN_GAP
#: Where the first step of an empty canvas goes.
_ORIGIN = (100.0, 100.0)
#: Steps without any link stand beside each other, this many in a row.
_SINGLES_IN_A_ROW = 4


class Box(NamedTuple):
    """What a step takes of the canvas, its top left corner first."""

    x: float
    y: float
    width: float
    height: float

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y + self.height

    def moved(self, dx: float, dy: float) -> Box:
        return Box(self.x + dx, self.y + dy, self.width, self.height)

    def shares_a_column_with(self, other: Box) -> bool:
        return self.x < other.right + _ROW_GAP and other.x < self.right + _ROW_GAP

    def shares_a_row_with(self, other: Box) -> bool:
        return self.y < other.bottom + _ROW_GAP and other.y < self.bottom + _ROW_GAP


def place(
    heights: Mapping[str, float], links: Sequence[tuple[str, str]], there: Mapping[str, Box],
) -> dict[str, tuple[float, float]]:
    """The top left corner of each new step of ``heights``.

    ``links`` are the links as (source, target), between new steps and with those that are ``there`` already.
    """
    obstacles = list(there.values())
    placed: dict[str, tuple[float, float]] = {}
    singles: dict[str, Box] = {}
    for part in _parts(heights, links):
        block = _columns(part, heights, links)
        before = [(there[source], block[target]) for source, target in links if source in there and target in block]
        after = [(block[source], there[target]) for source, target in links if source in block and target in there]
        if len(part) == 1 and not before and not after:
            row, column = divmod(len(singles), _SINGLES_IN_A_ROW)
            above = list(singles.values())[:row * _SINGLES_IN_A_ROW]
            top = max((box.bottom + _ROW_GAP for box in above), default=0.0)
            singles[part[0]] = Box(column * _STRIDE, top, NODE_WIDTH, heights[part[0]])
            continue
        _settle(block, before, after, obstacles, placed)
    if singles:
        _settle(singles, [], [], obstacles, placed)
    return placed


def _settle(
    block: dict[str, Box], before: list[tuple[Box, Box]], after: list[tuple[Box, Box]], obstacles: list[Box],
    placed: dict[str, tuple[float, float]],
) -> None:
    """Put a block of steps on the canvas, clear of the ``obstacles``, which it then belongs to."""
    if before:
        dx = max(source.right + _COLUMN_GAP - target.x for source, target in before)
        dy = before[0][0].y - before[0][1].y
    elif after:
        dx = min(target.x - _COLUMN_GAP - source.right for source, target in after)
        dy = after[0][1].y - after[0][0].y
    elif obstacles:
        dx = min(box.x for box in obstacles)
        dy = max(box.bottom for box in obstacles) + _PART_GAP
    else:
        dx, dy = _ORIGIN
    boxes = [box.moved(dx, 0) for box in block.values()]
    in_the_way = [(box, other) for box in boxes for other in obstacles if box.shares_a_column_with(other)]
    # The nearest height at which nothing is in the way is the wanted one, or one where a step just clears another.
    heights = {dy}
    for box, other in in_the_way:
        heights |= {other.bottom + _ROW_GAP - box.y, other.y - _ROW_GAP - box.bottom}
    dy = next(
        height for height in sorted(heights, key=lambda height: (abs(height - dy), -height))
        if not any(box.moved(0, height).shares_a_row_with(other) for box, other in in_the_way)
    )
    for step, box in block.items():
        corner = box.moved(dx, dy)
        placed[step] = (float(round(corner.x)), float(round(corner.y)))
        obstacles.append(corner)


def _parts(steps: Iterable[str], links: Sequence[tuple[str, str]]) -> list[list[str]]:
    """The new steps that links between them join, part by part, in the order they were given."""
    part_of = {step: [step] for step in steps}
    for source, target in links:
        if source in part_of and target in part_of and part_of[source] is not part_of[target]:
            joined = part_of[source]
            joined += part_of[target]
            for step in part_of[target]:
                part_of[step] = joined
    order = {step: index for index, step in enumerate(part_of)}
    return [sorted(part, key=order.__getitem__) for part in {id(part): part for part in part_of.values()}.values()]


def _columns(part: list[str], heights: Mapping[str, float], links: Sequence[tuple[str, str]]) -> dict[str, Box]:
    """A part laid out from (0, 0): each step one column behind the last it reads from, level with the highest of them."""
    inside = set(part)
    sources: dict[str, list[str]] = defaultdict(list)
    for source, target in links:
        if source in inside and target in inside:
            sources[target].append(source)
    column: dict[str, int] = {}
    for step in topological_order(part, (EdgeRef(a, None, b, None) for b in sources for a in sources[b])):
        # A link back into a loop leads to a step that has no column yet, and moves nothing.
        column[step] = max((column[source] + 1 for source in sources[step] if source in column), default=0)
    boxes: dict[str, Box] = {}
    for number in range(max(column.values()) + 1):
        members = [step for step in part if column[step] == number]
        level = {step: min((boxes[source].y for source in sources[step] if source in boxes), default=0.0) for step in members}
        bottom = -float(_ROW_GAP)
        for step in sorted(members, key=level.__getitem__):
            top = max(level[step], bottom + _ROW_GAP)
            boxes[step] = Box(number * _STRIDE, top, NODE_WIDTH, heights[step])
            bottom = top + heights[step]
    return boxes
