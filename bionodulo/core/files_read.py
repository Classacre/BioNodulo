"""The files a step reads that no input names by itself.

An input whose type is a file or a folder says all there is to say: its value
is one path, or several with commas or line breaks between them. The rest a
node class declares (:class:`~bionodulo.nodes.base.BaseNode`), so that the key
of a stored result changes with every file the step reads:

* ``FILES_IN_TEXT`` names the inputs that hold a path inside a longer text,
  each with the shape of that text, a word of :data:`TEXT_SHAPES`;
* ``FILES_BESIDE`` names the inputs next to whose file the step reads others,
  each with the endings of those (see :func:`beside`);
* ``OTHER_FILES_READ`` lists what neither can say, such as the files a sheet
  names (see :func:`listed_in`).

Only files that exist count, so a path that is offered here and is none costs
nothing. The engine reads the declarations in
``bionodulo/execution/engine/inputs.py``.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Iterable, Iterator
from typing import Any

# How a text names the files in it. A pattern finds the pieces of the text; the
# group that took part is the path, without the blanks around it. A text that
# is the path of something that is there is taken as one path, whatever its shape.
TEXT_SHAPES: dict[str, re.Pattern[str] | None] = {
    # The whole text, or nothing: a value that may be a path or may be data.
    "path": None,
    # Paths with commas or line breaks between them.
    "list": re.compile(r"([^,\r\n]+)"),
    # One path on each line.
    "lines": re.compile(r"([^\r\n]+)"),
    # "table.tsv:column"; a drive and an address have a colon of their own, so the last one counts.
    "path:column": re.compile(r"\A(?![A-Za-z][\w+.-]*:[\\/][^:]*\Z)(.+):", re.DOTALL),
    # "matrix.mcool::/resolutions/1000".
    "path::group": re.compile(r"\A(.+?)::", re.DOTALL),
    # "column:levels.txt,other:levels2.txt".
    "name:path": re.compile(r"(?:\A|,)[^:,]*:([^,]+)"),
    # On each line, or between semicolons, a name, then a tab or blanks, then the path.
    "name path": re.compile(r"(?:\A|[;\r\n])[^\S\t\r\n]*(?:[^\t;\r\n]*\t|[^\s;]+[^\S\t\r\n]+)([^\t;\r\n]+)"),
    # EMBOSS addresses with commas between them: "fasta::reads.fa:seq1", "reads.fa:seq1[1:20]", "@list.txt" and
    # "list::list.txt".
    "address": re.compile(
        r"(?:\A|,)\s*@?(?:[\w-]+::)?([^,]+?)(?::[^:,/\\]*)?(?:\[[^\[\],/\\]*:[^\[\],/\\]*\]\s*)?(?=,|\Z)"
    ),
    # Every text of a JSON value, or of a text that is JSON; any other text is a list.
    "json": re.compile(r"([^,\r\n]+)"),
    # The words of a command line or a script, quoted ones whole, and what follows a "=".
    "words": re.compile(r""""([^"\r\n]+)"|'([^'\r\n]+)'|([^\s"'`=<>|&;,(){}\[\]]+)"""),
}

# A command line or a script is run in the step's own folder, and a word in it
# that looks like a path may be anything else: it is read for the key only.
_KEPT_AS_WRITTEN = frozenset({"words"})

# What tools look for beside an alignment and beside a reference.
ALIGNMENT_INDEX = (".bai", "^.bai", ".csi", ".crai")
REFERENCE_INDEX = (".fai", ".gzi")

# A sheet that lists files is read up to here for its names.
_SHEET_CHARACTERS = 4 * 1024 * 1024
_CELLS = re.compile(r"[^\t,;\r\n\"']+")


def text_shapes(node_class: Any) -> dict[str, str]:
    """The inputs of *node_class* that hold files inside a longer text, each with its shape."""
    declared = getattr(node_class, "FILES_IN_TEXT", None)
    return dict(declared) if isinstance(declared, dict) else {}


def is_looked_up(shape: str) -> bool:
    """Whether a relative path in a text of this shape is looked for in the workspace, as in a file input."""
    return shape not in _KEPT_AS_WRITTEN


def is_there(text: str) -> bool:
    """Whether *text* is the path of a file or folder, read from the start folder when it is relative."""
    try:
        return 0 < len(text) < 4096 and os.path.exists(os.path.expanduser(text))
    except (OSError, ValueError):
        return False


