from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from bionodulo.manager.custom_nodes import list_installed_packages, load_package_manifest, registry_entries
from bionodulo.manager.resolver import resolve_workflow
from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.registry import NodeRegistry


def test_load_package_manifest_parses_bionodulo_toml(tmp_path: Path) -> None:
    manifest = tmp_path / "bionodulo.toml"
    manifest.write_text(
        """
[package]
name = "bionodulo-qc"
version = "0.3.0"
description = "QC helper nodes"
repository = "https://github.com/example/bionodulo-qc"
entrypoints = ["qc_nodes"]
requirements = ["pandas>=2", "numpy"]
""".strip(),
        encoding="utf-8",
    )

    package = load_package_manifest(tmp_path)

    assert package.to_dict() == {
        "name": "bionodulo-qc",
        "version": "0.3.0",
        "description": "QC helper nodes",
        "repository": "https://github.com/example/bionodulo-qc",
        "entrypoints": ["qc_nodes"],
        "requirements": ["pandas>=2", "numpy"],
        "directory": tmp_path.name,
        "manifest_path": str(manifest),
        "manifest_present": True,
        "valid": True,
        "errors": [],
    }


def test_load_package_manifest_rejects_missing_required_fields(tmp_path: Path) -> None:
    (tmp_path / "bionodulo.toml").write_text(
        """
[package]
name = "missing-version"
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="version"):
        load_package_manifest(tmp_path)


def test_list_installed_packages_includes_manifest_and_legacy_entries(tmp_path: Path) -> None:
    manifest_pkg = tmp_path / "manifest_pkg"
    manifest_pkg.mkdir()
    (manifest_pkg / "bionodulo.toml").write_text(
        """
[package]
name = "manifest-pkg"
version = "1.2.0"
entrypoints = ["nodes"]
""".strip(),
        encoding="utf-8",
    )
    legacy_pkg = tmp_path / "legacy_pkg"
    legacy_pkg.mkdir()
    (legacy_pkg / "__init__.py").write_text("", encoding="utf-8")
    single_file = tmp_path / "single_file.py"
    single_file.write_text("NODE_CLASS_MAPPINGS = {}\n", encoding="utf-8")

    packages = list_installed_packages(tmp_path)

    assert [pkg["name"] for pkg in packages] == ["legacy_pkg", "manifest-pkg", "single_file"]
    assert packages[0] | {"manifest_path": ""} == {
        "name": "legacy_pkg",
        "version": "",
        "description": "",
        "repository": "",
        "entrypoints": [],
        "requirements": [],
        "directory": "legacy_pkg",
        "manifest_path": "",
        "manifest_present": False,
        "valid": True,
        "errors": [],
    }
    assert packages[1]["version"] == "1.2.0"
    assert packages[1]["entrypoints"] == ["nodes"]
    assert packages[1]["manifest_present"] is True
    assert packages[2]["directory"] == "single_file.py"


def test_list_installed_packages_reports_invalid_manifest_without_hiding_valid_packages(tmp_path: Path) -> None:
    invalid_pkg = tmp_path / "broken_pkg"
    invalid_pkg.mkdir()
    (invalid_pkg / "bionodulo.toml").write_text(
        """
[package]
name = "broken-pkg"
entrypoints = ["nodes"
""".strip(),
        encoding="utf-8",
    )
    valid_pkg = tmp_path / "valid_pkg"
    valid_pkg.mkdir()
    (valid_pkg / "bionodulo.toml").write_text(
        """
[package]
name = "valid-pkg"
version = "1.0.0"
""".strip(),
        encoding="utf-8",
    )

    packages = list_installed_packages(tmp_path)

    assert [pkg["name"] for pkg in packages] == ["broken_pkg", "valid-pkg"]
    assert packages[0]["directory"] == "broken_pkg"
    assert packages[0]["manifest_path"] == str(invalid_pkg / "bionodulo.toml")
    assert packages[0]["manifest_present"] is True
    assert packages[0]["valid"] is False
    assert packages[0]["errors"]
    assert packages[1]["valid"] is True


def test_registry_entries_marks_installed_packages_by_repository(tmp_path: Path) -> None:
    installed_dir = tmp_path / "community_nodes"
    installed_dir.mkdir()
    (installed_dir / "bionodulo.toml").write_text(
        """
[package]
name = "community-nodes"
version = "0.1.0"
repository = "https://github.com/bionodulo/community-nodes.git"
""".strip(),
        encoding="utf-8",
    )

    entries = registry_entries(tmp_path)

    community = entries["bionodulo-community"]
    assert community["installed"] is True
    assert community["installed_package"]["name"] == "community-nodes"
    assert community["install_status"] == "installed"
    assert community["verified"] is True
    assert community["compatibility"]["manifest_required"] is True
    assert entries["bioconda-nodes"]["installed"] is False


def test_node_registry_loads_manifest_declared_entrypoint_modules(tmp_path: Path) -> None:
    package_dir = tmp_path / "custom_nodes" / "manifest_pkg"
    package_dir.mkdir(parents=True)
    (package_dir / "bionodulo.toml").write_text(
        """
[package]
name = "manifest-pkg"
version = "0.1.0"
entrypoints = ["nodes"]
""".strip(),
        encoding="utf-8",
    )
    (package_dir / "nodes.py").write_text(
        """
from bionodulo.nodes.base import BaseNode

class ManifestEntrypointNode(BaseNode):
    NODE_ID = "manifest_entrypoint"
    DISPLAY_NAME = "Manifest Entrypoint"
    CATEGORY = "custom"
    GIT_URL = "https://example.test/manifest-pkg.git"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("value",)

    async def run(self, **kwargs):
        return {"outputs": {"value": "ok"}}
""".strip(),
        encoding="utf-8",
    )

    registry = NodeRegistry.create_isolated()

    loaded_count = registry.load_custom_nodes(tmp_path / "custom_nodes")

    assert loaded_count == 1
    assert registry.get("manifest_entrypoint") is not None


def test_manifest_loaded_node_object_info_exposes_package_provenance(tmp_path: Path) -> None:
    package_dir = tmp_path / "custom_nodes" / "manifest_pkg"
    package_dir.mkdir(parents=True)
    (package_dir / "bionodulo.toml").write_text(
        """
[package]
name = "manifest-pkg"
version = "0.1.0"
repository = "https://example.test/manifest-pkg.git"
entrypoints = ["nodes"]
requirements = ["pandas>=2", "numpy"]
""".strip(),
        encoding="utf-8",
    )
    (package_dir / "nodes.py").write_text(
        """
from bionodulo.nodes.base import BaseNode

class ManifestEntrypointNode(BaseNode):
    NODE_ID = "manifest_entrypoint"
    DISPLAY_NAME = "Manifest Entrypoint"
    CATEGORY = "custom"
    GIT_URL = "https://example.test/manifest-pkg.git"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("value",)

    async def run(self, **kwargs):
        return {"outputs": {"value": "ok"}}
""".strip(),
        encoding="utf-8",
    )

    registry = NodeRegistry.create_isolated()

    registry.load_custom_nodes(tmp_path / "custom_nodes")

    package = registry.object_info("manifest_entrypoint")["custom_node_package"]
    assert package == {
        "name": "manifest-pkg",
        "version": "0.1.0",
        "repository": "https://example.test/manifest-pkg.git",
        "directory": "manifest_pkg",
        "entrypoint": "nodes",
        "requirements": ["pandas>=2", "numpy"],
        "manifest_present": True,
    }


def test_node_registry_falls_back_to_package_init_when_manifest_has_no_entrypoints(tmp_path: Path) -> None:
    package_dir = tmp_path / "custom_nodes" / "manifest_init_pkg"
    package_dir.mkdir(parents=True)
    (package_dir / "bionodulo.toml").write_text(
        """
[package]
name = "manifest-init-pkg"
version = "0.1.0"
""".strip(),
        encoding="utf-8",
    )
    (package_dir / "__init__.py").write_text(
        """
from bionodulo.nodes.base import BaseNode

class ManifestInitNode(BaseNode):
    NODE_ID = "manifest_init"
    DISPLAY_NAME = "Manifest Init"
    CATEGORY = "custom"
    GIT_URL = "https://example.test/manifest-init-pkg.git"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("value",)

    async def run(self, **kwargs):
        return {"outputs": {"value": "ok"}}
""".strip(),
        encoding="utf-8",
    )

    registry = NodeRegistry.create_isolated()

    loaded_count = registry.load_custom_nodes(tmp_path / "custom_nodes")

    assert loaded_count == 1
    assert registry.get("manifest_init") is not None


def test_node_registry_reload_removes_deleted_custom_node_packages(tmp_path: Path) -> None:
    class BuiltinMarkerNode(BaseNode):
        NODE_ID = "builtin_marker"
        DISPLAY_NAME = "Builtin Marker"
        CATEGORY = "test"
        RETURN_TYPES = ("STRING",)
        RETURN_NAMES = ("value",)

        async def run(self, **kwargs):
            return {"outputs": {"value": "ok"}}

    custom_nodes_dir = tmp_path / "custom_nodes"
    package_dir = custom_nodes_dir / "manifest_pkg"
    package_dir.mkdir(parents=True)
    (package_dir / "bionodulo.toml").write_text(
        """
[package]
name = "manifest-pkg"
version = "0.1.0"
entrypoints = ["nodes"]
""".strip(),
        encoding="utf-8",
    )
    (package_dir / "nodes.py").write_text(
        """
from bionodulo.nodes.base import BaseNode

class ManifestEntrypointNode(BaseNode):
    NODE_ID = "manifest_entrypoint"
    DISPLAY_NAME = "Manifest Entrypoint"
    CATEGORY = "custom"
    GIT_URL = "https://example.test/manifest-pkg.git"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("value",)

    async def run(self, **kwargs):
        return {"outputs": {"value": "ok"}}
""".strip(),
        encoding="utf-8",
    )

    registry = NodeRegistry.create_isolated()
    registry.register(BuiltinMarkerNode)
    assert registry.load_custom_nodes(custom_nodes_dir) == 1
    assert registry.has("manifest_entrypoint") is True

    shutil.rmtree(package_dir)

    assert registry.load_custom_nodes(custom_nodes_dir) == 0
    assert registry.has("manifest_entrypoint") is False
    assert registry.has("builtin_marker") is True


def test_node_registry_reload_restores_builtin_shadowed_by_deleted_custom_node(tmp_path: Path) -> None:
    class BuiltinMarkerNode(BaseNode):
        NODE_ID = "manifest_entrypoint"
        DISPLAY_NAME = "Builtin Marker"
        CATEGORY = "test"
        RETURN_TYPES = ("STRING",)
        RETURN_NAMES = ("value",)

        async def run(self, **kwargs):
            return {"outputs": {"value": "builtin"}}

    custom_nodes_dir = tmp_path / "custom_nodes"
    package_dir = custom_nodes_dir / "manifest_pkg"
    package_dir.mkdir(parents=True)
    (package_dir / "bionodulo.toml").write_text(
        """
[package]
name = "manifest-pkg"
version = "0.1.0"
entrypoints = ["nodes"]
""".strip(),
        encoding="utf-8",
    )
    (package_dir / "nodes.py").write_text(
        """
from bionodulo.nodes.base import BaseNode

class ManifestEntrypointNode(BaseNode):
    NODE_ID = "manifest_entrypoint"
    DISPLAY_NAME = "Manifest Entrypoint"
    CATEGORY = "custom"
    GIT_URL = "https://example.test/manifest-pkg.git"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("value",)

    async def run(self, **kwargs):
        return {"outputs": {"value": "custom"}}
""".strip(),
        encoding="utf-8",
    )

    registry = NodeRegistry.create_isolated()
    registry.register(BuiltinMarkerNode)
    assert registry.load_custom_nodes(custom_nodes_dir) == 1
    assert registry.object_info("manifest_entrypoint")["category"] == "custom"

    shutil.rmtree(package_dir)

    assert registry.load_custom_nodes(custom_nodes_dir) == 0
    assert registry.get("manifest_entrypoint") is BuiltinMarkerNode
    assert registry.object_info("manifest_entrypoint")["category"] == "test"
    assert "custom_node_package" not in registry.object_info("manifest_entrypoint")


# An id the builtin index knows, so its module can be imported on demand.
SHADOWED_BUILTIN_ID = "bwa_index"


def _write_builtin_override(custom_nodes_dir: Path) -> Path:
    """A custom package whose node takes the id of a builtin node."""
    package_dir = custom_nodes_dir / "override_pkg"
    package_dir.mkdir(parents=True)
    (package_dir / "bionodulo.toml").write_text(
        """
[package]
name = "override-pkg"
version = "0.1.0"
entrypoints = ["nodes"]
""".strip(),
        encoding="utf-8",
    )
    (package_dir / "nodes.py").write_text(
        f"""
from bionodulo.nodes.base import BaseNode

class OverrideNode(BaseNode):
    NODE_ID = "{SHADOWED_BUILTIN_ID}"
    DISPLAY_NAME = "Custom override"
    CATEGORY = "custom"
    GIT_URL = "https://example.test/override-pkg.git"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("value",)

    async def run(self, **kwargs):
        return {{"outputs": {{"value": "custom"}}}}
""".strip(),
        encoding="utf-8",
    )
    return package_dir


def _builtin_module_of(registry: NodeRegistry, node_id: str) -> str:
    return registry._node_index[node_id]


def test_builtin_imported_after_a_custom_override_does_not_displace_it(tmp_path: Path) -> None:
    custom_nodes_dir = tmp_path / "custom_nodes"
    package_dir = _write_builtin_override(custom_nodes_dir)
    registry = NodeRegistry.create_isolated()
    assert registry.load_custom_nodes(custom_nodes_dir) == 1
    custom_class = registry.get(SHADOWED_BUILTIN_ID)
    assert custom_class is not None and custom_class.CATEGORY == "custom"
    builtin_module = _builtin_module_of(registry, SHADOWED_BUILTIN_ID)
    assert builtin_module not in registry._loaded
    # Another id served by the same module: looking it up imports the module
    # while the custom node holds the shadowed id.
    registry._node_index["sibling_of_shadowed_builtin"] = builtin_module

    registry.get("sibling_of_shadowed_builtin")

    assert builtin_module in registry._loaded
    assert registry.get(SHADOWED_BUILTIN_ID) is custom_class
    assert registry.object_info(SHADOWED_BUILTIN_ID)["category"] == "custom"
    assert registry.object_info()[SHADOWED_BUILTIN_ID]["category"] == "custom"
    assert registry.object_info()[SHADOWED_BUILTIN_ID]["custom_node_package"]["name"] == "override-pkg"

    shutil.rmtree(package_dir)

    assert registry.load_custom_nodes(custom_nodes_dir) == 0
    builtin_class = registry.get(SHADOWED_BUILTIN_ID)
    assert builtin_class is not None and builtin_class is not custom_class
    assert builtin_class.__module__ == builtin_module
    assert registry.object_info(SHADOWED_BUILTIN_ID)["builtin"] is True
    assert "custom_node_package" not in registry.object_info()[SHADOWED_BUILTIN_ID]


def test_eager_builtin_load_after_a_custom_override_does_not_displace_it(tmp_path: Path) -> None:
    custom_nodes_dir = tmp_path / "custom_nodes"
    package_dir = _write_builtin_override(custom_nodes_dir)
    registry = NodeRegistry.create_isolated()
    assert registry.load_custom_nodes(custom_nodes_dir) == 1
    custom_class = registry.get(SHADOWED_BUILTIN_ID)

    registry.load_builtin_nodes(strict=True)

    assert registry.get(SHADOWED_BUILTIN_ID) is custom_class
    assert registry.object_info()[SHADOWED_BUILTIN_ID]["category"] == "custom"

    shutil.rmtree(package_dir)

    assert registry.load_custom_nodes(custom_nodes_dir) == 0
    assert registry.get(SHADOWED_BUILTIN_ID).__module__ == _builtin_module_of(registry, SHADOWED_BUILTIN_ID)
    assert registry.object_info()[SHADOWED_BUILTIN_ID]["builtin"] is True


def test_removing_a_custom_override_brings_back_a_builtin_never_imported(tmp_path: Path) -> None:
    custom_nodes_dir = tmp_path / "custom_nodes"
    package_dir = _write_builtin_override(custom_nodes_dir)
    registry = NodeRegistry.create_isolated()
    assert registry.load_custom_nodes(custom_nodes_dir) == 1
    builtin_module = _builtin_module_of(registry, SHADOWED_BUILTIN_ID)
    assert registry.object_info()[SHADOWED_BUILTIN_ID]["category"] == "custom"

    shutil.rmtree(package_dir)

    assert registry.load_custom_nodes(custom_nodes_dir) == 0
    assert builtin_module not in registry._loaded
    # The catalogue falls back to the manifest entry, and the first lookup
    # imports the builtin.
    assert registry.object_info()[SHADOWED_BUILTIN_ID]["builtin"] is True
    assert registry.has(SHADOWED_BUILTIN_ID) is True
    assert registry.get(SHADOWED_BUILTIN_ID).__module__ == builtin_module


def test_override_reloaded_over_an_imported_builtin_keeps_one_builtin_beneath(tmp_path: Path) -> None:
    custom_nodes_dir = tmp_path / "custom_nodes"
    package_dir = _write_builtin_override(custom_nodes_dir)
    registry = NodeRegistry.create_isolated()
    builtin_class = registry.get(SHADOWED_BUILTIN_ID)
    assert builtin_class is not None

    for _ in range(3):
        assert registry.load_custom_nodes(custom_nodes_dir) == 1
        assert registry.get(SHADOWED_BUILTIN_ID).CATEGORY == "custom"
        assert registry._custom_node_shadows[SHADOWED_BUILTIN_ID] == [(builtin_class, None, None)]

    shutil.rmtree(package_dir)

    assert registry.load_custom_nodes(custom_nodes_dir) == 0
    assert registry.get(SHADOWED_BUILTIN_ID) is builtin_class
    assert SHADOWED_BUILTIN_ID not in registry._custom_node_shadows


def test_resolver_uses_cached_node_info_for_missing_custom_node_source(tmp_path: Path) -> None:
    registry = NodeRegistry.create_isolated()
    workflow = {
        "nodes": [
            {
                "id": "custom-qc-1",
                "type": "custom_qc",
                "node_info": {
                    "display_name": "Custom QC",
                    "category": "custom",
                    "git_url": "https://example.test/custom-qc.git",
                    "git_commit": "abc123",
                    "required_executables": [],
                    "required_r_packages": [],
                    "custom_node_package": {
                        "requirements": ["pandas>=2", "numpy"],
                    },
                    "builtin": False,
                },
            }
        ],
    }

    report = resolve_workflow(workflow, registry, tmp_path)

    assert report.installable is True
    assert len(report.missing_nodes) == 1
    missing = report.missing_nodes[0]
    assert missing.node_type == "custom_qc"
    assert missing.git_url == "https://example.test/custom-qc.git"
    assert missing.git_commit == "abc123"
    assert missing.requirements == ["pandas>=2", "numpy"]
    assert "https://example.test/custom-qc.git" in missing.message
