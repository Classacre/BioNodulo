"""The app's own stores at the workspace root are files no reader serves.

The collaboration, audit and document databases, their SQLite side files and
the permissions file are matched by their resolved places at the roots the
stores are written to, never by base name: a file of the same name in a
sub-folder is the person's own.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from bionodulo.ai.tools import ToolContext, _read_workspace_file
from bionodulo.api.app_state import AppState
from bionodulo.collab import doc_store
from bionodulo.core.config import SettingsManager
from bionodulo.core.paths import app_file_check, is_sensitive_workspace_path

STORES = ("audit.db", "collab.db", "crdt_ystore.db", "crdt_docs.db", "permissions.json")
SIDE_FILES = tuple(f"{name}{suffix}" for name in STORES if name.endswith(".db") for suffix in ("-journal", "-wal", "-shm"))
CASE_INSENSITIVE_FILE_SYSTEM = sys.platform in ("win32", "darwin")


@pytest.fixture()
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    return tmp_path


def _settings(root: Path) -> SimpleNamespace:
    return SimpleNamespace(project_root=root)


@pytest.mark.parametrize("name", STORES + SIDE_FILES)
def test_a_store_at_the_root_is_sensitive_whether_or_not_it_exists(workspace: Path, name: str) -> None:
    settings = _settings(workspace)

    assert is_sensitive_workspace_path(workspace / name, settings)
    (workspace / name).write_bytes(b"")
    assert is_sensitive_workspace_path(workspace / name, settings)


@pytest.mark.parametrize("relative", ["data/collab.db", "data/permissions.json", "data/audit.db-wal", "collab.db.bak", "my-collab.db"])
def test_the_same_names_elsewhere_and_names_that_only_contain_them_are_the_persons(workspace: Path, relative: str) -> None:
    target = workspace / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"x")

    assert not is_sensitive_workspace_path(target, _settings(workspace))


@pytest.mark.skipif(not CASE_INSENSITIVE_FILE_SYSTEM, reason="another letter case names another file here")
def test_a_store_is_recognised_in_any_letter_case(workspace: Path) -> None:
    (workspace / "collab.db").write_bytes(b"")

    for spelling in ("COLLAB.DB", "Collab.Db", "PERMISSIONS.JSON", "Crdt_YStore.db-WAL"):
        assert is_sensitive_workspace_path(workspace / spelling, _settings(workspace)), spelling


def test_a_hard_link_to_the_root_store_is_sensitive(workspace: Path) -> None:
    store = workspace / "collab.db"
    store.write_bytes(b"store")
    (workspace / "data").mkdir()
    alias = workspace / "data" / "notes.txt"
    try:
        os.link(store, alias)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"hard links are not available here: {exc}")

    assert is_sensitive_workspace_path(alias, _settings(workspace))


def test_both_roots_the_stores_use_are_covered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "project"
    documents = tmp_path / "documents"
    project.mkdir()
    documents.mkdir()
    monkeypatch.setenv("BIONODULO_ROOT", str(documents))
    settings = _settings(project)

    assert is_sensitive_workspace_path(documents / "crdt_ystore.db", settings)
    assert is_sensitive_workspace_path(project / "collab.db", settings)
    assert is_sensitive_workspace_path(project / "permissions.json", settings)


def test_a_root_given_by_the_caller_does_not_replace_the_project_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "project"
    other = tmp_path / "other"
    project.mkdir()
    other.mkdir()
    monkeypatch.setenv("BIONODULO_ROOT", str(project))

    assert is_sensitive_workspace_path(project / "collab.db", _settings(project), root=other)
    assert is_sensitive_workspace_path(other / "collab.db", _settings(project), root=other)


def test_the_project_root_may_be_given_as_text(workspace: Path) -> None:
    assert is_sensitive_workspace_path(workspace / "audit.db", SimpleNamespace(project_root=str(workspace)))


def test_the_list_matches_the_places_the_stores_are_written_to(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = AppState(SimpleNamespace(settings=SimpleNamespace(project_root=workspace)))
    monkeypatch.setattr(doc_store, "_YSTORE_DB_PATH", None)
    monkeypatch.setattr(doc_store, "_LEGACY_DB_PATH", None)
    settings = _settings(workspace)

    written = [
        Path(state.collab_store.db_path),
        Path(state.audit_logger.db_path),
        state.permission_checker._fallback_file,
        doc_store._ystore_db_path(),
        doc_store._legacy_db_path(),
    ]

    for path in written:
        assert is_sensitive_workspace_path(path, settings), path
        if path.suffix == ".db":
            for suffix in ("-journal", "-wal", "-shm"):
                assert is_sensitive_workspace_path(Path(f"{path}{suffix}"), settings), f"{path}{suffix}"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows spellings of one file")
@pytest.mark.parametrize("spelling", ["collab.db.", "collab.db::$DATA"])
def test_windows_spellings_of_an_existing_store_are_sensitive(workspace: Path, spelling: str) -> None:
    (workspace / "collab.db").write_bytes(b"store")

    assert is_sensitive_workspace_path(workspace / spelling, _settings(workspace))


def test_a_path_that_cannot_be_resolved_is_no_app_file_but_stays_refused(workspace: Path) -> None:
    (workspace / "collab.db").write_bytes(b"store")
    unreadable = workspace / "col\x00lab.db"

    assert app_file_check(_settings(workspace))(unreadable) is False
    assert is_sensitive_workspace_path(unreadable, _settings(workspace))


def test_app_file_check_answers_for_the_settings_file_and_the_stores_only(workspace: Path) -> None:
    check = app_file_check(SimpleNamespace(project_root=workspace, settings_file=workspace / "mine.json"))

    assert check(workspace / "mine.json")
    assert check(workspace / "collab.db")
    assert not check(workspace / ".env")
    assert not check(workspace / "server.pem")
    assert not check(workspace / "data" / "collab.db")


# --- the assistant ----------------------------------------------------------------------


def _ctx(workspace: Path) -> ToolContext:
    return ToolContext(
        workflow={"id": "wf-open", "nodes": [], "edges": []},
        settings=SimpleNamespace(project_root=str(workspace), custom_nodes_dir="custom_nodes"),
        settings_manager=SettingsManager(workspace / "ui-settings.json", persistent=False),
    )


@pytest.mark.parametrize("name", ["permissions.json", "collab.db"])
def test_the_assistant_cannot_read_a_store(workspace: Path, name: str) -> None:
    (workspace / name).write_text('{"permissions": {"wf": {"user-1": "owner"}}}', encoding="utf-8")

    assert _read_workspace_file(_ctx(workspace), name) == {"error": "This workspace file is not accessible to the assistant."}


def test_the_assistant_reads_a_persons_file_of_the_same_name(workspace: Path) -> None:
    (workspace / "data").mkdir()
    (workspace / "data" / "permissions.json").write_text('{"mine": true}', encoding="utf-8")

    answer = _read_workspace_file(_ctx(workspace), "data/permissions.json")

    assert "error" not in answer
    assert '{"mine": true}' in str(answer)