def each_path(value: Any, shape: str, change: Callable[[str], str]) -> Any:
    """*value* with each path in it, as *shape* says, replaced by what *change* makes of it.

    A list is taken item by item; what lies deeper, and a mapping, is walked
    with the shape ``json`` only. A text in which nothing changes is returned
    as it is.
    """
    if isinstance(value, (list, tuple)):
        return [each_path(item, shape, change) if shape == "json" or isinstance(item, str) else item for item in value]
    if isinstance(value, dict):
        return {key: each_path(item, shape, change) for key, item in value.items()} if shape == "json" else value
    if not isinstance(value, str):
        return value
    whole = change(value)
    pattern = TEXT_SHAPES[shape]
    if whole != value or pattern is None or is_there(value):
        return whole
    if shape == "json" and value.lstrip()[:1] in ("[", "{"):
        try:
            parsed = json.loads(value)
        except (ValueError, RecursionError):
            return value
        changed = each_path(parsed, shape, change)
        return value if changed == parsed else json.dumps(changed, ensure_ascii=False)

    def replaced(match: re.Match[str]) -> str:
        group = match.lastindex or 0
        piece = match.group(group)
        path = piece.strip()
        if not path:
            return match.group()
        new = change(path)
        if new == path and shape == "words" and group < 3:
            # A quoted word that is a command line itself: bash -c "sort /data/a.tsv".
            new = pattern.sub(replaced, path)
        if new == path:
            return match.group()
        start = match.start(group) - match.start()
        return match.group()[:start] + piece.replace(path, new, 1) + match.group()[start + len(piece):]

    return pattern.sub(replaced, value)


def _texts(value: Any, shape: str) -> Iterator[str]:
    """The texts of *value* that :func:`each_path` reads."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple)) or (isinstance(value, dict) and shape == "json"):
        for item in value.values() if isinstance(value, dict) else value:
            if shape == "json" or isinstance(item, str):
                yield from _texts(item, shape)


def paths_in(value: Any, shape: str) -> list[str]:
    """The paths inside the texts of *value*, each once; a text that is one path by itself holds none."""
    found: dict[str, None] = {}
    for text in _texts(value, shape):
        inside: dict[str, None] = {}

        def collect(path: str, inside: dict[str, None] = inside) -> str:
            inside[path] = None
            return path

        each_path(text, shape, collect)
        inside.pop(text, None)
        found |= inside
    return list(found)


def beside(value: Any, endings: Iterable[str]) -> list[str]:
    """Where the files next to each path of *value* are when they are there.

    An ending is put behind the path (``.bai``: ``a.bam.bai``), or in place of
    its last ending when it begins with ``^`` (``^.bai``: ``a.bai``). One that
    ends in ``*`` stands for every file of the folder that goes on that way,
    for an index or a database that is named by what its files begin with.
    """
    found: dict[str, None] = {}
    for path in (*_texts(value, "list"), *paths_in(value, "list")):
        path = os.path.expanduser(path.strip())
        if not path:
            continue
        for ending in (endings,) if isinstance(endings, str) else endings:
            stem = os.path.splitext(path)[0] if ending.startswith("^") else path
            ending = ending.removeprefix("^")
            if not ending.endswith("*"):
                found[stem + ending] = None
                continue
            folder, name = os.path.split(stem + ending[:-1])
            try:
                names = sorted(os.listdir(folder)) if folder else []
            except (OSError, ValueError):
                continue
            found.update((os.path.join(folder, entry), None) for entry in names if entry.startswith(name))
    return list(found)


def listed_in(sheet: Any, *folders: Any) -> list[str]:
    """The paths a text file names: its cells and the words in them, a relative one from each of *folders*.

    For a sheet, a list of files or a settings file. Nothing when *sheet* is
    not the path of a file.
    """
    try:
        with open(os.path.expanduser(str(sheet or "").strip()), encoding="utf-8", errors="replace") as handle:
            text = handle.read(_SHEET_CHARACTERS)
    except (OSError, ValueError):
        return []
    found: dict[str, None] = {}
    for cell in _CELLS.findall(text):
        for name in (cell.strip(), *cell.split()):
            if not ("/" in name or os.sep in name or "." in name) or not any(map(str.isalpha, name)):
                continue
            place = os.path.expanduser(name)
            if os.path.isabs(place):
                found[place] = None
            else:
                found.update((os.path.join(str(folder) or os.curdir, place), None) for folder in folders)
    return list(found)
