"""Credential resolution and response redaction helpers."""

from __future__ import annotations

import re
from typing import Any, Mapping

REDACTED = "***"
CREDENTIAL_REFERENCE_PREFIX = "credential://"

_SECRET_KEY_PARTS = frozenset({
    "apikey",
    "api_key",
    "authorization",
    "auth",
    "bearer",
    "client_secret",
    "credential",
    "key",
    "password",
    "secret",
    "token",
})


# Run-together spellings such as "accesstoken" or "openaiapikey" are matched by
# their ending. Bare "key" and "auth" are left out on purpose: "monkey",
# "turnkey" and "oauth" are not secrets.
_SECRET_KEY_SUFFIXES = (
    "apikey",
    "credential",
    "password",
    "privatekey",
    "secret",
    "token",
)

_ACRONYM_BOUNDARY = re.compile(r"([A-Z]+)([A-Z][a-z])")
_CAMEL_BOUNDARY = re.compile(r"([a-z0-9])([A-Z])")

# Entries of a {"name": "OPENAI_API_KEY", "value": "..."} list (container env,
# CI variables) carry the secret under a neutral key.
_PAIR_NAME_KEYS = frozenset({"name", "key"})
_PAIR_VALUE_KEY = "value"


def is_secret_key(key: Any) -> bool:
    """Return whether a mapping key is likely to contain a secret value."""
    text = _CAMEL_BOUNDARY.sub(r"\1_\2", _ACRONYM_BOUNDARY.sub(r"\1_\2", str(key).strip()))
    normalized = text.lower().replace("-", "_").replace(".", "_")
    compact = normalized.replace("_", "")
    if normalized in _SECRET_KEY_PARTS or compact in _SECRET_KEY_PARTS:
        return True
    if compact.endswith(_SECRET_KEY_SUFFIXES):
        return True
    return any(part in normalized.split("_") for part in _SECRET_KEY_PARTS)


def _names_a_secret(mapping: dict[Any, Any]) -> bool:
    return any(
        str(key).lower() in _PAIR_NAME_KEYS and isinstance(item, str) and is_secret_key(item)
        for key, item in mapping.items()
    )


def redact_tree(value: Any, *, parent_key: Any = "") -> Any:
    """Recursively mask values under secret-like keys.

    The ``value`` of a name/value pair whose name is secret-like is masked too.
    """
    if is_secret_key(parent_key):
        return REDACTED
    if isinstance(value, dict):
        names_secret = _names_a_secret(value)
        return {
            key: REDACTED
            if names_secret and str(key).lower() == _PAIR_VALUE_KEY
            else redact_tree(item, parent_key=key)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_tree(item, parent_key=parent_key) for item in value]
    if isinstance(value, tuple):
        return [redact_tree(item, parent_key=parent_key) for item in value]
    return value


# Secrets that give themselves away by their shape, whatever name they sit
# under: PEM private keys, bearer headers, JSON web tokens and the prefixed
# keys of common providers (OpenAI, Anthropic, Stripe, GitHub, GitLab, Slack,
# AWS access key ids, Google, Hugging Face).
_SECRET_SHAPE_RE = re.compile(
    r"""
      -----BEGIN[ ][A-Z ]*PRIVATE[ ]KEY-----.*?(?:-----END[ ][A-Z ]*PRIVATE[ ]KEY-----|\Z)
    | \bBearer\s+[A-Za-z0-9._~+/=-]{8,}
    | \beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}
    | \b[sr]k[-_][A-Za-z0-9_-]{16,}
    | \bgh[pousr]_[A-Za-z0-9]{20,}
    | \bgithub_pat_[A-Za-z0-9_]{20,}
    | \bglpat-[A-Za-z0-9_-]{16,}
    | \bxox[abeprs]-[A-Za-z0-9-]{10,}
    | \bA[KS]IA[0-9A-Z]{16}\b
    | \bAIza[0-9A-Za-z_-]{30,}
    | \bhf_[A-Za-z0-9]{20,}
    """,
    re.VERBOSE | re.DOTALL,
)
# scheme://, optional user info, host and path, optional query string. The
# scheme is bounded so a long dotted word is not rescanned from every dot.
_URL_RE = re.compile(r"""\b([A-Za-z][A-Za-z0-9+.-]{1,15}://)([^\s/?#@'"<>]*@)?([^\s?#'"<>]*)(\?[^\s#'"<>]*)?""")
# A long unbroken run of key-like characters is taken apart into its pieces
# (a UUID, or letters and digits between separators). A piece that reads as
# ordinary text is a word (camelCase included), an acronym or a number, each
# optionally numbered (chr12, R1); every camelCase hump must start with a
# capital, which keeps that match linear. What is left is mixed letters and
# digits, and enough of it side by side is taken for a key or a digest.
_OPAQUE_RUN_RE = re.compile(r"[A-Za-z0-9+/=_-]{24,}")
_OPAQUE_PIECE_RE = re.compile(
    r"(?<![A-Za-z0-9])[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}(?![A-Za-z0-9])|[A-Za-z0-9]+"
)
_PLAIN_PIECE_RE = re.compile(r"[A-Z]?[a-z]+(?:[A-Z][a-z]+)*[0-9]*|[A-Z]+[0-9]*|[0-9]+")
_OPAQUE_MIN_CHARS = 20


