"""Tests for the lazy node index + prebuilt metadata (§44).

These guard the two things that must not drift:
  1. node_index.json (node_id → module) matches a live walk of builtin nodes.
  2. node_metadata.json matches a live object_info() build.
Plus the runtime behaviours: lazy get() imports only the needed module, and
object_info() serves from the manifest without importing node classes.
"""

from __future__ import annotations

import importlib
import json
import sys
import textwrap
from collections import defaultdict
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from bionodulo.nodes.node_info import to_frontend_input_spec  # noqa: E402
from bionodulo.nodes.registry import NodeRegistry  # noqa: E402

sys.path.insert(0, str(_REPO_ROOT / "scripts"))
import gen_node_index  # noqa: E402

NODE_INDEX_PATH = _REPO_ROOT / "bionodulo/nodes/node_index.json"
NODE_METADATA_PATH = _REPO_ROOT / "bionodulo/nodes/node_metadata.json"
NODE_ID_BASELINE_PATH = _REPO_ROOT / "tests/fixtures/node_id_baseline.json"
EXPECTED_NODE_COUNT = len(json.loads(NODE_INDEX_PATH.read_text(encoding="utf-8")))
EXPECTED_BASELINE_ID_COUNT = 943
EXPECTED_HISTORICAL_ALIAS_COUNT = 22
BUILTIN_MODULE_PREFIX = "bionodulo.nodes.builtin."


@pytest.fixture(scope="module")
def live_owners() -> tuple[gen_node_index.NodeOwner, ...]:
    return gen_node_index.discover_node_owners()


def test_catalog_identity_and_generated_manifests_are_consistent(live_owners):
    """Pin node ownership and both generated manifests."""
    owners_by_id: dict[str, list[gen_node_index.NodeOwner]] = defaultdict(list)
    for owner in live_owners:
        owners_by_id[owner.node_id].append(owner)

    duplicate_owners = {
        node_id: [owner.qualified_class for owner in owners]
        for node_id, owners in owners_by_id.items()
        if len(owners) != 1
    }
    assert len(live_owners) == EXPECTED_NODE_COUNT
    assert len(owners_by_id) == EXPECTED_NODE_COUNT
    assert duplicate_owners == {}

    live_index = gen_node_index.build_index(live_owners)
    committed_index = json.loads(NODE_INDEX_PATH.read_text())
    assert committed_index == live_index, "node_index.json is stale — run `python scripts/gen_node_index.py`"

    committed_metadata = json.loads(NODE_METADATA_PATH.read_text())
    assert set(committed_metadata) == set(owners_by_id)


def baseline_violations(baseline_path: Path, index_path: Path) -> tuple[list[str], list[list[str]], list[str]]:
    """Return (shipped ids missing from the index, aliases that no longer resolve, ids not recorded yet).

    Saved workflows and templates name nodes by id, so an id that ever shipped
    must stay loadable, and both sides of a historical alias must keep existing.
    """
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    live_ids = set(json.loads(index_path.read_text(encoding="utf-8")))
    shipped_ids = set(baseline["ids"]) | set(baseline["later_ids"])
    vanished = sorted(shipped_ids - live_ids)
    broken = [pair for pair in baseline["aliases"] if not set(pair) <= live_ids]
    unrecorded = sorted(live_ids - shipped_ids)
    return vanished, broken, unrecorded


def test_no_historical_node_id_vanishes():
    """Every node id that ever shipped still resolves in the live catalog.

    tests/fixtures/node_id_baseline.json holds, under "ids" and "aliases", the
    943 node ids and 22 historical alias pairs of the sealed migration ledger.
    They were extracted once with::

        ledger = json.loads(Path("bionodulo/nodes/generated/baseline-ledger.json").read_text(encoding="utf-8"))
        entries = ledger["entries"]
        fixture = {
            "ids": sorted(entry["node_id"] for entry in entries),
            "aliases": sorted(
                [entry["node_id"], entry["alias_of"]] for entry in entries if entry.get("alias_of") is not None
            ),
        }

    "later_ids" lists, sorted, every id shipped since the ledger was sealed. A
    new node adds its id there; no id is ever taken out of either list.
    """
    baseline = json.loads(NODE_ID_BASELINE_PATH.read_text(encoding="utf-8"))
    assert len(baseline["ids"]) == len(set(baseline["ids"])) == EXPECTED_BASELINE_ID_COUNT
    assert len(baseline["aliases"]) == EXPECTED_HISTORICAL_ALIAS_COUNT
    assert all(len(pair) == 2 for pair in baseline["aliases"])
    assert baseline["later_ids"] == sorted(set(baseline["later_ids"]))
    assert not set(baseline["later_ids"]) & set(baseline["ids"])

    vanished, broken, unrecorded = baseline_violations(NODE_ID_BASELINE_PATH, NODE_INDEX_PATH)
    assert vanished == [], f"shipped node ids disappeared from the live catalog: {vanished}"
    assert broken == [], f"historical aliases no longer resolve: {broken}"
    assert unrecorded == [], f"add these new node ids to later_ids in {NODE_ID_BASELINE_PATH.name}: {unrecorded}"


