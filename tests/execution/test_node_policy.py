"""What a node's class and the run's retry policies say about how a node is run."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.execution.engine import node_policy
from bionodulo.execution.engine.node_policy import (
    auto_scale_threads,
    cache_hash_mode,
    cache_policy,
    cache_version,
    coerce_node_id_set,
    continues_on_fail,
    declared_hidden_inputs,
    declared_input_types,
    error_outputs_for,
    node_class_for,
    retry_delay,
    retry_policy_for_node,
    sharing_cores,
    threads_for_pass,
    upstream_node_ids,
)
from bionodulo.execution.executor import WorkflowExecutor


class _Registry:
    def __init__(self, classes: dict[str, type]) -> None:
        self.classes = classes

    def get(self, node_type: str) -> type | None:
        return self.classes.get(node_type)


class Fastqc:
    RETURN_NAMES = ("report",)
    ran: list[str] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"reads": ("STRING", {})}, "optional": {}, "hidden": {"_iteration": ("INT", {})}}

    def run(self, context: Any, reads: str) -> dict[str, Any]:
        Fastqc.ran.append(reads)
        return {"outputs": {"report": f"report of {reads}"}}


class Attached:
    pass


def test_only_a_class_attached_to_a_node_takes_the_place_of_its_type() -> None:
    registry = _Registry({"fastqc": Fastqc})
    assert node_class_for(registry, {"type": "fastqc"}) is Fastqc
    assert node_class_for(registry, {"type": "fastqc", "_node_class": Attached}) is Attached
    for not_a_class in ("x", 1, {"NODE_ID": "while_loop"}, ["Attached"], Attached()):
        assert node_class_for(registry, {"type": "fastqc", "_node_class": not_a_class}) is Fastqc
    assert node_class_for(registry, {"type": "no_such_type", "_node_class": "fastqc"}) is None
    assert node_class_for(None, {"type": "fastqc"}) is None
    assert node_class_for(object(), {"type": "fastqc"}) is None


@pytest.mark.asyncio
async def test_a_node_with_a_class_named_in_its_payload_runs_as_its_type(tmp_path: Any) -> None:
    executor = WorkflowExecutor(
        workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Registry({"fastqc": Fastqc})
    )
    workflow = {
        "nodes": [{"id": "qc", "type": "fastqc", "params": {"reads": "sample.fq"}, "_node_class": "x"}],
        "edges": [],
    }
    Fastqc.ran = []

    result = await executor.execute("named-class", workflow, force=True, options={"embed_provenance": False})

    assert result["status"] == "completed", result["node_results"]
    assert Fastqc.ran == ["sample.fq"]
    assert result["outputs"]["qc"] == {"report": "report of sample.fq"}


def test_the_nearest_policy_upstream_that_names_the_node_is_its_retry_policy() -> None:
    far = {"node_id": "far", "max_retries": 1}
    near = {"node_id": "near", "max_retries": 2}
    for_others = {"node_id": "near", "max_retries": 3, "target_nodes": ["other"]}
    for_this = {"node_id": "near", "max_retries": 4, "target_nodes": "tool"}
    elsewhere = {"node_id": "side", "max_retries": 9}
    upstream = {"far", "near"}

    def chosen(*policies: Any) -> Any:
        return retry_policy_for_node("tool", upstream, {"retry_policies": list(policies)})

    # The last one declared wins among those upstream of the node.
    assert chosen(far, near) is near
    assert chosen(near, far) is far
    assert chosen(far, elsewhere) is far
    assert chosen(near, for_others) is near
    assert chosen(near, for_this) is for_this
    assert chosen(elsewhere) is None
    assert chosen("not a policy", near) is near
    assert retry_policy_for_node("tool", upstream, {}) is None
    assert retry_policy_for_node("tool", upstream, {"retry_policies": {"node_id": "near"}}) is None


@pytest.mark.parametrize(
    ("policy", "completed", "delay"),
    [
        (None, 1, 0.0),
        ({}, 1, 0.0),
        ({"delay_seconds": 2}, 1, 2.0),
        ({"delay_seconds": 2}, 3, 2.0),
        ({"delay_seconds": 2, "backoff_multiplier": 3, "max_delay": 100}, 1, 2.0),
        ({"delay_seconds": 2, "backoff_multiplier": 3, "max_delay": 100}, 3, 18.0),
        ({"delay_seconds": 2, "backoff_multiplier": 3, "max_delay": 10}, 3, 10.0),
        ({"delay_seconds": 2, "backoff_multiplier": 0.5}, 4, 2.0),
        ({"delay_seconds": -5}, 1, 0.0),
        ({"delays_seconds": [1, 5], "delay_seconds": 9}, 1, 1.0),
        ({"delays_seconds": [1, 5], "delay_seconds": 9}, 2, 5.0),
        ({"delays_seconds": [1, 5], "delay_seconds": 9}, 3, 9.0),
        ({"delays_seconds": [None, -2]}, 1, 0.0),
        ({"delays_seconds": [None, -2]}, 2, 0.0),
    ],
)
def test_the_wait_before_the_next_attempt(policy: dict[str, Any] | None, completed: int, delay: float) -> None:
    assert retry_delay(policy, completed) == delay


def test_an_option_that_names_nodes_is_read_as_a_set_of_ids() -> None:
    assert coerce_node_id_set(None) == set()
    assert coerce_node_id_set("a") == {"a"}
    assert coerce_node_id_set([" a ", "b", "", None, 3]) == {"a", "b", "3"}
    assert coerce_node_id_set(("a", "a")) == {"a"}
    assert coerce_node_id_set(7) == {"7"}


def test_every_ancestor_counts_as_upstream_of_a_node() -> None:
    upstream_of = {"d": ["b", "c"], "b": ["a"], "c": ["a"], "a": [], "e": []}
    assert upstream_node_ids("d", upstream_of) == {"a", "b", "c"}
    assert upstream_node_ids("a", upstream_of) == set()
    assert upstream_node_ids("unknown", upstream_of) == set()
    # A damaged graph does not send the walk round in circles.
    assert upstream_node_ids("x", {"x": ["y"], "y": ["x"]}) == {"x", "y"}


def test_continue_on_fail_is_read_from_the_node_and_from_its_meta() -> None:
    assert continues_on_fail({"continueOnFail": True})
    assert continues_on_fail({"continue_on_fail": 1})
    assert continues_on_fail({"meta": {"continueOnFail": True}})
    assert not continues_on_fail({"meta": {"continue_on_fail": False}})
    assert not continues_on_fail({"meta": "broken"})
    assert not continues_on_fail({})


def test_a_node_that_failed_and_goes_on_hands_its_error_to_the_outputs_it_declares() -> None:
    error = RuntimeError("tool exited with 2")
    details = {"error": error, "message": "Execution failed for qc: tool exited with 2", "traceback_text": "tb",
               "attempts": 2}
    assert error_outputs_for(node={}, **details) == {
        "error": "Execution failed for qc: tool exited with 2",
        "error_message": "tool exited with 2",
        "error_type": "RuntimeError",
        "traceback": "tb",
        "attempts": 2,
    }
    declared = {"outputs": {"report": {}, "error": {}, "attempts": {}}}
    assert error_outputs_for(node=declared, **details) == {
        "report": None,
        "error": "Execution failed for qc: tool exited with 2",
        "attempts": 2,
    }
    # The text a node raised with is masked like every other failure reason.
    leaked = error_outputs_for(node={}, **{**details, "error": RuntimeError("curl -u me:hunter2 failed")})
    assert "hunter2" not in leaked["error_message"]


def test_the_cache_reads_its_policy_and_version_from_the_class() -> None:
    plain = type("Plain", (), {"VERSION": "1.2"})
    revised = type("Revised", (), {"VERSION": "1.2", "CACHE_VERSION": 3})
    fresh = type("Fresh", (), {"EXECUTOR_CACHE_POLICY": "always_run"})
    assert cache_version(plain) == "1.2"
    assert cache_version(revised) == '["1.2",3]'
    assert cache_version(None) is None
    assert cache_policy(plain) == "cacheable"
    assert cache_policy(fresh) == "always_run"
    assert cache_policy(type("Empty", (), {"EXECUTOR_CACHE_POLICY": ""})) == "cacheable"
    assert cache_policy(None) == "cacheable"


def test_the_hashing_mode_comes_from_the_settings_and_falls_back_to_fast() -> None:
    def settings(mode: Any) -> SimpleNamespace:
        return SimpleNamespace(execution=SimpleNamespace(content_hashing=mode))

    assert cache_hash_mode(None) == "fast"
    assert cache_hash_mode(SimpleNamespace()) == "fast"
    assert cache_hash_mode(settings(None)) == "fast"
    assert cache_hash_mode(settings("STRONG")) == "strong"
    assert cache_hash_mode(settings("off")) == "off"
    assert cache_hash_mode(settings("paranoid")) == "fast"


def test_input_types_are_asked_once_per_run_and_again_outside_one() -> None:
    class Counted:
        asked = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            cls.asked += 1
            return {"required": {}, "hidden": {"_loop_state": ("ANY", {})}}

    class Broken:
        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            raise RuntimeError("no model folder")

    assert declared_input_types(None) is None
    assert declared_input_types(object) is None
    assert declared_input_types(Broken) is None
    assert declared_input_types(type("NotAMapping", (), {"INPUT_TYPES": classmethod(lambda cls: [])})) is None
    assert declared_hidden_inputs(Fastqc) == {"_iteration"}
    assert declared_hidden_inputs(None) == set()

    declared_input_types(Counted)
    declared_input_types(Counted)
    assert Counted.asked == 2

    token = node_policy._RUN_INPUT_TYPES.set({})
    try:
        first = declared_input_types(Counted)
        assert declared_input_types(Counted) is first
        assert declared_hidden_inputs(Counted) == {"_loop_state"}
        assert Counted.asked == 3
    finally:
        node_policy._RUN_INPUT_TYPES.reset(token)
    declared_input_types(Counted)
    assert Counted.asked == 4


class Threaded:
    """A tool that declares how many threads it takes and records how many it was given."""

    RETURN_NAMES = ("report",)
    LIMITS: dict[str, Any] = {"max": 8}
    given: list[int] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"threads": ("INT", {"default": 1, **cls.LIMITS})}}

    def run(self, context: Any, threads: int) -> dict[str, Any]:
        Threaded.given.append(threads)
        return {"outputs": {"report": "done"}}


class NoMaximum(Threaded):
    LIMITS: dict[str, Any] = {"min": 1}


@pytest.fixture
def cores(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Pretend a number of cores, so the machine the test runs on does not matter."""
    monkeypatch.delenv("BIONODULO_MAX_THREADS", raising=False)

    def pretend(count: int) -> None:
        monkeypatch.setattr(node_policy, "detected_vcpus", lambda: count)

    return pretend


