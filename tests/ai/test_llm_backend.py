from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.ai.llm_backend import LLMConfig, call_llm, resolve_llm_config


class ProviderError(Exception):
    """Stands in for a provider exception, which carries the HTTP status."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@pytest.mark.asyncio
async def test_call_llm_retries_provider_errors_then_returns_response(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = 0

    async def fake_completion(**kwargs: Any) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise ProviderError("temporary rate limit", status_code=429)
        return {
            "model": kwargs["model"],
            "choices": [{"message": {"content": "Recovered"}, "finish_reason": "stop"}],
            "usage": {"total_tokens": 9},
        }

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_completion))

    response = await call_llm(
        LLMConfig(provider="mock", model="mock/retry-test"),
        [{"role": "user", "content": "hello"}],
        max_retries=3,
        retry_delay=0,
    )

    assert attempts == 3
    assert response.content == "Recovered"
    assert response.error == ""
    assert response.usage == {"total_tokens": 9}


@pytest.mark.asyncio
async def test_call_llm_returns_error_response_after_provider_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = 0

    async def fake_completion(**kwargs: Any) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        raise ProviderError("provider unavailable", status_code=503)

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_completion))

    response = await call_llm(
        LLMConfig(provider="mock", model="mock/failure-test"),
        [{"role": "user", "content": "hello"}],
        max_retries=2,
        retry_delay=0,
    )

    assert attempts == 2
    assert response.content == ""
    assert response.model == "mock/failure-test"
    assert response.error == "LLM provider error after 2 attempts: provider unavailable"


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [
    ProviderError("invalid api key", status_code=401),
    ProviderError("bad request: unknown parameter", status_code=400),
    ValueError("malformed messages"),
])
async def test_call_llm_does_not_retry_errors_a_retry_cannot_fix(monkeypatch: pytest.MonkeyPatch, error) -> None:
    attempts = 0

    async def fake_completion(**kwargs: Any) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        raise error

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_completion))

    response = await call_llm(LLMConfig(provider="mock", model="mock/x"), [{"role": "user", "content": "hi"}],
                              max_retries=3, retry_delay=0)

    assert attempts == 1
    assert response.error == f"LLM provider error after 1 attempt: {error}"


@pytest.mark.asyncio
async def test_call_llm_retries_timeouts(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = 0

    async def fake_completion(**kwargs: Any) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise TimeoutError("read timed out")
        return {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_completion))

    response = await call_llm(LLMConfig(provider="mock", model="mock/x"), [{"role": "user", "content": "hi"}],
                              max_retries=2, retry_delay=0)

    assert attempts == 2
    assert response.content == "ok"


@pytest.mark.asyncio
async def test_temperature_refusal_drops_it_once_without_using_a_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    async def fake_completion(**kwargs: Any) -> dict[str, Any]:
        seen.append(dict(kwargs))
        if "temperature" in kwargs:
            raise ProviderError("`temperature` is deprecated for this model", status_code=400)
        return {"choices": [{"message": {"content": "answered"}, "finish_reason": "stop"}]}

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_completion))

    # A single attempt still gets its answer: dropping temperature is not a retry.
    response = await call_llm(LLMConfig(provider="mock", model="mock/x", temperature=0.2),
                              [{"role": "user", "content": "hi"}], max_retries=1, retry_delay=0)

    assert response.content == "answered"
    assert ["temperature" in call for call in seen] == [True, False]


@pytest.mark.asyncio
async def test_later_attempts_keep_temperature_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    async def fake_completion(**kwargs: Any) -> dict[str, Any]:
        seen.append(dict(kwargs))
        if "temperature" in kwargs:
            raise ProviderError("temperature is not supported", status_code=400)
        if len(seen) == 2:
            raise ProviderError("overloaded", status_code=529)
        return {"choices": [{"message": {"content": "answered"}, "finish_reason": "stop"}]}

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_completion))

    response = await call_llm(LLMConfig(provider="mock", model="mock/x", temperature=0.2),
                              [{"role": "user", "content": "hi"}], max_retries=2, retry_delay=0)

    assert response.content == "answered"
    assert ["temperature" in call for call in seen] == [True, False, False]


def test_resolve_llm_config_passes_an_absent_temperature_through() -> None:
    assert resolve_llm_config(provider="openai", api_key="k").temperature is None
    assert resolve_llm_config(provider="openai", api_key="k", temperature=0).temperature == 0.0
    assert resolve_llm_config(provider="openai", api_key="k", temperature="0.7").temperature == 0.7


@pytest.mark.asyncio
async def test_an_absent_temperature_is_never_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    async def fake_completion(**kwargs: Any) -> dict[str, Any]:
        seen.append(kwargs)
        return {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_completion))

    await call_llm(resolve_llm_config(provider="litellm", model="m"), [{"role": "user", "content": "hi"}])

    assert "temperature" not in seen[0]


# BIONODULO_LLM_API_KEY is the canonical worker-side key env for custom providers.
def test_custom_provider_prefers_bionodulo_llm_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIONODULO_LLM_API_KEY", "sk-kimi-test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai")
    monkeypatch.setenv("LITELLM_API_KEY", "sk-litellm")

    # The keys of the environment go to the address that is set beside them.
    monkeypatch.setenv("BIONODULO_LLM_BASE_URL", "https://api.kimi.com/coding/v1")

    cfg = resolve_llm_config(provider="custom", api_base="https://api.kimi.com/coding/v1", model="kimi-k3")

    assert cfg.api_key == "sk-kimi-test"


def test_custom_provider_falls_back_to_openai_key(monkeypatch: pytest.MonkeyPatch) -> None:
    # A key the developer's own shell holds must not decide the result.
    monkeypatch.delenv("BIONODULO_LLM_API_KEY", raising=False)
    monkeypatch.delenv("LITELLM_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai")

    monkeypatch.setenv("BIONODULO_LLM_BASE_URL", "https://x.example/v1")

    cfg = resolve_llm_config(provider="custom", api_base="https://x.example/v1")

    assert cfg.api_key == "sk-openai"
