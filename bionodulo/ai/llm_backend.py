"""Shared LLM backend for workflow AI nodes."""
from __future__ import annotations

import asyncio
import importlib
import json
import os
import re
from dataclasses import dataclass, field
from typing import Any

from bionodulo.core.credentials import resolve_secret_value
from bionodulo.core.key_addresses import is_address_of, is_same_address, needs_own_key

# litellm reads these two files from raw.githubusercontent.com while it is
# imported (its model price list) and at the first Anthropic request (the beta
# headers it may send). The copies that ship with the installed version are
# used instead, so the assistant makes no request but the one the person asked
# for. Every import of litellm follows an import of this module, which sets
# them first; a value the person has set stays.
for _name in ("LITELLM_LOCAL_MODEL_COST_MAP", "LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS"):
    os.environ.setdefault(_name, "True")

_PROVIDER_HOSTS = {"openai": "api.openai.com", "anthropic": "api.anthropic.com", "openrouter": "openrouter.ai"}
_LITELLM_DEFAULT_BASE_URL = "http://localhost:4000/v1"
#: Sent when there is no key for an address: without one LiteLLM takes a key of the provider from the environment.
_NO_KEY = "no-key"


@dataclass(frozen=True)
class LLMConfig:
    """Resolved LiteLLM call configuration."""

    provider: str = "openai"
    model: str = "openai/gpt-4.1-mini"
    api_key: str = ""
    api_base: str = ""
    #: ``None`` omits the parameter entirely. Reasoning models reject it --
    #: Claude 4.6+ answers "`temperature` is deprecated for this model" -- so a
    #: fixed default would make those models unusable.
    temperature: float | None = 0.2
    max_tokens: int = 1024
    timeout: float = 60.0


@dataclass
class LLMResponse:
    """Normalized LLM completion response."""

    content: str
    model: str = ""
    usage: dict[str, Any] = field(default_factory=dict)
    finish_reason: str = ""
    error: str = ""
    raw_response: Any = None


def resolve_llm_config(
    *,
    provider: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    api_base: str | None = None,
    temperature: float | int | None = None,
    max_tokens: int | None = None,
    timeout: float | int | None = None,
    context: Any = None,
) -> LLMConfig:
    """Resolve explicit node inputs, workflow secrets, and environment defaults.

    A key that is stored or set in the environment goes to the provider's own
    address and to a configured one. Raises ``ValueError`` when the step names
    another and brings no key for it.
    """
    normalized_provider = (provider or os.environ.get("BIONODULO_LLM_PROVIDER") or "openai").strip().lower()
    model_name = _provider_model_str(normalized_provider, model)
    configured = _configured_addresses(normalized_provider)
    named_api_base = (api_base or "").strip()
    resolved_api_base = named_api_base or next(iter(configured.values()), "")
    if normalized_provider == "litellm" and not resolved_api_base:
        resolved_api_base = _LITELLM_DEFAULT_BASE_URL

    # LiteLLM takes some model names for the address of the model.
    named_addresses = [name for name in (model_name if "://" in model_name else "", named_api_base) if name]
    resolved_api_key = resolve_secret_value(api_key, context) or _kept_api_key(
        normalized_provider, named_addresses, configured, api_key, context
    )

    return LLMConfig(
        provider=normalized_provider,
        model=model_name,
        api_key=resolved_api_key,
        api_base=resolved_api_base,
        temperature=None if temperature is None else float(temperature),
        max_tokens=int(1024 if max_tokens is None else max_tokens),
        timeout=float(60.0 if timeout is None else timeout),
    )


def _configured_addresses(provider: str) -> dict[str, str]:
    """The addresses the operator set for *provider*, by the name of the variable, the first one in use."""
    return {name: value for name in _address_settings(provider) if (value := os.environ.get(name, ""))}


def _address_settings(provider: str) -> tuple[str, ...]:
    return ("BIONODULO_LLM_BASE_URL", *(("BIONODULO_LITELLM_BASE_URL",) if provider == "litellm" else ()))


def _kept_api_key(
    provider: str, named_addresses: list[str], configured: dict[str, str], reference: Any, context: Any
) -> str:
    """The key the app keeps for *provider*, for a step that brings none.

    Every address the step names has to be the provider's own or a configured
    one: which of them LiteLLM calls depends on the model and on its version.
    ``_NO_KEY`` where there is none to send and the server may do without.
    """
    kept = resolve_secret_value(reference, context, "llm_api_key", default=_provider_api_key(provider))
    if not named_addresses:
        if provider == "litellm" and not configured:
            # Nobody set this address, and any step can listen on a port of its own machine: only a key that is meant
            # for a LiteLLM proxy goes there.
            stored = resolve_secret_value("", context, "llm_api_key", default=os.environ.get("LITELLM_API_KEY", ""))
            return stored or _NO_KEY
        return kept
    own_host = _PROVIDER_HOSTS.get(provider, "")
    for named in named_addresses:
        if own_host and is_address_of(named, own_host):
            continue
        if any(is_same_address(named, address) for address in configured.values()):
            continue
        if kept or own_host:
            raise ValueError(needs_own_key(named, *_address_settings(provider)))
        return _NO_KEY
    return kept


