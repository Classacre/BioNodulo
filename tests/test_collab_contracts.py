from __future__ import annotations

import uuid
from types import SimpleNamespace

import pycrdt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from bionodulo.api.collab_dependencies import ensure_open_room_access, require_workflow_role
from bionodulo.api.collab_routes import _diff_snapshots
from bionodulo.api.collab_runtime_routes import workflow_payload_to_flat_snapshot
from bionodulo.collab.doc_store import extract_flat_snapshot
from bionodulo.collab.models import CollabStore, WorkflowShare, WorkflowVersion
from bionodulo.collab.permissions import PermissionChecker
from bionodulo.collab.yjs_native_handler import _replace_flat_snapshot
from tests.support.routes import served_paths


def test_collab_routes_are_mounted_once() -> None:
    # Assert against the collab router singleton, which is deterministically
    # populated by its route decorators at import. (Inspecting a freshly
    # assembled app's full route table is sensitive to import order / state
    # under the complete test suite.)
    from bionodulo.api.collab_routes import collab_api_router

    router_paths = {getattr(route, "path", "") for route in collab_api_router.routes}
    assert "/collab/workflows/{workflow_id}/versions" in router_paths

    # When mounted under /api it must not be double-prefixed as /api/api/collab.
    from server import create_app

    app_paths = served_paths(create_app())
    assert any(path.startswith("/api/") for path in app_paths)
    assert all(not path.startswith("/api/api/collab") for path in app_paths)


def test_colab_default_workflow_no_longer_redirects_root_visits(monkeypatch) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_COLLAB_DEFAULT_WORKFLOW", "colab-room")

    with TestClient(create_app()) as client:
        response = client.get("/", follow_redirects=False)
        pinned_response = client.get("/?workflow=explicit-room", follow_redirects=False)

    assert response.status_code != 307
    assert "location" not in response.headers
    assert pinned_response.status_code != 307
    assert "location" not in pinned_response.headers


def test_proxy_prefix_middleware_strips_hosted_asset_api_and_ws_paths() -> None:
    from server import ProxyPrefixMiddleware

    assert ProxyPrefixMiddleware._normalise_path("/proxy/8000/ws") == "/ws"
    assert ProxyPrefixMiddleware._normalise_path("/proxy/8000/assets/index.js") == "/assets/index.js"
    assert ProxyPrefixMiddleware._normalise_path("/proxy/8000/api/object_info") == "/api/object_info"
    assert ProxyPrefixMiddleware._normalise_path("/proxy/8000/ws/collab/workflow-1") == "/ws/collab/workflow-1"
    assert ProxyPrefixMiddleware._normalise_path("/proxy/8000/") == "/proxy/8000/"


def test_comment_role_can_comment_but_cannot_write(tmp_path) -> None:
    store = CollabStore(tmp_path / "collab.db")
    checker = PermissionChecker(store=store)

    store.add_share(
        WorkflowShare(
            workflow_id="wf-1",
            user_id="commenter-1",
            role="commenter",
            invited_by="owner-1",
        )
    )
    store.add_share(
        WorkflowShare(
            workflow_id="wf-1",
            user_id="viewer-1",
            role="viewer",
            invited_by="owner-1",
        )
    )

    assert checker.can_comment("wf-1", "commenter-1")
    assert not checker.can_write("wf-1", "commenter-1")
    assert not checker.can_comment("wf-1", "viewer-1")


def test_collab_store_round_trips_phase3_dataclasses(tmp_path) -> None:
    store = CollabStore(tmp_path / "collab.db")
    snapshot = {
        "meta": {"name": "Example"},
        "nodes": {"n1": {"id": "n1"}},
        "edges": {"e1": {"id": "e1"}},
        "groups": {},
        "viewport": {"x": 0, "y": 0, "scale": 1},
    }

    version = store.add_version(
        WorkflowVersion(
            id="v1",
            workflow_id="wf-1",
            user_id="u1",
            snapshot=snapshot,
            name="First",
        )
    )

    assert version.node_count == 1
    assert version.edge_count == 1
    assert store.get_version("v1").snapshot == snapshot


