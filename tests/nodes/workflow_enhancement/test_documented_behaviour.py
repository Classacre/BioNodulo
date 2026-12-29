"""The workflow control nodes do what their descriptions and the documents behind them say."""

from __future__ import annotations

import asyncio
import gzip
import json
import smtplib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.execution.engine.node_policy import cache_version
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.artifact_semantics import ArtifactValidationError, validate_artifact_semantics
from bionodulo.workflow.trigger_runner import WorkflowTriggerRunner
from tests.support.builtin_registry import builtin_node_class
from tests.support.step_keys import step_key, without_own_is_changed


def _context(tmp_path: Path, node_id: str = "node", run_id: str = "run-1", **extra: Any) -> SimpleNamespace:
    node_dir = tmp_path / "runs" / run_id / node_id
    node_dir.mkdir(parents=True, exist_ok=True)
    logs: list[tuple[str, str]] = []
    values: dict[str, Any] = {
        "run_id": run_id,
        "node_id": node_id,
        "node_dir": node_dir,
        "workspace_dir": tmp_path,
        "run_metadata": {},
        "scope_tags": {},
        "emit": lambda event, payload: None,
        "log": lambda level, message: logs.append((level, message)),
        "logs": logs,
    }
    return SimpleNamespace(**{**values, **extra})


async def _run(node_id: str, **inputs: Any) -> Any:
    return await builtin_node_class(node_id)().run(**inputs)


def _description(node_id: str, name: str) -> str:
    sections = builtin_node_class(node_id).INPUT_TYPES()
    spec = {**sections.get("required", {}), **sections.get("optional", {})}[name]
    return str(spec[1].get("description", ""))


@pytest.mark.parametrize(
    "node_id",
    ["notification", "provenance", "resource_monitor", "timer", "workflow_trigger"],
)
def test_nodes_that_act_or_measure_are_never_replayed_from_the_cache(node_id: str) -> None:
    assert getattr(builtin_node_class(node_id), "EXECUTOR_CACHE_POLICY", "cacheable") == "always_run"


@pytest.mark.parametrize(
    ("node_id", "revision"),
    [
        ("compare_results", "1.0.0-content"),
        ("data_validator", "1.0.0-formats-last-suffix"),
        ("validate_semantic_artifact", "1.0.0-cds-phase"),
    ],
)
def test_nodes_whose_answer_changed_do_not_replay_old_results(node_id: str, revision: str) -> None:
    # What the cache key takes from the class the registry serves. A revision raised on a
    # class below it, while the node's own file assigns one too, never gets there.
    node_class = builtin_node_class(node_id)
    assert json.loads(cache_version(node_class) or "null") == [node_class.VERSION, revision]


# --- descriptions say what the node does ------------------------------------


@pytest.mark.parametrize(
    ("node_id", "said", "not_said"),
    [
        ("batch_submitter", "Nothing is submitted", "Submit array jobs"),
        ("memoize", "saves no work", "expensive operations"),
        ("cache_control", "finished without a failed step", "only on cache miss"),
        ("checkpoint", "as its path", "workflow state snapshot"),
        ("provenance", "you type in", "including tool versions"),
        ("notification", "whenever this step is reached", "on error, or always"),
        ("workflow_trigger", "Nothing starts by itself", "cron-like scheduling"),
    ],
)
def test_description_says_what_the_node_does(node_id: str, said: str, not_said: str) -> None:
    description = builtin_node_class(node_id).DESCRIPTION
    assert said in description
    assert not_said not in description


@pytest.mark.parametrize(
    ("node_id", "name", "said"),
    [
        ("batch_submitter", "scheduler", "changes nothing in the files"),
        ("batch_submitter", "array_size", "changes nothing in the files"),
        ("batch_submitter", "partition", "changes nothing in the files"),
        ("batch_submitter", "memory_per_job", "changes nothing in the files"),
        ("batch_submitter", "walltime", "changes nothing in the files"),
        ("batch_submitter", "poll_interval_seconds", "Has no effect"),
        ("batch_submitter", "max_wait_seconds", "Has no effect"),
        ("cache_control", "cache_scope", "'user' works like 'global'"),
        ("cache_control", "cache_dir", "not a path"),
        ("memoize", "cache_dir", "not a path"),
        ("notification", "trigger", "Does not hold the message back"),
        ("provenance", "standard", "not a CWLProv research object"),
        ("provenance", "tool_name", "unknown"),
        ("sub_workflow", "inputs", "{{name}}"),
        ("sub_workflow", "workflow_path", "bundled template"),
        ("workflow_trigger", "target_workflow", "starts nothing"),
        ("resource_monitor", "max_wait_seconds", "0 checks once"),
        ("resource_monitor", "check_interval_seconds", "max_wait_seconds"),
        ("pause_resume", "timeout_seconds", "default_action"),
        ("compare_results", "comparison_method", "numbers"),
    ],
)
def test_input_description_says_what_the_input_does(node_id: str, name: str, said: str) -> None:
    assert said in _description(node_id, name)


# --- cache control and memoize ------------------------------------------------


class _Step:
    """A step behind the node under test; it fails while ``fail`` is set."""

    NODE_ID = "step"
    RETURN_NAMES = ("out",)
    RETURN_TYPES = ("ANY",)
    EXECUTOR_CACHE_POLICY = "always_run"
    calls: list[str] = []
    fail = False

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any) -> dict[str, Any]:
        type(self).calls.append(context.run_id)
        if type(self).fail:
            raise RuntimeError("the step failed")
        return {"outputs": {"out": value}}


class _Secrets:
    NODE_ID = "secrets"
    RETURN_NAMES = ("out",)
    RETURN_TYPES = ("ANY",)
    EXECUTOR_CACHE_POLICY = "always_run"
    seen: list[dict[str, str]] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any) -> dict[str, Any]:
        type(self).seen.append(dict(context.api_secrets))
        return {"outputs": {"out": "x"}}


class _Registry:
    def get(self, node_type: str) -> type | None:
        if node_type in {"step", "secrets"}:
            return {"step": _Step, "secrets": _Secrets}[node_type]
        if node_type == "subgraph":
            return None  # the executor runs it, no class does
        return builtin_node_class(node_type)


