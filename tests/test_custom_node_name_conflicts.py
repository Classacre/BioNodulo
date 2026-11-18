"""A custom-node package name must not displace a package that already owns it.

Directory packages keep their bare name in ``sys.modules``. That name must not
belong to an installed namespace package (which has no ``__init__.py`` and so
no file of its own), nor to a package loaded from another custom-node root,
and a load that fails must leave ``sys.modules`` as it found it.
"""
from __future__ import annotations

import importlib
import os
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest

from bionodulo.nodes.custom_nodes import _package_name_conflict
from bionodulo.nodes.registry import NodeRegistry


def _node_package(root: Path, package: str, node_id: str, value: str) -> Path:
    package_dir = root / package
    package_dir.mkdir(parents=True)
    (package_dir / "helper.py").write_text(f'VALUE = "{value}"\n', encoding="utf-8")
    (package_dir / "__init__.py").write_text(
        textwrap.dedent(
            f"""
            from bionodulo.nodes.base import BaseNode

            from . import helper


            class Node_{node_id}(BaseNode):
                NODE_ID = "{node_id}"
                DISPLAY_NAME = "{node_id}"
                CATEGORY = "custom"
                GIT_URL = "https://example.test/{node_id}.git"
                RETURN_TYPES = ("STRING",)
                RETURN_NAMES = ("value",)
                VALUE = helper.VALUE

                async def run(self, **kwargs):
                    return {{"outputs": {{"value": self.VALUE}}}}
            """
        ),
        encoding="utf-8",
    )
    return package_dir


def _from_dir(module: object, directory: Path) -> bool:
    locations = [getattr(module, "__file__", None) or ""]
    locations.extend(getattr(module, "__path__", None) or [])
    return any(str(location).startswith(str(directory)) for location in locations)


@pytest.fixture
def isolated_imports(tmp_path: Path) -> Iterator[Path]:
    """Restore sys.path and drop every module imported from ``tmp_path``."""
    path_before = list(sys.path)
    modules_before = dict(sys.modules)
    yield tmp_path
    sys.path[:] = path_before
    for name in [name for name in sys.modules if name not in modules_before]:
        if _from_dir(sys.modules.get(name), tmp_path):
            sys.modules.pop(name, None)
    for key in [key for key in sys.path_importer_cache if str(key).startswith(str(tmp_path))]:
        sys.path_importer_cache.pop(key, None)
    importlib.invalidate_caches()
    assert sys.path == path_before
    assert {name: module for name, module in sys.modules.items() if name in modules_before} == {
        name: module for name, module in modules_before.items() if name in sys.modules
    }
    assert not [name for name in sys.modules if _from_dir(sys.modules[name], tmp_path)]


def test_package_named_like_installed_namespace_package_is_refused(isolated_imports: Path) -> None:
    site_dir = isolated_imports / "env" / "Lib" / "site-packages"
    namespace_dir = site_dir / "cp_nsdemo"
    namespace_dir.mkdir(parents=True)
    (namespace_dir / "sub.py").write_text("ORIGIN = 'site'\n", encoding="utf-8")
    sys.path.insert(0, str(site_dir))
    custom_root = isolated_imports / "custom_nodes"
    _node_package(custom_root, "cp_nsdemo", "cp_nsdemo_node", "custom")
    registry = NodeRegistry.create_isolated()

    assert registry.load_custom_nodes(custom_root) == 0

    error = registry.import_errors[str(custom_root.resolve() / "cp_nsdemo")]
    assert "installed namespace package 'cp_nsdemo'" in error
    assert "Rename the package directory" in error
    assert registry.has("cp_nsdemo_node") is False
    assert "cp_nsdemo" not in sys.modules
    assert importlib.import_module("cp_nsdemo.sub").ORIGIN == "site"


