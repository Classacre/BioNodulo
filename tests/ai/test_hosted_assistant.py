"""The assistant runs on BioNodulo's hosted model, without leaking the provider,
and a hosted failure never invents a quota window.

The upstream key and the identity of the free services are operational details
that must never reach a desktop build. The local backend therefore talks to our
own cloud proxy, authenticating with the token the signed-in editor already
sends. A person of a paid team may name one of its private models, whose errors
the website words for them.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from bionodulo.ai import hosted
from bionodulo.ai.runtime import TurnError
from bionodulo.api.schemas import AIChatRequest


def test_the_hosted_base_points_at_our_cloud_not_the_vendor() -> None:
    base = hosted.hosted_api_base()

    assert base.startswith("https://cloud.bionodulo.com")
    assert base.endswith("/api/ai/proxy/v1")


def test_the_openai_wire_format_is_the_default() -> None:
    """The OpenAI chat-completions format is the only one the proxy serves; it
    honours our system prompts exactly."""
    assert hosted.HOSTED_PROVIDER == "openai"


def test_the_hosted_model_label_is_neutral() -> None:
    """Without a private model the website decides who answers, so the app asks
    for a neutral label."""
    assert hosted.HOSTED_MODEL == "bionodulo-ai"


def test_the_cloud_host_is_overridable_for_staging(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIONODULO_CLOUD_API_URL", "https://staging.example.com/")

    assert hosted.hosted_api_base() == "https://staging.example.com/api/ai/proxy/v1"


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("Bearer abc.def", "abc.def"),
        ("bearer abc.def", "abc.def"),
        ("Basic abc", None),
        ("", None),
        ("Bearer   ", None),
    ],
)
def test_the_callers_token_is_read_from_the_authorization_header(
    header: str, expected: str | None
) -> None:
    assert hosted.bearer_from_headers({"authorization": header}) == expected


def test_headers_without_a_get_method_are_tolerated() -> None:
    # Defensive: a caller passing something odd must not crash the chat route.
    assert hosted.bearer_from_headers(object()) is None


def test_hosted_mode_can_be_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Self-hosted deployments may refuse to route prompts through our cloud."""
    assert hosted.is_hosted_enabled()
    monkeypatch.setenv("BIONODULO_HOSTED_AI", "0")
    assert not hosted.is_hosted_enabled()


def test_the_unavailable_message_offers_both_ways_forward() -> None:
    reason = hosted.hosted_unavailable_reason()

    assert "sign in" in reason.lower()
    assert "API key" in reason


def test_no_shipped_python_names_the_vendor() -> None:
    """A legacy vendor's domain belongs only in the cloud's environment. A
    grep is the only check that actually holds: a hardcoded fallback would
    otherwise ship silently in the desktop bundle."""
    root = Path(hosted.__file__).resolve().parents[1]
    hits = _shipped_text_matches(root, r"freemodel")

    assert hits == [], f"vendor domain referenced in shipped code: {hits}"


def test_no_shipped_python_embeds_an_upstream_key() -> None:
    root = Path(hosted.__file__).resolve().parents[1]
    hits = _shipped_text_matches(root, r"sk-or-[a-zA-Z0-9-]{32}")

    assert hits == [], f"upstream API key referenced in shipped code: {hits}"


def _shipped_text_matches(root: Path, pattern: str) -> list[str]:
    """Scan the shipped tree on every platform, excluding binary files like grep -I."""
    matches = []
    expression = re.compile(pattern.encode("ascii"))
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"\x00" not in data and expression.search(data):
            matches.append(str(path.relative_to(root)))
    return matches


def test_quota_errors_show_only_an_explicit_future_reset_time() -> None:
    class Boom(Exception):
        pass

    exc = Boom(
        '429 {"error": {"type": "global_quota_exhausted", '
        '"reset_at": "2099-08-13T00:00:00.000Z"}}'
    )

    message = hosted.friendly_hosted_error(exc)

    assert "temporarily rate-limited" in message.lower()
    assert "2099-08-13T00:00:00.000Z" in message
    assert "API key" in message  # offers the bring-your-own-key way forward


