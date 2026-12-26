"""A subgraph node: its embedded workflow runs as a nested execution of the same run."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bionodulo.execution.engine.context import ExecutionContext
from bionodulo.execution.engine.env_prefix import WorkflowEnv
from bionodulo.execution.engine.inputs import gathered, list_input_ports
from bionodulo.execution.engine.made_from import FilledIn, digest, key_behind, together
from bionodulo.execution.engine.plan import workflow_nodes
from bionodulo.execution.errors import EnvironmentMissingError
from bionodulo.execution.events import RUN_COMPLETE, RUN_ERROR, RUN_START, SCOPE_OUTER, SCOPE_SUBGRAPH
from bionodulo.execution.subprocess_runner import CommandCancelledError

if TYPE_CHECKING:
    from bionodulo.execution.executor import WorkflowExecutor


async def dry_run_subgraph(
    executor: WorkflowExecutor,
    *,
    node: dict[str, Any],
    run_id: str,
    force: bool,
    options: dict[str, Any],
    workflow_parameters: dict[str, Any],
    fed_ports: set[str],
    workflow_env: WorkflowEnv | None,
) -> dict[str, Any]:
    """Plan a subgraph node's embedded workflow for dry_run.

    Inner plan entries are surfaced with ``<subgraph_id>/<inner_id>`` node
    ids (nested subgraphs compose the prefix), their planned output paths
    are re-rooted under the subgraph's run directory, and the inner
    executables/GPU requirements are aggregated for the caller to merge
    into the workflow-level ``requirements``. *fed_ports* names the input
    ports the run would hand a value; the ``seed`` port always gets one.
    The inner tools are planned in *workflow_env*, the environment of the
    run around the subgraph.
    """
    empty: dict[str, Any] = {
        "nodes": [],
        "node_count": 0,
        "executables": set(),
        "gpu_nodes": [],
        "inactive_outputs": set(),
        "error": "",
    }
    raw_params = node.get("params")
    params = raw_params if isinstance(raw_params, dict) else {}
    inner_workflow = params.get("workflow")
    if not isinstance(inner_workflow, dict) or not inner_workflow.get("nodes"):
        return {**empty, "error": "subgraph node is missing its embedded workflow"}

    subgraph_id = str(node.get("id", "") or "")
    inner_seed = subgraph_seed(workflow_parameters, subgraph_id)
    inner_options: dict[str, Any] = {"parameters": inner_run_parameters(inner_seed)}
    if "api_secrets" in (options or {}):
        inner_options["api_secrets"] = options["api_secrets"]

    output_ports = subgraph_ports(params.get("output_ports"))
    fed_slots: dict[str, set[str]] = {}
    for port in subgraph_ports(params.get("input_ports")):
        if port["name"] in fed_ports or port["name"] == "seed":
            fed_slots.setdefault(port["inner_node_id"], set()).add(port["inner_slot"])
    read_slots: dict[str, set[str]] = {}
    for port in output_ports:
        read_slots.setdefault(port["inner_node_id"], set()).add(port["inner_slot"])

    preview = await executor.dry_run(
        run_id=run_id,
        workflow=copy.deepcopy(inner_workflow),
        force=force,
        options=inner_options,
        _nested=True,
        _fed_slots=fed_slots,
        _read_slots=read_slots,
        _workflow_env=workflow_env,
    )
    if preview.get("status") == "failed":
        return {**empty, "error": str(preview.get("error", ""))}

    # An exported port whose inner node will not run, or will pass nothing
    # to that slot, carries nothing in the run; plan its consumers the same.
    # An inner node that is bypassed or will run names the outputs it will
    # leave empty itself: a nested subgraph does, for the ports its own
    # inner nodes leave empty, so the rule holds at any depth. Whether a
    # value is planned for a slot says nothing: a bypassed node passes on
    # what it is fed, also from a node that plans no outputs.
    inner_entries = {
        entry.get("node_id"): entry for entry in preview.get("nodes", []) if isinstance(entry, dict)
    }
    inactive_outputs: set[str] = set()
    for port in output_ports:
        inner_entry = inner_entries.get(port["inner_node_id"], {})
        if inner_entry.get("status") in ("muted", "skipped") or port["inner_slot"] in (
            inner_entry.get("inactive_outputs") or ()
        ):
            inactive_outputs.add(port["name"])

    run_dir_prefix = str(executor.workspace_dir / "runs" / run_id)
    planned: list[dict[str, Any]] = []
    for entry in preview.get("nodes", []):
        if not isinstance(entry, dict):
            continue
        prefixed = dict(entry)
        prefixed["node_id"] = f"{subgraph_id}/{entry.get('node_id', '')}"
        prefixed["subgraph_path"] = subgraph_id
        prefixed["planned_outputs"] = replan_output_paths(
            entry.get("planned_outputs"), run_dir_prefix, subgraph_id
        )
        planned.append(prefixed)

    requirements = preview.get("requirements", {})
    return {
        "nodes": planned,
        "node_count": len(planned),
        "executables": {str(item) for item in requirements.get("executables", [])},
        "gpu_nodes": [
            f"{subgraph_id}/{node_id}" for node_id in requirements.get("gpu_nodes", [])
        ],
        "inactive_outputs": inactive_outputs,
        "error": "",
    }


# What a run says about itself as a whole. An inner run keeps it to itself: whoever
# follows the run around it would take it for that run's start and end. An inner
# run that cannot start or fails makes its step fail, and the step says why.
ABOUT_THE_WHOLE_RUN = frozenset({RUN_START, RUN_COMPLETE, RUN_ERROR})


def path_inside(ctx: ExecutionContext) -> str:
    """The ``subgraph_path`` of the steps that the step of *ctx* runs."""
    around = str(ctx.run_metadata.get("subgraph_path", "") or "")
    return f"{around}.{ctx.node_id}" if around else ctx.node_id


def emit_from_own_run(ctx: ExecutionContext) -> Callable[[str, dict[str, Any]], None]:
    """The event callback of a run of its own that the step of *ctx* starts, as Sub-Workflow does.

    Its events go to the stream of the run around it. That run may hold a
    step with the id of an inner one, so every event is given its place behind
    this step, as the steps inside a subgraph have it. The inner run knows
    nothing of the one around it: the place it names begins at its own graph,
    where its steps are the outer ones.
    """
    path = path_inside(ctx)

    def emit(event: str, data: dict[str, Any]) -> None:
        if event in ABOUT_THE_WHOLE_RUN:
            return
        deeper = data.get("subgraph_path")
        placed = {**data, "subgraph_path": f"{path}.{deeper}" if deeper else path}
        place = data.get("scoped_id") or data.get("node_id")
        if place:
            placed["scoped_id"] = f"{ctx.scoped_id}/{place}"
        if data.get("scope") == SCOPE_OUTER:
            placed["scope"] = SCOPE_SUBGRAPH
        ctx.emit(event, placed)

    return emit


def filled_in_by(ctx: ExecutionContext, saved: dict[str, Any], filled: dict[str, Any]) -> FilledIn:
    """What the Sub-Workflow step of *ctx* wrote into the workflow *saved*, which gave *filled*."""
    return FilledIn(ctx.input_keys.get("inputs", _typed_key(ctx)), steps_filled_in(saved, filled))


def _typed_key(ctx: ExecutionContext) -> str | None:
    """The key of what is typed into the step of *ctx*, None unless a Sub-Workflow step around it wrote that."""
    return None if ctx.filled_in is None else ctx.filled_in.key_for(ctx.node_id)


def steps_filled_in(saved: dict[str, Any], filled: dict[str, Any]) -> frozenset[str]:
    """The ids of the steps, at any level, that *filled* gives another text than *saved*.

    A step that still names a parameter counts too: the workflow declares it,
    and its default may have been filled in.
    """
    found: set[str] = set()
    for before, after in zip(workflow_nodes(saved), workflow_nodes(filled), strict=True):
        if not isinstance(before, dict) or not isinstance(after, dict):
            continue
        if is_subgraph_node(after):
            before, after = {**before}, {**after}
            inner = []
            for step in (before, after):
                params = dict(step.get("params") or {})
                inner.append(params.pop("workflow", None))
                step["params"] = params
            if all(isinstance(workflow, dict) for workflow in inner):
                found |= steps_filled_in(*inner)
        if before != after or "{{" in json.dumps(after, default=str):
            found.add(str(after.get("id", "")))
    return frozenset(found)


# What an inner run keeps in its own run_metadata.json for the run log, and
# the level of its line.
INNER_LOG_NOTES = (
    ("bypassed", "info"),
    ("result_steps", "info"),
    ("made_again", "info"),
    ("ignored_run_plumbing", "warn"),
    ("links_without_a_value", "warn"),
    ("warnings", "warn"),
)


class InnerNotes(list[dict[str, Any]]):
    """The ``subgraph_notes`` of a run: a list that takes each note once.

    A loop may bring thousands of notes, so the ones already in it are found
    in a set. It is stored as the list it is.
    """

    def __init__(self) -> None:
        super().__init__()
        self._seen: set[tuple[Any, ...]] = set()

    def add(self, note: dict[str, Any]) -> None:
        key = tuple(note.get(name) for name in ("subgraph_path", "node_id", "level", "message", "host"))
        if key not in self._seen:
            self._seen.add(key)
            self.append(note)


def keep_inner_notes(
    run_metadata: dict[str, Any], inner_metadata: Any, child_path: str, host: str, *, from_own_run: bool = False
) -> None:
    """Copy the log lines an inner run kept in its own metadata into the outer run's, under ``subgraph_notes``.

    The stored run log reads only the outer run_metadata.json, so without
    this a bypassed node, a warning or a loop's result step inside a
    subgraph showed in the live log and was gone after a reload. Each note
    keeps the inner node's id and the subgraph path it is in; notes of a
    deeper subgraph come up with their own path. *host* is the subgraph
    node of this level. Every note is given it, those that come up included,
    so in the end each names the step of the run's own workflow, or of a
    body in it, that shows its line: the path alone does not tell, because a
    node id may hold a dot. A subgraph run once per item of a loop notes
    each line once. *from_own_run* is for the run a Sub-Workflow step starts:
    the paths it noted begin at its own graph.
    """
    if not isinstance(inner_metadata, dict):
        return
    found: list[dict[str, Any]] = []
    for key, level in INNER_LOG_NOTES:
        raw = inner_metadata.get(key)
        for note in raw if isinstance(raw, list) else ():
            if isinstance(note, dict) and note.get("message"):
                found.append({
                    "subgraph_path": child_path,
                    "node_id": str(note.get("node_id") or ""),
                    "level": level,
                    "message": str(note["message"]),
                })
    deeper = inner_metadata.get("subgraph_notes")
    for note in deeper if isinstance(deeper, list) else ():
        if isinstance(note, dict):
            if from_own_run:
                note = {**note, "subgraph_path": f"{child_path}.{note['subgraph_path']}"}
            found.append(note)
    if not found:
        return
    noted: InnerNotes = run_metadata.setdefault("subgraph_notes", InnerNotes())
    for note in found:
        noted.add({**note, "host": host})


def replan_output_paths(value: Any, run_dir_prefix: str, subgraph_id: str) -> Any:
    """Re-root planned inner-workflow paths under the subgraph directory."""
    if isinstance(value, str):
        if not value.startswith(run_dir_prefix):
            return value
        remainder = value[len(run_dir_prefix):].lstrip("/\\")
        if not remainder:
            return value
        return str(Path(run_dir_prefix) / subgraph_id / remainder)
    if isinstance(value, list):
        return [
            replan_output_paths(item, run_dir_prefix, subgraph_id)
            for item in value
        ]
    if isinstance(value, dict):
        return {
            key: replan_output_paths(item, run_dir_prefix, subgraph_id)
            for key, item in value.items()
        }
    return value


def is_subgraph_node(node: dict[str, Any]) -> bool:
    return isinstance(node, dict) and str(node.get("type", "")) == "subgraph"


def subgraph_ports(raw: Any) -> list[dict[str, str]]:
    """Normalize ``params.input_ports``/``output_ports`` entries."""
    ports: list[dict[str, str]] = []
    if not isinstance(raw, (list, tuple)):
        return ports
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name", "") or "")
        if not name:
            continue
        inner_node_id = str(
            entry.get("innerNodeId", entry.get("inner_node_id", "")) or ""
        )
        inner_slot = str(entry.get("innerSlot", entry.get("inner_slot", "")) or "")
        ports.append(
            {
                "name": name,
                "inner_node_id": inner_node_id,
                "inner_slot": inner_slot,
            }
        )
    return ports


def subgraph_seed(workflow_parameters: dict[str, Any], subgraph_node_id: str) -> int:
    """Derive a stable per-subgraph seed from the run's master seed."""
    master_seed = workflow_parameters.get("seed") if isinstance(workflow_parameters, dict) else None
    if master_seed is None and isinstance(workflow_parameters, dict):
        master_seed = workflow_parameters.get("master_seed")
    material = "" if master_seed is None else str(master_seed)
    digest = hashlib.sha256(f"{material}:{subgraph_node_id}".encode("utf-8")).hexdigest()
    # Mask to 31 bits: full 8-hex-digit digests exceed the INT max
    # (2147483647) that node input validation enforces on seed inputs.
    return int(digest[:8], 16) & 0x7FFFFFFF


