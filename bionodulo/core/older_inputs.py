"""One field for one thing: what an input was called before, for workflows saved with that name.

A step that offers two fields for one setting cannot tell which of them a
person means: a field left alone holds its default, and so does one that was
set back to it. So a class declares the input it has today in ``INPUT_TYPES``
and nothing else; a name the input had before stands in ``OLDER_INPUTS``
(:class:`~bionodulo.nodes.base.BaseNode`), and nothing offers it any more.

A workflow may still hold a value or a link under the older name. The editor
moves it to today's input when it opens the workflow
(``web/src/features/workflow/olderInputs.ts``, by the same rule), and the engine does so
when it hands a step its values (:func:`under_todays_names`). That comes after
the cache key: the key of a step says what the workflow holds, so a workflow
that is run as it was saved finds the results it stored before.

``tests/fixtures/older_inputs.json`` holds the engine and the editor to one rule.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field
from typing import Any, NamedTuple


@dataclass(frozen=True)
class OlderInput:
    """What a class says of one older name."""

    #: The input that takes its value today.
    now: str
    #: The declaration the older input had, type and options. A cache key holds
    #: its default and the files it names, so it must stay as it was.
    declared: tuple[Any, dict[str, Any]]
    #: Values that are written otherwise today.
    words: Mapping[Any, Any] = field(default_factory=dict)
    #: The step used a value under this name also over one that today's input was given.
    always: bool = False


class HeldValue(NamedTuple):
    """A value under an older name, and what the step's input holds beside it."""

    older: str
    now: str
    #: The value, in the words of today's input.
    value: Any
    #: What today's input was given; None when it was given nothing.
    beside: Any
    #: Whether the step uses the value: today's input is empty or stands at its default.
    used: bool


def older_inputs(node_class: Any) -> Mapping[str, OlderInput]:
    """The older names of the inputs of *node_class*, in the order in which the step prefers them."""
    return getattr(node_class, "OLDER_INPUTS", None) or {}


def with_older_inputs(node_class: Any, declared: dict[str, Any]) -> dict[str, Any]:
    """*declared*, the ``INPUT_TYPES()`` of *node_class*, with its older inputs as optional ones.

    For whoever reads what a workflow holds. What a step offers or is handed is
    ``INPUT_TYPES()`` alone.
    """
    older = older_inputs(node_class)
    if not older:
        return declared
    return {
        **declared,
        "optional": {**(declared.get("optional") or {}), **{name: entry.declared for name, entry in older.items()}},
    }


def is_empty(value: Any) -> bool:
    """Whether *value* says nothing: no value, an empty text or an empty list. Zero and no are values."""
    return value is None or (isinstance(value, (str, list, tuple)) and not value)


def _same(value: Any, other: Any) -> bool:
    """Whether two values are the same setting; a choice may be stored as a number or as its text. None is no setting."""
    return other is not None and (bool(value == other) or str(value) == str(other))


def _declaration(declared: Mapping[str, Any], name: str) -> tuple[Any, dict[str, Any]]:
    for section in ("required", "optional", "hidden"):
        spec = (declared.get(section) or {}).get(name)
        if spec is not None:
            several = isinstance(spec, (list, tuple))
            options = spec[1] if several and len(spec) > 1 and isinstance(spec[1], dict) else {}
            return (spec[0] if several and spec else spec), options
    return None, {}


def _as_todays(entry: OlderInput, value: Any, multiple: bool) -> Any:
    """*value* as today's input takes it: in its words, and in a list or out of one."""
    if isinstance(value, Hashable) and value in entry.words:
        return entry.words[value]
    if multiple:
        return value if isinstance(value, (list, tuple)) else [value]
    return value[0] if isinstance(value, (list, tuple)) and len(value) == 1 else value


def held_values(node_class: Any, values: Mapping[str, Any]) -> list[HeldValue]:
    """The values *values* holds under older names of the inputs of *node_class*.

    One that is empty, or that is the default the older input had, says
    nothing and is left out. Of two older names of one input the first that
    holds a value counts, as if today's input had been given it.
    """
    older = older_inputs(node_class)
    if not any(name in values for name in older):
        return []
    declared = node_class.INPUT_TYPES() or {}
    given = dict(values)
    held: list[HeldValue] = []
    for name, entry in older.items():
        value = values.get(name)
        if is_empty(value) or _same(value, entry.declared[1].get("default")):
            continue
        _kind, options = _declaration(declared, entry.now)
        value = _as_todays(entry, value, options.get("multiple") is True)
        if is_empty(value):
            continue
        beside = given.get(entry.now)
        nothing = is_empty(beside) or (isinstance(beside, str) and not beside.strip())
        used = entry.always or nothing or _same(beside, options.get("default"))
        held.append(HeldValue(name, entry.now, value, None if nothing else beside, used))
        if used:
            given[entry.now] = value
    return held


def under_todays_names(node_class: Any, values: dict[str, Any]) -> dict[str, Any]:
    """*values* with each value under an older name of an input moved to the input, for the step itself.

    The step uses it as it did when it had both fields: where today's input is
    empty or at its default. Any other value of today's input stays, and what
    stands under the older name is dropped. Returns *values* itself when it
    holds no older name, and never changes them.
    """
    older = older_inputs(node_class)
    if not any(name in values for name in older):
        return values
    moved = {entry.now: entry.value for entry in held_values(node_class, values) if entry.used}
    return {name: value for name, value in values.items() if name not in older} | moved


def in_two_words(held: HeldValue) -> bool:
    """Whether the workflow says two different things for one input."""
    return held.beside is not None and not _same(held.value, held.beside)


def told(held: HeldValue, value: Any, beside: Any) -> str:
    """What a workflow holds in two fields and what the step makes of it, with *value* and *beside* as they may be shown."""
    return (
        f"'{held.now}' is {beside} and '{held.older}', an older name of the same input, is {value}: "
        f"the step uses {value if held.used else beside}"
    )


def older_inputs_info(node_class: Any) -> dict[str, dict[str, Any]]:
    """The older names of a type as its catalogue entry gives them to the editor; empty for a type that has none."""
    return {
        name: {
            "now": entry.now,
            **({"default": entry.declared[1]["default"]} if "default" in entry.declared[1] else {}),
            **({"words": [[word, today] for word, today in entry.words.items()]} if entry.words else {}),
            **({"always": True} if entry.always else {}),
        }
        for name, entry in older_inputs(node_class).items()
    }


def refuse_unusable_names(node_class: Any) -> None:
    """Raise ValueError when ``OLDER_INPUTS`` names an input the class still declares, or one that takes nothing."""
    older = older_inputs(node_class)
    if not older:
        return
    declared = {str(name) for section in (node_class.INPUT_TYPES() or {}).values() for name in section or {}}
    where = f"{getattr(node_class, 'NODE_ID', '') or node_class.__name__}.OLDER_INPUTS"
    for name, entry in older.items():
        if name in declared:
            raise ValueError(f"{where}: {name!r} is still an input of the type; an older name is no field any more")
        if entry.now not in declared:
            raise ValueError(f"{where}: {name!r} is said to be {entry.now!r} now, which the type does not declare")
