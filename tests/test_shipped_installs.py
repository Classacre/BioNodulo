"""What the shipped templates' nodes import is installed wherever those nodes run.

A node's Python runs in the backend's own process (engine/node_runner.py awaits
``node_instance.run``), whether or not the node also starts an external tool, so
it can import only what the backend's interpreter carries: the libraries of the
workflow's provisioned environment never reach it. The two shipped installs that
run nodes are the desktop backend and the cloud worker (the editor Lambda runs
no node). A declared dependency is not necessarily an installed one, which
test_declared_dependencies.py cannot see.

Only files are read; no node module is imported.

* Templates are templates/*.json. Their node types are every "type" value
  anywhere in the JSON (subgraph and loop bodies included) that
  node_metadata.json knows.
* A builtin node's imports are every absolute import anywhere in the module that
  defines its class: at module level, in helper functions and in the class.
  Relative imports (the family adapter modules) are not followed.
* The worker carries what pixi.lock selects for the worker environment on both
  of its platforms.
* The desktop carries pyproject.toml's dependencies, the extras that both desktop
  installs pass, and what those distributions require according to the metadata
  installed for the test interpreter. That closure is the one of the platform the
  test runs on: environment markers are not evaluated for another one.

A library missing from an install fails here unless KNOWN_GAPS lists it, and an
entry that has stopped being true fails too.
"""

from __future__ import annotations

import ast
import functools
import json
import sys
import tomllib
from collections.abc import Iterator
from importlib import metadata
from pathlib import Path
from typing import Any, NamedTuple

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from tests.support.pixi_lock_guard import validate_pixi_lock


ROOT = Path(__file__).resolve().parents[1]
NODE_METADATA = ROOT / "bionodulo" / "nodes" / "node_metadata.json"
WORKER_PLATFORMS = ("linux-64", "linux-aarch64")
# The two places the desktop shell installs the backend: natively and into WSL.
DESKTOP_INSTALLERS = (
    ROOT / "desktop" / "src-tauri" / "src" / "provision.rs",
    ROOT / "desktop" / "src-tauri" / "src" / "wsl.rs",
)
# Import name -> the distribution that installs it, where the two differ.
DISTRIBUTION_OF_MODULE = {"Bio": "biopython", "PIL": "pillow", "pyBigWig": "pybigwig", "yaml": "pyyaml"}


class Gap(NamedTuple):
    templates: tuple[str, ...]
    reason: str


# (distribution, node id, install) -> the templates that use the node, and why
# the install may lack the distribution.
_POD5 = Gap(
    ("robust_designer.json",),
    "pod5_subset imports pod5 in the backend's process and no shipped install passes the nanopore extra, so the "
    "POD5 step of the template fails at run time. Shipping pod5 (about 290 MB installed) or marking the template "
    "has not been decided.",
)
KNOWN_GAPS: dict[tuple[str, str, str], Gap] = {
    ("pod5", "pod5_subset", "desktop"): _POD5,
    ("pod5", "pod5_subset", "worker"): _POD5,
}


def _type_values(value: object) -> Iterator[str]:
    if isinstance(value, dict):
        kind = value.get("type")
        if isinstance(kind, str):
            yield kind
        for item in value.values():
            yield from _type_values(item)
    elif isinstance(value, list):
        for item in value:
            yield from _type_values(item)


@functools.cache
def _node_metadata() -> dict[str, Any]:
    return json.loads(NODE_METADATA.read_text(encoding="utf-8"))


@functools.cache
def _template_nodes() -> dict[str, tuple[str, ...]]:
    """Each builtin node a shipped template uses, with the templates that use it."""
    catalogue = _node_metadata()
    used: dict[str, list[str]] = {}
    for template in sorted((ROOT / "templates").glob("*.json")):
        for kind in set(_type_values(json.loads(template.read_text(encoding="utf-8")))):
            if kind in catalogue and catalogue[kind].get("builtin") is True:
                used.setdefault(kind, []).append(template.name)
    return {node_id: tuple(templates) for node_id, templates in used.items()}


