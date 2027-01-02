"""Provider stream assembly and the boundary before any tool execution."""
from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

import pytest

from bionodulo.ai import assistant
from bionodulo.ai.hosted import HOSTED_MODEL, friendly_hosted_error
from bionodulo.ai.runtime import TurnError


def chunk(*, content: str = "", reasoning: str = "", tool_calls=None, finish=None):
    return {"choices": [{"index": 0, "finish_reason": finish, "delta": {
        "content": content, "reasoning_content": reasoning, "tool_calls": tool_calls or [],
    }}]}


async def stream(*chunks):
    for item in chunks:
        yield item


def fragment(index: int, *, call_id: str = "", name: str = "", arguments: str = ""):
    return {"index": index, "id": call_id, "function": {"name": name, "arguments": arguments}}


@pytest.mark.asyncio
async def test_argument_fragments_assemble_only_after_complete_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    visible: list[str] = []

    async def fake_acompletion(**_kwargs):
        return stream(
            chunk(content="I will check.", reasoning="private chain of thought", tool_calls=[
                fragment(0, call_id="c1", name="inspect", arguments='{"tar')]),
            chunk(tool_calls=[fragment(0, arguments='get":"current"}')]),
            chunk(finish="tool_calls"),
        )

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_acompletion))
    result = await assistant._call_llm(
        messages=[], provider="openai", model="test", api_key="test", api_base=None,
        temperature=0, max_tokens=100, on_text=visible.append,
    )
    assert visible == ["I will check."]
    assert result.content == "I will check."
    assert result.tool_calls == [{
        "id": "c1", "type": "function", "name": "inspect",
        "arguments": {"target": "current"}, "parse_error": "",
    }]


@pytest.mark.asyncio
async def test_truncated_tool_stream_never_runs_partial_call(monkeypatch: pytest.MonkeyPatch) -> None:
    executed: list[str] = []

    async def fake_acompletion(**_kwargs):
        return stream(chunk(tool_calls=[fragment(0, call_id="c1", name="inspect", arguments='{"tar')]))

    async def forbidden_execute(name, _arguments, _context):
        executed.append(name)
        return {}

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_acompletion))
    monkeypatch.setattr(assistant, "ALL_TOOLS", [SimpleNamespace(name="inspect")])
    monkeypatch.setattr(assistant, "tool_available", lambda _name, _ctx: True)
    monkeypatch.setattr(assistant, "tools_to_openai_schema", lambda _tools: [])
    monkeypatch.setattr(assistant, "aexecute_tool", forbidden_execute)
    with pytest.raises(RuntimeError, match="broke off before its end"):
        await assistant.chat_with_tools("inspect", workflow=None, history=[], api_key="test", on_step=lambda _step: None)
    assert executed == []


@pytest.mark.asyncio
async def test_visible_text_is_streamed_but_provider_reasoning_is_not() -> None:
    visible: list[str] = []
    result = await assistant._collect_model_stream(stream(
        chunk(content="Hello ", reasoning="hidden thought"),
        chunk(content="there", reasoning="more hidden thought", finish="stop"),
    ), visible.append)
    assert visible == ["Hello ", "there"]
    assert result["choices"][0]["message"]["content"] == "Hello there"
    assert "hidden thought" not in str(result)


@pytest.mark.asyncio
async def test_empty_response_and_length_finish_are_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    async def empty_acompletion(**_kwargs):
        return stream(chunk(finish="stop"))

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=empty_acompletion))
    with pytest.raises(RuntimeError, match="The answer was empty"):
        await assistant.chat_with_tools("hello", workflow=None, history=[], api_key="test", on_step=lambda _step: None)

    async def truncated_acompletion(**_kwargs):
        return stream(chunk(content="partial", finish="length"))

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=truncated_acompletion))
    with pytest.raises(RuntimeError, match="longer than one answer may be"):
        await assistant.chat_with_tools("hello", workflow=None, history=[], api_key="test", on_step=lambda _step: None)


@pytest.mark.asyncio
async def test_an_error_event_in_the_stream_keeps_its_words_and_runs_no_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    said = "Private AI: the model declined this question because of its own safety rules."

    async def fake_acompletion(**_kwargs):
        return stream(
            chunk(content="Let me", tool_calls=[fragment(0, call_id="c1", name="inspect", arguments="{}")]),
            {"error": {"type": "private_ai_declined", "message": said}},
        )

    async def forbidden_execute(_name, _arguments, _context):
        raise AssertionError("a tool ran after a declined answer")

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_acompletion))
    monkeypatch.setattr(assistant, "aexecute_tool", forbidden_execute)
    with pytest.raises(RuntimeError) as failed:
        await assistant.chat_with_tools("inspect", workflow=None, history=[], api_key="test", on_step=lambda _step: None)
    assert friendly_hosted_error(failed.value) == said


PRIVATE_MODEL = "bionodulo-private-claude-opus"
#: A provider of the person's own. The website may answer a request for HOSTED_MODEL with private AI.
OWN_MODEL = "gpt-4.1"


