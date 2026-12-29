"""What a run leaves behind: step folders, previews, artifacts, metadata and durable events."""

from __future__ import annotations

import json
import logging
import math
import os
import re
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from bionodulo.core.credentials import (
    redact_secret_text,
    redact_tree,
)
from bionodulo.core.paths import lies_in_run, plain_name_problem, printable_name
from bionodulo.execution import head_preview as head_preview_mod
from bionodulo.execution.engine.context import ExecutionContext

logger = logging.getLogger(__name__)


PREVIEWABLE_EXTENSIONS = frozenset({
    ".html", ".htm", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".json", ".csv", ".tsv",
})


# Bounds of the per-node output summary kept in run_metadata.json, which must
# stay small enough to read back for every run in the history. A summary is a
# hint of what a node produced, not a copy of it, so a string is cut short.
# Only the start of a long string is searched for secrets before the cut.
OUTPUT_SUMMARY_MAX_KEYS = 12


OUTPUT_SUMMARY_MAX_CHARS = 200


OUTPUT_SUMMARY_SCAN_CHARS = 2000


def record_run_event(run_store: Any, run_id: str, event_type: str, payload: dict[str, Any]) -> None:
    """Best-effort durable run-event persistence (no-op without a store)."""
    store = run_store
    if store is None:
        return
    try:
        store.append_event(run_id, event_type, payload)
    except Exception:
        logger.exception("Failed to persist run event %s for run %s", event_type, run_id)


