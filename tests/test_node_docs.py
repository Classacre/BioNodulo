"""What the tool nodes send to their tools, held against the documentation of those tools.

Every file in ``tests/fixtures/node_docs`` belongs to one group of nodes and
lists cases: a node, the inputs a person gives, and what the command must or
must not hold, with the source that says so. Each case stands for a fault the
library once had, so the text beside it says what went wrong.

``{tmp}`` in a case is a folder of the test; ``make`` lists small files to put
there first. The inputs get the declared defaults before the node sees them,
as in a run.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.core.older_inputs import under_todays_names
from bionodulo.execution.engine.inputs import with_defaults
from bionodulo.nodes.command_node import render_command_for_run

FOLDER = Path(__file__).parent / "fixtures" / "node_docs"
KEYS = {"finding", "node", "why", "source", "inputs", "make", "has", "lacks", "refuses", "files"}


def _cases() -> list[Any]:
    cases = []
    for path in sorted(FOLDER.glob("*.json")):
        for number, case in enumerate(json.loads(path.read_text(encoding="utf-8"))):
            cases.append(pytest.param(case, id=f"{path.stem}-{case['finding']}-{number}"))
    return cases


def _placed(value: Any, folder: str) -> Any:
    if isinstance(value, str):
        return value.replace("{tmp}", folder)
    if isinstance(value, list):
        return [_placed(item, folder) for item in value]
    if isinstance(value, dict):
        return {key: _placed(item, folder) for key, item in value.items()}
    return value


@pytest.mark.parametrize("case", _cases())
def test_the_command_is_what_the_documentation_asks_for(
    case: dict[str, Any], builtin_registry: Any, tmp_path: Path
) -> None:
    assert set(case) <= KEYS, f"unknown keys: {set(case) - KEYS}"
    assert case["why"] and str(case["source"]).startswith("http")
    assert any(key in case for key in ("has", "lacks", "refuses", "files")), "the case checks nothing"
    folder = tmp_path.as_posix()
    for name, text in case.get("make", {}).items():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
    node = builtin_registry.get(case["node"])
    assert node is not None, case["node"]
    step = tmp_path / "run" / node.NODE_ID
    step.mkdir(parents=True)
    given = _placed(case["inputs"], folder)
    held = {**with_defaults({"params": {}}, dict(given), node), **given}
    inputs = {**under_todays_names(node, held), "output": str(step), "output_dir": str(step)}

    answer = node.VALIDATE_INPUTS(dict(inputs))
    if "refuses" in case:
        assert answer is not True, "the inputs were accepted"
        assert case["refuses"] in str(answer)
        return
    assert answer is True, answer
    if "files" in case:
        planned = [Path(path).name for path in node.PLAN_OUTPUTS(dict(inputs), step.parent)]
        assert planned == case["files"]
    if "has" in case or "lacks" in case:
        command, _shown = render_command_for_run(node, dict(inputs))
        text = command if isinstance(command, str) else "\n".join(str(part) for part in command)
        scripts = "\n".join(
            path.read_text(encoding="utf-8", errors="replace") for path in sorted(step.rglob("*")) if path.is_file()
        )
        text = f"{text}\n{scripts}".replace("\\", "/")
        for part in _placed(case.get("has", []), folder):
            assert part in text
        for part in _placed(case.get("lacks", []), folder):
            assert part not in text
