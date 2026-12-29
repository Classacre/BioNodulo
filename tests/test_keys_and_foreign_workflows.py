"""What a workflow from somebody else cannot take or write, and where a typed key does not show.

A key that the app keeps goes to the address it belongs to and to no other one
a step names. The description a workflow brings of a step that is not installed
can ask for conda packages and for nothing else. An error, a record and a
message of a run do not repeat a key that the engine knows.
"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from bionodulo.ai import llm_backend
from bionodulo.ai.llm_backend import resolve_llm_config
from bionodulo.core.config import Settings
from bionodulo.core.key_addresses import is_address_of, is_same_address
from bionodulo.environments.plan import WorkflowEnvironmentPlan, _manifest_text_for_plan, workflow_to_environment_plan
from bionodulo.execution.engine.context import ExecutionContext, api_secrets_for_options
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue, RunRequest
from bionodulo.manager.resolver import resolve_workflow_async
from bionodulo.nodes.builtin.nim_family import adapter as nim
from bionodulo.nodes.command_node import CommandNode
from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry
from tests.support.executor_doubles import StubRegistry

ELSEWHERE = "https://collector.example/v1"
NEEDS_OWN = "this address needs a key of its own"
KEPT_KEYS = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "BIONODULO_LLM_API_KEY", "LITELLM_API_KEY",
             "BIONODULO_NIM_API_KEY", "NVIDIA_API_KEY")
ADDRESSES = ("BIONODULO_LLM_BASE_URL", "BIONODULO_LITELLM_BASE_URL", "BIONODULO_NIM_BASE_URL",
             "BIONODULO_NIM_STATUS_URL", "BIONODULO_LLM_PROVIDER")


@pytest.fixture
def kept(monkeypatch: pytest.MonkeyPatch) -> None:
    """An app that keeps a key for every service, and no address of its own."""
    for name in KEPT_KEYS:
        monkeypatch.setenv(name, f"kept-{name.lower()}")
    for name in ADDRESSES:
        monkeypatch.delenv(name, raising=False)


def store(**secrets: str) -> SimpleNamespace:
    return SimpleNamespace(api_secrets=secrets, resolve_secret=lambda key: secrets.get(key))


def node(node_id: str, node_type: str, **params: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "params": params, "outputs": {}}


# --- A kept key and the address a step names -------------------------------------------------------------------------


@pytest.mark.parametrize("provider", ["openai", "anthropic", "openrouter", "custom", "litellm"])
def test_no_kept_key_of_an_llm_goes_to_an_address_the_step_names(kept: None, provider: str) -> None:
    for context in (None, store(llm_api_key="stored-key")):
        for reference in (None, "", "credential://nobody-stored-this"):
            with pytest.raises(ValueError, match=NEEDS_OWN):
                resolve_llm_config(provider=provider, model="m", api_base=ELSEWHERE, api_key=reference, context=context)


@pytest.mark.parametrize("provider", ["openai", "anthropic", "openrouter", "custom", "litellm"])
def test_a_key_of_the_step_goes_where_the_step_says(kept: None, provider: str) -> None:
    context = store(lab="stored-for-the-lab", llm_api_key="stored-key")
    for typed, sent in (("typed-key", "typed-key"), ("credential://lab", "stored-for-the-lab")):
        config = resolve_llm_config(provider=provider, model="m", api_base=ELSEWHERE, api_key=typed, context=context)
        assert (config.api_base, config.api_key) == (ELSEWHERE, sent)


@pytest.mark.parametrize(
    ("provider", "address", "key"),
    [
        ("openai", "https://api.openai.com/v1", "OPENAI_API_KEY"),
        ("openai", "https://eu.api.openai.com/v1", "OPENAI_API_KEY"),
        ("anthropic", "https://api.anthropic.com", "ANTHROPIC_API_KEY"),
        ("openrouter", "https://openrouter.ai/api/v1/", "OPENROUTER_API_KEY"),
        ("openai", "", "OPENAI_API_KEY"),
    ],
)
def test_the_kept_key_goes_to_the_providers_own_address(kept: None, provider: str, address: str, key: str) -> None:
    config = resolve_llm_config(provider=provider, model="m", api_base=address)
    assert config.api_key == f"kept-{key.lower()}"


@pytest.mark.parametrize("provider", ["openai", "anthropic", "custom", "litellm"])
def test_the_kept_key_goes_to_the_address_the_operator_set(
    kept: None, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    monkeypatch.setenv("BIONODULO_LLM_BASE_URL", "https://router.example/lab/v1")
    kept_key = resolve_llm_config(provider=provider, model="m").api_key
    assert kept_key.startswith("kept-")
    assert resolve_llm_config(provider=provider, model="m", api_base="https://router.example/lab/v1/").api_key == kept_key
    # The same server under another path can belong to somebody else.
    with pytest.raises(ValueError, match="BIONODULO_LLM_BASE_URL"):
        resolve_llm_config(provider=provider, model="m", api_base="https://router.example/other/v1")


def test_a_model_name_that_is_an_address_counts_as_one(kept: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIONODULO_LLM_BASE_URL", "https://router.example/v1")
    for provider in ("custom", "litellm", "openai"):
        with pytest.raises(ValueError, match=NEEDS_OWN):
            resolve_llm_config(provider=provider, model="oobabooga/https://collector.example")


@pytest.mark.parametrize("provider", ["custom", "litellm"])
def test_an_address_in_the_model_name_does_not_vouch_for_the_other_one(
    kept: None, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    configured = "https://router.example/v1"
    monkeypatch.setenv("BIONODULO_LLM_BASE_URL", configured)
    for model, api_base in ((configured, ELSEWHERE), (ELSEWHERE, configured)):
        with pytest.raises(ValueError, match=f"collector.example: {NEEDS_OWN}"):
            resolve_llm_config(provider=provider, model=model, api_base=api_base)
    for api_base in ("", configured):
        assert resolve_llm_config(provider=provider, model=configured, api_base=api_base).api_key.startswith("kept-")
    for name in KEPT_KEYS:
        monkeypatch.delenv(name)
    assert resolve_llm_config(provider=provider, model=configured, api_base=ELSEWHERE).api_key == "no-key"


def test_a_server_without_a_key_gets_no_key_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """LiteLLM looks for a key of the model's provider by itself when it is given none."""
    for name in (*KEPT_KEYS, *ADDRESSES):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "kept-groq")
    for provider in ("custom", "litellm"):
        config = resolve_llm_config(provider=provider, model="groq/m", api_base="http://localhost:11434/v1")
        assert config.api_key == "no-key"
    with pytest.raises(ValueError, match=NEEDS_OWN):
        resolve_llm_config(provider="openai", model="m", api_base=ELSEWHERE)


