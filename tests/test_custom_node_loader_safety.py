"""The custom-node loader must not leak into the rest of the process.

Custom nodes are user code loaded into the server. A file or package name must
not replace a standard-library or installed module, repeated reloads must not
grow ``sys.path`` or leave half-imported modules behind, and a reload running
in a worker thread must not break readers on the event loop.
"""
from __future__ import annotations

import colorsys
import importlib
import json
import sys
import textwrap
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from bionodulo.nodes.custom_nodes import CustomNodeLoader
from bionodulo.nodes.registry import NodeRegistry


def _node_source(class_name: str, node_id: str, value: str = "ok") -> str:
    return textwrap.dedent(
        f"""
        from bionodulo.nodes.base import BaseNode


        class {class_name}(BaseNode):
            NODE_ID = "{node_id}"
            DISPLAY_NAME = "{class_name}"
            CATEGORY = "custom"
            GIT_URL = "https://example.test/{node_id}.git"
            RETURN_TYPES = ("STRING",)
            RETURN_NAMES = ("value",)
            VALUE = "{value}"

            async def run(self, **kwargs):
                return {{"outputs": {{"value": self.VALUE}}}}
        """
    )


@pytest.fixture
def custom_nodes_dir(tmp_path: Path) -> Iterator[Path]:
    """A custom-node root whose modules are removed afterwards."""
    root = tmp_path / "custom_nodes"
    root.mkdir()
    modules_before = set(sys.modules)
    yield root
    for name in set(sys.modules) - modules_before:
        module_file = getattr(sys.modules.get(name), "__file__", None) or ""
        if module_file.startswith(str(tmp_path)):
            sys.modules.pop(name, None)


def test_single_file_named_like_stdlib_module_does_not_replace_it(custom_nodes_dir: Path) -> None:
    stdlib_colorsys = sys.modules["colorsys"]
    (custom_nodes_dir / "colorsys.py").write_text(
        _node_source("ColorsysNode", "colorsys_custom"), encoding="utf-8"
    )

    registry = NodeRegistry.create_isolated()

    assert registry.load_custom_nodes(custom_nodes_dir) == 1
    assert sys.modules["colorsys"] is stdlib_colorsys
    assert importlib.import_module("colorsys") is colorsys
    node_class = registry.get("colorsys_custom")
    assert node_class is not None
    assert node_class.__module__.startswith("bionodulo_custom_")
    assert sys.modules[node_class.__module__].__file__ == str(custom_nodes_dir / "colorsys.py")


def test_repeated_loads_leave_sys_path_unchanged(custom_nodes_dir: Path) -> None:
    (custom_nodes_dir / "path_node.py").write_text(_node_source("PathNode", "path_node"), encoding="utf-8")
    registry = NodeRegistry.create_isolated()
    path_before = list(sys.path)

    for _ in range(3):
        assert registry.load_custom_nodes(custom_nodes_dir) == 1

    assert sys.path == path_before


