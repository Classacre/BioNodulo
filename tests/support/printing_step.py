"""A step that prints its password, and the keys the application gives it, in the ways programs do."""

from __future__ import annotations

import base64
import gzip
import json
import os
import shlex
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote, quote_plus

from bionodulo.execution.checkpoints import CheckpointManifest
from bionodulo.execution.queue import RunQueue
from tests.support.builtin_registry import builtin_node_class
from tests.support.executor_doubles import StubRegistry

PASSWORD = "it's $a \"1111\"-bbbb"
"""Typed into the step."""
PARAMETER = "cccc-2222-cccc"
"""Given to the run as a parameter, which the step names."""
STORED_KEY = "dddd-3333-dddd"
"""Stored in the application's settings (api_secrets)."""
VARIABLE_KEY = "eeee-4444-eeee"
"""In a variable of the application's environment."""
VARIABLE = "PRINTING_STEP_API_KEY"
SECRETS = (PASSWORD, PARAMETER, STORED_KEY, VARIABLE_KEY)


def ways_to_print(secret: str) -> Iterator[str]:
    """The lines a program may write: the nine ways that say too little for the rules, base64 and percent signs."""
    yield f"{{ name: 'API_KEY', value: {json.dumps(secret)} }}"
    yield f"{{name=API_KEY, value={secret}}}"
    yield f"EnvVar(name='API_KEY', value={secret!r}) [('API_KEY', {secret!r})]"
    yield f"password:\n{secret} and more"
    yield 'Cookie: a=b{"name":"API_KEY","value":' + json.dumps(secret) + "}"
    yield f"{{1: 'a', 'name': 'API_KEY', 'value': {secret!r}}} {{u'name': u'API_KEY', u'value': u{secret!r}}}"
    yield '{\n  "name": "API_KEY", // the key\n  "value": ' + json.dumps(secret) + "\n}"
    yield '{"name": "API_KEY",\x1b[32m "value": ' + json.dumps(secret) + "}"
    yield repr(json.dumps({"password": 'a"b', "name": "API_KEY", "value": secret}))
    yield f'start\n{{"credentials": {{"seq":"AC",\n"user2":{json.dumps(secret)}}}}}'
    yield f"{{'password': {secret.encode()!r}}} SecretStr({secret!r})"
    yield base64.b64encode(f"ada:{secret}".encode()).decode()
    yield f"GET /x?a={quote(secret, safe='')}&b={quote_plus(secret)}"
    yield f"+ tool {shlex.quote(secret)}"
    yield f"wrapped {secret[:6]}\n    {secret[6:]}"
    yield f"plain {secret} end"


def shows(text: str) -> list[str]:
    """The secrets that *text* shows, in one of these ways or in another: by a part of their own letters."""
    plain = "".join(character for character in text if character.isalnum())
    return [
        secret for secret in SECRETS
        if any(part in text for part in (secret, secret[-9:], base64.b64encode(f"ada:{secret}".encode()).decode()))
        or "".join(filter(str.isalnum, secret))[-8:] in plain
    ]


class PrintingStep:
    """Prints everything it knows, then fails with a message that is cut in the middle of the password."""

    NODE_ID = "printing_step"
    RETURN_NAMES = ("done",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        texts = ("STRING", {"default": ""})
        return {"required": {"password": texts, "token": texts}, "optional": {"note": texts}, "hidden": {}}

    async def run(self, context: Any = None, password: str = "", token: str = "", note: str = "", **_: Any) -> Any:
        keys = (password, token, context.resolve_secret("tool_key"), os.environ[VARIABLE])
        lines = [f"note is {note}", *(line for key in keys for line in ways_to_print(key)), "done"]
        context.node_dir.mkdir(parents=True, exist_ok=True)
        (context.node_dir / "stdout.log").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        (context.node_dir / "stderr.log").write_text(f"refused {password}\n", encoding="utf-8", newline="\n")
        raise RuntimeError(self.reason(password, token))

    def reason(self, password: str, token: str) -> str:
        return ("x" * 440 + f" refused {token} and {password}")[:475]


class RefusedStep(PrintingStep):
    """The same with a short message, which the step around it repeats whole."""

    NODE_ID = "refused_step"

    def reason(self, password: str, token: str) -> str:
        return f"refused {token} and {password} by host"


class HandingOnStep(PrintingStep):
    """Finishes, and hands its password and its token on to the next step."""

    NODE_ID = "handing_on_step"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("text",)

    async def run(self, password: str = "", token: str = "", **_: Any) -> Any:
        return (f"reached {token} and {password} by host",)


class QuotingStep:
    """Fails, and quotes what it was given."""

    NODE_ID = "quoting_step"
    RETURN_NAMES = ("done",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"text": ("STRING", {"default": ""})}, "optional": {}, "hidden": {}}

    async def run(self, text: str = "", **_: Any) -> Any:
        raise RuntimeError(f"no use for {text}")


REGISTRY = StubRegistry({
    "printing_step": PrintingStep, "refused_step": RefusedStep,
    "handing_on_step": HandingOnStep, "quoting_step": QuotingStep,
    **{name: builtin_node_class(name) for name in ("sub_workflow", "foreach", "checkpoint")},
})