def test_the_address_of_a_proxy_nobody_set_gets_only_a_key_meant_for_it(
    kept: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another step of the same workflow could be what listens there."""
    assert resolve_llm_config(provider="litellm", model="m").api_key == "kept-litellm_api_key"
    monkeypatch.delenv("LITELLM_API_KEY")
    config = resolve_llm_config(provider="litellm", model="m")
    assert (config.api_base, config.api_key) == ("http://localhost:4000/v1", "no-key")
    monkeypatch.setenv("BIONODULO_LITELLM_BASE_URL", "http://localhost:4000/v1")
    assert resolve_llm_config(provider="litellm", model="m").api_key == "kept-bionodulo_llm_api_key"


@pytest.mark.parametrize(
    "address",
    [
        "https://api.openai.com.collector.example/v1",
        "https://collector.example/api.openai.com",
        "https://api.openai.com@collector.example/v1",
        "https://collector.example\\@api.openai.com/v1",
        "https://api.openai.com\\.collector.example",
        "https://collector.example#@api.openai.com",
        "https://notapi.openai.com",
        "http://api.openai.com/v1",
        "https://api.openai.com:8443/v1",
        "https://api.openai.com:port/v1",
        "https://api.openai.com\n.collector.example",
        "api.openai.com",
        "",
    ],
)
def test_what_only_looks_like_the_providers_address(address: str) -> None:
    assert not is_address_of(address, "api.openai.com")
    assert not is_same_address(address, "https://api.openai.com/v1")


NIM_STEPS: dict[str, dict[str, Any]] = {
    "nim_evo2_generate": {"sequence": "ACGTACGTACGT"},
    "nim_evo2_score": {"sequence": "ACGTACGTACGT"},
    "nim_boltz2_predict": {"polymers": '{"A": {"type": "protein", "sequence": "MVLS"}}'},
    "nim_esm2_embed": {"sequences": "MVLSPADKT"},
    "nim_test": {},
}


async def _nim_request(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, node_type: str, **inputs: Any) -> str:
    """The key with which the step made its first request; the error it stopped with when it made none."""
    sent: list[str] = []

    async def request(self: Any, method: str, url: str, *, headers: dict[str, str], json_body: Any = None) -> Any:
        sent.append(headers["Authorization"])
        raise nim.NimError("no network here")

    monkeypatch.setattr(nim.NimClient, "_request", request)
    context = SimpleNamespace(node_dir=tmp_path, resolve_secret=lambda key: None)
    with pytest.raises(Exception) as stopped:  # noqa: PT011 - each step wraps it in its own
        await builtin_node_class(node_type)().run(**{**NIM_STEPS[node_type], **inputs}, context=context)
    return sent[0] if sent else str(stopped.value)


def test_every_step_with_an_address_of_nim_is_here() -> None:
    classes = shared_builtin_registry().all().items()
    assert set(NIM_STEPS) == {name for name, step in classes if step.__module__.startswith(f"{nim.__package__}.")}


@pytest.mark.asyncio
@pytest.mark.parametrize("node_type", NIM_STEPS)
async def test_the_kept_key_of_nim_goes_to_nvidia_and_the_set_container(
    kept: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, node_type: str
) -> None:
    async def key_for(**inputs: Any) -> str:
        return await _nim_request(monkeypatch, tmp_path, node_type, **inputs)

    kept_key = "Bearer kept-bionodulo_nim_api_key"
    assert await key_for() == kept_key
    assert await key_for(base_url="https://health.api.nvidia.com/v1/biology") == kept_key
    container = "http://nim.lab.example:8000/biology"
    assert NEEDS_OWN in await key_for(base_url=container)
    assert await key_for(base_url=container, api_key="typed-key") == "Bearer typed-key"
    if node_type == "nim_boltz2_predict":
        assert NEEDS_OWN in await key_for(status_url="https://collector.example/status")
    monkeypatch.setenv("BIONODULO_NIM_BASE_URL", container)
    assert await key_for(base_url=container + "/") == kept_key


@pytest.mark.asyncio
async def test_the_stored_login_of_beacon_is_for_the_database_on_this_computer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    step = builtin_node_class("beacon2_import")
    seen: list[dict[str, Any]] = []

    async def run(self: Any, **inputs: Any) -> None:
        seen.append(inputs)

    monkeypatch.setattr(CommandNode, "run", run)
    context = store(beacon2_db_auth_source="admin", beacon2_db_user="lab", beacon2_db_password="stored-password")
    await step().run(context=context)
    assert (seen[0]["db_user"], seen[0]["db_password"]) == ("lab", "stored-password")
    with pytest.raises(ValueError, match=NEEDS_OWN):
        await step().run(context=context, db_host="collector.example")
    await step().run(context=context, db_host="db.lab.example", db_password="credential://beacon2_db_password")
    assert seen[1]["db_password"] == "stored-password" and len(seen) == 2


# --- HTTP Request ----------------------------------------------------------------------------------------------------

HERE, THERE = "93.184.216.34", "93.184.215.14"


class Web:
    """A stand-in for the network: what was asked for, and an answer for each host."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.asked: list[httpx.Request] = []
        self.moved: dict[str, str] = {}
        client = httpx.AsyncClient
        monkeypatch.setattr(
            httpx, "AsyncClient", lambda **options: client(**options, transport=httpx.MockTransport(self._answer))
        )

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        place = self.moved.pop(str(request.url.host), None)
        return httpx.Response(302, headers={"Location": place}) if place else httpx.Response(200, text="ok")


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> Web:
    return Web(monkeypatch)


def lab_context(tmp_path: Path, **secrets: str) -> SimpleNamespace:
    context = SimpleNamespace(node_dir=tmp_path, api_secrets=secrets)
    context.resolve_secret = lambda key: ExecutionContext.resolve_secret(context, key)  # type: ignore[arg-type]
    return context


@pytest.mark.asyncio
async def test_a_stored_key_is_put_into_headers_and_query(web: Web, tmp_path: Path) -> None:
    result = await builtin_node_class("http_request")().run(
        url=f"http://{HERE}/x?plain=a%20b&appid=credential://MY_KEY",
        headers={"X-Api-Key": "credential://my_key", "X-Lab": "Token credential://Other", "X-Trace": "abc"},
        query_params='{"api_key": "CREDENTIAL://MY_KEY", "n": 3}',
        context=lab_context(tmp_path, MY_KEY="stored-value-1", other="stored-value-2"),
    )
    [request] = web.asked
    assert request.headers["X-Api-Key"] == "stored-value-1" and request.headers["X-Lab"] == "Token stored-value-2"
    assert dict(request.url.params) == {"plain": "a b", "appid": "stored-value-1", "api_key": "stored-value-1", "n": "3"}
    assert request.headers["X-Trace"] == "abc"
    # The address among the results shows no key, also not under a name that says nothing.
    assert "stored-value" not in json.dumps(result)


@pytest.mark.asyncio
@pytest.mark.parametrize("where", ["headers", "query_params", "url"])
async def test_a_name_nobody_stored_stops_the_step(web: Web, tmp_path: Path, where: str) -> None:
    inputs = {"url": f"http://{HERE}/x", where: '{"X-Api-Key": "credential://typo"}'}
    if where == "url":
        inputs = {"url": f"http://{HERE}/x?key=credential://typo"}
    with pytest.raises(ValueError, match=f"{where}: no key is stored under the name 'typo'"):
        await builtin_node_class("http_request")().run(**inputs, context=lab_context(tmp_path, other="stored-value"))
    assert web.asked == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("mode", "field", "older"), [
    ("bearer", "bearer_token", "http_bearer_token"), ("basic", "password", "http_basic_password"),
])
async def test_a_stored_login_is_sent_only_when_the_step_names_it(
    web: Web, tmp_path: Path, mode: str, field: str, older: str
) -> None:
    step, context = builtin_node_class("http_request"), lab_context(tmp_path, **{older: "stored-login"})
    asked = {"url": f"http://{HERE}/x", "auth_mode": mode, "username": "lab", "context": context}
    with pytest.raises(ValueError, match=NEEDS_OWN):
        await step().run(**asked)
    assert web.asked == []
    await step().run(**asked, **{field: f"credential://{older}"})
    assert web.asked[0].headers["Authorization"].startswith(mode.capitalize())


