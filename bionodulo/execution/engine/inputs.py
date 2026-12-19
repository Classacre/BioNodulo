"""The values a node runs on: workflow parameters, connections, defaults and file paths."""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

from bionodulo.core.paths import app_file_check, app_file_holder_check
from bionodulo.execution.engine.context import ExecutionContext
from bionodulo.execution.engine.node_policy import declared_input_types, node_class_for
from bionodulo.workflow.graph import edge_source, edge_source_port, edge_target_port

# What an edge delivers when its source has no value for it.
NO_VALUE: Any = object()


def edge_value(edge: Any, node_outputs: dict[str, dict[str, Any]]) -> Any:
    """The value *edge* delivers from the outputs recorded so far, or :data:`NO_VALUE`.

    The source's output of that name, else its ``default`` output. A source
    that recorded no outputs (it failed and the run went on), or that ran
    without returning that output, delivers nothing: the consumer then keeps
    the value it holds itself for that input. This is the one place that
    rule is decided; a source that was muted, bypassed or skipped never gets
    this far, because its consumer is skipped first.
    """
    outputs = node_outputs.get(edge_source(edge))
    if outputs is None:
        return NO_VALUE
    port = edge_source_port(edge)
    if port in outputs:
        return outputs[port]
    if "default" in outputs:
        return outputs["default"]
    return NO_VALUE


# Types that indicate a file or directory path parameter
_FILE_TYPES: set[str] = {
    "FASTQ_LIST", "FASTA", "FASTQ", "BAM", "SAM", "VCF", "GFF", "GTF",
    "BED", "WIG", "BIGWIG", "FILE", "DIR", "PATH", "INDEX_DIR", "BWA_MEM2_INDEX", "BOWTIE2_INDEX",
    "REFERENCE", "READS", "ASSEMBLY", "CONTIGS", "ALIGNMENT",
    "GFA", "ODGI", "REPORT", "PLOT", "IMAGE", "TABLE", "MATRIX", "TREE",
}


def file_parameter_names(node_class: Any) -> set[str]:
    """The inputs of *node_class* whose declared type is a file or folder path."""
    input_types = declared_input_types(node_class)
    if input_types is None:
        return set()
    file_params: set[str] = set()
    for section in ("required", "optional", "hidden"):
        for name, spec in input_types.get(section, {}).items():
            if isinstance(spec, tuple) and len(spec) > 0:
                type_name = spec[0]
                if isinstance(type_name, str) and type_name.upper() in _FILE_TYPES:
                    file_params.add(name)
    return file_params


def _path_values(value: Any) -> list[str]:
    """The non-empty path texts of *value*, at any depth of a list, addresses included.

    An address is checked like a path: an input node in ``local`` mode opens
    ``ab://../collab.db`` as the path it spells, while the place a real
    download address spells (``<workspace>/https:/host/...``) is never one of
    the app's files.
    """
    texts: list[str] = []
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, (list, tuple)):
            pending.extend(reversed(item))
        elif isinstance(item, str) and item:
            texts.append(item)
    return texts


def _home_expanded(path: Path) -> Path:
    try:
        return path.expanduser()
    except RuntimeError:
        return path


def _places_of(workspace_dir: Path, step_dir: Path, value: str, resolved_by_engine: bool) -> list[Path]:
    """The places a step may open for *value*.

    An input node counts a relative value from the workspace. A file-typed
    input reaches the step through :func:`resolve_single_path`, which leaves
    a value that names nothing in the workspace as it is or counts it from
    the process's working directory. The step opens what it was handed from
    that directory or, when it starts a tool, from its own folder, and the
    shared node helpers first trim white space around the value and expand a
    leading ``~``. Each of these readings is a place.
    """
    texts = [value]
    if resolved_by_engine:
        handed = resolve_single_path(workspace_dir, value)
        texts += [handed, value.strip(), handed.strip()]
    places: list[Path] = []
    for text in dict.fromkeys(filter(None, texts)):
        written = Path(text)
        places.append(written if written.is_absolute() else workspace_dir / written)
        if resolved_by_engine:
            read = _home_expanded(written)
            places.append(read)
            if not read.is_absolute():
                places.append(step_dir / read)
    return list(dict.fromkeys(places))