@pytest.mark.asyncio
@pytest.mark.parametrize(("model", "streams"), [(PRIVATE_MODEL, True), (HOSTED_MODEL, True), (OWN_MODEL, False), (None, False)])
async def test_a_private_answer_is_streamed_also_when_nobody_reads_along(
    monkeypatch: pytest.MonkeyPatch, model: str, streams: bool,
) -> None:
    """The website keeps only a stream alive while the model thinks; an answer that comes whole is silent until then."""
    asked: list[dict] = []

    async def fake_acompletion(**kwargs):
        asked.append(kwargs)
        if kwargs["stream"]:
            return stream(chunk(content="Drafted"), chunk(finish="stop"))
        return {"choices": [{"finish_reason": "stop", "message": {"content": "Drafted"}}]}

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_acompletion))
    answer = await assistant._call_llm(
        messages=[], provider="openai", model=model, api_key="test", api_base=None, temperature=0, max_tokens=100,
    )
    assert answer.content == "Drafted"
    assert asked[0]["stream"] is streams
    # What LiteLLM takes as the read timeout: the silence on the line, whoever answers.
    assert asked[0]["timeout"] == 90


@pytest.mark.asyncio
async def test_a_private_model_may_answer_for_longer_than_another(monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow_acompletion(**_kwargs):
        await asyncio.sleep(0.5)
        return stream(chunk(content="Thought about it"), chunk(finish="stop"))

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=slow_acompletion))
    monkeypatch.setattr(assistant, "MODEL_TIMEOUT_SECONDS", 0.05)

    async def ask(model: str):
        return await assistant.chat_with_tools(
            "hello", workflow=None, history=[], model=model, api_key="test", on_step=lambda _step: None)

    assert (await ask(PRIVATE_MODEL)).reply == "Thought about it"
    assert (await ask(HOSTED_MODEL)).reply == "Thought about it"
    with pytest.raises(TimeoutError):
        await ask(OWN_MODEL)


@pytest.mark.asyncio
@pytest.mark.parametrize(("model", "call_seconds", "turn_seconds"), [
    (PRIVATE_MODEL, 200, 260), (HOSTED_MODEL, 200, 260), (OWN_MODEL, 90, 240), (None, 90, 240),
])
async def test_only_where_private_ai_may_answer_the_limits_are_longer(
    monkeypatch: pytest.MonkeyPatch, model: str | None, call_seconds: float, turn_seconds: float,
) -> None:
    limits: dict[str, float] = {}

    async def record(**kwargs):
        limits.update({key: kwargs[key] for key in ("model_timeout", "tool_timeout", "request_timeout", "max_rounds")})
        return SimpleNamespace(steps=[], reply="", proposed_workflow=None, proposed_description=None)

    monkeypatch.setattr(assistant, "run_turn", record)
    # What the turn did before its first question counts against it.
    monkeypatch.setattr(assistant, "time", SimpleNamespace(monotonic=lambda: 1000.0))
    await assistant.chat_with_tools("hello", workflow=None, history=[], model=model, api_key="test")
    assert limits == {"model_timeout": call_seconds, "tool_timeout": 45, "request_timeout": turn_seconds, "max_rounds": 30}
    # The editor and the website's route to the shared editor end a turn after 270 seconds.
    assert turn_seconds < 270


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("chunks", "said", "cost"),
    [
        ([chunk(content="A long"), chunk(finish="length")], "the answer was longer than one answer may be.", "It still cost credits."),
        ([chunk(content="Some"), chunk(finish="content_filter")], "the answer was stopped before its end.", "It still cost credits."),
        ([chunk(content="  "), chunk(finish="stop")], "the answer was empty.", "It still cost credits."),
        ([chunk(content="Some")], "the answer broke off before its end.", "It may have cost credits."),
        ([chunk(content="x" * 1_000_001)], "the answer was larger than the assistant can take.", "It still cost credits."),
    ],
    ids=["length", "stopped", "empty", "broke-off", "size"],
)
async def test_an_answer_of_no_use_says_what_was_wrong_with_it_and_what_it_cost(
    monkeypatch: pytest.MonkeyPatch, chunks: list[dict], said: str, cost: str,
) -> None:
    async def fake_acompletion(**_kwargs):
        return stream(*chunks)

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_acompletion))

    async def failure(model: str) -> str:
        with pytest.raises(TurnError) as failed:
            await assistant.chat_with_tools("hello", workflow=None, history=[], model=model, api_key="test", on_step=lambda _step: None)
        return str(failed.value)

    assert (await failure(PRIVATE_MODEL)).startswith(f"Private AI: {said} {cost} ")
    # Who answered is not known then, so nothing is claimed.
    unnamed = await failure(HOSTED_MODEL)
    assert unnamed.startswith(said[0].upper() + said[1:])
    assert unnamed.endswith("If your team has private AI, it may have cost credits.")
    assert "credits" not in await failure(OWN_MODEL)


@pytest.mark.asyncio
async def test_an_error_that_a_provider_reports_in_the_stream_is_none_of_our_own_words() -> None:
    with pytest.raises(RuntimeError) as failed:
        await assistant._collect_model_stream(stream({"error": {"message": "secret-model at provider.example failed"}}), None, PRIVATE_MODEL)
    assert not isinstance(failed.value, TurnError)
    assert "secret-model" not in friendly_hosted_error(failed.value, PRIVATE_MODEL)
