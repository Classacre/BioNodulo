"""Cancellable assistant turn driver, independent of model and tool adapters.

Only observable events are published. Provider reasoning is never inferred or
manufactured. Tool execution is sequential because graph edits share a draft.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4


@dataclass
class ChatStep:
    type: str
    content: str = ""
    name: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    result: dict[str, Any] = field(default_factory=dict)
    workflow: dict[str, Any] | None = None
    description: str = ""
    id: str = ""
    status: str = ""
    duration_ms: int | None = None


@dataclass
class ChatResponse:
    steps: list[ChatStep]
    reply: str = ""
    proposed_workflow: dict[str, Any] | None = None
    proposed_description: str = ""


@dataclass
class ModelTurn:
    content: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


def tool_failed(result: dict[str, Any]) -> bool:
    """Adapters may wrap a domain failure in a successful transport envelope."""
    inner = result.get("result")
    return bool(result.get("error")) or result.get("status") in {"error", "failed"} or (
        isinstance(inner, dict) and (
            bool(inner.get("error")) or inner.get("status") in {"error", "failed", "cancelled"}
        )
    )


class TurnError(RuntimeError):
    """A failure in words of our own, for the person: shown as they are, unlike what a provider says."""


# A turn that runs out of steps or time has not failed: what it built is kept,
# and the next message can go on from there.
UNFINISHED = "unfinished"  # The status of its reply.
OUT_OF_ROUNDS = "This is not finished: I have taken as many steps as one message allows."
OUT_OF_TIME = "This is not finished: I have taken as long as one message allows."
APPLY_AND_GO_ON = 'Apply the changes I have made so far, then write "go on" and I continue from there.'
GO_ON = 'Write "go on" and I continue.'


async def run_turn(
    *,
    messages: list[dict[str, Any]],
    model: Callable[[list[dict[str, Any]], Callable[[str], None]], Awaitable[ModelTurn]],
    execute: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]],
    allowed_tools: set[str],
    truncate: Callable[[str], str],
    for_model: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
    on_step: Callable[[ChatStep], Awaitable[None] | None] | None = None,
    max_rounds: int = 30,
    model_timeout: float = 90,
    tool_timeout: float = 45,
    request_timeout: float = 240,
) -> ChatResponse:
    """Drive one assistant turn.

    ``for_model`` gives what the model reads of a tool's answer (secrets
    masked); the steps and the proposed workflow keep the answer itself.
    ``on_step`` receives every step as it happens. For a settled step it may
    return an awaitable, which is awaited before the turn goes on; live
    ``reply_delta`` text is delivered without waiting. It may take a proposal
    back by setting its ``workflow`` to None.

    Out of rounds or time the turn ends with what it built so far and a reply
    that says how to go on. ``TimeoutError`` is raised only when nothing had
    come of it yet. Before any other error is raised, what was built is proposed.
    """
    response = ChatResponse(steps=[])
    failures: dict[str, int] = {}
    used_ids: set[str] = set()
    #: What the model has written of an answer that is not settled yet.
    written: list[str] = []

    async def emit(step: ChatStep) -> None:
        response.steps.append(step)
        if on_step:
            delivered = on_step(step)
            if inspect.isawaitable(delivered):
                await delivered

    def emit_delta(text: str, model_id: str) -> None:
        written.append(text)
        if on_step:
            on_step(ChatStep(type="reply_delta", content=text, id=model_id))

    async def propose() -> bool:
        """Whether there is something to apply."""
        if response.proposed_workflow is None:
            return False
        step = ChatStep(type="propose_changes", workflow=response.proposed_workflow,
                        description=response.proposed_description)
        await emit(step)
        return step.workflow is not None

    async def end_unfinished(why: str) -> ChatResponse:
        how = APPLY_AND_GO_ON if await propose() else GO_ON
        response.reply = "\n\n".join(part for part in ("".join(written).strip(), f"{why} {how}") if part)
        await emit(ChatStep(type="reply", content=response.reply, status=UNFINISHED))
        return response

    try:
        async with asyncio.timeout(request_timeout):
            for round_index in range(max_rounds + 1):
                model_id = f"model_{round_index}_{uuid4().hex[:8]}"
                await emit(ChatStep(type="status", content="Waiting for AI response…", id=model_id, status="running"))
                turn = await asyncio.wait_for(
                    model(messages, lambda text: emit_delta(text, model_id)),
                    timeout=model_timeout,
                )
                written.clear()
                if not turn.tool_calls:
                    if not turn.content.strip():
                        raise TurnError("The answer was empty. Please try again.")
                    response.reply = turn.content.strip()
                    await propose()
                    await emit(ChatStep(type="reply", content=response.reply, id=model_id, status="completed"))
                    return response

                if turn.content.strip():
                    await emit(ChatStep(type="commentary", content=turn.content.strip(), id=model_id))
                if round_index == max_rounds:
                    return await end_unfinished(OUT_OF_ROUNDS)

                # Complete all tool-result envelopes before the next model request.
                calls = []
                for call in turn.tool_calls:
                    call = dict(call)
                    call_id = str(call.get("id") or "")
                    if not call_id or call_id in used_ids:
                        call_id = f"call_{uuid4().hex}"
                    call["id"] = call_id
                    used_ids.add(call_id)
                    calls.append(call)
                messages.append({"role": "assistant", "content": turn.content, "tool_calls": [
                    {"id": call["id"], "type": "function", "function": {
                        "name": call["name"], "arguments": json.dumps(call.get("arguments", {}), default=str),
                    }} for call in calls
                ]})

                for call in calls:
                    name, args, call_id = call["name"], call.get("arguments", {}), call["id"]
                    await emit(ChatStep(type="tool_call", name=name, arguments=args, id=call_id, status="running"))
                    started = time.monotonic()
                    result: dict[str, Any]
                    if name not in allowed_tools:
                        result = {"status": "error", "error": "This tool is not available in this session."}
                    elif call.get("parse_error"):
                        result = {"status": "error", "error": call["parse_error"]}
                    else:
                        try:
                            result = await asyncio.wait_for(execute(name, args), timeout=tool_timeout)
                        except TimeoutError:
                            result = {"status": "error", "error": f"Tool {name} timed out. Its result is unconfirmed."}
                        except Exception:
                            result = {"status": "error", "error": f"Tool {name} failed. Review its inputs and try again."}
                    failed = tool_failed(result)
                    await emit(ChatStep(type="tool_result", name=name, result=result, id=call_id,
                                        status="error" if failed else "completed",
                                        duration_ms=round((time.monotonic() - started) * 1000)))
                    payload = result.get("result")
                    workflow = payload.get("workflow") if isinstance(payload, dict) else None
                    if not failed and result.get("mutates") is True and isinstance(workflow, dict):
                        response.proposed_workflow = workflow
                        response.proposed_description = "Review and apply the workflow changes drafted by the assistant."
                    read = for_model(name, result) if for_model else result
                    messages.append({"role": "tool", "tool_call_id": call_id, "name": name,
                                     "content": truncate(json.dumps(read, default=str))})
                    fingerprint = name + json.dumps(args, sort_keys=True, default=str)
                    failures[fingerprint] = failures.get(fingerprint, 0) + 1 if failed else 0
                    if failures[fingerprint] >= 3:
                        await propose()
                        await emit(ChatStep(type="error", content=f"Stopped after the same {name} call failed three times. Review the tool errors before retrying.", status="error"))
                        return response
    except TimeoutError:
        if not written and not any(step.type == "tool_result" for step in response.steps):
            raise
        return await end_unfinished(OUT_OF_TIME)
    except Exception:
        await propose()
        raise
    return response
