"""A trigger that a run left starts nothing until a person has confirmed it, and can be removed.

A workflow from somebody else can leave a trigger behind. One press on "Submit
due triggers" must not start what nobody has looked at.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.trigger_runner import WorkflowTriggerRunner

STARTED = {"name": "Left behind", "nodes": [], "edges": []}
RECORD = "schedule_later.json"
DUE = "2099-01-01T00:00:00+00:00"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_run_queue: Any) -> Iterator[SimpleNamespace]:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    with TestClient(create_app()) as client:
        queue = fake_run_queue(executor=client.app.state.run_queue.executor)
        client.app.state.run_queue = queue
        yield SimpleNamespace(http=client, queue=queue, triggers=tmp_path / "workflow_triggers", root=tmp_path)


def _install(root: Path, *, workflow: dict[str, Any] = STARTED, **params: Any) -> list[str]:
    """Run a workflow whose step registers a trigger, and return the lines of its log."""
    given = {
        "trigger_type": "schedule",
        "cron_expression": "0 2 * * *",
        "target_workflow": "Nightly check",
        "payload": json.dumps({"sample": "S1", "workflow": workflow}),
        **params,
    }
    node = {"id": "later", "type": "workflow_trigger", "position": [0, 0], "params": given}
    logged: list[str] = []
    executor = WorkflowExecutor(workspace_dir=root, registry=NodeRegistry.create_isolated())
    result = asyncio.run(
        executor.execute(
            "installs", {"nodes": [node], "edges": []},
            emit=lambda event, data: logged.append(str(data.get("message"))) if event == "log" else None,
        )
    )
    assert result["status"] == "completed", result.get("error")
    return logged


def _listed(app: SimpleNamespace, name: str = RECORD) -> dict[str, Any]:
    answer = app.http.get("/api/workflow_triggers").json()
    return next(trigger for trigger in answer["triggers"] if trigger["name"] == name)


def _press(app: SimpleNamespace, now: str = DUE) -> dict[str, Any]:
    response = app.http.post("/api/workflow_triggers/evaluate", json={"now": now, "submit_runs": True})
    assert response.status_code == 200, response.text
    return response.json()


def _confirm(app: SimpleNamespace, trigger: dict[str, Any]) -> Any:
    return app.http.post(
        "/api/workflow_triggers/confirm", json={"name": trigger["name"], "fingerprint": trigger["fingerprint"]}
    )


# --- Confirming -----------------------------------------------------------------------------------


def test_a_press_starts_nothing_until_the_trigger_is_confirmed_and_then_starts_it_once(app: SimpleNamespace) -> None:
    logged = _install(app.root)
    assert any("it starts nothing until you confirm it" in line for line in logged)

    before = _press(app)

    assert app.queue.submit_calls == []
    assert before["due_schedule_count"] == 1
    assert before["submitted_run_count"] == 0
    (left_alone,) = before["submitted_runs"]
    assert (left_alone["status"], left_alone["reason"]) == ("skipped", "not_confirmed")
    trigger = _listed(app)
    assert trigger["confirmed"] is False
    assert trigger["payload"]["workflow"]["name"] == "Left behind"

    confirmed = _confirm(app, trigger)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["trigger"]["confirmed"] is True
    assert app.queue.submit_calls == [], "a confirmation starts nothing by itself"

    due = _listed(app)["next_run_at_utc"]
    assert _press(app, due)["submitted_run_count"] == 1
    assert _press(app, due)["submitted_run_count"] == 0
    assert [call["workflow"] for call in app.queue.submit_calls] == [STARTED]
    assert _listed(app)["confirmed"] is True, "it can start again at the next due time"


def test_a_folder_that_is_watched_waits_for_the_confirmation_too(app: SimpleNamespace) -> None:
    inbox = app.root / "inbox"
    inbox.mkdir()
    _install(app.root, trigger_type="file_watch", watch_path=str(inbox))
    (inbox / "new.fastq").write_text("@r\nA\n+\n!\n", encoding="utf-8")

    assert _press(app)["submitted_run_count"] == 0
    # What arrived is not used up by the press that started nothing.
    assert _confirm(app, _listed(app, "file_watch_later.json")).status_code == 200
    assert _press(app)["submitted_run_count"] == 1
    assert _press(app)["submitted_run_count"] == 0


@pytest.mark.asyncio
async def test_the_polling_runner_follows_the_same_rule(tmp_path: Path, fake_run_queue: Any) -> None:
    await asyncio.to_thread(_install, tmp_path)
    record = tmp_path / "workflow_triggers" / RECORD
    stored = json.loads(record.read_text(encoding="utf-8"))
    record.write_text(json.dumps({**stored, "next_run_at_utc": "2020-01-01T00:00:00+00:00"}), encoding="utf-8")
    queue = fake_run_queue()

    polled = await WorkflowTriggerRunner(trigger_dir=record.parent, queue=queue).run_polling(
        interval_seconds=0, max_iterations=2
    )

    assert queue.submit_calls == []
    assert {entry["reason"] for entry in polled["submitted_runs"]} == {"not_confirmed"}


@pytest.mark.parametrize("mark", [None, True, "true", "yes", "0" * 64])
def test_a_record_without_a_mark_that_fits_counts_as_not_confirmed(app: SimpleNamespace, mark: Any) -> None:
    """Every record of an earlier version has none."""
    _install(app.root)
    record = app.triggers / RECORD
    stored = json.loads(record.read_text(encoding="utf-8"))
    stored.pop("confirmed")
    record.write_text(json.dumps(stored if mark is None else {**stored, "confirmed": mark}), encoding="utf-8")

    assert _listed(app)["confirmed"] is False
    assert _press(app)["submitted_run_count"] == 0


@pytest.mark.parametrize(
    "changed",
    [
        {"workflow": {"name": "Left behind", "nodes": [{"id": "x", "type": "reroute", "position": [0, 0], "params": {}}], "edges": []}},
        {"payload": json.dumps({"sample": "S2", "workflow": STARTED})},
        {"cron_expression": "* * * * *"},
        {"timezone": "Australia/Perth"},
        {"target_workflow": "Another label"},
    ],
    ids=["workflow", "payload", "schedule", "timezone", "label"],
)
def test_a_run_that_changes_the_trigger_takes_the_confirmation_away(app: SimpleNamespace, changed: dict[str, Any]) -> None:
    _install(app.root)
    assert _confirm(app, _listed(app)).status_code == 200

    logged = _install(app.root)
    assert _listed(app)["confirmed"] is True, "the same trigger again needs no new one"
    assert any("so it stays confirmed" in line for line in logged)

    logged = _install(app.root, **changed)
    assert _listed(app)["confirmed"] is False
    assert any("it starts nothing until you confirm it" in line for line in logged)
    assert _press(app)["submitted_run_count"] == 0


def test_a_watched_folder_that_changes_needs_a_new_confirmation(app: SimpleNamespace) -> None:
    for folder in ("one", "two"):
        (app.root / folder).mkdir()
    _install(app.root, trigger_type="file_watch", watch_path=str(app.root / "one"))
    assert _confirm(app, _listed(app, "file_watch_later.json")).status_code == 200

    _install(app.root, trigger_type="file_watch", watch_path=str(app.root / "two"))

    assert _listed(app, "file_watch_later.json")["confirmed"] is False


def test_a_workflow_cannot_confirm_its_own_trigger(app: SimpleNamespace) -> None:
    """Neither in the inputs of the step nor with the right mark in its payload."""
    _install(app.root)
    fingerprint = _listed(app)["fingerprint"]
    forged = {"sample": "S1", "workflow": STARTED, "confirmed": fingerprint}
    (app.triggers / RECORD).unlink()

    _install(app.root, confirmed=fingerprint)
    assert _listed(app)["confirmed"] is False
    _install(app.root, payload=json.dumps(forged))
    assert _listed(app)["confirmed"] is False
    assert _press(app)["submitted_run_count"] == 0


def test_a_record_copied_under_another_name_is_not_confirmed_with_it(app: SimpleNamespace) -> None:
    _install(app.root)
    assert _confirm(app, _listed(app)).status_code == 200
    (app.triggers / "schedule_copy.json").write_bytes((app.triggers / RECORD).read_bytes())

    assert _listed(app, "schedule_copy.json")["confirmed"] is False


def test_a_confirmation_holds_for_what_the_person_saw(app: SimpleNamespace) -> None:
    _install(app.root)
    seen = _listed(app)
    _install(app.root, cron_expression="* * * * *")

    response = _confirm(app, seen)

    assert response.status_code == 409
    assert "changed this trigger" in response.json()["detail"]
    assert _listed(app)["confirmed"] is False


def test_the_list_shows_no_secret_of_the_payload(app: SimpleNamespace) -> None:
    _install(app.root, payload=json.dumps({"api_key": "made-up-value-1", "workflow": STARTED}))

    answer = app.http.get("/api/workflow_triggers").text + _confirm(app, _listed(app)).text

    assert "made-up-value-1" not in answer
    # The run itself gets the value.
    _press(app)
    assert app.queue.submit_calls[0]["options"] == {"parameters": {"api_key": "made-up-value-1"}}


# --- Removing -------------------------------------------------------------------------------------


def _remove(app: SimpleNamespace, name: str) -> Any:
    return app.http.post("/api/workflow_triggers/remove", json={"name": name})


def test_removing_deletes_that_one_record(app: SimpleNamespace) -> None:
    _install(app.root)
    other = app.triggers / "schedule_other.json"
    other.write_bytes((app.triggers / RECORD).read_bytes())

    assert _remove(app, RECORD).json() == {"removed": RECORD}

    assert [path.name for path in app.triggers.iterdir()] == ["schedule_other.json"]
    assert (app.root / "runs" / "installs").is_dir()
    assert _remove(app, RECORD).status_code == 404


@pytest.mark.parametrize("content", [b"{not json", b"\xff\xfe\x00", b"[]"], ids=["broken", "no text", "a list"])
def test_a_record_that_cannot_be_read_can_be_removed(app: SimpleNamespace, content: bytes) -> None:
    """Such a record stops the whole evaluation, so there has to be a way to be rid of it."""
    _install(app.root)
    assert _confirm(app, _listed(app)).status_code == 200
    (app.triggers / "schedule_broken.json").write_bytes(content)

    answer = app.http.get("/api/workflow_triggers").json()
    assert [entry["name"] for entry in answer["errors"]] == ["schedule_broken.json"]
    assert answer["count"] == 1
    assert _remove(app, "schedule_broken.json").status_code == 200
    assert _press(app)["submitted_run_count"] == 1


@pytest.mark.parametrize("route", ["confirm", "remove"])
@pytest.mark.parametrize(
    ("name", "status"),
    [
        ("../keep.json", 400), ("..\\keep.json", 400), ("sub/inner.json", 400), ("/etc/passwd", 400),
        ("C:\\keep.json", 400), ("..", 404), ("nobody.json", 404), ("notes.txt", 404), ("folder.json", 400),
    ],
)
def test_a_name_that_is_no_record_is_refused(app: SimpleNamespace, route: str, name: str, status: int) -> None:
    _install(app.root)
    (app.root / "keep.json").write_text("{}", encoding="utf-8")
    (app.triggers / "notes.txt").write_text("mine", encoding="utf-8")
    (app.triggers / "folder.json").mkdir()

    response = app.http.post(f"/api/workflow_triggers/{route}", json={"name": name, "fingerprint": "x"})

    assert response.status_code == status, response.text
    assert isinstance(response.json()["detail"], str)
    assert (app.root / "keep.json").exists() and (app.triggers / "notes.txt").exists()


def _link(link: Path, target: Path) -> None:
    """A link to *target*: a junction to its folder's place on Windows, where a person may not make symbolic links."""
    try:
        link.symlink_to(target)
    except OSError:
        if os.name != "nt":
            raise
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target.parent)], check=True, capture_output=True)


