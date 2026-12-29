"""Light packages stay light: importing one module does not drag in its neighbours.

Each check runs in a fresh interpreter, because this test process has long
since imported everything.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _loaded_after(statement: str, candidates: tuple[str, ...]) -> list[str]:
    script = textwrap.dedent(
        f"""
        import json, sys
        {statement}
        print(json.dumps([name for name in {list(candidates)!r} if name in sys.modules]))
        """
    )
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONPATH": os.pathsep.join([str(REPO_ROOT), os.environ.get("PYTHONPATH", "")])},
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert completed.returncode == 0, completed.stderr[-4000:]
    return json.loads(completed.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize(
    ("statement", "must_not_load"),
    [
        ("import bionodulo.execution.errors", ("bionodulo.execution.executor", "bionodulo.execution.queue")),
        ("import bionodulo.ai.llm_backend", ("bionodulo.ai.assistant", "bionodulo.ai.tools")),
        ("import bionodulo.environments.manifest", ("bionodulo.execution.executor",)),
        ("import bionodulo.environments.provision", ("bionodulo.execution.executor", "bionodulo.nodes.registry")),
        ("from bionodulo.converter import import_from_galaxy", ("bionodulo.converter.cwl_converter",)),
    ],
)
def test_a_submodule_loads_without_its_package_neighbours(statement: str, must_not_load: tuple[str, ...]) -> None:
    assert _loaded_after(statement, must_not_load) == []


@pytest.mark.parametrize("module", ["bionodulo.ai.research_tools", "bionodulo.ai.skills"])
def test_assistant_tool_modules_import_on_their_own(module: str) -> None:
    assert _loaded_after(f"import {module}", (module,)) == [module]


def test_the_assistant_offers_research_and_skill_tools() -> None:
    from bionodulo.ai.research_tools import RESEARCH_TOOLS
    from bionodulo.ai.skills import SKILL_TOOLS
    from bionodulo.ai.tools import ALL_TOOLS

    names = [tool.name for tool in ALL_TOOLS]
    assert len(names) == len(set(names))
    assert names[-len(RESEARCH_TOOLS) - len(SKILL_TOOLS):] == [tool.name for tool in RESEARCH_TOOLS + SKILL_TOOLS]


def test_converter_exports_resolve_lazily() -> None:
    import bionodulo.converter as converter
    from bionodulo.converter.cwl_converter import export_to_cwl

    assert converter.export_to_cwl is export_to_cwl
    assert "import_from_snakemake" in dir(converter)
    with pytest.raises(AttributeError):
        converter.no_such_converter  # noqa: B018