def tag_subgraph_path(run_metadata: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    """Stamp a nested-execution event payload with its subgraph path."""
    path = run_metadata.get("subgraph_path") if isinstance(run_metadata, dict) else ""
    if not path:
        return payload
    return {**payload, "subgraph_path": path}


def output_summary(outputs: Any) -> dict[str, Any]:
    """Scalar outputs worth keeping in run_metadata.json, bounded in size.

    The file stays on disk and, for a cloud run, is uploaded with the run
    directory, so a string is masked by what it looks like as well as by
    the name of its port: a node can return a token under any name.
    """
    if not isinstance(outputs, dict):
        return {}
    summary: dict[str, Any] = {}
    for port, value in outputs.items():
        if len(summary) >= OUTPUT_SUMMARY_MAX_KEYS:
            break
        if isinstance(value, str):
            head = value[:OUTPUT_SUMMARY_SCAN_CHARS]
            if len(value) > len(head) and len(head.split()) > 1:
                # The window may end inside a token, and half a key is
                # not recognised as one: leave the cut token out.
                head = head.rsplit(None, 1)[0]
            summary[str(port)] = redact_secret_text(head)[:OUTPUT_SUMMARY_MAX_CHARS]
        elif value is None or isinstance(value, (bool, int)):
            summary[str(port)] = value
        elif isinstance(value, float) and math.isfinite(value):
            summary[str(port)] = value
    redacted: dict[str, Any] = redact_tree(summary)
    return redacted


def folder_name(node_id: str, number: int = 1) -> str:
    """The name of a step's folder, and of the second, third and so on where the ones before it may not be written to."""
    return node_id if number == 1 else f"{node_id}-run{number}"


def step_folder(root: Path, node_id: str, number: int = 1) -> Path:
    """The folder in *root* a step works in (:func:`folder_name`), or ValueError when it would not be one of its own.

    A workflow whose node ids are not plain names is refused before it
    runs (:func:`bionodulo.workflow.validation.node_id_errors`). This is
    the second line: a step's folder that resolves outside *root*, through
    a link an earlier step left in its place, is not used.
    """
    problem = plain_name_problem(node_id)
    if problem is not None:
        raise ValueError(
            f"Node '{printable_name(node_id)}' has an id that cannot be the name of its folder: {problem}"
        )
    folder = root / folder_name(node_id, number)
    resolved_root = root.resolve()
    resolved = folder.resolve()
    if resolved == resolved_root or not resolved.is_relative_to(resolved_root):
        raise ValueError(
            f"Node '{printable_name(node_id)}' cannot work in {folder}: the folder leads outside {root}"
        )
    return folder


# CreateDirectory refuses a path of this many characters or more unless long
# paths are enabled for the machine and the program.
WINDOWS_FOLDER_PATH_LIMIT = 248


def _on_windows() -> bool:
    return os.name == "nt"


def make_step_folder(root: Path, node_id: str, number: int = 1) -> Path:
    """Create the folder :func:`step_folder` names and return it, or raise ValueError that says why it cannot be.

    On Windows without long paths a workspace path plus a long node id can
    pass the limit for a folder; the system then answers with an error that
    names neither the node nor the limit.
    """
    folder = step_folder(root, node_id, number)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        length = len(str(folder.resolve()))
        if _on_windows() and length >= WINDOWS_FOLDER_PATH_LIMIT:
            raise ValueError(
                f"Node '{printable_name(node_id)}' cannot work in {folder}: the path is {length} characters long, "
                f"and Windows allows fewer than {WINDOWS_FOLDER_PATH_LIMIT} for a folder unless long paths are "
                "enabled. Use a workspace folder with a shorter path, or a shorter node id."
            ) from exc
        raise ValueError(f"Node '{printable_name(node_id)}' cannot work in {folder}: {exc}") from exc
    return folder


def started_by_record(ctx: ExecutionContext) -> dict[str, Any]:
    """Which step began a run, and when: what the run's own ``run_metadata.json`` keeps under ``started_by``.

    A Sub-Workflow step's run lies in a folder of its own beside the run the
    step belongs to. Whoever gathers what a run made follows this record from
    there to the step, and not the look of the folder's name: ``run_id`` is
    the run the step belongs to and ``folder`` the step's folder in it.
    """
    run_root = ctx.workspace_dir / "runs" / ctx.run_id
    folder = ctx.node_dir.relative_to(run_root).as_posix() if ctx.node_dir.is_relative_to(run_root) else ctx.node_id
    return {"run_id": ctx.run_id, "folder": folder, "at": time.time()}


# In the folder of a loop, Parallel For or Try/Catch node: the passes of its last attempt.
PASS_RECORD = "pass_record.jsonl"


class PassRecord:
    """The passes a loop, Parallel For or Try/Catch node made in its last attempt, and the folder of each step in them.

    A control node in a group that is tried again works in its old folder,
    and the second attempt can make fewer passes, or take other steps in
    them. What the first one left there stays, because a stored result may
    lead to it, so whoever walks through the passes needs to be told which
    ones count. The file gets one line when a pass begins and one when it
    ends, so a loop of thousands of passes never writes its record again.
    """

    def __init__(self, control_dir: Path) -> None:
        self._control_dir = control_dir
        self.begin()

    def begin(self) -> None:
        """Forget the passes of an earlier attempt."""
        self._write("w", "")

    def opened(self, folder: Path) -> None:
        """A pass that works in *folder* begins."""
        self._add(folder, {})

    def ended(self, folder: Path, steps: dict[str, str]) -> None:
        """The pass in *folder* is over: *steps* names the folder each step that ran in it worked in."""
        self._add(folder, {"steps": steps})

    def _add(self, folder: Path, details: dict[str, Any]) -> None:
        entry = {"pass": folder.relative_to(self._control_dir).as_posix(), **details}
        self._write("a", json.dumps(entry) + "\n")

    def _write(self, mode: str, text: str) -> None:
        try:
            with open(self._control_dir / PASS_RECORD, mode, encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        except OSError:
            logger.warning("The record of the passes in %s could not be written", self._control_dir, exc_info=True)


def recorded_passes(control_dir: Path) -> dict[str, dict[str, str] | None] | None:
    """The passes in the :class:`PassRecord` of *control_dir*, by their folder below it, in the order they began.

    Each comes with the folders of its steps by step id, or None while it is
    under way. None instead of a mapping where there is no record: the folder
    is not a control node's, or it is from before such records were written.
    """
    try:
        lines = (control_dir / PASS_RECORD).read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return None
    passes: dict[str, dict[str, str] | None] = {}
    for line in lines:
        try:
            entry = json.loads(line)
            folder, steps = str(entry["pass"]), entry.get("steps")
        except (ValueError, KeyError, TypeError, AttributeError):  # Cut off while it was written.
            continue
        passes[folder] = {str(step): str(place) for step, place in steps.items()} if isinstance(steps, dict) else None
    return passes


def collect_previews(
    ctx: ExecutionContext,
    result: dict[str, Any],
    node_class: type[Any] | None = None,
) -> list[dict[str, Any]]:
    """Collect previewable output files (HTML, images, JSON, etc.).

    In addition to natively-previewable outputs and any preview a node
    registered itself, generate a small truncated HEAD preview for the
    node's primary output when it has no visual preview yet — so every
    node (FASTA, VCF, GFF, logs, BAM, …) shows something on the canvas.
    """
    if not automatic_previews_enabled(node_class):
        return _in_its_pass(ctx, list(ctx._previews))

    all_previews = _file_previews(ctx.node_id, result.get("outputs", {})) + ctx._previews
    head_preview = maybe_head_preview(ctx, result, all_previews)
    if head_preview is not None:
        all_previews.append(head_preview)
    return _in_its_pass(ctx, all_previews)


def _in_its_pass(ctx: ExecutionContext, previews: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """*previews*, each with the pass of a loop or the branch the step ran in (``scoped_id``), where it ran in one.

    The run lists the previews of all passes in one list, under the same
    step. The editor shows every picture of one pass, and has to tell them
    from those of the pass before.
    """
    if "@" not in ctx.scoped_id:
        return previews
    return [{**preview, "scoped_id": ctx.scoped_id} for preview in previews]


def iter_output_paths(outputs: dict[str, Any]) -> Iterator[tuple[str, Path]]:
    """Every path a node's outputs name that exists, with its port, in output order.

    An output is a path or a list of them; anything else in it is not a file.
    """
    for port, value in outputs.items():
        for item in value if isinstance(value, (list, tuple)) else [value]:
            if isinstance(item, (str, Path)) and path_exists(Path(item)):
                yield str(port), Path(item)


def later_folder(root: Path, node_id: str, outputs: dict[str, Any], other_steps: Iterable[str]) -> str | None:
    """The name of the second or later folder (:func:`folder_name`) of a step in *root* that its *outputs* name files in.

    None when they lie in its first folder or somewhere else, and for a
    folder that belongs to one of *other_steps*, which can have such an id.
    """
    taken = {step_id.casefold() for step_id in other_steps}
    for _port, path in iter_output_paths(outputs):
        if not path.is_relative_to(root):
            continue
        name = next(iter(path.relative_to(root).parts), "")
        if re.fullmatch(re.escape(node_id) + r"-run\d+", name) and name.casefold() not in taken:
            return name
    return None


def _file_previews(node_id: str, outputs: dict[str, Any]) -> list[dict[str, Any]]:
    """One preview per output file that exists and that the preview route can show as it is."""
    return [
        {"path": str(path), "label": f"{node_id}/{port}", "node_id": node_id}
        for port, path in iter_output_paths(outputs)
        if path.suffix.lower() in PREVIEWABLE_EXTENSIONS
    ]


def output_previews(node_id: str, outputs: dict[str, Any], node_class: type[Any] | None) -> list[dict[str, Any]]:
    """The previews of a node whose outputs were replayed from the cache.

    Some HTML reports are directory bundles whose relative assets the
    single-file preview route cannot serve: a class that turns automatic
    previews off gets none here either.
    """
    return _file_previews(node_id, outputs) if automatic_previews_enabled(node_class) else []


def registered_previews(ctx: ExecutionContext) -> list[dict[str, Any]]:
    """What a node registered as its previews, in the form kept with its cached result."""
    return [{"path": str(preview["path"]), "label": str(preview["label"])} for preview in ctx._previews]


def replayed_previews(ctx: ExecutionContext, marker: dict[str, Any], node_class: type[Any] | None) -> list[dict[str, Any]]:
    """The previews of a node whose result is replayed from the cache.

    Its output files that can be shown as they are, as for a node that ran,
    and the previews the node registered when it did run: a plot or report
    it names itself is not one of its outputs, and without this a replayed
    node shows nothing. A registered preview whose file is gone is left out;
    the others are announced like the node announced them, also one that is an
    output as well: the editor forgot it when a subgraph around the node was
    tried again.
    """
    previews = output_previews(ctx.node_id, marker.get("outputs", {}), node_class)
    outputs = {preview["path"] for preview in previews}
    announced: set[str] = set()
    stored = marker.get("previews")
    for entry in stored if isinstance(stored, list) else ():
        path = entry.get("path") if isinstance(entry, dict) else None
        if not isinstance(path, str) or path in announced or not path_exists(Path(path)):
            continue
        announced.add(path)
        preview = {"path": path, "label": str(entry.get("label") or Path(path).name), "node_id": ctx.node_id}
        if path not in outputs:
            previews.append(preview)
        ctx.announce_preview(preview)
    return _in_its_pass(ctx, previews)


def automatic_previews_enabled(node_class: type[Any] | None) -> bool:
    """Return whether outputs may use automatic single-file previews.

    Nodes with bundle-aware outputs can set ``AUTO_PREVIEW = False``.
    Explicit previews registered through the execution context survive.
    """
    return getattr(node_class, "AUTO_PREVIEW", True) is not False


def maybe_head_preview(
    ctx: ExecutionContext,
    result: dict[str, Any],
    existing_previews: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Generate a truncated HEAD preview for the node's primary output.

    Skips when the node already has a visual preview (an HTML/image/SVG
    entry, including ones a node registered itself), or when no suitable
    primary output exists. Never raises.
    """
    try:
        # Already has a visual preview? Don't override charts, reports,
        # images, table/text previews, etc.
        for prev in existing_previews:
            prev_path = Path(str(prev.get("path", "")))
            if prev_path.suffix.lower() not in head_preview_mod.SKIP_EXTENSIONS:
                continue
            # An HTML/image/svg preview counts as a visual preview.
            if prev_path.suffix.lower() in {
                ".html", ".htm", ".png", ".jpg", ".jpeg",
                ".gif", ".svg", ".webp", ".bmp",
            }:
                return None

        # Pick the primary output deterministically: first existing output
        # file (by output-port order) that isn't already natively previewed.
        primary = next(
            (
                path
                for _port, path in iter_output_paths(result.get("outputs", {}))
                if path.is_file() and not head_preview_mod.should_skip_extension(path)
            ),
            None,
        )
        if primary is None:
            return None

        # Beside a file the step made. One it only handed on (a person's
        # input, another step's or an earlier run's result) gets nothing
        # new beside it: its preview goes into the step's own folder.
        beside = primary.parent if lies_in_run(primary.parent, ctx.node_dir) else ctx.node_dir
        out_dir = beside / "_head_preview"
        html_path = head_preview_mod.write_head_preview(primary, out_dir)
        if html_path is None:
            return None
        return {
            "path": str(html_path),
            "label": f"{ctx.node_id} (head)",
            "node_id": ctx.node_id,
        }
    except Exception:  # noqa: BLE001 — a preview must never fail a run
        logger.exception("auto head preview failed for node %s", ctx.node_id)
        return None


def collect_artifacts(
    run_id: str,
    nodes: dict[str, dict[str, Any]],
    node_results: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Collect all output artifact file paths from the run."""
    artifacts: list[dict[str, Any]] = []
    for node_id, result in node_results.items():
        if result.get("status") not in ("completed", "cached", "bypassed"):
            continue
        for port, path in iter_output_paths(result.get("outputs", {})):
            artifacts.append(
                {
                    "node_id": node_id,
                    "node_type": nodes.get(node_id, {}).get("type", "unknown"),
                    "port": port,
                    "path": str(path),
                    "size": path.stat().st_size,
                }
            )
    return artifacts


def path_exists(path: Path) -> bool:
    try:
        return path.exists()
    except OSError:
        return False


def write_metadata(
    workspace_dir: Path,
    run_id: str,
    metadata: dict[str, Any],
    meta_dir: Path | None = None,
) -> None:
    """Write run metadata JSON to the workspace.

    ``meta_dir`` relocates the file for nested subgraph executions, whose
    metadata lands beside their artifacts under the subgraph node's run
    directory instead of the top-level run directory.
    """
    target_dir = meta_dir if meta_dir is not None else workspace_dir / "runs" / run_id
    target_dir.mkdir(parents=True, exist_ok=True)
    meta_path = target_dir / "run_metadata.json"
    with open(meta_path, "w", encoding="utf-8") as fh:
        json.dump(metadata, fh, indent=2, ensure_ascii=True, default=str)