def _gate_workflow() -> dict[str, Any]:
    return {
        "nodes": [
            {
                "id": "gate",
                "type": "cache_control",
                "inputs": {
                    "input": {"value": "S1"},
                    "cache_key": {"value": "sample-s1"},
                    "cache_scope": {"value": "global"},
                },
                "outputs": {"output": {}, "cache_hit": {}, "cache_info": {}},
            },
            {"id": "after", "type": "step", "outputs": {"out": {}}},
        ],
        "edges": [{"source_node": "gate", "source_output": "output", "target_node": "after", "target_input": "value"}],
    }


@pytest.mark.asyncio
async def test_cache_control_runs_the_branch_again_after_it_failed(tmp_path: Path) -> None:
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Registry())
    _Step.calls, _Step.fail = [], True
    first = await executor.execute("first", _gate_workflow())
    _Step.fail = False
    second = await executor.execute("second", _gate_workflow())
    third = await executor.execute("third", _gate_workflow())

    assert first["status"] == "failed"
    assert second["outputs"]["gate"]["cache_hit"] is False
    assert third["outputs"]["gate"]["cache_hit"] is True
    assert _Step.calls == ["first", "second"]


@pytest.mark.asyncio
async def test_cache_control_does_not_count_a_run_to_a_chosen_step(tmp_path: Path) -> None:
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Registry())
    _Step.calls, _Step.fail = [], False
    first = await executor.execute("first", _gate_workflow(), options={"target_nodes": ["gate"]})
    second = await executor.execute("second", _gate_workflow())

    assert first["status"] == "completed"
    assert second["outputs"]["gate"]["cache_hit"] is False
    assert _Step.calls == ["second"]


def _node(node_id: str, node_type: str, **inputs: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "inputs": {name: {"value": value} for name, value in inputs.items()}}


def _edge(source: str, output: str, target: str, target_input: str) -> dict[str, str]:
    return {"source_node": source, "source_output": output, "target_node": target, "target_input": target_input}


def _gate(scope: str = "global", node_id: str = "gate") -> dict[str, Any]:
    return _node(node_id, "cache_control", input="S1", cache_key="sample-s1", cache_scope=scope)


def _guarded(scope: str = "global", max_retries: int = 0) -> dict[str, Any]:
    """The gate and the step in the try branch."""
    return {
        "nodes": [
            _node("guard", "try_catch", try_input="x", max_retries=max_retries, retry_delay=0),
            _gate(scope),
            _node("after", "step"),
        ],
        "edges": [
            _edge("guard", "try", "gate", "input"),
            _edge("gate", "output", "after", "value"),
            _edge("after", "out", "guard", "_try_result"),
        ],
    }


def _guard_behind_the_gate() -> dict[str, Any]:
    return {
        "nodes": [_gate(), _node("guard", "try_catch", max_retries=0), _node("after", "step")],
        "edges": [
            _edge("gate", "output", "guard", "try_input"),
            _edge("guard", "try", "after", "value"),
            _edge("after", "out", "guard", "_try_result"),
        ],
    }


def _looped(loop: str = "foreach", **inputs: Any) -> dict[str, Any]:
    """The gate and the step in the body of a loop over one item."""
    return {
        "nodes": [_node("loop", loop, items=["S1"], **inputs), _gate(), _node("after", "step")],
        "edges": [_edge("loop", "iteration", "gate", "input"), _edge("gate", "output", "after", "value")],
    }


def _nested() -> dict[str, Any]:
    """The step in a try branch in a loop body: the run's record says nothing of the try branch."""
    return {
        "nodes": [
            _gate(),
            _node("loop", "foreach"),
            _node("guard", "try_catch", max_retries=0),
            _node("after", "step"),
        ],
        "edges": [
            _edge("gate", "output", "loop", "items"),
            _edge("loop", "iteration", "guard", "try_input"),
            _edge("guard", "try", "after", "value"),
            _edge("after", "out", "guard", "_try_result"),
            _edge("guard", "output", "loop", "body_result"),
        ],
    }


def _survived_in_a_loop() -> dict[str, Any]:
    workflow = _looped()
    workflow["nodes"][-1]["meta"] = {"continueOnFail": True}
    return workflow


def _in_a_subgraph() -> dict[str, Any]:
    inner = _guard_behind_the_gate()
    inner["nodes"][0] = _node("start", "step", value="S1")
    inner["edges"][0] = _edge("start", "out", "guard", "try_input")
    ports = {"input_ports": [{"name": "value", "innerNodeId": "start", "innerSlot": "value"}], "output_ports": []}
    return {
        "nodes": [_gate(), {"id": "sub", "type": "subgraph", "params": {"workflow": inner, **ports}}],
        "edges": [_edge("gate", "output", "sub", "value")],
    }


class _FailsAfterTheStart(_Step):
    """Like the step, but a step named ``start`` always goes through."""

    async def run(self, context: Any, value: Any) -> dict[str, Any]:
        if context.node_id == "start":
            return {"outputs": {"out": value}}
        return await super().run(context, value)