def test_baseline_guard_reports_a_removed_node(tmp_path):
    """The guard above names a removed ledger id, a removed later id and an alias target that left."""
    baseline = json.loads(NODE_ID_BASELINE_PATH.read_text(encoding="utf-8"))
    index = json.loads(NODE_INDEX_PATH.read_text(encoding="utf-8"))
    old_id, alias_target = baseline["aliases"][0]
    removed_id = next(node_id for node_id in baseline["ids"] if node_id not in {old_id, alias_target})
    removed_later_id = "starsolo_count"
    assert removed_later_id in baseline["later_ids"]
    for node_id in (removed_id, alias_target, removed_later_id):
        del index[node_id]
    index["renamed_probe_node"] = BUILTIN_MODULE_PREFIX + "renamed_probe_node"
    index_copy = tmp_path / "node_index.json"
    index_copy.write_text(json.dumps(index), encoding="utf-8")

    vanished, broken, unrecorded = baseline_violations(NODE_ID_BASELINE_PATH, index_copy)

    assert vanished == sorted({removed_id, alias_target, removed_later_id})
    assert [old_id, alias_target] in broken
    assert unrecorded == ["renamed_probe_node"]


def test_index_and_metadata_name_the_same_importable_class():
    """Every indexed id resolves to the class its metadata names, with that NODE_ID."""
    index = json.loads(NODE_INDEX_PATH.read_text(encoding="utf-8"))
    metadata = json.loads(NODE_METADATA_PATH.read_text(encoding="utf-8"))
    assert set(index) == set(metadata)

    factories: set[str] = set()
    for node_id, module_name in index.items():
        assert metadata[node_id]["name"] == node_id
        class_module, _, symbol = metadata[node_id]["python_class"].rpartition(".")
        assert class_module == module_name, node_id
        node_class = getattr(importlib.import_module(module_name), symbol, None)
        assert node_class is not None, f"{module_name} does not define {symbol}"
        assert node_class.NODE_ID == node_id
        factories.add(f"{module_name}:{symbol}")
    assert len(factories) == len(index)


def test_build_index_rejects_duplicate_ids_within_one_module():
    owners = (
        gen_node_index.NodeOwner("duplicate", "example.nodes", "FirstNode"),
        gen_node_index.NodeOwner("duplicate", "example.nodes", "SecondNode"),
    )
    with pytest.raises(SystemExit, match="example.nodes.FirstNode.*SecondNode"):
        gen_node_index.build_index(owners)


def test_discovery_reports_two_modules_claiming_one_node_id(monkeypatch, tmp_path):
    """The registry keeps one class per id, so discovery must read the modules themselves."""
    import bionodulo.nodes.builtin as builtin_pkg

    package_root = tmp_path / "builtin"
    package_root.mkdir()
    (package_root / "__init__.py").write_text("", encoding="utf-8")
    module_names = ("nb_duplicate_first", "nb_duplicate_second")
    for module_name in module_names:
        (package_root / f"{module_name}.py").write_text(
            textwrap.dedent(
                """
                from bionodulo.nodes.base import BaseNode


                class DuplicateNode(BaseNode):
                    NODE_ID = "nb_duplicate_node"
                    DISPLAY_NAME = "Duplicate"
                    CATEGORY = "utility"

                    async def run(self, **kwargs):
                        return {}
                """
            ),
            encoding="utf-8",
        )
    monkeypatch.setattr(builtin_pkg, "__file__", str(package_root / "__init__.py"))
    monkeypatch.setattr(builtin_pkg, "__path__", [str(package_root)], raising=False)
    gen_node_index._builtin_registry.cache_clear()
    try:
        owners = gen_node_index.discover_node_owners()
        with pytest.raises(SystemExit, match="nb_duplicate_first.DuplicateNode vs .*nb_duplicate_second"):
            gen_node_index.build_index(owners)
    finally:
        gen_node_index._builtin_registry.cache_clear()
        for module_name in module_names:
            sys.modules.pop(f"bionodulo.nodes.builtin.{module_name}", None)
    assert [owner.module for owner in owners] == [f"bionodulo.nodes.builtin.{name}" for name in module_names]


