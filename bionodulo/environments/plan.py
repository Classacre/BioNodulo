"""Which packages a workflow needs, the environment id they hash to, and its manifest.

A workflow is reduced to a :class:`WorkflowEnvironmentPlan`: one default
package set plus optional named Pixi environments. The plan's id and its
manifest text are pure functions of the plan (and of the platform a lock is
wanted for), so a committed or cached lock can be compared byte for byte with
what the app would write.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bionodulo.environments.constants import (
    ENVIRONMENT_PACKAGE_VERSIONS,
    EXECUTABLE_TO_CONDA_PACKAGE,
    PACKAGE_BUILD_CONSTRAINTS,
    PACKAGE_CHANNELS,
    PACKAGE_MIN_VERSIONS,
    R_PACKAGE_TO_CONDA_PACKAGE,
    conda_package_for_program,
    is_conda_package_name,
    conda_packages_for_r,
    normalize_conda_package,
)
from bionodulo.environments.custom_steps import (
    NamedVersion,
    agreed_version,
    is_custom_step,
    packages_a_step_names,
)
from bionodulo.environments.platform_support import ENVIRONMENT_PLATFORMS
from bionodulo.environments.tool_versions import ENVIRONMENT_EXTRA_PACKAGES, TOOL_ENVIRONMENTS
from bionodulo.workflow.graph import node_run_values
from bionodulo.workflow.ui_nodes import is_ui_only
from bionodulo.workflow.validation import MAX_SUBGRAPH_DEPTH, SUBGRAPH_NODE_TYPE, subgraph_inner_workflow

logger = logging.getLogger(__name__)

_PIXI_ENVIRONMENT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_TOML_BARE_KEY_RE = re.compile(r"[A-Za-z0-9_-]+")

# One statement about a package: "samtools==1.23.1", "chopper = 0.9.2",
# "GAMMA=2.2", "openjdk>=17". Anything else a node writes beside its versions
# ("samtools==1.22.1 in the wrapper", "python wrapper gfa_to_fa==0.1.2",
# "external binary diann 1.9.2") names no version a solver could use.
_VERSION_STATEMENT_RE = re.compile(
    r"(?P<name>[A-Za-z0-9_.+-]+)\s*(?P<operator>==|>=|=)\s*(?P<version>[A-Za-z0-9_.*+-]+)"
)

# Where a node writes the version of a package it needs. The list fields hold
# one statement per entry, the text fields several, separated by ";".
_CONSTRAINT_TEXT_FIELDS = ("PACKAGE_CONSTRAINTS", "PACKAGE_CONSTRAINT", "BIOCONDA_CONSTRAINT")

# Every rendered manifest pins this today; named explicitly so the lock cache is
# keyed by it instead of assuming it.
DEFAULT_LOCK_PLATFORM = "linux-64"

# The platforms of a Mac: with an Intel processor, and with Apple Silicon.
MAC_PLATFORMS = ("osx-64", "osx-arm64")

# Platforms a workflow environment may target. linux-64 is what the cloud
# workers run and is never dropped; the macOS entries let the desktop app
# install environments natively. Windows is absent on purpose -- bioconda
# publishes no win-64 packages at all (see pixi.explain_unsupported_platform).
SUPPORTED_LOCK_PLATFORMS = (DEFAULT_LOCK_PLATFORM, *MAC_PLATFORMS)

# macOS support is asked for, never predicted. A table of package names cannot
# express it: a pin whose exact version has no macOS build (bracken 3.1), a
# linux-only build string (macs2 py311hdad781d_1), and a transitive dead end
# (bcftools 1.24 -> htslib >=1.24) all produce the same unsolvable result
# from package names that each look fine in isolation. For the committed
# environments scripts/solve_macos_locks.py asks the solver and writes the
# answer into platform_support.py; for every other one the Mac that wants it
# asks (needs_own_solve).


@dataclass(frozen=True)
class WorkflowEnvironmentPlan:
    """Deterministic package partition for one committed Pixi bundle.

    Most workflows use only ``default_packages`` and retain the historical
    manifest bytes and environment ID.  A step runs in a named Pixi
    environment when its documented runtime is incompatible with the
    workflow's default environment: either because its class says so (Manta
    1.6.0 is the first such case) or because the version of its tool the node
    names is not the one the whole app shares (see
    :func:`node_environment_name`). Named environments live in the same
    manifest and lock, so one digest still attests the complete runtime
    closure.

    ``named_versions`` holds the versions that differ from the app's tables
    because a custom step names them; a workflow without such a step has none
    and keeps the id it always had.
    """

    default_packages: tuple[str, ...]
    named_environments: tuple[tuple[str, tuple[str, ...]], ...] = ()
    named_versions: tuple[NamedVersion, ...] = ()

    @property
    def environment_names(self) -> tuple[str, ...]:
        default = ("default",) if self.default_packages else ()
        return (*default, *(name for name, _packages in self.named_environments))

    @property
    def all_packages(self) -> tuple[str, ...]:
        packages = set(self.default_packages)
        for _name, environment_packages in self.named_environments:
            packages.update(environment_packages)
        return tuple(sorted(packages))

    def packages_for(self, environment_name: str) -> tuple[str, ...]:
        if environment_name == "default":
            return self.default_packages
        for name, packages in self.named_environments:
            if name == environment_name:
                return packages
        raise KeyError(environment_name)

    @property
    def version_overrides(self) -> dict[tuple[str, str], str]:
        """The specification in ``named_versions``, by environment and package."""
        return _specs_by_package(self.named_versions)


def _specs_by_package(versions: Iterable[NamedVersion]) -> dict[tuple[str, str], str]:
    return {(named.environment, named.package): named.spec for named in versions}


def _norm_pkg(name: str) -> str:
    """Normalise a package name for stable hashing."""
    return name.strip().lower()


def _version_spec(pkg: str, environment: str) -> str:
    """Return the version constraint for a package in one environment of a plan."""
    own_versions = ENVIRONMENT_PACKAGE_VERSIONS.get(environment, {})
    return own_versions.get(pkg) or PACKAGE_MIN_VERSIONS.get(pkg, "*")


def _constraint_identity(
    pkg: str,
    environment: str,
    overrides: Mapping[tuple[str, str], str] | None = None,
) -> str | dict[str, str]:
    """Return the complete package constraint used for environment identity.

    *overrides* are the versions custom steps name, by environment and
    package. An exact build of the tables belongs to the version of the
    tables, so another version comes without it.
    """
    override = (overrides or {}).get((environment, pkg))
    constraint = {"version": override or _version_spec(pkg, environment)}
    if pkg in PACKAGE_BUILD_CONSTRAINTS and override is None:
        constraint["build"] = PACKAGE_BUILD_CONSTRAINTS[pkg]
    if pkg in PACKAGE_CHANNELS:
        constraint["channel"] = PACKAGE_CHANNELS[pkg]
    return constraint if len(constraint) > 1 else constraint["version"]


def _dependency_line(pkg: str, environment: str, overrides: Mapping[tuple[str, str], str] | None = None) -> str:
    """Render one canonical Pixi dependency, with its exact build or its channel if set.

    Raises ``ValueError`` for a name that could be read as more than a name:
    in quotes a line break or a quote would begin a table of its own.
    """
    if not is_conda_package_name(pkg):
        raise ValueError(f"{pkg[:80]!r} is not the name of a conda package, so no environment can be made with it")
    constraint = _constraint_identity(pkg, environment, overrides)
    # Without quotes TOML reads r-data.table as the key "table" inside "r-data".
    key = pkg if _TOML_BARE_KEY_RE.fullmatch(pkg) else f'"{pkg}"'
    if isinstance(constraint, str):
        return f'{key} = "{constraint}"'
    fields = ", ".join(f'{name} = "{value}"' for name, value in constraint.items())
    return f"{key} = {{ {fields} }}"


def _package_set_id(packages: tuple[str, ...], overrides: Mapping[tuple[str, str], str]) -> str:
    """Content hash of a default-only package set.

    Package names and their effective constraints identify the environment.
    Order and duplicate package names do not affect the ID.
    """
    normalized = sorted({_norm_pkg(package) for package in packages})
    canonical = json.dumps(
        {package: _constraint_identity(package, "default", overrides) for package in normalized},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def get_environment_plan_id(plan: WorkflowEnvironmentPlan) -> str:
    """Return the content ID for a package partition.

    Default-only plans deliberately use the historical package-set identity so
    every existing committed lock remains valid.  Partitioned plans include
    environment names and their effective constraints to prevent two different
    runtime layouts from colliding merely because their flat package union is
    equal.
    """
    overrides = plan.version_overrides
    if not plan.named_environments:
        return _package_set_id(plan.default_packages, overrides)
    canonical = json.dumps(
        {
            "default": {
                package: _constraint_identity(package, "default", overrides)
                for package in plan.default_packages
            },
            "named": {
                name: {
                    package: _constraint_identity(package, name, overrides)
                    for package in packages
                }
                for name, packages in plan.named_environments
            },
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def _workflow_nodes(workflow: dict[str, Any]) -> list[Any]:
    nodes = workflow.get("nodes", [])
    if isinstance(nodes, dict):
        return list(nodes.values())
    return list(nodes) if isinstance(nodes, list) else []


def _node_type(node: Any) -> Any:
    return node.get("type", "") if isinstance(node, dict) else getattr(node, "type", "")


def nodes_at_every_level(workflow: dict[str, Any]) -> Iterator[Any]:
    """Every node of *workflow* that may run, with the nodes inside its subgraphs in place of each subgraph.

    A run executes the inner workflow of a subgraph node as part of itself,
    so what that workflow needs is what the workflow around it needs. Notes
    and frames are drawn by the editor and never run. A subgraph without an
    embedded workflow, or nested deeper than validation allows, adds nothing:
    validation refuses both before a run starts.
    """
    yield from _nodes_from_level(workflow, 0)


def _nodes_from_level(workflow: dict[str, Any], depth: int) -> Iterator[Any]:
    for node in _workflow_nodes(workflow):
        node_type = _node_type(node)
        if is_ui_only(node_type):
            continue
        if node_type != SUBGRAPH_NODE_TYPE:
            yield node
            continue
        inner_workflow = subgraph_inner_workflow(node)
        if inner_workflow is not None and depth < MAX_SUBGRAPH_DEPTH:
            yield from _nodes_from_level(inner_workflow, depth + 1)


def runs_on(node_class: Any | None, platform: str) -> bool:
    """Whether a step of *node_class* can run on *platform* at all.

    False on a Mac for a class that says why it needs Linux (``LINUX_ONLY``).
    Everywhere else the tools run on Linux, also on Windows, where they run in WSL2.
    """
    return platform not in MAC_PLATFORMS or not getattr(node_class, "LINUX_ONLY", "")


def nodes_that_run_on(workflow: dict[str, Any], registry: Any | None, platform: str) -> Iterator[Any]:
    """Those of :func:`nodes_at_every_level` whose packages the environment of *workflow* on *platform* holds."""
    for node in nodes_at_every_level(workflow):
        node_class = registry.get(_node_type(node)) if registry is not None and hasattr(registry, "get") else None
        if runs_on(node_class, platform):
            yield node


def packages_for_script(node: Any, node_class: Any) -> tuple[str, ...]:
    """The packages a person named in the step, for the R script it runs.

    The class says in which of its inputs (``R_PACKAGES_INPUT``). Only what is
    typed there counts, wherever in the node the run reads it: a link or a
    workflow parameter gets its value when the run is under way, and by then
    the environment is made. Raises ``ValueError`` for a text that is no list
    of R packages.
    """
    field = getattr(node_class, "R_PACKAGES_INPUT", "")
    if not field:
        return ()
    if not isinstance(node, dict):
        node = {name: getattr(node, name, None) for name in ("id", "inputs", "params", "widgets")}
    typed = node_run_values(node).get(field)
    if isinstance(typed, dict):
        return ()  # the type an importer notes for an input that a link feeds
    try:
        return conda_packages_for_r(str(typed or ""))
    except ValueError as exc:
        raise ValueError(f"Node '{node.get('id', '')}': {field}: {exc}") from exc


def _texts_in_node_info(node: Any, field: str) -> list[str]:
    """The texts a workflow file lists under *field* in the description it brings of a step."""
    node_info = node.get("node_info") if isinstance(node, dict) else None
    listed = node_info.get(field) if isinstance(node_info, dict) else None
    listed = [listed] if isinstance(listed, str) else listed
    return [text for text in listed if isinstance(text, str) and text] if isinstance(listed, (list, tuple)) else []


def node_packages(node: Any, registry: Any | None = None) -> tuple[set[str], Any | None]:
    """The conda packages *node* needs, and its node class when the registry knows its type.

    A program the table in ``constants`` lists brings its package. One it does
    not list comes with a package the node names; only a node that names none
    is taken to need the package its program is called after. A step that runs
    a person's own R script also needs the packages named in it; ``ValueError``
    says which name is none. A custom step may write a version behind a name
    in ``REQUIRED_CONDA_PACKAGES``, and needs every package it names a version
    for.

    Of a step whose type is not installed the workflow file itself says what
    it needs. The file may come from anybody, so an entry counts only when it
    is the name of a package.
    """
    node_type = _node_type(node)
    if not node_type:
        return set(), None

    node_class = None
    if registry is not None and hasattr(registry, "get"):
        node_class = registry.get(node_type)

    packages: set[str] = set()
    if node_class is None:
        executables = _texts_in_node_info(node, "required_executables")
        r_packages = _texts_in_node_info(node, "required_r_packages")
        conda_packages = []
        for named in _texts_in_node_info(node, "required_conda_packages"):
            if is_conda_package_name(normalize_conda_package(named)):
                conda_packages.append(named)
            else:
                logger.warning(
                    "Step %s is not installed, and its workflow asks for %r, which is no conda package: left out",
                    _step_label(node, None), named[:80],
                )
    else:
        executables = getattr(node_class, "REQUIRED_EXECUTABLES", [])
        r_packages = getattr(node_class, "REQUIRED_R_PACKAGES", [])
        conda_packages = getattr(node_class, "REQUIRED_CONDA_PACKAGES", [])

    custom_versions: dict[str, str] = {}
    if is_custom_step(node_class):
        listed, custom_versions = packages_a_step_names(node_class)
        packages.update(listed)
    else:
        for conda_package in conda_packages:
            if conda_package:
                packages.add(normalize_conda_package(conda_package))
    for r_package in r_packages:
        package = R_PACKAGE_TO_CONDA_PACKAGE.get(r_package)
        if package:
            packages.add(package)
    names_packages = bool(packages)
    for executable in executables:
        if names_packages:
            package = EXECUTABLE_TO_CONDA_PACKAGE.get(executable, "")
        else:
            package = conda_package_for_program(executable)
        if package:
            packages.add(package)
    packages.update(custom_versions)
    packages.update(packages_for_script(node, node_class))
    if any(package.startswith("r-") or package.startswith("bioconductor-") for package in packages):
        packages.add("r-base")
    environment = node_environment_name(node_class, packages)
    if environment is not None:
        packages.update(ENVIRONMENT_EXTRA_PACKAGES.get(environment, ()))
    return packages, node_class


def named_versions(node_class: Any | None) -> dict[str, str]:
    """The version *node_class* names for each package, by conda package name.

    A node writes them in five places: ``PACKAGE_CONSTRAINTS`` (one statement
    per entry), ``PACKAGE_CONSTRAINT`` and ``BIOCONDA_CONSTRAINT`` (several,
    separated by ``;``), ``CONDA_PACKAGE_CONSTRAINTS`` and
    ``ENVIRONMENT['package_constraints']`` (package to version). A lower bound
    keeps its ``>=``; an exact version is returned without ``==``.

    ``VERSION`` is no source: it is the version of the node's step, and for
    hundreds of nodes it is the number of the Galaxy wrapper the step was
    written from (``1.2+galaxy0``) or a number of the step itself (barrnap's
    step says 1.2.2 for barrnap 0.9).
    """
    if node_class is None:
        return {}
    versions: dict[str, str] = {}
    texts: list[str] = []
    for field in _CONSTRAINT_TEXT_FIELDS:
        declared = getattr(node_class, field, None)
        if isinstance(declared, str):
            texts.append(declared)
        elif isinstance(declared, (list, tuple)):
            texts.extend(str(statement) for statement in declared)
    for text in texts:
        for statement in text.split(";"):
            match = _VERSION_STATEMENT_RE.fullmatch(statement.strip())
            if match is None:
                continue
            version = match["version"]
            versions[normalize_conda_package(match["name"])] = (
                f">={version}" if match["operator"] == ">=" else version
            )
    environment = getattr(node_class, "ENVIRONMENT", {})
    declared_maps = [getattr(node_class, "CONDA_PACKAGE_CONSTRAINTS", None)]
    if isinstance(environment, dict):
        declared_maps.append(environment.get("package_constraints"))
    for declared_map in declared_maps:
        if not isinstance(declared_map, dict):
            continue
        for package, version in declared_map.items():
            versions[normalize_conda_package(str(package))] = str(version).strip().removeprefix("==")
    return versions


def _bare_version(spec: str) -> str:
    """A version without the ``==`` some tables write and others leave out."""
    return spec.replace("==", "").strip()


def node_environment_name(node_class: Any | None, packages: Iterable[str]) -> str | None:
    """The named Pixi environment one step runs in, or ``None`` for the workflow's common one.

    This is the only place that decides it, so the plan, the step's identity
    and the command prefix can never disagree.

    A class that names an environment itself keeps it. Otherwise the node's
    tool decides: the package it lists first, or, for a node that lists none,
    the first of the packages it asks for in sorted order that
    ``TOOL_ENVIRONMENTS`` knows. The node joins that environment only when it
    names exactly the version the environment pins; a node written for another
    release of the same tool stays in the common environment and keeps the one
    version the whole app shares. A helper never moves a node: only the
    package it lists first counts, so a step that needs mash beside its own
    tool does not end up in mash's environment.
    """
    own = _named_pixi_environment(node_class)
    if own is not None:
        return own
    if node_class is None:
        return None
    wanted = named_versions(node_class)
    if is_custom_step(node_class):
        custom_packages, custom_versions = packages_a_step_names(node_class)
        listed = list(custom_packages)
        for package, spec in custom_versions.items():
            # "vsearch=2.8.3" is that release too, whatever comes behind the 3.
            wanted.setdefault(package, spec.removesuffix(".*"))
    else:
        listed = [
            normalize_conda_package(package)
            for package in getattr(node_class, "REQUIRED_CONDA_PACKAGES", []) or []
            if package
        ]
    candidates = listed[:1] if listed else sorted(packages)
    if candidates and not any(package in wanted for package in packages):
        # A node that names no version for any package it asks for: its own
        # VERSION stands for the version of its tool, up to the "+galaxy0" a
        # wrapper adds. It decides nothing but which environment the node
        # belongs to.
        declared = str(getattr(node_class, "VERSION", "")).split("+")[0].strip()
        wanted = {candidates[0]: declared} if declared else {}
    for package in candidates:
        environment = TOOL_ENVIRONMENTS.get(package)
        if environment is None:
            continue
        pinned = ENVIRONMENT_PACKAGE_VERSIONS.get(environment, {}).get(package)
        if pinned is not None and _bare_version(wanted.get(package, "")) == _bare_version(pinned):
            return environment
    return None


def _named_pixi_environment(node_class: Any | None) -> str | None:
    environment = getattr(node_class, "ENVIRONMENT", {}) if node_class is not None else {}
    if not isinstance(environment, dict) or environment.get("type") != "pixi":
        return None
    name = str(environment.get("name", "")).strip()
    if not name:
        return None
    if name == "default" or not _PIXI_ENVIRONMENT_NAME_RE.fullmatch(name):
        raise ValueError(f"invalid named Pixi environment: {name!r}")
    return name


def node_environment_identity(
    node: Any,
    registry: Any | None = None,
    plan_versions: Iterable[NamedVersion] = (),
) -> dict[str, Any] | None:
    """What one step takes from its workflow's environment, or ``None`` for a step that needs no package.

    Its own packages with their pins, and the environment of the workflow
    that holds them (a named Pixi environment, or ``default``). Another step
    of the workflow does not change it, unlike the environment id, with one
    exception: custom steps that share an environment share the versions any
    of them names. *plan_versions* are those of the workflow's plan
    (:attr:`WorkflowEnvironmentPlan.named_versions`); a custom step is
    identified by them, because they are what it runs with. Without them the
    versions of the app's tables stand. Raises ``ValueError`` for an invalid
    named environment, as the workflow's plan does.
    """
    packages, node_class = node_packages(node, registry)
    if not packages:
        return None
    name = node_environment_name(node_class, packages) or "default"
    overrides = _specs_by_package(plan_versions) if is_custom_step(node_class) else {}
    return {
        "name": name,
        "packages": {package: _constraint_identity(package, name, overrides) for package in sorted(packages)},
    }


def _step_label(node: Any, node_class: Any) -> str:
    """A step as a message names it: the name of its type and its id in the workflow."""
    node_id = node.get("id", "") if isinstance(node, dict) else getattr(node, "id", "")
    return f"'{getattr(node_class, 'DISPLAY_NAME', '') or _node_type(node)}' ({node_id})"


def workflow_to_environment_plan(
    workflow: dict[str, Any],
    registry: Any | None = None,
    platform: str = DEFAULT_LOCK_PLATFORM,
) -> WorkflowEnvironmentPlan:
    """Partition workflow packages into one default and optional named envs.

    The plan covers the nodes at every level of the workflow: a run executes
    its subgraphs in the environment of the workflow that was started. A
    package has one pin whatever level asks for it, and a named environment
    is the same environment on every level.

    *platform* is the one the environment is for. On a Mac the steps that run
    on Linux only (:func:`runs_on`) are left out: what only they need cannot be
    installed there and would keep the tools of all others from being
    installed. The packages differ then, and with them the id. Everywhere
    else the plan does not depend on the platform.

    A version a custom step names replaces the one of the app's tables.
    Raises ``ValueError`` naming the step and the package when another step of
    the same environment needs a different one.
    """
    default_packages: set[str] = set()
    named_packages: dict[str, set[str]] = {}
    custom_versions: dict[tuple[str, str], list[tuple[str, str]]] = {}
    builtin_steps: dict[tuple[str, str], str] = {}
    for node in nodes_that_run_on(workflow, registry, platform):
        packages, node_class = node_packages(node, registry)
        environment_name = node_environment_name(node_class, packages)
        if environment_name is None:
            default_packages.update(packages)
        else:
            named_packages.setdefault(environment_name, set()).update(packages)
        environment = environment_name or "default"
        if is_custom_step(node_class):
            for package, spec in packages_a_step_names(node_class)[1].items():
                custom_versions.setdefault((environment, package), []).append((_step_label(node, node_class), spec))
        elif node_class is not None:
            for package in packages:
                builtin_steps.setdefault((environment, package), _step_label(node, node_class))

    named_versions_of_plan = []
    for (environment, package), named in sorted(custom_versions.items()):
        agreed = agreed_version(
            package, _version_spec(package, environment), named, builtin_steps.get((environment, package))
        )
        if agreed is not None:
            steps = tuple(dict.fromkeys(step for step, _spec in named))
            named_versions_of_plan.append(NamedVersion(environment, package, agreed, steps))

    return WorkflowEnvironmentPlan(
        default_packages=tuple(sorted(default_packages)),
        named_environments=tuple(
            (name, tuple(sorted(packages)))
            for name, packages in sorted(named_packages.items())
        ),
        named_versions=tuple(named_versions_of_plan),
    )


def _platforms_for_env(env_id: str) -> list[str]:
    """Platforms recorded as solvable for an environment, linux-64 first.

    A pure function of the environment id, and therefore of the package set:
    committed manifests are compared to generated text byte-for-byte, so
    anything host-dependent here would mark every committed lock stale on the
    machines that did not generate it.

    An unrecorded environment falls back to linux-64 alone, so a new
    environment runs in the cloud before anyone has asked about macOS. A Mac
    that wants it gets a manifest of its own (:func:`needs_own_solve`).
    """
    recorded = ENVIRONMENT_PLATFORMS.get(env_id)
    if not recorded:
        return [DEFAULT_LOCK_PLATFORM]
    return [p for p in SUPPORTED_LOCK_PLATFORMS if p in recorded]


def needs_own_solve(env_id: str, platform: str) -> bool:
    """Whether no committed lock covers this environment for *platform*, a Mac's.

    The manifest for such a Mac names its platform and no other, so linux-64
    stays out of the solve. It keeps the id of the environment, which says
    what the tools are and not where they run, and it is never the committed
    manifest: that one, and everything on Linux, does not change by it.
    """
    return platform in MAC_PLATFORMS and platform not in _platforms_for_env(env_id)


def _manifest_text_for_plan(plan: WorkflowEnvironmentPlan, platform: str = DEFAULT_LOCK_PLATFORM) -> str:
    """Render the canonical manifest for a workflow environment plan.

    A default-only plan renders its packages sorted, without feature or
    environment tables: the bytes every committed bundle was made from.
    *platform* is the one a lock is wanted for. It changes the text only for
    a Mac that no committed lock covers.
    """
    env_id = get_environment_plan_id(plan)
    platforms = [platform] if needs_own_solve(env_id, platform) else _platforms_for_env(env_id)
    return manifest_text(plan, platforms)


def manifest_text(plan: WorkflowEnvironmentPlan, platforms: Iterable[str]) -> str:
    """Render the manifest that asks for the packages of *plan* on exactly *platforms*."""
    quoted_platforms = ", ".join(f'"{platform}"' for platform in platforms)
    toml_lines = [
        "[workspace]",
        'name = "bionodulo-workflow"',
        'version = "0.1.0"',
        'channels = ["conda-forge", "bioconda"]',
        f"platforms = [{quoted_platforms}]",
        "",
        "[dependencies]",
    ]
    overrides = plan.version_overrides
    if not plan.named_environments:
        toml_lines.extend(
            _dependency_line(package, "default", overrides) for package in sorted(plan.default_packages)
        )
        toml_lines.append("")
        return "\n".join(toml_lines)

    for package in plan.default_packages:
        toml_lines.append(_dependency_line(package, "default", overrides))
    for name, packages in plan.named_environments:
        toml_lines.extend(("", f"[feature.{name}.dependencies]"))
        for package in packages:
            toml_lines.append(_dependency_line(package, name, overrides))
    toml_lines.extend(("", "[environments]"))
    for name, _packages in plan.named_environments:
        toml_lines.append(
            f'{name} = {{ features = ["{name}"], no-default-feature = true }}'
        )
    toml_lines.append("")
    return "\n".join(toml_lines)


def generate_environment_manifest(
    env_dir: str | Path,
    plan: WorkflowEnvironmentPlan,
    platform: str = DEFAULT_LOCK_PLATFORM,
) -> Path:
    """Write the canonical manifest of *plan* for *platform* into *env_dir* and return its path."""
    env_dir = Path(env_dir)
    env_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = env_dir / "pixi.toml"
    manifest_path.write_text(_manifest_text_for_plan(plan, platform), encoding="utf-8")
    logger.info(
        "Generated environment plan %s with %d default and %d named environments",
        manifest_path,
        len(plan.default_packages),
        len(plan.named_environments),
    )
    return manifest_path
