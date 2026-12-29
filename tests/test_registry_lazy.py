"""The registry serves and resolves builtin nodes without importing them up front.

Covers the index-first startup (nothing under ``bionodulo.nodes.builtin`` is
imported until a node is looked up), the cached ``/api/object_info`` payload
with its ETag and gzip variant, the generation that decides when that payload
is rebuilt, failed imports being remembered, and the bio.tools catalog being
expanded once per content.
"""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import importlib
import json
import logging
import os
import sqlite3
import stat
import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bionodulo.core.config import CloudSettings
from bionodulo.nodes import registry as registry_module
from bionodulo.nodes import registry_catalog
from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.node_info import node_info
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.nodes.generation.biotools_build import generate_catalog, verify_catalog
from bionodulo.nodes.registry_catalog import RegistryCatalog, generated_node_id

REPO_ROOT = Path(__file__).resolve().parents[1]
NODE_INDEX: dict[str, str] = json.loads((REPO_ROOT / "bionodulo/nodes/node_index.json").read_text(encoding="utf-8"))
BUILTIN_PREFIX = "bionodulo.nodes.builtin."
# A builtin whose module imports quickly; any indexed id would do.
SAMPLE_ID = "bwa_index"


def _fresh_python(script: str, workspace: Path, **env: str) -> dict[str, Any]:
    """Run ``script`` in a new interpreter and return the JSON object it prints last."""
    child_env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("BIONODULO_") or key in {"BIONODULO_STATE_DIR", "BIONODULO_EXTERNAL_BINARY_OFFLINE"}
    }
    child_env.update(
        BIONODULO_ROOT=str(workspace),
        PYTHONPATH=os.pathsep.join([str(REPO_ROOT), os.environ.get("PYTHONPATH", "")]),
        **env,
    )
    completed = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(script)],
        cwd=REPO_ROOT,
        env=child_env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert completed.returncode == 0, completed.stderr[-4000:]
    return json.loads(completed.stdout.strip().splitlines()[-1])


class ProbeNode(BaseNode):
    NODE_ID = "lazy_probe_node"
    DISPLAY_NAME = "Lazy probe µ"
    CATEGORY = "tests"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("value",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {"zeta": ("STRING", {}), "alpha": ("FLOAT", {"default": 1e-05})}, "optional": {}, "hidden": {}}

    async def run(self, **kwargs: Any) -> tuple[str]:
        return ("",)


# ── Startup imports nothing ──────────────────────────────────────────────


def test_fresh_registry_serves_every_node_without_importing_a_builtin(tmp_path: Path) -> None:
    result = _fresh_python(
        """
        import json, sys
        from bionodulo.nodes.registry import NodeRegistry

        registry = NodeRegistry()
        info = registry.object_info()
        body, compressed, etag = registry.object_info_payload()
        print(json.dumps({
            "ids": sorted(info),
            "payload_ids": len(json.loads(body)),
            "builtin_modules": sorted(name for name in sys.modules if name.startswith("bionodulo.nodes.builtin.")),
            "registered": len(registry.all()),
        }))
        """,
        tmp_path,
    )

    assert result["ids"] == sorted(NODE_INDEX)
    assert result["payload_ids"] == len(NODE_INDEX)
    assert result["builtin_modules"] == []
    assert result["registered"] == 0


def test_app_start_and_catalogue_request_import_no_builtin(tmp_path: Path) -> None:
    result = _fresh_python(
        """
        import json, sys
        from fastapi.testclient import TestClient
        import server

        def builtin_modules():
            return {name for name in sys.modules if name.startswith("bionodulo.nodes.builtin.")}

        imported_with_server = builtin_modules()
        app = server.create_app()
        with TestClient(app) as client:
            response = client.get("/api/object_info")
        print(json.dumps({
            "status": response.status_code,
            "ids": len(response.json()),
            "imported_with_server": sorted(imported_with_server),
            "imported_by_startup": sorted(builtin_modules() - imported_with_server),
            "registered": len(app.state.node_registry.all()),
        }))
        """,
        tmp_path,
    )

    assert result["status"] == 200
    assert result["ids"] == len(NODE_INDEX)
    assert result["imported_by_startup"] == []
    assert result["registered"] == 0
    assert result["imported_with_server"] == []


def test_lookup_imports_only_the_module_that_defines_the_node(tmp_path: Path) -> None:
    result = _fresh_python(
        f"""
        import json, sys
        from bionodulo.nodes.registry import NodeRegistry

        registry = NodeRegistry.create_isolated()
        node_class = registry.get({SAMPLE_ID!r})
        print(json.dumps({{
            "module": node_class.__module__,
            "loaded": sorted(registry._loaded),
            "registered": sorted(registry.all()),
            "builtin_modules": sum(name.startswith("bionodulo.nodes.builtin.") for name in sys.modules),
        }}))
        """,
        tmp_path,
    )

    assert result["module"] == NODE_INDEX[SAMPLE_ID]
    assert result["loaded"] == [NODE_INDEX[SAMPLE_ID]]
    assert result["registered"] == [SAMPLE_ID]
    # The module's own helpers come with it; the other families do not.
    assert 0 < result["builtin_modules"] < len(set(NODE_INDEX.values())) // 4


def test_two_threads_resolving_one_family_at_once_both_succeed(tmp_path: Path) -> None:
    # A family package imports its node modules and they import it back. Two
    # threads entering that cycle together make Python fail one import with a
    # deadlock error unless the registry imports one module at a time.
    result = _fresh_python(
        """
        import json, threading
        from bionodulo.nodes.registry import NodeRegistry

        registry = NodeRegistry.create_isolated()
        node_ids = ["samtools_sort", "samtools_view"]
        start = threading.Barrier(len(node_ids))
        resolved = {}

        def look_up(node_id):
            start.wait(timeout=60)
            resolved[node_id] = registry.get(node_id) is not None

        threads = [threading.Thread(target=look_up, args=(node_id,)) for node_id in node_ids]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=300)
        print(json.dumps({"resolved": resolved, "import_errors": registry.import_errors}))
        """,
        tmp_path,
    )

    assert result == {"resolved": {"samtools_sort": True, "samtools_view": True}, "import_errors": {}}


def test_custom_node_load_and_builtin_lookup_at_once_both_succeed(tmp_path: Path) -> None:
    custom_nodes = tmp_path / "custom_nodes"
    custom_nodes.mkdir()
    (custom_nodes / "extends_builtin.py").write_text(
        textwrap.dedent(
            """
            from bionodulo.nodes.builtin.samtools_family.sort import SamtoolsSortNode

            class ExtendedSortNode(SamtoolsSortNode):
                NODE_ID = "lazy_extended_sort"
                GIT_URL = "https://example.test/extended-sort.git"
            """
        ),
        encoding="utf-8",
    )

    result = _fresh_python(
        f"""
        import json, threading
        from bionodulo.nodes.registry import NodeRegistry

        registry = NodeRegistry.create_isolated()
        start = threading.Barrier(2)
        outcome = {{}}

        def load_custom():
            start.wait(timeout=60)
            registry.load_custom_nodes({str(custom_nodes)!r})
            outcome["custom"] = registry.get("lazy_extended_sort") is not None

        def look_up():
            start.wait(timeout=60)
            outcome["builtin"] = registry.get("samtools_view") is not None

        threads = [threading.Thread(target=load_custom), threading.Thread(target=look_up)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=300)
        print(json.dumps({{"outcome": outcome, "import_errors": registry.import_errors}}))
        """,
        tmp_path,
    )

    assert result == {"outcome": {"custom": True, "builtin": True}, "import_errors": {}}