@pytest.mark.parametrize("from_environment", [False, True])
def test_threads_are_raised_no_further_than_the_declared_maximum(
    from_environment: bool, cores: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    cores(192)
    if from_environment:
        cores(2)
        monkeypatch.setenv("BIONODULO_MAX_THREADS", "192")

    assert auto_scale_threads({"threads": 1}, node_class=Threaded) == {"threads": 8}
    assert threads_for_pass(Threaded, {"threads": 1}) == {"threads": 8}
    # What the workflow asks for itself is not lowered.
    assert auto_scale_threads({"threads": 12}, node_class=Threaded) == {"threads": 12}


def test_a_maximum_above_the_cores_changes_nothing(cores: Any) -> None:
    cores(4)
    assert auto_scale_threads({"threads": 1}, node_class=Threaded) == {"threads": 4}
    cores(192)
    with sharing_cores(48):
        assert threads_for_pass(Threaded, {"threads": 1}) == {"threads": 4}
    # The maximum holds for each pass, not for the machine.
    with sharing_cores(2):
        assert threads_for_pass(Threaded, {"threads": 1}) == {"threads": 8}


@pytest.mark.parametrize(
    "limits", [{}, {"min": 1}, {"max": None}, {"max": "8"}, {"max": True}, {"max": float("inf")}, {"max": float("nan")}]
)
def test_threads_without_a_declared_maximum_take_every_core(limits: dict[str, Any], cores: Any) -> None:
    cores(192)
    node_class = type("Tool", (Threaded,), {"LIMITS": limits})
    assert auto_scale_threads({"threads": 1}, node_class=node_class) == {"threads": 192}


@pytest.mark.parametrize("input_types", [None, {}, {"optional": None}, {"required": {"threads": "INT"}}, {"optional": {"threads": ("INT",)}}])
def test_threads_of_a_type_that_declares_little_take_every_core(input_types: Any, cores: Any) -> None:
    cores(192)
    node_class = type("Tool", (), {"INPUT_TYPES": classmethod(lambda cls: input_types)})
    assert auto_scale_threads({"threads": 1}, node_class=node_class) == {"threads": 192}
    assert auto_scale_threads({"threads": 1}) == {"threads": 192}


@pytest.mark.asyncio
async def test_a_step_gets_its_declared_maximum_and_keeps_its_stored_result(tmp_path: Any, cores: Any) -> None:
    """The stored result is found by what the machine has, so a maximum declared later does not lose it."""
    cores(16)
    Threaded.given = []
    registry = _Registry({"tool": NoMaximum})
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=registry)
    workflow = {"nodes": [{"id": "step", "type": "tool", "params": {"threads": 1}}], "edges": []}

    async def run(run_id: str, force: bool = False) -> None:
        result = await executor.execute(run_id, workflow, force=force, options={"embed_provenance": False})
        assert result["status"] == "completed", result["node_results"]

    await run("first")
    assert Threaded.given == [16]

    registry.classes["tool"] = Threaded
    await run("again")
    assert Threaded.given == [16]
    await run("forced", force=True)
    assert Threaded.given == [16, 8]
