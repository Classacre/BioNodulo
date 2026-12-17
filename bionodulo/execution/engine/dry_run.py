"""The no-execute preview of a run: planned outputs and the commands a run would start."""

from __future__ import annotations

import logging
import re
import tempfile
from pathlib import Path
from typing import Any

from bionodulo.core.credentials import (
    REDACTED,
    redact_tree,
)

logger = logging.getLogger(__name__)


# The dry-run preview masks the value of every secret parameter in the command
# it shows. A value this long does not turn up by chance, so it is masked
# wherever it stands, also inside a longer argument (a token in a URL, a
# password attached to its flag). A shorter one is masked only where it stands
# on its own, not joined to a letter, digit or one of the characters that join
# the parts of a name, number or path, so that a password "1" does not hide
# the "1" of "sample_1.bam", "0.1" or "runs/1/". The one exception on its left
# is a one-letter option it is attached to, as in "mysql -ppw1" or
# "sshpass -pab12": an argument (or a word of a shell line) that starts with
# "-" and one letter. The cost is that "-t1" is masked when a password is "1".
_SECRET_ANYWHERE_MIN_LENGTH = 8


_JOINED_TO_A_WORD = r"[\w.\-/\\]"


_AFTER_A_ONE_LETTER_OPTION = r"(?<=^-[A-Za-z])|(?<=[\s'\"]-[A-Za-z])"


def planned_output_paths(
    node_class: Any,
    resolved_params: dict[str, Any],
    node_dir: Path,
) -> list[Path] | dict[str, Any]:
    """Plan node outputs without invoking the node's run method."""
    if node_class is None or not hasattr(node_class, "PLAN_OUTPUTS"):
        return []

    with tempfile.TemporaryDirectory(prefix="bionodulo-dry-run-") as scratch:
        scratch_dir = Path(scratch)
        plan_inputs = dict(resolved_params)
        scratch_output_dir = scratch_dir / str(getattr(node_class, "NODE_ID", "") or "")
        plan_inputs["output"] = str(scratch_output_dir)
        plan_inputs["output_dir"] = str(scratch_output_dir)
        planned = node_class.PLAN_OUTPUTS(plan_inputs, scratch_dir)
        return remap_planned_paths(planned, scratch_dir, node_dir)


def remap_planned_paths(
    value: Any,
    scratch_dir: Path,
    node_dir: Path,
) -> Any:
    if isinstance(value, Path):
        try:
            return node_dir / value.relative_to(scratch_dir)
        except ValueError:
            return value
    if isinstance(value, str):
        try:
            path = Path(value)
            return str(node_dir / path.relative_to(scratch_dir))
        except ValueError:
            return value
    if isinstance(value, list):
        return [remap_planned_paths(item, scratch_dir, node_dir) for item in value]
    if isinstance(value, tuple):
        return tuple(remap_planned_paths(item, scratch_dir, node_dir) for item in value)
    if isinstance(value, dict):
        return {
            key: remap_planned_paths(item, scratch_dir, node_dir)
            for key, item in value.items()
        }
    return value


def planned_output_map(
    node_class: Any,
    planned_paths: list[Path] | tuple[Any, ...] | dict[str, Any],
) -> dict[str, Any]:
    custom_mapper = getattr(node_class, "MAP_PLANNED_OUTPUTS", None)
    if callable(custom_mapper):
        mapped = custom_mapper(planned_paths)
        if not isinstance(mapped, dict):
            raise TypeError(
                f"{getattr(node_class, 'NODE_ID', node_class)!r} "
                "MAP_PLANNED_OUTPUTS must return a mapping"
            )

        def normalize(value: Any) -> Any:
            if isinstance(value, Path):
                return str(value)
            if isinstance(value, list):
                return [normalize(item) for item in value]
            if isinstance(value, tuple):
                return tuple(normalize(item) for item in value)
            if isinstance(value, dict):
                return {
                    str(name): normalize(item)
                    for name, item in value.items()
                }
            return value

        return {
            str(name): normalize(value)
            for name, value in mapped.items()
        }

    if isinstance(planned_paths, dict):
        return {
            str(name): str(path) if isinstance(path, Path) else path
            for name, path in planned_paths.items()
        }

    return_names = getattr(node_class, "RETURN_NAMES", ()) or ()
    outputs: dict[str, Any] = {}
    for idx, path in enumerate(planned_paths or []):
        name = return_names[idx] if idx < len(return_names) else f"output_{idx}"
        outputs[str(name)] = str(path) if isinstance(path, Path) else path
    return outputs


def dry_run_command(
    node_class: Any,
    resolved_params: dict[str, Any],
    node_dir: Path,
) -> str | list[str] | None:
    """Render the command a command-style node would submit."""
    if node_class is None or not hasattr(node_class, "render_command"):
        return None

    from bionodulo.nodes.command_node import render_command_for_run

    command_inputs = dict(resolved_params)
    node_output_dir = node_dir / str(getattr(node_class, "NODE_ID", "") or "")
    command_inputs["output"] = str(node_output_dir)
    command_inputs["output_dir"] = str(node_output_dir)
    try:
        # The same rendering as the run: a shell node's values quoted, its
        # own operators bare, a value that would become syntax refused.
        command, _shown = render_command_for_run(node_class, command_inputs)
    except Exception as exc:  # noqa: BLE001 - a preview must not fail the plan
        # Command rendering can legitimately depend on runtime inputs a dry
        # run cannot know yet (e.g. a subgraph port placeholder). Surface the
        # reason on the plan entry instead of failing the whole preview.
        logger.debug("dry-run command render failed for %s: %s", node_class, exc)
        return None
    return command


def redact_command(command: str | list[str] | None, resolved_params: dict[str, Any]) -> str | list[str] | None:
    if command is None:
        return None
    redacted_params = redact_tree(resolved_params)
    secrets = {
        str(value)
        for key, value in resolved_params.items()
        if redacted_params.get(key) == REDACTED and isinstance(value, (str, int, float))
    }
    # Longest first, so a short secret inside a longer one cannot break the longer one's mask.
    patterns = [
        re.compile(re.escape(raw))
        if len(raw) >= _SECRET_ANYWHERE_MIN_LENGTH
        else re.compile(
            rf"(?:(?<!{_JOINED_TO_A_WORD})|{_AFTER_A_ONE_LETTER_OPTION}){re.escape(raw)}(?!{_JOINED_TO_A_WORD})"
        )
        for raw in sorted(filter(None, secrets), key=len, reverse=True)
    ]

    def _redact_text(text: str) -> str:
        for pattern in patterns:
            text = pattern.sub(REDACTED, text)
        return text

    if isinstance(command, list):
        return [_redact_text(str(part)) for part in command]
    return _redact_text(command)


def public_plan_values(value: Any) -> Any:
    """Return a JSON-friendly planning value with private metadata omitted."""
    if isinstance(value, dict):
        return {
            str(key): public_plan_values(item)
            for key, item in value.items()
            if not str(key).startswith("_")
        }
    if isinstance(value, list):
        return [public_plan_values(item) for item in value]
    if isinstance(value, tuple):
        return [public_plan_values(item) for item in value]
    if isinstance(value, set):
        return sorted(public_plan_values(item) for item in value)
    if isinstance(value, Path):
        return str(value)
    return value
