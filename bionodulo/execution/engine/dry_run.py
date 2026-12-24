"""The no-execute preview of a run: which nodes it would run, on what, and the commands it would start."""

from __future__ import annotations

import asyncio
import logging
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bionodulo.core.credentials import (
    REDACTED,
    redact_argument_list,
    redact_shell_text,
    redact_tree,
    redact_value_tree,
)
from bionodulo.execution.capabilities import explicit_dorado_cpu_mode
from bionodulo.execution.engine.env_prefix import (
    WorkflowEnv,
    env_prefix_for_node,
    missing_environment_reason,
    resolve_workflow_env,
    result_cache_key,
)
from bionodulo.execution.engine.inputs import (
    NO_VALUE,
    edge_value,
    refuse_app_files,
    resolve_inputs,
    with_defaults,
    without_empty_numbers,
)
from bionodulo.execution.engine.control_flow import (
    LOOP_RESULT_PORTS,
    PARALLEL_RESULT_PORTS,
    first_pass_folder,
    is_parallel_for_node,
    planned_passes,
)
from bionodulo.execution.engine.mute_bypass import bypass_outputs, skip_decision
from bionodulo.execution.engine.node_policy import (
    auto_scale_threads,
    cache_policy,
    node_cache_key,
    node_class_for,
    sharing_cores,
    threads_for_pass,
)
from bionodulo.execution.engine.plan import (
    PlanError,
    body_nodes_in_workflow_order,
    body_order,
    body_sinks,
    build_execution_plan,
    loop_body_edge_map,
    try_catch_branch_edge_map,
)
from bionodulo.execution.engine.subgraph import dry_run_subgraph, is_subgraph_node
from bionodulo.workflow.control_flow import executes_loop_body, executes_try_catch_branches
from bionodulo.execution.events import SCOPE_LOOP_BODY, SCOPE_TRY_CATCH
from bionodulo.workflow.graph import edge_source, edge_source_port, edge_target, edge_target_port, listed_edges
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
    # A shell command holds an argument with an apostrophe the way shlex.quote writes it.
    secrets |= {raw.replace("'", "'\"'\"'") for raw in secrets}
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
        # The text rules that come after them are those of a shell text, which
        # hide the signature of a URL and keep its other query parameters.
        masked = redact_argument_list((_redact_text(str(part)) for part in command), text_rules=False)
        return [redact_shell_text(argument) for argument in masked]
    # A command written as one string has no arguments to go by: the text rules
    # find the same secrets in it, and leave a URL's query as readable.
    return redact_shell_text(_redact_text(command))


def _masked_plan_values(values: dict[str, Any]) -> Any:
    """Values as the plan shows them: a command or URL with a secret in it is a parameter too."""
    return public_plan_values(redact_value_tree(redact_tree(values)))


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