def _executor(tmp_path: Path) -> WorkflowExecutor:
    return WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Registry())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "workflow",
    [
        pytest.param(_guarded(), id="caught"),
        pytest.param(_guard_behind_the_gate(), id="caught behind the gate"),
        pytest.param(_looped(stop_on_error=False), id="collected by a loop"),
        pytest.param(_looped("parallel_for"), id="collected by a parallel loop"),
        pytest.param(_nested(), id="caught inside a loop"),
        pytest.param(_survived_in_a_loop(), id="survived inside a loop"),
        pytest.param(_in_a_subgraph(), id="caught inside a subgraph"),
    ],
)
async def test_cache_control_does_not_count_a_run_that_handled_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, workflow: dict[str, Any]
) -> None:
    get = _Registry.get
    monkeypatch.setattr(_Registry, "get", lambda self, name: _FailsAfterTheStart if name == "step" else get(self, name))
    executor = _executor(tmp_path)
    monkeypatch.setattr(_FailsAfterTheStart, "calls", [])
    monkeypatch.setattr(_FailsAfterTheStart, "fail", True)
    first = await executor.execute("first", workflow)
    _FailsAfterTheStart.fail = False
    second = await executor.execute("second", workflow)

    assert (first["status"], second["status"]) == ("completed", "completed"), first["node_results"]
    assert set(_FailsAfterTheStart.calls) == {"first", "second"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "workflow",
    [_guarded(), _guard_behind_the_gate(), _looped(), _looped("parallel_for"), _in_a_subgraph()],
    ids=["try", "try behind the gate", "loop", "parallel loop", "subgraph"],
)
async def test_cache_control_counts_a_run_whose_bodies_got_through(tmp_path: Path, workflow: dict[str, Any]) -> None:
    executor = _executor(tmp_path)
    _Step.calls, _Step.fail = [], False
    await executor.execute("first", workflow)
    await executor.execute("second", workflow)

    assert set(_Step.calls) == {"first"}


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", [True, False])
async def test_cache_control_looks_into_the_run_of_a_sub_workflow(tmp_path: Path, fails: bool) -> None:
    inner = _guard_behind_the_gate()
    inner["nodes"][0] = _node("start", "timer", input="S1")
    inner["edges"][0] = _edge("start", "passthrough", "guard", "try_input")
    path = tmp_path / "inner.json"
    path.write_text(json.dumps(inner), encoding="utf-8")
    workflow = {
        "nodes": [_gate(), _node("sub", "sub_workflow", workflow_path=str(path))],
        "edges": [_edge("gate", "output", "sub", "inputs")],
    }
    workflow["nodes"][0]["inputs"]["input"]["value"] = {}
    executor = _executor(tmp_path)
    _Step.calls, _Step.fail = [], fails
    first = await executor.execute("first", workflow)
    _Step.fail = False
    await executor.execute("second", workflow)

    assert first["status"] == "completed", first["node_results"]
    assert _Step.calls == (["first_sub_sub", "second_sub_sub"] if fails else ["first_sub_sub"])


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["run", "global"])
async def test_a_retry_runs_the_steps_behind_cache_control_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scope: str
) -> None:
    attempts: list[Any] = []

    async def fail_once(self: Any, context: Any, value: Any) -> dict[str, Any]:
        attempts.append(value)
        if len(attempts) == 1:
            raise RuntimeError("the step failed")
        return {"outputs": {"out": "done"}}

    monkeypatch.setattr(_Step, "run", fail_once)
    result = await _executor(tmp_path).execute("only", _guarded(scope, max_retries=1))

    assert len(attempts) == 2
    assert result["outputs"]["guard"]["succeeded"] is True
    assert result["outputs"]["guard"]["output"] == "done"


@pytest.mark.asyncio
async def test_a_key_stored_in_a_try_branch_does_not_count_outside_it(tmp_path: Path) -> None:
    workflow = _guarded("run")
    workflow["nodes"] += [_gate("run", "later"), _node("last", "step")]
    workflow["edges"] += [_edge("guard", "error_info", "later", "input"), _edge("later", "output", "last", "value")]
    _Step.calls, _Step.fail = [], True
    result = await _executor(tmp_path).execute("only", workflow)

    assert result["outputs"]["later"]["cache_hit"] is False


def _finished(tmp_path: Path, run_id: str) -> None:
    record = tmp_path / "runs" / run_id / "run_metadata.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"status": "completed", "failed_nodes": [], "target_nodes": []}), encoding="utf-8")


async def _hit(tmp_path: Path, run_id: str, **inputs: Any) -> bool:
    result = await _run("cache_control", context=_context(tmp_path, "gate", run_id), **inputs)
    _finished(tmp_path, run_id)
    return bool(result["outputs"]["cache_hit"])


@pytest.mark.asyncio
async def test_cache_control_automatic_key_follows_the_contents_of_a_file(tmp_path: Path) -> None:
    reads = tmp_path / "reads.fastq"
    reads.write_text("first", encoding="utf-8")
    inputs = {"input": str(reads), "cache_key": "", "cache_scope": "global"}

    assert await _hit(tmp_path, "run-1", **inputs) is False
    assert await _hit(tmp_path, "run-2", **inputs) is True
    reads.write_text("second", encoding="utf-8")
    assert await _hit(tmp_path, "run-3", **inputs) is False


@pytest.mark.asyncio
async def test_cache_control_run_scope_stays_within_the_run_in_a_named_cache(tmp_path: Path) -> None:
    inputs = {"input": "S1", "cache_key": "k", "cache_scope": "run", "cache_dir": "project"}

    assert await _hit(tmp_path, "run-1", **inputs) is False
    assert await _hit(tmp_path, "run-2", **inputs) is False


@pytest.mark.asyncio
async def test_memoize_hash_follows_the_contents_of_a_file(tmp_path: Path) -> None:
    reads = tmp_path / "reads.fastq"
    reads.write_text("first", encoding="utf-8")
    _, first, _ = await _run("memoize", input=str(reads), context=_context(tmp_path))
    reads.write_text("second", encoding="utf-8")
    _, second, info = await _run("memoize", input=str(reads), context=_context(tmp_path))

    assert first != second
    assert json.loads(info)["status"] == "miss"


# --- compare results ----------------------------------------------------------


def _tree(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


async def _compare(a: Any, b: Any, **inputs: Any) -> tuple[dict[str, Any], bool, str]:
    report, match, diff_file = await _run("compare_results", result_a=a, result_b=b, **inputs)
    return json.loads(report), match, diff_file


@pytest.mark.asyncio
async def test_exact_compares_the_contents_of_two_files(tmp_path: Path) -> None:
    _tree(tmp_path, {"a/r.txt": "same", "b/r.txt": "same", "c/r.txt": "other"})

    _, same, _ = await _compare(str(tmp_path / "a" / "r.txt"), str(tmp_path / "b" / "r.txt"), comparison_method="exact")
    _, other, _ = await _compare(str(tmp_path / "a" / "r.txt"), str(tmp_path / "c" / "r.txt"), comparison_method="exact")

    assert (same, other) == (True, False)


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["checksum", "exact", "diff", "size"])
async def test_folders_and_lists_of_files_are_compared_by_content(tmp_path: Path, method: str) -> None:
    files = {"x.tsv": "1\t2\n", "deep/y.tsv": "3\n"}
    left = _tree(tmp_path / "left", files)
    right = _tree(tmp_path / "right_with_a_longer_name", files)

    _, folders, _ = await _compare(str(left), str(right), comparison_method=method)
    _, lists, _ = await _compare(
        [str(left / "x.tsv"), str(left / "deep" / "y.tsv")],
        [str(right / "x.tsv"), str(right / "deep" / "y.tsv")],
        comparison_method=method,
    )
    (right / "x.tsv").write_text("1\t2\t9\n", encoding="utf-8")
    _, changed, _ = await _compare(str(left), str(right), comparison_method=method)

    assert (folders, lists, changed) == (True, True, False)