def test_generic_429_is_temporary_not_daily_exhaustion() -> None:
    message = hosted.friendly_hosted_error(RuntimeError("429 upstream provider rate limit: secret-model"))
    assert "temporarily rate-limited" in message
    assert "today" not in message.lower()
    assert "00:00 UTC" not in message
    assert "secret-model" not in message


def test_other_hosted_failures_never_leak_upstream_text() -> None:
    raw = "502 bad gateway from https://openrouter.ai/api/v1 for model nvidia/x"

    message = hosted.friendly_hosted_error(Exception(raw))

    assert raw not in message
    assert "openrouter" not in message.lower()
    assert "temporarily unavailable" in message.lower()


def test_legacy_quota_type_without_reset_does_not_invent_one() -> None:
    message = hosted.friendly_hosted_error(RuntimeError('{"type":"global_quota_exhausted"}'))
    assert "temporarily rate-limited" in message
    assert "00:00 UTC" not in message
    assert "today" not in message.lower()


def test_explicit_valid_future_reset_may_be_shown() -> None:
    message = hosted.friendly_hosted_error(RuntimeError(
        '{"type":"global_quota_exhausted","reset_at":"2099-01-01T12:00:00Z"}'
    ))
    assert "2099-01-01T12:00:00Z" in message
    assert "today" not in message.lower()


def test_malformed_reset_is_ignored() -> None:
    message = hosted.friendly_hosted_error(RuntimeError(
        '{"type":"global_quota_exhausted","reset_at":"2099-99-99T12:00:00Z"}'
    ))
    assert "2099-99-99" not in message


def test_site_rate_limit_payload_shows_its_reset_time() -> None:
    # The body the website's AI proxy answers a rate limit with.
    payload = (
        '429 {"error": {"message": "The hosted AI services are currently rate-limited. '
        'A provider reported a reset at 2099-03-04T05:06:07.000Z. You can also add your own provider '
        'API key in the app\'s Settings.", "type": "hosted_rate_limited", '
        '"reset_at": "2099-03-04T05:06:07.000Z"}}'
    )
    message = hosted.friendly_hosted_error(RuntimeError(payload))
    assert "temporarily rate-limited" in message
    assert "reset at 2099-03-04T05:06:07.000Z" in message


def test_site_rate_limit_payload_without_reset_says_try_again() -> None:
    payload = (
        '429 {"error": {"message": "The hosted AI services are currently rate-limited. '
        'Please retry in a few minutes. You can also add your own provider API key in the app\'s Settings.", '
        '"type": "hosted_rate_limited", "reset_at": null}}'
    )
    message = hosted.friendly_hosted_error(RuntimeError(payload))
    assert "temporarily rate-limited" in message
    assert "try again shortly" in message
    assert "reset at" not in message


def test_past_reset_time_is_not_shown() -> None:
    message = hosted.friendly_hosted_error(RuntimeError(
        '{"error": {"type": "hosted_rate_limited", "reset_at": "2001-01-01T00:00:00Z"}}'
    ))
    assert "2001-01-01" not in message


PRIVATE_ERROR = (
    "Private AI: the credits of your team do not cover this question. Buy credits under Billing, "
    "choose the other model, or start a new chat."
)


