"""What an MCP host reads of a saved workflow, and what is saved of a workflow it writes back.

The rules are the application's (``_vendored/credentials.py``): a value under a
secret's name and a credential inside any other value read ``***``, and a mask
stands for a stored value only where it is certain which one. The website's MCP
server does the same (``apps/web/lib/mcp/masked-definition.ts`` there).
"""

from __future__ import annotations

import json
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


def mask_definition(definition: Any) -> Any:
    """A workflow definition as a host reads it."""
    return read_view(definition, "")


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
    going = _credentials_that_go(known, restored) if unset else []
    kept: list[str] = []
    for item in unset:
        (refused if _was_moved(item, going) else kept).append(_place(item.name, item.owner))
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


def _credentials_that_go(stored: list[dict[str, Any]], saved: list[Any]) -> list[tuple[str, str, set[str]]]:
    """The node, the name and the masked texts of each stored value with a credential that is not saved in its place.

    A node kept under another type was made anew on purpose, and does not count.
    """
    by_id: dict[str, list[dict[str, Any]]] = {}
    for node in saved:
        if isinstance(node, dict):
            by_id.setdefault(str(node.get("id")), []).append(node)
    going = []
    for old in stored:
        node_id = str(old.get("id"))
        same = by_id.get(node_id, [])
        if any(node.get("type") != old.get("type") for node in same):
            continue
        view = read_view(old, "")
        for value, shown, now in (
            (_without(old, "params"), _without(view, "params"), [_without(node, "params") for node in same]),
            (old.get("params"), view.get("params"), [node.get("params") for node in same]),
        ):
            if not isinstance(value, dict) or not isinstance(shown, dict):
                continue
            for name, item in value.items():
                hidden = set(_hidden_texts(item, shown.get(name)))
                saved_here = [members[name] for members in now if isinstance(members, dict) and name in members]
                if hidden and not hidden <= set(_texts_in(saved_here)):
                    going.append((node_id, name, _masked_texts(shown.get(name))))
    return going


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


def _was_moved(item: _Unset, going: list[tuple[str, str, set[str]]]) -> bool:
    """Whether the mask of a value was read from a credential that goes.

    A bare ``***`` reads alike in every secret field: it counts only under the
    same name or in the same node.
    """
    texts = _masked_texts(item.value)
    return any(
        bool((texts & gone) - {REDACTED}) or (REDACTED in texts & gone and (name == item.name or node_id == item.node_id))
        for node_id, name, gone in going
    )


def _masked_texts(value: Any) -> set[str]:
    """The lines with a mask in a value, those in the members of a JSON text included."""
    if isinstance(value, str):
        members = parse_json_container(value)
        return set(masked_lines(value)) | (_masked_texts(members) if members is not None else set())
    items = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return set().union(*map(_masked_texts, items))
