"""What an MCP program reads of a run through the application: no password or key the application knows.

The MCP package asks for ``reader=program`` (mcp/tests/test_run_masking.py). A person's editor does not, and reads the log
as the step printed it.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RunStore
from tests.support.printing_step import (
    NESTED,
    OPTIONS,
    PARAMETER,
    PASSWORD,
    REGISTRY,
    RESUMED,
    SECRETS,
    STORED_KEY,
    VARIABLE,
    VARIABLE_KEY,
    nested_workflow,
    run_from_a_checkpoint,
    shows,
    workflow,
)

PROGRAM = {"reader": "program"}


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    monkeypatch.setenv(VARIABLE, VARIABLE_KEY)
    with TestClient(create_app()) as http:
        settings = http.app.state.settings
        settings.api_secrets["tool_key"] = STORED_KEY
        executor = WorkflowExecutor(
            workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=REGISTRY, settings=settings)
        queue = RunQueue(executor=executor, store=RunStore(tmp_path / "store.sqlite"))
        http.app.state.run_queue = queue
        http.portal.call(lambda: queue.submit(workflow(), run_id="r1", options=OPTIONS))
        http.portal.call(queue.drain)
        yield SimpleNamespace(http=http, queue=queue, root=tmp_path)
        http.portal.call(queue.shutdown)


def _get(app: SimpleNamespace, path: str, **params: Any) -> dict[str, Any]:
    answer = app.http.get(path, params=params)
    assert answer.status_code == 200, answer.text
    body: dict[str, Any] = answer.json()
    return body


def _messages(page: dict[str, Any]) -> list[str]:
    return [entry["message"] for entry in page["logs"]]


def test_a_person_reads_the_log_as_it_was_printed(app: SimpleNamespace) -> None:
    printed = (app.root / "runs" / "r1" / "say" / "stdout.log").read_text(encoding="utf-8").splitlines()

    lines = _messages(_get(app, "/api/runs/r1/logs"))

    at = lines.index("note is reads.fastq.gz")
    assert lines[at : at + len(printed)] == printed
    assert shows("\n".join(lines)) == list(SECRETS)


def test_a_program_reads_the_log_without_the_known_values(app: SimpleNamespace) -> None:
    page, given = _get(app, "/api/runs/r1/logs", **PROGRAM), _get(app, "/api/runs/r1/logs")

    assert shows(json.dumps(page, ensure_ascii=False)) == []
    assert [line for line in _messages(page) if shows(line)] == []
    assert {name: value for name, value in page.items() if name != "logs"} == {
        name: value for name, value in given.items() if name != "logs"}
    assert len(page["logs"]) == len(given["logs"])
    # Ordinary lines stay, each at its place, and so does what stands around a hidden value.
    for shown, printed in zip(_messages(page), _messages(given)):
        assert shown == printed or "***" in shown
    assert {"note is reads.fastq.gz", "plain *** end", "done"} <= set(_messages(page))


@pytest.mark.parametrize("limit", [1, 2, 3, 7])
def test_a_value_split_over_the_end_of_a_page_does_not_show(app: SimpleNamespace, limit: int) -> None:
    whole = _get(app, "/api/runs/r1/logs", **PROGRAM)
    lines: list[str] = []
    while len(lines) < whole["total"]:
        page = _get(app, "/api/runs/r1/logs", offset=len(lines), limit=limit, **PROGRAM)
        lines += _messages(page)

    assert shows("\n".join(lines)) == [] and not [line for line in lines if shows(line)]
    assert _get(app, "/api/runs/r1/logs", offset=whole["total"] + 5, **PROGRAM)["logs"] == []


@pytest.mark.parametrize("spelling", ["R1", "r1.", "R1..", "r1:"])
def test_another_spelling_of_the_run_shows_no_known_value(app: SimpleNamespace, spelling: str) -> None:
    """Windows and macOS open the folder of r1 under some of these."""
    answer = app.http.get(f"/api/runs/{spelling}/logs", params=PROGRAM)

    assert answer.status_code in {200, 400, 404}
    assert shows(json.dumps(answer.json(), ensure_ascii=False)) == []
    if answer.status_code == 200:
        assert "plain *** end" in _messages(answer.json())


def test_a_program_reads_the_run_and_the_lists_without_the_known_values(app: SimpleNamespace) -> None:
    person, run = _get(app, "/api/runs/r1"), _get(app, "/api/runs/r1", **PROGRAM)

    assert PARAMETER in json.dumps(person) and shows(json.dumps(run, ensure_ascii=False)) == []
    # The error is cut inside the password, so that no rule can recognise the rest. The engine leaves it out for everybody.
    assert [view["node_statuses"][0]["error"][-7:] for view in (person, run)] == ["and ***"] * 2
    assert "workflow" not in run and run["node_count"] == 1
    assert (run["status"], run["workflow_name"]) == ("failed", person["workflow_name"])
    for path in ("/api/history", "/api/queue"):
        assert shows(json.dumps(_get(app, path, **PROGRAM), ensure_ascii=False)) == [], path
    assert _get(app, "/api/history", **PROGRAM)["count"] == 1
    assert "refused *** and ***" in json.dumps(_get(app, "/api/history"))


def test_a_run_that_left_memory_is_read_the_same(app: SimpleNamespace) -> None:
    app.http.app.state.run_queue = RunQueue(executor=app.queue.executor, store=app.queue._store)

    assert shows("\n".join(_messages(_get(app, "/api/runs/r1/logs", **PROGRAM)))) == []


@pytest.mark.parametrize("where", NESTED)
def test_a_program_reads_no_password_of_a_workflow_that_a_step_runs(app: SimpleNamespace, where: str) -> None:
    """The queue has no record of such an inner run, and the run around it repeats its errors."""
    app.http.portal.call(lambda: app.queue.submit(nested_workflow(app.root, where), run_id="r2", options=OPTIONS))
    app.http.portal.call(app.queue.drain)
    assert sorted(folder.name for folder in (app.root / "runs").glob("r2*")) == ["r2", *NESTED[where]]
    # The run around it repeats the error without the password; the log of the step still holds it as it was printed.
    assert " and *** by host" in json.dumps(_get(app, "/api/runs/r2"))
    printed = "\n".join(_messages(_get(app, f"/api/runs/{NESTED[where][-1]}/logs")))
    assert f"plain {PASSWORD} end" in printed
    # Read back after a restart, the run is known the same.
    restarted = RunQueue(executor=app.queue.executor, store=app.queue._store)

    for queue in (app.queue, restarted):
        app.http.app.state.run_queue = queue
        for path in ("/api/runs/r2/logs", "/api/runs/r2", "/api/history", "/api/queue"):
            assert shows(json.dumps(_get(app, path, **PROGRAM), ensure_ascii=False)) == [], path
        printing = NESTED[where] if where == "a loop" else NESTED[where][-1:]
        for run_id in NESTED[where]:
            lines = _messages(_get(app, f"/api/runs/{run_id}/logs", **PROGRAM))
            assert [line for line in lines if shows(line)] == [] and shows("\n".join(lines)) == [], run_id
            assert ("plain *** end" in lines) is (run_id in printing)


@pytest.mark.parametrize("how", RESUMED)
def test_a_program_reads_no_password_of_the_run_whose_checkpoint_a_run_started_from(app: SimpleNamespace, how: str) -> None:
    """The restored step hands on what the earlier run printed."""
    run_id = app.http.portal.call(run_from_a_checkpoint, app.queue, app.root, how)
    person = _get(app, f"/api/runs/{run_id}")
    statuses = [status["status"] for status in person["node_statuses"]]
    assert (statuses[0], statuses[-1]) == ("resumed", "failed")
    assert shows(json.dumps(person["result"], ensure_ascii=False)) == [PASSWORD, PARAMETER]
    restarted = RunQueue(executor=app.queue.executor, store=app.queue._store)

    for queue in (app.queue, restarted):
        app.http.app.state.run_queue = queue
        for path in (f"/api/runs/{run_id}/logs", f"/api/runs/{run_id}", "/api/history", "/api/queue"):
            assert shows(json.dumps(_get(app, path, **PROGRAM), ensure_ascii=False)) == [], path
    assert "reached *** and *** by host" in json.dumps(_get(app, f"/api/runs/{run_id}/logs", **PROGRAM))


def test_no_known_value_is_written_down_on_its_way(app: SimpleNamespace, caplog: pytest.LogCaptureFixture) -> None:
    def times_on_disk() -> dict[str, int]:
        texts = [path.read_bytes() for path in app.root.rglob("*") if path.is_file()]
        return {secret: sum(text.count(secret.encode()) for text in texts) for secret in SECRETS}

    before = times_on_disk()
    assert all(before.values())  # the log the step wrote
    with caplog.at_level(logging.DEBUG):
        answers = [
            app.http.get(path, params=PROGRAM).content
            for path in ("/api/runs/r1/logs", "/api/runs/r1", "/api/history", "/api/queue")
        ]

    assert times_on_disk() == before
    assert [secret for secret in SECRETS for answer in answers if secret.encode() in answer] == []
    assert shows(caplog.text) == []


def test_an_unknown_reader_is_refused(app: SimpleNamespace) -> None:
    assert app.http.get("/api/runs/r1/logs", params={"reader": "robot"}).status_code == 422
