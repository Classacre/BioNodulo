"""The routes the backend serves, in local and in shared-editor mode, are exactly the recorded ones.

The table was taken from ``create_app()`` before the API moved from one module
into the ``bionodulo.api.routes`` package, so a route lost, added, renamed or
mounted under another method by a later change shows up here. A deliberate
change of the API updates the table in the same commit.

A row may end with the dependencies that guard the route (a fourth field), so a
route that loses a guard, or gains one, fails the table too. The app-state and
run-queue dependencies that only hand the handler its state are left out. A
guard a handler calls inline (``create_run``, ``confirm_workflow_trigger``,
``remove_workflow_trigger``, and ``evaluate_workflow_triggers`` with
``submit_runs``, call ``require_execute_permission`` in their body) does not
show here and is covered by tests of its own.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.support.routes import served_routes

# Dependencies that only give a handler the app state or the run queue.
_PLUMBING = {"app_state", "_run_queue"}

# METHOD path endpoint-name [guards], one per line, for local (desktop) mode. The built
# editor's catch-all and its /assets mount exist only when web/dist does and
# are left out.
LOCAL_ROUTES = """
DELETE /api/collab/share/{share_id} collab_revoke_share
DELETE /api/collab/versions/{version_id} delete_version HTTPBearer,get_token_from_header_or_query
DELETE /api/history/{run_id} delete_history_entry _require_execute
DELETE /api/manager/environments/{env_id} delete_environment
DELETE /api/workflow_audit delete_workflow_audit _require_execute
DELETE /api/workflow_versions delete_workflow_versions _require_execute
DELETE /api/workflow_versions/{version_id} delete_workflow_version _require_execute
GET /api/ai/skills ai_skills
GET /api/auth/me auth_me HTTPBearer,get_current_user
GET /api/checkpoints/manifest get_checkpoint_manifest
GET /api/checkpoints/resolve resolve_checkpoint
GET /api/collab/presence collab_presence
GET /api/collab/shares/{workflow_id} collab_list_shares
GET /api/collab/versions/{version_id_a}/diff/{version_id_b} diff_versions HTTPBearer,get_token_from_header_or_query
GET /api/collab/versions/{version_id} read_version HTTPBearer,get_token_from_header_or_query
GET /api/collab/workflows/{workflow_id}/audit query_audit HTTPBearer,get_token_from_header_or_query
GET /api/collab/workflows/{workflow_id}/audit/export export_audit_csv HTTPBearer,get_token_from_header_or_query
GET /api/collab/workflows/{workflow_id}/snapshot collab_workflow_snapshot
GET /api/collab/workflows/{workflow_id}/versions list_versions HTTPBearer,get_token_from_header_or_query
GET /api/config get_runtime_config
GET /api/desktop/callback desktop_auth_callback
GET /api/desktop/session desktop_auth_session
GET /api/health health_check
GET /api/history get_history
GET /api/host_status api_host_status
GET /api/manager/environments list_environments
GET /api/manager/status/{job_id} manager_job_status
GET /api/object_info list_object_info
GET /api/object_info/{node_id} get_object_info
GET /api/pause_requests list_pause_requests
GET /api/previews/{run_id}/{node_id} get_preview
GET /api/queue get_queue_state
GET /api/registry/nodes list_registry_nodes
GET /api/runs list_runs
GET /api/runs/{run_id} get_run_details
GET /api/runs/{run_id}/events get_run_events
GET /api/runs/{run_id}/logs get_run_logs
GET /api/runs/{run_id}/manifest get_run_manifest
GET /api/runs/{run_id}/report get_run_report
GET /api/runs/{run_id}/ro-crate get_run_ro_crate
GET /api/settings get_all_settings
GET /api/system_stats system_stats
GET /api/workflow_audit list_workflow_audit _require_execute
GET /api/workflow_templates list_workflow_templates
GET /api/workflow_templates/{filename} get_workflow_template
GET /api/workflow_templates/{filename}/thumbnail.png get_workflow_template_thumbnail
GET /api/workflow_triggers list_workflow_triggers
GET /api/workflow_versions list_workflow_versions _require_execute
GET /api/workflow_versions/{version_id} read_workflow_version _require_execute
GET /api/workspace/cloud-transfer/{tid} cloud_transfer_status
GET /api/workspace/download download_file
GET /api/workspace/file read_file
GET /api/workspace/files list_workspace_files
GET /api/workspace/root get_workspace_root
GET /docs swagger_ui_html
GET /docs/oauth2-redirect swagger_ui_redirect
GET /openapi.json openapi
GET /redoc redoc_html
HEAD /api/workspace/download download_file
HEAD /docs swagger_ui_html
HEAD /docs/oauth2-redirect swagger_ui_redirect
HEAD /openapi.json openapi
HEAD /redoc redoc_html
POST /api/ai/chat/stream ai_chat_stream
POST /api/auth/token auth_create_token
POST /api/cache/clear clear_cache
POST /api/collab/rooms collab_create_room
POST /api/collab/rooms/end collab_end_rooms
POST /api/collab/rooms/join collab_join_room
POST /api/collab/share collab_share
POST /api/collab/tunnel collab_start_tunnel
POST /api/collab/versions/{version_id}/restore restore_version HTTPBearer,get_token_from_header_or_query
POST /api/collab/workflows/{workflow_id}/snapshot collab_publish_workflow_snapshot
POST /api/collab/workflows/{workflow_id}/versions create_version HTTPBearer,get_token_from_header_or_query
POST /api/desktop/token desktop_auth_token
POST /api/history/clear clear_history _require_execute
POST /api/host_status/install-pixi api_install_pixi
POST /api/manager/diagnose manager_diagnose
POST /api/manager/ensure-workflow-env manager_ensure_workflow_env
POST /api/manager/environments/{env_id}/duplicate duplicate_environment
POST /api/manager/environments/{env_id}/rename rename_environment
POST /api/manager/resolve manager_resolve
POST /api/pause_requests/resolve resolve_pause_request
POST /api/queue/clear clear_queue _require_execute
POST /api/queue/reorder reorder_pending_run _require_execute
POST /api/queue/{run_id}/cancel cancel_queued_run _require_execute
POST /api/runs create_run
POST /api/runs/{run_id}/retry retry_run _require_execute
POST /api/settings save_settings
POST /api/workflow/export workflow_export
POST /api/workflow/import workflow_import
POST /api/workflow/validate workflow_validate
POST /api/workflow_audit add_to_workflow_audit _require_execute
POST /api/workflow_triggers/confirm confirm_workflow_trigger
POST /api/workflow_triggers/evaluate evaluate_workflow_triggers
POST /api/workflow_triggers/remove remove_workflow_trigger
POST /api/workflow_versions keep_workflow_version _require_execute
POST /api/workspace/cloud-directory-archive cloud_directory_archive
POST /api/workspace/cloud-directory-archive/discard discard_cloud_directory_archive
POST /api/workspace/cloud-directory-info cloud_directory_info
POST /api/workspace/cloud-download cloud_download
POST /api/workspace/cloud-read cloud_read
POST /api/workspace/cloud-upload cloud_upload
POST /api/workspace/cloud-upload-directory cloud_upload_directory
POST /api/workspace/upload upload_file
PUT /api/collab/versions/{version_id} rename_version HTTPBearer,get_token_from_header_or_query
PUT /api/workflow_versions/{version_id} rename_workflow_version _require_execute
PUT /api/workspace/file write_file
WEBSOCKET /ws websocket_endpoint
WEBSOCKET /ws/collab/{workflow_id} yjs_websocket
"""

# The rows of LOCAL_ROUTES the shared editor does not mount at all: the
# collaboration stack, sign-in and the WebSockets.
LOCAL_ONLY_ROUTES = """
DELETE /api/collab/share/{share_id} collab_revoke_share
DELETE /api/collab/versions/{version_id} delete_version
GET /api/auth/me auth_me
GET /api/collab/presence collab_presence
GET /api/collab/shares/{workflow_id} collab_list_shares
GET /api/collab/versions/{version_id_a}/diff/{version_id_b} diff_versions
GET /api/collab/versions/{version_id} read_version
GET /api/collab/workflows/{workflow_id}/audit query_audit
GET /api/collab/workflows/{workflow_id}/audit/export export_audit_csv
GET /api/collab/workflows/{workflow_id}/snapshot collab_workflow_snapshot
GET /api/collab/workflows/{workflow_id}/versions list_versions
POST /api/auth/token auth_create_token
POST /api/collab/rooms collab_create_room
POST /api/collab/rooms/end collab_end_rooms
POST /api/collab/rooms/join collab_join_room
POST /api/collab/share collab_share
POST /api/collab/tunnel collab_start_tunnel
POST /api/collab/versions/{version_id}/restore restore_version
POST /api/collab/workflows/{workflow_id}/snapshot collab_publish_workflow_snapshot
POST /api/collab/workflows/{workflow_id}/versions create_version
PUT /api/collab/versions/{version_id} rename_version
WEBSOCKET /ws websocket_endpoint
WEBSOCKET /ws/collab/{workflow_id} yjs_websocket
"""


def _guards(route: object) -> str:
    """The dependencies guarding *route*, plumbing left out, sorted and comma-joined ('' when none)."""
    names: set[str] = set()

    def walk(dependant: Any) -> None:
        for dependency in dependant.dependencies:
            call = dependency.call
            names.add(getattr(call, "__name__", None) or type(call).__name__)
            walk(dependency)

    dependant = getattr(route, "dependant", None)
    if dependant is not None:
        walk(dependant)
    return ",".join(sorted(names - _PLUMBING))


def _rows(text: str) -> list[tuple[str, str, str, str]]:
    rows = []
    for line in text.strip().splitlines():
        method, path, name, *rest = line.split()
        rows.append((method, path, name, rest[0] if rest else ""))
    return rows


def _served(monkeypatch: pytest.MonkeyPatch, workspace: Path, *, editor: bool) -> list[tuple[str, str, str, str]]:
    monkeypatch.setenv("BIONODULO_ROOT", str(workspace))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    if editor:
        monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
        monkeypatch.setenv("BIONODULO_PROXY_SECRET", "route-table-secret")
    else:
        monkeypatch.delenv("BIONODULO_EDITOR_MODE", raising=False)
        monkeypatch.delenv("BIONODULO_PROXY_SECRET", raising=False)
    from server import create_app

    rows = []
    for route in served_routes(create_app()):
        path = getattr(route, "path", "")
        if path in ("/{path:path}", "/assets"):
            continue
        for method in sorted(getattr(route, "methods", None) or ["WEBSOCKET"]):
            rows.append((method, path, getattr(route, "name", ""), _guards(route)))
    return sorted(rows)


def test_local_mode_serves_the_recorded_routes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert _served(monkeypatch, tmp_path, editor=False) == sorted(_rows(LOCAL_ROUTES))


def test_editor_mode_serves_the_recorded_routes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    local_only = {row[:3] for row in _rows(LOCAL_ONLY_ROUTES)}
    assert local_only <= {row[:3] for row in _rows(LOCAL_ROUTES)}
    expected = sorted(row for row in _rows(LOCAL_ROUTES) if row[:3] not in local_only)
    assert _served(monkeypatch, tmp_path, editor=True) == expected

