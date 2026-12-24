"""What the catalogue entry of every builtin node must hold.

The editor, the environment plan and the citation export read these fields. The
entries themselves are the node classes' to state; this checks their shape.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from bionodulo.environments.constants import R_PACKAGE_TO_CONDA_PACKAGE
from bionodulo.nodes.registry import NodeRegistry

NODE_INDEX = json.loads(
    (Path(__file__).resolve().parents[1] / "bionodulo" / "nodes" / "node_index.json").read_text(encoding="utf-8")
)
# A socket type ("BAM", "BAM|SAM", "*"); a widget with choices lists them instead.
PORT_TYPE = re.compile(r"\*|[A-Z0-9_]+(\|[A-Z0-9_]+)*")

# Entries that fail a check today. Each must still fail it, so that a repaired
# node takes its line out of here.
KNOWN_GAPS = {
    # Cites two DOIs and links neither.
    "maxbin": {"citation_urls"},
    # Run vendor binaries but name none.
    "lineardesign_optimize": {"external_tool_unnamed"},
    "sirius_formula_id": {"external_tool_unnamed"},
    # Loads an R package that has no conda name and that the node names no conda
    # package for, so no environment installs it.
    "metaboanalyst_stats": {"r_package_without_conda_name"},
}


@pytest.fixture(scope="module")
def builtin_object_info() -> dict[str, dict[str, Any]]:
    from tests.support.builtin_registry import shared_builtin_registry

    return shared_builtin_registry().object_info()


def _is_port_type(value: Any) -> bool:
    return isinstance(value, str) and PORT_TYPE.fullmatch(value) is not None


def _is_input_spec(spec: Any) -> bool:
    if not isinstance(spec, list | tuple) or not spec:
        return False
    declared, options = spec[0], spec[1] if len(spec) > 1 else {}
    choices = isinstance(declared, list | tuple) and len(declared) > 0
    return (choices or _is_port_type(declared)) and isinstance(options, dict)


def _names(values: Any) -> bool:
    return all(isinstance(value, str) and value and value == value.strip() for value in values)


def problems(node_id: str, info: dict[str, Any]) -> set[str]:
    found = set()
    if info["name"] != node_id:
        found.add("name")
    for field in ("display_name", "category", "description", "version"):
        if not str(info.get(field) or "").strip():
            found.add(field)

    outputs, output_names = info["output"], info["output_name"]
    if len(outputs) != len(output_names) or len(set(output_names)) != len(output_names) or not _names(output_names):
        found.add("output_name")
    if not all(_is_port_type(value) for value in outputs):
        found.add("output_type")
    if not all(_is_input_spec(spec) for section in info["input"].values() for spec in section.values()):
        found.add("input_type")

    packages = [
        *info["required_executables"],
        *info["required_conda_packages"],
        *info["required_r_packages"],
    ]
    if not _names(packages):
        found.add("package_name")
    if info["requires_external_tools"] and not (packages or info.get("required_system_packages")):
        found.add("external_tool_unnamed")
    conda_packages = set(info["required_conda_packages"])
    if any(
        package not in R_PACKAGE_TO_CONDA_PACKAGE
        # A node may name the conda package of an R package itself, under conda's naming rule.
        and not conda_packages & {f"bioconductor-{package.lower()}", f"r-{package.lower()}"}
        for package in info["required_r_packages"]
    ):
        found.add("r_package_without_conda_name")

    documentation = info["documentation_url"]
    runs_a_tool = bool(info["required_executables"] or info["required_conda_packages"] or info["required_r_packages"])
    if not documentation.startswith(("https://", "http://")) and (documentation or runs_a_tool):
        found.add("documentation_url")
    urls, dois = info["citation_urls"], info["citation_dois"]
    if not all(url.startswith(("https://", "http://")) for url in urls) or not all(
        doi.startswith("10.") and f"https://doi.org/{doi}" in urls for doi in dois
    ):
        found.add("citation_urls")
    return found


def test_the_node_index_names_every_builtin(builtin_object_info: dict[str, dict[str, Any]]) -> None:
    builtins = {
        node_id
        for node_id, info in builtin_object_info.items()
        if info["python_class"].startswith("bionodulo.nodes.builtin.")
    }
    assert builtins == set(NODE_INDEX)
    assert set(KNOWN_GAPS) <= builtins


@pytest.mark.parametrize("node_id", sorted(NODE_INDEX))
def test_the_catalogue_entry_is_complete(node_id: str, builtin_object_info: dict[str, dict[str, Any]]) -> None:
    assert problems(node_id, builtin_object_info[node_id]) == KNOWN_GAPS.get(node_id, set())


@pytest.mark.parametrize(
    ("field", "value", "problem"),
    [
        ("display_name", " ", "display_name"),
        ("category", "", "category"),
        ("output_name", ["report", "report"], "output_name"),
        ("output", ["bam file", "HTML_REPORT", "JSON"], "output_type"),
        ("input", {"required": {"reads": ["", {}]}}, "input_type"),
        ("required_executables", ["fastp "], "package_name"),
        ("required_r_packages", ["notarpackage"], "r_package_without_conda_name"),
        ("documentation_url", "", "documentation_url"),
        ("citation_dois", ["10.1000/unlinked"], "citation_urls"),
    ],
)
def test_a_broken_entry_is_reported(field: str, value: Any, problem: str, builtin_registry: NodeRegistry) -> None:
    info = {**builtin_registry.object_info()["fastp"], field: value}

    assert problem in problems("fastp", info)
