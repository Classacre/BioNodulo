from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.nodes.registry import NodeRegistry
from tests.support.builtin_registry import builtin_node_class


def test_http_request_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    assert info["http_request"]["display_name"] == "HTTP Request"
    assert info["http_request"]["category"] == "api"
    assert info["http_request"]["output_name"] == ["response_body", "metadata"]
    assert "cache_ttl" in info["http_request"]["input"]["optional"]
    assert "rate_limit_per_second" in info["http_request"]["input"]["optional"]


def test_http_request_exposes_conditional_input_visibility_metadata(builtin_registry: NodeRegistry) -> None:
    optional = builtin_registry.object_info()["http_request"]["input"]["optional"]

    assert optional["body"][1]["displayOptions"] == {
        "show": {"body_format": ["json", "text", "form"]},
    }
    assert optional["bearer_token"][1]["displayOptions"] == {
        "show": {"auth_mode": ["bearer"]},
    }
    assert optional["username"][1]["displayOptions"] == {
        "show": {"auth_mode": ["basic"]},
    }
    assert optional["password"][1]["displayOptions"] == {
        "show": {"auth_mode": ["basic"]},
    }


@pytest.mark.asyncio
async def test_http_request_posts_json_and_writes_response_outputs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    node_class = builtin_node_class("http_request")
    module = importlib.import_module(node_class.__module__)
    calls: list[dict[str, Any]] = []

    class FakeResponse:
        status_code = 201
        headers = {"content-type": "application/json", "x-request-id": "req-1"}
        text = '{"ok": true, "id": "TP53"}'
        url = "https://api.example.test/genes?species=human"

    async def fake_request(**kwargs: Any) -> FakeResponse:
        calls.append(kwargs)
        return FakeResponse()

    monkeypatch.setattr(module, "_request", fake_request)
    context = SimpleNamespace(
        node_dir=tmp_path,
        resolve_secret=lambda key: "secret-token" if key == "http_bearer_token" else None,
    )

    result = await node_class().run(
        url="https://api.example.test/genes",
        method="POST",
        query_params='{"species": "human"}',
        headers='{"X-Trace": "abc"}',
        body_format="json",
        body='{"gene": "TP53"}',
        auth_mode="bearer",
        bearer_token="credential://http_bearer_token",
        output_name="gene-response",
        context=context,
    )

    body_path = Path(result["outputs"]["response_body"])
    metadata = result["outputs"]["metadata"]

    assert body_path.name == "gene-response.json"
    assert body_path.read_text(encoding="utf-8") == '{"ok": true, "id": "TP53"}'
    assert metadata == {
        "status_code": 201,
        "url": "https://api.example.test/genes?species=human",
        "content_type": "application/json",
        "headers": {"content-type": "application/json", "x-request-id": "req-1"},
        "response_body": str(body_path),
        "json": {"ok": True, "id": "TP53"},
    }
    assert calls == [
        {
            "method": "POST",
            "url": "https://api.example.test/genes",
            "params": {"species": "human"},
            "headers": {
                "User-Agent": "BioNodulo/2.0 (workflow node; generic HTTP)",
                "X-Trace": "abc",
                "Authorization": "Bearer secret-token",
            },
            "json_body": {"gene": "TP53"},
            "data": None,
            "timeout": 30.0,
            "follow_redirects": True,
            "retries": 1,
        }
    ]


@pytest.mark.asyncio
async def test_http_request_resolves_bearer_token_credential_reference(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    node_class = builtin_node_class("http_request")
    module = importlib.import_module(node_class.__module__)
    calls: list[dict[str, Any]] = []

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "text/plain"}
        text = "ok"
        url = "https://api.example.test/resource"

    async def fake_request(**kwargs: Any) -> FakeResponse:
        calls.append(kwargs)
        return FakeResponse()

    monkeypatch.setattr(module, "_request", fake_request)
    context = SimpleNamespace(
        node_dir=tmp_path,
        resolve_secret=lambda key: "resolved-token" if key == "http_prod_token" else None,
    )

    result = await node_class().run(
        url="https://api.example.test/resource",
        method="GET",
        auth_mode="bearer",
        bearer_token="credential://http_prod_token",
        context=context,
    )

    assert Path(result["outputs"]["response_body"]).read_text(encoding="utf-8") == "ok"
    assert calls[0]["headers"]["Authorization"] == "Bearer resolved-token"
    assert "credential://http_prod_token" not in json.dumps(calls, sort_keys=True)


