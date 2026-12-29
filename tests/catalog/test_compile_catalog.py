from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

import scripts.compile_catalog as compile_catalog
from bionodulo.nodes.catalog_digest import compute_catalog_digest

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_committed_lock_is_fresh() -> None:
    assert compile_catalog.main(["--check"]) == 0
    committed = json.loads(compile_catalog.LOCK_PATH.read_text(encoding="utf-8"))
    assert committed == compute_catalog_digest(REPO_ROOT)


def test_release_tooling_reads_the_digest_from_the_lock() -> None:
    # The release workflow, the backend deploy script and the worker image all
    # read the digest with this expression and require this format.
    with open(compile_catalog.LOCK_PATH, encoding="utf-8") as handle:
        digest = json.load(handle)["catalog_digest"]
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", digest)


def test_expected_node_count_is_the_live_index_size() -> None:
    node_index = json.loads(compile_catalog.NODE_INDEX.read_text(encoding="utf-8"))
    lock = json.loads(compile_catalog.LOCK_PATH.read_text(encoding="utf-8"))
    assert compile_catalog.EXPECTED_NODE_COUNT == len(node_index) == lock["node_count"]


@pytest.fixture
def lock_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "catalog.lock.json"
    shutil.copyfile(compile_catalog.LOCK_PATH, path)
    monkeypatch.setattr(compile_catalog, "LOCK_PATH", path)
    return path


def test_check_fails_on_a_stale_lock(lock_copy: Path) -> None:
    lock = json.loads(lock_copy.read_text(encoding="utf-8"))
    lock["catalog_digest"] = "sha256:" + "0" * 64
    lock_copy.write_text(json.dumps(lock), encoding="utf-8")

    assert compile_catalog.main(["--check"]) == 1


def test_check_fails_on_a_missing_or_unreadable_lock(lock_copy: Path) -> None:
    lock_copy.write_text("not json", encoding="utf-8")
    assert compile_catalog.main(["--check"]) == 1
    lock_copy.unlink()
    assert compile_catalog.main(["--check"]) == 1


def test_write_is_the_default_and_produces_a_fresh_lf_lock(lock_copy: Path) -> None:
    lock_copy.unlink()

    assert compile_catalog.main([]) == 0
    assert b"\r\n" not in lock_copy.read_bytes()
    assert lock_copy.read_text(encoding="utf-8") == compile_catalog.render_lock()
    assert compile_catalog.main(["--check"]) == 0


def test_crlf_checkout_of_a_fresh_lock_is_not_stale(lock_copy: Path) -> None:
    lock_copy.write_bytes(lock_copy.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))

    assert compile_catalog.main(["--check"]) == 0
