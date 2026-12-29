"""RO-Crate run metadata with an experimental semantic-contract extension.

Actual executor records are preserved, and every output file is listed with
its hash: a single one, each of a list, and each in an output folder, up to
``FOLDER_FILES_LIMIT`` of the last kind in one record. What is left out is
counted in the record, on the folder and on the root. Static predictions
are distinguished from observed files. Workflow Run/Provenance Run profile
conformance and measured external binary versions are not asserted: their
additional requirements still need standards validation and runtime tracing.
"""

from __future__ import annotations

import json
import hashlib
import mimetypes
import os
import stat
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bionodulo.execution.cache import lies_in_a_step, output_paths
from bionodulo.nodes.semantic_contracts import UNKNOWN
from bionodulo.provenance.workflow_embed import SIDECAR_ENDING
from bionodulo.workflow.ui_nodes import is_ui_only
from bionodulo.workflow.workflow_file import workflow_for_result

RO_CRATE_CONTEXT = "https://w3id.org/ro/crate/1.1/context"
WORKFLOW_RUN_TERMS_CONTEXT = "https://w3id.org/ro/terms/workflow-run/context"
BIONODULO_TERMS_NAMESPACE = "https://github.com/Classacre/BioNodulo/terms/experimental#"
BIONODULO_PROFILE = "https://w3id.org/ro/terms/bionodulo/profile/0.1"
WORKFLOW_RUN_CRATE_PROFILE = "https://w3id.org/ro/wfrun/workflow/0.5"
PROVENANCE_RUN_CRATE_PROFILE = "https://w3id.org/ro/wfrun/provenance/0.5"

_BIONODULO_PREFIX = "bionodulo:"

# Of all output folders of a run together. 10,000 files take 6 MB of the record.
FOLDER_FILES_LIMIT = 10_000
_READ_AT_A_TIME = 1024 * 1024
# From this size on a person is told what the run still waits for.
_WORTH_A_WORD = 1024 * 1024 * 1024
# The hashes this app has worked out, by path, size, times and inode: a run whose steps
# are all taken from the store does not read a hundred gigabytes for its record again.
_HASHES: dict[tuple[Any, ...], str] = {}
_HASHES_KEPT = 50_000


def _sha256(path: Path, stopped: Callable[[], bool]) -> str | None:
    """The SHA-256 of *path*, or None when *stopped* says to leave off."""
    status = path.stat()
    name = (os.path.normcase(path), status.st_size, status.st_mtime_ns, status.st_ctime_ns, status.st_ino)
    if name in _HASHES:
        return _HASHES[name]
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_READ_AT_A_TIME):
            if stopped():
                return None
            digest.update(chunk)
    if len(_HASHES) >= _HASHES_KEPT:
        _HASHES.clear()
    _HASHES[name] = digest.hexdigest()
    return _HASHES[name]


