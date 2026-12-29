"""Split a child process's output into lines without a line-length limit.

``asyncio.StreamReader.readline()`` gives up on a line longer than the reader's
64 KiB limit: it raises, the reading task dies, the pipe fills and the child
blocks on its next write. Tool output often has such lines (long-read SAM and
FASTQ records, single-line JSON or FASTA) or none at all (progress bars that
redraw themselves with a bare carriage return). This module reads fixed-size
chunks instead and does the splitting itself.
"""

from __future__ import annotations

import asyncio
import codecs
import re
from typing import AsyncIterator

CHUNK_SIZE = 64 * 1024

# One terminator each: CRLF, a bare CR (a progress bar redrawing its line) or LF.
_TERMINATOR = re.compile(r"\r\n|\r|\n")


class LineSplitter:
    """Turn a byte stream into decoded lines, fed one chunk at a time.

    Bytes are decoded as UTF-8 with replacement characters for invalid
    sequences, and a character split across two chunks is decoded whole.
    ``\\n``, ``\\r\\n`` and a lone ``\\r`` each end a line; a ``\\r`` at the end of
    a chunk ends its line at once, and a ``\\n`` that starts the next chunk is
    then taken as the rest of that CRLF.

    With ``max_line_chars`` set, a longer line keeps its first
    ``max_line_chars`` characters plus a note of how many were left out, so a
    child that never ends a line cannot make the splitter hold all of it.
    """

    def __init__(self, *, max_line_chars: int | None = None) -> None:
        if max_line_chars is not None and max_line_chars < 1:
            raise ValueError("max_line_chars must be positive")
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._max_line_chars = max_line_chars
        self._parts: list[str] = []
        self._kept = 0
        self._dropped = 0
        self._after_cr = False

    def feed(self, data: bytes) -> list[str]:
        """Return the lines that *data* completes."""
        return self._split(self._decoder.decode(data))

    def finish(self) -> list[str]:
        """Return what is left at end of stream, including an unterminated line."""
        lines = self._split(self._decoder.decode(b"", final=True))
        if self._parts or self._dropped:
            lines.append(self._take())
        return lines

    def _split(self, text: str) -> list[str]:
        if not text:
            return []
        if self._after_cr:
            self._after_cr = False
            if text[0] == "\n":
                text = text[1:]
        lines: list[str] = []
        start = 0
        for match in _TERMINATOR.finditer(text):
            self._append(text[start:match.start()])
            lines.append(self._take())
            start = match.end()
        if start == len(text) and text.endswith("\r"):
            self._after_cr = True
        self._append(text[start:])
        return lines

    def _append(self, segment: str) -> None:
        if not segment:
            return
        if self._max_line_chars is not None:
            room = self._max_line_chars - self._kept
            if len(segment) > room:
                self._dropped += len(segment) - max(room, 0)
                segment = segment[:max(room, 0)]
                if not segment:
                    return
        self._parts.append(segment)
        self._kept += len(segment)

    def _take(self) -> str:
        line = "".join(self._parts)
        if self._dropped:
            line += f" [... {self._dropped} more characters]"
        self._parts.clear()
        self._kept = 0
        self._dropped = 0
        return line


async def iter_lines(
    stream: asyncio.StreamReader,
    *,
    chunk_size: int = CHUNK_SIZE,
    max_line_chars: int | None = None,
) -> AsyncIterator[str]:
    """Yield the decoded lines of *stream* until EOF; see :class:`LineSplitter`."""
    splitter = LineSplitter(max_line_chars=max_line_chars)
    while chunk := await stream.read(chunk_size):
        for line in splitter.feed(chunk):
            yield line
    for line in splitter.finish():
        yield line