def owner_module_root(module: str) -> str:
    """Return the first package component below ``builtin``."""
    return module.removeprefix(BUILTIN_MODULE_PREFIX).split(".", 1)[0]


def test_final_one_node_per_file_family_layout(live_owners):
    """Enforce the final one-owner-per-file semantic family layout."""
    owners_by_module: dict[str, list[str]] = defaultdict(list)
    for owner in live_owners:
        owners_by_module[owner.module].append(owner.node_id)

    multi_owner_modules = {
        module: sorted(node_ids) for module, node_ids in owners_by_module.items() if len(node_ids) != 1
    }
    direct_builtin = {
        owner.node_id: owner.module
        for owner in live_owners
        if "." not in owner.module.removeprefix(BUILTIN_MODULE_PREFIX)
    }
    wrapped_modules = {
        module: len(node_ids)
        for module, node_ids in owners_by_module.items()
        if owner_module_root(module).startswith("wrapped_")
    }

    assert multi_owner_modules == {}, json.dumps(multi_owner_modules, sort_keys=True)
    assert direct_builtin == {}, json.dumps(direct_builtin, sort_keys=True)
    assert wrapped_modules == {}, json.dumps(wrapped_modules, sort_keys=True)
    assert len(owners_by_module) == EXPECTED_NODE_COUNT


def test_no_node_bakes_a_build_host_path_into_its_metadata():
    """Generated metadata must be machine-independent.

    A widget default computed from ``__file__`` is correct in-process but is
    frozen into node_metadata.json at generation time, shipping the build
    host's directory layout to every client and cloud worker — where the path
    does not exist. Defaults must be blank and resolved at runtime instead.
    """
    metadata = json.loads((_REPO_ROOT / "bionodulo/nodes/node_metadata.json").read_text())
    offenders: dict[str, str] = {}

    def scan(value: object, trail: str, node_id: str) -> None:
        if isinstance(value, str):
            if value.startswith("/") and ("/home/" in value or "/Users/" in value):
                offenders[f"{node_id}{trail}"] = value
        elif isinstance(value, dict):
            for key, child in value.items():
                scan(child, f"{trail}.{key}", node_id)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                scan(child, f"{trail}[{index}]", node_id)

    for node_id, node_meta in metadata.items():
        scan(node_meta, "", node_id)

    assert not offenders, (
        "Absolute build-host paths baked into node metadata — resolve these at "
        "runtime and leave the widget default blank:\n  "
        + "\n  ".join(f"{where} = {what}" for where, what in sorted(offenders.items()))
    )


def test_node_metadata_is_fresh():
    """The committed node_metadata.json matches a live build, key order included.

    The app serves these entries as they are, and the editor lays out a node's
    widgets and ports in the order of its inputs, so an entry whose keys are in
    another order than the node declares is as stale as one with other values.
    Both sides are compared as JSON text: a live build holds tuples (input
    specs) where the file holds lists.
    """
    live = json.loads(gen_node_index.render_metadata(gen_node_index.build_metadata()))
    committed = json.loads((_REPO_ROOT / "bionodulo/nodes/node_metadata.json").read_text())
    assert list(committed) == list(live), "node_metadata.json is stale — run `python scripts/gen_node_index.py`"
    stale = [node_id for node_id in live if json.dumps(committed[node_id]) != json.dumps(live[node_id])]
    assert stale == [], "node_metadata.json is stale — run `python scripts/gen_node_index.py`"


