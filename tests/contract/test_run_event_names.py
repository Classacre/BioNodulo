"""Every event name the engine publishes is a member of the contract's RunEventType."""

from __future__ import annotations

import re
from pathlib import Path

from bionodulo.contract.run_events import NodeScope, RunEventType, SocketMessageType
from bionodulo.execution import events

PACKAGE = Path(__file__).resolve().parents[2] / "bionodulo"
# emit("name", ...), self.emit("name", ...), and the executor's durable-only
# writes, record_run_event(run_store, run_id, "name", ...).
_LITERAL_EVENT = re.compile(
    r"\b(?:emit\(\s*|record_run_event\(\s*[A-Za-z_][\w.]*\s*,\s*[A-Za-z_][\w.]*\s*,\s*)\"(?P<name>[^\"]+)\""
)


def _literal_event_names() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        relative = path.relative_to(PACKAGE).as_posix()
        if relative.startswith("contract/"):
            continue
        for match in _LITERAL_EVENT.finditer(path.read_text(encoding="utf-8")):
            found.setdefault(match.group("name"), set()).add(relative)
    return found


def test_every_literal_event_name_is_in_the_contract() -> None:
    found = _literal_event_names()
    assert {"log", "install.log", "install.progress"} <= set(found), sorted(found)
    unknown = {name: sorted(where) for name, where in found.items() if name not in set(RunEventType)}
    assert not unknown, f"add these names to RunEventType in bionodulo/contract/run_events.py: {unknown}"


def test_the_executor_names_its_events_through_the_constants() -> None:
    written_out = {
        name: sorted(where)
        for name, where in _literal_event_names().items()
        if any(path == "execution/executor.py" or path.startswith("execution/engine/") for path in where)
    }
    assert not written_out, f"use the constants of bionodulo/execution/events.py: {written_out}"


def test_the_engine_constants_are_the_contract_names() -> None:
    constants = {
        name: value for name, value in vars(events).items()
        if name.isupper() and isinstance(value, str) and name != "RESYNC" and not name.startswith("SCOPE_")
    }
    contract = {member.name: member.value for member in (*RunEventType, *SocketMessageType)}
    assert constants == contract
    # RESYNC never leaves the process: /ws answers it with a snapshot.
    assert events.RESYNC not in contract.values()


def test_the_engine_scopes_are_the_contract_scopes() -> None:
    scopes = {
        name.removeprefix("SCOPE_"): value for name, value in vars(events).items() if name.startswith("SCOPE_")
    }
    assert scopes == {member.name: member.value for member in NodeScope}


def test_every_event_group_is_made_of_contract_names() -> None:
    names = set(RunEventType)
    for group in (events.RUN_TERMINAL_EVENTS, events.NODE_TERMINAL_EVENTS, events.DURABLE_EVENTS,
                  events.DROPPABLE_EVENTS, events.NODE_EVENTS):
        assert group <= names
    # Every event named for a node says where the node runs.
    assert events.NODE_EVENTS == {name for name in names if name.startswith("node_")}