def _planned_passes_of(
    executor: WorkflowExecutor, node_class: Any, node_dir: Path, params: dict[str, Any], *, items_linked: bool
) -> int:
    """:func:`planned_passes`, without reading a file the run refuses the step: one of the app's own."""
    try:
        refuse_app_files(
            executor.workspace_dir, node_class, {"items": params.get("items")}, executor.settings, node_dir
        )
    except Exception:  # noqa: BLE001 - the run refuses the step; a preview must not fail over it
        return 1
    return planned_passes(params, items_linked=items_linked)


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
    workflow_env: WorkflowEnv | None = None,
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

    The nodes a loop or try/catch node runs itself are planned behind it,
    as its first pass would run them, so the requirements of the run are
    complete. Their entries carry ``scope`` and the control node
    (``loop_parent``, or ``try_catch_parent`` and ``branch``). A body that
    cannot be ordered fails the preview, as it fails the run. A control
    node whose body can hand back no result, whatever it iterates over,
    lists that output as empty, and the nodes that read it are planned as
    skipped like the run skips them.

    The plan of a subgraph's inner workflow is told which connections cross
    the subgraph's border, because the inner graph has no edge for them:
    *fed_slots* holds, per inner node, the inputs the subgraph's input ports
    feed, and *read_slots* the outputs its output ports read. A bypassed
    inner node passes a fed input on and leaves a read output empty exactly
    as it does for an edge. It is also handed *workflow_env*, the
    environment of the run around it, which its tools run in.

    Under isolation ``always`` a step whose packages belong in an
    environment that is not installed carries ``environment_missing``: the
    run stops it when it starts a tool, at any level. A step whose result the
    run would replay from the cache does not carry it.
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

    def decide_env() -> WorkflowEnv:
        return workflow_env if workflow_env is not None else resolve_workflow_env(executor, workflow)

    try:
        plan = build_execution_plan(workflow, options, executor.registry, resolve_env=decide_env)
    except PlanError as exc:
        return {"status": "failed", "run_id": run_id, "error": str(exc)}

    registry = executor.registry
    workflow_parameters = plan.workflow_parameters
    plan_nodes: list[dict[str, Any]] = []
    gpu_nodes: list[str] = []
    executables: set[str] = set()

    async def plan_level(
        order: list[str],
        nodes: dict[str, dict[str, Any]],
        edge_map: dict[str, list[dict[str, Any]]],
        level_dir: Path,
        node_outputs: dict[str, dict[str, Any]],
        node_cache_keys: dict[str, str | None],
        skipped_nodes: set[str],
        node_inactive_outputs: dict[str, set[str]],
        tags: dict[str, Any] | None = None,
    ) -> None:
        """Plan the nodes of one level: the outer graph, or (with *tags*) the body of a control node."""
        in_body = tags is not None
        tags = tags or {}
        for node_id in order:
            node = nodes[node_id]
            node_type = str(node.get("type", "unknown"))
            node_class = node_class_for(registry, node)
            is_subgraph = is_subgraph_node(node)
            runs_a_body = executes_loop_body(node_class) or executes_try_catch_branches(node_class)
            resumed = not in_body and plan.resume is not None and node_id == plan.resume.node_id
            if not resumed:
                skip = skip_decision(
                    registry,
                    node_id,
                    node,
                    node_class,
                    edge_map,
                    skipped_nodes,
                    node_inactive_outputs,
                    plan.all_nodes,
                    plan.edges,
                    owner_of=plan.owner_of,
                )
                if skip is not None:
                    skipped_nodes.add(node_id)
                    node_cache_keys[node_id] = None
                    skip.pop("body", None)
                    plan_nodes.append(_plan_entry(node_id, node_type, node_class, **skip, **tags))
                    continue
                if node_flag(node, "bypassed"):
                    # What a subgraph port will feed is not known before the
                    # run: the input counts as connected, without a value.
                    port_fed: dict[str, dict[str, Any]] = {node_id: dict.fromkeys(fed_slots.get(node_id, ()))}
                    passed_on, left_empty, passed, _why = bypass_outputs(
                        registry,
                        node_id,
                        node,
                        edge_map,
                        node_outputs,
                        resolve_inputs(registry, node_id, node, edge_map, node_outputs, workflow_parameters, port_fed),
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
                            planned_outputs=_masked_plan_values(passed_on),
                            status="bypassed",
                            passed=passed,
                            inactive_outputs=sorted(left_empty),
                            **tags,
                        )
                    )
                    continue
            node_executables = list(getattr(node_class, "REQUIRED_EXECUTABLES", []) or []) if node_class else []
            node_requires_gpu = bool(getattr(node_class, "REQUIRES_GPU", False)) if node_class else False
            if node_requires_gpu and explicit_dorado_cpu_mode(
                node, listed_edges(workflow), nested=nested, node_id=node_id
            ):
                node_requires_gpu = False
            executables.update(str(item) for item in node_executables)
            if node_requires_gpu:
                gpu_nodes.append(node_id)
            requirements: dict[str, Any] = {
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
            resolved_inputs = resolve_inputs(registry, node_id, node, edge_map, node_outputs, workflow_parameters)
            given_params = with_defaults(node, resolved_inputs, node_class, workflow_parameters)
            resolved_params = threads_for_pass(without_empty_numbers(node_class, given_params))
            upstream_keys: dict[str, str | None] = {}
            for edge in edge_map.get(node_id, []):
                source = edge_source(edge)
                upstream_keys[f"{source}:{edge_source_port(edge)}->{edge_target_port(edge)}"] = node_cache_keys.get(
                    source
                )

            # A body node always runs: a result cached for one pass is not
            # replayed for another.
            forced_node = (
                in_body
                or force
                or node_id in force_nodes
                or is_subgraph
                or runs_a_body
                or cache_policy(node_class) == "always_run"
            )
            cache_key = None
            stored = None
            if not forced_node:
                key = await asyncio.to_thread(
                    node_cache_key,
                    executor,
                    node_type=node_type,
                    node_class=node_class,
                    params=auto_scale_threads(given_params),
                    inputs=resolved_inputs,
                    upstream_keys=upstream_keys,
                )
                cache_key, stored = result_cache_key(executor, node, key, plan.workflow_env)
            cache_hit = stored is not None
            node_cache_keys[node_id] = cache_key

            # The run refuses the step only at the moment it starts a command
            # (ExecutionContext.run_command, which asks by node type): a step
            # that is replayed from the cache or works in the app's own Python
            # is not stopped, so this is a condition, not a verdict.
            refusal = (
                None
                if cache_hit or requirements["env_prefix"]
                else missing_environment_reason(registry, {"type": node_type}, plan.workflow_env)
            )
            if refusal is not None:
                requirements["environment_missing"] = f"The run stops this step if it starts a tool. {refusal}"

            node_dir = level_dir / node_id
            planned_outputs = planned_output_map(node_class, planned_output_paths(node_class, resolved_params, node_dir))
            command = dry_run_command(node_class, resolved_params, node_dir)
            node_outputs[node_id] = planned_outputs

            plan_entry = _plan_entry(
                node_id,
                node_type,
                node_class,
                inputs=_masked_plan_values(resolved_inputs),
                params=_masked_plan_values(resolved_params),
                command=redact_command(command, resolved_params),
                shell=bool(getattr(node_class, "SHELL", False)) if node_class else False,
                **requirements,
                planned_outputs=planned_outputs,
                cache={"key": cache_key, "hit": cache_hit, "forced": forced_node},
                **tags,
            )
            plan_nodes.append(plan_entry)

            if runs_a_body:
                passes = 1
                if is_parallel_for_node(node):
                    # A subgraph port that feeds an input has no edge here, and
                    # its value, like that of a link whose source plans no
                    # output, is not known: what the node holds itself says
                    # nothing about it.
                    links = edge_map.get(node_id, [])
                    fed = fed_slots.get(node_id, set())
                    unknown = fed | {
                        edge_target_port(edge) for edge in links if edge_value(edge, node_outputs) is NO_VALUE
                    }
                    passes = await asyncio.to_thread(
                        _planned_passes_of,
                        executor,
                        node_class,
                        node_dir,
                        {name: value for name, value in resolved_params.items() if name not in unknown},
                        items_linked="items" in fed or any(edge_target_port(edge) == "items" for edge in links),
                    )
                with sharing_cores(passes):
                    empty = await plan_bodies(
                        node_id, node, node_class, node_dir, node_outputs, skipped_nodes, node_inactive_outputs
                    )
                if empty:
                    node_inactive_outputs[node_id] = node_inactive_outputs.get(node_id, set()) | {empty}
                    plan_entry["inactive_outputs"] = sorted(node_inactive_outputs[node_id])

            if is_subgraph:
                # The ports the run would hand a value: one with a connection
                # (an edge that carried nothing has skipped the node above),
                # one this node's own subgraph port feeds, or one with a value
                # set on the node.
                fed_ports = {edge_target_port(edge) for edge in edge_map.get(node_id, [])}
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
                    workflow_env=plan.workflow_env,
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

    async def plan_bodies(
        control_id: str,
        control_node: dict[str, Any],
        control_class: Any,
        control_dir: Path,
        node_outputs: dict[str, dict[str, Any]],
        skipped_nodes: set[str],
        node_inactive_outputs: dict[str, set[str]],
    ) -> str | None:
        """Plan the first pass through each body of a control node.

        Returns the output of the control node that no pass can fill, when
        the plan already shows that: the link into its result, or the last
        step of its body, never carries a value.
        """
        if executes_loop_body(control_class):
            result_ports = PARALLEL_RESULT_PORTS if is_parallel_for_node(control_node) else LOOP_RESULT_PORTS
            bodies: list[tuple[str | None, set[str], tuple[tuple[str, ...], ...], dict[str, Any]]] = [
                (None, plan.loop_bodies.get(control_id, set()), result_ports, {"scope": SCOPE_LOOP_BODY, "loop_parent": control_id})
            ]
        else:
            branches = plan.try_catch_regions.get(control_id, {})
            bodies = [
                (
                    branch,
                    branches.get(branch, set()),
                    ((f"_{branch}_result",),),
                    {"scope": SCOPE_TRY_CATCH, "try_catch_parent": control_id, "branch": branch},
                )
                for branch in ("try", "catch")
            ]
        hands_back_nothing: dict[str | None, bool] = {}
        for branch, body_ids, result_ports, tags in bodies:
            body_nodes = body_nodes_in_workflow_order(body_ids, plan.all_nodes)
            try:
                order = body_order(body_nodes, plan.edges, plan.owner_of)
            except ValueError as exc:
                # The run fails at this control node; a preview that left
                # the body out would show a plan that cannot happen.
                raise PlanError(f"The body of '{control_id}' cannot be ordered: {exc}") from exc
            if not order:
                continue
            if branch is None:
                body_edge_map = loop_body_edge_map(body_ids, plan.edges)
            else:
                body_edge_map = try_catch_branch_edge_map(control_id, branch, body_ids, plan.edges)
            body_skipped = set(skipped_nodes)
            body_inactive = {
                node_id: ports for node_id, ports in node_inactive_outputs.items() if node_id not in body_nodes
            }
            planned_before = len(plan_nodes)
            await plan_level(
                order,
                body_nodes,
                body_edge_map,
                first_pass_folder(control_dir, control_node, branch),
                dict(node_outputs),
                {},
                body_skipped,
                body_inactive,
                tags,
            )
            returning: list[tuple[str, str | None]] = []
            for ports in result_ports:
                returning = [
                    (edge_source(edge), edge_source_port(edge))
                    for edge in plan.edges
                    if edge_target(edge) == control_id
                    and edge_target_port(edge) in ports
                    and edge_source(edge) in body_nodes
                ]
                if returning:
                    break
            sinks = body_sinks(order, plan.edges, plan.owner_of)
            if not returning and sinks:
                returning = [(sinks[-1], None)]
            # A last step that is bypassed and fills none of its outputs has
            # nothing to hand back either.
            fills_nothing = {
                entry["node_id"]
                for entry in plan_nodes[planned_before:]
                if entry.get("status") == "bypassed" and not entry.get("passed")
            }
            hands_back_nothing[branch] = all(
                source in body_skipped
                or (port in body_inactive.get(source, ()) if port is not None else source in fills_nothing)
                for source, port in returning
            )
        if executes_loop_body(control_class):
            return "results" if hands_back_nothing.get(None) else None
        # Which branch fills the output is decided by the run; the plan
        # follows the try branch, as it follows every branch of a condition.
        return "output" if hands_back_nothing.get("try") else None

    try:
        await plan_level(
            plan.order,
            plan.nodes,
            plan.edge_map,
            executor.workspace_dir / "runs" / run_id,
            {},
            {},
            set(),
            # What a body node hands on exists only inside its body, in the run too.
            {source: set(ports) for source, ports in plan.inner_outputs.items()},
        )
    except PlanError as exc:
        return {"status": "failed", "run_id": run_id, "error": str(exc)}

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
