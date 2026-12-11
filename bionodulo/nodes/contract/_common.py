"""Helpers shared by the contract models.

``canonical_json_bytes`` defines the bytes every ``contract_digest`` hashes:
it must keep producing exactly the same output for the same value.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import urlsplit

from pydantic import BaseModel


_MAX_JSON_NUMBER_COEFFICIENT_DIGITS = 256
_MAX_JSON_NUMBER_EXPONENT = 4096
_MAX_JSON_NUMBER_ADJUSTED_EXPONENT = 4096
_MAX_JSON_INTEGER_BITS = 851  # ceil(256 * log2(10))
_MAX_JSON_NESTING_DEPTH = 64
_MAX_CANONICAL_JSON_BYTES = 1024 * 1024
_JSON_NUMBER_RE = re.compile(
    r"(?P<sign>-?)(?P<integer>0|[1-9][0-9]*)(?:\.(?P<fraction>[0-9]+))?"
    r"(?:[eE](?P<exponent_sign>[+-]?)(?P<exponent>[0-9]+))?"
)


@dataclass(frozen=True, slots=True)
class _JsonNumber:
    canonical: str


def _parse_bounded_json_exponent(sign: str, digits: str) -> int:
    significant = digits.lstrip("0") or "0"
    maximum = str(_MAX_JSON_NUMBER_EXPONENT)
    if len(significant) > len(maximum) or (len(significant) == len(maximum) and significant > maximum):
        raise ValueError(f"JSON number exponent magnitude may be at most {_MAX_JSON_NUMBER_EXPONENT}")
    exponent = int(significant)
    return -exponent if sign == "-" else exponent


def _normalize_json_number(
    *,
    negative: bool,
    coefficient: str,
    exponent: int,
) -> _JsonNumber:
    if len(coefficient) > _MAX_JSON_NUMBER_COEFFICIENT_DIGITS:
        raise ValueError(f"JSON number coefficient may have at most {_MAX_JSON_NUMBER_COEFFICIENT_DIGITS} digits")

    significant = coefficient.lstrip("0")
    if not significant:
        return _JsonNumber("0")
    trimmed = significant.rstrip("0")
    exponent += len(significant) - len(trimmed)
    adjusted_exponent = exponent + len(trimmed) - 1
    if abs(adjusted_exponent) > _MAX_JSON_NUMBER_ADJUSTED_EXPONENT:
        raise ValueError(f"JSON number adjusted exponent magnitude may be at most {_MAX_JSON_NUMBER_ADJUSTED_EXPONENT}")

    mantissa = trimmed if len(trimmed) == 1 else f"{trimmed[0]}.{trimmed[1:]}"
    exponent_suffix = "" if adjusted_exponent == 0 else f"e{adjusted_exponent}"
    sign = "-" if negative else ""
    return _JsonNumber(f"{sign}{mantissa}{exponent_suffix}")


def _parse_json_number(value: str) -> _JsonNumber:
    matched = _JSON_NUMBER_RE.fullmatch(value)
    if matched is None:
        raise ValueError(f"invalid JSON number: {value}")
    fraction = matched.group("fraction") or ""
    exponent_digits = matched.group("exponent") or "0"
    explicit_exponent = _parse_bounded_json_exponent(
        matched.group("exponent_sign") or "",
        exponent_digits,
    )
    return _normalize_json_number(
        negative=matched.group("sign") == "-",
        coefficient=matched.group("integer") + fraction,
        exponent=explicit_exponent - len(fraction),
    )


def _decimal_json_number(value: Decimal) -> _JsonNumber:
    if not value.is_finite():
        raise ValueError("JSON numbers must be finite")
    parts = value.as_tuple()
    exponent = parts.exponent
    if not isinstance(exponent, int) or abs(exponent) > _MAX_JSON_NUMBER_EXPONENT:
        raise ValueError(f"JSON number exponent magnitude may be at most {_MAX_JSON_NUMBER_EXPONENT}")
    coefficient = "".join(str(digit) for digit in parts.digits) or "0"
    return _normalize_json_number(
        negative=bool(parts.sign),
        coefficient=coefficient,
        exponent=exponent,
    )


def canonical_json_bytes(value: object, *, label: str) -> bytes:
    parts: list[str] = []
    size = 0
    active_containers: set[int] = set()

    def append(token: str) -> None:
        nonlocal size
        size += len(token)
        if size > _MAX_CANONICAL_JSON_BYTES:
            raise ValueError(f"canonical JSON may be at most {_MAX_CANONICAL_JSON_BYTES} bytes")
        parts.append(token)

    def serialize(selected: object, depth: int) -> None:
        if selected is None:
            append("null")
            return
        if type(selected) is bool:
            append("true" if selected else "false")
            return
        if isinstance(selected, _JsonNumber):
            append(selected.canonical)
            return
        if type(selected) is int:
            if selected.bit_length() > _MAX_JSON_INTEGER_BITS:
                raise ValueError(
                    f"JSON number coefficient may have at most {_MAX_JSON_NUMBER_COEFFICIENT_DIGITS} digits"
                )
            append(_parse_json_number(str(selected)).canonical)
            return
        if type(selected) is float:
            if not math.isfinite(selected):
                raise ValueError("JSON numbers must be finite")
            append(_parse_json_number(repr(selected)).canonical)
            return
        if isinstance(selected, Decimal):
            append(_decimal_json_number(selected).canonical)
            return
        if type(selected) is str:
            if len(selected) + 2 > _MAX_CANONICAL_JSON_BYTES - size:
                raise ValueError(f"canonical JSON may be at most {_MAX_CANONICAL_JSON_BYTES} bytes")
            append(json.dumps(selected, ensure_ascii=True))
            return
        if type(selected) is list:
            container_depth = depth + 1
            if container_depth > _MAX_JSON_NESTING_DEPTH:
                raise ValueError(f"JSON nesting depth may be at most {_MAX_JSON_NESTING_DEPTH}")
            if 2 * len(selected) + 1 > _MAX_CANONICAL_JSON_BYTES:
                raise ValueError(f"canonical JSON may be at most {_MAX_CANONICAL_JSON_BYTES} bytes")
            identity = id(selected)
            if identity in active_containers:
                raise ValueError("canonical JSON must not contain container cycles")
            active_containers.add(identity)
            try:
                append("[")
                for index, item in enumerate(selected):
                    if index:
                        append(",")
                    serialize(item, container_depth)
                append("]")
            finally:
                active_containers.remove(identity)
            return
        if type(selected) is dict:
            container_depth = depth + 1
            if container_depth > _MAX_JSON_NESTING_DEPTH:
                raise ValueError(f"JSON nesting depth may be at most {_MAX_JSON_NESTING_DEPTH}")
            if any(type(key) is not str for key in selected):
                raise ValueError("JSON object keys must be strings")
            if 5 * len(selected) + 1 > _MAX_CANONICAL_JSON_BYTES:
                raise ValueError(f"canonical JSON may be at most {_MAX_CANONICAL_JSON_BYTES} bytes")
            identity = id(selected)
            if identity in active_containers:
                raise ValueError("canonical JSON must not contain container cycles")
            active_containers.add(identity)
            try:
                append("{")
                for index, key in enumerate(sorted(selected)):
                    if index:
                        append(",")
                    if len(key) + 2 > _MAX_CANONICAL_JSON_BYTES - size:
                        raise ValueError(f"canonical JSON may be at most {_MAX_CANONICAL_JSON_BYTES} bytes")
                    append(json.dumps(key, ensure_ascii=True))
                    append(":")
                    serialize(selected[key], container_depth)
                append("}")
            finally:
                active_containers.remove(identity)
            return
        raise ValueError(f"unsupported JSON value type: {type(selected).__name__}")

    try:
        serialize(value, 0)
        return "".join(parts).encode("ascii")
    except (RecursionError, ValueError) as error:
        raise ValueError(f"{label} must be canonical finite JSON: {error}") from error


def sha256_json(value: object) -> str:
    """Digest of *value* as compact ASCII JSON with sorted keys; other objects count as ``str``."""

    payload = json.dumps(
        value,
        ensure_ascii=True,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
        default=str,
    ).encode("ascii")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def sha256_digest(model: BaseModel) -> str:
    """Digest of a model's JSON dump, which holds only JSON values."""

    return sha256_json(model.model_dump(mode="json"))


def require_unique_sorted(values: Sequence[str], *, label: str) -> None:
    if len(set(values)) != len(values):
        raise ValueError(f"{label} must be unique")
    if tuple(values) != tuple(sorted(values)):
        raise ValueError(f"{label} must be canonically ordered")


def first_duplicate(values: Sequence[str]) -> str | None:
    seen: set[str] = set()
    for value in values:
        if value in seen:
            return value
        seen.add(value)
    return None


def validate_source_uri(value: str, *, label: str) -> str:
    """Accept an absolute https or file URI without credentials or a fragment."""

    parsed = urlsplit(value)
    if parsed.scheme not in {"https", "file"}:
        raise ValueError(f"{label} must use https or file")
    if parsed.scheme == "https" and not parsed.hostname:
        raise ValueError(f"{label} must name a host when it uses https")
    if parsed.scheme == "file" and not parsed.path.startswith("/"):
        raise ValueError(f"{label} must be an absolute path when it uses file")
    if parsed.username is not None or parsed.password is not None or parsed.fragment:
        raise ValueError(f"{label} must not contain credentials or a fragment")
    return value