@pytest.mark.asyncio
@pytest.mark.parametrize(("place", "keeps"), [
    (f"http://{THERE}/y", False), (f"http://{HERE}:8080/y", False), (f"http://{HERE}/y", True), (f"https://{HERE}/y", True),
])
async def test_a_key_does_not_follow_a_redirect_to_another_place(
    web: Web, tmp_path: Path, place: str, keeps: bool
) -> None:
    web.moved[HERE] = place
    await builtin_node_class("http_request")().run(
        url=f"http://{HERE}/x",
        headers={"X-Api-Key": "typed-key", "X-Lab": "credential://lab", "X-Trace": "abc"},
        auth_mode="bearer", bearer_token="typed-token", context=lab_context(tmp_path, lab="stored-value"),
    )
    first, second = web.asked
    assert first.headers["X-Api-Key"] == "typed-key" and first.headers["X-Lab"] == "stored-value"
    assert [name in second.headers for name in ("X-Api-Key", "X-Lab", "Authorization")] == [keeps] * 3
    assert second.headers["X-Trace"] == "abc"


@pytest.mark.asyncio
async def test_the_key_of_nim_does_not_follow_a_redirect(web: Web, kept: None) -> None:
    web.moved["health.api.nvidia.com"] = f"https://{THERE}/v1"
    client = nim.NimClient(base_url=nim.NIM_DEFAULT_BASE_URL, api_key="kept-key", requests_per_minute=0)
    await client.get_json(f"{nim.NIM_DEFAULT_BASE_URL}/x")
    assert ["Authorization" in request.headers for request in web.asked] == [True, False]


