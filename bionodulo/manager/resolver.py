"""Workflow dependency resolution for BioNodulo.

Scans workflows for node types, executables, and Python packages,
then returns what is required and how to obtain it.
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import sys
import tempfile
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from bionodulo.environments.constants import brings_r_package, conda_package_for_program, normalize_conda_package
from bionodulo.environments.custom_steps import is_custom_step, packages_a_step_names
from bionodulo.environments.lockfiles import is_env_ready
from bionodulo.environments.pixi import explain_linux_only, explain_refused_tools
from bionodulo.environments.plan import (
    MAC_PLATFORMS,
    WorkflowEnvironmentPlan,
    get_environment_plan_id,
    needs_own_solve,
    node_environment_name,
    node_packages,
    nodes_that_run_on,
    runs_on,
    workflow_to_environment_plan,
)
from bionodulo.environments.provision import platform_to_install
from bionodulo.environments.store import get_env_dir, remembered_refusal
from bionodulo.manager.requirements_file import REQUIREMENTS_FILE, install_command, missing_requirements
from bionodulo.nodes.command_node import CommandNode
from bionodulo.workflow.ui_nodes import is_ui_only
from bionodulo.workflow.validation import (
    MAX_SUBGRAPH_DEPTH,
    SUBGRAPH_NODE_TYPE,
    running_steps,
    subgraph_inner_workflow,
)

logger = logging.getLogger(__name__)

_BIOCONDUCTOR_R_PACKAGES = frozenset({
    "deseq2", "edger", "limma", "biostrings", "genomicranges", "rtracklayer", "complexheatmap", "summarizedexperiment",
    "tximport", "ape", "phyloseq", "variantannotation",
})


def _is_declarative_cwl_class(node_class: Any) -> bool:
    """Return whether *node_class* is bound to the shared CWL runtime."""
    # Builtin nodes carry no contract; return before the contract layer is
    # imported, which costs about a second on a cold process.
    spec = getattr(node_class, "CONTRACT_SPEC", None)
    if spec is None:
        return False
    try:
        from bionodulo.nodes.contract.cwl_factories import (
            CWL_OCI_FACTORY,
            CWL_REFERENCE_FACTORY,
            DECLARATIVE_CWL_FACTORY,
        )

        return (
            spec.cwl_invocation is not None
            and spec.execution_factory == DECLARATIVE_CWL_FACTORY
        ) or (
            spec.cwl_reference is not None
            and spec.execution_factory == CWL_REFERENCE_FACTORY
        ) or (
            spec.cwl_oci is not None
            and spec.execution_factory == CWL_OCI_FACTORY
        )
    except AttributeError:
        return False


def _verify_declarative_stdout_workspace(spec: Any, workspace_dir: str | Path) -> None:
    """Require the selected filesystem to support safe stdout publication."""
    from bionodulo.nodes.contract.artifacts import Cardinality
    from bionodulo.nodes.contract.outputs import (
        OutputSpec,
        StdoutCollector,
        collect_outputs,
    )

    if not any(isinstance(output.collector, StdoutCollector) for output in spec.outputs):
        return
    workspace = Path(workspace_dir).expanduser().absolute()
    try:
        workspace.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".cwl-stdout-capability-", dir=workspace) as temporary:
            probe = OutputSpec(
                port_id="stdout_capability_probe",
                artifact_type="artifact.file",
                cardinality=Cardinality.ONE,
                collector=StdoutCollector(
                    relative_path="stdout-capability-probe.bin",
                    maximum_bytes=1,
                ),
            )
            collect_outputs(
                (probe,),
                temporary,
                stdout=b"x",
                stdout_truncated=False,
            )
    except (OSError, ValueError) as error:
        raise RuntimeError(
            "selected workspace filesystem cannot safely publish declarative CWL stdout; "
            "use a writable native Linux filesystem workspace (for example under /tmp or /opt), "
            f"not a Windows-mounted path: {error}"
        ) from error


async def _verify_declarative_cwl_class(
    node_class: Any,
    workspace_dir: str | Path,
) -> str | None:
    """Verify one configured native CWL runtime without invoking the legacy solver.

    A ``None`` result means that the current host can execute the bound node
    through the exact executable in its configured prefix.  An error string is deliberately
    fail-closed and becomes a workflow resolution error.
    """
    try:
        if getattr(node_class.CONTRACT_SPEC, "cwl_oci", None) is not None:
            from bionodulo.nodes.cwl_oci_runtime import configured_oci_runtime, prove_oci_runtime

            spec = node_class.CONTRACT_SPEC
            metadata = getattr(node_class, "ENVIRONMENT", None)
            if not isinstance(metadata, dict) or metadata.get("type") != "declarative_oci":
                raise RuntimeError("bound OCI node is missing container environment metadata")
            if metadata.get("name") != spec.environment.environment_id:
                raise RuntimeError("bound OCI environment ID differs from contract")
            if metadata.get("digest") != spec.environment.environment_digest():
                raise RuntimeError("bound OCI environment digest differs from contract")
            spec.cwl_oci.verify_source()
            prove_oci_runtime(spec.cwl_oci, configured_oci_runtime())
            _verify_declarative_stdout_workspace(spec, workspace_dir)
            return None
        if getattr(node_class.CONTRACT_SPEC, "cwl_reference", None) is not None:
            from bionodulo.nodes.cwl_reference_runtime import verify_reference_runtime
            spec = node_class.CONTRACT_SPEC
            metadata = getattr(node_class, "ENVIRONMENT", None)
            if not isinstance(metadata, dict) or metadata.get("type") != "declarative_cwl":
                raise RuntimeError("bound node is missing declarative CWL environment metadata")
            if metadata.get("name") != spec.environment.environment_id:
                raise RuntimeError("bound node environment ID does not match its contract")
            if metadata.get("digest") != spec.environment.environment_digest():
                raise RuntimeError("bound node environment digest does not match its contract")
            await verify_reference_runtime(spec, workspace_dir=workspace_dir)
            return None
        from bionodulo.execution.subprocess_runner import run_subprocess
        from bionodulo.nodes.declarative_cwl import (
            PROBE_TIMEOUT_SECONDS,
            _assert_supported_host,
            _environment_digest,
            _locked_executable,
            _probe_for,
            _sha256_file,
            _validate_bound_spec,
        )

        spec = _validate_bound_spec(node_class.CONTRACT_SPEC)
        declared_digest = _environment_digest(spec)
        environment = spec.environment
        assert environment is not None
        metadata = getattr(node_class, "ENVIRONMENT", None)
        if type(metadata) is not dict or metadata.get("type") != "declarative_cwl":
            raise RuntimeError("bound node is missing declarative CWL environment metadata")
        if metadata.get("name") != environment.environment_id:
            raise RuntimeError("bound node environment ID does not match its contract")
        if metadata.get("digest") != declared_digest:
            raise RuntimeError("bound node environment digest does not match its contract")

        _assert_supported_host(spec)
        _verify_declarative_stdout_workspace(spec, workspace_dir)
        probe = _probe_for(spec)
        if probe.fingerprint is None:
            raise RuntimeError("native declarative CWL probe has no executable fingerprint")
        executable = _locked_executable(spec, probe)
        identity = _verified_executable_identity(executable, probe)
        if identity in _VERIFIED_EXECUTABLES:
            return None
        actual_digest = await asyncio.to_thread(_sha256_file, executable)
        if actual_digest != probe.fingerprint:
            raise RuntimeError(
                f"executable fingerprint mismatch: expected {probe.fingerprint}, got {actual_digest}"
            )
        result = await run_subprocess(
            [str(executable), *probe.version_arguments],
            cwd=executable.parent,
            timeout=PROBE_TIMEOUT_SECONDS,
            node_id=str(getattr(node_class, "NODE_ID", "declarative-cwl-readiness")),
        )
        combined = "\n".join((str(result.get("stdout", "")), str(result.get("stderr", ""))))
        for line in combined.splitlines():
            if not line.startswith(probe.version_line_prefix):
                continue
            remainder = line[len(probe.version_line_prefix) :].strip()
            if remainder and remainder.split(maxsplit=1)[0] == probe.expected_version:
                # A file changed while it was being checked is checked again next time.
                if _verified_executable_identity(executable, probe) == identity:
                    _remember_verified_executable(identity)
                return None
        raise RuntimeError(
            f"executable probe {probe.probe_id!r} did not report locked version "
            f"{probe.expected_version!r}"
        )
    except Exception as error:
        return str(error)


# Executables whose fingerprint and version were proven, by their file identity
# and the probe they passed. No expiry: a replaced or edited executable has
# another identity and is proven again, and failures are never remembered.
_VERIFIED_EXECUTABLES: OrderedDict[tuple[Any, ...], None] = OrderedDict()
_VERIFIED_EXECUTABLES_MAX = 256


def _verified_executable_identity(executable: Path, probe: Any) -> tuple[Any, ...]:
    stat = executable.stat()
    return (
        str(executable),
        stat.st_mtime_ns,
        stat.st_size,
        stat.st_dev,
        stat.st_ino,
        probe.fingerprint,
        probe.expected_version,
        probe.version_line_prefix,
        tuple(probe.version_arguments),
    )


def _remember_verified_executable(identity: tuple[Any, ...]) -> None:
    _VERIFIED_EXECUTABLES[identity] = None
    _VERIFIED_EXECUTABLES.move_to_end(identity)
    while len(_VERIFIED_EXECUTABLES) > _VERIFIED_EXECUTABLES_MAX:
        _VERIFIED_EXECUTABLES.popitem(last=False)


def build_node_manifest(
    workflow: dict[str, Any],
    registry: Any,
) -> dict[str, dict[str, Any]]:
    """Build a manifest of all node types used in a workflow.

    Captures metadata at save time so missing nodes can be resolved
    even if they are later uninstalled.
    """
    manifest: dict[str, dict[str, Any]] = {}
    nodes = workflow.get("nodes", [])
    if isinstance(nodes, dict):
        nodes = nodes.values()

    seen: set[str] = set()
    for node in nodes:
        if isinstance(node, dict):
            node_type = node.get("type", "")
        else:
            node_type = getattr(node, "type", "")
        if not node_type or node_type in seen:
            continue
        seen.add(node_type)

        entry: dict[str, Any] = {"type": node_type}

        if registry is not None and hasattr(registry, "get"):
            node_class = registry.get(node_type)
            if node_class is not None:
                entry["display_name"] = getattr(node_class, "DISPLAY_NAME", node_type)
                entry["category"] = getattr(node_class, "CATEGORY", "")
                entry["version"] = getattr(node_class, "VERSION", "")
                if hasattr(node_class, "lifecycle_metadata"):
                    entry["lifecycle"] = node_class.lifecycle_metadata()
                if hasattr(node_class, "versioning_metadata"):
                    entry["versioning"] = node_class.versioning_metadata()
                entry["git_url"] = getattr(node_class, "GIT_URL", "")
                entry["git_commit"] = getattr(node_class, "GIT_COMMIT", "")
                entry["required_executables"] = getattr(
                    node_class, "REQUIRED_EXECUTABLES", []
                )
                entry["required_r_packages"] = getattr(
                    node_class, "REQUIRED_R_PACKAGES", []
                )
                entry["builtin"] = getattr(node_class, "__module__", "").startswith(
                    "bionodulo.nodes.builtin"
                )
                entry["python_class"] = (
                    f"{node_class.__module__}.{node_class.__name__}"
                )
            else:
                # Node not registered — try to get info from the node's stored node_info
                node_info = node.get("node_info", {}) if isinstance(node, dict) else {}
                if node_info:
                    entry["display_name"] = node_info.get("display_name", node_type)
                    entry["category"] = node_info.get("category", "")
                    entry["version"] = node_info.get("version", "")
                    entry["lifecycle"] = node_info.get("lifecycle", {})
                    entry["versioning"] = node_info.get("versioning", {})
                    entry["git_url"] = node_info.get("git_url", "")
                    entry["git_commit"] = node_info.get("git_commit", "")
                    package_info = node_info.get("custom_node_package", {})
                    if isinstance(package_info, dict):
                        entry["requirements"] = [
                            str(req)
                            for req in package_info.get("requirements", [])
                            if req
                        ]
                    entry["required_executables"] = node_info.get(
                        "required_executables", []
                    )
                    entry["required_r_packages"] = node_info.get(
                        "required_r_packages", []
                    )
                    entry["builtin"] = node_info.get("builtin", False)

        manifest[node_type] = entry

    return manifest


@dataclass
class MissingNode:
    """A custom node type that is not currently registered."""

    node_type: str
    git_url: str = ""
    git_commit: str = ""
    requirements: list[str] = field(default_factory=list)
    message: str = ""


@dataclass
class MissingExecutable:
    """An external tool executable that is not available."""

    name: str
    conda_package: str = ""
    node_types: list[str] = field(default_factory=list)
    message: str = ""


@dataclass
class MissingPackage:
    """A Python package that needs installation."""

    name: str
    source: str = "pip"  # pip or conda
    node_types: list[str] = field(default_factory=list)
    message: str = ""


@dataclass
class MissingRPackage:
    """An R package that needs installation."""

    name: str
    source: str = "cran"  # cran or bioconductor
    node_types: list[str] = field(default_factory=list)
    message: str = ""
    # False when the workflow's environment does not hold it: the step has to name its conda package.
    installable: bool = True


@dataclass
class LinuxOnlyStep:
    """A step that would run and that this computer, a Mac, cannot run whatever is installed."""

    # Inside a subgraph ``<subgraph id>/<step id>``.
    node_id: str
    node_type: str
    # ``LINUX_ONLY`` of its class: the editor says some reasons in the person's language.
    reason: str
    message: str


@dataclass
class ResolutionReport:
    """Complete resolution report for a workflow."""

    missing_nodes: list[MissingNode] = field(default_factory=list)
    missing_executables: list[MissingExecutable] = field(default_factory=list)
    missing_packages: list[MissingPackage] = field(default_factory=list)
    missing_r_packages: list[MissingRPackage] = field(default_factory=list)
    linux_only_steps: list[LinuxOnlyStep] = field(default_factory=list)
    required_packages: list[str] = field(default_factory=list)
    env_id: str = ""
    env_ready: bool = False
    env_isolation: str = "auto"
    declarative_runtime_required: bool = False
    declarative_runtime_ready: bool = False
    legacy_runtime_required: bool = True
    installable: bool = True
    # The platform of this Mac when no lock covers it: whether every tool
    # exists for it is found out by the installation.
    own_platform: str = ""
    # What the solver refused for it lately, in the groups of provision.tools_refused_for.
    refused_tools: list[list[str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def has_issues(self) -> bool:
        return bool(self.linux_only_steps) or self._lacks_something

    @property
    def _lacks_something(self) -> bool:
        return bool(
            self.missing_nodes
            or self.missing_executables
            or self.missing_packages
            or self.missing_r_packages
            or self.errors
        )

    @property
    def execution_ready(self) -> bool:
        """Separate the selected runtime's readiness from Pixi installation.

        Host execution is permitted only when explicitly selected and no
        package environment needs verification. A ready Pixi environment does
        not prove those packages are available to the host interpreter.
        """
        return self.rest_ready and not self.linux_only_steps

    @property
    def rest_ready(self) -> bool:
        """Whether every step can run but those in ``linux_only_steps``: nothing is left to install for a run without them."""
        if self._lacks_something:
            return False
        if self.declarative_runtime_required and not self.declarative_runtime_ready:
            return False
        if self.env_isolation == "off":
            return not self.required_packages
        if self.env_isolation not in {"auto", "always"}:
            return False
        return not self.legacy_runtime_required or self.env_ready

    @property
    def summary(self) -> str:
        parts: list[str] = []
        if self.missing_nodes:
            parts.append(f"{len(self.missing_nodes)} node(s)")
        if self.missing_executables:
            parts.append(f"{len(self.missing_executables)} tool(s)")
        if self.missing_packages:
            parts.append(f"{len(self.missing_packages)} Python package(s)")
        if self.missing_r_packages:
            parts.append(f"{len(self.missing_r_packages)} R package(s)")
        if self.refused_tools:
            parts.append(explain_refused_tools(self.refused_tools, self.own_platform))
        if self.env_isolation == "off" and self.required_packages:
            parts.append("host package requirements are unverified; select an isolated environment")
        elif not self.env_ready and self.required_packages:
            parts.append(f"env not ready ({len(self.required_packages)} packages)")
        elif not self.env_ready and self.env_isolation != "off" and self.legacy_runtime_required:
            parts.append("workflow environment is not installed")
        messages = dict.fromkeys(step.message for step in self.linux_only_steps)
        parts.extend(
            f"{', '.join(step.node_id for step in self.linux_only_steps if step.message == message)}: {message}"
            for message in messages
        )
        parts.extend(self.errors)
        return ", ".join(parts) if parts else "All dependencies satisfied"

    def to_dict(self) -> dict[str, Any]:
        return {
            "missing_nodes": [
                {
                    "node_type": n.node_type,
                    "git_url": n.git_url,
                    "git_commit": n.git_commit,
                    "requirements": n.requirements,
                    "message": n.message,
                }
                for n in self.missing_nodes
            ],
            "missing_executables": [
                {
                    "name": e.name,
                    "conda_package": e.conda_package,
                    "node_types": e.node_types,
                    "message": e.message,
                }
                for e in self.missing_executables
            ],
            "missing_packages": [
                {
                    "name": p.name,
                    "source": p.source,
                    "node_types": p.node_types,
                    "message": p.message,
                }
                for p in self.missing_packages
            ],
            "missing_r_packages": [
                {
                    "name": p.name,
                    "source": p.source,
                    "node_types": p.node_types,
                    "message": p.message,
                    "installable": p.installable,
                }
                for p in self.missing_r_packages
            ],
            "linux_only_steps": [asdict(step) for step in self.linux_only_steps],
            "required_packages": self.required_packages,
            "env_id": self.env_id,
            "env_ready": self.env_ready,
            "env_isolation": self.env_isolation,
            "declarative_runtime_required": self.declarative_runtime_required,
            "declarative_runtime_ready": self.declarative_runtime_ready,
            "legacy_runtime_required": self.legacy_runtime_required,
            "execution_ready": self.execution_ready,
            "rest_ready": self.rest_ready,
            "installable": self.installable,
            "own_platform": self.own_platform,
            "refused_tools": self.refused_tools,
            "errors": self.errors,
            "has_issues": self.has_issues,
            "summary": self.summary,
        }


def _missing_python_packages(node_type: str, node_class: Any, registry: Any) -> list[MissingPackage]:
    """What the ``requirements.txt`` beside a custom step names and the app's Python, which runs the step, lacks."""
    source = getattr(sys.modules.get(node_class.__module__), "__file__", None)
    path = Path(source).with_name(REQUIREMENTS_FILE) if source else None
    if path is None or not path.is_file():
        return []
    try:
        missing = missing_requirements(path)
        # The program a command step starts comes from the workflow's environment, with these packages.
        in_environment: set[str] = set()
        if missing and issubclass(node_class, CommandNode):
            in_environment = node_packages({"type": node_type}, registry)[0]
    except (OSError, ValueError) as exc:
        logger.warning("Could not read %s of the custom step '%s': %s", path, node_type, exc)
        return []
    return [
        MissingPackage(
            name=lack.name,
            source="pip",
            node_types=[node_type],
            message=(
                f"{path.name} asks for {lack.wanted}, and the Python that runs BioNodulo has "
                f"{f'version {lack.installed}' if lack.installed else 'none'}. Install it with: {install_command(path)} "
                "and start BioNodulo again. A program from conda belongs in REQUIRED_CONDA_PACKAGES of the step instead."
            ),
        )
        for lack in missing
        if normalize_conda_package(lack.name) not in in_environment
    ]


