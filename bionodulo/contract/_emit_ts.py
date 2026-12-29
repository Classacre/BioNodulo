"""Turn the JSON Schema of the contract models into TypeScript declarations.

Only the part of JSON Schema the contract uses is understood: objects with
required and optional properties, open objects, records, arrays, tuples,
string enums and literals, ``$ref`` and ``anyOf`` (unions, including ``null``).
Anything else raises ``ContractEmitError``: the emitter never falls back to a
type that accepts everything, so an unsupported construct is noticed at
export time instead of turning into an unchecked field on the other side.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any

# Keywords that do not change the TypeScript type.
_IGNORED = frozenset({
    "title", "description", "default", "examples", "format", "pattern", "minLength", "maxLength",
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "uniqueItems",
})
_STRUCTURAL = frozenset({
    "type", "items", "prefixItems", "minItems", "maxItems", "properties", "required",
    "additionalProperties", "$ref", "anyOf", "enum", "const",
})
_SCALARS = {"string": "string", "integer": "number", "number": "number", "boolean": "boolean", "null": "null"}
_IDENTIFIER = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
_REF = re.compile(r"#/\$defs/(?P<name>[A-Za-z_][A-Za-z0-9_]*)")


class ContractEmitError(ValueError):
    """The schema uses a construct the TypeScript emitter does not support."""


def literal(value: Any) -> str:
    """A JSON value as a TypeScript literal."""
    return json.dumps(value, ensure_ascii=False)


def type_of(schema: Mapping[str, Any], known: Iterable[str], params: Iterable[str] = ()) -> str:
    """The TypeScript type of one schema.

    ``known`` are the names a ``$ref`` may point at; ``params`` are type
    parameters of a generic declaration, written as themselves.
    """
    return _type(schema, frozenset(known), frozenset(params))


def _type(schema: Mapping[str, Any], known: frozenset[str], params: frozenset[str]) -> str:
    unknown_keys = set(schema) - _IGNORED - _STRUCTURAL
    if unknown_keys:
        raise ContractEmitError(f"unsupported JSON Schema keywords: {', '.join(sorted(unknown_keys))}")
    structural = {key: value for key, value in schema.items() if key in _STRUCTURAL}
    if not structural:
        return "unknown"
    if "$ref" in structural:
        if len(structural) != 1:
            raise ContractEmitError("$ref must stand alone")
        return _ref_name(structural["$ref"], known | params)
    if "anyOf" in structural:
        if len(structural) != 1:
            raise ContractEmitError("anyOf must stand alone")
        return _union(_type(option, known, params) for option in structural["anyOf"])
    if "const" in structural:
        return literal(structural["const"])
    if "enum" in structural:
        values = structural["enum"]
        if not values or not all(isinstance(value, (str, int, bool)) for value in values):
            raise ContractEmitError(f"unsupported enum {values!r}")
        return _union(literal(value) for value in values)
    kind = structural.get("type")
    if not isinstance(kind, str):
        raise ContractEmitError(f"unsupported type {kind!r}")
    if kind in _SCALARS:
        _no_more(structural, "type")
        return _SCALARS[kind]
    if kind == "array":
        return _array(structural, known, params)
    if kind == "object":
        return _record(structural, known, params)
    raise ContractEmitError(f"unsupported type {kind!r}")


def _ref_name(ref: Any, allowed: frozenset[str]) -> str:
    match = _REF.fullmatch(ref) if isinstance(ref, str) else None
    if match is None:
        raise ContractEmitError(f"unsupported $ref {ref!r}")
    name = match.group("name")
    if name not in allowed:
        raise ContractEmitError(f"$ref to {name}, which the contract does not export")
    return name


def _array(schema: Mapping[str, Any], known: frozenset[str], params: frozenset[str]) -> str:
    if "prefixItems" in schema:
        items = schema["prefixItems"]
        if schema.get("minItems") != len(items) or schema.get("maxItems") != len(items) or "items" in schema:
            raise ContractEmitError("only fixed-length tuples are supported")
        _no_more(schema, "type", "prefixItems", "minItems", "maxItems")
        return "[" + ", ".join(_type(item, known, params) for item in items) + "]"
    _no_more(schema, "type", "items", "minItems", "maxItems")
    item = _type(schema.get("items", {}), known, params)
    return f"({item})[]" if " | " in item else f"{item}[]"


def _record(schema: Mapping[str, Any], known: frozenset[str], params: frozenset[str]) -> str:
    if "properties" in schema:
        raise ContractEmitError("an object with properties must be a named model")
    _no_more(schema, "type", "additionalProperties")
    values = schema.get("additionalProperties", True)
    if values is True:
        return "Record<string, unknown>"
    if values is False:
        raise ContractEmitError("an object without properties that refuses every key")
    return f"Record<string, {_type(values, known, params)}>"


def _no_more(schema: Mapping[str, Any], *allowed: str) -> None:
    extra = set(schema) - set(allowed)
    if extra:
        raise ContractEmitError(f"unsupported keywords here: {', '.join(sorted(extra))}")


def _union(members: Iterable[str]) -> str:
    return " | ".join(dict.fromkeys(members))


def doc_first_line(text: str | None) -> str:
    """The first line of a docstring, for a section heading."""
    return text.strip().splitlines()[0] if text and text.strip() else ""


def doc_comment(text: str | None, indent: str = "") -> list[str]:
    """A JSDoc block for ``text`` (nothing when there is no text)."""
    if not text or not text.strip():
        return []
    # Docstrings mark code the reStructuredText way (``x``); JSDoc reads Markdown.
    text = text.strip().replace("``", "`").replace("*/", "*\\/")
    lines = [line.rstrip() for line in text.splitlines()]
    if len(lines) == 1:
        return [f"{indent}/** {lines[0]} */"]
    return [f"{indent}/**", *(f"{indent} *{' ' + line if line else ''}" for line in lines), f"{indent} */"]


def interface(
    name: str,
    schema: Mapping[str, Any],
    known: Iterable[str],
    *,
    doc: str | None = None,
    params: tuple[str, ...] = (),
) -> list[str]:
    """``export interface`` for one object schema, its properties in schema order."""
    if schema.get("type") != "object" or "properties" not in schema:
        raise ContractEmitError(f"{name} is not an object with properties")
    unknown_keys = set(schema) - _IGNORED - {"type", "properties", "required", "additionalProperties"}
    if unknown_keys:
        raise ContractEmitError(f"{name}: unsupported JSON Schema keywords: {', '.join(sorted(unknown_keys))}")
    required = set(schema.get("required", ()))
    known_names = frozenset(known)
    head = f"export interface {name}<{', '.join(params)}> {{" if params else f"export interface {name} {{"
    lines = [*doc_comment(doc), head]
    for prop, prop_schema in schema["properties"].items():
        key = prop if _IDENTIFIER.fullmatch(prop) else literal(prop)
        optional = "" if prop in required else "?"
        lines += doc_comment(prop_schema.get("description"), "  ")
        lines.append(f"  {key}{optional}: {_type(prop_schema, known_names, frozenset(params))};")
    extra = schema.get("additionalProperties")
    if extra is True:
        lines.append("  [key: string]: unknown;")
    elif extra not in (False, None):
        raise ContractEmitError(f"{name}: additionalProperties must be true or false")
    lines.append("}")
    return lines


def string_union(name: str, values: Iterable[str], *, doc: str | None = None) -> list[str]:
    """``export type`` for a string enum, one member per line."""
    members = [literal(value) for value in values]
    if not members:
        raise ContractEmitError(f"{name} has no members")
    return [*doc_comment(doc), f"export type {name} =", *(f"  | {member}" for member in members[:-1]),
            f"  | {members[-1]};"]


def constant(name: str, value: Any, *, doc: str | None = None, satisfies: str | None = None) -> list[str]:
    """``export const`` for a JSON-like value; containers are ``as const``."""
    body = _value(value, "")
    if isinstance(value, (list, tuple, dict)):
        suffix = f" as const satisfies {satisfies}" if satisfies else " as const"
    elif satisfies:
        raise ContractEmitError(f"{name}: only a container constant can name a type to satisfy")
    else:
        suffix = ""
    return [*doc_comment(doc), f"export const {name} = {body}{suffix};"]


def _value(value: Any, indent: str) -> str:
    inner = indent + "  "
    if isinstance(value, dict):
        if not value:
            return "{}"
        rows = [f"{inner}{literal(key)}: {_value(item, inner)}," for key, item in value.items()]
        return "{\n" + "\n".join(rows) + f"\n{indent}}}"
    if isinstance(value, (list, tuple)):
        if not value:
            return "[]"
        rows = [f"{inner}{_inline(item)}," for item in value]
        return "[\n" + "\n".join(rows) + f"\n{indent}]"
    if value is None or isinstance(value, (str, int, float, bool)):
        return literal(value)
    raise ContractEmitError(f"cannot write {type(value).__name__} as a TypeScript constant")


def _inline(value: Any) -> str:
    """A list element on one line: a scalar, or an object written compactly."""
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{literal(key)}: {_inline(item)}" for key, item in value.items()) + " }"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_inline(item) for item in value) + "]"
    return _value(value, "")