def test_version_diff_matches_frontend_contract() -> None:
    diff = _diff_snapshots(
        {
            "nodes": {"same": {"x": 1}, "changed": {"x": 1}, "old": {"x": 1}},
            "edges": {},
            "groups": {"g1": {"title": "Before"}},
            "meta": {"name": "Before"},
        },
        {
            "nodes": {"same": {"x": 1}, "changed": {"x": 2}, "new": {"x": 1}},
            "edges": {"e1": {"from": "same", "to": "new"}},
            "groups": {"g1": {"title": "After"}},
            "meta": {"name": "After"},
        },
    )

    assert diff["nodes"] == {
        "added": ["new"],
        "removed": ["old"],
        "modified": ["changed"],
        "common": ["same"],
    }
    assert diff["edges"]["added"] == ["e1"]
    assert diff["groups"]["modified"] == ["g1"]
    assert diff["meta_changes"]["meta"] == {
        "before": {"name": "Before"},
        "after": {"name": "After"},
    }


def test_open_room_api_access_grants_before_permission_checks(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("BIONODULO_COLLAB_OPEN_ROOMS", "1")
    checker = PermissionChecker(store=CollabStore(tmp_path / "collab.db"))
    checker.ensure_owner("wf-room", "owner")
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(permission_checker=checker)),
        scope={"type": "http", "headers": []},
    )

    assert not checker.can_read("wf-room", "guest")

    ensure_open_room_access(request, "wf-room", "guest")

    assert checker.can_write("wf-room", "guest")


def test_permission_checks_do_not_auto_assign_workflow_owner(tmp_path) -> None:
    checker = PermissionChecker(store=CollabStore(tmp_path / "collab.db"))
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(permission_checker=checker)))

    with pytest.raises(HTTPException) as exc:
        require_workflow_role(request, "wf-unclaimed", "guest", "read")

    assert exc.value.status_code == 403
    assert not checker.can_share("wf-unclaimed", "guest")


def test_temporary_collab_invite_create_and_join_contract() -> None:
    from server import create_app

    workflow_id = f"wf-invite-{uuid.uuid4().hex}"
    with TestClient(create_app()) as client:
        owner_token = client.post("/api/auth/token", json={"name": "Owner"}).json()["token"]
        guest_token = client.post("/api/auth/token", json={"name": "Guest"}).json()["token"]

        owner_headers = {"Authorization": f"Bearer {owner_token}"}
        guest_headers = {"Authorization": f"Bearer {guest_token}"}
        denied = client.post(
            "/api/collab/rooms/join",
            json={"workflow_id": workflow_id},
            headers=guest_headers,
        )
        created = client.post(
            "/api/collab/rooms",
            json={"workflow_id": workflow_id, "role": "editor"},
            headers=owner_headers,
        )
        joined = client.post(
            "/api/collab/rooms/join",
            json={
                "workflow_id": workflow_id,
                "invite_token": created.json()["invite_token"],
            },
            headers=guest_headers,
        )

    assert denied.status_code == 403
    assert created.status_code == 200
    assert created.json()["workflow_id"] == workflow_id
    assert joined.status_code == 200
    assert joined.json()["role"] == "editor"


def test_joining_without_the_invitation_reads_the_role_and_does_not_change_it() -> None:
    from server import create_app

    workflow_id = f"wf-role-{uuid.uuid4().hex}"
    with TestClient(create_app()) as client:

        def person(name: str) -> tuple[str, dict[str, str]]:
            issued = client.post("/api/auth/token", json={"name": name}).json()
            return issued["user_id"], {"Authorization": f"Bearer {issued['token']}"}

        def join(invite: str | None) -> str:
            answer = client.post(
                "/api/collab/rooms/join", json={"workflow_id": workflow_id, "invite_token": invite}, headers=guest
            )
            assert answer.status_code == 200
            return answer.json()["role"]

        _, owner = person("Owner")
        guest_id, guest = person("Guest")
        room = client.post("/api/collab/rooms", json={"workflow_id": workflow_id, "role": "editor"}, headers=owner)
        assert join(room.json()["invite_token"]) == "editor"
        assert join(None) == "editor"

        lowered = client.post(
            "/api/collab/share", json={"workflow_id": workflow_id, "user_id": guest_id, "role": "viewer"}, headers=owner
        )
        assert lowered.status_code == 200
        # The editor asks at every connection: asking must never raise the role again.
        assert [join(None), join(None)] == ["viewer", "viewer"]


