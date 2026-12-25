"""A workflow as it leaves the engine in a file.

Desktop builds from before frames became nodes (commit d5a2a8de is the one
people have installed) keep frames in a list beside the nodes. Their undo
history reads that list without a default and their import adds none, so in
a file without it they cannot add a node or undo. Every file with a workflow
inside therefore carries the list, empty, and the editor of this build takes
an empty list away again when it reads one.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from bionodulo.core.credentials import (
    REDACTED,
    parse_json_container,
    redact_tree,
    redact_value_text,
    same_value,
)
from bionodulo.workflow.graph import NODE_VALUE_KEYS, registry_class

#: Inputs of builtin nodes whose name reads like a secret and whose value is none: a column, a field, an object in a
#: bucket, a database. By node type and not by the name alone, because a node a person added may take a real key
#: under the same name.
ORDINARY_VALUES_UNDER_SECRET_NAMES: dict[str, frozenset[str]] = {
    "anndata_manipulate": frozenset({"key", "new_key"}),
    "best_so_far": frozenset({"key"}),
    "biscot": frozenset({"key"}),
    "csvtk_gather": frozenset({"key"}),
    "csvtk_spread": frozenset({"key"}),
    "dictionary": frozenset({"key"}),
    "extract_metaphlan_database": frozenset({"database_key"}),
    "json_operations": frozenset({"key"}),
    "s3_download": frozenset({"key"}),
    "s3_upload": frozenset({"key"}),
    "vcflib_vcfannotate": frozenset({"key"}),
    "yaml_operations": frozenset({"key"}),
}

_NODE_SCHEMA_KEYS = frozenset({"node_info"})


def workflow_for_file(workflow: dict[str, Any]) -> dict[str, Any]:
    """A new dict of ``workflow`` with an empty list of groups, or the list it holds kept as it is."""
    listed = workflow.get("groups")
    return {**workflow, "groups": listed if isinstance(listed, list) else []}


def workflow_for_result(workflow: dict[str, Any], registry: Any = None) -> dict[str, Any]:
    """:func:`workflow_for_file` as a run writes it into its results: without the credentials a person typed.

    A run refuses ``***`` where a credential belongs, so only a credential may
    read so, or the workflow inside a picture could not be run again. An empty
    value stays empty, and a value under a secret-like name of a node stays
    when it is known to be none: the table above says so, or it is the default
    the node's class declares, which everybody can read in the catalogue.
    ``registry`` answers for the defaults; without it, or for a type it does
    not know, the value stays hidden.
    """
    whole = workflow_for_file(workflow)
    masked = redact_tree(whole, keep_empty=True, schema_keys=_NODE_SCHEMA_KEYS)
    restored: dict[str, Any] = _put_back(whole, masked, _default_lookup(registry))
    return restored


#: The default a node type declares for an input, or ``None``.
_DefaultOf = Callable[[str, str], Any]


def _default_lookup(registry: Any) -> _DefaultOf:
    declared: dict[str, dict[str, Any]] = {}

    def default_of(node_type: str, name: str) -> Any:
        if node_type not in declared:
            declared[node_type] = _declared_defaults(registry_class(registry, node_type))
        return declared[node_type].get(name)

    return default_of


def _declared_defaults(node_class: Any) -> dict[str, Any]:
    try:
        sections = [section for section in node_class.INPUT_TYPES().values() if isinstance(section, dict)]
    except Exception:
        # No class, or one that cannot say what it takes: nothing is known to be a default.
        return {}
    return {
        name: spec[1]["default"]
        for section in sections
        for name, spec in section.items()
        if isinstance(spec, (list, tuple)) and len(spec) > 1 and isinstance(spec[1], dict) and "default" in spec[1]
    }


def _is_empty(value: Any) -> bool:
    return value is None or value in ("", [], {})


def _put_back(given: Any, masked: Any, default_of: _DefaultOf) -> Any:
    """``masked`` with what ``redact_tree`` hid of ``given`` although it is no credential."""
    if isinstance(masked, dict) and isinstance(given, dict):
        node_type = given.get("type")
        return {
            key: {
                name: _put_back_input(node_type, name, given[key][name], entry, default_of)
                for name, entry in item.items()
            }
            if key in NODE_VALUE_KEYS and isinstance(node_type, str) and isinstance(item, dict)
            and isinstance(given[key], dict)
            else item if key in _NODE_SCHEMA_KEYS else _put_back(given[key], item, default_of)
            for key, item in masked.items()
        }
    if isinstance(masked, list) and isinstance(given, (list, tuple)):
        return [_put_back(one, other, default_of) for one, other in zip(given, masked)]
    if masked == REDACTED:
        return given if _is_empty(given) else masked
    if isinstance(given, str) and given != masked:
        # Headers written as JSON text, with some of their members hidden.
        members, hidden = parse_json_container(given), parse_json_container(masked)
        if members is not None and hidden is not None:
            restored = _put_back(members, hidden, default_of)
            return given if restored == members else json.dumps(restored, ensure_ascii=False)
    return masked


def _put_back_input(node_type: str, name: str, given: Any, masked: Any, default_of: _DefaultOf) -> Any:
    """:func:`_put_back` for the input ``name`` of a node, which may hold ``{"value": ...}`` or a type description."""
    if masked != REDACTED or given == REDACTED:
        return _put_back(given, masked, default_of)
    if name in ORDINARY_VALUES_UNDER_SECRET_NAMES.get(node_type, ()):
        return given
    entry = given if isinstance(given, dict) and given.keys() <= {"type", "value"} else None
    if entry is not None and "type" in entry and not _is_a_type_name(entry["type"]):
        # An entry without a value describes the input's type; a credential
        # written under that name is no description and stays hidden.
        return masked
    value = entry.get("value") if entry is not None else given
    if _is_empty(value) or same_value(value, default_of(node_type, name)):
        return given
    return masked


#: One name of a type, or "*" for anything. The engine reads a name in any case (``port_types``); a digit counts only
#: in one written in capitals (``H5AD``), because ``hunter2`` and ``Kq7fake`` read like a password.
_TYPE_NAME_RE = re.compile(r"\*|[A-Z][A-Z0-9_]*|[A-Z]?[a-z]+(?:_[a-z]+)*")
#: Longer than the longest declared type by far; a credential of this length is no name.
_TYPE_NAME_MAX_LENGTH = 32


def _is_a_type_name(value: Any) -> bool:
    """Whether what stands under ``type`` reads like a type and not like a credential written there.

    That is one name or several joined into a union, with "|" or "," between
    them and blanks around them, as ``port_types`` reads it. The shape alone is
    not enough: an AWS access key id is upper case from end to end, so the value
    rule has to leave the text as it is as well.
    """
    if not isinstance(value, str) or len(value) > _TYPE_NAME_MAX_LENGTH:
        return False
    names = [name.strip() for name in value.replace(",", "|").split("|") if name.strip()]
    return bool(names) and all(map(_TYPE_NAME_RE.fullmatch, names)) and redact_value_text(value) == value
