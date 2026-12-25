"""Nodes whose run() awaits on the engine's loop must not block it.

The engine awaits such a run() on its own loop (node_runner's
``run_body_awaits`` branch), so a blocking call inside one stops the whole app:
the editor's live log, the queue and every other step wait with it. Each case
here puts a sleeping stand-in where the node does its blocking work and asserts
that a watchdog task still got the loop while that work was going on.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes.builtin.http_request_family.http_request import HTTPRequestNode
from bionodulo.nodes.builtin.long_read_family.dorado_basecaller import DoradoBasecallerNode
from bionodulo.nodes.builtin.long_read_family.dorado_demux import DoradoDemuxNode
from bionodulo.nodes.builtin.long_read_family.dorado_duplex import DoradoDuplexNode


BLOCKING_SECONDS = 0.2
TICK_SECONDS = 0.02


class _Watchdog:
    """Counts how often the event loop handed control back while work was on."""

    def __init__(self) -> None:
        self.ticks = 0
        self._task: asyncio.Task[None] | None = None

    async def _tick(self) -> None:
        while True:
            await asyncio.sleep(TICK_SECONDS)
            self.ticks += 1

    async def __aenter__(self) -> "_Watchdog":
        self._task = asyncio.ensure_future(self._tick())
        await asyncio.sleep(0)
        return self

    async def __aexit__(self, *_exc: object) -> None:
        assert self._task is not None
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass


class _Context:
    def __init__(self, node_dir: Path) -> None:
        self.node_dir = node_dir


DORADO_NODES = {
    "dorado_basecaller": (
        DoradoBasecallerNode,
        {
            "pod5_dir": "/data/pod5",
            "model": "/models/simplex",
            "reference": "reference.mmi",
            "device": "cpu",
        },
    ),
    "dorado_demux": (
        DoradoDemuxNode,
        {"reads": "calls.bam", "kit_name": "SQK-NBD114-24", "selected_barcode": "barcode01"},
    ),
    "dorado_duplex": (
        DoradoDuplexNode,
        {
            "pod5_dir": "/data/pod5",
            "model": "/models/simplex",
            "stereo_model": "/models/stereo",
            "device": "cpu",
        },
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("node_id", sorted(DORADO_NODES))
async def test_dorado_provisioning_leaves_the_loop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    node_id: str,
) -> None:
    node_class, inputs = DORADO_NODES[node_id]
    module = f"bionodulo.nodes.builtin.long_read_family.{node_id}"

    def slow_env(*_args: object, **_kwargs: object) -> dict[str, str]:
        time.sleep(BLOCKING_SECONDS)
        return {"PATH": "/vendor/bin"}

    async def fake_run(*_args: object, **_kwargs: object) -> dict[str, Any]:
        return {"returncode": 0, "stdout": "", "stderr": ""}

    # The node modules bind both names at import, so the module's own name is
    # the one a run() reaches.
    monkeypatch.setattr(f"{module}.env_with_binary", slow_env)
    monkeypatch.setattr(f"{module}.run_direct_argv", fake_run)

    async with _Watchdog() as watchdog:
        # The stand-in writes none of the native files, so the node refuses what
        # it got; the watchdog is what this case is about.
        with pytest.raises(RuntimeError):
            await node_class().run(context=_Context(tmp_path), output_dir=tmp_path, **inputs)

    assert watchdog.ticks >= 2


@pytest.mark.asyncio
async def test_http_request_name_lookup_leaves_the_loop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import bionodulo.core.netguard as netguard

    blocking_calls: list[str] = []
    async_calls: list[str] = []

    def slow_guard(url: str, **_kwargs: object) -> None:
        blocking_calls.append(url)
        time.sleep(BLOCKING_SECONDS)

    async def slow_guard_async(url: str, **_kwargs: object) -> None:
        async_calls.append(url)
        await asyncio.sleep(BLOCKING_SECONDS)

    monkeypatch.setattr(netguard, "assert_safe_url", slow_guard)
    monkeypatch.setattr(netguard, "assert_safe_url_async", slow_guard_async)

    async def fail_request(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("no request is made in this case")

    monkeypatch.setattr(
        "bionodulo.nodes.builtin.http_request_family.http_request._request",
        fail_request,
    )

    async with _Watchdog() as watchdog:
        with pytest.raises(RuntimeError):
            await HTTPRequestNode().run(
                context=_Context(tmp_path),
                output_dir=str(tmp_path),
                url="https://example.invalid/data",
                method="GET",
            )

    assert watchdog.ticks >= 2
    assert async_calls == ["https://example.invalid/data"]
    assert blocking_calls == []


def test_http_request_still_refuses_a_private_address(tmp_path: Path) -> None:
    """The guard's own rules are untouched: a loopback URL is still refused."""

    async def attempt() -> None:
        await HTTPRequestNode().run(
            context=_Context(tmp_path),
            output_dir=str(tmp_path),
            url="http://127.0.0.1:8080/secrets",
            method="GET",
        )

    with pytest.raises(ValueError, match="non-public address"):
        asyncio.run(attempt())
