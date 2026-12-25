"""What a step does with an assembly or pangenome graph that is packed.

Most programs that read a GFA file pass over every line they do not know. In a
packed file they know none, so they read an empty graph, and some of them end
well with it. Whether a file is packed is told by how it begins, never by its
name: downloads and people give a file any name.
"""

from __future__ import annotations

import gzip
import re
import shlex
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bionodulo.nodes.command_node import _unprobed

_GZIP = b"\x1f\x8b"
_OTHER_PACKINGS = ((b"BZh", "bzip2"), (b"\xfd7zXZ\x00", "xz"), (b"\x28\xb5\x2f\xfd", "zstd"), (b"PK\x03\x04", "zip"))
# The type of a GFA line is one character that stands alone before a tab; a comment begins with #.
_GFA_LINE = re.compile(rb"#|[A-Z*][\t\r\n]")


@dataclass(frozen=True)
class GraphFile:
    """The file a tool gets, and the command that unpacks it before the tool starts, if it has to be unpacked."""

    path: str
    unpack: tuple[str, ...] = ()

    @property
    def shell_start(self) -> list[str]:
        """What stands before the tool in the command list of a shell node: nothing for a file that is not packed."""
        return [*self.unpack, ">", self.path, "&&"] if self.unpack else []

    @property
    def script_start(self) -> list[str]:
        """The same as a line of a Bash script."""
        return [f"{shlex.join(self.unpack)} > {shlex.quote(self.path)}"] if self.unpack else []


def readable_graph(
    value: Any, folder: str | Path, *, name: str = "unpacked.gfa", tool_goes_by_name: bool = False
) -> GraphFile:
    """The graph *value* names, for a tool that reads plain text: a packed one is unpacked into *folder* as *name*.

    With *tool_goes_by_name* a file that is only called .gz is copied to that
    name too, because the tool would try to unpack it.
    """
    path = str(value)
    refuse_other_packing(path)
    start = _begins(path)
    if start.startswith(_GZIP):
        unpack: tuple[str, ...] = ("gzip", "-dc", path)
    elif start and tool_goes_by_name and path.endswith(".gz"):
        unpack = ("cat", path)
    else:
        return GraphFile(path)
    return GraphFile((Path(folder) / name).as_posix(), unpack)


def refuse_other_packing(value: Any) -> None:
    """Raise ValueError for a file packed with something other than gzip, which no step with a graph input unpacks."""
    start = _begins(value)
    for magic, packing in _OTHER_PACKINGS:
        if start.startswith(magic):
            name = Path(str(value)).name
            raise ValueError(f"{name} is packed with {packing}, which this step cannot unpack: unpack it first")


def holds_gfa(value: Any) -> bool:
    """Whether a graph file, packed or not, holds GFA lines. True for one that is empty or cannot be read yet."""
    path = _on_disk(value)
    opener = gzip.open if _begins(value).startswith(_GZIP) else open
    try:
        with opener(path, "rb") as handle:
            start = handle.read(256).removeprefix(b"\xef\xbb\xbf").lstrip()
    except (OSError, EOFError, ValueError, zlib.error):
        return True
    return not start or _GFA_LINE.match(start) is not None


def _begins(value: Any) -> bytes:
    """The first bytes of a file; none when it is not there, as in a dry run before the steps above it ran."""
    try:
        with open(_on_disk(value), "rb") as handle:
            return handle.read(6)
    except (OSError, ValueError):
        return b""


def _on_disk(value: Any) -> str:
    """The path as the disk knows it, also while a command is rendered with stand-ins for its shell characters."""
    return _unprobed(str(value))
