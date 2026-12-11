"""Resolving a workflow of builtin nodes never imports the declarative contract layer."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_builtin_only_workflow_resolves_without_the_contract_layer(tmp_path: Path) -> None:
    script = textwrap.dedent(
        f"""
        import json
        import sys

        from bionodulo.manager.resolver import resolve_workflow
        from bionodulo.nodes.registry import NodeRegistry

        registry = NodeRegistry.create_isolated()
        workflow = {{
            "nodes": [
                {{"id": "index", "type": "bwa_index"}},
                {{"id": "sort", "type": "samtools_sort"}},
            ],
            "edges": [],
        }}
        assert registry.get("bwa_index") is not None
        assert registry.get("samtools_sort") is not None
        report = resolve_workflow(workflow, registry, {str(tmp_path / "workspace")!r})
        print(json.dumps({{
            "declarative_runtime_required": report.declarative_runtime_required,
            "contract_modules": sorted(
                name for name in sys.modules
                if name == "bionodulo.nodes.contract"
                or name.startswith("bionodulo.nodes.contract.")
                or name == "bionodulo.nodes.declarative_cwl"
            ),
        }}))
        """
    )
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in {"BIONODULO_DECLARATIVE_CATALOG", "BIONODULO_ALLOW_UNVERIFIED_CWL"}
    }
    environment["PYTHONPATH"] = os.pathsep.join([str(REPO_ROOT), environment.get("PYTHONPATH", "")])
    environment["BIONODULO_ROOT"] = str(tmp_path)
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout.strip().splitlines()[-1])

    assert result["declarative_runtime_required"] is False
    assert result["contract_modules"] == []