class _OutputFiles:
    """The files and folders that the steps handed on, as entities of the record, each once.

    *runs* is the folder all runs work in. A folder outside the steps there is
    one the run was given, which can be a person's whole disk: it is named and
    not listed. A link counts as the folder it leads to. None lists every folder.
    """

    def __init__(self, graph: list[dict[str, Any]], runs: Path | None) -> None:
        self._graph = graph
        self._runs = None if runs is None else os.path.normcase(os.path.realpath(runs))
        self._paths: dict[str, Path] = {}
        self._entities: dict[str, dict[str, Any]] = {}
        self._to_list: dict[str, Path] = {}
        self._room = FOLDER_FILES_LIMIT
        self.handed_on: dict[str, None] = {}
        """The ids of what is an output itself. The files of a folder are parts of that folder."""
        self.left_out = 0

    def add(self, path: Path) -> str | None:
        """The id of the entity for the output *path*, or None when nothing is there. Raises OSError."""
        if path.is_dir():
            entity_id = self._add_folder(path)
        elif path.is_file():
            entity_id = self._add_file(path)
        else:
            return None
        self.handed_on[entity_id] = None
        return entity_id

    def entity(self, entity_id: str) -> dict[str, Any]:
        return self._entities[entity_id]

    def _note(self, entity_id: str, entity_type: str, **props: Any) -> dict[str, Any]:
        entity = self._entities[entity_id] = _entity(entity_id, entity_type, **props)
        self._graph.append(entity)
        return entity

    def _add_file(self, path: Path) -> str:
        real = path.resolve()
        file_id = real.as_uri()
        if file_id not in self._entities:
            size = real.stat().st_size
            self._paths[file_id] = real
            self._note(
                file_id, "File", name=path.name, contentSize=size,
                encodingFormat=mimetypes.guess_type(path.name)[0] or "application/octet-stream",
            )
        return file_id

    def _add_folder(self, path: Path) -> str:
        folder = path.resolve()
        folder_id = f"{folder.as_uri()}/"
        if folder_id in self._entities:
            return folder_id
        entity = self._note(folder_id, "Dataset", name=path.name or str(path))
        own_record = folder / "ro-crate" / "ro-crate-metadata.json"
        if (folder / "run_metadata.json").is_file() and own_record.is_file():
            entity["description"] = "The folder of an inner run, which has a record of its own. That record lists its files."
            entity["hasPart"] = [_ref(self._add_file(own_record))]
            return folder_id
        if self._runs is not None and not lies_in_a_step(str(folder), self._runs):
            entity["description"] = "A folder from outside the run. Its files are not listed."
            return folder_id
        self._to_list[folder_id] = folder
        return folder_id

    def list_folders(self) -> None:
        """Add the files of every folder. Done last: a file that is an output itself has its entity then, and takes no room."""
        for folder_id, folder in self._to_list.items():
            self._list(self._entities[folder_id], folder)

    def _list(self, entity: dict[str, Any], folder: Path) -> None:
        parts: list[dict[str, str]] = []
        left_out: dict[str, int] = {}

        def leave_out(why: str) -> None:
            left_out[why] = left_out.get(why, 0) + 1

        for root, folders, files in os.walk(folder, onerror=lambda _exc: leave_out("a folder cannot be read")):
            links = {name for name in folders if _leads_elsewhere(os.path.join(root, name))}
            for _link in links:
                leave_out("a link leads to another folder")
            folders[:] = sorted(set(folders) - links)
            names = set(files)
            for name in sorted(files):
                if name.endswith(SIDECAR_ENDING) and name.removesuffix(SIDECAR_ENDING) in names:
                    continue  # The workflow that a run writes beside a result is no work of the step.
                file = Path(root, name)
                try:
                    known = file.resolve().as_uri() in self._entities
                    if not stat.S_ISREG(file.stat().st_mode):
                        leave_out("it is no ordinary file")
                    elif known or self._room:
                        parts.append(_ref(self._add_file(file)))
                        self._room -= not known
                    else:
                        leave_out(f"a record lists at most {FOLDER_FILES_LIMIT:,} files of output folders")
                except OSError:
                    leave_out("it cannot be read")
        entity["hasPart"] = parts
        if left_out:
            count = sum(left_out.values())
            self.left_out += count
            entity[_BIONODULO_PREFIX + "filesLeftOut"] = count
            entity["description"] = f"Not listed here: {'; '.join(f'{n:,} ({why})' for why, n in left_out.items())}."

    def add_hashes(self, stopped: Callable[[], bool], log: Callable[[str], None]) -> None:
        """Read every file and add its hash, several side by side. An entity without one says why."""
        size = sum(self._entities[file_id]["contentSize"] for file_id in self._paths)
        if size >= _WORTH_A_WORD:
            log(f"Works out the checksums of {len(self._paths):,} files, {size / 1e9:.1f} GB, for the record of the run")

        def add_hash(file_id: str) -> None:
            entity = self._entities[file_id]
            try:
                digest = _sha256(self._paths[file_id], stopped)
            except OSError as exc:
                entity[_BIONODULO_PREFIX + "artifactReadError"] = str(exc)
                return
            if digest is None:
                entity["description"] = "Without a hash: the run was stopped while the hashes were worked out."
            else:
                entity[_BIONODULO_PREFIX + "sha256"] = digest

        with ThreadPoolExecutor(min(8, os.cpu_count() or 1), "record-of-the-run") as pool:
            list(pool.map(add_hash, self._paths))