@pytest.fixture
def startup_loads(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[bool]:
    """Record every eager builtin load ``create_app`` asks for."""
    loads: list[bool] = []
    monkeypatch.setattr(NodeRegistry, "load_builtin_nodes", lambda self, *, strict=False: loads.append(strict) or 0)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_EAGER_BUILTINS", raising=False)
    return loads


def test_app_start_skips_the_eager_load_when_the_index_exists(startup_loads: list[bool]) -> None:
    import server

    app = server.create_app()

    assert app.state.node_registry.has_index() is True
    assert startup_loads == []


def test_app_start_loads_every_builtin_when_asked_to(
    startup_loads: list[bool], monkeypatch: pytest.MonkeyPatch
) -> None:
    import server

    monkeypatch.setenv("BIONODULO_EAGER_BUILTINS", "1")
    server.create_app()

    assert startup_loads == [False]


def test_app_start_loads_every_builtin_when_the_index_is_missing(
    startup_loads: list[bool], monkeypatch: pytest.MonkeyPatch
) -> None:
    import server

    monkeypatch.setattr(NodeRegistry, "has_index", lambda self: False)
    server.create_app()

    assert startup_loads == [False]


def test_registry_without_an_index_reports_it(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(registry_module, "_NODE_INDEX_PATH", tmp_path / "absent.json")

    assert NodeRegistry.create_isolated().has_index() is False
    assert NodeRegistry.create_isolated().get(SAMPLE_ID) is None


def test_registry_without_the_metadata_manifest_reports_it(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Without the manifest the catalogue can only come from loaded classes,
    # so the server has to import them all, though lookups still work.
    monkeypatch.setattr(registry_module, "_NODE_METADATA_PATH", tmp_path / "absent.json")
    registry = NodeRegistry.create_isolated()

    assert registry.has_index() is False
    assert registry.get(SAMPLE_ID) is not None


METADATA_BYTES = (REPO_ROOT / "bionodulo/nodes/node_metadata.json").read_bytes()


@pytest.mark.parametrize(
    "content",
    [METADATA_BYTES[: len(METADATA_BYTES) // 2], b"{}", b"[]", b"", b"\xff\xfe not json"],
    ids=["truncated", "empty-object", "list", "empty-file", "garbage"],
)
def test_damaged_metadata_manifest_is_reported_and_not_trusted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture, content: bytes
) -> None:
    damaged = tmp_path / "node_metadata.json"
    damaged.write_bytes(content)
    monkeypatch.setattr(registry_module, "_NODE_METADATA_PATH", damaged)

    with caplog.at_level(logging.ERROR, logger="bionodulo.nodes.registry"):
        assert NodeRegistry.create_isolated().has_index() is False

    assert [record.levelname for record in caplog.records] == ["ERROR"]
    assert str(damaged) in caplog.records[0].getMessage()


def test_metadata_manifest_that_misses_an_indexed_node_is_not_trusted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    metadata = json.loads(METADATA_BYTES)
    del metadata[SAMPLE_ID]
    partial = tmp_path / "node_metadata.json"
    partial.write_text(json.dumps(metadata), encoding="utf-8")
    monkeypatch.setattr(registry_module, "_NODE_METADATA_PATH", partial)

    with caplog.at_level(logging.ERROR, logger="bionodulo.nodes.registry"):
        assert NodeRegistry.create_isolated().has_index() is False

    assert SAMPLE_ID in caplog.records[0].getMessage()


def test_index_that_misses_a_described_node_is_not_trusted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The catalogue would list the node and validation would call its type unregistered."""
    index = json.loads((REPO_ROOT / "bionodulo/nodes/node_index.json").read_text(encoding="utf-8"))
    del index[SAMPLE_ID]
    partial = tmp_path / "node_index.json"
    partial.write_text(json.dumps(index), encoding="utf-8")
    monkeypatch.setattr(registry_module, "_NODE_INDEX_PATH", partial)

    with caplog.at_level(logging.ERROR, logger="bionodulo.nodes.registry"):
        assert NodeRegistry.create_isolated().has_index() is False

    (record,) = caplog.records
    assert record.levelname == "ERROR"
    assert str(partial) in record.getMessage() and SAMPLE_ID in record.getMessage()


def test_damaged_index_is_reported_and_not_trusted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    damaged = tmp_path / "node_index.json"
    damaged.write_text('{"bwa_index": "bionodulo.nodes.bui', encoding="utf-8")
    monkeypatch.setattr(registry_module, "_NODE_INDEX_PATH", damaged)

    with caplog.at_level(logging.ERROR, logger="bionodulo.nodes.registry"):
        registry = NodeRegistry.create_isolated()

    assert registry.has_index() is False
    assert str(damaged) in caplog.records[0].getMessage()


def test_server_with_a_truncated_metadata_manifest_serves_the_whole_catalogue(tmp_path: Path) -> None:
    damaged = tmp_path / "node_metadata.json"
    damaged.write_bytes(METADATA_BYTES[: len(METADATA_BYTES) // 3])

    result = _fresh_python(
        f"""
        import hashlib, json, logging
        from pathlib import Path
        from fastapi.testclient import TestClient
        from bionodulo.nodes import registry as registry_module

        errors = []

        class Keep(logging.Handler):
            def emit(self, record):
                if record.levelno >= logging.ERROR:
                    errors.append(record.getMessage())

        logging.getLogger("bionodulo.nodes.registry").addHandler(Keep())
        registry_module._NODE_METADATA_PATH = Path({str(damaged)!r})
        import server

        app = server.create_app()
        with TestClient(app) as client:
            response = client.get("/api/object_info", headers={{"Accept-Encoding": "identity"}})
        print(json.dumps({{
            "status": response.status_code,
            "ids": len(response.json()),
            "sha256": hashlib.sha256(response.content).hexdigest(),
            "errors": errors,
        }}))
        """,
        tmp_path,
    )

    complete, _compressed, _etag = NodeRegistry.create_isolated().object_info_payload()
    assert result["status"] == 200
    assert result["ids"] == len(NODE_INDEX)
    # Built from the classes themselves, byte for byte the catalogue the
    # manifest describes.
    assert result["sha256"] == hashlib.sha256(complete).hexdigest()
    assert len(result["errors"]) == 1 and str(damaged) in result["errors"][0]


# ── A source checkout whose builtin tree moved on from the index ─────────


@pytest.fixture
def builtin_tree(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, NodeRegistry]:
    """A small builtin tree in a source checkout, indexed a while ago."""
    root = tmp_path / "builtin"
    family = root / "probe_family"
    family.mkdir(parents=True)
    for path in (root / "__init__.py", family / "__init__.py", family / "adapter.py", family / "one.py"):
        path.write_text("", encoding="utf-8")
    # Data files next to modules, and folders that are not packages, are not modules.
    (family / "assets").mkdir()
    (family / "assets" / "script.py").write_text("", encoding="utf-8")
    (family / "README.md").write_text("", encoding="utf-8")
    index_path, metadata_path = tmp_path / "node_index.json", tmp_path / "node_metadata.json"
    index_path.write_text("{}", encoding="utf-8")
    metadata_path.write_text("{}", encoding="utf-8")
    generated = time.time() - 100
    for path in (index_path, metadata_path):
        os.utime(path, (generated, generated))
    for path in root.rglob("*"):
        os.utime(path, (generated - 50, generated - 50))
    monkeypatch.setattr(registry_module, "_BUILTIN_DIR", root)
    monkeypatch.setattr(registry_module, "_NODE_INDEX_PATH", index_path)
    monkeypatch.setattr(registry_module, "_NODE_METADATA_PATH", metadata_path)
    monkeypatch.setattr(registry_module, "_SOURCE_CHECKOUT_MARKER", tmp_path)
    registry = NodeRegistry.create_isolated()
    registry._node_index = {"probe_one": BUILTIN_PREFIX + "probe_family.one"}
    return root, registry


def test_index_that_matches_the_tree_gives_no_warning(
    builtin_tree: tuple[Path, NodeRegistry], caplog: pytest.LogCaptureFixture
) -> None:
    _root, registry = builtin_tree
    with caplog.at_level(logging.WARNING, logger="bionodulo.nodes.registry"):
        registry.warn_if_index_is_stale()

    assert caplog.records == []


def test_stale_index_in_a_source_checkout_gets_one_warning(
    builtin_tree: tuple[Path, NodeRegistry], caplog: pytest.LogCaptureFixture
) -> None:
    root, registry = builtin_tree
    registry._node_index["probe_gone"] = BUILTIN_PREFIX + "probe_family.gone"
    for name in ("new_node", "two", "three", "four", "five", "six"):
        (root / "probe_family" / f"{name}.py").write_text("", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="bionodulo.nodes.registry"):
        registry.warn_if_index_is_stale()

    assert len(caplog.records) == 1
    message = caplog.records[0].getMessage()
    assert "1 indexed module(s) have no file (bionodulo.nodes.builtin.probe_family.gone)" in message
    assert "6 module(s) were added or changed" in message
    assert BUILTIN_PREFIX + "probe_family.five" in message
    # At most five names per kind; the rest are counted.
    assert sum(BUILTIN_PREFIX + f"probe_family.{name}" in message for name in ("new_node", "two", "three", "four", "five", "six")) == 5
    assert "assets" not in message
    assert "python scripts/gen_node_index.py" in message


def test_packaged_install_skips_the_tree_check(
    builtin_tree: tuple[Path, NodeRegistry], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _root, registry = builtin_tree
    monkeypatch.setattr(registry_module, "_SOURCE_CHECKOUT_MARKER", tmp_path / "no-git-here")

    def refuse() -> dict[str, float]:
        raise AssertionError("the builtin tree was walked")

    monkeypatch.setattr(registry_module, "_builtin_modules_on_disk", refuse)

    registry.warn_if_index_is_stale()


def test_app_start_checks_the_tree_only_on_the_lazy_path(
    startup_loads: list[bool], monkeypatch: pytest.MonkeyPatch
) -> None:
    import server

    checks: list[bool] = []
    monkeypatch.setattr(NodeRegistry, "warn_if_index_is_stale", lambda self: checks.append(True))

    server.create_app()
    assert checks == [True]

    monkeypatch.setenv("BIONODULO_EAGER_BUILTINS", "1")
    server.create_app()
    assert checks == [True]


# ── A CWL export or a job looks up only the nodes it needs ───────────────

NORMALIZE_WIDGETS = {"method": "min_max", "id_columns": "gene", "axis": "columns", "output_type": "TSV"}


def _normalize_workflow() -> dict[str, Any]:
    return {
        "nodes": [{
            "id": "norm",
            "type": "normalize_data",
            "inputs": {"table": {"type": "FILE"}},
            "widgets": NORMALIZE_WIDGETS,
            "outputs": {"normalized_table": {"path": "results/norm/normalized.tsv"}},
        }],
        "edges": [],
    }


def test_cwl_export_and_its_node_runner_import_only_the_exported_family(tmp_path: Path) -> None:
    table = tmp_path / "counts.tsv"
    table.write_text("gene\ts1\ts2\nA\t10\t20\nB\t5\t5\n", encoding="utf-8")
    output = tmp_path / "out"
    output.mkdir()

    result = _fresh_python(
        f"""
        import asyncio, json, sys
        from pathlib import Path
        from bionodulo.nodes.registry import NodeRegistry

        def every_builtin(self, *args, **kwargs):
            raise AssertionError("every builtin module was imported to look one node up")

        NodeRegistry.load_builtin_nodes = every_builtin
        from bionodulo.converter import cwl_node_runner
        from bionodulo.converter.cwl_converter import export_to_cwl

        def families():
            return sorted({{name.split(".")[3] for name in sys.modules if name.startswith("bionodulo.nodes.builtin.")}})

        exported = export_to_cwl({_normalize_workflow()!r})
        after_export = families()
        status = asyncio.run(cwl_node_runner._run(
            "normalize_data", Path({str(output)!r}), {{"table": {str(table)!r}, **{NORMALIZE_WIDGETS!r}}},
        ))
        print(json.dumps({{
            "files": sorted(exported),
            "after_export": after_export,
            "after_runner": families(),
            "builtin_modules": sum(name.startswith("bionodulo.nodes.builtin.") for name in sys.modules),
            "status": status,
        }}))
        """,
        tmp_path,
    )

    assert result["files"] == ["bionodulo-roundtrip.json", "tools/norm.cwl", "workflow.cwl"]
    # normalize_data's family and the shared helpers its module imports.
    assert "data_transform_family" in result["after_export"]
    assert result["after_runner"] == result["after_export"]
    assert result["builtin_modules"] < 100
    assert result["status"] == 0
    assert (output / "normalized_table_output").read_text(encoding="utf-8").splitlines() == [
        "gene\ts1\ts2", "A\t0\t1", "B\t0\t0",
    ]


class _NormalizeOverride(BaseNode):
    NODE_ID = "normalize_data"
    RETURN_TYPES = ("TABLE",)
    RETURN_NAMES = ("normalized_table",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {"table": ("TABLE", {}), "override_only": ("STRING", {"default": "x"})}}

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        return {"outputs": {}}


def test_cwl_export_looks_nodes_up_in_the_registry_it_is_given() -> None:
    from bionodulo.workflow.export import export_workflow

    registry = NodeRegistry.create_isolated()
    exported = json.loads(export_workflow(_normalize_workflow(), "cwl", registry=registry))

    assert registry._loaded == {NODE_INDEX["normalize_data"]}

    # The exported step runs cwl_node_runner, which knows builtin nodes only:
    # a custom node holding the id in this registry does not change the tool.
    overridden = NodeRegistry.create_isolated()
    overridden.register(_NormalizeOverride)
    assert json.loads(export_workflow(_normalize_workflow(), "cwl", registry=overridden)) == exported
    assert "override_only" not in exported["tools/norm.cwl"]


def test_cwl_export_and_runner_name_a_node_type_they_cannot_find(monkeypatch: pytest.MonkeyPatch) -> None:
    from bionodulo.converter import cwl_node_runner
    from bionodulo.converter.cwl_converter import export_to_cwl

    def unindexed() -> NodeRegistry:
        registry = NodeRegistry.create_isolated()
        registry._node_index = {}
        return registry

    workflow = _normalize_workflow()
    workflow["nodes"][0]["ui"] = {"title": "Normalize counts"}
    with pytest.raises(ValueError, match=(
        r"\ACWL export cannot carry 'Normalize counts' \(normalize_data\): this installation does not have that node type\Z"
    )):
        export_to_cwl(workflow, registry=unindexed())

    monkeypatch.setattr(cwl_node_runner, "NodeRegistry", SimpleNamespace(create_isolated=unindexed))
    with pytest.raises(ValueError, match=r"\AUnknown BioNodulo node type: normalize_data\Z"):
        asyncio.run(cwl_node_runner._run("normalize_data", Path("."), {}))


# ── The manifest is the catalogue ────────────────────────────────────────


@pytest.fixture(scope="module")
def eager_registry() -> NodeRegistry:
    registry = NodeRegistry.create_isolated()
    registry.load_builtin_nodes(strict=True)
    return registry


def test_manifest_matches_every_live_class_including_key_order(eager_registry: NodeRegistry) -> None:
    manifest = registry_module._load_builtin_metadata()
    node_classes = eager_registry.all()

    assert sorted(manifest) == sorted(node_classes) == sorted(NODE_INDEX)
    differing = [
        node_id
        for node_id, node_class in node_classes.items()
        if json.dumps(manifest[node_id]) != json.dumps(node_info(node_class))
    ]
    assert differing == []


def test_lazy_catalogue_is_byte_identical_to_the_eager_one(eager_registry: NodeRegistry) -> None:
    lazy = NodeRegistry.create_isolated()

    lazy_body, lazy_compressed, lazy_etag = lazy.object_info_payload()
    eager_body, eager_compressed, eager_etag = eager_registry.object_info_payload()

    assert lazy.all() == {}
    assert lazy_body == eager_body
    assert lazy_compressed == eager_compressed
    assert lazy_etag == eager_etag


def test_payload_is_the_catalogue_as_compact_utf8_json() -> None:
    registry = NodeRegistry.create_isolated()
    registry.register(ProbeNode)

    body, compressed, etag = registry.object_info_payload()

    assert json.loads(body) == json.loads(json.dumps(registry.object_info()))
    assert gzip.decompress(compressed) == body
    assert etag == f'W/"{hashlib.sha256(body).hexdigest()}"'
    # Declared input order survives: the editor lays out widgets in it.
    entry = json.loads(body)[ProbeNode.NODE_ID]
    assert list(entry["input"]["required"]) == ["zeta", "alpha"]
    assert list(json.loads(body)) == sorted(json.loads(body))
    # Compact, with text outside ASCII written as itself.
    assert '"display_name":"Lazy probe µ"'.encode("utf-8") in body
    assert entry["input"]["required"]["alpha"] == ["FLOAT", {"default": 1e-05}]


def test_payload_accepts_values_plain_json_cannot_write() -> None:
    class OddConfigNode(ProbeNode):
        NODE_ID = "lazy_probe_odd_config"

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
            return {"required": {"where": ("STRING", {"default": Path("data"), "choices": {"only"}})}}

    registry = NodeRegistry.create_isolated()
    registry.register(OddConfigNode)

    body, _compressed, _etag = registry.object_info_payload()

    config = json.loads(body)[OddConfigNode.NODE_ID]["input"]["required"]["where"][1]
    assert config == {"default": "data", "choices": ["only"]}


# ── Generation: when the payload is rebuilt ──────────────────────────────


def test_importing_an_unchanged_builtin_keeps_the_served_payload() -> None:
    registry = NodeRegistry.create_isolated()
    before = registry.object_info_payload()
    catalogue = registry.object_info()
    generation = registry._generation

    assert registry.get(SAMPLE_ID) is not None
    assert registry.has(SAMPLE_ID)

    after = registry.object_info_payload()
    assert registry._generation == generation
    assert after[0] is before[0] and after[1] is before[1] and after[2] == before[2]
    assert registry.object_info() is catalogue


def test_importing_a_builtin_the_manifest_misdescribes_serves_the_live_class(monkeypatch: pytest.MonkeyPatch) -> None:
    stale = dict(registry_module._load_builtin_metadata())
    stale[SAMPLE_ID] = {**stale[SAMPLE_ID], "display_name": "Out of date"}
    monkeypatch.setattr(registry_module, "_BUILTIN_METADATA_CACHE", (registry_module._NODE_METADATA_PATH, stale))
    registry = NodeRegistry.create_isolated()
    _body, _compressed, etag_before = registry.object_info_payload()
    assert registry.object_info()[SAMPLE_ID]["display_name"] == "Out of date"

    node_class = registry.get(SAMPLE_ID)

    assert node_class is not None
    assert registry.object_info()[SAMPLE_ID]["display_name"] == node_class.DISPLAY_NAME != "Out of date"
    assert registry.object_info_payload()[2] != etag_before


def test_registering_and_clearing_change_the_payload_and_restore_it() -> None:
    registry = NodeRegistry.create_isolated()
    _body, _compressed, original = registry.object_info_payload()

    registry.register(ProbeNode)
    body, _compressed, with_probe = registry.object_info_payload()
    assert with_probe != original
    assert ProbeNode.NODE_ID in json.loads(body)

    registry.clear()
    body, _compressed, cleared = registry.object_info_payload()
    assert ProbeNode.NODE_ID not in json.loads(body)
    # The tag names the content, so the same catalogue gets the same tag back.
    assert cleared == original


def test_custom_node_swap_changes_the_payload_only_when_nodes_change(tmp_path: Path) -> None:
    custom_nodes = tmp_path / "custom_nodes"
    custom_nodes.mkdir()
    registry = NodeRegistry.create_isolated()
    _body, _compressed, original = registry.object_info_payload()
    generation = registry._generation

    assert registry.load_custom_nodes(custom_nodes) == 0
    assert registry._generation == generation

    (custom_nodes / "lazy_swap.py").write_text(
        textwrap.dedent(
            """
            from bionodulo.nodes.base import BaseNode

            class LazySwapNode(BaseNode):
                NODE_ID = "lazy_swap_node"
                GIT_URL = "https://example.test/lazy-swap.git"

                async def run(self, **kwargs):
                    return {}
            """
        ),
        encoding="utf-8",
    )
    assert registry.load_custom_nodes(custom_nodes) == 1
    body, _compressed, with_custom = registry.object_info_payload()
    assert with_custom != original
    assert "lazy_swap_node" in json.loads(body)

    (custom_nodes / "lazy_swap.py").unlink()
    assert registry.load_custom_nodes(custom_nodes) == 0
    assert registry.object_info_payload()[2] == original


def test_concurrent_requests_encode_the_payload_once(monkeypatch: pytest.MonkeyPatch) -> None:
    encodings: list[int] = []
    real_encode = registry_module._encode_object_info

    def counting_encode(info: dict[str, Any]) -> bytes:
        encodings.append(len(info))
        return real_encode(info)

    monkeypatch.setattr(registry_module, "_encode_object_info", counting_encode)
    registry = NodeRegistry.create_isolated()
    start = threading.Barrier(8)
    results: list[tuple[bytes, bytes, str]] = []

    def request() -> None:
        start.wait(timeout=30)
        results.append(registry.object_info_payload())

    threads = [threading.Thread(target=request) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)

    assert len(results) == 8
    assert all(result[0] is results[0][0] for result in results)
    assert encodings == [len(NODE_INDEX)]


# ── /api/object_info over HTTP ───────────────────────────────────────────


@pytest.fixture
def catalogue_api() -> Iterator[tuple[TestClient, NodeRegistry, FastAPI]]:
    from bionodulo.api import routes

    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    registry = NodeRegistry.create_isolated()
    app.state.node_registry = registry
    with TestClient(app) as client:
        yield client, registry, app


def _raw_get(client: TestClient, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
    """GET the catalogue and return the body exactly as sent, without decoding it."""
    with client.stream("GET", "/api/object_info", headers=headers) as response:
        raw = b"".join(response.iter_raw())
    return response.status_code, dict(response.headers), raw


def test_catalogue_is_served_as_gzip_or_identity_with_the_same_content(
    catalogue_api: tuple[TestClient, NodeRegistry, FastAPI]
) -> None:
    client, registry, _app = catalogue_api
    body, compressed, etag = registry.object_info_payload()

    status, headers, raw = _raw_get(client, {"Accept-Encoding": "gzip, deflate, br"})
    assert status == 200
    assert headers["content-encoding"] == "gzip"
    assert headers["content-type"] == "application/json"
    assert headers["etag"] == etag
    assert headers["cache-control"] == "no-cache"
    assert headers["vary"] == "Accept-Encoding"
    assert raw == compressed
    assert len(raw) < 500_000
    assert int(headers["content-length"]) == len(raw)

    status, headers, identity = _raw_get(client, {"Accept-Encoding": "identity"})
    assert status == 200
    assert "content-encoding" not in headers
    assert headers["etag"] == etag
    assert headers["vary"] == "Accept-Encoding"
    assert identity == body
    assert json.loads(gzip.decompress(raw)) == json.loads(identity)
    assert sorted(json.loads(identity)) == sorted(NODE_INDEX)


@pytest.mark.parametrize(
    "accept_encoding,expected",
    [
        ("gzip", True),
        ("GZIP", True),
        ("x-gzip", True),
        ("br;q=1.0, gzip;q=0.5", True),
        ("*", True),
        ("deflate, *;q=0.1", True),
        ("gzip;q=0", False),
        ("gzip; q=0.0, identity", False),
        ("gzip;q=oops", False),
        ("br, deflate", False),
        ("identity", False),
        ("", False),
        (None, False),
    ],
)
def test_gzip_is_sent_only_to_clients_that_accept_it(accept_encoding: str | None, expected: bool) -> None:
    from bionodulo.api.routes.registry import _accepts_gzip

    assert _accepts_gzip(accept_encoding) is expected


def test_repeated_request_with_the_etag_gets_a_304(catalogue_api: tuple[TestClient, NodeRegistry, FastAPI]) -> None:
    client, _registry, _app = catalogue_api
    first = client.get("/api/object_info")
    etag = first.headers["etag"]
    assert first.status_code == 200 and etag.startswith('W/"')

    for if_none_match in (etag, etag.removeprefix("W/"), f'"something-else", {etag}', "*"):
        status, headers, raw = _raw_get(client, {"If-None-Match": if_none_match})
        assert status == 304, if_none_match
        assert raw == b""
        assert headers["etag"] == etag
        assert headers["cache-control"] == "no-cache"
        assert headers["vary"] == "Accept-Encoding"

    for if_none_match in ('"something-else"', etag.replace('"', ""), etag.replace('W/"', 'W/"0')):
        assert client.get("/api/object_info", headers={"If-None-Match": if_none_match}).status_code == 200


def test_etag_changes_when_the_registry_changes(catalogue_api: tuple[TestClient, NodeRegistry, FastAPI]) -> None:
    client, registry, _app = catalogue_api
    old_etag = client.get("/api/object_info").headers["etag"]

    registry.register(ProbeNode)
    refreshed = client.get("/api/object_info", headers={"If-None-Match": old_etag})

    assert refreshed.status_code == 200
    assert refreshed.headers["etag"] != old_etag
    assert ProbeNode.NODE_ID in refreshed.json()
    assert client.get("/api/object_info", headers={"If-None-Match": refreshed.headers["etag"]}).status_code == 304


def test_requests_do_not_serialize_or_compress_again(
    catalogue_api: tuple[TestClient, NodeRegistry, FastAPI], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _registry, _app = catalogue_api
    work: list[str] = []
    real_encode, real_compress = registry_module._encode_object_info, gzip.compress
    monkeypatch.setattr(
        registry_module, "_encode_object_info", lambda info: work.append("encode") or real_encode(info)
    )
    monkeypatch.setattr(
        registry_module.gzip, "compress", lambda *args, **kwargs: work.append("compress") or real_compress(*args, **kwargs)
    )

    for headers in ({"Accept-Encoding": "gzip"}, {"Accept-Encoding": "identity"}, {"Accept-Encoding": "gzip"}):
        assert client.get("/api/object_info", headers=headers).status_code == 200
    client.get("/api/object_info/" + SAMPLE_ID)
    assert client.get("/api/object_info", headers={"Accept-Encoding": "gzip"}).status_code == 200

    assert work == ["encode", "compress"]


def test_shared_editor_sends_the_catalogue_uncompressed(
    catalogue_api: tuple[TestClient, NodeRegistry, FastAPI]
) -> None:
    # The website proxy forwards the headers it receives with a body its HTTP
    # client already decompressed, so a Content-Encoding would mislabel it.
    client, registry, app = catalogue_api
    app.state.cloud_settings = CloudSettings(editor_mode=True)
    body, _compressed, etag = registry.object_info_payload()

    status, headers, raw = _raw_get(client, {"Accept-Encoding": "gzip, deflate"})

    assert status == 200
    assert "content-encoding" not in headers
    assert raw == body
    assert headers["etag"] == etag


def test_current_catalogue_is_answered_while_every_worker_thread_is_busy() -> None:
    from bionodulo.api import routes

    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    registry = NodeRegistry.create_isolated()
    app.state.node_registry = registry
    release = threading.Event()

    @app.post("/test/occupy-worker-threads")
    async def occupy_worker_threads() -> None:
        # What long node bodies do to the pool asyncio.to_thread uses.
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=2))
        for _ in range(2):
            loop.run_in_executor(None, release.wait)

    def get_in_time(client: TestClient, headers: dict[str, str]) -> Any:
        answer: dict[str, Any] = {}
        request = threading.Thread(target=lambda: answer.update(response=client.get("/api/object_info", headers=headers)))
        request.start()
        request.join(timeout=15)
        return answer.get("response")

    with TestClient(app) as client:
        etag = client.get("/api/object_info").headers["etag"]
        client.post("/test/occupy-worker-threads")
        try:
            not_modified = get_in_time(client, {"If-None-Match": etag})
            full = get_in_time(client, {"Accept-Encoding": "identity"})
        finally:
            release.set()

        assert not_modified is not None and not_modified.status_code == 304
        assert full is not None and full.status_code == 200 and full.headers["etag"] == etag

        # A changed registry is still rebuilt, on a worker thread once one is free.
        registry.register(ProbeNode)
        rebuilt = client.get("/api/object_info", headers={"If-None-Match": etag})
        assert rebuilt.status_code == 200
        assert ProbeNode.NODE_ID in rebuilt.json()


def test_single_node_lookup_still_returns_live_metadata(catalogue_api: tuple[TestClient, NodeRegistry, FastAPI]) -> None:
    client, registry, _app = catalogue_api

    response = client.get(f"/api/object_info/{SAMPLE_ID}")

    assert response.status_code == 200
    assert response.json() == json.loads(json.dumps(node_info(registry.get(SAMPLE_ID))))
    assert response.json() == client.get("/api/object_info").json()[SAMPLE_ID]
    assert client.get("/api/object_info/definitely_not_a_node").status_code == 404


def test_only_catalog_lookups_leave_the_event_loop_thread() -> None:
    from bionodulo.api import routes

    class RecordingRegistry:
        def __init__(self) -> None:
            self.threads: dict[str, int] = {}

        def object_info(self, node_id: str) -> dict[str, Any]:
            self.threads[node_id] = threading.get_ident()
            return {"name": node_id}

    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    registry = RecordingRegistry()
    app.state.node_registry = registry

    @app.get("/loop-thread")
    async def loop_thread() -> int:
        return threading.get_ident()

    generated_id = "biotools_" + "0" * 32
    with TestClient(app) as client:
        event_loop_thread = client.get("/loop-thread").json()
        assert client.get(f"/api/object_info/{SAMPLE_ID}").json() == {"name": SAMPLE_ID}
        assert client.get(f"/api/object_info/{generated_id}").json() == {"name": generated_id}

    # A node lookup imports at most one node family, once, and does not wait
    # for a worker thread; reading the bio.tools database does not hold up
    # the event loop.
    assert registry.threads[SAMPLE_ID] == event_loop_thread
    assert registry.threads[generated_id] != event_loop_thread


# ── Failed imports ───────────────────────────────────────────────────────


def test_failing_lazy_import_is_attempted_once(monkeypatch: pytest.MonkeyPatch) -> None:
    broken_module = NODE_INDEX[SAMPLE_ID]
    attempts: list[str] = []
    real_import = importlib.import_module
    failing = True

    def flaky_import(name: str, *args: object, **kwargs: object) -> object:
        if name == broken_module:
            attempts.append(name)
            if failing:
                raise ImportError("synthetic lazy failure")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("bionodulo.nodes.registry.importlib.import_module", flaky_import)
    registry = NodeRegistry.create_isolated()

    assert registry.get(SAMPLE_ID) is None
    assert registry.get(SAMPLE_ID) is None
    assert registry.has(SAMPLE_ID) is False
    assert registry.object_info(SAMPLE_ID) == {}
    assert attempts == [broken_module]
    assert "synthetic lazy failure" in registry.import_errors[broken_module]
    # The catalogue still lists the node: it comes from the manifest.
    assert SAMPLE_ID in registry.object_info()

    failing = False
    assert registry.get(SAMPLE_ID) is None
    # Once the retry interval has passed, the next lookup imports it again.
    registry._import_failed_at[broken_module] -= registry_module._FAILED_IMPORT_RETRY_SECONDS + 1
    assert registry.get(SAMPLE_ID) is not None
    assert broken_module not in registry.import_errors
    assert attempts == [broken_module, broken_module]


def test_clear_forgets_import_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    broken_module = NODE_INDEX[SAMPLE_ID]
    real_import = importlib.import_module
    failing = True

    def flaky_import(name: str, *args: object, **kwargs: object) -> object:
        if name == broken_module and failing:
            raise ImportError("synthetic lazy failure")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("bionodulo.nodes.registry.importlib.import_module", flaky_import)
    registry = NodeRegistry.create_isolated()
    assert registry.get(SAMPLE_ID) is None
    assert registry.import_errors

    failing = False
    registry.clear()

    assert registry.import_errors == {}
    assert registry.get(SAMPLE_ID) is not None


def test_explicit_load_retries_a_module_whose_lazy_import_failed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import bionodulo.nodes.builtin as builtin_pkg

    package_root = tmp_path / "builtin"
    package_root.mkdir()
    (package_root / "__init__.py").write_text("", encoding="utf-8")
    module_name = BUILTIN_PREFIX + "lazy_retry_probe"
    source = textwrap.dedent(
        """
        from bionodulo.nodes.base import BaseNode

        class LazyRetryNode(BaseNode):
            NODE_ID = "lazy_retry_node"

            async def run(self, **kwargs):
                return {}
        """
    )
    (package_root / "lazy_retry_probe.py").write_text("raise ImportError('not yet installed')\n", encoding="utf-8")
    monkeypatch.setattr(builtin_pkg, "__file__", str(package_root / "__init__.py"))
    monkeypatch.setattr(builtin_pkg, "__path__", [str(package_root)], raising=False)
    registry = NodeRegistry.create_isolated()
    registry._node_index = {"lazy_retry_node": module_name}
    try:
        assert registry.get("lazy_retry_node") is None
        assert module_name in registry.import_errors

        (package_root / "lazy_retry_probe.py").write_text(source, encoding="utf-8")
        importlib.invalidate_caches()

        assert registry.load_builtin_nodes(strict=True) == 1
        assert registry.import_errors == {}
        assert registry.get("lazy_retry_node") is not None
    finally:
        sys.modules.pop(module_name, None)


# ── bio.tools catalog expansion ──────────────────────────────────────────


@pytest.fixture
def packed_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Path, Path, list[dict[str, Any]]]]:
    """A small packed catalog and the cache directory its expansion goes to."""
    records = [
        {"biotoolsID": "lazy-one", "name": "Lazy one", "description": "First record"},
        {"biotoolsID": "lazy-two", "name": "Lazy two", "description": "Second record"},
    ]
    packed = tmp_path / "catalog.sqlite.gz"
    _generate_packed(tmp_path, records, packed)
    cache_root = tmp_path / "cache"
    cache_root.mkdir()
    monkeypatch.setenv("BIONODULO_CACHE_DIR", str(cache_root))
    _forget_expansion()
    try:
        yield packed, cache_root / "bionodulo-biotools", records
    finally:
        # The shared connection holds the expanded file open, which would keep
        # the temporary directory from being removed on Windows.
        _forget_expansion()


def _generate_packed(tmp_path: Path, records: list[dict[str, Any]], packed: Path) -> None:
    content = b"".join(json.dumps(record).encode() + b"\n" for record in records)
    source = tmp_path / f"{packed.name}.source.jsonl"
    source.write_bytes(content)
    manifest = tmp_path / f"{packed.name}.manifest.json"
    manifest.write_text(
        json.dumps({
            "records": len(records), "sha256": hashlib.sha256(content).hexdigest(), "complete": True,
            "completed_at": "2026-09-24T00:00:00Z", "source": "https://bio.tools/api/tool/",
        }),
        encoding="utf-8",
    )
    generate_catalog(source, manifest, packed)


def _forget_expansion() -> None:
    """Put the module back to how a new process finds it."""
    with registry_catalog._EXPANSION_LOCK:
        if registry_catalog._EXPANSION_CONNECTION is not None:
            registry_catalog._EXPANSION_CONNECTION[1].close()
            registry_catalog._EXPANSION_CONNECTION = None
        registry_catalog._expand_catalog.cache_clear()


def test_two_catalog_readers_share_one_expansion_and_one_connection(
    packed_catalog: tuple[Path, Path, list[dict[str, Any]]]
) -> None:
    packed, expansion_dir, records = packed_catalog
    expected = expansion_dir / f"{hashlib.sha256(packed.read_bytes()).hexdigest()}.sqlite"

    first = RegistryCatalog(packed)
    assert first.search()["total"] == len(records)
    assert sorted(expansion_dir.iterdir()) == [expected]
    written = expected.stat().st_mtime_ns
    connection = registry_catalog._EXPANSION_CONNECTION
    assert connection is not None and connection[0] == expected

    second = RegistryCatalog(packed)
    node_id = generated_node_id(records[0]["biotoolsID"])
    assert second.get(node_id)["source_record"] == records[0]
    assert verify_catalog(first)["verified_definitions"] == len(records)

    assert sorted(expansion_dir.iterdir()) == [expected]
    assert expected.stat().st_mtime_ns == written
    assert registry_catalog._EXPANSION_CONNECTION is connection


def test_a_new_process_reuses_the_expansion_already_on_disk(
    packed_catalog: tuple[Path, Path, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    packed, expansion_dir, records = packed_catalog
    RegistryCatalog(packed).search()
    (expanded,) = expansion_dir.iterdir()
    written = expanded.stat().st_mtime_ns
    _forget_expansion()

    def refuse_to_expand(*args: object, **kwargs: object) -> object:
        raise AssertionError("the catalog was expanded again")

    monkeypatch.setattr(registry_catalog.gzip, "open", refuse_to_expand)

    assert RegistryCatalog(packed).search()["total"] == len(records)
    assert sorted(expansion_dir.iterdir()) == [expanded]
    assert expanded.stat().st_mtime_ns == written


def test_catalog_queries_from_several_threads_share_the_connection(
    packed_catalog: tuple[Path, Path, list[dict[str, Any]]]
) -> None:
    packed, expansion_dir, records = packed_catalog
    node_ids = [generated_node_id(record["biotoolsID"]) for record in records]
    errors: list[BaseException] = []

    def query() -> None:
        try:
            for _ in range(25):
                reader = RegistryCatalog(packed)
                assert reader.search()["total"] == len(records)
                assert [reader.get(node_id)["node_id"] for node_id in node_ids] == node_ids
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(exc)

    threads = [threading.Thread(target=query) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)

    assert errors == []
    assert len(list(expansion_dir.iterdir())) == 1


def test_a_changed_catalog_gets_its_own_expansion(
    packed_catalog: tuple[Path, Path, list[dict[str, Any]]], tmp_path: Path
) -> None:
    packed, expansion_dir, records = packed_catalog
    assert RegistryCatalog(packed).search()["total"] == 2
    first_connection = registry_catalog._EXPANSION_CONNECTION

    other = tmp_path / "other.sqlite.gz"
    _generate_packed(tmp_path, records + [{"biotoolsID": "lazy-three", "name": "Lazy three"}], other)

    assert RegistryCatalog(other).search()["total"] == 3
    assert len(list(expansion_dir.glob("*.sqlite"))) == 2
    assert registry_catalog._EXPANSION_CONNECTION is not first_connection
    assert RegistryCatalog(packed).search()["total"] == 2
    assert list(expansion_dir.glob("*.partial")) == []


def test_expansion_cleared_from_disk_is_written_again(packed_catalog: tuple[Path, Path, list[dict[str, Any]]]) -> None:
    packed, expansion_dir, records = packed_catalog
    RegistryCatalog(packed).search()
    (expanded,) = expansion_dir.iterdir()
    # Close the connection but keep the remembered path, as when a temp
    # cleaner removes the file between two uses.
    registry_catalog._EXPANSION_CONNECTION[1].close()
    registry_catalog._EXPANSION_CONNECTION = None
    expanded.unlink()

    assert RegistryCatalog(packed).search()["total"] == len(records)
    assert sorted(expansion_dir.iterdir()) == [expanded]


def test_losing_the_rename_race_uses_the_copy_that_won(
    packed_catalog: tuple[Path, Path, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    packed, expansion_dir, records = packed_catalog
    real_replace = os.replace

    def replace_after_another_process(source: str | Path, target: str | Path) -> None:
        # Another process renamed its copy into place first and holds it open.
        Path(target).write_bytes(Path(source).read_bytes())
        raise PermissionError("target is open in another process")

    monkeypatch.setattr(registry_catalog.os, "replace", replace_after_another_process)
    assert RegistryCatalog(packed).search()["total"] == len(records)
    monkeypatch.setattr(registry_catalog.os, "replace", real_replace)

    assert [path.suffix for path in expansion_dir.iterdir()] == [".sqlite"]


def test_failed_expansion_leaves_no_partial_file(packed_catalog: tuple[Path, Path, list[dict[str, Any]]]) -> None:
    packed, expansion_dir, _records = packed_catalog
    packed.write_bytes(packed.read_bytes()[:-20])

    with pytest.raises(registry_catalog.RegistryCatalogError, match="unavailable"):
        RegistryCatalog(packed).search()

    assert list(expansion_dir.iterdir()) == []


def test_expansion_avoids_a_directory_other_users_can_write(
    packed_catalog: tuple[Path, Path, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    packed, expansion_dir, records = packed_catalog
    monkeypatch.setattr(registry_catalog, "_is_private_directory", lambda directory: False)
    monkeypatch.setattr(registry_catalog, "_PRIVATE_EXPANSION_DIR", None)
    # The folder Windows falls back to is created before it is judged.
    monkeypatch.setenv("LOCALAPPDATA", str(expansion_dir.parent / "local-app-data"))

    assert RegistryCatalog(packed).search()["total"] == len(records)

    connection = registry_catalog._EXPANSION_CONNECTION
    assert connection is not None
    assert list(expansion_dir.iterdir()) == []
    assert connection[0].parent != expansion_dir
    assert connection[0].parent == Path(registry_catalog._PRIVATE_EXPANSION_DIR.name)
    _forget_expansion()
    registry_catalog._PRIVATE_EXPANSION_DIR.cleanup()


class _FakeDirectory:
    """Stands in for a path whose ownership and mode the test chooses."""

    def __init__(self, mode: int, owner: int) -> None:
        self._info = SimpleNamespace(st_mode=mode, st_uid=owner)

    def lstat(self) -> SimpleNamespace:
        return self._info


def test_shared_cache_directory_must_be_writable_by_this_user_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    # The rule for POSIX hosts, where the temp directory is shared.
    monkeypatch.setattr(registry_catalog, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(registry_catalog.os, "getuid", lambda: 1000, raising=False)

    def private(mode: int, owner: int = 1000) -> bool:
        return registry_catalog._is_private_directory(_FakeDirectory(mode, owner))  # type: ignore[arg-type]

    assert private(stat.S_IFDIR | 0o700) is True
    assert private(stat.S_IFDIR | 0o755) is True
    assert private(stat.S_IFDIR | 0o770) is False
    assert private(stat.S_IFDIR | 0o777) is False
    assert private(stat.S_IFDIR | 0o700, owner=0) is False
    # A link is refused even when it points at a private directory.
    assert private(stat.S_IFLNK | 0o777) is False
    assert private(stat.S_IFREG | 0o600) is False


def test_missing_cache_directory_is_not_private(tmp_path: Path) -> None:
    assert registry_catalog._is_private_directory(tmp_path) is True
    assert registry_catalog._is_private_directory(tmp_path / "missing") is False


def test_relative_cache_dir_falls_back_to_the_system_temp_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(registry_catalog.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setenv("BIONODULO_CACHE_DIR", "relative/cache")

    assert registry_catalog._expansion_dir() == tmp_path / "bionodulo-biotools"

    monkeypatch.delenv("BIONODULO_CACHE_DIR")
    assert registry_catalog._expansion_dir() == tmp_path / "bionodulo-biotools"


def test_plain_sqlite_catalog_is_not_held_open(tmp_path: Path) -> None:
    records = [{"biotoolsID": "plain-one", "name": "Plain one"}]
    packed = tmp_path / "plain.sqlite.gz"
    _generate_packed(tmp_path, records, packed)
    plain = tmp_path / "plain.sqlite"
    plain.write_bytes(gzip.decompress(packed.read_bytes()))

    assert RegistryCatalog(plain).search()["total"] == 1

    # Nothing keeps the file open, so its owner can replace it (a rename onto
    # an open file fails on Windows).
    replacement = tmp_path / "replacement.sqlite"
    replacement.write_bytes(plain.read_bytes())
    os.replace(replacement, plain)
    assert RegistryCatalog(plain).search()["total"] == 1


def _expanded_file(expansion_dir: Path) -> Path:
    (expanded,) = expansion_dir.glob("*.sqlite")
    return expanded


def test_expansion_is_on_disk_before_it_gets_its_name(
    packed_catalog: tuple[Path, Path, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    packed, _expansion_dir, records = packed_catalog
    calls: list[str] = []
    real_fsync, real_replace = os.fsync, os.replace
    monkeypatch.setattr(registry_catalog.os, "fsync", lambda fd: calls.append("fsync") or real_fsync(fd))
    monkeypatch.setattr(
        registry_catalog.os, "replace", lambda source, target: calls.append("replace") or real_replace(source, target)
    )

    assert RegistryCatalog(packed).search()["total"] == len(records)

    assert calls == ["fsync", "replace"]


@pytest.mark.parametrize("keep", [0.5, 100, 0], ids=["half", "header-only", "empty"])
def test_truncated_expansion_is_written_again_on_first_use(
    packed_catalog: tuple[Path, Path, list[dict[str, Any]]], keep: float
) -> None:
    packed, expansion_dir, records = packed_catalog
    RegistryCatalog(packed).search()
    expanded = _expanded_file(expansion_dir)
    whole = expanded.read_bytes()
    _forget_expansion()
    # What a crash shortly after the rename, or a cleaner, can leave behind.
    expanded.write_bytes(whole[: int(len(whole) * keep) if keep < 1 else int(keep)])

    assert RegistryCatalog(packed).search()["total"] == len(records)
    assert expanded.read_bytes() == whole


def _damage_schema_page(expanded: Path) -> None:
    """Overwrite the schema on the first page; the header still names the full size."""
    data = bytearray(expanded.read_bytes())
    data[100:4096] = b"\xa5" * (4096 - 100)
    expanded.write_bytes(bytes(data))


def test_expansion_a_query_finds_damaged_is_rebuilt_once(
    packed_catalog: tuple[Path, Path, list[dict[str, Any]]]
) -> None:
    packed, expansion_dir, records = packed_catalog
    RegistryCatalog(packed).search()
    expanded = _expanded_file(expansion_dir)
    whole = expanded.read_bytes()
    _forget_expansion()
    _damage_schema_page(expanded)

    node_id = generated_node_id(records[0]["biotoolsID"])
    assert RegistryCatalog(packed).get(node_id)["node_id"] == node_id
    assert expanded.read_bytes() == whole

    # A second failure in the same process is reported as before.
    _forget_expansion()
    _damage_schema_page(expanded)
    with pytest.raises(sqlite3.DatabaseError):
        RegistryCatalog(packed).search()


def test_damaged_expansion_held_open_elsewhere_is_replaced_by_a_private_copy(
    packed_catalog: tuple[Path, Path, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    packed, expansion_dir, records = packed_catalog
    RegistryCatalog(packed).search()
    expanded = _expanded_file(expansion_dir)
    _forget_expansion()
    _damage_schema_page(expanded)
    damaged = expanded.read_bytes()
    monkeypatch.setattr(registry_catalog, "_PRIVATE_EXPANSION_DIR", None)

    real_unlink = Path.unlink

    def unlink(path: Path, missing_ok: bool = False) -> None:
        # On Windows another process holding the file open keeps it in place.
        if path == expanded:
            raise PermissionError("in use by another process")
        real_unlink(path, missing_ok=missing_ok)

    real_replace = os.replace

    def replace(source: str | Path, target: str | Path) -> None:
        if Path(target) == expanded:
            raise PermissionError("in use by another process")
        real_replace(source, target)

    monkeypatch.setattr(Path, "unlink", unlink)
    monkeypatch.setattr(registry_catalog.os, "replace", replace)

    assert RegistryCatalog(packed).search()["total"] == len(records)

    connection = registry_catalog._EXPANSION_CONNECTION
    assert connection is not None
    assert connection[0].parent == Path(registry_catalog._PRIVATE_EXPANSION_DIR.name)
    assert expanded.read_bytes() == damaged
    _forget_expansion()
    registry_catalog._PRIVATE_EXPANSION_DIR.cleanup()


@pytest.fixture
def windows_profile(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Pretend to run on Windows with ``tmp_path/profile`` as the user's profile."""
    profile = tmp_path / "profile"
    (profile / "AppData" / "Local").mkdir(parents=True)
    monkeypatch.setattr(registry_catalog, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setenv("USERPROFILE", str(profile))
    monkeypatch.setenv("LOCALAPPDATA", str(profile / "AppData" / "Local"))
    monkeypatch.setattr(registry_catalog, "_PRIVATE_EXPANSION_DIR", None)
    return profile


def test_windows_cache_directory_outside_the_profile_gives_way_to_local_app_data(
    windows_profile: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data_drive = tmp_path / "data" / "cache"
    data_drive.mkdir(parents=True)
    monkeypatch.setenv("BIONODULO_CACHE_DIR", str(data_drive))

    directory = registry_catalog._expansion_dir()

    # The next process finds it there, so it expands the catalog once.
    assert directory == windows_profile / "AppData" / "Local" / "bionodulo-biotools"
    assert directory.is_dir()
    assert registry_catalog._PRIVATE_EXPANSION_DIR is None


@pytest.mark.parametrize("local_app_data", ["", "relative/appdata", "outside"])
def test_windows_without_trusted_local_app_data_expands_privately(
    windows_profile: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, local_app_data: str
) -> None:
    data_drive = tmp_path / "data" / "cache"
    data_drive.mkdir(parents=True)
    monkeypatch.setenv("BIONODULO_CACHE_DIR", str(data_drive))
    if local_app_data == "outside":
        # An app data folder that is not there, on a drive outside the profile.
        local_app_data = str(data_drive / "missing" / "Local")
        monkeypatch.setenv("LOCALAPPDATA", local_app_data)
        monkeypatch.setattr(registry_catalog, "_inside_user_profile", lambda _directory: False)
    else:
        monkeypatch.setenv("LOCALAPPDATA", local_app_data)

    directory = registry_catalog._expansion_dir()

    assert directory == Path(registry_catalog._PRIVATE_EXPANSION_DIR.name)
    assert not directory.is_relative_to(data_drive)
    registry_catalog._PRIVATE_EXPANSION_DIR.cleanup()


@pytest.mark.parametrize("inside", ["cache", "AppData/Local/Temp"])
def test_windows_cache_directory_inside_the_profile_is_shared(
    windows_profile: Path, monkeypatch: pytest.MonkeyPatch, inside: str
) -> None:
    root = windows_profile / inside
    root.mkdir(parents=True)
    monkeypatch.setenv("BIONODULO_CACHE_DIR", str(root))

    assert registry_catalog._expansion_dir() == root / "bionodulo-biotools"
    assert registry_catalog._PRIVATE_EXPANSION_DIR is None
