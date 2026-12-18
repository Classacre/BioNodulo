"""The fields a workflow of the editor can carry, read from the editor's declarations.

The editor declares its workflow model in web/src/types.ts on top of the
contract's document (the models in bionodulo/contract, exported to
contract/index.ts): it takes a document's fields, drops some with ``Omit``,
keeps some with ``Pick`` and adds its own in an object literal.
``editor_workflow_fields`` follows exactly those steps and takes a document's
fields from the Python contract models, so a field the editor adds, a field it
drops and a field the contract gains all show up here.

It is not a TypeScript parser: it reads the forms written there (an
``interface`` without ``extends``; a ``type`` built from object literals,
contract documents, other types of the file, ``&``, ``Omit``, ``Pick``,
``Required``, ``Partial``, ``Readonly`` and the file's own mapped types over
every key). Anything else raises ``EditorModelError`` naming the file and the
declaration, so a test built on it fails instead of passing on an empty set.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

from pydantic import BaseModel

from bionodulo.contract._export import collect

TYPES = Path(__file__).resolve().parents[2] / "web" / "src" / "types.ts"
_LABEL = "web/src/types.ts"
_CONTRACT_IMPORT = re.compile(r"import\s+type\s*\{([^}]*)\}\s*from\s*['\"]@bionodulo/contract['\"]")
_TOKEN = re.compile(r"\s+|//[^\n]*|/\*.*?\*/|'[^']*'|\"[^\"]*\"|=>|[A-Za-z_$][\w$]*|\d+|.", re.S)
# `type Held<T> = { [K in keyof T ...]: ... }`: a mapped type that keeps every declared key of T.
_EVERY_KEY_TYPE = re.compile(r"^(?:export\s+)?type\s+(\w+)<(\w+)>\s*=\s*\{\s*\[\w+\s+in\s+keyof\s+\2\b", re.M)
_KEEPS_EVERY_KEY = frozenset({"Required", "Partial", "Readonly"})
_OPENING = {"{", "(", "[", "<"}
_CLOSING = {"}", ")", "]", ">"}


class EditorModelError(LookupError):
    """The editor's source does not declare the model in a form this helper reads."""


def editor_workflow_fields(name: str = "Workflow", *, source: str | None = None) -> set[str]:
    """Every field the editor's type ``name`` (Workflow, WorkflowNode, WorkflowEdge, ...) declares.

    ``source`` replaces the text of web/src/types.ts, for tests of this helper.
    """
    text = TYPES.read_text(encoding="utf-8") if source is None else source
    return _Reader(text.replace("\r\n", "\n")).fields(name)


@cache
def _contract_models() -> dict[str, type[BaseModel]]:
    return {model.__name__: model for model in collect().models}


def _tokens(text: str) -> list[str]:
    return [token for token in _TOKEN.findall(text) if not token.isspace() and not token.startswith(("//", "/*"))]


def _is_name(token: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z_$][\w$]*", token))


def _is_string(token: str) -> bool:
    return len(token) >= 2 and token[0] == token[-1] and token[0] in "'\""


