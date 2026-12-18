"""The no-execute preview of a run: which nodes it would run, on what, and the commands it would start."""

from __future__ import annotations

import asyncio
import logging
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bionodulo.core.credentials import REDACTED, redact_argument_list, redact_tree
from bionodulo.execution.capabilities import explicit_dorado_cpu_mode
from bionodulo.execution.engine.env_prefix import env_prefix_for_node, resolve_workflow_env
from bionodulo.execution.engine.inputs import resolve_inputs, with_defaults
from bionodulo.execution.engine.mute_bypass import bypass_outputs, skip_decision
from bionodulo.execution.engine.node_policy import auto_scale_threads, cache_policy, node_cache_key, node_class_for
from bionodulo.execution.engine.plan import PlanError, build_execution_plan
from bionodulo.execution.engine.subgraph import dry_run_subgraph, is_subgraph_node
from bionodulo.workflow.control_flow import executes_loop_body, executes_try_catch_branches
from bionodulo.workflow.graph import edge_source, edge_source_port, edge_target_port
from bionodulo.workflow.ui_nodes import node_flag

if TYPE_CHECKING:
    from bionodulo.execution.executor import WorkflowExecutor

logger = logging.getLogger(__name__)

# The dry-run preview masks the value of every secret parameter in the command
# it shows. A value this long does not turn up by chance, so it is masked
# wherever it stands, also inside a longer argument (a token in a URL, a
# password attached to its flag). A shorter one is masked only where it stands
# on its own, not joined to a letter, digit or one of the characters that join
# the parts of a name, number or path, so that a password "1" does not hide
# the "1" of "sample_1.bam", "0.1" or "runs/1/". The one exception on its left
# is a one-letter option it is attached to, as in "mysql -ppw1" or
# "sshpass -pab12": an argument (or a word of a shell line) that starts with
# "-" and one letter. The cost is that "-t1" is masked when a password is "1".
_SECRET_ANYWHERE_MIN_LENGTH = 8


_JOINED_TO_A_WORD = r"[\w.\-/\\]"


_AFTER_A_ONE_LETTER_OPTION = r"(?<=^-[A-Za-z])|(?<=[\s'\"]-[A-Za-z])"


def planned_output_paths(
    node_class: Any,
    resolved_params: dict[str, Any],
    node_dir: Path,
) -> list[Path] | dict[str, Any]:
    """Plan node outputs without invoking the node's run method."""
    if node_class is None or not hasattr(node_class, "PLAN_OUTPUTS"):
        return []

    with tempfile.TemporaryDirectory(prefix="bionodulo-dry-run-") as scratch:
        scratch_dir = Path(scratch)
        plan_inputs = dict(resolved_params)
        scratch_output_dir = scratch_dir / str(getattr(node_class, "NODE_ID", "") or "")
        plan_inputs["output"] = str(scratch_output_dir)
        plan_inputs["output_dir"] = str(scratch_output_dir)
        planned = node_class.PLAN_OUTPUTS(plan_inputs, scratch_dir)
        return remap_planned_paths(planned, scratch_dir, node_dir)


def remap_planned_paths(
    value: Any,
    scratch_dir: Path,
    node_dir: Path,
) -> Any:
    if isinstance(value, Path):
        try:
            return node_dir / value.relative_to(scratch_dir)
        except ValueError:
            return value
    if isinstance(value, str):
        try:
            path = Path(value)
            return str(node_dir / path.relative_to(scratch_dir))
        except ValueError:
            return value
    if isinstance(value, list):
        return [remap_planned_paths(item, scratch_dir, node_dir) for item in value]
    if isinstance(value, tuple):
        return tuple(remap_planned_paths(item, scratch_dir, node_dir) for item in value)
    if isinstance(value, dict):
        return {
            key: remap_planned_paths(item, scratch_dir, node_dir)
            for key, item in value.items()
        }
    return value


def planned_output_map(
    node_class: Any,
    planned_paths: list[Path] | tuple[Any, ...] | dict[str, Any],
) -> dict[str, Any]:
    custom_mapper = getattr(node_class, "MAP_PLANNED_OUTPUTS", None)
    if callable(custom_mapper):
        mapped = custom_mapper(planned_paths)
        if not isinstance(mapped, dict):
            raise TypeError(
                f"{getattr(node_class, 'NODE_ID', node_class)!r} "
                "MAP_PLANNED_OUTPUTS must return a mapping"
            )

        def normalize(value: Any) -> Any:
            if isinstance(value, Path):
                return str(value)
            if isinstance(value, list):
                return [normalize(item) for item in value]
            if isinstance(value, tuple):
                return tuple(normalize(item) for item in value)
            if isinstance(value, dict):
                return {
                    str(name): normalize(item)
                    for name, item in value.items()
                }
            return value

        return {
            str(name): normalize(value)
            for name, value in mapped.items()
        }

    if isinstance(planned_paths, dict):
        return {
            str(name): str(path) if isinstance(path, Path) else path
            for name, path in planned_paths.items()
        }

    return_names = getattr(node_class, "RETURN_NAMES", ()) or ()
    outputs: dict[str, Any] = {}
    for idx, path in enumerate(planned_paths or []):
        name = return_names[idx] if idx < len(return_names) else f"output_{idx}"
        outputs[str(name)] = str(path) if isinstance(path, Path) else path
    return outputs