def inner_run_parameters(inner_seed: int) -> dict[str, Any]:
    """The run values a subgraph's inner workflow is given: its seed, and nothing of the level around it.

    The inner workflow binds the parameters it declares itself, as validation
    checks its ``{{name}}`` references against those and ``subgraph_seed``
    only. The run and the dry run hand the inner level the same values, so
    the preview of an inner step shows what the step is called with.
    """
    return {"subgraph_seed": inner_seed}


async def execute_subgraph_node(
    executor: WorkflowExecutor,
    ctx: ExecutionContext,
    node: dict[str, Any],
    inputs: dict[str, Any],
) -> dict[str, Any]:
    """Execute a subgraph node's embedded workflow inside the same run.

    The inner execution reuses this executor (same run_id, cache,
    cancel_event, environment) with a recursion context: its artifacts
    root at the subgraph node's own directory, its events are tagged with
    the nested ``subgraph_path``, and the parent's resolved port inputs are
    mapped onto the inner nodes via ``input_overrides``: of several ports
    into one inner input the last with a value counts, and all of them, in
    the order of the ports, where that input gathers. The key of what comes in
    travels with it, and so does the key of what an output port hands out
    (:mod:`~bionodulo.execution.engine.made_from`).
    """
    raw_params = node.get("params")
    params = raw_params if isinstance(raw_params, dict) else {}
    inner_workflow = params.get("workflow")
    if not isinstance(inner_workflow, dict) or not inner_workflow.get("nodes"):
        raise RuntimeError(f"Subgraph node '{ctx.node_id}' is missing its embedded workflow")

    input_ports = subgraph_ports(params.get("input_ports"))
    output_ports = subgraph_ports(params.get("output_ports"))
    workflow_parameters = ctx.run_metadata.get("workflow_parameters")
    if not isinstance(workflow_parameters, dict):
        workflow_parameters = {}
    inner_seed = subgraph_seed(workflow_parameters, ctx.node_id)

    handed_in: dict[tuple[str, str], list[Any]] = {}
    keys_in: dict[tuple[str, str], list[str | None]] = {}
    for port in input_ports:
        if not port["inner_node_id"] or not port["inner_slot"]:
            continue
        if port["name"] in inputs:
            value = inputs[port["name"]]
            if port["name"] == "seed" and (value is None or value == ""):
                value = inner_seed
        elif port["name"] == "seed":
            value = inner_seed
        else:
            continue
        handed_in.setdefault((port["inner_node_id"], port["inner_slot"]), []).append(value)
        keys_in.setdefault((port["inner_node_id"], port["inner_slot"]), []).append(
            ctx.input_keys.get(port["name"], _typed_key(ctx))
        )
    inner_nodes = {str(item.get("id", "")): item for item in workflow_nodes(inner_workflow) if isinstance(item, dict)}
    input_overrides: dict[str, dict[str, Any]] = {}
    input_keys: dict[str, dict[str, str | None]] = {}
    for (inner_id, slot), values in handed_in.items():
        gathers = len(values) > 1 and slot in list_input_ports(executor.registry, inner_nodes.get(inner_id, {}))
        input_overrides.setdefault(inner_id, {})[slot] = gathered(values) if gathers else values[-1]
        keys = keys_in[(inner_id, slot)]
        input_keys.setdefault(inner_id, {})[slot] = together(keys) if gathers else keys[-1]

    child_path = path_inside(ctx)

    parent_options = ctx.run_metadata.get("execution_options")
    parent_options = parent_options if isinstance(parent_options, dict) else {}

    def _inner_emit(event: str, data: dict[str, Any]) -> None:
        # Inner node events flow to the same stream as the parent run's,
        # tagged with the nesting path; what the inner run says about itself
        # stays internal so consumers tracking run-level state see exactly
        # one start and one end, from the outermost execution. Events
        # already tagged by a deeper subgraph keep their deeper path.
        if event in ABOUT_THE_WHOLE_RUN:
            return
        if "scoped_id" not in data and data.get("node_id"):
            # A log line names only its node, whose id a node outside may have too.
            data = {**data, "scoped_id": f"{ctx.scoped_id}/{data['node_id']}"}
        if "subgraph_path" in data:
            ctx.emit(event, data)
        else:
            ctx.emit(event, {**data, "subgraph_path": child_path})

    inner_result = await executor.execute(
        run_id=ctx.run_id,
        workflow=copy.deepcopy(inner_workflow),
        force=ctx.force,
        options={
            "api_secrets": dict(ctx.api_secrets),
            "parameters": inner_run_parameters(inner_seed),
            "stop_on_error": bool(parent_options.get("stop_on_error", True)),
            "embed_provenance": bool(parent_options.get("embed_provenance", True)),
        },
        cancel_event=ctx.cancel_event,
        emit=_inner_emit,
        input_overrides=input_overrides,
        _run_dir=ctx.node_dir,
        _subgraph_path=child_path,
        _scoped_prefix=f"{ctx.scoped_id}/",
        _workflow_env=ctx.workflow_env,
        _finished_steps=ctx.finished_steps,
        _input_keys=input_keys,
        _files_read=ctx.files_read,
        _filled_in=ctx.filled_in or FilledIn(),
    )

    keep_inner_notes(ctx.run_metadata, inner_result.get("metadata"), child_path, ctx.node_id)
    inner_status = str(inner_result.get("status", ""))
    if inner_status == "cancelled":
        ctx.cancel_event.set()
        raise CommandCancelledError(f"subgraph:{ctx.node_id}")
    inner_node_results = inner_result.get("node_results", {})
    if inner_status != "completed":
        failures = [
            f"{node_id}: {result.get('error', result.get('status'))}"
            for node_id, result in inner_node_results.items()
            if isinstance(result, dict) and result.get("status") == "failed"
        ]
        detail = str(inner_result.get("error") or "; ".join(failures) or inner_status)
        message = f"Subgraph '{ctx.node_id}' failed: {detail[:500]}"
        # An inner step refused for a missing environment would be refused
        # again, so running the whole subgraph again cannot help. One that
        # lets the run go on is not why the subgraph failed.
        if any(
            result.get("error_code") == EnvironmentMissingError.code and not result.get("continue_on_fail")
            for result in inner_node_results.values()
            if isinstance(result, dict) and result.get("status") == "failed"
        ):
            raise EnvironmentMissingError(message)
        raise RuntimeError(message)

    # Why a port is empty decides whether the run warns about it: a muted
    # or bypassed node behind it does, a branch that was not taken does
    # not. The inner run has already named the nodes it skipped because of
    # a mute or bypass, in its own warnings.
    inner_metadata = inner_result.get("metadata")
    inner_warnings = inner_metadata.get("warnings", ()) if isinstance(inner_metadata, dict) else ()
    skipped_for_a_mute_or_bypass = {
        str(node_id) for warning in inner_warnings for node_id in warning["skipped_nodes"]
    }
    outputs: dict[str, Any] = {}
    empty_outputs: dict[str, str] = {}
    withheld_outputs: list[str] = []
    for port in output_ports:
        node_result = inner_node_results.get(port["inner_node_id"], {})
        port_outputs = node_result.get("outputs", {}) if isinstance(node_result, dict) else {}
        producer_status = str(node_result.get("status", "")) if isinstance(node_result, dict) else ""
        left_empty = (node_result.get("inactive_outputs") or ()) if isinstance(node_result, dict) else ()
        if port["inner_slot"] in left_empty:
            # The inner node ran but left this slot without a value: a
            # branch it did not take, or a nested subgraph whose own inner
            # node did not fill the port. Whatever the slot holds (None, or
            # nothing at all) is not a result to hand on.
            empty_outputs[port["name"]] = (
                f'inner node "{port["inner_node_id"]}" left {port["inner_slot"]} empty'
            )
            if port["inner_slot"] in (node_result.get("withheld_outputs") or ()):
                withheld_outputs.append(port["name"])
        elif port["inner_slot"] in port_outputs:
            outputs[port["name"]] = port_outputs[port["inner_slot"]]
        elif "default" not in port_outputs and producer_status in ("muted", "bypassed", "skipped"):
            # The inner node did not run or passed nothing to this slot:
            # the exported port carries nothing, so its consumers skip
            # instead of receiving a made-up None.
            empty_outputs[port["name"]] = f'inner node "{port["inner_node_id"]}" was {producer_status}'
            if producer_status != "skipped" or port["inner_node_id"] in skipped_for_a_mute_or_bypass:
                withheld_outputs.append(port["name"])
        else:
            outputs[port["name"]] = port_outputs.get("default")
    outputs["subgraph_dir"] = str(ctx.node_dir.resolve())
    # What the steps behind a port are to know of it is what the step behind it
    # in here was made from. The folder of the subgraph holds the work of all.
    inner_keys = inner_result.get("keys") or {}
    output_keys = {
        port["name"]: key_behind(inner_keys, port["inner_node_id"], port["inner_slot"]) for port in output_ports
    }
    output_keys["subgraph_dir"] = digest("all", inner_keys)

    return {
        "outputs": outputs,
        "output_keys": output_keys,
        "inactive_outputs": sorted(empty_outputs),
        "withheld_outputs": sorted(withheld_outputs),
        "subgraph": {
            "status": inner_status,
            "subgraph_path": child_path,
            "seed": inner_seed,
            "node_count": len(inner_node_results),
            "empty_outputs": empty_outputs,
        },
    }