@pytest.mark.parametrize(
    "raised",
    [
        # What str() of LiteLLM's errors holds, measured with 1.88: an answer with an error status...
        f"LLM provider error: litellm.APIError: APIError: OpenAIException - {PRIVATE_ERROR}",
        f"LLM provider error: litellm.RateLimitError: RateLimitError: OpenAIException - {PRIVATE_ERROR}",
        # ... and an error event in a running stream, where the message comes twice.
        f"litellm.MidStreamFallbackError: litellm.APIConnectionError: APIConnectionError: OpenAIException - {PRIVATE_ERROR} "
        f"Original exception: APIConnectionError: litellm.APIConnectionError: APIConnectionError: OpenAIException - {PRIVATE_ERROR}",
        f"The model stream reported an error. {PRIVATE_ERROR}",
        f"{PRIVATE_ERROR}\nReceived Model Group=secret-model",
    ],
    ids=["refused", "busy", "in-stream", "own-reading", "more-lines"],
)
def test_an_error_of_private_ai_reaches_the_person_as_the_website_wrote_it(raised: str) -> None:
    assert hosted.friendly_hosted_error(RuntimeError(raised)) == PRIVATE_ERROR


def test_an_error_of_private_ai_is_one_line_of_bounded_length() -> None:
    message = hosted.friendly_hosted_error(RuntimeError("x - Private AI: " + "long " * 1000 + "\nsecond line"))
    assert message.startswith("Private AI: long long")
    assert len(message) <= 500
    assert "\n" not in message


@pytest.mark.parametrize("raised", ["Private AI: ", "Private AI:  \n ", "private AI failed at openrouter.ai"])
def test_words_that_are_no_error_of_private_ai_are_not_passed_on(raised: str) -> None:
    message = hosted.friendly_hosted_error(RuntimeError(raised))
    assert "temporarily unavailable" in message
    assert "openrouter" not in message


@pytest.mark.parametrize("field", ["assistant_model", "team_id"])
@pytest.mark.parametrize("value", ["", "two words", "a/b", "a\n", "x" * 200, "gpt-4.1", "https://example.org/v1", "a\r\nX-Other: 1"])
def test_a_model_or_team_of_another_shape_is_refused(field: str, value: str) -> None:
    if (field, value) == ("team_id", "gpt-4.1"):
        value = "team.1"
    with pytest.raises(ValidationError):
        AIChatRequest(message="hi", **{field: value})  # type: ignore[arg-type]


PRIVATE_REQUEST = {
    "message": "hello", "assistant_model": "bionodulo-private-claude-opus", "team_id": "4c2b6d4e-6f1f-4c53-9a55-0c8f1f0f7a11",
}
SIGNED_IN = {"Authorization": "Bearer person-token"}

Asked = Callable[..., dict[str, Any]]