def dry_run_command(
    node_class: Any,
    resolved_params: dict[str, Any],
    node_dir: Path,
) -> str | list[str] | None:
    """Render the command a command-style node would submit."""
    if node_class is None or not hasattr(node_class, "render_command"):
        return None

    from bionodulo.nodes.command_node import render_command_for_run

    command_inputs = dict(resolved_params)
    node_output_dir = node_dir / str(getattr(node_class, "NODE_ID", "") or "")
    command_inputs["output"] = str(node_output_dir)
    command_inputs["output_dir"] = str(node_output_dir)
    try:
        # The same rendering as the run: a shell node's values quoted, its
        # own operators bare, a value that would become syntax refused.
        command, _shown = render_command_for_run(node_class, command_inputs)
    except Exception as exc:  # noqa: BLE001 - a preview must not fail the plan
        # Command rendering can legitimately depend on runtime inputs a dry
        # run cannot know yet (e.g. a subgraph port placeholder). Surface the
        # reason on the plan entry instead of failing the whole preview.
        logger.debug("dry-run command render failed for %s: %s", node_class, exc)
        return None
    return command


def redact_command(command: str | list[str] | None, resolved_params: dict[str, Any]) -> str | list[str] | None:
    if command is None:
        return None
    redacted_params = redact_tree(resolved_params)
    secrets = {
        str(value)
        for key, value in resolved_params.items()
        if redacted_params.get(key) == REDACTED and isinstance(value, (str, int, float))
    }
    # Longest first, so a short secret inside a longer one cannot break the longer one's mask.
    patterns = [
        re.compile(re.escape(raw))
        if len(raw) >= _SECRET_ANYWHERE_MIN_LENGTH
        else re.compile(
            rf"(?:(?<!{_JOINED_TO_A_WORD})|{_AFTER_A_ONE_LETTER_OPTION}){re.escape(raw)}(?!{_JOINED_TO_A_WORD})"
        )
        for raw in sorted(filter(None, secrets), key=len, reverse=True)
    ]

    def _redact_text(text: str) -> str:
        for pattern in patterns:
            text = pattern.sub(REDACTED, text)
        return text

    if isinstance(command, list):
        # Then the argument rules every shown command gets, for the secrets no
        # parameter name gives away: the password after curl -u or sshpass -p,
        # in a URL's user info, after a secret-named option or in NAME=value.
        # The text rules stay off so a signed URL keeps its other query
        # parameters readable; the parameter masks above hide the signature.
        return redact_argument_list((_redact_text(str(part)) for part in command), text_rules=False)
    return _redact_text(command)


def public_plan_values(value: Any) -> Any:
    """Return a JSON-friendly planning value with private metadata omitted."""
    if isinstance(value, dict):
        return {
            str(key): public_plan_values(item)
            for key, item in value.items()
            if not str(key).startswith("_")
        }
    if isinstance(value, list):
        return [public_plan_values(item) for item in value]
    if isinstance(value, tuple):
        return [public_plan_values(item) for item in value]
    if isinstance(value, set):
        return sorted(public_plan_values(item) for item in value)
    if isinstance(value, Path):
        return str(value)
    return value


def _plan_entry(node_id: str, node_type: str, node_class: Any, **fields: Any) -> dict[str, Any]:
    """One node of the preview; *fields* replace the values of a node that does nothing."""
    return {
        "node_id": node_id,
        "node_type": node_type,
        "display_name": getattr(node_class, "DISPLAY_NAME", "") if node_class else "",
        "category": getattr(node_class, "CATEGORY", "") if node_class else "",
        "inputs": {},
        "params": {},
        "command": None,
        "shell": False,
        "env_prefix": [],
        "requires_gpu": False,
        "required_executables": [],
        "required_conda_packages": [],
        "planned_outputs": {},
        "cache": {"key": None, "hit": False, "forced": False},
        **fields,
    }