def refuse_app_files(
    workspace_dir: Path, node_class: Any, kwargs: dict[str, Any], settings: Any, step_dir: Path,
) -> None:
    """Raise ValueError when a step input points at one of the app's own files.

    Checked are the file-typed inputs and the source aliases an input node
    keeps in ``SOURCE_KEYS`` (a STRING such as ``file_path``). A relative value
    counts from the workspace, as the input nodes read it, and a file-typed
    one also as the path :func:`resolve_file_paths` hands the step, read from
    the app's working directory and from *step_dir*, the step's own folder. A
    folder is refused when it holds one of those files, itself or through a
    link below it: an input node copies the whole folder into the step's own;
    every value is asked that, because a spelling such as ``missing/..``
    names no folder until it is resolved. Empty values and values that
    cannot name a file are left to the step.
    """
    file_params = file_parameter_names(node_class)
    names = file_params | set(getattr(node_class, "SOURCE_KEYS", ()) or ())
    candidates = [
        (name, place)
        for name in sorted(names)
        if name in kwargs
        for value in _path_values(kwargs[name])
        for place in _places_of(workspace_dir, step_dir, value, name in file_params)
    ]
    if not candidates:
        return
    is_app_file = app_file_check(settings, root=workspace_dir)
    held_in = None
    for name, target in candidates:
        found: Path | None = target if is_app_file(target) else None
        if found is None:
            if held_in is None:
                held_in = app_file_holder_check(settings, root=workspace_dir)
            found = held_in(target)
        if found is not None:
            raise ValueError(
                f"Step input '{name}' points at {found.name}, a file BioNodulo keeps its own collaboration, "
                "audit or settings data in; it cannot be a workflow input. Pick another file, or copy what "
                "you need into a sub-folder first."
            )


def resolve_file_paths(
    workspace_dir: Path,
    node_class: Any,
    inputs: dict[str, Any],
) -> dict[str, Any]:
    """Resolve relative file paths in inputs against the workspace root."""
    file_params = file_parameter_names(node_class)
    if not file_params:
        return inputs

    resolved = dict(inputs)
    for name in file_params:
        if name not in resolved:
            continue
        val = resolved[name]
        if isinstance(val, str):
            resolved[name] = resolve_single_path(workspace_dir, val)
        elif isinstance(val, (list, tuple)):
            resolved[name] = [
                resolve_single_path(workspace_dir, v) if isinstance(v, str) else v
                for v in val
            ]
    return resolved


def resolve_single_path(workspace_dir: Path, path_str: str) -> str:
    """Convert a relative path to absolute against the workspace root."""
    if not path_str or path_str.startswith("/") or path_str.startswith("~"):
        return path_str
    # Leave URLs and simple names alone
    if "://" in path_str or "/" not in path_str:
        return path_str
    # Try workspace_dir first
    abs_path = (workspace_dir / path_str).resolve()
    if abs_path.exists():
        return str(abs_path)
    # Fallback: resolve relative to cwd (repo root when server starts from repo)
    cwd_path = Path(path_str).resolve()
    if cwd_path.exists():
        return str(cwd_path)
    return path_str


def note_ignored_run_plumbing(ctx: ExecutionContext, names: list[str]) -> None:
    """Warn once per step, in its log and in the run's metadata, that the workflow's values for *names* were dropped.

    An older workflow that carries such a value still runs, in the step's
    own folder; the warning says why the value had no effect.
    """
    noted = ctx.run_metadata.setdefault("ignored_run_plumbing", [])
    if any(entry.get("node_id") == ctx.node_id for entry in noted):
        return
    message = (
        f"Ignored the workflow's value for {' and '.join(names)}: the engine sets "
        f"{'these' if len(names) > 1 else 'it'} itself, and the step works in its own folder."
    )
    noted.append({"node_id": ctx.node_id, "names": names, "message": message})
    ctx.log("warn", message)


