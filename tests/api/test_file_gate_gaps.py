"""Directory inputs and the settings-file check refuse what the single-file
gate refuses, and still serve ordinary data."""

from __future__ import annotations

import io
import os
import tarfile
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from bionodulo.core.paths import is_sensitive_workspace_path, safe_run_dir

# Project directory -> the non-hidden protected entry inside it, which the
# refusal names.
PROTECTED_PROJECTS = {
    "proj-pem": "server.pem",
    "proj-key": "keys/id_ed25519.key",
    "proj-creds": "credentials.json",
    "proj-nested-creds": "nested/credentials.json",
}
# Hidden entries a folder input leaves out (acceptance: the archive holds
# reads.txt only).
HIDDEN_ENTRIES = (".DS_Store", "._reads.fq", ".git/config", ".snakemake/log")


@pytest.fixture()
def workspace_client(tmp_path: Path) -> Iterator[tuple[TestClient, Path]]:
    from server import create_app

    workspace = tmp_path / "ws"
    (workspace / "custom_nodes").mkdir(parents=True)
    clean = workspace / "clean"
    (clean / "nested").mkdir(parents=True)
    (clean / "reads.fq").write_text("@r\nACGT\n+\n!!!!\n", encoding="utf-8")
    (clean / "nested" / "ref.fa").write_text(">r\nACGT\n", encoding="utf-8")
    # Names that only resemble secret files are ordinary data.
    (clean / "keys.txt").write_text("k\n", encoding="utf-8")
    (clean / "notes.env.md").write_text("n\n", encoding="utf-8")
    for project, relative in PROTECTED_PROJECTS.items():
        (workspace / project / relative).parent.mkdir(parents=True, exist_ok=True)
        (workspace / project / relative).write_text("secret\n", encoding="utf-8")
        (workspace / project / "reads.fq").write_text("ACGT\n", encoding="utf-8")
    hidden = workspace / "proj-hidden"
    for relative in HIDDEN_ENTRIES:
        (hidden / relative).parent.mkdir(parents=True, exist_ok=True)
        (hidden / relative).write_text("hidden\n", encoding="utf-8")
    (hidden / "reads.txt").write_bytes(b"ACGT\n")
    # A project folder as it is usually copied: an .env and a git checkout.
    (workspace / "proj-env" / ".git").mkdir(parents=True)
    (workspace / "proj-env" / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    (workspace / "proj-env" / ".env").write_text("TOKEN=secret\n", encoding="utf-8")
    (workspace / "proj-env" / "reads.fq").write_text("ACGT\n", encoding="utf-8")

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("BIONODULO_ROOT", str(workspace))
        patch.delenv("BIONODULO_CONFIG", raising=False)
        patch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-file-gate-gaps-32-bytes")
        with TestClient(create_app()) as client:
            yield client, workspace


# ---------------------------------------------------------------------------
# Directory inputs for a cloud run and directory copies
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("project", sorted(PROTECTED_PROJECTS))
@pytest.mark.parametrize("route", ["/api/workspace/cloud-directory-info", "/api/workspace/cloud-directory-archive"])
def test_cloud_directory_routes_refuse_a_directory_holding_a_protected_file(
    workspace_client: tuple[TestClient, Path], route: str, project: str,
) -> None:
    client, _workspace = workspace_client

    response = client.post(route, json={"path": project})

    assert response.status_code == 403
    assert response.json()["detail"] == f"Directory contains a protected file: {PROTECTED_PROJECTS[project]}"


def _archive_names(client: TestClient, archive_id: str) -> list[str]:
    record = client.app.state.cloud_transfers.take_archive(archive_id)
    archive_path = Path(record["path"])
    try:
        with tarfile.open(fileobj=io.BytesIO(archive_path.read_bytes()), mode="r:") as archive:
            return [member.name for member in archive]
    finally:
        archive_path.unlink(missing_ok=True)


def test_cloud_directory_routes_leave_out_and_report_hidden_entries(
    workspace_client: tuple[TestClient, Path],
) -> None:
    client, _workspace = workspace_client
    excluded = [".DS_Store", "._reads.fq", ".git", ".snakemake"]

    info = client.post("/api/workspace/cloud-directory-info", json={"path": "proj-hidden"})
    archive = client.post("/api/workspace/cloud-directory-archive", json={"path": "proj-hidden"})

    assert info.status_code == 200
    assert info.json() == {"bytes": 5, "entries": 1, "excluded": 4, "excluded_paths": excluded}
    assert archive.status_code == 200
    assert archive.json()["entries"] == 1
    assert archive.json()["excluded_paths"] == excluded
    assert _archive_names(client, archive.json()["archive_id"]) == ["reads.txt"]


def test_cloud_directory_info_caps_the_list_of_excluded_entries(
    workspace_client: tuple[TestClient, Path],
) -> None:
    from bionodulo.api.services.cloud_transfer import CLOUD_DIRECTORY_MAX_EXCLUDED_LISTED

    client, workspace = workspace_client
    many = workspace / "many-hidden"
    many.mkdir()
    (many / "reads.txt").write_text("ACGT\n", encoding="utf-8")
    count = CLOUD_DIRECTORY_MAX_EXCLUDED_LISTED + 25
    for index in range(count):
        (many / f"._{index:03d}.fq").write_text("x", encoding="utf-8")

    info = client.post("/api/workspace/cloud-directory-info", json={"path": "many-hidden"})

    assert info.status_code == 200
    assert info.json()["excluded"] == count
    assert info.json()["excluded_paths"] == [
        f"._{index:03d}.fq" for index in range(CLOUD_DIRECTORY_MAX_EXCLUDED_LISTED)
    ]


def test_clean_directory_is_measured_and_archived(workspace_client: tuple[TestClient, Path]) -> None:
    client, _workspace = workspace_client

    info = client.post("/api/workspace/cloud-directory-info", json={"path": "clean"})
    archive = client.post("/api/workspace/cloud-directory-archive", json={"path": "clean"})

    assert info.status_code == 200
    assert info.json()["entries"] == 5
    assert info.json()["excluded"] == 0
    assert info.json()["excluded_paths"] == []
    assert archive.status_code == 200
    assert archive.json()["entries"] == 5
    discarded = client.post(
        "/api/workspace/cloud-directory-archive/discard", json={"archive_id": archive.json()["archive_id"]},
    )
    assert discarded.status_code == 200


def test_clean_directory_archive_holds_exactly_the_directory(workspace_client: tuple[TestClient, Path]) -> None:
    client, _workspace = workspace_client

    response = client.post("/api/workspace/cloud-directory-archive", json={"path": "clean"})

    assert _archive_names(client, response.json()["archive_id"]) == [
        "nested", "keys.txt", "nested/ref.fa", "notes.env.md", "reads.fq",
    ]


# ---------------------------------------------------------------------------
# Settings file recognised whatever its letter case
# ---------------------------------------------------------------------------


def test_custom_settings_file_is_sensitive_in_any_letter_case(tmp_path: Path) -> None:
    # The file does not exist, so resolve() keeps the spelling on every
    # platform and the comparison itself has to ignore case.
    settings = SimpleNamespace(project_root=tmp_path, settings_file=tmp_path / "mysettings.json")

    for spelling in ("mysettings.json", "MYSETTINGS.JSON", "MySettings.Json"):
        assert is_sensitive_workspace_path(tmp_path / spelling, settings), spelling
    assert not is_sensitive_workspace_path(tmp_path / "mysettings.json.txt", settings)
    assert not is_sensitive_workspace_path(tmp_path / "othersettings.json", settings)


def test_custom_config_file_is_sensitive_in_any_letter_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BIONODULO_CONFIG", str(tmp_path / "config" / "prod.yaml"))
    settings = SimpleNamespace(project_root=tmp_path, settings_file=tmp_path / "ui.json")

    assert is_sensitive_workspace_path(tmp_path / "CONFIG" / "PROD.YAML", settings)
    assert not is_sensitive_workspace_path(tmp_path / "config" / "dev.yaml", settings)


def test_hard_link_to_the_settings_file_is_sensitive(tmp_path: Path) -> None:
    secret = tmp_path / "mysettings.json"
    secret.write_text('{"apiKey": "k"}', encoding="utf-8")
    alias = tmp_path / "notes.txt"
    try:
        os.link(secret, alias)
    except OSError:
        pytest.skip("hard links are not supported on this file system")
    settings = SimpleNamespace(project_root=tmp_path, settings_file=secret)
    ordinary = tmp_path / "reads.txt"
    ordinary.write_text("ACGT\n", encoding="utf-8")

    assert is_sensitive_workspace_path(alias, settings)
    assert not is_sensitive_workspace_path(ordinary, settings)


# ---------------------------------------------------------------------------
# Run directories
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("run_id", ["../outside", "..", "", "/abs", "a/b", "a\\b", "run\n", ".hidden", "x" * 129])
def test_safe_run_dir_refuses_anything_but_one_segment_inside_runs(tmp_path: Path, run_id: str) -> None:
    with pytest.raises(ValueError):
        safe_run_dir(tmp_path / "runs", run_id)


def test_safe_run_dir_resolves_an_ordinary_run_id(tmp_path: Path) -> None:
    runs = tmp_path / "runs"

    assert safe_run_dir(runs, "3f2a9c.retry-1_b") == (runs / "3f2a9c.retry-1_b").resolve()
