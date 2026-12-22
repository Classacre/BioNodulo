"""/ws: connected, then a snapshot of the run queue; a fresh snapshot after a lost backlog."""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient
from websockets.sync.client import connect

from bionodulo.api.websocket import websocket_router
from bionodulo.core.events import EventHub
from bionodulo.execution import events
from bionodulo.execution.queue import RunQueue


class _PausingExecutor:
    """Runs node "a", fails node "b", starts node "c", then waits to be released."""

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir
        self.paused = threading.Event()
        self.release = asyncio.Event()

    async def execute(self, *, emit: Any, **_: Any) -> dict[str, Any]:
        emit(events.NODE_START, {"node_id": "a", "node_type": "fastqc"})
        emit(events.NODE_COMPLETE, {"node_id": "a", "outputs": {}})
        emit(events.NODE_START, {"node_id": "b", "node_type": "bwa_mem"})
        emit(events.NODE_ERROR, {"node_id": "b", "error": "Execution failed for b: index missing"})
        emit(events.NODE_START, {"node_id": "c", "node_type": "samtools_sort"})
        # A node inside a subgraph may reuse an outer id; it is not the outer node.
        emit(events.NODE_COMPLETE, {"node_id": "c", "subgraph_path": ["sub"], "outputs": {}})
        self.paused.set()
        await self.release.wait()
        return {"status": "completed"}


def _app(queue: RunQueue | None, hub: EventHub) -> FastAPI:
    app = FastAPI()
    app.include_router(websocket_router)
    app.state.event_hub = hub
    app.state.run_queue = queue
    app.state.settings_manager = None
    return app


def test_snapshot_follows_connected_and_lists_a_running_run_with_node_statuses(tmp_path: Path) -> None:
    hub = EventHub()
    executor = _PausingExecutor(tmp_path)
    queue = RunQueue(executor=executor, emit=hub.publish)
    with TestClient(_app(queue, hub)) as client:
        workflow = {"id": "wf-1", "nodes": [{"id": "a"}, {"id": "b"}, {"id": "c"}], "edges": []}
        client.portal.call(lambda: queue.submit(workflow, run_id="r1", metadata={"client_session_id": "tab-7"}))
        client.portal.call(lambda: queue.submit(workflow, run_id="r2"))
        assert executor.paused.wait(10)
        try:
            with client.websocket_connect("/ws") as socket_:
                assert socket_.receive_json() == {"type": "connected", "data": {}}
                snapshot = socket_.receive_json()
        finally:
            client.portal.call(executor.release.set)
            client.portal.call(queue.shutdown)

    assert snapshot["type"] == "snapshot"
    assert snapshot["v"] == events.PROTOCOL_VERSION
    state = snapshot["data"]["queue"]
    assert [run["run_id"] for run in state["pending"]] == ["r2"]
    (running,) = state["running"]
    assert running["run_id"] == "r1"
    assert running["status"] == "running"
    assert running["workflow_id"] == "wf-1"
    assert running["client_session_id"] == "tab-7"
    assert running["node_statuses"] == [
        {"node_id": "a", "status": "completed", "type": "fastqc"},
        {"node_id": "b", "status": "failed", "type": "bwa_mem", "error": "Execution failed for b: index missing"},
        {"node_id": "c", "status": "running", "type": "samtools_sort"},
    ]


def test_snapshot_queue_is_null_without_a_run_queue_and_says_when_it_was_taken() -> None:
    hub = EventHub()
    before = datetime.now(timezone.utc)
    with TestClient(_app(None, hub)) as client, client.websocket_connect("/ws") as socket_:
        socket_.receive_json()
        snapshot = socket_.receive_json()
    taken_at = snapshot["data"].pop("timestamp")
    assert snapshot == {"type": "snapshot", "v": events.PROTOCOL_VERSION, "data": {"queue": None}}
    assert before <= datetime.fromisoformat(taken_at) <= datetime.now(timezone.utc)


def test_a_client_that_fell_behind_gets_a_fresh_snapshot(tmp_path: Path) -> None:
    hub = EventHub(queue_size=4)
    queue = RunQueue(executor=_PausingExecutor(tmp_path), emit=hub.publish)
    with TestClient(_app(queue, hub)) as client, client.websocket_connect("/ws") as socket_:
        assert socket_.receive_json()["type"] == "connected"
        assert socket_.receive_json()["type"] == "snapshot"

        def burst() -> None:
            # Published in one turn of the loop: the socket cannot send in between.
            for index in range(9):
                hub.publish(events.NODE_COMPLETE, {"run_id": "r", "node_id": f"n{index}"})
            hub.publish(events.QUEUE_FINISH, {"run_id": "r", "status": "completed"})

        client.portal.call(burst)
        received = [socket_.receive_json() for _ in range(4)]

    types = [message["type"] for message in received]
    assert types[0] == "snapshot"
    assert events.RESYNC not in types
    assert types.count("snapshot") == 1
    # What followed the last overflow arrives after the snapshot, the end of the run included.
    assert received[1:] == [
        {"type": events.NODE_COMPLETE, "data": {"run_id": "r", "node_id": "n7"}, "source": "",
         "event_id": received[1]["event_id"]},
        {"type": events.NODE_COMPLETE, "data": {"run_id": "r", "node_id": "n8"}, "source": "",
         "event_id": received[2]["event_id"]},
        {"type": events.QUEUE_FINISH, "data": {"run_id": "r", "status": "completed"}, "source": "",
         "event_id": received[3]["event_id"]},
    ]


def test_the_server_stops_promptly_after_a_client_closed_its_socket(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import server

    for name in ("BIONODULO_EDITOR_MODE", "BIONODULO_ALLOWED_HOSTS", "BIONODULO_CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path / "workspace"))
    app = server.create_app()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    uv = uvicorn.Server(uvicorn.Config(app, log_config=None, log_level="warning"))
    thread = threading.Thread(target=uv.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 30
        while not uv.started:
            assert time.monotonic() < deadline, "uvicorn did not start"
            time.sleep(0.05)
        with connect(f"ws://127.0.0.1:{port}/ws", open_timeout=10) as client:
            assert '"connected"' in str(client.recv(timeout=10))
            assert '"snapshot"' in str(client.recv(timeout=10))
        # The handler notices the close at once, not at its next keep-alive
        # ping 30 seconds later, so a graceful shutdown does not wait for it.
        uv.should_exit = True
        started = time.monotonic()
        thread.join(timeout=20)
        stopped_after = time.monotonic() - started
    finally:
        uv.should_exit = True
        uv.force_exit = True
        thread.join(timeout=30)
        sock.close()
    assert not thread.is_alive()
    assert stopped_after < 10
