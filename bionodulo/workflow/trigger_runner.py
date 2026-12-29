"""Reusable workflow trigger evaluation and submission helpers."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bionodulo.core.credentials import redact_tree
from bionodulo.core.paths import new_run_id
from bionodulo.nodes.builtin.workflow_enhancement import WorkflowTriggerNode
from bionodulo.workflow.validation import validate_for_run


RunIdFactory = Callable[[dict[str, Any], dict[str, Any]], str]


class WorkflowTriggerRunner:
    """Poll workflow trigger records and optionally enqueue due workflows."""

    def __init__(
        self,
        *,
        trigger_dir: str | Path,
        queue: Any,
        run_id_factory: RunIdFactory | None = None,
    ) -> None:
        self.trigger_dir = Path(trigger_dir)
        self.queue = queue
        self.run_id_factory = run_id_factory or self._default_run_id

    async def evaluate(self, *, now: str | datetime | None = None, submit_runs: bool = False) -> dict[str, Any]:
        """Return due trigger state and optionally submit embedded workflows.

        A due trigger that nobody has confirmed is listed as skipped and left
        as it is, so it is still due when somebody confirms it.
        """
        due_schedule_triggers = WorkflowTriggerNode.due_schedule_triggers(self.trigger_dir, now=now)
        due_file_watch_triggers = WorkflowTriggerNode.due_file_watch_triggers(self.trigger_dir)
        submitted_runs: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        if submit_runs:
            for trigger in due_schedule_triggers:
                try:
                    submitted = await self.submit_due_trigger(trigger)
                    submitted_runs.append(submitted)
                except Exception as exc:  # noqa: BLE001 - one bad trigger must not abort evaluation
                    errors.append({
                        "kind": "submission",
                        "trigger_file": str(trigger.get("trigger_file", "")),
                        "error": str(exc),
                    })
                    continue
                if self._submission_acknowledges_trigger(submitted):
                    self._advance_schedule_after_submission_with_error_capture(trigger, submitted, errors)
            for trigger in due_file_watch_triggers:
                try:
                    submitted = await self.submit_due_trigger(trigger)
                    submitted_runs.append(submitted)
                except Exception as exc:  # noqa: BLE001 - one bad trigger must not abort evaluation
                    errors.append({
                        "kind": "submission",
                        "trigger_file": str(trigger.get("trigger_file", "")),
                        "error": str(exc),
                    })
                    continue
                if self._submission_acknowledges_trigger(submitted):
                    self._advance_file_watch_baseline_with_error_capture(trigger, errors)

        return {
            "trigger_dir": str(self.trigger_dir),
            "due_schedule_triggers": due_schedule_triggers,
            "due_schedule_count": len(due_schedule_triggers),
            "due_file_watch_triggers": due_file_watch_triggers,
            "due_file_watch_count": len(due_file_watch_triggers),
            "submitted_runs": submitted_runs,
            "submitted_run_count": sum(1 for item in submitted_runs if item.get("status") == "submitted"),
            "errors": errors,
        }

    async def run_polling(
        self,
        *,
        interval_seconds: float = 60.0,
        submit_runs: bool = True,
        stop_event: asyncio.Event | None = None,
        max_iterations: int | None = None,
    ) -> dict[str, Any]:
        """Evaluate trigger records repeatedly until stopped."""
        if max_iterations is not None and max_iterations < 0:
            raise ValueError("max_iterations must be non-negative")
        interval = max(0.0, float(interval_seconds))
        iterations = 0
        submitted_runs: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        last_evaluation: dict[str, Any] | None = None

        while max_iterations is None or iterations < max_iterations:
            if stop_event is not None and stop_event.is_set():
                break
            last_evaluation = await self.evaluate(submit_runs=submit_runs)
            iterations += 1
            submitted_runs.extend(last_evaluation.get("submitted_runs", []))
            errors.extend(last_evaluation.get("errors", []))
            if max_iterations is not None and iterations >= max_iterations:
                break
            if stop_event is not None and stop_event.is_set():
                break
            if stop_event is None:
                await asyncio.sleep(interval)
            else:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=interval)
                except asyncio.TimeoutError:
                    pass

        return {
            "trigger_dir": str(self.trigger_dir),
            "iterations": iterations,
            "last_evaluation": last_evaluation,
            "submitted_runs": submitted_runs,
            "submitted_run_count": sum(1 for item in submitted_runs if item.get("status") == "submitted"),
            "errors": errors,
        }

    @staticmethod
    def _submission_acknowledges_trigger(submission: dict[str, Any]) -> bool:
        return submission.get("status") == "submitted" or (
            submission.get("status") == "skipped" and submission.get("reason") == "already_submitted"
        )

    def _advance_file_watch_baseline_with_error_capture(
        self,
        trigger: dict[str, Any],
        errors: list[dict[str, str]],
    ) -> None:
        try:
            self._advance_file_watch_baseline(trigger)
        except Exception as exc:  # noqa: BLE001 - one bad trigger must not abort evaluation
            errors.append({
                "kind": "file_watch_baseline",
                "trigger_file": str(trigger.get("trigger_file", "")),
                "error": str(exc),
            })

    @staticmethod
    def _advance_schedule_after_submission_with_error_capture(
        trigger: dict[str, Any],
        submission: dict[str, Any],
        errors: list[dict[str, str]],
    ) -> None:
        try:
            WorkflowTriggerRunner._advance_schedule_after_submission(trigger, submission)
        except Exception as exc:  # noqa: BLE001 - one bad trigger must not abort evaluation
            errors.append({
                "kind": "schedule_advance",
                "trigger_file": str(trigger.get("trigger_file", "")),
                "error": str(exc),
            })

    @staticmethod
    def _advance_schedule_after_submission(trigger: dict[str, Any], submission: dict[str, Any]) -> None:
        trigger_file = str(trigger.get("trigger_file", ""))
        if not trigger_file:
            return
        due_marker = str(submission.get("due_at") or _trigger_due_marker(trigger))
        if not due_marker:
            raise ValueError("schedule trigger is missing next_run_at_utc")
        with WorkflowTriggerNode.RECORDS_LOCK:
            WorkflowTriggerRunner._advance_schedule_record(Path(trigger_file), trigger, due_marker)

    @staticmethod
    def _advance_schedule_record(trigger_file: Path, trigger: dict[str, Any], due_marker: str) -> None:
        persisted = read_trigger_record(trigger_file)
        if persisted.get("trigger_type") != "schedule":
            return

        cron_expression = str(persisted.get("cron_expression") or trigger.get("cron_expression") or "")
        timezone_name = str(persisted.get("timezone") or trigger.get("timezone") or "")
        if not cron_expression:
            raise ValueError("schedule trigger is missing cron_expression")
        if not timezone_name:
            raise ValueError("schedule trigger is missing timezone")
        try:
            zone = ZoneInfo(timezone_name)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unsupported timezone: {timezone_name}") from exc

        node = WorkflowTriggerNode()
        cron_fields, allowed = node._parse_cron_expression(cron_expression)
        submitted_due = WorkflowTriggerNode._coerce_utc_datetime(due_marker).astimezone(zone)
        next_run = node._next_cron_run(submitted_due, allowed)
        next_run_utc = next_run.astimezone(timezone.utc)
        persisted["cron_fields"] = cron_fields
        persisted["next_run_at"] = next_run.isoformat()
        persisted["next_run_at_utc"] = next_run_utc.isoformat()
        persisted["seconds_until_next_run"] = int((next_run_utc - datetime.now(timezone.utc)).total_seconds())
        persisted["last_advanced_at"] = datetime.now(timezone.utc).isoformat()
        _write_trigger_record(trigger_file, persisted)

    @staticmethod
    def _advance_file_watch_baseline(trigger: dict[str, Any]) -> None:
        trigger_file = str(trigger.get("trigger_file", ""))
        if not trigger_file:
            return
        path = Path(str(trigger.get("watch_path", "") or ""))
        with WorkflowTriggerNode.RECORDS_LOCK:
            persisted = read_trigger_record(Path(trigger_file))
            persisted["baseline_snapshot"] = WorkflowTriggerNode._file_watch_snapshot(path) if path.exists() else {}
            persisted["baseline_updated_at"] = datetime.now(timezone.utc).isoformat()
            _write_trigger_record(Path(trigger_file), persisted)

    async def submit_due_trigger(self, trigger: dict[str, Any]) -> dict[str, Any]:
        """Submit one due trigger to the queue, idempotent for the same due marker.

        One that no person has confirmed as it is now starts nothing: a run may
        have left it, also one of a workflow that somebody else wrote.

        The embedded workflow passes the check of ``POST /api/runs`` first, with
        the engine of the queue. One it refuses is reported as skipped with the
        reasons and is not marked submitted, so it stays due.
        """
        trigger_file = str(trigger.get("trigger_file", ""))
        due_marker = _trigger_due_marker(trigger)
        if not WorkflowTriggerNode.is_confirmed(Path(trigger_file).name, trigger):
            return {
                "trigger_file": trigger_file,
                "target_workflow": str(trigger.get("target_workflow") or ""),
                "status": "skipped",
                "reason": "not_confirmed",
                "due_at": due_marker,
            }
        if due_marker and trigger.get("last_submitted_due_at") == due_marker:
            return {
                "trigger_file": trigger_file,
                "status": "skipped",
                "reason": "already_submitted",
                "due_at": due_marker,
            }

        workflow = _embedded_trigger_workflow(trigger)
        if workflow is None:
            return {
                "trigger_file": trigger_file,
                "status": "skipped",
                "reason": "missing_embedded_workflow",
                "due_at": due_marker,
            }

        payload = trigger.get("payload") if isinstance(trigger.get("payload"), dict) else {}
        parameters = {
            key: value
            for key, value in payload.items()
            if key != "workflow"
        }
        options: dict[str, Any] = {"parameters": parameters} if parameters else {}
        executor = getattr(self.queue, "executor", None)
        # Validation may import node modules: keep it off the event loop.
        refusal = await asyncio.to_thread(
            validate_for_run,
            workflow,
            getattr(executor, "registry", None),
            check_semantics=getattr(executor, "check_semantics", None),
            options=options,
        )
        if refusal is not None:
            return {
                "trigger_file": trigger_file,
                "status": "skipped",
                "reason": "invalid_workflow",
                "due_at": due_marker,
                "errors": refusal.reasons(),
            }
        run_id = self.run_id_factory(workflow, trigger)
        redacted_parameters = redact_tree(parameters)
        metadata = {
            "trigger_type": trigger.get("trigger_type", ""),
            "target_workflow": trigger.get("target_workflow", ""),
            "trigger_file": trigger_file,
            "due_at": due_marker,
            "payload": redacted_parameters,
        }
        await self.queue.submit(
            workflow=workflow,
            run_id=run_id,
            options=options,
            metadata=metadata,
        )

        if trigger_file:
            self._persist_submission(Path(trigger_file), due_marker, run_id)

        return {
            "trigger_file": trigger_file,
            "status": "submitted",
            "run_id": run_id,
            "due_at": due_marker,
        }

    @staticmethod
    def _persist_submission(trigger_file: Path, due_marker: str, run_id: str) -> None:
        with WorkflowTriggerNode.RECORDS_LOCK:
            try:
                persisted = read_trigger_record(trigger_file)
            except (OSError, ValueError):  # Removed or damaged since: the run is in the queue all the same.
                return
            submitted_ids = persisted.get("submitted_run_ids", [])
            if not isinstance(submitted_ids, list):
                submitted_ids = []
            persisted["submitted_run_ids"] = [*submitted_ids, run_id]
            persisted["last_submitted_due_at"] = due_marker
            persisted["last_submitted_run_id"] = run_id
            persisted["last_submitted_at"] = datetime.now(timezone.utc).isoformat()
            _write_trigger_record(trigger_file, persisted)

    @staticmethod
    def _default_run_id(workflow: dict[str, Any], trigger: dict[str, Any]) -> str:
        return new_run_id(str(workflow.get("name") or trigger.get("target_workflow") or "triggered_workflow"))


class TriggerChangedError(ValueError):
    """The record is not the one the person looked at."""


def shown_trigger(record: dict[str, Any]) -> dict[str, Any]:
    """*record* as the panel gets it: without secrets, by its *name*, and whether it is *confirmed* as it is now.

    *fingerprint* goes back with a confirmation, so that it holds for what was shown.
    """
    name = Path(str(record.get("trigger_file", ""))).name
    return {
        **redact_tree(record),
        "name": name,
        "confirmed": WorkflowTriggerNode.is_confirmed(name, record),
        "fingerprint": WorkflowTriggerNode.fingerprint(name, record),
    }


def confirm_trigger(trigger_file: Path, fingerprint: str) -> dict[str, Any]:
    """Confirm the record *trigger_file* if it still is the one of *fingerprint*, and return it."""
    with WorkflowTriggerNode.RECORDS_LOCK:
        record = read_trigger_record(trigger_file)
        if fingerprint != WorkflowTriggerNode.fingerprint(trigger_file.name, record):
            raise TriggerChangedError("A run has changed this trigger since the list was read. Look at it again.")
        record["confirmed"] = fingerprint
        _write_trigger_record(trigger_file, record)
    return record


def remove_trigger(trigger_file: Path) -> None:
    """Delete the one record; the runs it started stay."""
    with WorkflowTriggerNode.RECORDS_LOCK:
        trigger_file.unlink()


def _write_trigger_record(path: Path, record: dict[str, Any]) -> None:
    path.write_text(json.dumps(record, indent=2, sort_keys=True, default=str), encoding="utf-8")


def read_trigger_record(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"workflow trigger file is not valid JSON: {path}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"workflow trigger file must contain a JSON object: {path}")
    data.setdefault("trigger_file", str(path))
    return data


def _trigger_due_marker(trigger: dict[str, Any]) -> str:
    if trigger.get("trigger_type") == "schedule":
        return str(trigger.get("next_run_at_utc", "") or trigger.get("next_run_at", "") or "")
    events = trigger.get("events", [])
    return json.dumps(events, sort_keys=True, default=str) if isinstance(events, list) else str(events)


def _embedded_trigger_workflow(trigger: dict[str, Any]) -> dict[str, Any] | None:
    workflow = trigger.get("workflow")
    if isinstance(workflow, dict):
        return workflow
    payload = trigger.get("payload")
    if isinstance(payload, dict) and isinstance(payload.get("workflow"), dict):
        return payload["workflow"]
    return None