def workflow(**params: Any) -> dict[str, Any]:
    """A workflow of this one step, whose second password is a parameter of the run."""
    return {
        "id": "wf-printing", "name": "Printing", "edges": [],
        "parameters": [{"name": "db_password", "type": "STRING"}],
        "nodes": [{"id": "say", "type": "printing_step", "params": {
            "password": PASSWORD, "token": "{{ db_password }}", "note": "reads.fastq.gz", **params}}],
    }


OPTIONS = {"parameters": {"db_password": PARAMETER}}


NESTED = {
    "a step": ["r2_sub_call"],
    "a step inside a step": ["r2_sub_a_sub", "r2_sub_a_sub_sub_call"],
    "a loop": ["r2_sub_call", "r2_sub_call-run2"],
    "a subgraph": ["r2_sub_call"],
}
"""Where a Sub-Workflow step can stand, and the inner runs that it starts there when the run is ``r2``."""


def nested_workflow(folder: Path, where: str) -> dict[str, Any]:
    """A workflow that runs another one from *folder*: the password is typed into that one, the parameter given to this."""
    inner = workflow()
    inner["nodes"][0]["type"] = "refused_step"

    def call(name: str, called: dict[str, Any], step_id: str = "call") -> dict[str, Any]:
        (folder / name).write_text(json.dumps(called), encoding="utf-8")
        return {"id": step_id, "type": "sub_workflow", "params": {
            "workflow_path": str(folder / name), "inputs": '{"db_password": "{{ db_password }}"}'}}

    outer: dict[str, Any] = {**workflow(), "id": "wf-outer", "name": "Outer", "nodes": [call("inner.json", inner)]}
    if where == "a step inside a step":
        outer["nodes"] = [call("between.json", {**outer, "id": "wf-between"}, "a_sub")]
    elif where == "a loop":
        loop = {"id": "loop", "type": "foreach", "params": {"items": [60, 61], "stop_on_error": False}}
        outer["nodes"].insert(0, loop)
        outer["edges"] = [
            {"source_node": "loop", "source_output": "iteration", "target_node": "call", "target_input": "timeout_seconds"},
            {"source_node": "call", "source_output": "outputs", "target_node": "loop", "target_input": "body_result"},
        ]
    elif where == "a subgraph":
        outer["nodes"] = [{"id": "group", "type": "subgraph", "params": {"workflow": {"nodes": outer["nodes"], "edges": []}}}]
    return outer


RESUMED = ("a changed password", "a retry", "a start after a start")
"""How a run can come to start from the checkpoint of an earlier run that knew other passwords."""


async def run_from_a_checkpoint(queue: RunQueue, folder: Path, how: str) -> str:
    """The id of a run that fails on what an earlier run printed: its own steps were never given PASSWORD or PARAMETER."""
    steps = [
        {"id": "say", "type": "handing_on_step", "params": {"password": PASSWORD, "token": "{{ db_password }}"}},
        {"id": "keep", "type": "checkpoint", "params": {}}, {"id": "keep_on", "type": "checkpoint", "params": {}},
        {"id": "use", "type": "quoting_step", "params": {}},
    ]
    outer = {**workflow(), "nodes": steps, "edges": [
        {"source_node": "say", "source_output": "text", "target_node": "keep", "target_input": "input"},
        {"source_node": "keep", "source_output": "passthrough", "target_node": "keep_on", "target_input": "input"},
        {"source_node": "keep_on", "source_output": "passthrough", "target_node": "use", "target_input": "text"},
    ]}
    if how == "a retry":
        # The password is typed into a workflow that the first step runs. The new run does not run that step again.
        (folder / "inner.json").write_text(json.dumps({**workflow(), "nodes": steps[:1]}), encoding="utf-8")
        steps[0] = {"id": "say", "type": "sub_workflow", "params": {
            "workflow_path": str(folder / "inner.json"), "inputs": json.dumps({"db_password": PARAMETER})}}
        outer["edges"][0]["source_output"] = "outputs"
    await queue.submit(outer, run_id="r3", options=OPTIONS)
    await queue.drain()
    if how == "a retry":
        run_id = await queue.retry("r3")
        await queue.drain()
        return run_id
    # The checkpoint as an older version saved it. A newer one says what it was made from, and the engine refuses
    # it once a setting before it is another one. What an older one holds is handed on all the same.
    saved = Path(CheckpointManifest(folder).resolve(run_id="r3", node_id="keep")["checkpoint_path"])
    held = json.loads(gzip.decompress(saved.read_bytes()))
    del held["made_from"]
    saved.write_bytes(gzip.compress(json.dumps(held).encode("utf-8")))
    say = {**steps[0], "params": {"password": "ffff-5555-ffff", "token": "{{ db_password }}"}}
    changed = {**outer, "nodes": [say, *steps[1:]]}
    starts = [("r3", "keep", "r4"), ("r4", "keep_on", "r5")]
    for earlier, checkpoint, run_id in starts if how == "a start after a start" else starts[:1]:
        await queue.submit(changed, run_id=run_id, options={
            "parameters": {"db_password": "gggg-6666-gggg"},
            "resume_checkpoint": CheckpointManifest(folder).resolve(run_id=earlier, node_id=checkpoint)})
        await queue.drain()
    return run_id
