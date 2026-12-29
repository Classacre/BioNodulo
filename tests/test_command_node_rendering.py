"""CommandNode: COMMAND template rendering and the blocking work in ``run()``."""
from __future__ import annotations

import asyncio
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution import external_binary
from bionodulo.nodes.command_node import CommandNode, NodeConfigError


def _template(*command: str, inputs: tuple[str, ...] = ()) -> type[CommandNode]:
    """A template node that declares ``inputs`` (a template takes values only for declared inputs)."""

    class _TemplateNode(CommandNode):
        NODE_ID = "template_probe"
        COMMAND = list(command)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
            return {"required": {}, "optional": {name: ("STRING", {}) for name in inputs}, "hidden": {}}

    return _TemplateNode


def test_whole_token_placeholder_expands_a_list_into_separate_arguments() -> None:
    node = _template("cp", "-r", "{inputs.reads}", "{output}", inputs=("reads",))

    assert node.render_command({"reads": ["a.fq", "b.fq"], "output": "/out"}) == [
        "cp", "-r", "a.fq", "b.fq", "/out",
    ]
    assert node.render_command({"reads": ("only.fq",), "output": "/out"}) == ["cp", "-r", "only.fq", "/out"]


def test_whole_token_placeholder_formats_scalars_and_drops_unset_values() -> None:
    node = _template(
        "tool", "{inputs.flag}", "{params.path}", "{inputs.absent}", "{inputs.empty}", "{output}",
        inputs=("flag", "path", "absent", "empty"),
    )

    rendered = node.render_command({"flag": True, "path": Path("data") / "x.bin", "empty": ""})

    assert rendered == ["tool", "true", str(Path("data") / "x.bin"), "."]


def test_embedded_placeholder_substitutes_a_scalar() -> None:
    node = _template(
        "tool", "--in={inputs.reads}", "threads={params.threads}", "{output}/result.txt", inputs=("reads", "threads")
    )

    assert node.render_command({"reads": "a.fq", "threads": 4, "output": "/out"}) == [
        "tool", "--in=a.fq", "threads=4", "/out/result.txt",
    ]


def test_embedded_placeholder_rejects_a_list_naming_the_parameter() -> None:
    node = _template("tool", "--in={inputs.reads}", inputs=("reads",))

    with pytest.raises(NodeConfigError, match="parameter 'reads' is a list") as raised:
        node.render_command({"reads": ["a.fq", "b.fq"]})
    assert "--in={inputs.reads}" in str(raised.value)


def test_embedded_placeholder_rejects_a_missing_value_naming_the_parameter() -> None:
    node = _template("tool", "{inputs.left}:{inputs.right}", inputs=("left", "right"))

    with pytest.raises(NodeConfigError, match="parameter 'right' has no value"):
        node.render_command({"left": "x"})
    with pytest.raises(NodeConfigError, match="parameter 'left' has no value"):
        node.render_command({"left": None, "right": "z"})


def test_config_error_is_a_value_error_with_a_taxonomy_code() -> None:
    assert issubclass(NodeConfigError, ValueError)
    assert NodeConfigError.code == "node_config"


def test_unsupported_namespaced_placeholder_fails_loudly() -> None:
    node = _template("tool", "{inputs.reads[0]}", inputs=("reads",))

    with pytest.raises(NodeConfigError, match="unsupported command placeholder"):
        node.render_command({"reads": ["a.fq"]})


def test_bare_indexed_placeholder_of_a_set_input_fails_loudly() -> None:
    node = _template("tool", "--first={reads[0]}", inputs=("reads",))

    with pytest.raises(NodeConfigError, match=r"unsupported command placeholder '\{reads\[0\]\}'"):
        node.render_command({"reads": ["a.fq", "b.fq"]})
    # Without such an input the braces are command text, e.g. a regex.
    assert node.render_command({}) == ["tool", "--first={reads[0]}"]


def test_braces_that_name_no_input_stay_literal_command_text() -> None:
    node = _template("awk", "{print}", "{print $1}", "${HOME}/x", "{inputs.name}", inputs=("name",))

    assert node.render_command({"name": "f.txt"}) == ["awk", "{print}", "{print $1}", "${HOME}/x", "f.txt"]


def test_a_key_the_type_does_not_declare_fills_no_placeholder() -> None:
    # A workflow can give a node any key; only the inputs its type declares
    # (and the engine's output folder) are template values.
    node = _template("tool", "{inputs.mode}", "--x={inputs.mode}", "{mode}", "{inputs.reads}", "{output}", inputs=("reads",))

    with pytest.raises(NodeConfigError, match="parameter 'mode' has no value"):
        node.render_command({"mode": "--danger", "reads": "r.fq", "output": "/o"})
    lenient = _template("tool", "{inputs.mode}", "{mode}", "{inputs.reads}", "{output}", inputs=("reads",))
    assert lenient.render_command({"mode": "--danger", "reads": "r.fq", "output": "/o"}) == [
        "tool", "{mode}", "r.fq", "/o",
    ]


def test_a_hidden_input_fills_its_placeholder() -> None:
    class _Hidden(CommandNode):
        NODE_ID = "template_hidden_probe"
        COMMAND = ["tool", "{inputs.token}"]

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
            return {"required": {}, "optional": {}, "hidden": {"token": ("STRING", {})}}

    assert _Hidden.render_command({"token": "t"}) == ["tool", "t"]


def test_output_dir_alias_and_default() -> None:
    node = _template("tool", "{output_dir}/a", "{output}")

    assert node.render_command({"output_dir": "/o"}) == ["tool", "/o/a", "/o"]
    assert node.render_command({}) == ["tool", "./a", "."]