async def preview_run(
    executor: WorkflowExecutor,
    run_id: str,
    workflow: dict[str, Any],
    *,
    force: bool = False,
    force_nodes: set[str] | None = None,
    options: dict[str, Any] | None = None,
    nested: bool = False,
    fed_slots: dict[str, set[str]] | None = None,
    read_slots: dict[str, set[str]] | None = None,
) -> dict[str, Any]:
    """Return a no-execute preview of node commands, outputs, cache, and environments.

    It plans what the run would do, from the same
    :class:`~bionodulo.execution.engine.plan.ExecutionPlan` as the run: a
    node the run would not execute (muted, bypassed, or fed by a connection
    that carries nothing) is listed with that status, without a command, and
    adds nothing to the requirements. Both take that decision from
    :func:`~bionodulo.execution.engine.mute_bypass.skip_decision` and
    :func:`~bionodulo.execution.engine.mute_bypass.bypass_outputs`. What a
    flow-control node routes at run time is not known here, so branches it
    would leave inactive are still planned.

    The plan of a subgraph's inner workflow is told which connections cross
    the subgraph's border, because the inner graph has no edge for them:
    *fed_slots* holds, per inner node, the inputs the subgraph's input ports
    feed, and *read_slots* the outputs its output ports read. A bypassed
    inner node passes a fed input on and leaves a read output empty exactly
    as it does for an edge.
    """
    options = options or {}
    force_nodes = force_nodes or set()
    fed_slots = fed_slots or {}
    read_slots = read_slots or {}
    try:
        semantics = executor.check_semantics(workflow, options)
    except ValueError as exc:
        return {"status": "failed", "run_id": run_id, "error": str(exc)}
    if not semantics.ok:
        return {
            "status": "failed",
            "run_id": run_id,
            "error": "; ".join(violation.explanation() for violation in semantics.violations),
            "semantics": semantics.to_dict(),
        }
    try:
        plan = build_execution_plan(
            workflow, options, executor.registry, resolve_env=lambda: resolve_workflow_env(executor, workflow)
        )
    except PlanError as exc:
        return {"status": "failed", "run_id": run_id, "error": str(exc)}

    registry = executor.registry
    workflow_parameters = plan.workflow_parameters
    node_outputs: dict[str, dict[str, Any]] = {}
    node_cache_keys: dict[str, str | None] = {}
    skipped_nodes: set[str] = set()
    node_inactive_outputs: dict[str, set[str]] = {}
    plan_nodes: list[dict[str, Any]] = []
    gpu_nodes: list[str] = []
    executables: set[str] = set()

    for node_id in plan.order:
        node = plan.nodes[node_id]
        node_type = str(node.get("type", "unknown"))
        node_class = node_class_for(registry, node)
        is_subgraph = is_subgraph_node(node)
        resumed = plan.resume is not None and node_id == plan.resume.node_id
        if not resumed:
            skip = skip_decision(
                registry,
                node_id,
                node,
                node_class,
                plan.edge_map,
                skipped_nodes,
                node_inactive_outputs,
                plan.all_nodes,
                plan.edges,
            )
            if skip is not None:
                skipped_nodes.add(node_id)
                node_cache_keys[node_id] = None
                skip.pop("body", None)
                plan_nodes.append(_plan_entry(node_id, node_type, node_class, **skip))
                continue
            if node_flag(node, "bypassed"):
                # What a subgraph port will feed is not known before the
                # run: the input counts as connected, without a value.
                port_fed: dict[str, dict[str, Any]] = {node_id: dict.fromkeys(fed_slots.get(node_id, ()))}
                passed_on, left_empty, passed, _why = bypass_outputs(
                    registry,
                    node_id,
                    node,
                    plan.edge_map,
                    node_outputs,
                    resolve_inputs(registry, node_id, node, plan.edge_map, node_outputs, workflow_parameters, port_fed),
                    port_fed,
                    plan.edges,
                    planned=True,
                )
                left_empty.update(read_slots.get(node_id, set()).difference(passed_on))
                # A value is only planned when the node upstream plans its outputs.
                passed_on = {port: value for port, value in passed_on.items() if value is not None}
                node_outputs[node_id] = passed_on
                node_cache_keys[node_id] = None
                if left_empty:
                    node_inactive_outputs[node_id] = left_empty
                plan_nodes.append(
                    _plan_entry(
                        node_id,
                        node_type,
                        node_class,
                        planned_outputs=public_plan_values(redact_tree(passed_on)),
                        status="bypassed",
                        passed=passed,
                        inactive_outputs=sorted(left_empty),
                    )
                )
                continue
        node_executables = list(getattr(node_class, "REQUIRED_EXECUTABLES", []) or []) if node_class else []
        node_requires_gpu = bool(getattr(node_class, "REQUIRES_GPU", False)) if node_class else False
        if node_requires_gpu and explicit_dorado_cpu_mode(node, workflow.get("edges", []), nested=nested):
            node_requires_gpu = False
        executables.update(str(item) for item in node_executables)
        if node_requires_gpu:
            gpu_nodes.append(node_id)
        requirements = {
            "env_prefix": env_prefix_for_node(registry, node, plan.workflow_env),
            "requires_gpu": node_requires_gpu,
            "required_executables": node_executables,
            "required_conda_packages": list(getattr(node_class, "REQUIRED_CONDA_PACKAGES", []) or []),
        }
        if plan.resume is not None and resumed:
            node_outputs[node_id] = plan.resume.outputs
            node_cache_keys[node_id] = None
            plan_nodes.append(
                _plan_entry(
                    node_id,
                    node_type,
                    node_class,
                    **requirements,
                    planned_outputs=plan.resume.outputs,
                    cache={"key": None, "hit": False, "forced": True},
                    status="resumed",
                )
            )
            continue
        resolved_inputs = resolve_inputs(registry, node_id, node, plan.edge_map, node_outputs, workflow_parameters)
        resolved_params = auto_scale_threads(with_defaults(node, resolved_inputs, node_class, workflow_parameters))
        upstream_keys: dict[str, str | None] = {}
        for edge in plan.edge_map.get(node_id, []):
            source = edge_source(edge)
            upstream_keys[f"{source}:{edge_source_port(edge)}->{edge_target_port(edge)}"] = node_cache_keys.get(source)

        forced_node = (
            force
            or node_id in force_nodes
            or is_subgraph
            or executes_loop_body(node_class)
            or executes_try_catch_branches(node_class)
            or cache_policy(node_class) == "always_run"
        )
        cache_key = None
        cache_hit = False
        if not forced_node:
            cache_key = await asyncio.to_thread(
                node_cache_key,
                executor,
                node_type=node_type,
                node_class=node_class,
                params=resolved_params,
                inputs=resolved_inputs,
                upstream_keys=upstream_keys,
            )
            cache_hit = cache_key is not None and executor.cache.is_hit(cache_key)
        node_cache_keys[node_id] = cache_key

        node_dir = executor.workspace_dir / "runs" / run_id / node_id
        planned_outputs = planned_output_map(node_class, planned_output_paths(node_class, resolved_params, node_dir))
        command = dry_run_command(node_class, resolved_params, node_dir)
        node_outputs[node_id] = planned_outputs

        plan_entry = _plan_entry(
            node_id,
            node_type,
            node_class,
            inputs=public_plan_values(redact_tree(resolved_inputs)),
            params=public_plan_values(redact_tree(resolved_params)),
            command=redact_command(command, resolved_params),
            shell=bool(getattr(node_class, "SHELL", False)) if node_class else False,
            **requirements,
            planned_outputs=planned_outputs,
            cache={"key": cache_key, "hit": cache_hit, "forced": forced_node},
        )
        plan_nodes.append(plan_entry)

        if is_subgraph:
            # The ports the run would hand a value: one with a connection
            # (an edge that carried nothing has skipped the node above),
            # one this node's own subgraph port feeds, or one with a value
            # set on the node.
            fed_ports = {edge_target_port(edge) for edge in plan.edge_map.get(node_id, [])}
            fed_ports.update(fed_slots.get(node_id, ()))
            fed_ports.update(name for name, value in resolved_inputs.items() if value is not None)
            inner_preview = await dry_run_subgraph(
                executor,
                node=node,
                run_id=run_id,
                force=force,
                force_nodes=force_nodes,
                options=options,
                workflow_parameters=workflow_parameters,
                fed_ports=fed_ports,
            )
            plan_entry["inner_node_count"] = inner_preview["node_count"]
            if inner_preview["error"]:
                plan_entry["inner_error"] = inner_preview["error"]
            if inner_preview["inactive_outputs"]:
                node_inactive_outputs[node_id] = inner_preview["inactive_outputs"]
                plan_entry["inactive_outputs"] = sorted(inner_preview["inactive_outputs"])
            plan_nodes.extend(inner_preview["nodes"])
            executables.update(inner_preview["executables"])
            gpu_nodes.extend(inner_preview["gpu_nodes"])

    return {
        "status": "dry_run",
        "run_id": run_id,
        "workflow_name": workflow.get("name", ""),
        "target_nodes": sorted(plan.target_nodes),
        "workflow_parameters": workflow_parameters,
        "execution_order": plan.order,
        "nodes": plan_nodes,
        "requirements": {
            "gpu": bool(gpu_nodes),
            "gpu_nodes": sorted(gpu_nodes),
            "executables": sorted(executables),
        },
        "will_execute": False,
        **({"resume_checkpoint": plan.resume.checkpoint} if plan.resume is not None else {}),
    }
