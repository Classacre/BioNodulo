"""What the nodes written by ``scripts/generate_subcommand_nodes.py`` share.

A generated module holds the declarations of one tool command. The rules that
read those declarations stand here once: which values a node refuses, how a
value becomes arguments, and which files a node returns only when asked.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, ClassVar

# Texts that leave a switch off when the input that holds it is a text field.
_OFF = frozenset({"", "no", "false", "off", "0", "none"})


def paths(value: Any) -> list[str]:
    """The paths in an input that takes one file or several, in their order."""
    items = value if isinstance(value, (list, tuple)) else [value]
    return [os.fspath(item) for item in items if item is not None and str(item).strip()]


def parts(value: Any) -> list[str]:
    """The entries of a text that lists several values, separated by commas or line breaks."""
    items = value if isinstance(value, (list, tuple)) else re.split(r"[,\r\n]", str(value or ""))
    return [str(item).strip() for item in items if str(item).strip()]


def switched_on(value: Any, off: tuple[str, ...] = ()) -> bool:
    """Whether a text field that stands for a switch turns it on; *off* names further texts that do not."""
    return str("" if value is None else value).strip().lower() not in _OFF.union(off)


def _declared(node_class: Any) -> dict[str, tuple[str, str, dict[str, Any]]]:
    """Section, type and options of every input, by name."""
    declared: dict[str, tuple[str, str, dict[str, Any]]] = {}
    types = node_class.INPUT_TYPES()
    for section in ("required", "optional"):
        for name, spec in types.get(section, {}).items():
            declared[name] = (section, spec[0], spec[1])
    return declared


def _is_set(kind: str, options: dict[str, Any], value: Any) -> bool:
    """Whether an input asks for something: it is not empty, not off and not the default."""
    if value is None or value == "" or value == [] or value is False:
        return False
    default = options.get("default")
    if kind in ("INT", "FLOAT") and default in (None, ""):
        # The help pages leave out a default of zero.
        default = 0
    return bool(value != default)


def _listed(names: tuple[str, ...]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _value_refusal(name: str, kind: str, options: dict[str, Any], value: Any, whole: bool) -> str | None:
    if value is None or value == "":
        return None
    offered = options.get("options")
    if offered and value not in offered:
        return f"Input '{name}' is {value!r}; use one of: {', '.join(str(item) or 'empty' for item in offered)}"
    if kind not in ("INT", "FLOAT") or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if whole and value != int(value):
        return f"Input '{name}' is {value}; use a whole number"
    if "min" in options and value < options["min"]:
        return f"Input '{name}' is {value}; use {options['min']} or more"
    if "max" in options and value > options["max"]:
        return f"Input '{name}' is {value}; use {options['max']} or less"
    return None


def input_refusal(node_class: Any, inputs: dict[str, Any]) -> str | None:
    """Why the tool would refuse or misread *inputs*, in one sentence, or None.

    Read from the declarations of the node: a required text must not be empty
    or hold only blanks, but ``BLANK_TEXTS`` names those for which a space or
    tab is a value. A choice or number keeps to what is offered, ``AT_LEAST``
    says how many files an input needs, ``WHOLE_NUMBERS`` names the inputs a
    decimal is refused for, and ``INPUT_RULES`` holds what the tool says about
    several inputs together: ``("only_one", ...)``, ``("any_of", ...)`` and
    ``("needs", name, other)``.
    """
    declared = _declared(node_class)
    whole = getattr(node_class, "WHOLE_NUMBERS", ())
    blank_texts = getattr(node_class, "BLANK_TEXTS", ())
    for name, (section, kind, options) in declared.items():
        value = inputs.get(name)
        if section == "required" and kind == "STRING":
            text = str("" if value is None else value)
            if not (text if name in blank_texts else text.strip()):
                return f"Input '{name}' must not be empty"
        refusal = _value_refusal(name, kind, options, value, name in whole)
        if refusal is not None:
            return refusal
    for name, number in getattr(node_class, "AT_LEAST", {}).items():
        count = len(paths(inputs.get(name)))
        if count < number:
            return f"Input '{name}' needs {number} or more files, and {count} {'is' if count == 1 else 'are'} given"
    for rule, *names in getattr(node_class, "INPUT_RULES", ()):
        given = tuple(name for name in names if _is_set(*declared[name][1:], inputs.get(name)))
        if rule == "only_one" and len(given) > 1:
            return f"Inputs {_listed(given)} cannot be used together; set only one of {_listed(tuple(names))}"
        if rule == "any_of" and not given:
            return f"One of these inputs is needed: {', '.join(names)}"
        if rule == "needs" and names[0] in given and names[1] not in given:
            return f"Input '{names[0]}' works only together with '{names[1]}'; set '{names[1]}' too or leave '{names[0]}' out"
    return None


class ExtraFiles:
    """Mixin for a node whose tool writes further files when an input names them.

    ``EXTRA_FILES`` lists those inputs. Each has an output of the same name
    behind the main one: the file is written in the step's own folder and is
    returned when the tool wrote it.
    """

    EXTRA_FILES: ClassVar[tuple[str, ...]] = ()
    RETURN_NAMES: ClassVar[tuple[str, ...]]

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        planned = super().PLAN_OUTPUTS(inputs, output_dir)  # type: ignore[misc]
        return [
            path.parent / str(inputs[name]) if name in cls.EXTRA_FILES and inputs.get(name) else path
            for name, path in zip(cls.RETURN_NAMES, planned, strict=True)
        ]

    @classmethod
    def REQUIRED_OUTPUT_PATHS(cls, inputs: dict[str, Any], outputs: list[Path]) -> list[Path]:
        return [path for name, path in zip(cls.RETURN_NAMES, outputs, strict=True) if name not in cls.EXTRA_FILES]

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        super().PREPARE_EXECUTION(inputs, outputs)  # type: ignore[misc]
        for path in outputs:
            path.parent.mkdir(parents=True, exist_ok=True)

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        result = await super().run(**kwargs)  # type: ignore[misc]
        written = {
            name: path for name, path in zip(self.RETURN_NAMES, result, strict=True)
            if name not in self.EXTRA_FILES or Path(path).exists()
        }
        return {"outputs": written}
