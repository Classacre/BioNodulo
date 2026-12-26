"""Whether a download came whole: the bytes that arrived against the length the server announced.

``urllib`` hands an answer over piece by piece and ends without an error when
the connection breaks off, so the part that came looks like the whole file.
Whoever fetches a file with it reads through :func:`pieces`. httpx, botocore,
curl and ``urllib``'s own ``read()`` without a size compare by themselves.
"""

from __future__ import annotations

import http.client
import urllib.parse
from collections.abc import Iterator
from typing import Any

_PIECE_BYTES = 1024 * 1024


class BrokenDownload(ValueError):
    """What came is not the whole file. A second download may mend it."""


def in_short(error: BrokenDownload) -> str:
    """What happened, without what to do about it: for the note that the download is made again."""
    return str(error).partition(". ")[0]


def plain_address(url: str) -> str:
    """*url* without a user name, a password, a query and a fragment, each of which can hold a key."""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return "the address"
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], parts.path, "", ""))


def broke_off(url: str, came: int, announced: int | None, reason: str = "") -> BrokenDownload:
    """The error for a download of *url* that ended after *came* bytes."""
    of = "" if announced is None else f" of {announced:,}"
    why = f" ({reason})" if reason else ""
    # The address last: it can be long, and the editor cuts a long message.
    return BrokenDownload(
        f"The download broke off after {came:,}{of} bytes{why}. Run the workflow again. If it breaks off again, the server "
        f"or a proxy on the way is the cause: get the file another way and use your copy. Address: {plain_address(url)}"
    )


def announced_length(response: Any) -> int | None:
    """How many bytes the server says it sends, None when it does not say.

    The number counts the bytes on the way, and ``urllib`` unpacks none of
    them, so it also holds for an answer with a ``Content-Encoding``: many
    servers name one for every ``.gz`` file. An answer in chunks marks its own
    end, and a length beside it does not count (RFC 9112, 6.3).
    """
    headers = getattr(response, "headers", None)
    if headers is None or headers.get("Transfer-Encoding"):
        return None
    try:
        length = int(headers.get("Content-Length") or "")
    except ValueError:
        return None
    return length if length >= 0 else None


def pieces(response: Any, url: str, size: int = _PIECE_BYTES) -> Iterator[bytes]:
    """The content of an answer of ``urllib``, piece by piece.

    Raises :class:`BrokenDownload` when the connection breaks or ends before
    all that was announced has come. More than announced is taken as it is: over
    HTTP nothing behind the announced end is read, and an FTP server names the
    size in a remark that need not fit a file that is still growing.
    """
    announced = announced_length(response)
    came = 0
    while True:
        try:
            piece = response.read(size)
        except http.client.IncompleteRead as exc:
            raise broke_off(url, came + len(exc.partial), announced) from exc
        except (OSError, http.client.HTTPException) as exc:
            raise broke_off(url, came, announced, str(exc) or type(exc).__name__) from exc
        if not piece:
            break
        came += len(piece)
        yield piece
    if announced is not None and came < announced:
        raise broke_off(url, came, announced)