async def _resolve_node_type(
    node_type: str,
    node_ids: list[str],
    registry: Any,
    manifest: dict[str, Any],
) -> tuple[
    list[MissingNode],
    list[MissingExecutable],
    list[MissingPackage],
    dict[str, list[str]],
]:
    """Resolve dependencies for a single node type.

    Returns missing nodes, required executables (for later filtering),
    missing packages, and a map of R packages to the node types that require them.
    """
    missing_nodes: list[MissingNode] = []
    required_executables: list[MissingExecutable] = []
    missing_packages: list[MissingPackage] = []
    r_packages_to_check: dict[str, list[str]] = {}

    node_class = None
    if registry is not None and hasattr(registry, "get"):
        node_class = registry.get(node_type)

    if node_class is None:
        manifest_entry = manifest.get(node_type, {})
        git_url = manifest_entry.get("git_url", "")
        git_commit = manifest_entry.get("git_commit", "")
        requirements = manifest_entry.get("requirements", [])
        if not isinstance(requirements, list):
            requirements = []

        if git_url:
            msg = f"Custom node '{node_type}' is not installed. Source: {git_url}"
        else:
            msg = (
                f"Custom node '{node_type}' is not installed and no git URL "
                f"was recorded in the workflow manifest."
            )

        missing_nodes.append(
            MissingNode(
                node_type=node_type,
                git_url=git_url,
                git_commit=git_commit,
                requirements=[str(req) for req in requirements if req],
                message=msg,
            )
        )
        return missing_nodes, required_executables, missing_packages, r_packages_to_check

    # Collect required executables (availability checked later against env)
    executables = getattr(node_class, "REQUIRED_EXECUTABLES", [])
    conda_packages = getattr(node_class, "REQUIRED_CONDA_PACKAGES", [])
    if is_custom_step(node_class):
        try:
            conda_packages = packages_a_step_names(node_class)[0]
        except ValueError:
            conda_packages = []  # the environment plan refuses the workflow with the reason

    for exe in executables:
        conda_pkg = ""
        if conda_packages:
            conda_pkg = conda_packages[0]
        else:
            conda_pkg = conda_package_for_program(exe)

        required_executables.append(
            MissingExecutable(
                name=exe,
                conda_package=conda_pkg,
                node_types=[node_type],
                message=f"Executable '{exe}' required by '{node_type}'",
            )
        )

    # Collect required R packages for later batch check
    r_packages = getattr(node_class, "REQUIRED_R_PACKAGES", [])
    for pkg in r_packages:
        r_packages_to_check.setdefault(pkg, []).append(node_type)

    if is_custom_step(node_class):
        missing_packages = _missing_python_packages(node_type, node_class, registry)

    return missing_nodes, required_executables, missing_packages, r_packages_to_check