@pytest.mark.asyncio
async def test_a_path_that_does_not_exist_is_not_compared_as_text(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="result_b"):
        await _compare(str(tmp_path), str(tmp_path / "missing.tsv"))


@pytest.mark.asyncio
@pytest.mark.parametrize("wrap", [lambda f: {"f": f}, lambda f: [{"f": f}], lambda f: {"deep": [f]}])
async def test_size_measures_the_files_under_names(tmp_path: Path, wrap: Any) -> None:
    small, large, equal = (tmp_path / name for name in ("small", "large", "equal"))
    small.write_bytes(b"1")
    large.write_bytes(b"12345678")
    equal.write_bytes(b"2")

    report, match, _ = await _compare(wrap(str(small)), wrap(str(large)), comparison_method="size")
    _, same, _ = await _compare(wrap(str(small)), wrap(str(equal)), comparison_method="size")

    assert (report["size_a"], report["size_b"], match, same) == (1, 8, False, True)


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["checksum", "size"])
async def test_a_missing_file_under_a_name_is_not_compared_as_text(tmp_path: Path, method: str) -> None:
    missing = {"f": str(tmp_path / "missing.tsv")}
    with pytest.raises(ValueError, match="result_a.*missing.tsv"):
        await _compare(missing, missing, comparison_method=method)


@pytest.mark.asyncio
async def test_statistical_pairs_named_numbers_by_name() -> None:
    _, reordered, _ = await _compare({"a": 1, "b": 2}, {"b": 2, "a": 1}, comparison_method="statistical")
    report, renamed, _ = await _compare({"a": 1}, {"b": 1}, comparison_method="statistical")

    assert (reordered, renamed) == (True, False)
    assert "a" in report["shape_mismatch"] and "b" in report["shape_mismatch"]


@pytest.mark.asyncio
async def test_statistical_reads_numbers_from_json_text_and_files(tmp_path: Path) -> None:
    numbers = tmp_path / "metrics.json"
    numbers.write_text('{"mean": 1.0, "max": 3}', encoding="utf-8")

    _, match, _ = await _compare(str(numbers), '{"max": 3, "mean": 1.05}', comparison_method="statistical", tolerance=0.1)

    assert match is True


@pytest.mark.asyncio
async def test_statistical_refuses_text_without_numbers() -> None:
    with pytest.raises(ValueError, match="result_a"):
        await _compare("not numbers", "1", comparison_method="statistical")


@pytest.mark.asyncio
async def test_json_report_is_written_and_lists_only_patterns_that_were_applied(tmp_path: Path) -> None:
    report, _, diff_file = await _compare("A", "A", ignore_patterns="^#", context=_context(tmp_path))

    assert Path(diff_file).name == "comparison_report.json"
    assert json.loads(Path(diff_file).read_text(encoding="utf-8")) == report
    assert "ignored_patterns" not in report


# --- data validator -----------------------------------------------------------


async def _validate(tmp_path: Path, name: str, text: str) -> dict[str, Any]:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    _, _, report, _, _ = await _run("data_validator", input=str(path), fail_on_error=False)
    return json.loads(report)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("x.bam.csv", "csv"),
        ("x.vcf.stats.tsv", "tsv"),
        ("x.fasta.fai", "text"),
        ("x.faa", "fasta"),
        ("x.fas", "fasta"),
        ("x.ffn", "fasta"),
    ],
)
async def test_automatic_format_goes_by_the_last_ending(tmp_path: Path, name: str, expected: str) -> None:
    report = await _validate(tmp_path, name, ">a\nACGT\n")

    assert report["checks"]["detected_format"] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("text", [">a\n>b\nACGT\n", "junk\n>a\nACGT\n", ">a\nACGT\n>b\n"])
async def test_fasta_needs_a_sequence_in_every_record_and_nothing_before_the_first(
    tmp_path: Path, text: str
) -> None:
    assert (await _validate(tmp_path, "x.fasta", text))["passed"] is False


@pytest.mark.asyncio
async def test_fasta_with_comment_lines_and_a_byte_order_mark_passes(tmp_path: Path) -> None:
    report = await _validate(tmp_path, "x.fasta", "\ufeff;made by hand\n>a\nACGT\n\n>b\nAC\n")

    assert report["passed"] is True
    assert report["checks"]["record_count"] == 2


@pytest.mark.asyncio
async def test_a_bgzipped_fasta_is_unpacked_like_a_gzipped_one(tmp_path: Path) -> None:
    """The format is read off the ending under the .bgz, so the text has to be unpacked too."""
    path = tmp_path / "x.fasta.bgz"
    with gzip.open(path, "wt", encoding="utf-8", newline="\n") as handle:
        handle.write(">a\nACGT\n")

    _, _, report, _, _ = await _run("data_validator", input=str(path), fail_on_error=False)
    answer = json.loads(report)

    assert answer["checks"]["detected_format"] == "fasta"
    assert answer["passed"] is True
    assert answer["checks"]["record_count"] == 1


async def _check_files(data: Any, expected_format: str, **settings: Any) -> dict[str, Any]:
    _, passed, report, _, _ = await _run(
        "data_validator", input=data, expected_format=expected_format, fail_on_error=False, **settings
    )
    answer = json.loads(report)
    assert answer["passed"] is passed
    return answer


GOOD_FILES = {
    "fasta": b">a\nACGT\n",
    "fastq": b"@r\nACGT\n+\nIIII\n",
    "vcf": b"##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n1\t1\t.\tA\tC\t.\t.\t.\n",
    "bam": b"BAM\1rest",
    "csv": b"a,b\n1,2\n",
    "tsv": b"a\tb\n1\t2\n",
    "json": b'[{"a": 1}, {"a": 2}]',
    "yaml": b"- a: 1\n- a: 2\n",
    "text": b"one line\n",
}