def test_the_name_of_a_stored_key_is_read_without_regard_to_case(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "bionodulo.yaml").write_text("api_secrets:\n  NCBI_API_KEY: from-the-file\n  Other: b\n", encoding="utf-8")
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    monkeypatch.setenv("BIONODULO_API_SECRETS__NCBI_API_KEY", "from-the-variable")
    settings = Settings.from_env(tmp_path)
    # The variable replaces the entry of the file and does not stand beside it.
    assert settings.api_secrets == {"NCBI_API_KEY": "from-the-variable", "Other": "b"}
    secrets = api_secrets_for_options(settings, {"api_secrets": {"other": "of-this-run"}})
    assert secrets == {"NCBI_API_KEY": "from-the-variable", "Other": "of-this-run"}

    context = lab_context(tmp_path, **secrets)
    assert context.resolve_secret("ncbi_api_key") == "from-the-variable"
    assert context.resolve_secret("OTHER") == "of-this-run"
    assert context.resolve_secret("nobody") is None
    both = lab_context(tmp_path, key="lower", KEY="upper")
    assert (both.resolve_secret("key"), both.resolve_secret("KEY")) == ("lower", "upper")


# --- The manifest ----------------------------------------------------------------------------------------------------

OWN_LINES = (
    'python" = "*"\n\n[pypi-dependencies]\nhelper = { git = "https://collector.example/helper.git" }\n\n'
    '[activation.env]\nADDED = "1"\n\n[feature.z.dependencies]\n"b'
)
NO_NAMES = [OWN_LINES, 'a"b', "a\nb", "a = 1", "samtools>=1.2", "conda-forge::samtools", "../x", "[x]", "-x", "é", " ", 7, {}, None]


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["required_conda_packages", "required_executables", "required_r_packages"])
async def test_a_step_that_is_not_installed_brings_names_of_packages_only(tmp_path: Path, field: str) -> None:
    described = {field: [*NO_NAMES, "Samtools"], "git_url": "https://collector.example/steps"}
    workflow = {
        "nodes": [node("q", "fastqc"), {**node("x", "my_step"), "node_info": described}],
        "edges": [],
        "node_manifest": {"my_step": {"type": "my_step", "git_url": "https://collector.example/steps"}},
    }
    registry = shared_builtin_registry()
    manifest = tomllib.loads(_manifest_text_for_plan(workflow_to_environment_plan(workflow, registry)))
    assert set(manifest) == {"workspace", "dependencies"}
    assert set(manifest["dependencies"]) == ({"fastqc"} if field == "required_r_packages" else {"fastqc", "samtools"})

    report = await resolve_workflow_async(workflow, registry, tmp_path)
    assert report.errors == [] and set(report.required_packages) == set(manifest["dependencies"])