class _Reader:
    def __init__(self, text: str) -> None:
        self.text = text
        self.contract: dict[str, str] = {}
        for block in _CONTRACT_IMPORT.findall(text):
            for item in filter(None, (part.strip() for part in block.split(","))):
                original, _, local = item.partition(" as ")
                self.contract[(local or original).strip()] = original.strip()
        self.every_key_types = {match.group(1) for match in _EVERY_KEY_TYPE.finditer(text)}
        self.reading: list[str] = []

    def fail(self, what: str) -> EditorModelError:
        return EditorModelError(f"{_LABEL}: {what}")

    def fields(self, name: str) -> set[str]:
        if name in self.reading:
            raise self.fail(f"`{name}` is declared in terms of itself")
        self.reading.append(name)
        try:
            fields = self._declared_fields(name)
        finally:
            self.reading.pop()
        if not fields:
            raise self.fail(f"`{name}` declares no field")
        return fields

    def _declared_fields(self, name: str) -> set[str]:
        interface = re.search(rf"^(?:export\s+)?interface\s+{name}\b([^{{]*)\{{", self.text, re.M)
        if interface:
            if interface.group(1).strip():
                raise self.fail(f"`interface {name}{interface.group(1).rstrip()}` is a form this helper does not follow")
            tokens = _tokens(self.text[interface.end() - 1:])
            return self._object_keys(_Cursor(tokens, name, self))
        alias = re.search(rf"^(?:export\s+)?type\s+{name}\s*=", self.text, re.M)
        if not alias:
            raise self.fail(f"no `export type {name} = ...` or `export interface {name} {{...}}` declaration")
        cursor = _Cursor(_tokens(self.text[alias.end():]), name, self)
        fields = self._type(cursor)
        if cursor.peek() not in (";", "export", None):
            raise self.fail(f"`{name}` uses `{cursor.peek()}`, which this helper does not follow")
        return fields

    def _type(self, cursor: _Cursor) -> set[str]:
        """An intersection: the fields of every part."""
        fields = self._part(cursor)
        while cursor.peek() == "&":
            cursor.take()
            fields |= self._part(cursor)
        return fields

    def _part(self, cursor: _Cursor) -> set[str]:
        token = cursor.peek()
        if token == "{":
            return self._object_keys(cursor)
        if token == "(":
            cursor.take()
            fields = self._type(cursor)
            cursor.expect(")")
            return fields
        if token is None or not _is_name(token):
            raise self.fail(f"`{cursor.name}` uses `{token}`, which this helper does not follow")
        cursor.take()
        if cursor.peek() != "<":
            return self._named_fields(token, cursor.name)
        cursor.take()
        of = self._type(cursor)
        keys: set[str] | None = None
        if cursor.peek() == ",":
            cursor.take()
            keys = self._keys(cursor)
        cursor.expect(">")
        if token == "Omit" and keys is not None:
            return of - keys
        if token == "Pick" and keys is not None:
            if not keys <= of:
                raise self.fail(f"`{cursor.name}` picks {sorted(keys - of)}, which its base does not declare")
            return keys
        if keys is None and (token in _KEEPS_EVERY_KEY or token in self.every_key_types):
            return of
        raise self.fail(f"`{cursor.name}` uses `{token}<...>`, which this helper does not follow")

    def _named_fields(self, name: str, inside: str) -> set[str]:
        if name in self.contract:
            model = _contract_models().get(self.contract[name])
            if model is None:
                raise self.fail(f"`{name}` comes from @bionodulo/contract as `{self.contract[name]}`, "
                                "which bionodulo/contract does not declare as a model")
            return {info.alias or field for field, info in model.model_fields.items()}
        if re.search(rf"^(?:export\s+)?(?:type\s+{name}\s*=|interface\s+{name}\b)", self.text, re.M):
            return self.fields(name)
        raise self.fail(f"`{inside}` is built from `{name}`, whose fields this helper cannot tell")

    def _keys(self, cursor: _Cursor) -> set[str]:
        """A union of string literals: the keys of an Omit or a Pick."""
        keys = set()
        while True:
            token = cursor.take()
            if token is None or not _is_string(token):
                raise self.fail(f"`{cursor.name}` names the keys of an Omit or Pick with `{token}`, not a string")
            keys.add(token[1:-1])
            if cursor.peek() != "|":
                return keys
            cursor.take()

    def _object_keys(self, cursor: _Cursor) -> set[str]:
        """The member names of an object literal; an index signature names none."""
        cursor.expect("{")
        keys: set[str] = set()
        depth, member_start = 1, True
        while depth:
            token = cursor.take()
            if token is None:
                raise self.fail(f"`{cursor.name}` has an object literal that does not close")
            if token in _OPENING:
                depth += 1
            elif token in _CLOSING:
                depth -= 1
            elif depth == 1 and token in (";", ","):
                member_start = True
                continue
            elif depth == 1 and member_start and token == "readonly":
                continue
            elif depth == 1 and member_start and (_is_name(token) or _is_string(token)):
                following = cursor.peek(), cursor.peek(1)
                if following[0] in (":", "(") or following == ("?", ":"):
                    keys.add(token[1:-1] if _is_string(token) else token)
            member_start = False
        return keys


class _Cursor:
    def __init__(self, tokens: list[str], name: str, reader: _Reader) -> None:
        self.tokens = tokens
        self.index = 0
        self.name = name
        self.reader = reader

    def peek(self, ahead: int = 0) -> str | None:
        index = self.index + ahead
        return self.tokens[index] if index < len(self.tokens) else None

    def take(self) -> str | None:
        token = self.peek()
        self.index += 1
        return token

    def expect(self, token: str) -> None:
        if self.take() != token:
            raise self.reader.fail(f"`{self.name}` does not have the `{token}` this helper expects")
