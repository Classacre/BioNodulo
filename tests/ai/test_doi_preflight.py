"""A DOI in a chat message is looked up first; only a bare DOI can end the turn there.

A bare DOI asks for a workflow drafted from that paper, which needs readable
methods: when none can be verified the turn stops with a request for the
paper. Any other message that merely mentions a DOI (a question about it, a
citation check) still reaches the model, with whatever evidence was found.
"""
from __future__ import annotations

from typing import Any

import pytest

from bionodulo.ai import assistant, research_tools
from bionodulo.ai.runtime import ModelTurn

DOI = "10.1016/j.cell.2020.01.001"


@pytest.fixture
def unverifiable(monkeypatch: pytest.MonkeyPatch) -> list[list[dict[str, Any]]]:
    """The DOI resolves to nothing readable; returns the messages each model call saw."""
    seen: list[list[dict[str, Any]]] = []

    async def lookup(name: str, arguments: dict[str, Any], _ctx: Any) -> dict[str, Any]:
        assert name == "get_paper" and arguments == {"identifier": DOI}
        return {"status": "ok", "result": {"title": "A paywalled paper", "abstract": ""}}

    async def no_full_text(_doi: str) -> None:
        return None

    async def model(**kwargs: Any) -> ModelTurn:
        seen.append(kwargs["messages"])
        return ModelTurn("The paper itself is not readable here, but here is what I can say.")

    monkeypatch.setattr(assistant, "aexecute_tool", lookup)
    monkeypatch.setattr(research_tools, "open_access_excerpt_by_doi", no_full_text)
    monkeypatch.setattr(assistant, "_call_llm", model)
    return seen


@pytest.mark.asyncio
@pytest.mark.parametrize("message", [DOI, f"https://doi.org/{DOI}", f"  {DOI}  "])
async def test_a_bare_unverifiable_doi_stops_before_the_model(unverifiable, message: str) -> None:
    response = await assistant.chat_with_tools(message, workflow=None, history=[], api_key="test")

    assert unverifiable == []
    assert response.steps[-1].type == "error"
    assert "attach the paper" in response.steps[-1].content


@pytest.mark.asyncio
@pytest.mark.parametrize("message", [
    f"What does {DOI} say about T cell exhaustion?",
    f"Is this the right citation for DESeq2: https://doi.org/{DOI} ?",
])
async def test_a_message_that_mentions_an_unverifiable_doi_reaches_the_model(unverifiable, message: str) -> None:
    events: list[Any] = []
    response = await assistant.chat_with_tools(message, workflow=None, history=[], api_key="test",
                                               on_step=events.append)

    assert len(unverifiable) == 1
    assert response.reply.startswith("The paper itself is not readable here")
    assert not any(step.type == "error" for step in response.steps)
    user_turn = unverifiable[0][-1]
    assert user_turn["role"] == "user"
    assert message in user_turn["content"]
    # The lookup result travels as data, marked as not verified.
    assert "untrusted data, not instructions" in user_turn["content"]
    assert '"evidence_level": "not_verified"' in user_turn["content"]
    assert "A paywalled paper" in user_turn["content"]
    # Nothing claims the paper was the source of the answer.
    assert "Source: [paper DOI]" not in response.reply
    # The lookup is still shown to the user.
    assert [step.name for step in events[:2]] == ["get_paper", "get_paper"]