def _leads_elsewhere(folder: str) -> bool:
    """Whether *folder* is a link or, on Windows, a junction, which os.walk would follow."""
    return os.path.islink(folder) or getattr(os.path, "isjunction", lambda _path: False)(folder)


def _entity(entity_id: str, entity_type: str | list[str], **props: Any) -> dict[str, Any]:
    entity: dict[str, Any] = {"@id": entity_id, "@type": entity_type}
    for key, value in props.items():
        if value is None:
            continue
        entity[key] = value
    return entity


def _ref(entity_id: str) -> dict[str, str]:
    return {"@id": entity_id}


def _step_time(record: dict[str, Any], written: str, older: str) -> Any:
    """A step's start or end as ISO 8601 in UTC.

    The engine records seconds since 1970 under ``written``; a summary that
    already holds the text under ``older`` is taken as it is.
    """
    seconds = record.get(written)
    if isinstance(seconds, (int, float)):
        return datetime.fromtimestamp(seconds, timezone.utc).isoformat()
    return record.get(older)


def _flatten_graph(graph: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """RO-Crate requires contextual entities at top level, linked by @id only."""
    flattened: list[dict[str, Any]] = []
    generated: list[dict[str, Any]] = []

    def value(item: Any) -> Any:
        if isinstance(item, list):
            return [value(member) for member in item]
        if isinstance(item, dict) and "@type" in item:
            entity_id = item.get("@id", f"#inline-property-{len(generated)}")
            entity = {"@id": entity_id, **item}
            generated.append(entity)
            for key in list(entity):
                if not key.startswith("@"):
                    entity[key] = value(entity[key])
            return _ref(entity_id)
        return item

    for entity in graph:
        flattened.append({key: value(item) if not key.startswith("@") else item for key, item in entity.items()})
    return flattened + generated


def _state_entity(
    state_id: str, state: dict[str, str]
) -> dict[str, Any]:
    """A reusable SemanticState contextual entity.

    Assembly values are opaque identifiers here (registry enums); richer
    crates would use Identifiers.org URIs [dossier 4.2].
    """
    properties = []
    for dimension, value in sorted(state.items()):
        if value == UNKNOWN:
            continue
        properties.append(
            {"@type": "PropertyValue", "name": dimension, "value": value}
        )
    return _entity(
        state_id,
        "bionodulo:SemanticState",
        **{_BIONODULO_PREFIX + "stateProperty": properties},
    )


def build_run_crate(
    workflow: dict[str, Any],
    *,
    run_summary: dict[str, Any] | None = None,
    node_metadata: dict[str, dict[str, Any]] | None = None,
    semantic_result: Any | None = None,
    agent_name: str = "BioNodulo",
    generated_at: datetime | None = None,
    runs: Path | None = None,
    stopped: Callable[[], bool] = lambda: False,
    log: Callable[[str], None] = lambda _message: None,
) -> dict[str, Any]:
    """Build a ro-crate-metadata.json payload for one workflow (run).

    ``workflow`` is a BioNodulo workflow dict (nodes + edges, either edge
    shape). ``run_summary`` optionally carries per-node execution records:
    ``{"nodes": {"<id>": {"status": "...", "started_at": ..., "finished_at": ...,
    "command": ...}}}``, as run_metadata.json does. ``semantic_result`` is a
    :class:`~bionodulo.workflow.semantic_checks.SemanticCheckResult`; its
    resolved states become ``bionodulo:hasSemanticState`` on outputs and its
    violations become failed ``ContractCheck`` records on the consuming
    action.

    Every file that a step handed on is read for its hash. *runs* is the
    folder all runs work in (see :class:`_OutputFiles`), *stopped* ends the
    reading early, and *log* is told when there is much to read.
    """
    run_summary = run_summary or {}
    node_metadata = node_metadata or {}
    timestamp = (generated_at or datetime.now(timezone.utc)).isoformat()
    workflow_name = workflow.get("name") or "BioNodulo workflow"
    metadata = run_summary.get("metadata") or run_summary
    runtime_nodes = run_summary.get("node_results") or {}
    run_nodes = metadata.get("nodes") or {}
    semantic_payload = semantic_result.to_dict() if hasattr(semantic_result, "to_dict") else semantic_result or metadata.get("semantics") or {}

    graph: list[dict[str, Any]] = []
    workflow_file_id = "workflow/bionodulo-workflow.json"

    # Metadata file descriptor + root dataset [P1].
    graph.append(
        _entity(
            "ro-crate-metadata.json",
            "CreativeWork",
            about=_ref("./"),
            conformsTo={"@id": "https://w3id.org/ro/crate/1.1"},
        )
    )
    graph.append(
        _entity(
            "./",
            "Dataset",
            name=f"{workflow_name} (BioNodulo run crate)",
            description=(
                "BioNodulo workflow run with semantic contract records."
            ),
            dateModified=timestamp,
            datePublished=timestamp,
            license="Reuse terms are unspecified; consult the data custodian.",
            conformsTo=[_ref("https://w3id.org/ro/crate/1.1")],
            **{_BIONODULO_PREFIX + "conformanceStatus": "Experimental extension; Workflow Run and Provenance Run profiles have not been validated"},
            mainEntity=_ref(workflow_file_id),
        )
    )
    # Related profiles are references, not a declaration of conformance.
    for profile_id, profile_name in (
        (WORKFLOW_RUN_CRATE_PROFILE, "Workflow Run Crate 0.5"),
        (PROVENANCE_RUN_CRATE_PROFILE, "Provenance Run Crate 0.5"),
        (BIONODULO_PROFILE, "BioNodulo Semantic Run Crate profile 0.1"),
    ):
        graph.append(
            _entity(
                profile_id,
                ["CreativeWork", "Profile"],
                name=profile_name,
            )
        )

    # The workflow itself as main entity [P6].
    graph.append(
        _entity(
            workflow_file_id,
            ["File", "SoftwareSourceCode", "ComputationalWorkflow"],
            name=workflow_name,
            programmingLanguage=_ref("#bionodulo-language"),
            encodingFormat="application/json",
        )
    )
    graph.append(_entity("#bionodulo-language", "ComputerLanguage", name="BioNodulo workflow JSON"))
    graph.append(_entity("#engine", "SoftwareApplication", name=agent_name))

    nodes = workflow.get("nodes", [])
    if isinstance(nodes, dict):
        node_list = [
            {"id": node_id, **(node if isinstance(node, dict) else {})}
            for node_id, node in nodes.items()
        ]
    else:
        node_list = [node for node in nodes if isinstance(node, dict) and node.get("id")]

    check_records: dict[str, list[dict[str, Any]]] = {}
    for index, check in enumerate(semantic_payload.get("checks", [])):
        check_records.setdefault(check["consumer_node"], []).append(_entity(
            f"#check-{index}", "bionodulo:ContractCheck",
            **{
                _BIONODULO_PREFIX + "dimension": check["dimension"],
                _BIONODULO_PREFIX + "expected": check["expected"],
                _BIONODULO_PREFIX + "observed": check["observed"],
                _BIONODULO_PREFIX + "status": check["status"],
                _BIONODULO_PREFIX + "evidenceKind": "static declared contract",
                "description": f"Edge {check['edge_id']}: {check['status']}",
            },
        ))
    if semantic_result is not None and not semantic_payload.get("checks"):
        for violation in getattr(semantic_result, "violations", []):
            check_records.setdefault(violation.consumer_node, []).append(
                _entity(
                    f"#check-{violation.edge_id}-{violation.dimension}",
                    "bionodulo:ContractCheck",
                    **{
                        _BIONODULO_PREFIX + "dimension": violation.dimension,
                        _BIONODULO_PREFIX + "expected": {
                            "@type": "PropertyValue",
                            "name": violation.dimension,
                            "value": violation.required_value,
                        },
                        _BIONODULO_PREFIX + "observed": {
                            "@type": "PropertyValue",
                            "name": violation.dimension,
                            "value": violation.observed_value,
                        },
                        _BIONODULO_PREFIX + "satisfiedBy": _ref(
                            BIONODULO_TERMS_NAMESPACE + "Violated"
                        ),
                        "description": violation.explanation(),
                    },
                )
            )

    mentions: list[dict[str, str]] = []
    emitted_tools: set[str] = set()
    output_files = _OutputFiles(graph, runs)
    known_state_ids: set[str] = set()
    for node in node_list:
        node_id = node["id"]
        node_type = node.get("type", node_id)
        if is_ui_only(node_type):
            continue
        meta = node_metadata.get(node_type, {})
        tool_ref = _ref(f"#tool-{node_type}")
        if node_type not in emitted_tools:
            # One tool entity per type; every run of that type references it
            # (duplicate @id values in @graph fail crate validation).
            emitted_tools.add(node_type)
            graph.append(
                _entity(
                    f"#tool-{node_type}",
                    "SoftwareApplication",
                    name=meta.get("display_name") or node_type,
                    softwareVersion=str(meta.get("version") or meta.get("git_commit") or "unknown"),
                    url=meta.get("documentation_url"),
                )
            )
        run_info = {**run_nodes.get(node_id, {}), **runtime_nodes.get(node_id, {})}
        status = run_info.get("status", "PotentialActionStatus")
        action_status = {"completed": "CompletedActionStatus", "cached": "CompletedActionStatus", "failed": "FailedActionStatus", "cancelled": "FailedActionStatus"}.get(status, status if status.endswith("ActionStatus") else "PotentialActionStatus")
        action_props: dict[str, Any] = {
            "instrument": tool_ref,
            "actionStatus": action_status,
            "startTime": _step_time(run_info, "started_at", "start_time"),
            "endTime": _step_time(run_info, "finished_at", "end_time"),
            "description": run_info.get("command"),
            "object": _ref(workflow_file_id),
            _BIONODULO_PREFIX + "executionStatus": status,
            "error": run_info.get("error"),
        }
        oci_runs = metadata.get("cwl_oci", {})
        oci_receipt = oci_runs.get(node_id) if isinstance(oci_runs, dict) else None
        if isinstance(oci_receipt, dict):
            for key in (
                "source_uri", "source_sha256", "source_docker_pull", "image_index", "image_platform",
                "cwltool_sha256", "docker_sha256", "nodejs_sha256", "docker_wrapper_sha256",
                "effective_source_sha256", "environment_digest", "contract_digest",
                "resource_cap_cores", "resource_cap_ram_mib",
            ):
                value = oci_receipt.get(key)
                if isinstance(value, str):
                    action_props[_BIONODULO_PREFIX + "oci" + key.title().replace("_", "")] = value
        checks = check_records.get(node_id)
        if checks:
            action_props[_BIONODULO_PREFIX + "hasContractCheck"] = [
                _ref(check["@id"]) for check in checks
            ]
            graph.extend(checks)
        action = _entity(f"#run-{node_id}", "CreateAction", **action_props)
        graph.append(action)
        mentions.append(_ref(f"#run-{node_id}"))

        if semantic_payload:
            states = semantic_payload.get("node_states", {}).get(node_id, {})
            for output_port, state in states.items():
                known = {
                    dimension: value
                    for dimension, value in state.items()
                    if value != UNKNOWN
                }
                if not known:
                    continue
                state_id = f"#state-{node_id}-{output_port}"
                graph.append(_state_entity(state_id, known))
                known_state_ids.add(state_id)
                graph.append(
                    _entity(
                        f"#output-{node_id}-{output_port}",
                        "PropertyValue",
                        name=f"{node_id}:{output_port}",
                        description="Static predicted output state, not proof that a file was produced",
                        **{_BIONODULO_PREFIX + "hasSemanticState": _ref(state_id)},
                    )
                )

        handed_on: dict[str, None] = {}
        for port, value in (run_info.get("outputs") or {}).items():
            for text in dict.fromkeys(output_paths(value)):
                try:
                    entity_id = output_files.add(Path(text))
                except OSError as exc:
                    action[_BIONODULO_PREFIX + "artifactReadError"] = str(exc)
                    continue
                if entity_id is None:
                    continue
                state_id = f"#state-{node_id}-{port}"
                if state_id in known_state_ids:
                    output_files.entity(entity_id)[_BIONODULO_PREFIX + "hasSemanticState"] = _ref(state_id)
                handed_on[entity_id] = None
        if handed_on:
            action["result"] = [*map(_ref, handed_on)]

    output_files.list_folders()
    output_files.add_hashes(stopped, log)
    root = graph[1]
    root["mentions"] = mentions
    root["hasPart"] = [_ref(workflow_file_id), *map(_ref, output_files.handed_on)]
    root[_BIONODULO_PREFIX + "folderFilesLimit"] = FOLDER_FILES_LIMIT
    if output_files.left_out:
        root[_BIONODULO_PREFIX + "filesLeftOut"] = output_files.left_out
    root[_BIONODULO_PREFIX + "semanticVerification"] = semantic_payload.get("verification", "unverified")
    if run_summary:
        status = run_summary.get("status") or metadata.get("status")
        graph.append(_entity(
            "#workflow-run", "CreateAction", name=workflow_name,
            instrument=_ref(workflow_file_id), agent=_ref("#engine"),
            actionStatus={"completed": "CompletedActionStatus", "failed": "FailedActionStatus", "cancelled": "FailedActionStatus"}.get(status, "PotentialActionStatus"),
            result=[*map(_ref, output_files.handed_on)],
        ))
        mentions.append(_ref("#workflow-run"))

    return {
        "@context": [
            RO_CRATE_CONTEXT,
            WORKFLOW_RUN_TERMS_CONTEXT,
            {"bionodulo": BIONODULO_TERMS_NAMESPACE},
        ],
        "@graph": _flatten_graph(graph),
    }


def write_run_crate(
    directory: str | Path,
    workflow: dict[str, Any],
    *,
    registry: Any = None,
    **kwargs: Any,
) -> Path:
    """Write a crate directory: the workflow file plus its metadata.

    ``registry`` is the node registry of the run (see :func:`workflow_for_result`).
    """
    # The crate's metadata and its workflow file describe the same object.
    workflow = workflow_for_result(workflow, registry)
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    workflow_file = target / "workflow" / "bionodulo-workflow.json"
    workflow_file.parent.mkdir(parents=True, exist_ok=True)
    workflow_file.write_text(
        json.dumps(workflow, indent=2, sort_keys=True), encoding="utf-8"
    )
    crate = build_run_crate(workflow, **kwargs)
    metadata_file = target / "ro-crate-metadata.json"
    metadata_file.write_text(
        json.dumps(crate, indent=2, sort_keys=True), encoding="utf-8"
    )
    return metadata_file