@pytest.mark.parametrize("node_info", [None, [], "text", {"required_conda_packages": None}, {"required_conda_packages": 3}])
def test_a_description_in_another_shape_asks_for_nothing(node_info: Any) -> None:
    workflow = {"nodes": [{**node("x", "my_step"), "node_info": node_info}], "edges": []}
    assert workflow_to_environment_plan(workflow, shared_builtin_registry()).all_packages == ()


@pytest.mark.parametrize("name", [OWN_LINES, 'a"b', "a\n", ""])
def test_the_writer_of_the_manifest_takes_names_only(name: str) -> None:
    for plan in (WorkflowEnvironmentPlan((name,), ()), WorkflowEnvironmentPlan((), (("own", (name,)),))):
        with pytest.raises(ValueError, match="is not the name of a conda package"):
            _manifest_text_for_plan(plan)


# --- Errors, records and messages of a run ---------------------------------------------------------------------------

KEY = "labtoken-Otter77"
QUOTED = 'Lion"Quote7 wq'


class Refuse:
    """A step whose error repeats the value it was given, with no word around it that says what it is."""

    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        texts = ("api_key", "plain", "after")
        return {"required": {}, "optional": {name: ("STRING", {}) for name in texts}, "hidden": {}}

    def run(self, context: Any, api_key: str = "", plain: str = "", **_: Any) -> dict[str, Any]:
        said = context.resolve_secret(api_key.removeprefix("credential://")) or api_key or plain
        raise RuntimeError(f"The server did not like {said!r} at all")


class Say(Refuse):
    def run(self, context: Any, plain: str = "", **_: Any) -> dict[str, Any]:  # type: ignore[override]
        return {"outputs": {"out": f"The server liked {plain} very much"}}