def test_deferred_imports_map_is_fresh():
    """The committed node_deferred_imports.json matches the builtin source."""
    committed = (_REPO_ROOT / "bionodulo/nodes/node_deferred_imports.json").read_text(encoding="utf-8")
    live = gen_node_index.render_deferred_imports(gen_node_index.build_deferred_imports())
    assert committed == live, "node_deferred_imports.json is stale — run `python scripts/gen_node_index.py`"
    # The case that made the map necessary: input nodes fetch NCBI accessions.
    assert "bionodulo.nodes.builtin.ncbi_family.adapter" in json.loads(committed)["bionodulo.nodes.builtin.input_family"]


def test_deferred_imports_are_read_from_function_bodies_only(tmp_path):
    builtin = tmp_path / "builtin"
    files = {
        "__init__.py": "",
        "alpha_family/__init__.py": "from . import node\n",
        "alpha_family/node.py": textwrap.dedent(
            """
            from typing import TYPE_CHECKING
            from bionodulo.nodes.builtin.beta_family import helpers   # top level: imported with the family
            if TYPE_CHECKING:
                from bionodulo.nodes.builtin.gamma_family import typing_only

            def run():
                from bionodulo.nodes.builtin.beta_family.helpers import fetch
                from ..gamma_family import tools
                from . import lazy_sibling
                import bionodulo.nodes.builtin.delta_family.deep.module
                import json

            class Node:
                def body(self):
                    def inner():
                        from bionodulo.nodes.builtin import _shared
                    return lambda: None
            """
        ),
        "alpha_family/lazy_sibling.py": "",
        "beta_family/__init__.py": "",
        "beta_family/helpers.py": "def fetch():\n    from .. import alpha_family\n",
        "gamma_family/__init__.py": "",
        "gamma_family/tools.py": "",
        "gamma_family/typing_only.py": "",
        "delta_family/__init__.py": "",
        "delta_family/deep/__init__.py": "",
        "delta_family/deep/module.py": "",
        "_shared.py": "",
        "assets/not_a_module.py": "def f():\n    from bionodulo.nodes.builtin import gamma_family\n",
    }
    for name, text in files.items():
        path = builtin / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    assert gen_node_index.build_deferred_imports(builtin) == {
        "bionodulo.nodes.builtin.alpha_family": [
            "bionodulo.nodes.builtin._shared",
            "bionodulo.nodes.builtin.alpha_family.lazy_sibling",
            "bionodulo.nodes.builtin.beta_family.helpers",
            "bionodulo.nodes.builtin.delta_family.deep.module",
            "bionodulo.nodes.builtin.gamma_family.tools",
        ],
        "bionodulo.nodes.builtin.beta_family": ["bionodulo.nodes.builtin.alpha_family"],
    }


def test_frontend_metadata_distinguishes_socket_unions_from_enum_options():
    socket_type, socket_config = to_frontend_input_spec(
        (("SAM", "BAM"), {"description": "Alignment input"})
    )
    enum_type, enum_config = to_frontend_input_spec(
        (["fastq", "fasta"], {"default": "fastq"})
    )

    assert socket_type == "SAM|BAM"
    assert socket_config == {"description": "Alignment input"}
    assert enum_type == "STRING"
    assert enum_config == {"default": "fastq", "options": ["fastq", "fasta"]}
    assert to_frontend_input_spec(("QC_REPORT_DIR", {}))[0] == "QC_REPORT_DIR"


def _subgraph_port_metadata(node: dict) -> dict:
    """Synthesized registry-style metadata for a ``subgraph`` node's declared ports.

    Mirrors web/src/utils/subgraph.ts: a subgraph's visible ports are exactly its
    ``params.input_ports``/``output_ports`` plus the executor-provided
    ``subgraph_dir`` output.
    """
    params = node.get("params", {})
    input_ports = {
        str(port.get("name")): [
            str(port.get("type", "ANY")),
            {"description": "subgraph port", "forceInput": True},
        ]
        for port in params.get("input_ports", [])
        if isinstance(port, dict) and port.get("name")
    }
    output_names = [
        str(port.get("name"))
        for port in params.get("output_ports", [])
        if isinstance(port, dict) and port.get("name")
    ]
    return {
        "output_name": [*output_names, "subgraph_dir"],
        "input": {"required": input_ports, "optional": {}},
    }


