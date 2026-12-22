"""What an MCP host reads of a saved workflow, and what is saved of a workflow it writes back.

The rules are the application's (``_vendored/credentials.py``): a value under a
secret's name and a credential inside any other value read ``***``, and a mask
stands for a stored value only where it is certain which one. The website's MCP
server does the same (``apps/web/lib/mcp/masked-definition.ts`` there).
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterable
from typing import Any

from ._vendored.credentials import REDACTED, UnknownMaskError, parse_json_container, read_view, restore_masked
from ._vendored.secret_keys import OMITTED_URL_MARKS

# A mask, and what the editor's MCP context writes instead of a part of a URL: a host may copy a value from there.
_MARKS = (REDACTED, *OMITTED_URL_MARKS)
_MISSING = object()


def mask_definition(definition: Any) -> Any:
    """A workflow definition as a host reads it."""
    return read_view(definition, "")


def may_hold_a_mask(value: Any) -> bool:
    """Whether a value a host writes holds a mask copied from a masked read, or a mark of the editor's MCP context."""
    return any(True for _ in _marked_lines(value, _MARKS))


def drop_masks(definition: dict[str, Any]) -> dict[str, Any]:
    """The definition of a new workflow, without the secrets that read ``***`` where the host copied it from."""
    return restore_masked(definition, {})


def restore_definition(written: dict[str, Any], stored: Any) -> tuple[dict[str, Any], list[str]]:
    """The definition to save for one a host wrote after a masked read, and the places in it that must not be saved.

    A place (``'url' of node 'fetch'``) is refused when the write would replace
    its stored credential by a mask, by a mark of the editor's MCP context or
    by nothing, or when its mask could stand for another entry's credential. A
    node the host added, or made anew under another type, has no stored value:
    a mask under a secret's name is left out of it.
    """
    stored = stored if isinstance(stored, dict) else {}
    if _same(written, mask_definition(stored)):
        return stored, []
    refused: list[str] = []

    def refuse_in(owner: str) -> Callable[[str], None]:
        return lambda name: refused.append(f"'{name}' of {owner}")

    definition = _restore_members(
        _without(written, "nodes"), _without(stored, "nodes"), read_view(_without(stored, "nodes"), ""),
        anew=False, refuse=refuse_in("the workflow"),
    )
    if "nodes" not in written:
        return definition, refused
    nodes, stored_nodes = written["nodes"], stored.get("nodes")
    if not isinstance(nodes, list):
        return {**definition, "nodes": nodes}, refused
    known = [node for node in stored_nodes if isinstance(node, dict)] if isinstance(stored_nodes, list) else []
    ids = Counter(str(node.get("id")) for node in known)
    by_id = {str(node.get("id")): node for node in known}
    restored: list[Any] = []
    for node in nodes:
        if not isinstance(node, dict) or not may_hold_a_mask(node):
            restored.append(node)
            continue
        node_id = str(node.get("id"))
        refuse = refuse_in(f"node '{node_id}'")
        if ids[node_id] > 1:
            refuse("params")
            continue
        old = by_id.get(node_id, {})
        # The node's type decides which parameter names a stored secret.
        view = read_view(old, "")
        anew = "type" in old and "type" in node and old["type"] != node["type"]
        result = _restore_members(
            _without(node, "params"), _without(old, "params"), _without(view, "params"), anew=anew, refuse=refuse)
        if isinstance(node.get("params"), dict):
            params, params_view = old.get("params"), view.get("params")
            result["params"] = _restore_members(
                node["params"], params if isinstance(params, dict) else {},
                params_view if isinstance(params_view, dict) else {}, anew=anew, refuse=refuse)
        elif "params" in node:
            result["params"] = node["params"]
        restored.append(result)
    return {**definition, "nodes": restored}, refused


def _same(one: Any, other: Any) -> bool:
    """Whether two JSON values are the same. Python's ``==`` also takes ``true`` for 1 and ``false`` for 0."""
    return json.dumps(one, sort_keys=True) == json.dumps(other, sort_keys=True)


def _without(mapping: dict[str, Any], name: str) -> dict[str, Any]:
    return {key: value for key, value in mapping.items() if key != name}


def _restore_members(
    written: dict[str, Any], stored: dict[str, Any], view: dict[str, Any], *, anew: bool, refuse: Callable[[str], None],
) -> dict[str, Any]:
    renamed_pair = _pair_names(written) != _pair_names(stored)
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
        if hidden and not anew and _same(value, view.get(name)):
            result[name] = old
            continue
        try:
            restored = restore_masked({name: value}, {} if anew else stored).get(name, _MISSING)
        except UnknownMaskError:
            refuse(name)
            continue
        if (
            _new_lines(restored, old, OMITTED_URL_MARKS)
            or (hidden and _new_lines(restored, old, (REDACTED,)))
            or (old is not _MISSING and not anew and _lacks_a_member(restored, value))
        ):
            refuse(name)
        elif restored is not _MISSING:
            result[name] = restored
    return result


def _pair_names(mapping: dict[str, Any]) -> dict[str, str]:
    """What names the value of a name/value pair, in lower case."""
    return {
        key.lower(): value.lower() for key, value in mapping.items()
        if key.lower() in ("name", "key") and isinstance(value, str)
    }


def _new_lines(restored: Any, stored: Any, marks: tuple[str, ...]) -> bool:
    """Whether a restored value holds a line with one of ``marks`` that the stored value does not have (as often)."""
    return bool(Counter(_marked_lines(restored, marks)) - Counter(_marked_lines(stored, marks)))


def _marked_lines(value: Any, marks: tuple[str, ...]) -> Iterable[str]:
    if isinstance(value, str):
        if any(mark in value for mark in marks):
            yield from (line for line in value.splitlines() if any(mark in line for mark in marks))
        return
    for item in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        yield from _marked_lines(item, marks)


def _lacks_a_member(restored: Any, written: Any) -> bool:
    """Whether a mask the host wrote was left out, because no stored value belongs to it (a member renamed)."""
    if isinstance(written, str):
        if not isinstance(restored, str) or restored == written:
            return False
        before, after = parse_json_container(written), parse_json_container(restored)
        return before is not None and after is not None and _lacks_a_member(after, before)
    if isinstance(written, list):
        return not isinstance(restored, list) or len(restored) != len(written) or any(
            _lacks_a_member(kept, item) for kept, item in zip(restored, written))
    if isinstance(written, dict):
        return not isinstance(restored, dict) or any(
            name not in restored or _lacks_a_member(restored[name], item) for name, item in written.items())
    return False