@pytest.mark.asyncio
@pytest.mark.parametrize("expected_format", [*GOOD_FILES, "auto", "directory"])
async def test_every_file_of_a_list_is_opened_in_every_format(tmp_path: Path, expected_format: str) -> None:
    offered = builtin_node_class("data_validator").INPUT_TYPES()["optional"]["expected_format"][0]
    assert {*GOOD_FILES, "auto", "directory"} == set(offered)
    if expected_format == "directory":
        good = tmp_path / "good"
        good.mkdir()
    else:
        ending = "json" if expected_format == "auto" else expected_format
        good = tmp_path / f"good.{ending}"
        good.write_bytes(GOOD_FILES[ending])
    missing = tmp_path / "missing.json"

    for listed in ([str(good), str(good)], [[str(good)], [str(good)]], (good, good)):
        assert (await _check_files(listed, expected_format))["errors"] == []
    for listed, position in (([str(good), str(missing)], 2), ([str(missing)], 1), ([[str(good), str(missing)]], 2)):
        answer = await _check_files(listed, expected_format)
        assert answer["errors"] == [f"Input {position} ({missing}): File not found: {missing}"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("expected_format", "broken", "reason"),
    [
        ("json", b"{not json", "JSON validation error"),
        ("yaml", b"a: [1", "YAML validation error"),
        ("json", b"", "JSON validation error"),
        ("json", gzip.compress(b"[1, 2, 3]")[:-6], "The file cannot be read"),
        ("yaml", gzip.compress(b"- 1\n")[:-6], "YAML validation error"),
        ("json", b"[" * 200_000, "The file cannot be read"),
    ],
    ids=["no JSON", "no YAML", "empty", "cut-off JSON", "cut-off YAML", "nested too deep"],
)
async def test_a_broken_file_among_json_or_yaml_files_fails_with_its_name(
    tmp_path: Path, expected_format: str, broken: bytes, reason: str
) -> None:
    good = tmp_path / f"good.{expected_format}"
    good.write_bytes(GOOD_FILES[expected_format])
    bad = tmp_path / (f"bad.{expected_format}.gz" if broken[:1] == b"\x1f" else f"bad.{expected_format}")
    bad.write_bytes(broken)

    listed = await _check_files([str(good), str(bad)], expected_format, min_records=1)
    alone = await _check_files(str(bad), expected_format)

    ((message,), (single,)) = listed["errors"], alone["errors"]
    assert message.startswith(f"Input 2 ({bad}): {reason}") and single.startswith(reason)
    with pytest.raises(RuntimeError, match="bad"):
        await _run("data_validator", input=[str(good), str(bad)], expected_format=expected_format)