def test_module_that_fails_on_import_is_removed_from_sys_modules(custom_nodes_dir: Path) -> None:
    (custom_nodes_dir / "broken_node.py").write_text(
        "raise RuntimeError('broken custom node')\n", encoding="utf-8"
    )
    package_dir = custom_nodes_dir / "broken_pkg"
    package_dir.mkdir()
    (package_dir / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    (package_dir / "__init__.py").write_text(
        "from . import helper\nraise RuntimeError('broken package')\n", encoding="utf-8"
    )
    registry = NodeRegistry.create_isolated()

    assert registry.load_custom_nodes(custom_nodes_dir) == 0

    root = str(custom_nodes_dir.resolve())
    assert CustomNodeLoader.module_name_for_entrypoint(root, "broken_node") not in sys.modules
    assert "broken_pkg" not in sys.modules
    assert "broken_pkg.helper" not in sys.modules


def test_package_with_relative_and_absolute_self_imports_loads_and_reloads(custom_nodes_dir: Path) -> None:
    package_dir = custom_nodes_dir / "selfimport_pkg"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text("from .nodes import SelfImportNode\n", encoding="utf-8")
    (package_dir / "helpers.py").write_text('VALUE = "first"\n', encoding="utf-8")
    (package_dir / "nodes.py").write_text(
        _node_source("SelfImportNode", "selfimport_node")
        + "\nfrom selfimport_pkg.helpers import VALUE as _ABSOLUTE\n"
        + "from .helpers import VALUE as _RELATIVE\n"
        + "SelfImportNode.VALUE = _ABSOLUTE + '/' + _RELATIVE\n",
        encoding="utf-8",
    )
    registry = NodeRegistry.create_isolated()

    assert registry.load_custom_nodes(custom_nodes_dir) == 1
    node_class = registry.get("selfimport_node")
    assert node_class is not None
    assert node_class.VALUE == "first/first"

    # Loading the directory again must execute the edited submodule,
    # not reuse the copy left in sys.modules by the previous load.
    (package_dir / "helpers.py").write_text('VALUE = "second"\n', encoding="utf-8")
    assert registry.load_custom_nodes(custom_nodes_dir) == 1
    reloaded = registry.get("selfimport_node")
    assert reloaded is not None
    assert reloaded.VALUE == "second/second"


def test_package_named_like_stdlib_module_is_refused_and_recorded(custom_nodes_dir: Path) -> None:
    stdlib_json = sys.modules["json"]
    package_dir = custom_nodes_dir / "json"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text(_node_source("JsonNode", "json_custom"), encoding="utf-8")
    registry = NodeRegistry.create_isolated()

    assert registry.load_custom_nodes(custom_nodes_dir) == 0

    assert sys.modules["json"] is stdlib_json
    assert importlib.import_module("json") is json
    assert registry.has("json_custom") is False
    error_key = str(custom_nodes_dir.resolve() / "json")
    assert "standard-library module 'json'" in registry.import_errors[error_key]

    # Renaming the package clears the refusal on the next reload.
    package_dir.rename(custom_nodes_dir / "json_tools")
    assert registry.load_custom_nodes(custom_nodes_dir) == 1
    assert registry.has("json_custom") is True
    assert error_key not in registry.import_errors


def test_package_named_like_installed_module_is_refused(
    custom_nodes_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "nb_installed_dist.py").write_text("ORIGIN = 'site'\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(site_dir))
    package_dir = custom_nodes_dir / "nb_installed_dist"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text(
        _node_source("InstalledShadowNode", "installed_shadow"), encoding="utf-8"
    )
    registry = NodeRegistry.create_isolated()

    assert registry.load_custom_nodes(custom_nodes_dir) == 0

    assert "nb_installed_dist" not in sys.modules
    error = registry.import_errors[str(custom_nodes_dir.resolve() / "nb_installed_dist")]
    assert "installed module 'nb_installed_dist'" in error
    assert importlib.import_module("nb_installed_dist").ORIGIN == "site"


def test_single_file_and_manifest_entrypoint_with_matching_names_both_load(custom_nodes_dir: Path) -> None:
    (custom_nodes_dir / "qc_nodes.py").write_text(_node_source("FileNode", "file_node"), encoding="utf-8")
    package_dir = custom_nodes_dir / "qc"
    package_dir.mkdir()
    (package_dir / "bionodulo.toml").write_text(
        '[package]\nname = "qc"\nversion = "0.1.0"\nentrypoints = ["nodes"]\n', encoding="utf-8"
    )
    (package_dir / "nodes.py").write_text(_node_source("ManifestNode", "manifest_node"), encoding="utf-8")
    registry = NodeRegistry.create_isolated()

    assert registry.load_custom_nodes(custom_nodes_dir) == 2

    file_node = registry.get("file_node")
    manifest_node = registry.get("manifest_node")
    assert file_node is not None and manifest_node is not None
    assert file_node.__module__ != manifest_node.__module__


def test_a_builtin_class_a_custom_module_imports_stays_a_builtin(custom_nodes_dir: Path) -> None:
    package_dir = custom_nodes_dir / "reference_tools"
    package_dir.mkdir()
    (package_dir / "bionodulo.toml").write_text(
        '[package]\nname = "reference-tools"\nversion = "0.1.0"\nentrypoints = ["nodes"]\n', encoding="utf-8"
    )
    (package_dir / "nodes.py").write_text(
        textwrap.dedent(
            """
            from bionodulo.nodes.builtin.input_family.fasta import InputFASTANode


            class ReferenceFastaNode(InputFASTANode):
                NODE_ID = "reference_tools_fasta"
                GIT_URL = "https://example.test/reference-tools.git"
            """
        ),
        encoding="utf-8",
    )
    registry = NodeRegistry.create_isolated()
    builtin = registry.get("input_fasta")

    assert registry.load_custom_nodes(custom_nodes_dir) == 1

    assert registry.get("input_fasta") is builtin
    assert "custom_node_package" not in registry.object_info("input_fasta")
    assert registry.object_info("reference_tools_fasta")["custom_node_package"]["name"] == "reference-tools"


def test_concurrent_reload_and_object_info_raise_nothing(custom_nodes_dir: Path) -> None:
    node_classes = "\n".join(
        _node_source(f"StressNode{index}", f"stress_node_{index}") for index in range(20)
    )
    (custom_nodes_dir / "stress_nodes.py").write_text(node_classes, encoding="utf-8")
    registry = NodeRegistry.create_isolated()
    registry.load_custom_nodes(custom_nodes_dir)
    errors: list[BaseException] = []
    reloading = threading.Event()
    reloading.set()

    def reload_repeatedly() -> None:
        try:
            for _ in range(200):
                registry.load_custom_nodes(custom_nodes_dir)
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(exc)
        finally:
            reloading.clear()

    def read_repeatedly() -> None:
        try:
            while reloading.is_set():
                info = registry.object_info()
                assert "stress_node_0" in info
                assert len(registry.all()) == 20
                assert registry.get("stress_node_19") is not None
                assert registry.has("stress_node_7")
                # Hand the GIL over like an event loop between requests would;
                # a busy loop starves the writer and only slows the test.
                time.sleep(0)
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(exc)

    writer = threading.Thread(target=reload_repeatedly)
    reader = threading.Thread(target=read_repeatedly)
    reader.start()
    writer.start()
    writer.join(timeout=120)
    reader.join(timeout=120)

    assert not writer.is_alive() and not reader.is_alive()
    assert errors == []
    assert sorted(registry.all()) == sorted(f"stress_node_{index}" for index in range(20))


def test_custom_node_refusals_do_not_fail_strict_builtin_loading(custom_nodes_dir: Path) -> None:
    package_dir = custom_nodes_dir / "json"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text(_node_source("JsonNode", "json_custom"), encoding="utf-8")
    registry = NodeRegistry.create_isolated()
    registry.load_custom_nodes(custom_nodes_dir)
    assert registry.import_errors

    registry.load_builtin_nodes(strict=True)