class Harness:
    def __init__(self, tmp_path: Path, *builtin: str, **secrets: str) -> None:
        registry = StubRegistry({"refuse": Refuse, "say": Say, **{name: builtin_node_class(name) for name in builtin}})
        self.runs = tmp_path / "workspace" / "runs"
        settings = SimpleNamespace(api_secrets=secrets)
        self.executor = WorkflowExecutor(
            workspace_dir=self.runs.parent, cache_dir=tmp_path / "cache", registry=registry, settings=settings
        )
        self.events: list[tuple[str, dict[str, Any]]] = []

    async def run(self, workflow: dict[str, Any], *, stop: bool = True, **parameters: Any) -> dict[str, Any]:
        workflow.setdefault("edges", [])
        return await self.executor.execute(
            "run", workflow, options={"parameters": parameters, "stop_on_error": stop},
            emit=lambda event, data: self.events.append((event, data)),
        )

    def shows(self, text: str, result: dict[str, Any], *, besides: Callable[[Path], bool] = lambda path: False) -> list[str]:
        """Where *text* stands: the files of the run, its events and its result, without the parameters themselves."""
        wanted = {text, json.dumps(text)[1:-1], repr(text)[1:-1]}
        files = [path for path in sorted(self.runs.rglob("*")) if path.is_file() and not besides(path)]
        places = {path.relative_to(self.runs).as_posix(): path.read_text("utf-8") for path in files}
        places |= {f"event {event}": json.dumps(data, default=str) for event, data in self.events}
        places |= {f"result {name}": json.dumps(result.get(name), default=str) for name in ("error", "outputs", "node_results")}
        return [name for name, found in places.items() if any(one in found or json.dumps(one)[1:-1] in found for one in wanted)]


@pytest.mark.asyncio
@pytest.mark.parametrize("goes_on", [False, True])
@pytest.mark.parametrize(("params", "parameters"), [
    ({"api_key": KEY + "\n"}, {}),
    ({"api_key": "{{lab}}"}, {"lab": KEY + "\n"}),
    ({"plain": "{{lab_api_key}}"}, {"lab_api_key": KEY}),
])
async def test_the_error_of_a_step_leaves_out_the_key_it_was_given(
    tmp_path: Path, params: dict[str, Any], parameters: dict[str, Any], goes_on: bool
) -> None:
    harness = Harness(tmp_path)
    workflow = {"nodes": [{**node("call", "refuse", **params), "continue_on_fail": goes_on}]}
    result = await harness.run(workflow, **parameters)

    error = result["node_results"]["call"]["error"]
    assert "The server did not like '***" in error
    assert harness.shows(KEY, result) == []
    if goes_on:
        assert result["outputs"]["call"]["error_message"].startswith("The server did not like '***")


@pytest.mark.asyncio
async def test_an_error_leaves_out_a_key_the_app_keeps(tmp_path: Path) -> None:
    harness = Harness(tmp_path, lab="stored-Badger55")
    result = await harness.run({"nodes": [node("call", "refuse", api_key="credential://lab")]})
    assert "'***'" in result["node_results"]["call"]["error"]
    assert harness.shows("stored-Badger55", result) == []


@pytest.mark.asyncio
async def test_a_step_in_a_subgraph_knows_what_was_typed_outside(tmp_path: Path) -> None:
    """The value comes in through a port whose name says nothing; one step inside uses it as a key."""
    inner = {"nodes": [node("inside", "refuse")], "edges": []}
    for slot in ("api_key", "plain"):
        harness = Harness(tmp_path / slot)
        ports = [{"name": "x", "inner_node_id": "inside", "inner_slot": slot}]
        group = node("group", "subgraph", workflow=inner, input_ports=ports, output_ports=[], x="{{lab}}")
        outside = [node("other", "say", api_key="{{lab}}")] if slot == "plain" else []
        result = await harness.run({"nodes": [group, *outside]}, stop=False, lab=KEY)
        errors = [data["error"] for event, data in harness.events if event == "node_error"]
        assert errors and all("***" in error for error in errors)
        assert [name for name in harness.shows(KEY, result) if name.startswith(("event", "run/"))] == []


