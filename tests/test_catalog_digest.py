from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from bionodulo.nodes.catalog_digest import INPUTS, SCHEMA, compute_catalog_digest, main

REPO_ROOT = Path(__file__).resolve().parents[1]
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")


@pytest.fixture
def app_copy(tmp_path: Path) -> Path:
    """A minimal app root holding copies of the three catalog manifests."""
    for relative in INPUTS.values():
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / relative, target)
    return tmp_path


def _rewrite_json(path: Path, update) -> None:
    document = json.loads(path.read_text(encoding="utf-8"))
    update(document)
    path.write_text(json.dumps(document), encoding="utf-8")


def test_lock_document_shape() -> None:
    lock = compute_catalog_digest(REPO_ROOT)
    node_index = json.loads((REPO_ROOT / INPUTS["node_index"]).read_text(encoding="utf-8"))

    assert lock["schema"] == SCHEMA
    assert DIGEST.fullmatch(lock["catalog_digest"])
    assert lock["node_count"] == len(node_index)
    assert set(lock["inputs"]) == {"node_index", "node_metadata", "semantic_contracts"}
    assert all(DIGEST.fullmatch(value) for value in lock["inputs"].values())


def test_digest_depends_only_on_the_three_manifests(app_copy: Path) -> None:
    assert compute_catalog_digest(app_copy) == compute_catalog_digest(REPO_ROOT)


def test_changing_one_metadata_entry_changes_the_digest(app_copy: Path) -> None:
    before = compute_catalog_digest(app_copy)

    def edit(metadata: dict) -> None:
        metadata["bwa_index"]["description"] += " (edited)"

    _rewrite_json(app_copy / INPUTS["node_metadata"], edit)
    after = compute_catalog_digest(app_copy)

    assert after["catalog_digest"] != before["catalog_digest"]
    assert after["inputs"]["node_metadata"] != before["inputs"]["node_metadata"]
    assert after["inputs"]["node_index"] == before["inputs"]["node_index"]


def test_changing_the_semantic_contracts_changes_the_digest(app_copy: Path) -> None:
    before = compute_catalog_digest(app_copy)
    _rewrite_json(app_copy / INPUTS["semantic_contracts"], lambda document: document.update({"extra": True}))

    assert compute_catalog_digest(app_copy)["catalog_digest"] != before["catalog_digest"]


def test_removing_a_node_changes_the_digest_and_count(app_copy: Path) -> None:
    before = compute_catalog_digest(app_copy)
    _rewrite_json(app_copy / INPUTS["node_index"], lambda index: index.pop("bwa_index"))
    after = compute_catalog_digest(app_copy)

    assert after["catalog_digest"] != before["catalog_digest"]
    assert after["node_count"] == before["node_count"] - 1


def test_line_endings_and_formatting_do_not_change_the_digest(app_copy: Path) -> None:
    before = compute_catalog_digest(app_copy)
    for relative in INPUTS.values():
        path = app_copy / relative
        document = json.loads(path.read_text(encoding="utf-8"))
        # Re-indented, key order reversed, written with CRLF line endings.
        reordered = dict(reversed(list(document.items())))
        path.write_bytes(json.dumps(reordered, indent=4).replace("\n", "\r\n").encode("utf-8"))

    assert compute_catalog_digest(app_copy) == before


def test_node_index_must_be_an_object(app_copy: Path) -> None:
    (app_copy / INPUTS["node_index"]).write_text("[]", encoding="utf-8")

    with pytest.raises(ValueError, match="node_index.json"):
        compute_catalog_digest(app_copy)


def test_cli_prints_the_digest(app_copy: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(app_copy)]) == 0
    assert capsys.readouterr().out.strip() == compute_catalog_digest(app_copy)["catalog_digest"]


def test_cli_reports_a_missing_manifest(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(tmp_path)]) == 1
    assert "ERROR" in capsys.readouterr().err


def test_module_entry_point_defaults_to_its_own_app_root() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "bionodulo.nodes.catalog_digest"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == compute_catalog_digest(REPO_ROOT)["catalog_digest"]
