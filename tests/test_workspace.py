from __future__ import annotations

import contextlib
import os
import tarfile
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

from bionodulo.api.services.cloud_transfer import scan_cloud_directory, write_cloud_directory_archive
from bionodulo.core.workspace import ensure_examples_link


def test_ensure_examples_link_replaces_stale_examples_symlink(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    examples_dir = project_dir / "examples"
    examples_dir.mkdir(parents=True)
    (examples_dir / "example.txt").write_text("current examples\n", encoding="utf-8")

    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    stale_target = tmp_path / "removed-checkout" / "examples"
    stale_link = workspace_root / "examples"
    stale_link.symlink_to(stale_target)

    ensure_examples_link(workspace_root, project_dir)

    assert stale_link.exists()
    assert stale_link.resolve() == examples_dir.resolve()


def _workspace_settings(root: Path) -> SimpleNamespace:
    return SimpleNamespace(project_root=root, settings_file=root / "bionodulo.settings.json")


def _input_directory(root: Path) -> Path:
    source = root / "inputs"
    (source / "nested").mkdir(parents=True)
    (source / "nested" / "reference.fa").write_text(">r\nACGT\n", encoding="utf-8")
    (source / "reads.fastq").write_text("@r\nACGT\n+\n!!!!\n", encoding="utf-8")
    return source


def test_cloud_directory_snapshot_and_archive_are_bounded_and_deterministic(
    tmp_path: Path,
) -> None:
    source = _input_directory(tmp_path)

    snapshot = scan_cloud_directory(source, _workspace_settings(tmp_path))
    assert snapshot["entries"] == 3
    first = tmp_path / "one.tar"
    second = tmp_path / "two.tar"
    assert write_cloud_directory_archive(snapshot, first) == first.stat().st_size
    assert write_cloud_directory_archive(snapshot, second) == second.stat().st_size
    assert first.read_bytes() == second.read_bytes()
    with tarfile.open(first, "r:") as archive:
        assert [member.name for member in archive] == [
            "nested",
            "nested/reference.fa",
            "reads.fastq",
        ]


def test_cloud_directory_snapshot_rejects_symbolic_links(tmp_path: Path) -> None:
    source = tmp_path / "inputs"
    source.mkdir()
    outside = tmp_path / "outside"
    outside.write_text("secret", encoding="utf-8")
    (source / "link").symlink_to(outside)

    with pytest.raises(HTTPException, match="symbolic links"):
        scan_cloud_directory(source, _workspace_settings(tmp_path))


@pytest.mark.skipif(os.name != "nt", reason="directory junctions exist only on Windows")
def test_cloud_directory_snapshot_rejects_directory_junctions(tmp_path: Path) -> None:
    import _winapi

    source = tmp_path / "inputs"
    source.mkdir()
    (source / "a.txt").write_text("inside", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "notes.txt").write_text("outside the input", encoding="utf-8")
    # A junction needs no privilege, and os.lstat reports it as a directory.
    _winapi.CreateJunction(str(outside), str(source / "j"))

    with pytest.raises(HTTPException, match="symbolic links: j") as raised:
        scan_cloud_directory(source, _workspace_settings(tmp_path))
    assert raised.value.status_code == 400

    # A hidden junction is refused too, not quietly left out.
    (source / "j").rmdir()
    _winapi.CreateJunction(str(outside), str(source / ".j"))
    with pytest.raises(HTTPException, match="symbolic links: .j") as raised:
        scan_cloud_directory(source, _workspace_settings(tmp_path))
    assert raised.value.status_code == 400


class _ZeroIdentityEntry:
    """A directory entry whose stat() reports st_ino = st_dev = 0, as on Windows."""

    def __init__(self, entry: os.DirEntry[str]) -> None:
        self._entry = entry

    def __getattr__(self, name: str) -> Any:
        return getattr(self._entry, name)

    def stat(self, *, follow_symlinks: bool = True) -> SimpleNamespace:
        real = self._entry.stat(follow_symlinks=follow_symlinks)
        fields = {name: getattr(real, name) for name in dir(real) if name.startswith("st_")}
        return SimpleNamespace(**{**fields, "st_ino": 0, "st_dev": 0})


def test_cloud_directory_archive_does_not_trust_directory_entry_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _input_directory(tmp_path)
    real_scandir = os.scandir

    @contextlib.contextmanager
    def zero_identity_scandir(path: Any) -> Iterator[list[_ZeroIdentityEntry]]:
        with real_scandir(path) as iterator:
            yield [_ZeroIdentityEntry(entry) for entry in iterator]

    monkeypatch.setattr(os, "scandir", zero_identity_scandir)

    snapshot = scan_cloud_directory(source, _workspace_settings(tmp_path))
    archive = tmp_path / "inputs.tar"

    assert write_cloud_directory_archive(snapshot, archive) == archive.stat().st_size
    recorded = {relative: info for relative, _path, info in snapshot["directories"] + snapshot["files"]}
    for relative in ("nested", "reads.fastq"):
        actual = os.lstat(source / relative)
        assert (recorded[relative].st_dev, recorded[relative].st_ino) == (actual.st_dev, actual.st_ino)


def test_cloud_directory_archive_refuses_a_file_changed_after_the_scan(tmp_path: Path) -> None:
    source = _input_directory(tmp_path)
    snapshot = scan_cloud_directory(source, _workspace_settings(tmp_path))
    (source / "reads.fastq").write_text("@r\nACGTACGT\n+\n!!!!!!!!\n", encoding="utf-8")
    archive = tmp_path / "inputs.tar"

    with pytest.raises(HTTPException) as error:
        write_cloud_directory_archive(snapshot, archive)

    assert error.value.status_code == 409
    assert "reads.fastq" in str(error.value.detail)
    assert not archive.exists()


@pytest.mark.parametrize(
    "protected",
    ["server.pem", "keys/id_ed25519.key", "nested/credentials.json", "bionodulo.settings.json"],
)
def test_cloud_directory_snapshot_refuses_protected_files(tmp_path: Path, protected: str) -> None:
    source = _input_directory(tmp_path)
    (source / protected).parent.mkdir(parents=True, exist_ok=True)
    (source / protected).write_text("secret", encoding="utf-8")

    with pytest.raises(HTTPException) as error:
        scan_cloud_directory(source, _workspace_settings(tmp_path))

    assert error.value.status_code == 403
    assert error.value.detail == f"Directory contains a protected file: {protected}"


def test_cloud_directory_snapshot_leaves_out_hidden_entries_and_what_is_under_them(tmp_path: Path) -> None:
    source = _input_directory(tmp_path)
    for hidden in (".env", ".git/config", "nested/.cache/server.pem", "nested/._reference.fa"):
        (source / hidden).parent.mkdir(parents=True, exist_ok=True)
        (source / hidden).write_text("secret", encoding="utf-8")

    snapshot = scan_cloud_directory(source, _workspace_settings(tmp_path))
    archive = tmp_path / "inputs.tar"
    write_cloud_directory_archive(snapshot, archive)

    # A key file under a hidden directory is never looked at, so it neither
    # refuses the folder nor is uploaded.
    assert snapshot["excluded"] == [".env", ".git", "nested/._reference.fa", "nested/.cache"]
    assert snapshot["entries"] == 3
    with tarfile.open(archive) as members:
        assert members.getnames() == ["nested", "nested/reference.fa", "reads.fastq"]


def test_examples_link_survives_losing_a_race(tmp_path, monkeypatch):
    """Two processes seeding the same workspace must both succeed.

    CI runs pytest with `-n auto`. Two workers both saw no `examples` link,
    both called `os.symlink`, and the loser got FileExistsError -- which is an
    OSError, so it fell through to the copytree fallback. By then the target
    WAS a symlink to the source, so copying the source into it copied a tree
    onto itself:

        shutil.Error: [... 'examples/workflows/fastq_qc_pipeline.bionodulo.json'
                       and '.../workspace/examples/workflows/...' are the same file]

    Losing the race is success: the link the caller wanted now exists.
    """
    import os

    from bionodulo.core.workspace import ensure_examples_link

    project = tmp_path / "project"
    (project / "examples").mkdir(parents=True)
    (project / "examples" / "w.json").write_text("{}")
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    real_symlink = os.symlink

    def symlink_loses_the_race(src, dst, **kwargs):
        # Someone else created it between the existence check and here.
        real_symlink(src, dst, **kwargs)
        raise FileExistsError(17, "File exists", str(dst))

    monkeypatch.setattr(os, "symlink", symlink_loses_the_race)

    ensure_examples_link(workspace, project)

    assert (workspace / "examples" / "w.json").exists()


def test_examples_link_falls_back_to_copying(tmp_path, monkeypatch):
    """Windows without the symlink privilege has no link to fall back from."""
    import os

    from bionodulo.core.workspace import ensure_examples_link

    project = tmp_path / "project"
    (project / "examples").mkdir(parents=True)
    (project / "examples" / "w.json").write_text("{}")
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    def no_symlink_privilege(src, dst, **kwargs):
        raise OSError(1, "A required privilege is not held by the client")

    monkeypatch.setattr(os, "symlink", no_symlink_privilege)

    ensure_examples_link(workspace, project)

    target = workspace / "examples"
    assert not target.is_symlink()
    assert (target / "w.json").read_text() == "{}"
