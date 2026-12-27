"""Which address a key of the person or of the operator may be sent to.

A key that comes from the environment, the settings or the store of the app
belongs to one service. A step names the address it calls, and the step may
come from somebody else, so such a key goes to the service's own address and
to the one the operator configured. For every other address the step brings a
key of its own: typed there, or named as ``credential://name``.
"""

from __future__ import annotations

import re
from urllib.parse import SplitResult, urlsplit

# Programs disagree about where the host ends in an address with one of these.
_UNCLEAR_RE = re.compile(r"[\s\\@\x00-\x1f\x7f]")


def _read(address: str) -> SplitResult | None:
    text = address.strip()
    if _UNCLEAR_RE.search(text):
        return None
    try:
        parts = urlsplit(text)
        parts.port  # noqa: B018 - raises for a port that is no number
    except ValueError:
        return None
    return parts if parts.hostname else None


def is_address_of(address: str, host: str) -> bool:
    """Whether *address* leads to *host*, or a host below it, over HTTPS and its usual port."""
    parts = _read(address)
    if parts is None or parts.scheme != "https" or parts.port not in (None, 443):
        return False
    named = parts.hostname or ""
    return named == host or named.endswith(f".{host}")


def is_same_address(address: str, configured: str) -> bool:
    """Whether *address* is the one that was *configured*, path included: one host can serve many customers."""
    if address.strip() == configured.strip() != "":
        return True
    one, other = _read(address), _read(configured)
    if one is None or other is None:
        return False

    def place(parts: SplitResult) -> tuple[str, str | None, int | None, str, str]:
        usual = {"http": 80, "https": 443}.get(parts.scheme)
        return parts.scheme, parts.hostname, parts.port or usual, parts.path.rstrip("/"), parts.query

    return place(one) == place(other)


def needs_own_key(address: str, *settings: str, typed: str = "api_key") -> str:
    """The message for a step that names *address* and brings no key; *settings* say where one can be configured."""
    parts = _read(address)
    where = f"{parts.hostname}: " if parts is not None else ""
    configured = f" and to the one set in {' or '.join(settings)}" if settings else ""
    return (
        f"{where}this address needs a key of its own. Type it into {typed}, or name a stored one there as "
        f"credential://name. A key that BioNodulo keeps goes only to the provider's own address{configured}."
    )