@pytest.mark.asyncio
async def test_http_request_passes_cache_and_rate_limit_options_to_shared_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    node_class = builtin_node_class("http_request")
    module = importlib.import_module(node_class.__module__)
    calls: list[dict[str, Any]] = []

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            calls.append({"init": kwargs})

        async def request(self, *args: Any, **kwargs: Any) -> Any:
            calls.append({"request": {"args": args, "kwargs": kwargs}})
            return SimpleNamespace(
                status_code=200,
                headers={"content-type": "text/plain"},
                text="ok",
                url="https://api.example.test/resource",
                raise_for_status=lambda: None,
            )

    monkeypatch.setattr(module, "APIHttpClient", FakeClient)

    response = await module._request(
        method="GET",
        url="https://api.example.test/resource",
        params={"gene": "TP53"},
        headers={"User-Agent": "test"},
        json_body=None,
        data=None,
        timeout=10,
        follow_redirects=False,
        retries=4,
        cache_ttl=60,
        rate_limit_per_second=2,
    )

    assert response.text == "ok"
    assert calls[0]["init"]["cache"] is module.HTTP_API_CACHE
    assert calls[0]["init"]["rate_limiter"] is not None
    assert calls[1] == {
        "request": {
            "args": ("GET", "https://api.example.test/resource"),
            "kwargs": {
                "params": {"gene": "TP53"},
                "headers": {"User-Agent": "test"},
                "json": None,
                "data": None,
                "timeout": 10,
                "follow_redirects": False,
                "retries": 4,
                "retry_delay": 1.0,
                "cache_ttl": 60,
            },
        }
    }


@pytest.mark.asyncio
async def test_http_request_reuses_cache_and_parses_redirect_boolean_strictly(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    node_class = builtin_node_class("http_request")
    module = importlib.import_module(node_class.__module__)
    calls: list[dict[str, Any]] = []

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "text/plain"}
        content = b"ok"
        text = "ok"
        url = "https://api.example.test/resource"

    async def fake_request(**kwargs: Any) -> FakeResponse:
        calls.append(kwargs)
        return FakeResponse()

    monkeypatch.setattr(module, "_request", fake_request)
    await node_class().run(
        url="https://api.example.test/resource",
        method="GET",
        follow_redirects="false",
        context=SimpleNamespace(node_dir=tmp_path),
    )

    assert calls[0]["follow_redirects"] is False
    assert node_class.VALIDATE_INPUTS(
        {"url": "https://api.example.test/resource", "follow_redirects": "sometimes"}
    ) == "follow_redirects must be a boolean"
    assert node_class.VALIDATE_INPUTS(
        {"url": "https://api.example.test/resource", "body_format": "invalid", "body": ""}
    ) == "Unsupported body_format: invalid"


@pytest.mark.asyncio
async def test_http_request_redacts_credentials_from_metadata_url(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    node_class = builtin_node_class("http_request")
    module = importlib.import_module(node_class.__module__)

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}
        content = b'{"ok": true}'
        text = '{"ok": true}'
        url = "https://user:password@example.test/data?gene=TP53&api_key=secret&access_token=token"

        @staticmethod
        def json() -> dict[str, bool]:
            return {"ok": True}

    async def fake_request(**_kwargs: Any) -> FakeResponse:
        return FakeResponse()

    monkeypatch.setattr(module, "_request", fake_request)
    result = await node_class().run(
        url="https://example.test/data",
        method="GET",
        context=SimpleNamespace(node_dir=tmp_path),
    )

    metadata_url = result["outputs"]["metadata"]["url"]
    assert metadata_url == (
        "https://[REDACTED]@example.test/data?"
        "gene=TP53&api_key=%5BREDACTED%5D&access_token=%5BREDACTED%5D"
    )
    assert "password" not in metadata_url
    assert "secret" not in metadata_url
    assert "token=token" not in metadata_url