def resolve_inputs(
    registry: Any,
    node_id: str,
    node: dict[str, Any],
    edge_map: dict[str, list[dict[str, Any]]],
    node_outputs: dict[str, dict[str, str]],
    workflow_parameters: dict[str, Any] | None = None,
    input_overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Resolve edge connections to actual values from upstream outputs."""
    inputs: dict[str, Any] = {}
    node_def_inputs = node.get("inputs", {})
    workflow_parameters = workflow_parameters or {}

    # Start with literal/default values from node definition
    for inp_name, inp_val in node_def_inputs.items():
        if isinstance(inp_val, dict) and "value" in inp_val:
            inputs[inp_name] = bind_workflow_parameters(inp_val["value"], workflow_parameters)
        else:
            inputs[inp_name] = bind_workflow_parameters(inp_val, workflow_parameters)

    # Fallback: use params if no inputs defined (frontend/template format)
    if not inputs:
        for pname, pval in node.get("params", {}).items():
            inputs[pname] = bind_workflow_parameters(pval, workflow_parameters)

    # Override with upstream connections.
    #
    # Multiple edges may target the SAME input port (fan-in), e.g. several
    # QC nodes feeding MultiQC's `reports`. For a LIST-typed port that
    # receives 2+ edges we ACCUMULATE the upstream values into a flat list;
    # the previous code did `inputs[tgt_port] = value` unconditionally, so
    # the last edge silently overwrote the rest (MultiQC then received only
    # one report and produced "No analysis results found"). A port with a
    # single edge is assigned its value directly — unchanged behaviour, so
    # this only affects genuine fan-in and can't perturb existing runs.
    list_ports = list_input_ports(registry, node)
    edge_count: dict[str, int] = {}
    for edge in edge_map.get(node_id, []):
        edge_count[edge_target_port(edge)] = edge_count.get(edge_target_port(edge), 0) + 1
    collected_list: dict[str, list[Any]] = {}
    for edge in edge_map.get(node_id, []):
        tgt_port = edge_target_port(edge)
        value = edge_value(edge, node_outputs)
        if value is NO_VALUE:
            continue
        if tgt_port in list_ports and edge_count.get(tgt_port, 0) > 1:
            bucket = collected_list.setdefault(tgt_port, [])
            if isinstance(value, (list, tuple)):
                bucket.extend(value)
            else:
                bucket.append(value)
        else:
            inputs[tgt_port] = value

    for port, values in collected_list.items():
        inputs[port] = values

    # Explicit per-node overrides win over everything resolved above
    # (used to map a subgraph's parent inputs onto its inner nodes).
    if input_overrides:
        node_overrides = input_overrides.get(node_id)
        if node_overrides:
            inputs.update(node_overrides)

    return inputs


def list_input_ports(registry: Any, node: dict[str, Any]) -> set[str]:
    """Names of this node's inputs whose declared type is a LIST type.

    Read from the node class's INPUT_TYPES via the registry; a port counts
    as a list when its type token contains 'LIST' (e.g. FILE_LIST,
    FASTQ_LIST) or its input metadata declares ``multiple=True``. The latter
    keeps the artifact type exact (for example FILE -> FILE) while still
    preserving all fan-in values. Returns an empty set when the
    class/registry is unavailable so behaviour is unchanged for unknown
    nodes.
    """
    spec = declared_input_types(node_class_for(registry, node))
    if spec is None:
        return set()
    ports: set[str] = set()
    for section in ("required", "optional"):
        for name, decl in (spec.get(section, {}) or {}).items():
            type_token = decl[0] if isinstance(decl, (list, tuple)) and decl else decl
            config = (
                decl[1]
                if isinstance(decl, (list, tuple))
                and len(decl) > 1
                and isinstance(decl[1], dict)
                else {}
            )
            if (
                isinstance(type_token, str)
                and "LIST" in type_token.upper()
            ) or config.get("multiple") is True:
                ports.add(name)
    return ports


def with_defaults(
    node: dict[str, Any],
    inputs: dict[str, Any],
    node_class: Any = None,
    workflow_parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fill in default parameter values from node definition."""
    params: dict[str, Any] = {}
    workflow_parameters = workflow_parameters or {}
    # Widget values / parameters
    widgets = node.get("widgets", {})
    params.update(bind_workflow_parameters(widgets, workflow_parameters))
    # Fallback: params from frontend/template format
    for pname, pval in node.get("params", {}).items():
        if pname not in params:
            params[pname] = bind_workflow_parameters(pval, workflow_parameters)
    # Pull defaults from node class INPUT_TYPES if available
    input_types = declared_input_types(node_class)
    if input_types is not None:
        try:
            for section in ("required", "optional", "hidden"):
                for name, spec in input_types.get(section, {}).items():
                    if name not in params and isinstance(spec, (list, tuple)) and len(spec) > 1:
                        config = spec[1]
                        if isinstance(config, dict) and "default" in config:
                            # INPUT_TYPES is shared between runs now, so a
                            # mutable default must not be handed out as is.
                            params[name] = copy.deepcopy(config["default"])
        except Exception:
            pass
    # Override with resolved inputs
    params.update(inputs)
    # Add metadata. Both keys are part of every node's cache key.
    params["_node_type"] = node.get("type", "unknown")
    params["_output_ports"] = list(node.get("outputs", {}).keys()) or ["default"]
    return params


def resolve_workflow_parameters(raw_parameters: Any, runtime_values: Any) -> dict[str, Any]:
    """Resolve workflow parameter definitions plus runtime overrides."""
    if raw_parameters in (None, {}):
        raw_parameters = []
    if runtime_values in (None, ""):
        runtime_values = {}
    if not isinstance(raw_parameters, list):
        raise ValueError("Workflow parameters must be a list")
    if not isinstance(runtime_values, dict):
        raise ValueError("Runtime workflow parameters must be an object")

    resolved: dict[str, Any] = {}
    missing_required: list[str] = []
    for index, parameter in enumerate(raw_parameters):
        if hasattr(parameter, "model_dump"):
            parameter = parameter.model_dump()
        if not isinstance(parameter, dict):
            raise ValueError(f"Workflow parameter at index {index} must be an object")
        name = str(parameter.get("name", "") or "").strip()
        if not name:
            raise ValueError(f"Workflow parameter at index {index} must have a non-empty name")

        if name in runtime_values:
            value = runtime_values[name]
        elif parameter.get("value") is not None:
            value = parameter.get("value")
        elif parameter.get("default") is not None:
            value = parameter.get("default")
        else:
            value = None

        if value is None and bool(parameter.get("required", False)):
            missing_required.append(name)
        elif value is not None:
            resolved[name] = value

    for name, value in runtime_values.items():
        key = str(name).strip()
        if key and key not in resolved:
            resolved[key] = value

    if missing_required:
        if len(missing_required) == 1:
            raise ValueError(f"Missing required workflow parameter: {missing_required[0]}")
        raise ValueError(f"Missing required workflow parameters: {', '.join(missing_required)}")
    return resolved


def bind_workflow_parameters(value: Any, parameters: dict[str, Any]) -> Any:
    """Recursively replace ``{{name}}`` workflow parameter placeholders."""
    if not parameters:
        return value
    if isinstance(value, dict):
        return {
            key: bind_workflow_parameters(item, parameters)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [bind_workflow_parameters(item, parameters) for item in value]
    if not isinstance(value, str):
        return value

    exact = re.fullmatch(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*\}\}", value)
    if exact:
        name = exact.group(1)
        if name not in parameters:
            return value
        return parameters[name]

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in parameters:
            return match.group(0)
        return str(parameters[name])

    return re.sub(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*\}\}", replace, value)