def test_official_template_edges_have_renderable_editor_handles():
    """Every bundled edge must attach to a port the editor actually renders."""
    metadata = json.loads((_REPO_ROOT / "bionodulo/nodes/node_metadata.json").read_text())
    widget_types = {"STRING", "INT", "FLOAT", "BOOLEAN", "COMBO"}
    failures: list[str] = []

    for template_path in sorted((_REPO_ROOT / "templates").glob("*.json")):
        workflow = json.loads(template_path.read_text(encoding="utf-8"))
        nodes = {str(node["id"]): node for node in workflow.get("nodes", [])}
        for edge in workflow.get("edges", []):
            edge_id = str(edge.get("id", "<unnamed>"))
            source = edge.get("from", {})
            target = edge.get("to", {})
            source_node = nodes.get(str(source.get("node")))
            target_node = nodes.get(str(target.get("node")))
            if source_node is None or target_node is None:
                failures.append(f"{template_path.name}:{edge_id}: missing endpoint node")
                continue

            source_meta = (
                _subgraph_port_metadata(source_node)
                if str(source_node.get("type")) == "subgraph"
                else metadata.get(str(source_node.get("type")))
            )
            target_meta = (
                _subgraph_port_metadata(target_node)
                if str(target_node.get("type")) == "subgraph"
                else metadata.get(str(target_node.get("type")))
            )
            if source_meta is None or target_meta is None:
                failures.append(f"{template_path.name}:{edge_id}: missing node metadata")
                continue

            source_handle = str(source.get("output"))
            if source_handle not in source_meta.get("output_name", []):
                failures.append(
                    f"{template_path.name}:{edge_id}: missing source handle {source_handle!r}"
                )

            visible_inputs = {
                **target_meta.get("input", {}).get("required", {}),
                **target_meta.get("input", {}).get("optional", {}),
            }
            target_handle = str(target.get("input"))
            spec = visible_inputs.get(target_handle)
            if not isinstance(spec, list) or len(spec) < 2:
                failures.append(
                    f"{template_path.name}:{edge_id}: missing target handle {target_handle!r}"
                )
                continue

            input_type, config = str(spec[0]), spec[1]
            config = config if isinstance(config, dict) else {}
            is_widget = (
                input_type in widget_types or bool(config.get("options"))
            ) and not config.get("forceInput") and not config.get("link")
            promoted = target_handle in target_node.get("ui", {}).get("promotedInputs", [])
            if is_widget and not promoted:
                failures.append(
                    f"{template_path.name}:{edge_id}: target {target_handle!r} renders as a widget"
                )

    assert failures == [], "\n".join(failures)


def test_every_indexed_node_is_lazily_resolvable():
    """Each node in the index resolves via get() (a random-ish sample for speed)."""
    reg = NodeRegistry.create_isolated()
    index = json.loads((_REPO_ROOT / "bionodulo/nodes/node_index.json").read_text())
    # Sample across modules: first node of each distinct module.
    seen_modules: set[str] = set()
    sample: list[str] = []
    for nid, mod in index.items():
        if mod not in seen_modules:
            seen_modules.add(mod)
            sample.append(nid)
    for nid in sample:
        assert reg.get(nid) is not None, f"lazy get() failed for {nid}"


def test_lazy_get_does_not_load_everything():
    """Resolving one node imports only its module's nodes, not the whole catalog."""
    reg = NodeRegistry.create_isolated()
    assert len(reg.all()) == 0
    assert reg.get("bwa_index") is not None
    # Only alignment.py's handful of nodes loaded — nowhere near the full set.
    assert 1 <= len(reg.all()) < 100


def test_unknown_node_returns_none():
    reg = NodeRegistry.create_isolated()
    assert reg.get("definitely_not_a_real_node_xyz") is None


def test_object_info_served_without_importing_classes():
    """object_info() returns full metadata from the manifest, importing nothing."""
    reg = NodeRegistry.create_isolated()
    info = reg.object_info()
    assert len(info) > 900
    # The manifest path must not have imported node classes.
    assert len(reg.all()) == 0
    assert "bwa_index" in info
    assert info["bwa_index"]["display_name"]


def test_live_node_overlays_manifest():
    """A lazily-loaded/custom node's live metadata wins over the static snapshot."""
    reg = NodeRegistry.create_isolated()
    reg.get("bwa_index")  # force it live
    reg._object_info_cache = None  # rebuild
    info = reg.object_info()
    assert "bwa_index" in info  # still present, now from the live class