def _imported_modules(tree: ast.Module) -> Iterator[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "import_module"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            yield node.args[0].value


@functools.cache
def _node_distributions(node_id: str) -> frozenset[str]:
    """The third-party distributions the node's module imports."""
    module, _, class_name = _node_metadata()[node_id]["python_class"].rpartition(".")
    path = ROOT.joinpath(*module.split("."))
    source = path.with_suffix(".py") if path.with_suffix(".py").is_file() else path / "__init__.py"
    tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    assert any(isinstance(item, ast.ClassDef) and item.name == class_name for item in tree.body), (
        f"{node_id}: {class_name} is not defined in {source}, so its imports cannot be read"
    )
    top_level = {name.partition(".")[0] for name in _imported_modules(tree)}
    return frozenset(
        canonicalize_name(DISTRIBUTION_OF_MODULE.get(name, name))
        for name in top_level
        if name not in sys.stdlib_module_names and name != "bionodulo"
    )


def _worker_distributions() -> set[str]:
    lock = (ROOT / "pixi.lock").read_bytes()
    per_platform = [
        {
            canonicalize_name(package.name)
            for package in validate_pixi_lock(lock, environment_name="worker", resolver_platform=platform)
        }
        for platform in WORKER_PLATFORMS
    ]
    return set.intersection(*per_platform)


def _applies(requirement: Requirement, extra: str) -> bool:
    return requirement.marker is None or requirement.marker.evaluate({"extra": extra})


def _installed_closure(requirements: list[Requirement]) -> set[str]:
    """The distributions installing ``requirements`` brings on this platform."""
    pending = [requirement for requirement in requirements if _applies(requirement, "")]
    followed: set[tuple[str, str]] = set()
    missing: set[str] = set()
    while pending:
        requirement = pending.pop()
        name = canonicalize_name(requirement.name)
        # "" stands for the distribution itself, the rest for its extras.
        extras = {extra for extra in ("", *requirement.extras) if (name, extra) not in followed}
        if not extras:
            continue
        followed.update((name, extra) for extra in extras)
        try:
            required = metadata.requires(name) or []
        except metadata.PackageNotFoundError:
            missing.add(name)
            continue
        for child in map(Requirement, required):
            if any(_applies(child, extra) for extra in extras):
                pending.append(child)
    assert not missing, (
        "not installed for the test interpreter, so what they require is unknown "
        f"(install the project's dependencies): {sorted(missing)}"
    )
    return {name for name, _ in followed}


def _desktop_distributions() -> set[str]:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    installers = [path.read_text(encoding="utf-8") for path in DESKTOP_INSTALLERS]
    requirements = list(project["dependencies"])
    for extra, extra_requirements in project["optional-dependencies"].items():
        if all(f"[{extra}]" in text for text in installers):
            requirements += extra_requirements
    return _installed_closure([Requirement(line) for line in requirements])


def _gaps() -> dict[tuple[str, str, str], tuple[str, ...]]:
    installs = {"desktop": _desktop_distributions(), "worker": _worker_distributions()}
    return {
        (distribution, node_id, install): templates
        for node_id, templates in _template_nodes().items()
        for distribution in _node_distributions(node_id)
        for install, carried in installs.items()
        if distribution not in carried
    }


def test_each_shipped_install_carries_what_the_templates_nodes_import() -> None:
    found = _gaps()

    problems = [
        f"{distribution}: {node_id} ({', '.join(found[distribution, node_id, install])}) imports it, "
        f"but the {install} install does not carry it; install it or record the gap in KNOWN_GAPS"
        for distribution, node_id, install in sorted(found.keys() - KNOWN_GAPS.keys())
    ]
    problems += [
        f"{distribution}: no longer a gap for {node_id} on the {install} install; remove it from KNOWN_GAPS"
        for distribution, node_id, install in sorted(KNOWN_GAPS.keys() - found.keys())
    ]
    problems += [
        f"{' / '.join(key)}: used by {', '.join(found[key])}, but KNOWN_GAPS says {', '.join(gap.templates)}"
        for key, gap in sorted(KNOWN_GAPS.items())
        if key in found and found[key] != gap.templates
    ]

    assert not problems, "\n" + "\n".join(problems)


def test_the_scan_sees_every_kind_of_import_of_every_kind_of_node() -> None:
    seen = {node_id: _node_distributions(node_id) for node_id in _template_nodes()}

    expected = {
        # An import inside run(), of a node inside a subgraph.
        "pod5_subset": "pod5",
        # An import inside another method of the class.
        "bp_seq_stats": "biopython",
        # A node that also starts an external tool.
        "bp_blast": "biopython",
        # A module-level import.
        "paired_stats": "numpy",
        # An import inside a module-level helper function.
        "bp_seqio_write": "biopython",
    }
    for node_id, distribution in expected.items():
        assert distribution in seen.get(node_id, ()), f"{node_id} of a shipped template: {distribution} not seen"
