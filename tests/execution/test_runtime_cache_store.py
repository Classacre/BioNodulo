"""The marker files of the result cache."""

from __future__ import annotations

import json
from pathlib import Path

from bionodulo.execution.cache import CacheStore


def test_cache_store_tracks_and_replaces_markers_atomically(tmp_path: Path) -> None:
    store = CacheStore(tmp_path)

    store.write_marker("abc", outputs={"out": "one"})
    assert store.is_hit("abc")
    assert store.read_marker("abc")["outputs"] == {"out": "one"}

    store.write_marker("abc", outputs={"out": "two"})
    assert store.is_hit("abc")
    assert store.read_marker("abc")["outputs"] == {"out": "two"}


def test_cache_store_redacts_secret_like_marker_inputs_and_params(tmp_path: Path) -> None:
    store = CacheStore(tmp_path)

    store.write_marker(
        "secret-cache",
        outputs={"out": "result"},
        params={"api_key": "secret-key", "sample": "S1"},
        inputs={"headers": {"Authorization": "Bearer secret-token"}},
    )

    marker = store.read_marker("secret-cache")
    assert marker["params"]["api_key"] == "***"
    assert marker["params"]["sample"] == "S1"
    assert marker["inputs"]["headers"]["Authorization"] == "***"
    assert "secret-key" not in json.dumps(marker)
    assert "secret-token" not in json.dumps(marker)


def test_cache_clear_preserves_unrelated_files(tmp_path: Path) -> None:
    store = CacheStore(tmp_path)
    store.write_marker("abc", outputs={"out": "cached"})
    unrelated = tmp_path / "do-not-delete.txt"
    unrelated.write_text("keep me", encoding="utf-8")

    count = store.clear()

    assert count == 1
    assert unrelated.read_text(encoding="utf-8") == "keep me"
    assert not store.is_hit("abc")


def test_cache_store_misses_when_marker_outputs_vanish(tmp_path: Path) -> None:
    """A cross-run hit whose recorded output files were deleted must be a miss,
    not a replay of dangling paths (content-addressed keys outlive run dirs)."""
    store = CacheStore(tmp_path)
    artifact = tmp_path / "artifact.tsv"
    artifact.write_text("data", encoding="utf-8")

    store.write_marker("stale-key", outputs={"out": str(artifact)})
    assert store.is_hit("stale-key")

    artifact.unlink()
    assert not store.is_hit("stale-key")
    assert store.read_marker("stale-key") is None


def test_cache_store_keeps_markers_with_relative_outputs(tmp_path: Path) -> None:
    """Inline values and relative names are not existence-checked."""
    store = CacheStore(tmp_path)
    store.write_marker("inline-key", outputs={"out": 42, "name": "relative.tsv"})
    assert store.is_hit("inline-key")