def _collect_node_type_usages(
    workflow: dict[str, Any],
    usages: dict[str, list[str]],
    *,
    id_prefix: str = "",
    depth: int = 0,
) -> None:
    """Map every node type that will execute to the ids of the nodes using it.

    Notes and group frames are drawn by the editor and never run, so they
    need nothing installed. A ``subgraph`` node is a container: what it needs
    is what its embedded workflow needs, so that workflow is walked instead.
    Inner ids are reported as ``<subgraph_id>/<inner_id>``.
    """
    nodes = workflow.get("nodes", [])
    if isinstance(nodes, dict):
        nodes = list(nodes.values())
    if not isinstance(nodes, (list, tuple)):
        return
    for node in nodes:
        if isinstance(node, dict):
            node_type = node.get("type", "")
            node_id = node.get("id", "")
        else:
            node_type = getattr(node, "type", "")
            node_id = getattr(node, "id", "")
        if not node_type or is_ui_only(node_type):
            continue
        if node_type == SUBGRAPH_NODE_TYPE:
            inner_workflow = subgraph_inner_workflow(node)
            # Validation reports a missing embedded workflow or one nested
            # beyond the depth limit; there is nothing to install for either.
            if inner_workflow is not None and depth < MAX_SUBGRAPH_DEPTH:
                _collect_node_type_usages(
                    inner_workflow,
                    usages,
                    id_prefix=f"{id_prefix}{node_id}/",
                    depth=depth + 1,
                )
            continue
        usages.setdefault(node_type, []).append(f"{id_prefix}{node_id}")