def _mask_url(match: re.Match[str]) -> str:
    scheme, user_info, location, query = match.groups()
    return f"{scheme}{f'{REDACTED}@' if user_info else ''}{location}{f'?{REDACTED}' if query else ''}"


def _mask_opaque_run(match: re.Match[str]) -> str:
    run = match.group(0)
    masked: list[str] = []
    copied = 0
    start = end = size = 0

    def mask_group() -> None:
        nonlocal copied
        if size >= _OPAQUE_MIN_CHARS:
            masked.append(run[copied:start] + REDACTED)
            copied = end

    for piece in _OPAQUE_PIECE_RE.finditer(run):
        text = piece.group(0)
        # A UUID names a run or a file; masking it would blank most paths.
        if "-" in text or _PLAIN_PIECE_RE.fullmatch(text):
            mask_group()
            size = 0
            continue
        if size == 0:
            start = piece.start()
        end = piece.end()
        size += len(text)
    mask_group()
    masked.append(run[copied:])
    return "".join(masked)


def redact_secret_text(text: str) -> str:
    """Mask what looks like a secret inside free text, by the value alone.

    :func:`redact_tree` only knows a secret by the name of its key. Text that
    is stored or shown without one (an error message quoting a command line, a
    node output on a port called ``text``) is masked here instead: known token
    shapes, the user info and the query string of a URL (where a signed URL
    keeps its signature), and long random-looking runs such as hex digests and
    base64 keys. File paths, sample names, sequences and UUIDs are left alone;
    a random-looking part of a path is masked on its own.
    """
    text = _SECRET_SHAPE_RE.sub(REDACTED, text)
    text = _URL_RE.sub(_mask_url, text)
    return _OPAQUE_RUN_RE.sub(_mask_opaque_run, text)


def merge_api_secrets(
    configured: Mapping[str, Any] | None,
    overrides: Mapping[str, Any] | None,
) -> dict[str, str]:
    """Merge configured and per-run secrets; per-run values take precedence."""
    merged: dict[str, str] = {}
    for source in (configured or {}, overrides or {}):
        for key, value in source.items():
            if value is None:
                continue
            merged[str(key)] = str(value)
    return merged


def credential_reference_key(value: Any) -> str:
    """Return the secret key from a credential:// reference, or an empty string."""
    text = str(value or "").strip()
    if not text.lower().startswith(CREDENTIAL_REFERENCE_PREFIX):
        return ""
    return text[len(CREDENTIAL_REFERENCE_PREFIX):].strip()


def resolve_secret_value(
    explicit: Any,
    context: Any,
    *fallback_keys: str,
    default: str = "",
) -> str:
    """Resolve a direct value, credential:// reference, or fallback context secret."""
    text = str(explicit or "").strip()
    reference_key = credential_reference_key(text)
    if reference_key:
        if context is not None and hasattr(context, "resolve_secret"):
            resolved = context.resolve_secret(reference_key)
            if resolved not in (None, ""):
                return str(resolved).strip()
        return default
    if text:
        return text
    if context is not None and hasattr(context, "resolve_secret"):
        for key in fallback_keys:
            resolved = context.resolve_secret(key)
            if resolved not in (None, ""):
                return str(resolved).strip()
    return default