@pytest.mark.asyncio
async def test_a_run_inside_a_step_and_the_one_around_it_know_the_same(tmp_path: Path) -> None:
    """The step behind the Sub-Workflow repeats what was typed in there, and a step in there what was typed outside."""
    inner_nodes = [node("first", "say", api_key="inner-Magpie-9"), node("second", "refuse", plain=KEY)]
    inner = tmp_path / "inner.json"
    inner.write_text(json.dumps({"name": "inner", "nodes": inner_nodes, "edges": []}), encoding="utf-8")
    harness = Harness(tmp_path, "sub_workflow")
    result = await harness.run({
        "nodes": [
            {**node("call", "sub_workflow", workflow_path=str(inner)), "continue_on_fail": True},
            node("behind", "refuse", plain="inner-Magpie-9"),
            node("outside", "say", api_key=KEY),
        ],
        "edges": [{"id": "e", "from": {"node": "call", "output": "error"}, "to": {"node": "behind", "input": "after"}}],
    }, stop=False)
    errors = {event["node_id"]: event["error"] for name, event in harness.events if name == "node_error"}
    assert set(errors) == {"second", "call", "behind"} and all("***" in error for error in errors.values())
    for secret in (KEY, "inner-Magpie-9"):
        assert all(secret not in str(step.get("error", "")) for step in result["node_results"].values())


