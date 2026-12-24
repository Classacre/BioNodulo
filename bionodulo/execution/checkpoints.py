"""Read side of the checkpoint manifest.

Checkpoint nodes write ``<workspace>/checkpoints/checkpoint_manifest.json``
(the writer lives with the node). The run queue, to resume a failed or
interrupted run, and the checkpoint API read it through this class only.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

MANIFEST_NAME = "checkpoint_manifest.json"

# The writer replaces the manifest as a whole. Windows refuses to open it at
# that moment, so a refused read is repeated for this long before it counts.
_READ_AGAIN_FOR_SECONDS = 0.5
_READ_AGAIN_EVERY_SECONDS = 0.02


def _run_node_key(run_id: str, node_id: str) -> str:
    return f"{run_id}:{node_id}"


class CheckpointManifest:
    """The checkpoint manifest of one workspace."""

    def __init__(self, workspace: str | Path) -> None:
        self.path = Path(workspace) / "checkpoints" / MANIFEST_NAME

    def load(self) -> dict[str, Any]:
        """The manifest with its four sections present; empty when there is none.

        Raises ValueError when the file is not a JSON object.
        """
        try:
            manifest = json.loads(self._read())
        except FileNotFoundError:
            return {"version": "1.0", "checkpoints": {}, "latest_by_name": {}, "latest_by_run_node": {}}
        except json.JSONDecodeError as exc:
            raise ValueError(f"checkpoint manifest is not valid JSON: {self.path}") from exc
        if not isinstance(manifest, dict):
            raise ValueError(f"checkpoint manifest must be a JSON object: {self.path}")
        manifest.setdefault("version", "1.0")
        manifest.setdefault("checkpoints", {})
        manifest.setdefault("latest_by_name", {})
        manifest.setdefault("latest_by_run_node", {})
        return manifest

    def _read(self) -> str:
        give_up_at = time.monotonic() + _READ_AGAIN_FOR_SECONDS
        while True:
            try:
                return self.path.read_text(encoding="utf-8")
            except PermissionError:
                if time.monotonic() >= give_up_at:
                    raise
            time.sleep(_READ_AGAIN_EVERY_SECONDS)

    def resolve(self, run_id: str = "", node_id: str = "", checkpoint_name: str = "") -> dict[str, Any]:
        """The newest checkpoint of a run's node, else of a checkpoint name; {} when none.

        Raises ValueError when the manifest cannot be read.
        """
        manifest = self.load()
        lookups = []
        if run_id or node_id:
            lookups.append((manifest["latest_by_run_node"], _run_node_key(run_id, node_id)))
        if checkpoint_name:
            lookups.append((manifest["latest_by_name"], checkpoint_name))
        for section, key in lookups:
            entry = section.get(key) if isinstance(section, dict) else None
            if isinstance(entry, dict) and entry:
                return dict(entry)
        return {}

    def for_run(self, run_id: str) -> list[dict[str, Any]]:
        """The newest checkpoint of each node of *run_id* that wrote one, newest first.

        An unreadable manifest counts as having none: resuming is a bonus, and
        the run is still retried or kept as interrupted without it.
        """
        try:
            latest_by_run_node = self.load()["latest_by_run_node"]
        except (OSError, ValueError):
            return []
        if not isinstance(latest_by_run_node, dict):
            return []
        entries = [
            dict(entry)
            for key, entry in latest_by_run_node.items()
            if isinstance(key, str)
            and key.startswith(f"{run_id}:")
            and isinstance(entry, dict)
            and str(entry.get("checkpoint_path", "") or "")
        ]
        entries.sort(key=lambda entry: float(entry.get("timestamp", 0.0) or 0.0), reverse=True)
        return entries

    def latest_for_run(self, run_id: str) -> dict[str, Any] | None:
        """The newest checkpoint any node of *run_id* wrote, or None."""
        return next(iter(self.for_run(run_id)), None)
