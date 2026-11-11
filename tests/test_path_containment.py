"""Request-controlled path segments never reach rmtree, git or open outside their root,
and protected workspace files are never served back."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from bionodulo.core.paths import ensure_within, is_sensitive_workspace_path, safe_child, safe_segment
from bionodulo.environments.manifest import get_env_dir

ENV_ID = "0123456789abcdef"
MISSING_ENV_ID = "fedcba9876543210"
_R2_HOST = "c8c417e5b639695becad5bbf2c1c2dfd.r2.cloudflarestorage.com"

# Path parameters as they arrive at the route after URL decoding.
TRAVERSAL_SEGMENTS = [
    "%2E%2E",
    "%2E",
    "..%5C..%5Csentinel.txt",
    "%2E%2E%5Coutside.txt",
    "C:%5Coutside.txt",
    ".git",
]

BAD_NAMES = ["..", ".", "", "../x", "a/b", "a\\b", "/etc", "C:\\x", "C:", "%2e%2e", ".hidden", "x" * 129, "a\x00b"]


@pytest.mark.parametrize("name", BAD_NAMES)
def test_safe_segment_rejects_anything_but_one_plain_segment(name: str) -> None:
    with pytest.raises(ValueError):
        safe_segment(name)


@pytest.mark.parametrize("name", ["fastq_qc_pipeline.json", "my-node.v2", "A", ENV_ID, "x" * 128])
def test_safe_segment_accepts_plain_names(name: str) -> None:
    assert safe_segment(name) == name


def test_safe_child_resolves_inside_root_and_rejects_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    assert safe_child(root, "pkg") == (root / "pkg").resolve()
    with pytest.raises(ValueError):
        safe_child(root, "..")
    try:
        os.symlink(outside, root / "link", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available to this user")
    with pytest.raises(ValueError):
        safe_child(root, "link")


@pytest.mark.parametrize("raw", ["data/x.txt", "/data/x.txt", "//data/x.txt", "./data/../data/x.txt"])
def test_ensure_within_reads_every_path_relative_to_the_root(tmp_path: Path, raw: str) -> None:
    assert ensure_within(Path(raw), tmp_path) == (tmp_path / "data" / "x.txt").resolve()


def test_ensure_within_reroots_an_absolute_posix_path(tmp_path: Path) -> None:
    # Documented behaviour: an absolute POSIX path is not taken as is.
    assert ensure_within(Path("/home/user/x"), tmp_path) == (tmp_path / "home" / "user" / "x").resolve()


@pytest.mark.parametrize("raw", ["..", "../outside.txt", "data/../../outside.txt"])
def test_ensure_within_refuses_traversal(tmp_path: Path, raw: str) -> None:
    with pytest.raises(ValueError):
        ensure_within(Path(raw), tmp_path / "root")


@pytest.mark.skipif(os.name != "nt", reason="drive letters exist only on Windows")
def test_ensure_within_refuses_a_windows_drive_path(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        ensure_within(Path(tmp_path.drive + r"\Windows\win.ini"), tmp_path)
    assert ensure_within(Path(r"\data\x.txt"), tmp_path) == (tmp_path / "data" / "x.txt").resolve()


def test_get_env_dir_validates_the_id_but_keeps_a_linked_envs_root_unresolved(tmp_path: Path) -> None:
    assert get_env_dir(ENV_ID, tmp_path) == tmp_path / "envs" / ENV_ID
    for bad in ("..", ".", "../x", "a\\b"):
        with pytest.raises(ValueError):
            get_env_dir(bad, tmp_path)


def test_every_tracked_template_name_passes_the_template_route_check() -> None:
    from bionodulo.api.routes import _workflow_template_path

    templates = Path(__file__).resolve().parents[1] / "templates"
    names = sorted(path.name for path in templates.glob("*.json"))
    assert len(names) >= 23
    for name in names:
        assert _workflow_template_path(name).name == name


def test_sensitive_workspace_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / ".bionodulo" / "workspace"
    workspace.mkdir(parents=True)
    custom_settings = workspace / "conf" / "ui-settings.json"
    config = tmp_path / "elsewhere" / "site.yaml"
    monkeypatch.setenv("BIONODULO_CONFIG", str(config))
    settings = SimpleNamespace(project_root=workspace, settings_file=custom_settings)

    sensitive = [
        ".bionodulo_jwt_secret", ".env", ".env.local", ".git/config", "data/.hidden/reads.fq",
        "conf/ui-settings.json", "bionodulo.yaml", "bionodulo.yml", "bionodulo.json",
        "server.pem", "id_ed25519.KEY", "credentials.json", "aws/Credentials",
    ]
    ordinary = ["data/reads.fq", "results/report.html", "workflow.json", "keys.txt", "notes.env.md"]

    for name in sensitive:
        assert is_sensitive_workspace_path(workspace / name, settings), name
    for name in ordinary:
        assert not is_sensitive_workspace_path(workspace / name, settings), name
    # The workspace itself living under a dot directory does not taint its files.
    assert not is_sensitive_workspace_path(workspace / "data" / "reads.fq", settings)
    assert is_sensitive_workspace_path(config, settings)


# ---------------------------------------------------------------------------
# HTTP routes
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def workspace_client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[TestClient, Path]]:
    from server import create_app

    base = tmp_path_factory.mktemp("containment")
    workspace = base / "ws"
    (workspace / "envs" / ENV_ID).mkdir(parents=True)
    (workspace / "envs" / ENV_ID / "pixi.toml").write_text(
        '[workspace]\nname = "e"\nchannels = ["conda-forge"]\nplatforms = ["linux-64"]\n\n'
        '[dependencies]\nsamtools = "*"\n',
        encoding="utf-8",
    )
    (workspace / "custom_nodes" / "pkg").mkdir(parents=True)
    (workspace / "sentinel.txt").write_text("keep", encoding="utf-8")
    (base / "outside.txt").write_text("keep", encoding="utf-8")
    (workspace / "bionodulo.settings.json").write_text(
        json.dumps({"bionodulo.llm.apiKey": "sk-test-not-real"}), encoding="utf-8",
    )
    (workspace / ".bionodulo_jwt_secret").write_text("legacy-secret\n", encoding="utf-8")
    (workspace / ".git").mkdir()
    (workspace / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    (workspace / ".env").write_text("TOKEN=x\n", encoding="utf-8")
    (workspace / "data" / ".cache").mkdir(parents=True)
    (workspace / "data" / ".cache" / "x.txt").write_text("x", encoding="utf-8")
    (workspace / "data" / "reads.txt").write_bytes(b"ACGT\n")
    (workspace / "galaxy.ga").write_text(json.dumps({"steps": {"0": {"type": "tool"}}}), encoding="utf-8")

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("BIONODULO_ROOT", str(workspace))
        patch.delenv("BIONODULO_CONFIG", raising=False)
        patch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-path-containment-32-bytes")
        with TestClient(create_app()) as client:
            yield client, workspace


def _assert_untouched(workspace: Path) -> None:
    assert (workspace / "sentinel.txt").read_text(encoding="utf-8") == "keep"
    assert (workspace.parent / "outside.txt").read_text(encoding="utf-8") == "keep"
    assert (workspace / "envs" / ENV_ID / "pixi.toml").is_file()
    assert (workspace / "custom_nodes" / "pkg").is_dir()


@pytest.mark.parametrize("segment", [*TRAVERSAL_SEGMENTS, ENV_ID.upper(), MISSING_ENV_ID])
@pytest.mark.parametrize(
    ("method", "suffix"),
    [
        ("GET", ""),
        ("POST", "/rename"),
        ("POST", "/duplicate"),
        ("POST", "/packages/samtools/remove"),
        ("DELETE", ""),
    ],
)
def test_environment_routes_return_404_for_anything_but_an_existing_hex_id(
    workspace_client: tuple[TestClient, Path], segment: str, method: str, suffix: str,
) -> None:
    client, workspace = workspace_client
    kwargs: dict[str, Any] = {"json": {"name": "renamed"}} if suffix == "/rename" else {}

    response = client.request(method, f"/api/manager/environments/{segment}{suffix}", **kwargs)

    assert response.status_code == 404
    _assert_untouched(workspace)


@pytest.mark.parametrize("pkg_name", ["%2E%2E", "..%5Cx", ".hidden", "%2E"])
def test_environment_package_name_must_be_a_plain_package(
    workspace_client: tuple[TestClient, Path], pkg_name: str,
) -> None:
    client, workspace = workspace_client

    response = client.post(f"/api/manager/environments/{ENV_ID}/packages/{pkg_name}/remove")

    assert response.status_code == 400
    assert "samtools" in (workspace / "envs" / ENV_ID / "pixi.toml").read_text(encoding="utf-8")


def test_existing_environment_still_resolves(workspace_client: tuple[TestClient, Path]) -> None:
    client, _workspace = workspace_client

    response = client.get(f"/api/manager/environments/{ENV_ID}")

    assert response.status_code == 200
    assert response.json()["id"] == ENV_ID


@pytest.mark.parametrize("name", ["../x", "..", "../../sentinel.txt", "/abs", "a\\b", "C:\\x", ".git", ""])
@pytest.mark.parametrize("route", ["/api/manager/update", "/api/manager/remove"])
def test_manager_package_routes_reject_traversal_before_git_or_rmtree(
    workspace_client: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch, route: str, name: str,
) -> None:
    from bionodulo.api import routes

    client, workspace = workspace_client
    calls: list[Any] = []
    monkeypatch.setattr(routes.subprocess, "run", lambda *a, **k: calls.append(("run", a)))
    monkeypatch.setattr(routes.shutil, "rmtree", lambda *a, **k: calls.append(("rmtree", a)))

    response = client.post(route, json={"name": name})

    assert response.status_code == 422
    assert calls == []
    _assert_untouched(workspace)


def test_package_directory_helper_maps_unsafe_names_to_400(tmp_path: Path) -> None:
    from bionodulo.api.routes import _custom_node_package_dir

    settings = SimpleNamespace(custom_nodes_dir=tmp_path / "custom_nodes")
    for name in ("..", "../x", "a\\b"):
        with pytest.raises(HTTPException) as error:
            _custom_node_package_dir(settings, name)  # type: ignore[arg-type]
        assert error.value.status_code == 400


def test_manager_update_pulls_fast_forward_only(
    workspace_client: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bionodulo.api import routes

    client, workspace = workspace_client
    commands: list[list[str]] = []

    def fake_run(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(routes.subprocess, "run", fake_run)

    response = client.post("/api/manager/update", json={"name": "pkg"})

    assert response.status_code == 200
    assert commands == [["git", "-C", str((workspace / "custom_nodes" / "pkg").resolve()), "pull", "--ff-only"]]


@pytest.mark.parametrize(
    "filename",
    ["..%5C..%5Cbionodulo.settings.json", "%2E%2E", "fastq_qc_pipeline", "fastq_qc_pipeline.png", "C:%5Cx.json"],
)
def test_template_routes_reject_anything_but_a_template_json_name(
    workspace_client: tuple[TestClient, Path], filename: str,
) -> None:
    client, _workspace = workspace_client

    assert client.get(f"/api/workflow_templates/{filename}").status_code == 400
    assert client.get(f"/api/workflow_templates/{filename}/thumbnail.png").status_code == 400


def test_template_routes_still_serve_bundled_templates(workspace_client: tuple[TestClient, Path]) -> None:
    client, _workspace = workspace_client

    template = client.get("/api/workflow_templates/fastq_qc_pipeline.json")
    thumbnail = client.get("/api/workflow_templates/fastq_qc_pipeline.json/thumbnail.png")

    assert template.status_code == 200
    assert template.json()["nodes"]
    assert thumbnail.status_code == 200
    assert thumbnail.headers["content-type"] == "image/png"


@pytest.mark.parametrize("filename", ["..%5C..%5Cbionodulo.settings.json", "%2E%2E", ".hidden"])
def test_example_workflow_route_rejects_traversal(
    workspace_client: tuple[TestClient, Path], filename: str,
) -> None:
    client, _workspace = workspace_client

    assert client.get(f"/api/examples/workflows/{filename}").status_code == 400


def test_galaxy_import_never_reads_a_server_path(workspace_client: tuple[TestClient, Path]) -> None:
    from bionodulo.converter.galaxy_converter import import_from_galaxy

    client, workspace = workspace_client
    existing = str(workspace / "galaxy.ga")
    missing = str(workspace / "missing.ga")

    responses = [
        client.post("/api/workflow/import", json={"source": "galaxy", "content": path})
        for path in (existing, missing)
    ]

    assert [response.status_code for response in responses] == [400, 400]
    assert responses[0].json() == responses[1].json()
    with pytest.raises(json.JSONDecodeError):
        import_from_galaxy(existing)


PROTECTED = [".bionodulo_jwt_secret", "bionodulo.settings.json", ".env", ".git/config", "data/.cache/x.txt"]


@pytest.mark.parametrize("path", [*PROTECTED, ".missing-dotfile", "absent.pem"])
def test_workspace_read_surfaces_refuse_protected_files(
    workspace_client: tuple[TestClient, Path], path: str,
) -> None:
    client, _workspace = workspace_client

    assert client.get("/api/workspace/file", params={"path": path}).status_code == 403
    assert client.get("/api/workspace/download", params={"path": path}).status_code == 403
    assert client.head("/api/workspace/download", params={"path": path}).status_code == 403
    assert client.get("/api/previews/run-1/node-1", params={"path": path}).status_code == 403
    upload = client.post(
        "/api/workspace/cloud-upload",
        json={"path": path, "url": f"https://{_R2_HOST}/uploads/x", "expected_size": 1},
    )
    assert upload.status_code == 403
    imported = client.post("/api/workflow/import", json={"source": "galaxy", "file_path": path})
    assert imported.status_code == 403


@pytest.mark.parametrize("path", PROTECTED)
def test_protected_files_cannot_be_copied_or_moved_to_a_readable_name(
    workspace_client: tuple[TestClient, Path], path: str,
) -> None:
    client, workspace = workspace_client

    for operation in ("copy", "move"):
        response = client.post(
            "/api/workspace/file-operation",
            json={"operation": operation, "source": path, "target": "copied.txt"},
        )
        assert response.status_code == 403
    assert not (workspace / "copied.txt").exists()


def test_directory_inputs_cannot_carry_the_settings_file(workspace_client: tuple[TestClient, Path]) -> None:
    client, _workspace = workspace_client

    for route in ("/api/workspace/cloud-directory-info", "/api/workspace/cloud-directory-archive"):
        assert client.post(route, json={"path": "."}).status_code == 403
    assert client.post("/api/workspace/cloud-directory-info", json={"path": ".git"}).status_code == 403
    data = client.post("/api/workspace/cloud-directory-info", json={"path": "data"})
    assert data.status_code == 200
    assert data.json()["excluded_paths"] == [".cache"]


def test_ordinary_workspace_files_are_still_served(workspace_client: tuple[TestClient, Path]) -> None:
    client, _workspace = workspace_client

    file_response = client.get("/api/workspace/file", params={"path": "data/reads.txt"})
    download = client.get("/api/workspace/download", params={"path": "data/reads.txt"})

    assert file_response.status_code == 200
    assert file_response.text == "ACGT\n"
    assert download.status_code == 200
    assert download.content == b"ACGT\n"