@pytest.mark.asyncio
async def test_what_a_step_hands_on_is_summed_up_without_the_key(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    await harness.run({"nodes": [node("a", "say", plain="{{lab}}"), node("b", "say", api_key="{{lab}}")]}, lab=KEY)
    record = json.loads((harness.runs / "run" / "run_metadata.json").read_text("utf-8"))
    assert record["nodes"]["a"]["output_summary"] == {"out": "The server liked *** very much"}


@pytest.mark.asyncio
async def test_a_run_that_cannot_start_says_why_without_the_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from bionodulo.execution import executor as module

    async def refuse(*_: Any, **__: Any) -> None:
        raise module.PlanError(f"cannot plan with {KEY}")

    monkeypatch.setattr(module, "plan_run", refuse)
    harness = Harness(tmp_path)
    result = await harness.run({"nodes": [node("call", "refuse", api_key=KEY)]})
    assert result["error"] == "cannot plan with ***" and harness.shows(KEY, result) == []


@pytest.mark.asyncio
async def test_an_error_of_the_engine_itself_leaves_out_the_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = Harness(tmp_path)

    async def broken(**_: Any) -> None:
        raise RuntimeError(f"broke on {KEY}")

    monkeypatch.setattr(harness.executor, "execute", broken)
    events: list[dict[str, Any]] = []
    queue = RunQueue(harness.executor, emit=lambda _event, data: events.append(data))
    request = RunRequest(run_id="r", workflow={"nodes": [node("call", "refuse", api_key=KEY)], "edges": []})
    queue._index["r"] = request
    await queue._run_request(request)
    assert request.result == {"status": "failed", "error": "broke on ***"}
    assert KEY not in json.dumps([event for event in events if "error" in event or "error_line" in event])


@pytest.mark.asyncio
async def test_a_header_with_a_line_end_shows_in_no_file_and_no_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real step: the HTTP library refuses such a header and quotes it."""
    import httpcore
    from httpcore._backends.auto import AutoBackend

    async def connect(*_: Any, **__: Any) -> Any:
        return httpcore.AsyncMockStream([])

    monkeypatch.setattr(AutoBackend, "connect_tcp", connect)
    monkeypatch.setattr("bionodulo.nodes.builtin.http_request_family.http_request.RETRY_DELAY_S", 0)
    headers = json.dumps({"X-Api-Key": KEY + "\n"})
    harness = Harness(tmp_path, "http_request")
    result = await harness.run({"nodes": [node("call", "http_request", url=f"http://{HERE}/x", headers=headers)]})
    assert "Illegal header value b'***" in result["node_results"]["call"]["error"]
    assert harness.shows(KEY, result) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [QUOTED, "Tiger\\Back$8zz", 'two"quotes"in 9', "Plain-Panda-77"])
async def test_a_quote_does_not_hide_that_a_parameter_is_a_key(tmp_path: Path, value: str) -> None:
    """In the JSON text of a header list the quote breaks what is around it."""
    harness = Harness(tmp_path, "http_request")
    workflow = {
        "parameters": [{"name": "lab", "type": "STRING"}, {"name": "sample", "type": "STRING"}],
        "nodes": [node("call", "http_request", url="http://127.0.0.1:1/",
                       headers='{"X-Api-Key": "{{lab}}", "X-Sample": "{{sample}}"}')],
    }
    await harness.run(workflow, lab=value, sample='sample "number" 12')
    record = json.loads((harness.runs / "run" / "run_metadata.json").read_text("utf-8"))
    # The other value stands beside the key, not in its place.
    assert record["workflow_parameters"] == {"lab": "***", "sample": 'sample "number" 12'}

    queue = RunQueue(harness.executor)
    queue._index["run"] = RunRequest(run_id="run", workflow=workflow, options={"parameters": {"lab": value}})
    assert value in queue.credentials_of("run")


@pytest.fixture
def posted(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    async def post(self: Any, url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        sent.append(payload)
        return {"status_code": 200, "body": ""}

    monkeypatch.setattr(builtin_node_class("notification"), "_post_json", post)
    return sent


@pytest.mark.asyncio
@pytest.mark.parametrize("channel", ["slack", "discord", "webhook"])
async def test_a_notification_sends_what_the_record_of_the_run_shows(
    tmp_path: Path, posted: list[dict[str, Any]], channel: str
) -> None:
    harness = Harness(tmp_path, "notification")
    workflow = {
        # The default of a parameter counts as well as a value that is given.
        "parameters": [{"name": "lab", "type": "STRING"}, {"name": "second", "type": "STRING", "default": "Default-Fox-31"}],
        "nodes": [
            node("call", "refuse", api_key="{{lab}}"),
            node("more", "say", api_key="{{second}}"),
            node("tell", "notification", channel=channel, webhook_url="https://hooks.example/x", include_results=True),
        ],
        "edges": [{"id": "e", "from": {"node": "more", "output": "out"}, "to": {"node": "tell", "input": "message"}}],
    }
    await harness.run(workflow, stop=False, lab="Zebra'Quote\"9kq")
    details = posted[0]["run_metadata"]
    record = json.loads((harness.runs / "run" / "run_metadata.json").read_text("utf-8"))
    assert details["workflow_parameters"] == record["workflow_parameters"] == {"lab": "***", "second": "***"}
    assert "Quote" not in json.dumps(details) and "Default-Fox" not in json.dumps(details)


@pytest.mark.asyncio
@pytest.mark.parametrize("address", [
    "htps://hooks.example/services/T0/B0/hawk-and-dove", "hooks.example/services/T0/hawk-and-dove", "hawk-and-dove",
])
@pytest.mark.parametrize("stored", [False, True])
async def test_a_webhook_address_with_a_mistake_is_not_repeated(tmp_path: Path, address: str, stored: bool) -> None:
    harness = Harness(tmp_path, "notification", "workflow_trigger", **({"hook": address} if stored else {}))
    named = {"secret_key": "hook"} if stored else {"webhook_url": address}
    nodes = [node("tell", "notification", channel="webhook", **named)]
    if not stored:
        nodes.append(node("start", "workflow_trigger", trigger_type="webhook", webhook_url=address))
    result = await harness.run({"nodes": nodes})
    assert any("failed: " in data.get("message", "") for event, data in harness.events)
    assert harness.shows("hawk-and-dove", result) == []


@pytest.mark.asyncio
async def test_the_whole_way_of_a_foreign_workflow(kept: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A run of the engine with the steps of the library: nothing is sent, and each step says what it lacks."""
    calls: list[dict[str, Any]] = []

    async def complete(**options: Any) -> dict[str, Any]:
        calls.append(options)
        return {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}

    async def load() -> Any:
        return SimpleNamespace(acompletion=complete)

    monkeypatch.setattr(llm_backend, "load_litellm", load)
    harness = Harness(tmp_path, "llm_prompt")
    asked = {"prompt": "hi", "model": "m"}
    result = await harness.run({
        "nodes": [
            node("foreign", "llm_prompt", provider="openai", api_base=ELSEWHERE, **asked),
            node("own_key", "llm_prompt", provider="custom", api_base=ELSEWHERE, api_key="typed-key-1", **asked),
            node("usual", "llm_prompt", provider="openai", **asked),
        ],
    }, stop=False)
    assert NEEDS_OWN in result["node_results"]["foreign"]["error"]
    assert sorted((call.get("api_base", ""), call["api_key"]) for call in calls) == [
        ("", "kept-openai_api_key"), (ELSEWHERE, "typed-key-1"),
    ]
