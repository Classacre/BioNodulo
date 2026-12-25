"""Steps that wait: Sleep, Wait For, Delay/Wait and the loop control signal.

What they wait for (a time, a file, a URL), what they pass on when the wait
ends and what they do when it runs out of time.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from tests.support.builtin_registry import builtin_node_class

@pytest.mark.asyncio
async def test_sleep_waits_for_requested_seconds_and_passes_value(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    result = await builtin_node_class("sleep")().run(seconds=2.5, value="sample.bam")

    assert sleeps == [2.5]
    assert result["outputs"]["done"] is True
    assert result["outputs"]["value"] == "sample.bam"
    assert result["outputs"]["actual_wait_seconds"] >= 0.0

@pytest.mark.asyncio
async def test_wait_for_file_exists_triggers_without_sleep(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    marker = tmp_path / "finished.flag"
    marker.write_text("done\n", encoding="utf-8")

    result = await builtin_node_class("wait_for")().run(
        condition="file_exists",
        path=str(marker),
        timeout=1.0,
        value="next-step",
    )

    assert sleeps == []
    assert result["outputs"]["triggered"] is True
    assert result["outputs"]["value"] == "next-step"

@pytest.mark.asyncio
async def test_wait_for_timeout_can_pass_through(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    # The wait is measured with the clock, so the clock moves with the faked sleeps.
    module = sys.modules[builtin_node_class("wait_for").run.__module__]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: 100.0 + sum(sleeps)))

    result = await builtin_node_class("wait_for")().run(
        condition="file_exists",
        path=str(tmp_path / "missing.flag"),
        poll_interval=0.25,
        timeout=0.25,
        on_timeout="pass_through",
        value="fallback",
    )

    assert sleeps == [0.25]
    assert result["outputs"]["triggered"] is False
    assert result["outputs"]["value"] == "fallback"

@pytest.mark.asyncio
async def test_wait_for_times_out_with_a_poll_interval_of_zero(tmp_path: Path) -> None:
    node = builtin_node_class("wait_for")()

    result = await asyncio.wait_for(
        node.run(
            condition="file_exists",
            path=str(tmp_path / "never-written"),
            poll_interval=0,
            timeout=0.05,
            on_timeout="pass_through",
        ),
        timeout=20,
    )

    assert result["outputs"]["triggered"] is False

@pytest.mark.parametrize(
    ("node_id", "inputs", "limit"),
    [
        ("wait_for", {"condition": "file_exists"}, "timeout"),
        ("delay_wait", {"mode": "file_exists"}, "max_wait"),
        ("delay_wait", {"mode": "poll_url", "poll_url": "https://example.org/ready"}, "max_wait"),
    ],
)
@pytest.mark.asyncio
async def test_a_poll_interval_of_zero_still_pauses_between_two_looks(
    node_id: str, inputs: dict[str, Any], limit: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    node = builtin_node_class(node_id)()
    module = sys.modules[type(node).run.__module__]
    looks = 0
    pauses: list[float] = []

    def look(_path: Any = None) -> bool:
        nonlocal looks
        looks += 1
        return False

    async def look_at_url(_url: str) -> bool:
        return look()

    async def pause(seconds: float) -> None:
        pauses.append(seconds)
        assert len(pauses) <= 1000, "it asks without a pause"

    monkeypatch.setattr(asyncio, "sleep", pause)
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: sum(pauses)))
    monkeypatch.setattr(module, "Path", lambda _name: SimpleNamespace(exists=look))
    if node_id == "delay_wait":
        monkeypatch.setattr(type(node), "_url_available", staticmethod(look_at_url))
    where = {"path" if node_id == "wait_for" else "watch_path": str(tmp_path / "never-written")}

    result = await node.run(**inputs, **where, **{limit: 0.1}, poll_interval=0, on_timeout="pass_through")

    assert result["outputs"]["actual_wait_seconds"] >= 0.1
    assert min(pauses) >= 0.005
    # A tenth of a second, five milliseconds at a time, and the look before the first pause.
    assert 2 <= looks <= 22

@pytest.mark.asyncio
async def test_delay_wait_zero_delay_passes_value_through() -> None:
    node = builtin_node_class("delay_wait")()

    result = await node.run(mode="delay", delay_seconds=0, value="sample-ready")

    assert result["outputs"]["value"] == "sample-ready"
    assert result["outputs"]["condition_met"] is True
    assert result["outputs"]["actual_wait_seconds"] >= 0

@pytest.mark.asyncio
async def test_delay_wait_file_exists_succeeds_when_file_present(tmp_path: Path) -> None:
    node = builtin_node_class("delay_wait")()
    marker = tmp_path / "done.txt"
    marker.write_text("ok", encoding="utf-8")

    result = await node.run(
        mode="file_exists",
        watch_path=str(marker),
        poll_interval=0.01,
        max_wait=0.1,
        value=str(marker),
    )

    assert result["outputs"]["value"] == str(marker)
    assert result["outputs"]["condition_met"] is True

@pytest.mark.asyncio
async def test_delay_wait_timeout_can_pass_through(tmp_path: Path) -> None:
    node = builtin_node_class("delay_wait")()

    result = await node.run(
        mode="file_exists",
        watch_path=str(tmp_path / "missing.done"),
        poll_interval=0.01,
        max_wait=0.02,
        on_timeout="pass_through",
        value="continue",
    )

    assert result["outputs"]["value"] == "continue"
    assert result["outputs"]["condition_met"] is False
    assert result["outputs"]["actual_wait_seconds"] >= 0

@pytest.mark.asyncio
async def test_delay_wait_timeout_raises_by_default(tmp_path: Path) -> None:
    node = builtin_node_class("delay_wait")()

    with pytest.raises(RuntimeError, match="Delay / Wait timed out"):
        await node.run(
            mode="file_exists",
            watch_path=str(tmp_path / "missing.done"),
            poll_interval=0.01,
            max_wait=0.02,
            on_timeout="error",
        )

@pytest.mark.asyncio
async def test_delay_wait_poll_url_uses_shared_http_client(monkeypatch: pytest.MonkeyPatch) -> None:
    node = builtin_node_class("delay_wait")()
    from bionodulo.nodes.builtin.flow_control_family import adapter as module

    calls: list[dict[str, Any]] = []

    class FakeClient:
        async def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
            calls.append({"method": method, "url": url, **kwargs})
            request = httpx.Request(method, url)
            return httpx.Response(204, request=request)

    monkeypatch.setattr(module, "APIHttpClient", FakeClient)

    result = await node.run(
        mode="poll_url",
        poll_url="https://example.org/ready",
        poll_interval=0,
        max_wait=0.1,
        value="ready",
    )

    assert result["outputs"]["value"] == "ready"
    assert result["outputs"]["condition_met"] is True
    assert calls == [
        {
            "method": "GET",
            "url": "https://example.org/ready",
            "timeout": 2.0,
            "retries": 1,
            "cache_ttl": None,
        }
    ]

@pytest.mark.asyncio
async def test_delay_wait_poll_url_sends_the_query_of_the_url(monkeypatch: pytest.MonkeyPatch) -> None:
    from bionodulo.nodes.builtin.api.http import APIHttpClient
    from bionodulo.nodes.builtin.flow_control_family import adapter as module

    sent: list[str] = []

    async def fake_send(**kwargs: Any) -> httpx.Response:
        request = httpx.Request(kwargs["method"], kwargs["url"], params=kwargs["params"])
        sent.append(str(request.url))
        return httpx.Response(204, request=request)

    class RecordingClient(APIHttpClient):
        def __init__(self) -> None:
            super().__init__(send=fake_send)

    monkeypatch.setattr(module, "APIHttpClient", RecordingClient)
    node_class = builtin_node_class("delay_wait")

    result = await node_class().run(mode="poll_url", poll_url="https://example.org/ready?job=7", max_wait=0.1)

    assert result["outputs"]["condition_met"] is True
    assert sent == ["https://example.org/ready?job=7"]
    # A result made while the query was dropped must not come from the cache.
    assert node_class.CACHE_VERSION == "1.0.0-urlquery"

@pytest.mark.asyncio
async def test_break_continue_emits_triggered_loop_control_signal() -> None:
    node = builtin_node_class("break_continue")()

    result = await node.run(action="break", condition=True, value="sample-3", reason="QC failed")

    assert result["outputs"] == {
        "signal": "break",
        "value": "sample-3",
        "triggered": True,
        "reason": "QC failed",
    }
    assert result["flow_control"] == {
        "type": "break_continue",
        "action": "break",
        "triggered": True,
        "reason": "QC failed",
    }

@pytest.mark.asyncio
async def test_break_continue_condition_false_emits_noop_signal() -> None:
    node = builtin_node_class("break_continue")()

    result = await node.run(action="continue", condition=False, value="sample-3")

    assert result["outputs"] == {
        "signal": "none",
        "value": "sample-3",
        "triggered": False,
        "reason": "",
    }
    assert result["flow_control"] == {
        "type": "break_continue",
        "action": "none",
        "triggered": False,
        "reason": "",
    }
