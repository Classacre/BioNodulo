"""Cache keys must not change when the way they are computed changes.

The expected digests below were captured from the engine before the key
computation was reworked. Existing cache entries on users' machines (and in
restored cloud cache snapshots) stay valid only while these stay identical.

They changed once on purpose: in the fast mode a file between 2 MiB and
``WHOLE_FILE_LIMIT`` is read whole, as the reference below is. A larger file
keeps the key it had (:data:`KEYS_OF_A_LARGE_FILE`).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.execution.cache import CacheStore
from bionodulo.execution.executor import WorkflowExecutor

EXPECTED_STORE_KEYS: dict[tuple[str, str], str] = {
    ("align", "fast"): "bbc2bebb360380f740473413b8763414f17a0fb0153f1a18d9d827b3d8633e2b",
    ("nested", "fast"): "310f0ac636c564f4442aafa1f77e903309399a2e53f9e04c8d21209de032e800",
    ("mixed", "fast"): "85e486d3dc20c5b365b2eb8d49a433e5e067937d09e499ad7313576e172e48f9",
    ("align", "strong"): "8b0673840e793bcd87171874c004c1ad9bf9905e027c9568f036c957b459b26e",
    ("nested", "strong"): "a3486e512dad1da542961576f7baea66336827097c829753442a24123c7c9e70",
    ("mixed", "strong"): "5310fde6fe7dbb303de8fc0a7559a655d45355737d9266d33572aecc9cfa232e",
}

# The two "dst" keys were recorded again once: the test's own source node used to
# write its file with the line ending of the system, so they held only on Windows.
# These are the ones the unchanged engine had given on Linux all along.
EXPECTED_RUN_KEYS: dict[tuple[str, str], str] = {
    ("src", "fast"): "a1e2d0d29c440b5344c3ed588b7cfa519f359693fce9f3ca27c4e12600f422a9",
    ("dst", "fast"): "d14d6914df13a23a8e28c14f6791d5cbea37895d9779047710d8e810715fb10a",
    ("src", "strong"): "a1e2d0d29c440b5344c3ed588b7cfa519f359693fce9f3ca27c4e12600f422a9",
    ("dst", "strong"): "7f67bcaa6b07783131191e8079a0318c46767a62d4067b1b21a815409ba308c3",
}

# With the reference above the limit for whole files: the keys of all releases.
KEYS_OF_A_LARGE_FILE = {
    "align": "22dc5800bd38504f397aebeb03e7332c9db1779dcc265617bfdc515dda33aae5",
    "src": "044f36d3570a665c2f8941d30bdb1feb5dc7a595c90cf4b0b30e46e30bf27f7d",
    "dst": "319f7cb0a88a41063edc6350315d67ddb55bfc093bc391b25807b017ba10db62",
}


def _write_fixture_files(root: Path) -> dict[str, str]:
    root.mkdir(parents=True, exist_ok=True)
    reads_1 = root / "reads_1.fastq"
    reads_1.write_bytes(b"@r1\nACGTACGT\n+\nIIIIIIII\n" * 500)
    reads_2 = root / "reads_2.fastq"
    reads_2.write_bytes(b"@r2\nTTGGCCAA\n+\nHHHHHHHH\n" * 700)
    # Larger than three sample blocks so the fast mode reads first, middle and
    # last blocks from different offsets.
    reference = root / "reference.fa"
    reference.write_bytes(bytes(range(256)) * 12_301)
    config = root / "config.json"
    config.write_text(json.dumps({"min_quality": 20, "adapters": ["AGATCGGAAG"]}), encoding="utf-8")
    return {
        "reads_1": str(reads_1),
        "reads_2": str(reads_2),
        "reference": str(reference),
        "config": str(config),
    }


def _fixtures(files: dict[str, str]) -> dict[str, dict[str, Any]]:
    missing = "does-not-exist/missing.fastq"
    return {
        "align": {
            "node_type": "bwa_mem",
            "params": {
                "reads": [files["reads_1"], files["reads_2"]],
                "reference": files["reference"],
                "threads": 4,
                "_node_type": "bwa_mem",
                "_output_ports": ["bam"],
            },
            "inputs": {
                "reads": [files["reads_1"], files["reads_2"]],
                "reference": files["reference"],
            },
            "upstream_keys": {"fetch:reads->reads": "0" * 64, "ref:fasta->reference": None},
            "tool_version": "0.7.17",
        },
        "nested": {
            "node_type": "custom_tool",
            "params": {
                "config": {"path": files["config"], "mode": "strict"},
                "label": "S1",
                "_node_type": "custom_tool",
                "_output_ports": ["default"],
            },
            "inputs": {"config": {"path": files["config"], "mode": "strict"}},
            "upstream_keys": {},
            "tool_version": json.dumps(["1.0", 2], separators=(",", ":")),
        },
        "mixed": {
            "node_type": "filter",
            "params": {
                "input": files["reads_1"],
                "missing": missing,
                "min_q": 20,
                "ratio": 0.5,
                "flag": True,
                "nothing": None,
            },
            "inputs": {"input": files["reads_1"], "missing": missing},
            "upstream_keys": {"a:out->input": "f" * 64},
            "tool_version": None,
        },
    }


def _composed_key(store: CacheStore, fixture: dict[str, Any], mode: str) -> str:
    """The key built from the public pieces, the way the engine always has."""
    fingerprints = {
        **{f"in:{k}": v for k, v in store.fingerprint_inputs(fixture["inputs"], mode).items()},
        **{f"param:{k}": v for k, v in store.fingerprint_inputs(fixture["params"], mode).items()},
    }
    return store.cache_key_for_node(
        node_id="n",
        node_type=fixture["node_type"],
        params=store.normalize_paths(fixture["params"], mode),
        inputs=store.normalize_paths(fixture["inputs"], mode),
        upstream_keys=fixture["upstream_keys"],
        tool_version=fixture["tool_version"],
        input_fingerprints=fingerprints,
    )


class SourceNode:
    VERSION = "2.1.0"
    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"path": ("FILE", {})},
            "optional": {"level": ("INT", {"default": 3})},
            "hidden": {},
        }

    def run(self, context: Any, **kwargs: Any) -> dict[str, Any]:
        out = Path(context.node_dir) / "out.txt"
        # Bytes, because the content is part of the sink's key and write_text ends a line differently on Windows.
        out.write_bytes(f"level={kwargs['level']}\n".encode())
        return {"outputs": {"out": str(out)}}


class SinkNode:
    CACHE_VERSION = 4
    RETURN_NAMES = ("summary",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"data": ("FILE", {})}, "optional": {}, "hidden": {}}

    def run(self, context: Any, **kwargs: Any) -> dict[str, Any]:
        return {"outputs": {"summary": Path(kwargs["data"]).read_text(encoding="utf-8").strip()}}


class Registry:
    def get(self, node_type: str) -> Any:
        return {"source": SourceNode, "sink": SinkNode}.get(node_type)


def _settings(mode: str) -> SimpleNamespace:
    return SimpleNamespace(
        execution=SimpleNamespace(max_workers=1, env_isolation="off", content_hashing=mode),
        api_secrets={},
    )


def _workflow(reference: str) -> dict[str, Any]:
    return {
        "nodes": [
            {"id": "src", "type": "source", "params": {"path": reference}, "outputs": {"out": {}}},
            {"id": "dst", "type": "sink", "params": {}},
        ],
        "edges": [
            {"from": {"node": "src", "output": "out"}, "to": {"node": "dst", "input": "data"}},
        ],
    }


@pytest.mark.parametrize("mode", ["fast", "strong"])
@pytest.mark.parametrize("name", ["align", "nested", "mixed"])
def test_compute_key_matches_the_captured_keys(tmp_path: Path, name: str, mode: str) -> None:
    files = _write_fixture_files(tmp_path / "files")
    store = CacheStore(tmp_path / "cache")
    try:
        fixture = _fixtures(files)[name]
        key = store.compute_key(
            node_type=fixture["node_type"],
            params=fixture["params"],
            inputs=fixture["inputs"],
            upstream_keys=fixture["upstream_keys"],
            tool_version=fixture["tool_version"],
            hash_mode=mode,
        )
        assert key == EXPECTED_STORE_KEYS[(name, mode)]
        assert key == _composed_key(store, fixture, mode)
    finally:
        store.close()


@pytest.mark.asyncio
async def test_a_file_above_the_limit_keeps_its_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    files = _write_fixture_files(tmp_path / "files")
    monkeypatch.setattr("bionodulo.execution.cache.WHOLE_FILE_LIMIT", Path(files["reference"]).stat().st_size - 1)
    executor = WorkflowExecutor(
        workspace_dir=tmp_path / "ws", cache_dir=tmp_path / "cache", registry=Registry(), settings=_settings("fast"),
    )
    fixture = _fixtures(files)["align"]

    nodes = (await executor.execute("run", _workflow(files["reference"])))["metadata"]["nodes"]

    assert {name: nodes[name]["cache_key"] for name in ("src", "dst")} | {
        "align": executor.cache.compute_key(**fixture, hash_mode="fast"),
    } == KEYS_OF_A_LARGE_FILE
    executor.cache.close()


@pytest.mark.parametrize("name", ["align", "nested", "mixed"])
def test_compute_key_without_hashing_keeps_the_path_keyed_form(tmp_path: Path, name: str) -> None:
    files = _write_fixture_files(tmp_path / "files")
    store = CacheStore(tmp_path / "cache")
    try:
        fixture = _fixtures(files)[name]
        key = store.compute_key(
            node_type=fixture["node_type"],
            params=fixture["params"],
            inputs=fixture["inputs"],
            upstream_keys=fixture["upstream_keys"],
            tool_version=fixture["tool_version"],
            hash_mode="off",
        )
        assert key == _composed_key(store, fixture, "off")
    finally:
        store.close()


@pytest.mark.parametrize("mode", ["fast", "strong"])
def test_compute_key_reads_each_input_file_once(
    tmp_path: Path, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import bionodulo.execution.cache as cache_module

    files = _write_fixture_files(tmp_path / "files")
    store = CacheStore(tmp_path / "cache")
    opened: list[str] = []
    real_open = open

    def counting_open(path: Any, *args: Any, **kwargs: Any) -> Any:
        opened.append(str(path))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(cache_module, "open", counting_open, raising=False)
    try:
        fixture = _fixtures(files)["align"]
        store.compute_key(
            node_type=fixture["node_type"],
            params=fixture["params"],
            inputs=fixture["inputs"],
            upstream_keys=fixture["upstream_keys"],
            tool_version=fixture["tool_version"],
            hash_mode=mode,
        )
    finally:
        store.close()

    # Every file appears in both the inputs and the params; each is read once.
    assert sorted(opened) == sorted([files["reads_1"], files["reads_2"], files["reference"]])


def test_is_changed_value_is_folded_into_the_key(tmp_path: Path) -> None:
    files = _write_fixture_files(tmp_path / "files")
    store = CacheStore(tmp_path / "cache")
    try:
        fixture = _fixtures(files)["align"]
        arguments = {
            "node_type": fixture["node_type"],
            "params": fixture["params"],
            "inputs": fixture["inputs"],
            "upstream_keys": fixture["upstream_keys"],
            "tool_version": fixture["tool_version"],
            "hash_mode": "fast",
        }
        plain = store.compute_key(**arguments)
        first = store.compute_key(**arguments, is_changed="a")
        second = store.compute_key(**arguments, is_changed="b")
        assert plain == EXPECTED_STORE_KEYS[("align", "fast")]
        assert len({plain, first, second}) == 3
        assert store.compute_key(**arguments, is_changed="a") == first
    finally:
        store.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["fast", "strong"])
async def test_executor_cache_keys_match_the_captured_keys(tmp_path: Path, mode: str) -> None:
    files = _write_fixture_files(tmp_path / "files")
    executor = WorkflowExecutor(
        workspace_dir=tmp_path / "ws",
        cache_dir=tmp_path / "cache",
        registry=Registry(),
        settings=_settings(mode),
    )
    workflow = _workflow(files["reference"])

    first = await executor.execute("first", workflow)
    assert first["status"] == "completed"
    for node_id in ("src", "dst"):
        assert first["metadata"]["nodes"][node_id]["cache_key"] == EXPECTED_RUN_KEYS[(node_id, mode)]

    second = await executor.execute("second", workflow)
    assert {node_id: result["status"] for node_id, result in second["node_results"].items()} == {
        "src": "cached",
        "dst": "cached",
    }

    plan = await executor.dry_run("plan", workflow)
    plan_keys = {entry["node_id"]: entry["cache"] for entry in plan["nodes"]}
    assert plan_keys["src"]["key"] == EXPECTED_RUN_KEYS[("src", mode)]
    assert plan_keys["src"]["hit"] is True
