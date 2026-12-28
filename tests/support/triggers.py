"""Workflow triggers that a person has confirmed, for tests of what happens after that."""

from __future__ import annotations

import json
from pathlib import Path

from bionodulo.nodes.builtin.workflow_enhancement import WorkflowTriggerNode
from bionodulo.workflow.trigger_runner import confirm_trigger


def confirmed(trigger_file: Path) -> Path:
    """Confirm the record as it is, the way the panel does."""
    record = json.loads(trigger_file.read_text(encoding="utf-8"))
    confirm_trigger(trigger_file, WorkflowTriggerNode.fingerprint(trigger_file.name, record))
    return trigger_file