def test_namespace_directory_only_in_working_directory_is_not_a_conflict(
    isolated_imports: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work_dir = isolated_imports / "work"
    (work_dir / "cp_cwd_ns").mkdir(parents=True)
    monkeypatch.chdir(work_dir)
    sys.path.insert(0, str(work_dir))
    custom_root = isolated_imports / "custom_nodes"
    _node_package(custom_root, "cp_cwd_ns", "cp_cwd_ns_node", "custom")
    registry = NodeRegistry.create_isolated()

    assert registry.load_custom_nodes(custom_root) == 1

    assert registry.has("cp_cwd_ns_node") is True
    assert not registry.import_errors


def test_namespace_portions_in_working_directory_do_not_hide_an_installed_one(
    isolated_imports: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work_dir = isolated_imports / "work"
    (work_dir / "cp_split_ns").mkdir(parents=True)
    site_dir = isolated_imports / "env" / "site-packages"
    (site_dir / "cp_split_ns").mkdir(parents=True)
    monkeypatch.chdir(work_dir)
    sys.path[:0] = [str(work_dir), str(site_dir)]

    conflict = _package_name_conflict("cp_split_ns", str((isolated_imports / "custom_nodes").resolve()))

    assert conflict is not None
    assert "installed namespace package 'cp_split_ns'" in conflict
    assert str(site_dir / "cp_split_ns") in conflict


def test_same_package_name_in_a_second_root_is_refused(isolated_imports: Path) -> None:
    root_a = isolated_imports / "root_a"
    root_b = isolated_imports / "root_b"
    _node_package(root_a, "cp_shared_pkg", "cp_shared_a", "A")
    _node_package(root_b, "cp_shared_pkg", "cp_shared_b", "B")
    registry = NodeRegistry.create_isolated()

    assert registry.load_custom_nodes(root_a) == 1
    first = sys.modules["cp_shared_pkg"]
    first_helper = sys.modules["cp_shared_pkg.helper"]

    assert registry.load_custom_nodes(root_b) == 0

    error = registry.import_errors[str(root_b.resolve() / "cp_shared_pkg")]
    assert "already used by the custom node package 'cp_shared_pkg'" in error
    assert str(root_a.resolve()) in error
    assert registry.has("cp_shared_b") is False
    assert sys.modules["cp_shared_pkg"] is first
    assert sys.modules["cp_shared_pkg.helper"] is first_helper
    assert importlib.import_module("cp_shared_pkg.helper").VALUE == "A"
    node_class = registry.get("cp_shared_a")
    assert node_class is not None and node_class.VALUE == "A"

    # A second registry is refused the same way: sys.modules is shared.
    other = NodeRegistry.create_isolated()
    assert other.load_custom_nodes(root_b) == 0
    assert sys.modules["cp_shared_pkg"] is first


def test_name_is_free_again_once_its_root_no_longer_provides_it(isolated_imports: Path) -> None:
    root_a = isolated_imports / "root_a"
    root_b = isolated_imports / "root_b"
    package_a = _node_package(root_a, "cp_moved_pkg", "cp_moved_a", "A")
    _node_package(root_b, "cp_moved_pkg", "cp_moved_b", "B")
    registry = NodeRegistry.create_isolated()
    assert registry.load_custom_nodes(root_a) == 1
    assert registry.load_custom_nodes(root_b) == 0

    package_a.rename(root_a / "cp_moved_pkg_old")
    (root_a / "cp_moved_pkg_old" / "__init__.py").write_text("", encoding="utf-8")
    assert registry.load_custom_nodes(root_a) == 0
    assert registry.load_custom_nodes(root_b) == 1

    assert registry.has("cp_moved_b") is True
    assert sys.modules["cp_moved_pkg"].__file__ == str(root_b / "cp_moved_pkg" / "__init__.py")
    assert str(root_b.resolve() / "cp_moved_pkg") not in registry.import_errors


def test_failed_load_puts_back_the_modules_loaded_before_it(isolated_imports: Path) -> None:
    root = isolated_imports / "root"
    package_dir = _node_package(root, "cp_restore_pkg", "cp_restore_node", "first")
    first_registry = NodeRegistry.create_isolated()
    assert first_registry.load_custom_nodes(root) == 1
    first = sys.modules["cp_restore_pkg"]
    first_helper = sys.modules["cp_restore_pkg.helper"]

    init_file = package_dir / "__init__.py"
    init_file.write_text(
        init_file.read_text(encoding="utf-8") + "\nraise RuntimeError('broken on reload')\n",
        encoding="utf-8",
    )
    second_registry = NodeRegistry.create_isolated()

    assert second_registry.load_custom_nodes(root) == 0

    assert sys.modules["cp_restore_pkg"] is first
    assert sys.modules["cp_restore_pkg.helper"] is first_helper
    assert first_registry.has("cp_restore_node") is True
    assert importlib.import_module("cp_restore_pkg.helper").VALUE == "first"


def test_failed_reload_of_the_only_copy_leaves_nothing_behind(isolated_imports: Path) -> None:
    root = isolated_imports / "root"
    package_dir = _node_package(root, "cp_gone_pkg", "cp_gone_node", "first")
    registry = NodeRegistry.create_isolated()
    assert registry.load_custom_nodes(root) == 1

    (package_dir / "__init__.py").write_text(
        "from . import helper\nraise RuntimeError('broken on reload')\n", encoding="utf-8"
    )

    assert registry.load_custom_nodes(root) == 0
    assert "cp_gone_pkg" not in sys.modules
    assert "cp_gone_pkg.helper" not in sys.modules
    assert registry.has("cp_gone_node") is False


def test_reloading_the_same_root_still_replaces_its_own_package(isolated_imports: Path) -> None:
    root = isolated_imports / "root"
    package_dir = _node_package(root, "cp_reload_pkg", "cp_reload_node", "first")
    registry = NodeRegistry.create_isolated()
    assert registry.load_custom_nodes(root) == 1
    first = sys.modules["cp_reload_pkg"]

    (package_dir / "helper.py").write_text('VALUE = "second"\n', encoding="utf-8")
    # The root is passed in another spelling, as a caller might.
    assert registry.load_custom_nodes(os.path.join(str(root), ".")) == 1

    assert sys.modules["cp_reload_pkg"] is not first
    node_class = registry.get("cp_reload_node")
    assert node_class is not None and node_class.VALUE == "second"
    assert not registry.import_errors
