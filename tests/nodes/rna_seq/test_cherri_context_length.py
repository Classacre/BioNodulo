"""The CheRRI nodes start: their context input no longer carries the engine's own keyword.

``cherri_eval`` and ``cherri_train`` declared an input called ``context``,
which is the name the executor hands every node for the run's own context.
:func:`without_run_plumbing` keeps a stored value under that name as soon as
the type declares it, and ``execute_node`` then calls
``run(context=ctx, **kwargs)``: every run of either node died with
``TypeError: CommandNode.run() got multiple values for keyword argument
'context'`` before the tool started, and because the input had a default the
editor stored it on every placed node. Finding cp6-591.

The input is ``context_length`` now. A number stored under the old name is
still read wherever the stored values reach the node unchanged, and at run
time the executor drops the key and says so in the step's log.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine import context as context_module
from bionodulo.execution.engine.node_policy import RUN_PLUMBING, without_run_plumbing
from bionodulo.execution.executor import WorkflowExecutor
from tests.support.builtin_registry import shared_builtin_registry

CHERRI_NODES = ("cherri_eval", "cherri_train")


def _files(folder: Path, names: tuple[str, ...]) -> dict[str, str]:
    made = {}
    for name in names:
        path = folder / name
        path.write_text("x\n", encoding="utf-8", newline="\n")
        made[name] = str(path)
    return made


def _params(node_id: str, folder: Path) -> dict[str, Any]:
    """What a workflow saved before the repair holds: the number under the old name."""
    if node_id == "cherri_eval":
        files = _files(folder, ("rris.csv", "genome.fa", "genome.sizes", "model.tgz"))
        return {
            "rris_table": files["rris.csv"],
            "genome_fasta": files["genome.fa"],
            "chrom_len_file": files["genome.sizes"],
            "model_tar": files["model.tgz"],
            "context": 200,
        }
    files = _files(folder, ("genome.fa", "lengths.tsv", "rep.tabular"))
    return {
        "genome_fasta": files["genome.fa"],
        "chrom_len_file": files["lengths.tsv"],
        "rep_samples": [files["rep.tabular"]],
        "context": 200,
    }


@pytest.mark.parametrize("node_id", CHERRI_NODES)
def test_the_node_declares_no_name_the_engine_hands_it_itself(node_id: str) -> None:
    declared = shared_builtin_registry().object_info()[node_id]["input"]
    shown = {name for section in ("required", "optional") for name in declared.get(section) or {}}

    assert shown & RUN_PLUMBING == set()
    assert "context_length" in shown


@pytest.mark.parametrize("node_id", CHERRI_NODES)
def test_a_number_stored_under_the_old_name_is_still_the_context(node_id: str) -> None:
    node_class = shared_builtin_registry().get(node_id)

    assert node_class._stored_context_length({"context": 200}) == 200
    assert node_class._stored_context_length({"context_length": 120, "context": 200}) == 120
    assert node_class._stored_context_length({}) == 150
    assert node_class.VALIDATE_INPUTS({**_fake_required(node_id), "context_length": -1}) == (
        "context_length must be greater than or equal to 0"
    )


def _fake_required(node_id: str) -> dict[str, Any]:
    if node_id == "cherri_eval":
        return {
            "rris_table": "rris.csv",
            "genome_fasta": "genome.fa",
            "chrom_len_file": "genome.sizes",
            "model_tar": "model.tgz",
        }
    return {"genome_fasta": "genome.fa", "chrom_len_file": "lengths.tsv", "rep_samples": ["rep.tabular"]}


@pytest.mark.parametrize("node_id", CHERRI_NODES)
@pytest.mark.asyncio
async def test_the_engine_starts_the_node_and_says_it_dropped_the_old_name(
    node_id: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = shared_builtin_registry()
    node_class = registry.get(node_id)
    params = _params(node_id, tmp_path)

    # The engine keeps a stored value only for a name the type declares; the
    # repair is that this one is no longer declared.
    assert without_run_plumbing(node_class, dict(params)).get("context") is None

    async def writes_what_is_planned(*, cmd: str | list[str], cwd: Any, **_kwargs: Any) -> dict[str, Any]:
        for path in node_class.PLAN_OUTPUTS(dict(params), Path(cwd)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("made\n", encoding="utf-8", newline="\n")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(context_module, "run_subprocess", writes_what_is_planned)
    executor = WorkflowExecutor(
        workspace_dir=tmp_path / "workspace", cache_dir=tmp_path / "cache", registry=registry
    )
    workflow = {"nodes": [{"id": "step", "type": node_id, "position": [0, 0], "params": params}], "edges": []}

    result = await executor.execute(f"{node_id}-run", workflow, force=True)

    assert result["status"] == "completed", result["node_results"]["step"]
    made = result["outputs"]["step"]
    assert sorted(made) == sorted(node_class.RETURN_NAMES)
    assert all(Path(path).is_file() for path in made.values())
    dropped = result["metadata"]["ignored_run_plumbing"]
    assert [(entry["node_id"], entry["names"]) for entry in dropped] == [("step", ["context"])]


@pytest.mark.asyncio
async def test_declaring_the_engine_s_keyword_is_what_broke_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The collision is real: a type that declares ``context`` cannot be called at all."""
    registry = shared_builtin_registry()
    node_class = registry.get("cherri_eval")
    params = _params("cherri_eval", tmp_path)
    declared = node_class.INPUT_TYPES()
    optional = {**declared["optional"], "context": ("INT", {"default": 150, "min": 0})}
    optional.pop("context_length")
    monkeypatch.setattr(
        node_class, "INPUT_TYPES", classmethod(lambda cls: {**declared, "optional": optional})
    )

    kept = without_run_plumbing(node_class, dict(params))

    assert kept["context"] == 200
    with pytest.raises(TypeError, match="multiple values for keyword argument 'context'"):
        await node_class().run(context=object(), **kept)
