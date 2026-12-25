"""What an MCP host reads of a saved workflow and of a run, and what is saved of a workflow it writes back.

The rules are the application's (``_vendored/credentials.py``): a value under a
secret's name and a credential inside any other value read ``***``, and a mask
stands for a stored value only where it is certain which one. The website's MCP
server does the same (``apps/web/lib/mcp/masked-definition.ts`` and
``run-view.ts`` there).
"""

from __future__ import annotations

import copy
import json
import re
from collections import Counter
from collections.abc import Callable, Iterator
from typing import Any, NamedTuple

from ._vendored.credentials import (
    REDACTED,
    UnknownMaskError,
    has_unknown_mask,
    masked_lines,
    parse_json_container,
    read_view,
    redact_log_lines,
    restore_masked,
    same_value,
)
from ._vendored.secret_keys import OMITTED_URL_MARKS

# A mask, and what the editor's MCP context writes instead of a part of a URL: a host may copy a value from there.
_MARKS = (REDACTED, *OMITTED_URL_MARKS)
_MISSING = object()


class _Unset(NamedTuple):
    """A written value with a mask that nothing is stored for: whose it is, its name and the value."""

    owner: str
    node_id: str | None
    name: str
    value: Any


class _Gone(NamedTuple):
    """What the stored credentials that a save takes away read as."""

    lines: set[str]
    """The lines with a mask, except the bare ``***``, which reads alike in every secret field."""
    bare_names: set[str]
    """The names of the values that hold a bare ``***``."""
    bare_nodes: set[str]
    """The ids of the nodes those values are in."""


def mask_definition(definition: Any) -> Any:
    """A workflow definition as a host reads it."""
    return read_view(definition, "")


# What the website puts in front of an entry of a cloud run's log text: "[2026-07-18T00:00:01.000Z] INFO: ".
_LOG_LINE_START_RE = re.compile(r"\[[^\]\n]*\] [A-Za-z]+: ")


# A page of a local run's log counts lines, and one line may be as long as the application reads of a file (2 MiB): masking
# it would take many seconds, and no host has a use for it. More of a line than this is not shown. A cloud run needs no
# limit here: the website keeps 1 MiB of its log text, and a page of events is about as long.
LOG_LINE_MAX_CHARS = 64 * 1024
# So much more of a long line is masked and then left out: where the text ends in the middle of a credential, what gives it
# away may be missing (the "@" of https://user:password@host).
_READ_BEHIND_THE_LIMIT = 4 * 1024


def mask_run(answer: Any) -> Any:
    """A run, a page of its log or a page of its events as a host reads it.

    A value under a secret's name (a run parameter) and a credential inside a
    text read ``***``. The lines of a log are masked together, stream by
    stream: a password on the line below its name says nothing about itself.
    A line longer than ``LOG_LINE_MAX_CHARS`` ends there and says how much is
    missing.
    """
    answer = copy.deepcopy(answer)
    if isinstance(answer, dict):
        if isinstance(answer.get("logs"), str):
            answer["logs"] = _masked_log_text(answer["logs"])
        _mask_streams(_log_entries(answer))
    return read_view(answer, "")