def test_collab_tunnel_uses_existing_public_host() -> None:
    from server import create_app

    with TestClient(create_app()) as client:
        token = client.post("/api/auth/token", json={"name": "Owner"}).json()["token"]
        response = client.post(
            "/api/collab/tunnel",
            headers={
                "Authorization": f"Bearer {token}",
                "Host": "shared.example.test",
                "X-Forwarded-Proto": "https",
            },
        )
        created = client.post(
            "/api/collab/rooms",
            json={"workflow_id": f"wf-public-{uuid.uuid4().hex}", "role": "editor"},
            headers={
                "Authorization": f"Bearer {token}",
                "Host": "shared.example.test",
                "X-Forwarded-Proto": "https",
            },
        )

    assert response.status_code == 200
    assert response.json()["status"] == "public"
    assert response.json()["public_url"] == "https://shared.example.test"
    assert created.status_code == 200
    assert created.json()["public_url"] == "https://shared.example.test"


def test_collab_tunnel_reports_unavailable_without_cloudflared(monkeypatch) -> None:
    from server import create_app

    monkeypatch.setattr("bionodulo.api.collab_runtime_routes.shutil.which", lambda _: None)
    with TestClient(create_app()) as client:
        token = client.post("/api/auth/token", json={"name": "Owner"}).json()["token"]
        response = client.post(
            "/api/collab/tunnel",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 503
    assert "cloudflared" in response.json()["detail"]


def test_invalid_temporary_collab_invite_is_rejected() -> None:
    from server import create_app

    with TestClient(create_app()) as client:
        token = client.post("/api/auth/token", json={"name": "Guest"}).json()["token"]
        response = client.post(
            "/api/collab/rooms/join",
            json={"workflow_id": f"wf-invalid-{uuid.uuid4().hex}", "invite_token": "missing"},
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 403


def test_workflow_snapshot_publish_contract_replaces_flat_crdt_maps() -> None:
    doc = pycrdt.Doc()
    first = workflow_payload_to_flat_snapshot(
        "wf-room",
        {
            "workflow": {
                "version": "2.0",
                "name": "Genome Assembly",
                "nodes": [{"id": "n1", "type": "input_fastq"}],
                "edges": [{"id": "e1", "from": {"node": "n1"}, "to": {"node": "n2"}}],
                "groups": [],
            }
        },
    )
    second = workflow_payload_to_flat_snapshot(
        "wf-room",
        {
            "workflow": {
                "version": "2.0",
                "name": "Variant Calling",
                "nodes": [{"id": "n2", "type": "input_vcf"}],
                "edges": [],
                "groups": [],
            }
        },
    )

    _replace_flat_snapshot(doc, first)
    _replace_flat_snapshot(doc, second)
    snapshot = extract_flat_snapshot(doc)

    assert snapshot["meta"]["id"] == "wf-room"
    assert snapshot["meta"]["name"] == "Variant Calling"
    assert "n1" not in snapshot["nodes"]
    assert snapshot["nodes"]["n2"]["type"] == "input_vcf"
    assert snapshot["edges"] == {}


@pytest.mark.parametrize(("raw", "expected"), [(" true ", True), ("ON", True), ("0", False), ("", False)])
def test_collaboration_switches_read_their_environment_like_every_flag(
    monkeypatch: pytest.MonkeyPatch, raw: str, expected: bool,
) -> None:
    from starlette.requests import Request

    from bionodulo.api.auth_routes import _anonymous_token_allowed
    from bionodulo.api.collab_dependencies import open_collab_rooms_enabled

    monkeypatch.setenv("BIONODULO_COLLAB_OPEN_ROOMS", raw)
    monkeypatch.setenv("BIONODULO_ALLOW_ANONYMOUS_COLLAB", raw)
    # Editor mode, where only the opt-in lets anyone mint an anonymous token.
    app = SimpleNamespace(state=SimpleNamespace(cloud_settings=SimpleNamespace(editor_mode=True)))
    request = Request({"type": "http", "method": "POST", "path": "/", "headers": [], "query_string": b"", "app": app})

    assert open_collab_rooms_enabled(request) is expected
    assert _anonymous_token_allowed(request) is expected