def test_empty_template_renders_nothing() -> None:
    assert _template().render_command({"x": 1}) == []


def test_plan_outputs_creates_the_node_directory(tmp_path: Path) -> None:
    class _Planned(CommandNode):
        NODE_ID = "planned_probe"
        RETURN_TYPES = ("FILE", "TXT")
        RETURN_NAMES = ("artifact",)

    paths = _Planned.PLAN_OUTPUTS({}, tmp_path)

    assert (tmp_path / "planned_probe").is_dir()
    assert [path.parent for path in paths] == [tmp_path / "planned_probe"] * 2
    assert paths[0].name.startswith("artifact")
    assert paths[1].name.startswith("output_1")


# --- blocking work runs off the event loop -----------------------------------


class _RecordingCache:
    """Stands in for ``bionodulo.execution.reference_cache``."""

    def __init__(self, staged: Path | None, delay: float = 0.0, progress: Callable[[], int] | None = None) -> None:
        self.staged = staged
        self.delay = delay
        self.progress = progress
        self.progress_after_stage: list[int] = []
        self.threads: dict[str, list[int]] = {"stage": [], "publish": []}
        self.active = 0
        self.max_active = 0
        self._guard = threading.Lock()

    def cache_enabled(self) -> bool:
        return True

    def stage(self, ref_id: str) -> Path | None:
        self.threads["stage"].append(threading.get_ident())
        with self._guard:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        time.sleep(self.delay)
        with self._guard:
            self.active -= 1
        if self.progress is not None:
            self.progress_after_stage.append(self.progress())
        return self.staged

    def publish(self, ref_id: str, local_path: Path, **_kwargs: Any) -> None:
        self.threads["publish"].append(threading.get_ident())


def _install_cache(monkeypatch: pytest.MonkeyPatch, cache: _RecordingCache) -> None:
    # CommandNode reads the submodule attribute off the parent package, so
    # patching sys.modules alone is not enough once the real module is imported.
    import bionodulo.execution as execution_package

    monkeypatch.setitem(sys.modules, "bionodulo.execution.reference_cache", cache)
    monkeypatch.setattr(execution_package, "reference_cache", cache, raising=False)


class _CachedNode(CommandNode):
    NODE_ID = "thread_probe"
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("artifact",)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        return [Path(output_dir) / cls.NODE_ID / "artifact.txt"]

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        return ["build-index"]

    @classmethod
    def reference_cache_id(cls, inputs: dict[str, Any], tool_version: str | None) -> str:
        return "probe-ref"


class _VendorCachedNode(_CachedNode):
    """Also needs a vendor binary, which may have to be downloaded first."""

    ENVIRONMENT = {
        "provisioning": "external_worker_binary",
        "source": "https://vendor.example/probe-1.0-linux-x64.tar.gz",
        "version": "1.0",
    }


class _BuildingContext:
    async def run_command(self, cmd: str | list[str], **kwargs: Any) -> dict[str, Any]:
        artifact = Path(kwargs["cwd"]) / _CachedNode.NODE_ID / "artifact.txt"
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_text("index\n", encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}


@pytest.fixture
def env_threads(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    threads: list[int] = []

    def _env_with_binary(node_class: Any, base_env: dict[str, str] | None = None) -> dict[str, str] | None:
        threads.append(threading.get_ident())
        return base_env

    monkeypatch.setattr(external_binary, "env_with_binary", _env_with_binary)
    return threads


@pytest.mark.asyncio
async def test_stage_and_env_provisioning_run_off_the_event_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env_threads: list[int]
) -> None:
    staged = tmp_path / "staged"
    staged.mkdir()
    (staged / "artifact.txt").write_text("cached index\n", encoding="utf-8")
    cache = _RecordingCache(staged=staged)
    _install_cache(monkeypatch, cache)
    loop_thread = threading.get_ident()

    await _VendorCachedNode().run(output_dir=str(tmp_path / "out"), context=_BuildingContext())

    assert cache.threads["stage"] and loop_thread not in cache.threads["stage"]
    assert env_threads and loop_thread not in env_threads
    assert (tmp_path / "out" / "thread_probe" / "artifact.txt").read_text(encoding="utf-8") == "cached index\n"


@pytest.mark.asyncio
async def test_publish_runs_off_the_event_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env_threads: list[int]
) -> None:
    cache = _RecordingCache(staged=None)
    _install_cache(monkeypatch, cache)
    loop_thread = threading.get_ident()

    await _CachedNode().run(output_dir=str(tmp_path), context=_BuildingContext())

    assert cache.threads["publish"] and loop_thread not in cache.threads["publish"]


@pytest.mark.asyncio
async def test_a_slow_stage_does_not_stall_the_loop_and_same_reference_is_staged_serially(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env_threads: list[int]
) -> None:
    ticks = 0
    cache = _RecordingCache(staged=None, delay=0.3, progress=lambda: ticks)
    _install_cache(monkeypatch, cache)

    async def _ticker() -> None:
        nonlocal ticks
        for _ in range(10):
            await asyncio.sleep(0.02)
            ticks += 1

    await asyncio.gather(
        _CachedNode().run(output_dir=str(tmp_path / "a"), context=_BuildingContext()),
        _CachedNode().run(output_dir=str(tmp_path / "b"), context=_BuildingContext()),
        _ticker(),
    )

    assert cache.progress_after_stage[0] > 0, "the loop was blocked while the reference was staged"
    assert len(cache.threads["stage"]) == 2
    assert cache.max_active == 1, "two stages of one reference share its local directory"