def _log_entries(answer: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """The entries of a log page, or of the ``log`` events of an event page: one line each, with its step and stream."""
    logs, events = answer.get("logs"), answer.get("events")
    found = list(logs) if isinstance(logs, list) else []
    for event in events if isinstance(events, list) else ():
        payload = event.get("payload") if isinstance(event, dict) and event.get("type") == "log" else None
        lines = payload.get("lines") if isinstance(payload, dict) else None
        found += lines if isinstance(lines, list) else ()
    return (entry for entry in found if isinstance(entry, dict) and isinstance(entry.get("message"), str))


def _mask_streams(entries: Iterator[dict[str, Any]]) -> None:
    streams: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for entry in entries:
        # A cloud run's events name no stream; the level tells its two streams apart.
        source = (str(entry.get("node_id")), str(entry.get("stream") or entry.get("level")))
        streams.setdefault(source, []).append(entry)
    most = LOG_LINE_MAX_CHARS + _READ_BEHIND_THE_LIMIT
    for stream in streams.values():
        for entry, line in zip(stream, redact_log_lines([entry["message"][:most] for entry in stream])):
            if len(entry["message"]) > most:
                missing = len(entry["message"]) - LOG_LINE_MAX_CHARS
                line = f"{line[:-_READ_BEHIND_THE_LIMIT] or REDACTED} [... {missing} more characters]"
            entry["message"] = line


def _masked_log_text(text: str) -> str:
    """The log text of a cloud run, whose lines name no step: all of it is one stream."""
    starts, lines = [], []
    for line in text.split("\n"):
        found = _LOG_LINE_START_RE.match(line)
        starts.append(found.group() if found else "")
        lines.append(line[len(starts[-1]) :])
    return "\n".join(map("".join, zip(starts, redact_log_lines(lines))))


def may_hold_a_mask(value: Any) -> bool:
    """Whether a value a host writes holds a mask copied from a masked read, or a mark of the editor's MCP context."""
    return bool(masked_lines(value, _MARKS))


def with_words_for_masks(value: Any) -> Any:
    """A workflow to check, not to save or run, with the word ``masked`` for each mask.

    A host checks the copy it reads, and a value that is only ``***`` fails
    the check: the person's workflow holds a credential there.
    """
    if isinstance(value, str):
        return value.replace(REDACTED, "masked")
    if isinstance(value, dict):
        return {name: with_words_for_masks(item) for name, item in value.items()}
    return [with_words_for_masks(item) for item in value] if isinstance(value, list) else value


def restore_definition(written: dict[str, Any], stored: Any) -> tuple[dict[str, Any], list[str], list[str]]:
    """The definition to save for one a host wrote after a masked read, and two lists of places in it.

    A place reads ``'url' of node 'fetch'``. The first list holds those that
    must not be saved, because a stored credential would be lost: the value
    there would be replaced by a mask, by a mark of the editor's MCP context
    or by nothing, its mask could stand for another entry's credential, or the
    node or parameter its mask was read from is gone. The second holds the
    places that are saved with a mask nothing is stored for: a copied node, a
    node made anew under another type, asterisks typed as text. Over an empty
    ``stored`` (a new workflow) nothing can be lost.
    """
    stored = stored if isinstance(stored, dict) else {}
    if stored and same_value(written, mask_definition(stored)):
        return stored, [], []
    refused: list[str] = []
    unset: list[_Unset] = []

    def notes_of(owner: str, node_id: str | None = None) -> tuple[Callable[[str], None], Callable[[str, Any], None]]:
        return (lambda name: refused.append(_place(name, owner)),
                lambda name, value: unset.append(_Unset(owner, node_id, name, value)))

    refuse, note = notes_of("the workflow")
    fields = _without(stored, "nodes")
    definition = _restore_members(
        _without(written, "nodes"), fields, read_view(fields, ""), anew=False, is_new=not stored, refuse=refuse, note=note)
    if "nodes" not in written:
        return definition, refused, [_place(item.name, item.owner) for item in unset]
    nodes, stored_nodes = written["nodes"], stored.get("nodes")
    if not isinstance(nodes, list):
        return {**definition, "nodes": nodes}, refused, [_place(item.name, item.owner) for item in unset]
    known = [node for node in stored_nodes if isinstance(node, dict)] if isinstance(stored_nodes, list) else []
    ids = Counter(str(node.get("id")) for node in known)
    by_id = {str(node.get("id")): node for node in known}
    restored: list[Any] = []
    for node in nodes:
        if not isinstance(node, dict) or not may_hold_a_mask(node):
            restored.append(node)
            continue
        node_id = str(node.get("id"))
        refuse, note = notes_of(f"node '{node_id}'", node_id)
        if ids[node_id] > 1:
            refuse("params")
            continue
        old = by_id.get(node_id, {})
        # The node's type decides which parameter names a stored secret.
        view = read_view(old, "")
        anew = "type" in old and "type" in node and old["type"] != node["type"]
        result = _restore_members(
            _without(node, "params"), _without(old, "params"), _without(view, "params"),
            anew=anew, is_new=not stored, refuse=refuse, note=note)
        if isinstance(node.get("params"), dict):
            params, params_view = old.get("params"), view.get("params")
            result["params"] = _restore_members(
                node["params"], params if isinstance(params, dict) else {},
                params_view if isinstance(params_view, dict) else {},
                anew=anew, is_new=not stored, refuse=refuse, note=note)
        elif "params" in node:
            result["params"] = node["params"]
        restored.append(result)
    gone = _credentials_that_go(known, restored) if unset else _Gone(set(), set(), set())
    kept: list[str] = []
    for item in unset:
        (refused if _was_moved(item, gone) else kept).append(_place(item.name, item.owner))
    return {**definition, "nodes": restored}, refused, kept


def _place(name: str, owner: str) -> str:
    return f"'{name}' of {owner}"


def _without(mapping: dict[str, Any], name: str) -> dict[str, Any]:
    return {key: value for key, value in mapping.items() if key != name}


def _restore_members(
    written: dict[str, Any], stored: dict[str, Any], view: dict[str, Any], *, anew: bool, is_new: bool,
    refuse: Callable[[str], None], note: Callable[[str, Any], None],
) -> dict[str, Any]:
    renamed_pair = _pair_names(written) != _pair_names(stored)
    pair = {key: item for key, item in written.items() if key.lower() in ("name", "key") and isinstance(item, str)}
    result: dict[str, Any] = {}
    for name, value in written.items():
        if not may_hold_a_mask(value):
            result[name] = value
            continue
        old = stored.get(name, _MISSING)
        hidden = old is not _MISSING and view.get(name) != old
        if hidden and renamed_pair and name.lower() == "value":
            refuse(name)
            continue
        if hidden and not anew and same_value(value, view.get(name)):
            result[name] = old
            continue
        try:
            # The value of a name/value pair is a secret by the name beside it.
            beside = pair if name.lower() == "value" else {}
            restored = restore_masked({**beside, name: value}, {} if anew else stored).get(name)
        except UnknownMaskError:
            refuse(name)
            continue
        before = None if old is _MISSING else old
        unknown = has_unknown_mask(value, restored, before)
        omitted = bool(masked_lines(restored, OMITTED_URL_MARKS) - masked_lines(before, OMITTED_URL_MARKS))
        if (
            (omitted and not is_new)
            or (hidden and masked_lines(restored) - masked_lines(before))
            or (hidden and unknown and not anew)
        ):
            refuse(name)
            continue
        if restored is not None:
            result[name] = restored
        if unknown or omitted:
            note(name, value)
    return result


def _pair_names(mapping: dict[str, Any]) -> dict[str, str]:
    """What names the value of a name/value pair, in lower case."""
    return {
        key.lower(): value.lower() for key, value in mapping.items()
        if key.lower() in ("name", "key") and isinstance(value, str)
    }


class _SavedValues:
    """The values saved under each name in one place; the texts of a name are read once, and only when asked for."""

    def __init__(self) -> None:
        self._values: dict[str, list[Any]] = {}
        self._texts: dict[str, set[str]] = {}

    def add(self, members: Any) -> None:
        for name, value in members.items() if isinstance(members, dict) else ():
            self._values.setdefault(name, []).append(value)

    def texts(self, name: str) -> set[str]:
        if name not in self._texts:
            self._texts[name] = {text for value in self._values.get(name, ()) for text in _texts_in(value)}
        return self._texts[name]


class _SavedNodes:
    """The nodes saved under one id, which should be one."""

    def __init__(self) -> None:
        self.types: set[str] = set()
        self.fields, self.params = _SavedValues(), _SavedValues()


def _credentials_that_go(stored: list[dict[str, Any]], saved: list[Any]) -> _Gone:
    """What each stored value with a credential that is not saved in its place reads as.

    A node kept under another type was made anew on purpose, and does not count.
    """
    by_id: dict[str, _SavedNodes] = {}
    for node in saved:
        if isinstance(node, dict):
            same = by_id.setdefault(str(node.get("id")), _SavedNodes())
            same.types.add(repr(node.get("type")))
            same.fields.add(_without(node, "params"))
            same.params.add(node.get("params"))
    gone = _Gone(set(), set(), set())
    for old in stored:
        node_id = str(old.get("id"))
        same = by_id.get(node_id) or _SavedNodes()
        if same.types - {repr(old.get("type"))}:
            continue
        view = read_view(old, "")
        for value, shown, now in (
            (_without(old, "params"), _without(view, "params"), same.fields),
            (old.get("params"), view.get("params"), same.params),
        ):
            if not isinstance(value, dict) or not isinstance(shown, dict):
                continue
            for name, item in value.items():
                hidden = set(_hidden_texts(item, shown.get(name)))
                if hidden and not hidden <= now.texts(name):
                    texts = _masked_texts(shown.get(name))
                    gone.lines.update(texts - {REDACTED})
                    if REDACTED in texts:
                        gone.bare_names.add(name)
                        gone.bare_nodes.add(node_id)
    return gone


def _hidden_texts(value: Any, view: Any) -> Iterator[str]:
    """The members of a stored value that its masked view does not show, as text."""
    if isinstance(value, dict) and isinstance(view, dict):
        for name, item in value.items():
            yield from _hidden_texts(item, view.get(name))
    elif isinstance(value, list) and isinstance(view, list) and len(value) == len(view):
        for item, shown in zip(value, view):
            yield from _hidden_texts(item, shown)
    elif not same_value(value, view):
        members = parse_json_container(value) if isinstance(value, str) else None
        shown = parse_json_container(view) if isinstance(view, str) else None
        if members is not None and shown is not None:
            yield from _hidden_texts(members, shown)
        else:
            yield _as_text(value)


def _texts_in(value: Any) -> Iterator[str]:
    """A value and each of its members, as text."""
    yield _as_text(value)
    members = parse_json_container(value) if isinstance(value, str) else value
    for item in members.values() if isinstance(members, dict) else members if isinstance(members, list) else ():
        yield from _texts_in(item)


def _as_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, sort_keys=True)


def _was_moved(item: _Unset, gone: _Gone) -> bool:
    """Whether the mask of a value was read from a credential that goes.

    A bare ``***`` counts only under the same name or in the same node.
    """
    texts = _masked_texts(item.value)
    if not gone.lines.isdisjoint(texts):
        return True
    return REDACTED in texts and (item.name in gone.bare_names or item.node_id in gone.bare_nodes)


def _masked_texts(value: Any) -> set[str]:
    """The lines with a mask in a value, those in the members of a JSON text included."""
    if isinstance(value, str):
        members = parse_json_container(value)
        return set(masked_lines(value)) | (_masked_texts(members) if members is not None else set())
    items = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return set().union(*map(_masked_texts, items))
