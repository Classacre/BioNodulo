"""The scheduler of one run: dependency order, a bound on what runs at once, and stopping."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.execution.engine import scheduler
from bionodulo.execution.engine.scheduler import detected_vcpus, drive_node_scheduler, max_parallel_nodes


async def _drive(
    order: list[str],
    edges: list[tuple[str, str]],
    run_node: Any,
    *,
    max_parallel: int = 4,
    cancel_event: asyncio.Event | None = None,
) -> None:
    upstream_of: dict[str, list[str]] = {node_id: [] for node_id in order}
    downstream_of: dict[str, list[str]] = {node_id: [] for node_id in order}
    for source, target in edges:
        upstream_of[target].append(source)
        downstream_of[source].append(target)
    await drive_node_scheduler(
        execution_order=order,
        upstream_of=upstream_of,
        downstream_of=downstream_of,
        run_node=run_node,
        cancel_event=cancel_event or asyncio.Event(),
        max_parallel=max_parallel,
    )


@pytest.mark.asyncio
async def test_a_node_starts_only_after_everything_it_reads_from_has_finished() -> None:
    finished: list[str] = []
    seen_at_start: dict[str, set[str]] = {}
    indexes: dict[str, int] = {}

    async def run_node(index: int, node_id: str) -> str:
        indexes[node_id] = index
        seen_at_start[node_id] = set(finished)
        await asyncio.sleep(0.01 if node_id == "b" else 0)
        finished.append(node_id)
        return "done"

    order = ["a", "b", "c", "d", "e"]
    edges = [("a", "b"), ("a", "c"), ("b", "d"), ("c", "d"), ("a", "b")]
    await _drive(order, edges, run_node)

    assert sorted(finished) == order
    assert seen_at_start["b"] >= {"a"} and seen_at_start["c"] >= {"a"}
    assert seen_at_start["d"] >= {"a", "b", "c"}
    # Each node is handed its place in the run's order, and a doubled edge does not start it twice.
    assert indexes == {node_id: index for index, node_id in enumerate(order)}
    assert len(finished) == len(order)


@pytest.mark.asyncio
@pytest.mark.parametrize("bound", [1, 2, 5])
async def test_no_more_nodes_run_at_once_than_the_bound_allows(bound: int) -> None:
    running = 0
    most = 0

    async def run_node(_index: int, _node_id: str) -> str:
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.01)
        running -= 1
        return "done"

    await _drive([f"n{number}" for number in range(6)], [], run_node, max_parallel=bound)

    assert most == min(bound, 6)


@pytest.mark.asyncio
async def test_a_bound_below_one_still_runs_the_nodes_one_at_a_time() -> None:
    ran: list[str] = []

    async def run_node(_index: int, node_id: str) -> str:
        ran.append(node_id)
        return "done"

    await _drive(["a", "b"], [], run_node, max_parallel=0)

    assert ran == ["a", "b"]


@pytest.mark.asyncio
async def test_a_stop_ends_the_dispatching_and_waits_for_what_is_running() -> None:
    started: list[str] = []
    finished: list[str] = []

    async def run_node(_index: int, node_id: str) -> str:
        started.append(node_id)
        if node_id == "fails":
            return "stop"
        await asyncio.sleep(0.02)
        finished.append(node_id)
        return "done"

    order = ["fails", "slow", "behind_fails", "behind_slow"]
    await _drive(order, [("fails", "behind_fails"), ("slow", "behind_slow")], run_node, max_parallel=2)

    assert set(started) == {"fails", "slow"}
    # The node that was already running is not abandoned.
    assert finished == ["slow"]


@pytest.mark.asyncio
async def test_a_cancelled_run_starts_nothing_more() -> None:
    cancel_event = asyncio.Event()
    started: list[str] = []

    async def run_node(_index: int, node_id: str) -> str:
        started.append(node_id)
        cancel_event.set()
        return "done"

    await _drive(["a", "b", "c"], [("a", "b")], run_node, max_parallel=1, cancel_event=cancel_event)

    assert started == ["a"]


@pytest.mark.asyncio
async def test_an_error_in_a_node_s_runner_reaches_the_caller() -> None:
    async def run_node(_index: int, _node_id: str) -> str:
        raise RuntimeError("the runner itself broke")

    with pytest.raises(RuntimeError, match="the runner itself broke"):
        await _drive(["a"], [], run_node)


def _settings(max_workers: Any) -> SimpleNamespace:
    return SimpleNamespace(execution=SimpleNamespace(max_workers=max_workers))


def test_the_environment_wins_over_the_settings_and_the_settings_over_the_machine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scheduler, "detected_vcpus", lambda: 12)
    monkeypatch.delenv("BIONODULO_MAX_WORKERS", raising=False)
    assert max_parallel_nodes(None) == 12
    assert max_parallel_nodes(SimpleNamespace()) == 12
    assert max_parallel_nodes(_settings(None)) == 12
    assert max_parallel_nodes(_settings(3)) == 3
    assert max_parallel_nodes(_settings("5")) == 5
    assert max_parallel_nodes(_settings(0)) == 1
    assert max_parallel_nodes(_settings("many")) == 12

    monkeypatch.setenv("BIONODULO_MAX_WORKERS", "7")
    assert max_parallel_nodes(_settings(3)) == 7
    monkeypatch.setenv("BIONODULO_MAX_WORKERS", "-2")
    assert max_parallel_nodes(_settings(3)) == 1
    monkeypatch.setenv("BIONODULO_MAX_WORKERS", "all of them")
    assert max_parallel_nodes(_settings(3)) == 3
    monkeypatch.setenv("BIONODULO_MAX_WORKERS", "  ")
    assert max_parallel_nodes(_settings(3)) == 3


def test_the_machine_always_has_at_least_one_usable_cpu(monkeypatch: pytest.MonkeyPatch) -> None:
    assert detected_vcpus() >= 1
    monkeypatch.setattr(scheduler.os, "cpu_count", lambda: None)
    assert detected_vcpus() == 1