@pytest.mark.asyncio
async def test_a_gap_in_a_list_of_files_is_no_file_and_does_not_pass(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    good.write_bytes(GOOD_FILES["json"])

    for expected_format in ("json", "auto"):
        assert (await _check_files([str(good), None], expected_format))["errors"] == [
            "Input 2 (None): This entry of the list is not a file"
        ]


@pytest.mark.asyncio
@pytest.mark.parametrize("data", [["n/a", "liver", "Homo sapiens"], [1, "liver", None], [{"path": "/data/a.fq"}]])
async def test_a_list_that_is_the_data_itself_is_still_checked_as_data(tmp_path: Path, data: list[Any]) -> None:
    context = _context(tmp_path, "check")

    answer = await _check_files(data, "json", min_records=len(data), context=context)

    assert answer["passed"] is True and answer["checks"]["record_count"] == len(data)
    said = ["No entry of the list is the name of a file: the list itself was checked, as data"]
    said = said if all(isinstance(entry, str) for entry in data) else []
    assert answer["warnings"] == said == [message for level, message in context.logs if level == "warning"]


@pytest.mark.asyncio
async def test_records_and_fields_are_counted_in_each_file_of_a_json_list(tmp_path: Path) -> None:
    rows, more, one = tmp_path / "rows.json", tmp_path / "more.json", tmp_path / "one.json"
    rows.write_text('[{"a": 1}, {"a": 2}]', encoding="utf-8")
    more.write_text('[{"a": 3, "b": 4}]', encoding="utf-8")
    one.write_text('{"a": 1}', encoding="utf-8")
    several = [str(rows), str(more)]

    assert (await _check_files(several, "json", min_records=3))["checks"]["record_count"] == 3
    assert (await _check_files(several, "json", min_records=4))["errors"] == ["Too few records: 3 (min: 4)"]
    assert (await _check_files([str(one)], "json", min_records=1))["errors"] == [
        "min_records cannot be checked for json: it has no record count"
    ]
    assert (await _check_files(several, "json", required_fields="b"))["errors"] == [
        f"Input 1 ({rows}): Missing required fields: ['b']"
    ]


def test_only_the_results_of_lists_that_were_not_opened_are_lost(tmp_path: Path) -> None:
    """Behind this step stand assemblies that take days: a check whose answer cannot have changed keeps its key."""
    served = builtin_node_class("data_validator")
    before = without_own_is_changed(served)
    files = []
    for name in ("a.json", "b.json"):
        (tmp_path / name).write_text("[1]", encoding="utf-8")
        files.append(str(tmp_path / name))

    def moved(data: Any, expected_format: str) -> bool:
        values = {"input": data, "expected_format": expected_format}
        keys = [step_key(tmp_path, node_class, **values) for node_class in (before, served)]
        assert None not in keys
        return keys[0] != keys[1]

    for data, expected_format in ((files, "json"), (files, "yaml"), ([files], "auto"), ([files[0], None], "auto")):
        assert moved(data, expected_format), (data, expected_format)
    for data, expected_format in (
        (files[0], "json"), (files, "auto"), (files, "text"), (["x", "y"], "json"), ({"a": 1}, "json"),
    ):
        assert not moved(data, expected_format), (data, expected_format)


# --- notification -------------------------------------------------------------


@pytest.fixture
def posted(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    async def post(self: Any, url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        sent.append(payload)
        return {"status_code": 204, "body": ""}

    monkeypatch.setattr(builtin_node_class("notification"), "_post_json", post)
    return sent


@pytest.mark.asyncio
async def test_notification_is_sent_on_every_run(tmp_path: Path, posted: list[dict[str, Any]]) -> None:
    workflow = {
        "nodes": [
            {
                "id": "tell",
                "type": "notification",
                "inputs": {"trigger": {"value": "always"}, "channel": {"value": "slack"},
                           "webhook_url": {"value": "https://hooks.example.test/x"}},
                "outputs": {"success": {}, "delivery_info": {}},
            }
        ],
        "edges": [],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Registry())
    await executor.execute("first", workflow)
    await executor.execute("second", workflow)

    assert len(posted) == 2


@pytest.mark.asyncio
async def test_discord_colour_says_failed_only_when_a_step_failed(
    tmp_path: Path, posted: list[dict[str, Any]]
) -> None:
    send = {"channel": "discord", "webhook_url": "https://hooks.example.test/x"}
    await _run("notification", context=_context(tmp_path), **send)
    failed = _context(tmp_path, run_metadata={"nodes": {"align": {"status": "failed"}}})
    await _run("notification", context=failed, **send)
    caught = _context(tmp_path, scope_tags={"scope": "try_catch", "branch": "catch"})
    await _run("notification", context=caught, **send)

    colours = [payload["embeds"][0]["color"] for payload in posted]
    assert colours == [0x6B7280, 0xEF4444, 0xEF4444]


@pytest.mark.asyncio
@pytest.mark.parametrize("channel", ["webhook", "slack", "discord"])
async def test_every_channel_gets_the_run_details_masked(
    tmp_path: Path, posted: list[dict[str, Any]], channel: str
) -> None:
    """What leaves this machine carries no secret, whichever channel carries it."""
    context = _context(
        tmp_path,
        run_metadata={"nodes": {"fetch": {"params": {"api_key": "sk-live-not-to-be-sent"}}}},
    )

    await _run(
        "notification",
        channel=channel,
        webhook_url="https://hooks.example.test/x",
        include_results=True,
        context=context,
    )

    sent = json.dumps(posted[0])
    assert "sk-live-not-to-be-sent" not in sent
    assert "api_key" in sent


@pytest.mark.asyncio
async def test_webhook_says_failed_after_a_failed_step(tmp_path: Path, posted: list[dict[str, Any]]) -> None:
    context = _context(tmp_path, run_metadata={"nodes": {"align": {"status": "failed"}}})

    await _run("notification", channel="webhook", webhook_url="https://hooks.example.test/x", context=context)

    assert posted[0]["status"] == "failed"


class _Smtp:
    """Records what a mail server would be told."""

    said: list[tuple[str, Any]] = []

    def __init__(self, host: str, port: int, timeout: float) -> None:
        self.said.append(("host", host))

    def __enter__(self) -> "_Smtp":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def starttls(self) -> None:
        self.said.append(("tls", True))

    def login(self, username: str, password: str) -> None:
        self.said.append(("login", (username, password)))

    def send_message(self, message: Any) -> dict[str, Any]:
        self.said.append(("body", message.get_content()))
        return {}


@pytest.fixture
def mail_server(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Any]]:
    async def no_lookup(host: str, port: int, **_: Any) -> None:
        return None

    monkeypatch.setattr(smtplib, "SMTP", _Smtp)
    monkeypatch.setattr(
        "bionodulo.nodes.builtin.workflow_enhancement_family.adapter.assert_safe_host_async", no_lookup
    )
    monkeypatch.setenv("BIONODULO_SMTP_HOST", "relay.lab.test")
    monkeypatch.setenv("BIONODULO_SMTP_USERNAME", "operator")
    monkeypatch.setenv("BIONODULO_SMTP_PASSWORD", "operator-password")
    monkeypatch.setenv("BIONODULO_SMTP_FROM", "lab@relay.lab.test")
    monkeypatch.delenv("BIONODULO_SMTP_PORT", raising=False)
    monkeypatch.delenv("BIONODULO_SMTP_USE_TLS", raising=False)
    _Smtp.said = []
    return _Smtp.said


@pytest.mark.asyncio
async def test_the_operators_mail_login_is_not_used_for_a_server_the_workflow_names(
    mail_server: list[tuple[str, Any]],
) -> None:
    await _run("notification", channel="email", smtp_host="smtp.elsewhere.test", smtp_to="a@b.test",
               smtp_from="me@b.test")

    assert [name for name, _ in mail_server if name == "login"] == []

    await _run("notification", channel="email", smtp_to="a@b.test")

    assert ("login", ("operator", "operator-password")) in mail_server


@pytest.mark.asyncio
async def test_the_operator_decides_about_tls_for_the_operators_server(
    mail_server: list[tuple[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BIONODULO_SMTP_USE_TLS", "false")
    await _run("notification", channel="email", smtp_to="a@b.test", smtp_use_tls=True)

    assert ("tls", True) not in mail_server

    await _run("notification", channel="email", smtp_host="smtp.elsewhere.test", smtp_to="a@b.test",
               smtp_from="me@b.test", smtp_use_tls=True)

    assert ("tls", True) in mail_server


@pytest.mark.asyncio
async def test_email_holds_the_run_results_when_asked_without_secrets(
    mail_server: list[tuple[str, Any]], tmp_path: Path
) -> None:
    context = _context(tmp_path, run_metadata={"workflow_parameters": {"sample": "S1", "api_key": "s3cret"}})

    await _run("notification", channel="email", smtp_to="a@b.test", include_results=True, context=context)

    body = next(value for name, value in mail_server if name == "body")
    assert '"sample": "S1"' in body
    assert "s3cret" not in body


# --- pause / resume -----------------------------------------------------------


@pytest.mark.asyncio
async def test_a_timeout_waits_before_it_applies_the_default_action(tmp_path: Path) -> None:
    context = _context(tmp_path, "review")
    task = asyncio.create_task(
        _run("pause_resume", input="x", timeout_seconds=1, default_action="approve", context=context)
    )
    await asyncio.sleep(0.3)
    pause_file = tmp_path / "pause_requests" / "run-1__review.json"
    waiting = json.loads(pause_file.read_text(encoding="utf-8"))

    assert not task.done()
    assert (waiting["status"], waiting["approved"]) == ("waiting", False)
    _, approved, info = await asyncio.wait_for(task, timeout=3)
    assert approved is True
    assert json.loads(info)["status"] == "timeout_approved"
    assert json.loads(pause_file.read_text(encoding="utf-8"))["status"] == "timeout_approved"


@pytest.mark.asyncio
async def test_a_reviewer_can_still_reject_before_the_timeout(tmp_path: Path) -> None:
    node_class = builtin_node_class("pause_resume")
    context = _context(tmp_path, "review")
    task = asyncio.create_task(
        _run("pause_resume", input="x", timeout_seconds=30, default_action="approve", context=context)
    )
    await asyncio.sleep(0.2)
    node_class.resolve_pause_request(tmp_path / "pause_requests" / "run-1__review.json", action="reject")

    with pytest.raises(RuntimeError, match="Pause request rejected"):
        await asyncio.wait_for(task, timeout=3)


# --- provenance ---------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("standard", ["w3c", "cwlprov"])
async def test_provenance_records_the_machine_in_every_kind_of_record(standard: str) -> None:
    _, with_it, _ = await _run("provenance", input="x", standard=standard)
    _, without, _ = await _run("provenance", input="x", standard=standard, include_system_info=False)

    assert json.loads(with_it)["system"]["hostname"] is not None
    assert "system" not in json.loads(without)


@pytest.mark.asyncio
async def test_provenance_w3c_context_needs_no_download_and_names_prov_terms() -> None:
    _, record, _ = await _run("provenance", input="x", tool_name="BWA MEM")

    record = json.loads(record)
    assert record["@context"]["@vocab"] == "http://www.w3.org/ns/prov#"
    for key in record:
        assert key.startswith("@") or key in {"startedAtTime", "endedAtTime", "used", "wasAssociatedWith"} or (
            key in record["@context"]
        )
    assert " " not in record["wasAssociatedWith"]["@id"]


@pytest.mark.asyncio
async def test_provenance_does_not_name_itself_as_the_tool(tmp_path: Path) -> None:
    context = _context(tmp_path, node_type="provenance", params={})

    _, record, _ = await _run("provenance", input="x", context=context)

    assert json.loads(record)["wasAssociatedWith"]["name"] == "unknown"


# --- resource monitor and timer -----------------------------------------------


@pytest.mark.asyncio
async def test_resource_monitor_measures_load_over_a_stretch_and_the_workspace_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    psutil = pytest.importorskip("psutil")
    asked: dict[str, Any] = {}
    real_disk_usage = psutil.disk_usage

    def cpu_percent(interval: float | None = None) -> float:
        asked["interval"] = interval
        return 1.0

    def disk_usage(path: str) -> Any:
        asked["path"] = Path(path)
        return real_disk_usage(path)

    monkeypatch.setattr(psutil, "cpu_percent", cpu_percent)
    monkeypatch.setattr(psutil, "disk_usage", disk_usage)

    await _run("resource_monitor", input="x", context=_context(tmp_path))

    assert asked["interval"] > 0
    assert asked["path"] == tmp_path


@pytest.mark.asyncio
async def test_resource_monitor_waits_when_only_the_longest_wait_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    node = builtin_node_class("resource_monitor")()
    free = iter([0.0, 100.0])
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(
        node,
        "_get_resource_stats",
        lambda: {"free_memory_gb": next(free), "free_disk_gb": 100.0, "cpu_percent": 1.0},
    )
    monkeypatch.setattr("bionodulo.nodes.builtin.workflow_enhancement_family.adapter.asyncio.sleep", sleep)

    _, ok, _ = await node.run(input="x", max_wait_seconds=60)

    assert ok is True
    assert slept == [5]


@pytest.mark.asyncio
async def test_timer_measures_from_the_start_of_an_earlier_timer() -> None:
    _, _, start, _ = await _run("timer", input="x")
    earlier = {**json.loads(start), "timestamp": json.loads(start)["timestamp"] - 90}

    _, elapsed, began, ended = await _run("timer", input="x", start_time=json.dumps(earlier))

    assert 90 <= elapsed < 100
    assert json.loads(began)["timestamp"] == earlier["timestamp"]
    assert json.loads(ended)["timestamp"] - earlier["timestamp"] == pytest.approx(elapsed)


@pytest.mark.asyncio
async def test_timer_refuses_a_start_time_that_is_none_of_a_timers() -> None:
    with pytest.raises(ValueError, match="start_time"):
        await _run("timer", input="x", start_time="yesterday")


@pytest.mark.asyncio
async def test_two_linked_timers_run_in_a_workflow(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            {"id": "before", "type": "timer", "inputs": {"input": {"value": "x"}},
             "outputs": {"passthrough": {}, "start_time": {}}},
            {"id": "after", "type": "timer", "outputs": {"elapsed_seconds": {}}},
        ],
        "edges": [
            {"source_node": "before", "source_output": "passthrough", "target_node": "after", "target_input": "input"},
            {"source_node": "before", "source_output": "start_time", "target_node": "after",
             "target_input": "start_time"},
        ],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Registry())
    result = await executor.execute("timed", workflow)

    assert result["status"] == "completed", result
    assert result["outputs"]["after"]["elapsed_seconds"] > 0


# --- sub-workflow -------------------------------------------------------------


def _write(path: Path, workflow: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(workflow), encoding="utf-8")
    return path


class _FakeExecutor:
    def __init__(self, result: dict[str, Any]) -> None:
        self.result = result
        self.calls: list[dict[str, Any]] = []

    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return self.result


async def _sub(tmp_path: Path, executor: Any, **inputs: Any) -> Any:
    context = _context(
        tmp_path, "sub", scoped_id="sub", executor=executor, cancel_event=asyncio.Event(), api_secrets={},
        files_read=None, inside={}, typed=None,
    )
    return await _run("sub_workflow", context=context, **inputs)


@pytest.mark.asyncio
async def test_sub_workflow_fails_when_the_inner_run_fails(tmp_path: Path) -> None:
    path = _write(tmp_path / "inner.json", {"nodes": [], "edges": []})
    executor = _FakeExecutor({"status": "failed", "error": "Missing required workflow parameter: sample"})

    with pytest.raises(RuntimeError, match="Missing required workflow parameter: sample"):
        await _sub(tmp_path, executor, workflow_path=str(path))


@pytest.mark.asyncio
async def test_a_cancelled_sub_workflow_is_cancelled_and_not_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = asyncio.Event()

    async def cancel(self: Any, context: Any, value: Any) -> dict[str, Any]:
        stop.set()
        return {"outputs": {"out": value}}

    monkeypatch.setattr(_Step, "run", cancel)
    path = _write(
        tmp_path / "inner.json",
        {"nodes": [_node("a", "step", value="x"), _node("b", "step")], "edges": [_edge("a", "out", "b", "value")]},
    )
    outer = {"nodes": [_node("sub", "sub_workflow", workflow_path=str(path))], "edges": []}

    result = await _executor(tmp_path).execute("only", outer, cancel_event=stop)

    assert result["status"] == "cancelled"
    assert result["node_results"]["sub"]["status"] == "cancelled"
    assert result["metadata"]["failed_nodes"] == []


@pytest.mark.asyncio
async def test_sub_workflow_sets_the_parameters_and_keeps_their_types(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "inner.json",
        {"nodes": [{"id": "a", "type": "noop", "params": {"n": "{{threads}}", "m": "{{ threads }}",
                                                          "t": "run {{my sample}}"}}], "edges": []},
    )
    executor = _FakeExecutor({"status": "completed", "outputs": {}})

    await _sub(tmp_path, executor, workflow_path=str(path), inputs={"threads": 4, "my sample": "S1"})

    call = executor.calls[0]
    assert call["options"]["parameters"] == {"threads": 4, "my sample": "S1"}
    assert call["workflow"]["nodes"][0]["params"] == {"n": 4, "m": 4, "t": "run S1"}


@pytest.mark.asyncio
async def test_sub_workflow_without_inherited_secrets_runs_without_them(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "inner.json", {"nodes": [{"id": "s", "type": "secrets", "outputs": {"out": {}}}], "edges": []}
    )
    settings = SimpleNamespace(api_secrets={"token": "s3cret"}, execution=SimpleNamespace(env_isolation="off"))
    executor = WorkflowExecutor(
        workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Registry(), settings=settings
    )
    _Secrets.seen = []

    await _sub(tmp_path, executor, workflow_path=str(path), inherit_secrets=False)
    await _sub(tmp_path, executor, workflow_path=str(path), inherit_secrets=True)

    assert _Secrets.seen == [{}, {"token": "s3cret"}]
    assert settings.api_secrets == {"token": "s3cret"}


@pytest.mark.asyncio
async def test_sub_workflow_finds_a_bundled_template_by_name(tmp_path: Path) -> None:
    from bionodulo.core.paths import TEMPLATES_DIR

    name = sorted(TEMPLATES_DIR.glob("*.json"))[0].stem
    executor = _FakeExecutor({"status": "completed", "outputs": {}})

    await _sub(tmp_path, executor, workflow_path=name)

    assert len(executor.calls) == 1


# --- triggers and validation of files -----------------------------------------


@pytest.mark.asyncio
async def test_looking_at_due_triggers_does_not_use_the_file_event_up(tmp_path: Path) -> None:
    watched = tmp_path / "inbox"
    watched.mkdir()
    triggers = tmp_path / "workflow_triggers"
    _write(
        triggers / "file_watch_inbox.json",
        {"trigger_type": "file_watch", "watch_path": str(watched), "watch_event": "create", "baseline_snapshot": {}},
    )
    (watched / "new.fastq").write_text("@r\nA\n+\n!\n", encoding="utf-8")
    runner = WorkflowTriggerRunner(trigger_dir=triggers, queue=None)

    looked = await runner.evaluate(submit_runs=False)
    again = await runner.evaluate(submit_runs=False)

    assert looked["due_file_watch_count"] == 1
    assert again["due_file_watch_count"] == 1


def _artifact(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _gff(*records: str) -> str:
    return "\n".join(["##gff-version 3", "##sequence-region chr 1 100", *records]) + "\n"


def test_a_gene_over_the_origin_of_a_circular_sequence_is_valid(tmp_path: Path) -> None:
    landmark = "chr\t.\tregion\t1\t100\t.\t+\t.\tID=chr;Is_circular=true"
    path = _artifact(tmp_path, "c.gff3", _gff(landmark, "chr\t.\tgene\t90\t110\t.\t+\t.\tID=g"))

    validate_artifact_semantics(path, artifact_format="gff3")

    for records in (["chr\t.\tgene\t90\t110\t.\t+\t.\tID=g"], [landmark, "chr\t.\tgene\t90\t201\t.\t+\t.\tID=g"],
                    [landmark, "chr\t.\tgene\t101\t110\t.\t+\t.\tID=g"]):
        bad = _artifact(tmp_path, "bad.gff3", _gff(*records))
        with pytest.raises(ArtifactValidationError, match="sequence-region"):
            validate_artifact_semantics(bad, artifact_format="gff3")


@pytest.mark.parametrize(
    "text",
    [
        "\t".join(["chr1", "0", "10"] + ["x"] * 12) + "\n",
        "chr1\t0\t10\t" + "\t".join(["a custom note with many words in it, one two three four"] * 2) + "\n",
        "chr1 0 10 name\n",
        "chr1 0 10\tname\n",
    ],
)
def test_bed_with_custom_fields_is_valid(tmp_path: Path, text: str) -> None:
    result = validate_artifact_semantics(_artifact(tmp_path, "c.bed", text), artifact_format="bed")

    assert [(seen.seqid, seen.maximum_end) for seen in result.sequence_observations] == [("chr1", 10)]


def test_gff3_cds_needs_a_phase(tmp_path: Path) -> None:
    path = _artifact(tmp_path, "c.gff3", _gff("chr\t.\tCDS\t1\t9\t.\t+\t.\tID=c"))

    with pytest.raises(ArtifactValidationError, match="phase"):
        validate_artifact_semantics(path, artifact_format="gff3")


def test_gtf_track_lines_are_skipped(tmp_path: Path) -> None:
    path = _artifact(tmp_path, "c.gtf", 'track name=genes\nchr1\t.\texon\t1\t9\t.\t+\t.\tgene_id "g";\n')

    assert validate_artifact_semantics(path, artifact_format="gtf").records_scanned == 1