def _needs_workflow_environment(workflow: dict[str, Any], registry: Any, platform: str) -> bool:
    """Whether a step of *workflow* runs with packages of the workflow's own environment.

    A step without packages, builtin or not, runs in the app process or starts
    a program no environment brings: an empty Pixi install would add nothing
    to it. A declarative CWL step has a runtime of its own.
    """
    for node in nodes_that_run_on(workflow, registry, platform):
        packages, node_class = node_packages(node, registry)
        if node_class is None or (packages and not _is_declarative_cwl_class(node_class)):
            return True
    return False


def _unlisted_r_packages(
    workflow: dict[str, Any], registry: Any, plan: WorkflowEnvironmentPlan, platform: str,
) -> dict[str, list[str]]:
    """The R packages custom steps name that the environment of the step does not hold, with the types of the steps.

    The plan leaves out a name the app's table lacks. Builtin steps are
    checked against that table by the tests of the library.
    """
    unlisted: dict[str, list[str]] = {}
    for node in nodes_that_run_on(workflow, registry, platform):
        packages, node_class = node_packages(node, registry)
        if not is_custom_step(node_class):
            continue
        node_type = node.get("type", "") if isinstance(node, dict) else node.type
        held = plan.packages_for(node_environment_name(node_class, packages) or "default")
        for name in getattr(node_class, "REQUIRED_R_PACKAGES", []):
            if not brings_r_package(name, held) and node_type not in unlisted.setdefault(name, []):
                unlisted[name].append(node_type)
    return unlisted