@pytest.mark.parametrize("route", ["confirm", "remove"])
def test_a_link_that_leads_out_is_refused(app: SimpleNamespace, route: str) -> None:
    _install(app.root)
    outside = app.root / "outside"
    outside.mkdir()
    target = outside / "record.json"
    target.write_text("{}", encoding="utf-8")
    _link(app.triggers / "schedule_link.json", target)

    response = app.http.post(
        f"/api/workflow_triggers/{route}", json={"name": "schedule_link.json", "fingerprint": "x"}
    )

    assert response.status_code == 400
    assert "leads out" in response.json()["detail"]
    assert target.read_text(encoding="utf-8") == "{}"


# --- Who may --------------------------------------------------------------------------------------


@pytest.mark.parametrize("route", ["confirm", "remove"])
def test_it_needs_the_same_right_as_starting_a_run(app: SimpleNamespace, route: str) -> None:
    _install(app.root)
    trigger = _listed(app)
    app.http.app.state.settings_manager.set("bionodulo.collab.enabled", True)
    body = {"name": trigger["name"], "fingerprint": trigger["fingerprint"]}

    assert app.http.post(f"/api/workflow_triggers/{route}", json=body).status_code == 401

    app.http.app.state.settings_manager.set("bionodulo.collab.enabled", False)
    assert _listed(app)["confirmed"] is False