def _provider_api_key(provider: str) -> str:
    if provider == "anthropic":
        return os.environ.get("ANTHROPIC_API_KEY", "")
    if provider == "openrouter":
        return os.environ.get("OPENROUTER_API_KEY", "")
    if provider in {"custom", "litellm", "mock"}:
        return (
            os.environ.get("BIONODULO_LLM_API_KEY", "")
            or os.environ.get("LITELLM_API_KEY", "")
            or os.environ.get("OPENAI_API_KEY", "")
        )
    return os.environ.get("OPENAI_API_KEY", "")


def _provider_model_str(provider: str, model: str | None) -> str:
    chosen = (model or "").strip()
    if provider == "anthropic":
        chosen = chosen or "claude-3-5-sonnet-20241022"
        return chosen if chosen.startswith("anthropic/") else f"anthropic/{chosen}"
    if provider == "openrouter":
        chosen = chosen or "openai/gpt-4.1-mini"
        return chosen if chosen.startswith("openrouter/") else f"openrouter/{chosen}"
    if provider == "openai":
        chosen = chosen or "gpt-4.1-mini"
        return chosen if chosen.startswith("openai/") else f"openai/{chosen}"
    return chosen or "gpt-4.1-mini"


async def load_litellm() -> Any:
    """The litellm module, imported in a worker thread.

    Its first import takes several seconds; on the event loop it would stall
    every request the server is handling. Later calls find it imported.
    """
    return await asyncio.to_thread(importlib.import_module, "litellm")


def _is_transient(exc: BaseException) -> bool:
    """Timeouts, rate limits and server errors may pass on a retry; nothing else will."""
    if isinstance(exc, TimeoutError):
        return True
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(status, int):
        return status in (408, 429) or 500 <= status < 600
    return "timeout" in type(exc).__name__.lower()


async def call_llm(
    config: LLMConfig,
    messages: list[dict[str, str]],
    *,
    json_mode: bool = False,
    max_retries: int = 3,
    retry_delay: float = 1.0,
) -> LLMResponse:
    """Call LiteLLM and normalize the response."""
    if not config.api_key and config.provider not in {"custom", "litellm", "mock"}:
        raise ValueError(f"{config.provider} API key is required.")
    litellm = await load_litellm()

    kwargs: dict[str, Any] = {
        "model": config.model,
        "messages": messages,
        "max_tokens": config.max_tokens,
        "timeout": config.timeout,
        "stream": False,
    }
    if config.temperature is not None:
        kwargs["temperature"] = config.temperature
    if config.api_key:
        kwargs["api_key"] = config.api_key
    if config.api_base:
        kwargs["api_base"] = config.api_base
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    async def complete() -> Any:
        try:
            return await litellm.acompletion(**kwargs)
        except Exception as exc:
            # Reasoning models reject `temperature` outright ("deprecated for
            # this model"). Which models do so is the vendor's business and
            # changes without notice, so react to the refusal instead of
            # maintaining a list that silently goes stale. Dropping it is not
            # a retry: it happens once and every later attempt omits it.
            if "temperature" not in str(exc).lower() or "temperature" not in kwargs:
                raise
            kwargs.pop("temperature")
            return await litellm.acompletion(**kwargs)

    attempts = max(1, int(max_retries or 1))
    for attempt in range(attempts):
        try:
            response = await complete()
            break
        except Exception as exc:
            if not _is_transient(exc) or attempt >= attempts - 1:
                tried = f"{attempt + 1} attempt{'s' if attempt else ''}"
                return LLMResponse(
                    content="",
                    model=config.model,
                    error=f"LLM provider error after {tried}: {exc}",
                )
            if retry_delay > 0:
                await asyncio.sleep(float(retry_delay) * (2 ** attempt))

    choices = _obj_get(response, "choices", [])
    if not choices:
        return LLMResponse(content="", model=config.model, raw_response=response)
    choice = choices[0]
    message = _obj_get(choice, "message", {})
    content = _obj_get(message, "content", "") or ""
    if not str(content).strip():
        # LiteLLM implements JSON mode for providers that lack `response_format`
        # (Anthropic among them) by forcing a synthetic tool call, which leaves
        # `content` empty and the payload in the call's arguments. Reading it
        # back is what makes json_mode work on those providers at all -- without
        # this, every structured call looks like the model said nothing.
        for call in _obj_get(message, "tool_calls", []) or []:
            arguments = _obj_get(_obj_get(call, "function", {}), "arguments", "")
            if str(arguments).strip():
                content = arguments
                break
    usage = _obj_get(response, "usage", {}) or {}
    if not isinstance(usage, dict):
        usage = dict(usage) if hasattr(usage, "items") else {}
    return LLMResponse(
        content=str(content),
        model=str(_obj_get(response, "model", config.model) or config.model),
        usage=usage,
        finish_reason=str(_obj_get(choice, "finish_reason", "") or ""),
        raw_response=response,
    )


def render_prompt(template: str, variables: dict[str, Any] | None = None) -> str:
    """Render {{ variable }} placeholders using a simple safe substitution."""
    values = variables or {}

    def replace(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        if key not in values:
            return match.group(0)
        return _stringify_prompt_value(values[key])

    return re.sub(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*\}\}", replace, str(template))


def _stringify_prompt_value(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return "\n".join(_stringify_prompt_value(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True, default=str)
    return str(value)


def _obj_get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)