def _r_package_source(name: str) -> str:
    return "bioconductor" if name.lower() in _BIOCONDUCTOR_R_PACKAGES else "cran"


def _linux_only_steps(workflow: dict[str, Any], registry: Any, platform: str) -> list[LinuxOnlyStep]:
    """The steps of *workflow* that a run would start and that cannot run on *platform*, a muted one left out."""
    steps: list[LinuxOnlyStep] = []
    for hosts, graph, node_id, _values in running_steps(workflow, registry):
        node_class = graph.node_class(node_id)
        if not runs_on(node_class, platform):
            reason = node_class.LINUX_ONLY
            steps.append(
                LinuxOnlyStep("/".join((*hosts, node_id)), graph.node_type(node_id), reason, explain_linux_only(reason))
            )
    return steps


async def resolve_workflow_async(
    workflow: dict[str, Any],
    registry: Any,
    workspace_dir: str | Path = "./workspace",
    *,
    env_isolation: str = "auto",
) -> ResolutionReport:
    """Resolve the dependencies of a workflow; what :func:`resolve_workflow` runs, for callers already on an event loop."""
    report = ResolutionReport(env_isolation=env_isolation)
    from bionodulo.nodes.registry_catalog import registry_execution_blockers

    blockers = registry_execution_blockers(workflow, registry)
    if blockers:
        report.errors.extend(blockers)
        report.installable = False
        report.legacy_runtime_required = False
        return report
    if env_isolation not in {"auto", "always", "off"}:
        report.errors.append(f"Unsupported environment isolation mode: {env_isolation}")

    node_type_usages: dict[str, list[str]] = {}
    _collect_node_type_usages(workflow, node_type_usages)
    platform = platform_to_install()
    if platform in MAC_PLATFORMS and registry is not None and hasattr(registry, "get"):
        # What such a step needs is not looked for: the step cannot run here with it either.
        report.linux_only_steps = _linux_only_steps(workflow, registry, platform)
        node_type_usages = {
            node_type: ids for node_type, ids in node_type_usages.items() if runs_on(registry.get(node_type), platform)
        }

    manifest = workflow.get("node_manifest", {})
    if not isinstance(manifest, dict) or not manifest:
        manifest = build_node_manifest(workflow, registry)

    # Run checks for each node type concurrently
    coros = [
        _resolve_node_type(node_type, node_ids, registry, manifest)
        for node_type, node_ids in node_type_usages.items()
    ]

    results = await asyncio.gather(*coros, return_exceptions=True)

    r_packages_to_check: dict[str, list[str]] = {}

    for result in results:
        if isinstance(result, BaseException):
            logger.warning("Node-type resolution failed: %s", result)
            report.errors.append(str(result))
            continue

        missing_nodes, missing_executables, missing_packages, node_r_pkgs = result
        report.missing_nodes.extend(missing_nodes)
        report.missing_executables.extend(missing_executables)
        report.missing_packages.extend(missing_packages)

        for r_package_name, node_types in node_r_pkgs.items():
            r_packages_to_check.setdefault(r_package_name, []).extend(node_types)

    # Declarative CWL nodes run from separately realized, descriptor-bound
    # prefixes. Verify those prefixes directly instead of asking the legacy
    # Pixi planner to solve their packages into a second environment.
    declarative_classes: dict[str, Any] = {}
    if registry is not None and hasattr(registry, "get"):
        for node_type in node_type_usages:
            node_class = registry.get(node_type)
            if node_class is not None and _is_declarative_cwl_class(node_class):
                declarative_classes[node_type] = node_class
    declarative_results = await asyncio.gather(
        *(
            _verify_declarative_cwl_class(node_class, workspace_dir)
            for node_class in declarative_classes.values()
        )
    )
    report.declarative_runtime_required = bool(declarative_classes)
    report.declarative_runtime_ready = bool(declarative_classes) and all(
        error is None for error in declarative_results
    )
    for node_type, error in zip(declarative_classes, declarative_results, strict=True):
        if error is not None:
            report.errors.append(f"declarative CWL runtime for {node_type!r} is not ready: {error}")
            report.installable = False

    # If any node was missing without a git URL, mark as not installable
    if any(not n.git_url for n in report.missing_nodes):
        report.installable = False

    # Build required packages list and env status
    try:
        environment_plan = workflow_to_environment_plan(workflow, registry, platform)
        report.legacy_runtime_required = _needs_workflow_environment(workflow, registry, platform)
    except ValueError as exc:
        # Nothing can be looked up or installed before the step that says this is put right.
        report.errors.append(str(exc))
        report.installable = False
        report.missing_executables = []
        return report
    report.required_packages = list(environment_plan.all_packages)
    report.env_id = get_environment_plan_id(environment_plan)
    env_dir = get_env_dir(report.env_id, workspace_dir)
    report.env_ready = is_env_ready(env_dir, environment_plan.environment_names)
    unlisted_r_packages = _unlisted_r_packages(workflow, registry, environment_plan, platform)
    if (report.missing_packages or unlisted_r_packages or report.linux_only_steps) and (
        report.env_ready or not environment_plan.environment_names
    ):
        # An install fills the workflow's environment with what its plan holds, and leaves the app's own Python alone.
        # Nor does it bring a step to a Mac that runs on Linux only.
        report.installable = False
    if report.required_packages and not report.env_ready and needs_own_solve(report.env_id, platform):
        report.own_platform = platform
        report.refused_tools = remembered_refusal(env_dir, platform)
        if report.refused_tools:
            report.installable = False

    # Filter executables: available if on PATH or in ready env
    deduped_exes: dict[str, MissingExecutable] = {}
    for exe in report.missing_executables:
        if exe.name in deduped_exes:
            deduped_exes[exe.name].node_types.extend(exe.node_types)
        else:
            deduped_exes[exe.name] = exe

    report.missing_executables = []
    for exe in deduped_exes.values():
        if shutil.which(exe.name):
            continue  # Available on system PATH
        if report.env_ready and env_isolation != "off":
            # Env is installed — check if binary exists inside it
            env_bins = (
                env_dir / ".pixi" / "envs" / env_name / "bin" / exe.name
                for env_name in environment_plan.environment_names
            )
            if any(env_bin.exists() for env_bin in env_bins):
                continue
        report.missing_executables.append(exe)

    # An R package the environment has is there once the environment is ready.
    # One it does not have stays missing, whatever is installed.
    for pkg_name, node_types in unlisted_r_packages.items():
        conda_name = pkg_name.strip().lower()
        report.missing_r_packages.append(
            MissingRPackage(
                name=pkg_name,
                source=_r_package_source(pkg_name),
                node_types=node_types,
                installable=False,
                message=(
                    f"BioNodulo does not know the conda package of the R package '{pkg_name}', so an installation "
                    f"does not bring it. Name it in REQUIRED_CONDA_PACKAGES of {', '.join(node_types)}, for example "
                    f"'r-{conda_name}' (CRAN) or 'bioconductor-{conda_name}' (Bioconductor)."
                ),
            )
        )
    if not report.env_ready or env_isolation == "off":
        for pkg_name, node_types in r_packages_to_check.items():
            node_types = [name for name in node_types if name not in unlisted_r_packages.get(pkg_name, ())]
            if not node_types:
                continue
            report.missing_r_packages.append(
                MissingRPackage(
                    name=pkg_name,
                    source=_r_package_source(pkg_name),
                    node_types=node_types,
                    message=f"R package '{pkg_name}' required by {', '.join(node_types)}",
                )
            )

    # Deduplicate Python packages
    seen_pkgs: dict[str, MissingPackage] = {}
    for missing_package in report.missing_packages:
        if missing_package.name in seen_pkgs:
            seen_pkgs[missing_package.name].node_types.extend(missing_package.node_types)
        else:
            seen_pkgs[missing_package.name] = missing_package
    report.missing_packages = list(seen_pkgs.values())

    # Deduplicate R packages
    seen_r_pkgs: dict[str, MissingRPackage] = {}
    for missing_r_package in report.missing_r_packages:
        if missing_r_package.name in seen_r_pkgs:
            seen_r_pkgs[missing_r_package.name].node_types.extend(missing_r_package.node_types)
        else:
            seen_r_pkgs[missing_r_package.name] = missing_r_package
    report.missing_r_packages = list(seen_r_pkgs.values())

    return report


def resolve_workflow(
    workflow: dict[str, Any],
    registry: Any,
    workspace_dir: str | Path = "./workspace",
    *,
    env_isolation: str = "auto",
) -> ResolutionReport:
    """Resolve dependencies for a workflow.

    This is a synchronous wrapper around the async implementation.
    Callers inside an async context should await resolve_workflow_async directly.
    """
    return asyncio.run(resolve_workflow_async(workflow, registry, workspace_dir, env_isolation=env_isolation))