@pytest.fixture
def ask_local(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Asked]:
    """Asks the app on a person's own computer, and gives what the chat was started with."""
    from bionodulo.api import ai_routes
    from server import create_app

    for name in ("BIONODULO_EDITOR_MODE", "BIONODULO_ACCOUNT_URL", "BIONODULO_CLOUD_API_URL", "LITELLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    started: list[dict[str, Any]] = []

    async def record(**kwargs: Any) -> None:
        started.append(kwargs)

    monkeypatch.setattr(ai_routes, "chat_with_tools", record)
    with TestClient(create_app()) as client:

        def ask(body: dict[str, Any], settings: dict[str, Any] | None = None) -> dict[str, Any]:
            if settings:
                assert client.post("/api/settings", json={"settings": settings}).status_code == 200
            assert client.post("/api/ai/chat/stream", json=body, headers=SIGNED_IN).status_code == 200
            return started.pop()

        yield ask


def test_the_hosted_assistant_is_asked_for_the_chosen_model_in_the_persons_team(ask_local: Asked) -> None:
    started = ask_local({**PRIVATE_REQUEST, "provider": "anthropic", "model": "untrusted-model"})
    assert (started["provider"], started["model"]) == (hosted.HOSTED_PROVIDER, "bionodulo-private-claude-opus")
    assert started["api_key"] == "person-token"
    # An address that a website from before private AI does not know, so that it cannot answer with a free service.
    assert started["api_base"] == "https://cloud.bionodulo.com/api/ai/proxy/private/v1"
    assert started["extra_headers"] == {"X-Team-Id": PRIVATE_REQUEST["team_id"]}


def test_without_a_choice_the_website_decides(ask_local: Asked) -> None:
    started = ask_local({"message": "hello"})
    assert (started["model"], started["extra_headers"]) == (hosted.HOSTED_MODEL, {})
    assert started["api_base"] == "https://cloud.bionodulo.com/api/ai/proxy/v1"


@pytest.mark.parametrize(
    "settings",
    [
        {"bionodulo.llm.apiKey": "made-up-own-key", "bionodulo.llm.model": "own-model"},
        {"bionodulo.llm.baseUrl": "http://localhost:11434/v1", "bionodulo.llm.provider": "custom", "bionodulo.llm.model": "own-model"},
        {"bionodulo.llm.provider": "litellm", "bionodulo.llm.model": "own-model"},
    ],
    ids=["key", "address", "litellm"],
)
def test_a_provider_of_ones_own_wins_and_is_told_neither_model_nor_team(ask_local: Asked, settings: dict[str, Any]) -> None:
    started = ask_local(PRIVATE_REQUEST, settings)
    assert started["model"] == "own-model"
    assert started["api_base"] != hosted.hosted_api_base()
    assert started["api_key"] != "person-token"
    assert started["extra_headers"] == {}


class Refused(Exception):
    def __init__(self, text: str, status_code: int) -> None:
        super().__init__(text)
        self.status_code = status_code


def _raised(text: str, status: int) -> RuntimeError:
    """An error of LiteLLM as the assistant raises it on."""
    try:
        try:
            raise Refused(text, status)
        except Refused as exc:
            raise RuntimeError(f"LLM provider error: {exc}") from exc
    except RuntimeError as raised:
        return raised


def test_a_website_that_does_not_know_the_private_address_sent_nothing_on() -> None:
    missing = _raised("litellm.NotFoundError: NotFoundError: OpenAIException - <html>Not found</html>", 404)
    private = "bionodulo-private-claude-opus"
    assert hosted.friendly_hosted_error(missing, private) == (
        "Private AI: the website cannot answer it at the moment. Nothing was sent to another service.")
    # What the website itself says comes first, and another status or model says nothing about the address.
    assert hosted.friendly_hosted_error(_raised(f"NotFoundError - {PRIVATE_ERROR}", 404), private) == PRIVATE_ERROR
    for error, model in ((_raised("bad gateway", 502), private), (missing, hosted.HOSTED_MODEL)):
        assert "temporarily unavailable" in hosted.friendly_hosted_error(error, model)


@pytest.mark.parametrize(
    ("model", "base", "raised", "shown"),
    [
        ("bionodulo-private-claude-opus", None, RuntimeError(f"x - {PRIVATE_ERROR}"), PRIVATE_ERROR),
        (hosted.HOSTED_MODEL, None, RuntimeError("secret-model is down"), "temporarily unavailable"),
        ("bionodulo-private-claude-opus", None, RuntimeError("secret-model is down"), "temporarily unavailable"),
        ("bionodulo-private-claude-opus", None, TurnError("Private AI: the answer was empty."), "Private AI: the answer was empty."),
        (hosted.HOSTED_MODEL, None, TurnError("The answer was empty."), "The answer was empty."),
        ("own-model", "http://localhost:11434/v1", TurnError("The answer was empty."), "The answer was empty."),
        ("own-model", "http://localhost:11434/v1", RuntimeError("model is missing"), "AI error: model is missing"),
    ],
)
def test_the_chat_shows_our_own_words_and_hides_those_of_a_hosted_provider(
    model: str, base: str | None, raised: Exception, shown: str,
) -> None:
    from bionodulo.api.ai_routes import _chat_error

    said = _chat_error(raised, model, base or hosted.hosted_api_base(model))
    assert shown in said
    assert "secret-model" not in said