async def _sent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **inputs: Any) -> dict[str, Any]:
    """What the node hands to its request, for these inputs."""
    node_class = builtin_node_class("http_request")
    module = importlib.import_module(node_class.__module__)
    calls: list[dict[str, Any]] = []

    async def fake_request(**kwargs: Any) -> Any:
        calls.append(kwargs)
        return SimpleNamespace(status_code=200, headers={}, content=b"ok", text="ok", url=kwargs["url"])

    monkeypatch.setattr(module, "_request", fake_request)
    await node_class().run(context=SimpleNamespace(node_dir=tmp_path), **inputs)
    return calls[0]


@pytest.mark.asyncio
async def test_http_request_adds_query_params_to_the_query_of_the_url(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sent = await _sent(
        monkeypatch,
        tmp_path,
        url="https://api.example.test/search?q=brca1&format=json",
        query_params='{"format": "tsv", "size": 5}',
    )

    assert sent["url"] == "https://api.example.test/search?q=brca1&format=tsv&size=5"
    assert sent["params"] == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "once"), [("POST", True), ("PATCH", True), ("GET", False), ("PUT", False)])
async def test_http_request_sends_a_change_that_must_not_repeat_once(
    method: str, once: bool, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sent = await _sent(monkeypatch, tmp_path, url="https://api.example.test/genes", method=method)

    assert (sent.get("retries") == 1) is once


@pytest.mark.asyncio
async def test_http_request_steps_share_the_rate_limit_of_a_host(monkeypatch: pytest.MonkeyPatch) -> None:
    module = importlib.import_module(builtin_node_class("http_request").__module__)
    limiters: list[Any] = []

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            limiters.append(kwargs["rate_limiter"])

        async def request(self, *_args: Any, **_kwargs: Any) -> None:
            return None

    monkeypatch.setattr(module, "APIHttpClient", FakeClient)
    for url in ("https://a.example.test/1", "https://a.example.test/2", "https://b.example.test/1"):
        await module._request(
            method="GET", url=url, params={}, headers={}, json_body=None, data=None,
            timeout=10, follow_redirects=True, rate_limit_per_second=2,
        )

    assert limiters[0] is limiters[1]
    assert limiters[2] is not limiters[0]


def test_http_request_keeps_the_limiters_of_the_hosts_called_last(monkeypatch: pytest.MonkeyPatch) -> None:
    """A loop over many addresses must not keep a limiter for each of them as long as the app runs."""
    module = importlib.import_module(builtin_node_class("http_request").__module__)
    monkeypatch.setattr(module, "HTTP_RATE_LIMITERS", type(module.HTTP_RATE_LIMITERS)())
    room = module.MAX_HTTP_RATE_LIMITERS
    assert 0 < room <= 10_000

    def limiter(host: int) -> Any:
        return module._rate_limiter(f"https://host-{host}.example.test/x", 2.0)

    limiters = [limiter(host) for host in range(room)]
    assert len(set(map(id, limiters))) == len(module.HTTP_RATE_LIMITERS) == room
    # The first host is called again, so the second is now the one used longest ago.
    assert limiter(0) is limiters[0]
    newest = limiter(room)

    assert len(module.HTTP_RATE_LIMITERS) == room
    assert limiter(room) is newest
    assert limiter(0) is limiters[0]
    assert limiter(2) is limiters[2]
    assert limiter(1) is not limiters[1]

    for host in range(room, 3 * room):
        limiter(host)
        assert len(module.HTTP_RATE_LIMITERS) == room
        assert limiter(0) is limiters[0]
