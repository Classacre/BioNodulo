"""A parameter value is never shell syntax in a tool node that runs through a shell.

A shell node (``SHELL = True``) gives a list of tokens that the engine joins
into one shell command line. The node's own operators (``|``, ``2>``,
``<(...)``) stay bare there; everything that came from a value (an input, a
parameter, a list element, a file name, a workflow parameter) is quoted,
whatever it looks like. A command is run under a real POSIX shell with a
harmless stand-in for the tool, and nothing but the stand-in may run: the
payloads try to write a marker file.
"""

from __future__ import annotations

import asyncio
import os
import shlex
import shutil
import subprocess
from collections import OrderedDict, defaultdict
from pathlib import Path
from typing import Any

import pytest

from bionodulo.ai.tools import _check_findings
from bionodulo.execution.executor import ExecutionContext, WorkflowExecutor
from bionodulo.nodes.command_node import (
    CommandNode,
    NodeConfigError,
    ValueText,
    _shell_join,
    render_command_for_run,
)
from bionodulo.nodes.registry import NodeRegistry

MARKER = "MARKER"


def _posix_shell() -> str | None:
    """A bash that reads POSIX quoting: /bin/bash, or Git for Windows' bash (never the WSL launcher)."""
    if os.name != "nt":
        return shutil.which("bash") or ("/bin/bash" if Path("/bin/bash").exists() else None)
    candidates = [shutil.which("bash")]
    git = shutil.which("git")
    if git:
        root = Path(git).resolve().parents[1]
        candidates += [str(root / "bin" / "bash.exe"), str(root / "usr" / "bin" / "bash.exe")]
    for candidate in candidates:
        if candidate and Path(candidate).is_file() and "system32" not in candidate.lower() \
                and "windowsapps" not in candidate.lower():
            return candidate
    return None


BASH = _posix_shell()


def _inputs(**values: Any) -> dict[str, Any]:
    return {"reads": "reads.fq", "label": "x", "delimiter": ",", "extra": [], "output": ".", **values}


class _ProbeTool(CommandNode):
    """A shell tool whose stand-in (printf) writes each argument it gets on a line of args.txt."""

    SHELL = True
    RETURN_TYPES = ("TXT",)
    RETURN_NAMES = ("args",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {"reads": ("FILE", {})},
            "optional": {
                "label": ("STRING", {"default": "x"}),
                "delimiter": ("STRING", {"default": ","}),
                "extra": ("STRING_LIST", {"default": []}),
            },
            "hidden": {},
        }

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        return [Path(output_dir) / cls.NODE_ID / "args.txt"]


class CodeBuiltTool(_ProbeTool):
    """Builds its command in code, as the shipped shell nodes do."""

    NODE_ID = "shell_value_code_built"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        return [
            "printf", "%s\\n",
            f"--label={inputs.get('label', 'x')}",
            str(inputs["reads"]),
            "--delimiter", str(inputs.get("delimiter", ",")),
            *[str(item) for item in inputs.get("extra") or []],
            ">", f"{inputs['output']}/args.txt",
        ]


class TemplateTool(_ProbeTool):
    """The same command written as a COMMAND template."""

    NODE_ID = "shell_value_template"
    COMMAND = [
        "printf", "%s\\n", "--label={inputs.label}", "{inputs.reads}",
        "--delimiter", "{inputs.delimiter}", "{inputs.extra}", ">", "{output}/args.txt",
    ]


NODES = pytest.mark.parametrize("node", [CodeBuiltTool, TemplateTool], ids=["code-built", "template"])

# (values, the arguments the tool must get after its own --label and file, or before, as printed).
CASES: list[tuple[str, dict[str, Any], list[str]]] = [
    ("separator", {"delimiter": ";", "extra": ["touch", MARKER]}, ["--delimiter", ";", "touch", MARKER]),
    ("pipe", {"delimiter": "|", "extra": ["tee", MARKER]}, ["--delimiter", "|", "tee", MARKER]),
    ("and", {"delimiter": "&&", "extra": ["touch", MARKER]}, ["--delimiter", "&&", "touch", MARKER]),
    ("or", {"delimiter": "||", "extra": ["touch", MARKER]}, ["--delimiter", "||", "touch", MARKER]),
    ("background", {"delimiter": "&", "extra": ["touch", MARKER]}, ["--delimiter", "&", "touch", MARKER]),
    ("redirect", {"delimiter": ">", "extra": [MARKER]}, ["--delimiter", ">", MARKER]),
    ("append", {"delimiter": ">>", "extra": [MARKER]}, ["--delimiter", ">>", MARKER]),
    ("read", {"delimiter": "<", "extra": [MARKER]}, ["--delimiter", "<", MARKER]),
    ("fd redirect", {"delimiter": f"2>{MARKER}"}, ["--delimiter", f"2>{MARKER}"]),
    ("redirect with target", {"delimiter": f">{MARKER}"}, ["--delimiter", f">{MARKER}"]),
    ("process substitution", {"delimiter": f"<(touch {MARKER})"}, ["--delimiter", f"<(touch {MARKER})"]),
    ("command substitution", {"delimiter": f"$(touch {MARKER})"}, ["--delimiter", f"$(touch {MARKER})"]),
    ("backticks", {"delimiter": f"`touch {MARKER}`"}, ["--delimiter", f"`touch {MARKER}`"]),
    ("open backtick", {"delimiter": "`", "extra": ["touch", MARKER, "`"]}, ["--delimiter", "`", "touch", MARKER, "`"]),
    ("open substitution", {"delimiter": "$(", "extra": ["touch", MARKER, ")"]}, ["--delimiter", "$(", "touch", MARKER, ")"]),
    # The probe of the first report: a list parameter spread over several operators.
    (
        "several in a list",
        {"extra": ["--x", ";", "touch", MARKER, "&&", "touch", f"{MARKER}2"]},
        ["--delimiter", ",", "--x", ";", "touch", MARKER, "&&", "touch", f"{MARKER}2"],
    ),
    ("file name", {"reads": f"2>{MARKER}"}, ["--delimiter", ","]),
    ("embedded in an option", {"label": f";touch {MARKER}"}, ["--delimiter", ","]),
    ("honest delimiter pipe", {"delimiter": "|"}, ["--delimiter", "|"]),
    ("honest delimiter semicolon", {"delimiter": ";"}, ["--delimiter", ";"]),
]


def _expected_arguments(values: dict[str, Any], tail: list[str]) -> list[str]:
    inputs = _inputs(**values)
    return [f"--label={inputs['label']}", inputs["reads"], *tail]


def _run_in_bash(command: str | list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    assert BASH is not None and isinstance(command, str)
    return subprocess.run([BASH, "-c", command], cwd=cwd, capture_output=True, text=True, timeout=60)


@NODES
@pytest.mark.parametrize(("case", "values", "tail"), CASES, ids=[case for case, _, _ in CASES])
def test_a_value_reaches_the_tool_as_one_argument(
    node: type[CommandNode], case: str, values: dict[str, Any], tail: list[str]
) -> None:
    command, shown = render_command_for_run(node, _inputs(**values))

    expected = _expected_arguments(values, tail)
    assert command == " ".join(
        ["printf", shlex.quote("%s\\n"), *(shlex.quote(argument) for argument in expected), ">", "./args.txt"]
    )
    assert shown == command


@pytest.mark.skipif(BASH is None, reason="needs a POSIX bash")
@NODES
@pytest.mark.parametrize(("case", "values", "tail"), CASES, ids=[case for case, _, _ in CASES])
def test_nothing_but_the_tool_runs(
    tmp_path: Path, node: type[CommandNode], case: str, values: dict[str, Any], tail: list[str]
) -> None:
    (tmp_path / "reads.fq").write_text("@r\nA\n+\nI\n", encoding="utf-8")
    command, _ = render_command_for_run(node, _inputs(**values))

    finished = _run_in_bash(command, tmp_path)

    assert finished.returncode == 0, finished.stderr
    assert not list(tmp_path.glob(f"{MARKER}*"))
    assert (tmp_path / "args.txt").read_text(encoding="utf-8").splitlines() == _expected_arguments(values, tail)


def test_the_node_s_own_operators_stay_operators() -> None:
    assert _shell_join(["tool", "in file", "2>", "err.log", "|", "gzip", ">", "out.gz", "2>&1", "<(zcat 'a b')"]) == (
        "tool 'in file' 2> err.log | gzip > out.gz 2>&1 <(zcat 'a b')"
    )
    assert _shell_join(["tool", ValueText("|"), ValueText("2>&1"), ValueText("<(id)")]) == "tool '|' '2>&1' '<(id)'"


@pytest.mark.parametrize(
    "derive",
    [
        lambda v: str(v), lambda v: f"{v}", lambda v: f"{v:>3}", lambda v: v.strip(), lambda v: v.lower(),
        lambda v: v.split()[0], lambda v: v.replace("x", "y"), lambda v: v[:], lambda v: v.partition(" ")[0],
        lambda v: ValueText("").join([v]), lambda v: v * 1, lambda v: list(v)[0],
    ],
    ids=["str", "f-string", "padded", "strip", "lower", "split", "replace", "slice", "partition", "join", "times", "iter"],
)
def test_ordinary_use_of_a_value_keeps_it_a_value(derive: Any) -> None:
    assert isinstance(derive(ValueText(";")), ValueText)


# --- values a node takes apart in ways the mark does not follow --------------


class TakenApart(CommandNode):
    """Derives its tokens through joins, f-strings, path names and shlex, which give plain text."""

    NODE_ID = "shell_value_taken_apart"
    SHELL = True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        names = ("groups", "prefix", "sample", "path", "options", "reads")
        return {"required": {}, "optional": {name: ("STRING", {}) for name in names}, "hidden": {}}

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        inner = [
            "printf", "%s\\n",
            ",".join(inputs.get("groups") or ["g"]),
            f"{inputs.get('prefix', '')}{inputs.get('sample', 's')}",
            Path(str(inputs.get("path", "/data/p"))).name,
            *shlex.split(str(inputs.get("options", "--o"))),
            str(inputs.get("reads", "reads.fq")),
            "|", "sort",
        ]
        return f"{_shell_join(inner)} > args.txt"


TAKEN_APART = [
    ("joined list", {"groups": [";"]}, [";", "s", "p", "--o", "reads.fq"]),
    ("f-string", {"sample": "|"}, ["g", "|", "p", "--o", "reads.fq"]),
    ("path name", {"path": "/data/&&"}, ["g", "s", "&&", "--o", "reads.fq"]),
    ("shlex split", {"options": f"--o ; touch {MARKER}"}, ["g", "s", "p", "--o", ";", "touch", MARKER, "reads.fq"]),
    ("split redirect", {"options": f"--o >{MARKER}"}, ["g", "s", "p", "--o", f">{MARKER}", "reads.fq"]),
    ("next to a literal of the same shape", {"options": "|"}, ["g", "s", "p", "|", "reads.fq"]),
]


@pytest.mark.parametrize(("case", "values", "arguments"), TAKEN_APART, ids=[case for case, _, _ in TAKEN_APART])
def test_syntax_a_value_brings_by_another_way_is_quoted(case: str, values: dict[str, Any], arguments: list[str]) -> None:
    command, _ = render_command_for_run(TakenApart, dict(values))

    assert command == " ".join(["printf", shlex.quote("%s\\n"), *map(shlex.quote, arguments)]) + " | sort > args.txt"


@pytest.mark.skipif(BASH is None, reason="needs a POSIX bash")
@pytest.mark.parametrize(("case", "values", "arguments"), TAKEN_APART, ids=[case for case, _, _ in TAKEN_APART])
def test_syntax_a_value_brings_by_another_way_runs_nothing(
    tmp_path: Path, case: str, values: dict[str, Any], arguments: list[str]
) -> None:
    command, _ = render_command_for_run(TakenApart, dict(values))

    finished = _run_in_bash(command, tmp_path)

    assert finished.returncode == 0, finished.stderr
    assert not list(tmp_path.glob(f"{MARKER}*"))
    assert (tmp_path / "args.txt").read_text(encoding="utf-8").splitlines() == sorted(arguments)


class KeyedOptions(CommandNode):
    """Turns the keys of its dict inputs into tokens: each key as it is, and all keys joined into one."""

    NODE_ID = "shell_value_keyed_options"
    SHELL = True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {}, "optional": {"opts": ("JSON", {}), "fields": ("JSON", {})}, "hidden": {}}

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = ["printf", "%s\\n"]
        for key, value in (inputs.get("opts") or {}).items():
            command += [key, str(value)]
        command += ["--fields", ",".join(inputs.get("fields") or {"id": 1})]
        return [*command, ">", "args.txt"]


KEYED = [
    ("operator key", {"opts": {";": "touch", MARKER: "x"}}, [";", "touch", MARKER, "x", "--fields", "id"]),
    ("joined keys", {"fields": {f"2>{MARKER}": 1, "b": 2}}, ["--fields", f"2>{MARKER},b"]),
    (
        "operator key and joined keys",
        {"opts": {"&&": "touch", MARKER: "x"}, "fields": {f">{MARKER}2": 1}},
        ["&&", "touch", MARKER, "x", "--fields", f">{MARKER}2"],
    ),
    ("honest keys", {"opts": {"--min-len": 5}, "fields": {"id": 1, "name": 2}}, ["--min-len", "5", "--fields", "id,name"]),
]


@pytest.mark.parametrize(("case", "values", "arguments"), KEYED, ids=[case for case, _, _ in KEYED])
def test_a_dict_key_is_a_value(case: str, values: dict[str, Any], arguments: list[str]) -> None:
    command, shown = render_command_for_run(KeyedOptions, dict(values))

    assert command == " ".join(["printf", shlex.quote("%s\\n"), *map(shlex.quote, arguments), ">", "args.txt"])
    assert shown == command


@pytest.mark.skipif(BASH is None, reason="needs a POSIX bash")
@pytest.mark.parametrize(("case", "values", "arguments"), KEYED, ids=[case for case, _, _ in KEYED])
def test_a_dict_key_runs_nothing(tmp_path: Path, case: str, values: dict[str, Any], arguments: list[str]) -> None:
    command, _ = render_command_for_run(KeyedOptions, dict(values))

    finished = _run_in_bash(command, tmp_path)

    assert finished.returncode == 0, finished.stderr
    assert not list(tmp_path.glob(f"{MARKER}*"))
    assert (tmp_path / "args.txt").read_text(encoding="utf-8").splitlines() == arguments


class _Items(list):  # type: ignore[type-arg]
    """A list of a type of its own, as an in-process step could hand on."""


@pytest.mark.parametrize(
    ("case", "values", "arguments"),
    [
        ("ordered dict", {"opts": OrderedDict([(";", "touch"), (MARKER, "x")])}, [";", "touch", MARKER, "x", "--fields", "id"]),
        ("default dict", {"opts": defaultdict(str, {"&&": "touch", MARKER: "x"})}, ["&&", "touch", MARKER, "x", "--fields", "id"]),
    ],
    ids=["ordered dict", "default dict"],
)
def test_a_dict_of_a_derived_type_is_a_value_too(case: str, values: dict[str, Any], arguments: list[str]) -> None:
    command, shown = render_command_for_run(KeyedOptions, dict(values))

    assert command == " ".join(["printf", shlex.quote("%s\\n"), *map(shlex.quote, arguments), ">", "args.txt"])
    assert shown == command


def test_a_list_of_a_derived_type_is_a_value_too() -> None:
    command, shown = render_command_for_run(
        CodeBuiltTool, _inputs(extra=_Items(["&&", "touch", MARKER]), output=".")
    )

    assert command == "printf '%s\\n' --label=x reads.fq --delimiter , '&&' touch MARKER > ./args.txt"
    assert shown == command


class ReadsOptions(CommandNode):
    """Looks a key up in an input it expects to be a mapping."""

    NODE_ID = "shell_value_reads_options"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {"opts": ("JSON", {})}, "optional": {}, "hidden": {}}

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        return ["tool", str(inputs["opts"].get("threads"))]


def test_an_error_about_a_text_value_calls_it_a_str() -> None:
    with pytest.raises(AttributeError) as raised:
        render_command_for_run(ReadsOptions, {"opts": "4"})

    assert str(raised.value) == "'str' object has no attribute 'get'"
    assert not hasattr(ValueText("4"), "get")


class OwnSyntax(CommandNode):
    """Writes a process substitution and a redirection of its own around a value, quoted or not."""

    NODE_ID = "shell_value_own_syntax"
    SHELL = True
    quote_inside = False

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {"reads": ("FILE", {}), "log": ("STRING", {})}, "optional": {}, "hidden": {}}

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        reads, log = str(inputs["reads"]), str(inputs["log"])
        if cls.quote_inside:
            reads, log = shlex.quote(reads), shlex.quote(log)
        return ["tool", f"<(zcat {reads})", f"2>{log}"]


class OwnSyntaxQuoted(OwnSyntax):
    NODE_ID = "shell_value_own_syntax_quoted"
    quote_inside = True


def test_a_value_inside_the_node_s_own_syntax_is_fine_when_the_node_quotes_it() -> None:
    command, _ = render_command_for_run(OwnSyntaxQuoted, {"reads": "a b;c.gz", "log": "R&D.log"})

    assert command == "tool <(zcat 'a b;c.gz') 2>'R&D.log'"


def test_an_ordinary_value_inside_the_node_s_own_syntax_needs_no_quotes() -> None:
    command, _ = render_command_for_run(OwnSyntax, {"reads": "reads.gz", "log": "run.log"})

    assert command == "tool <(zcat reads.gz) 2>run.log"


@pytest.mark.parametrize(
    ("values", "named"),
    [
        ({"reads": f"r.gz); touch {MARKER}; (true", "log": "run.log"}, "'reads'"),
        ({"reads": "reads.gz", "log": "run.log;id"}, "'log'"),
        ({"reads": "reads.gz", "log": "R&D.log"}, "'log'"),
    ],
    ids=["process substitution", "redirection", "honest ampersand"],
)
def test_a_value_the_node_writes_unquoted_into_its_own_syntax_is_refused(values: dict[str, Any], named: str) -> None:
    with pytest.raises(NodeConfigError, match=named) as raised:
        render_command_for_run(OwnSyntax, values)
    assert raised.value.code == "node_config"


class TakesAnotherPath(CommandNode):
    """Checks a value it derived without the mark, so the probe cannot follow it."""

    NODE_ID = "shell_value_another_path"
    SHELL = True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {"separators": ("STRING_LIST", {})}, "optional": {}, "hidden": {}}

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        separator = ",".join(inputs["separators"])
        if separator not in {";", ","}:
            raise ValueError("separator must be ; or ,")
        return ["tool", "--sep", separator, "|", "sort"]


class _Recording:
    """An execution context that records what would run and runs nothing."""

    def __init__(self, node_dir: Path) -> None:
        self.node_dir = node_dir
        self.commands: list[tuple[Any, dict[str, Any]]] = []

    async def run_command(self, cmd: Any, **kwargs: Any) -> dict[str, Any]:
        self.commands.append((cmd, kwargs))
        return {"returncode": 0, "stdout": "", "stderr": ""}


def test_a_command_that_cannot_be_built_safely_runs_nothing_and_names_the_parameter(tmp_path: Path) -> None:
    context = _Recording(tmp_path)

    with pytest.raises(NodeConfigError, match="'separators'"):
        asyncio.run(TakesAnotherPath().run(context=context, separators=[";"]))
    assert context.commands == []
    assert asyncio.run(TakesAnotherPath().run(context=context, separators=[","])) is not None
    assert context.commands[0][0] == "tool --sep , | sort"


def test_the_shown_command_is_the_executed_command(tmp_path: Path) -> None:
    context = _Recording(tmp_path)
    planned = tmp_path / CodeBuiltTool.NODE_ID / "args.txt"
    planned.parent.mkdir(parents=True)
    planned.write_text("", encoding="utf-8")

    asyncio.run(CodeBuiltTool().run(context=context, reads="r 1.fq", delimiter="|", extra=[";", "id"]))

    command, kwargs = context.commands[0]
    assert command == kwargs["shown_cmd"]
    assert "--delimiter '|' ';' id >" in command


# --- the template renderer -----------------------------------------------------


class TemplateSyntax(CommandNode):
    NODE_ID = "shell_value_template_syntax"
    SHELL = True
    COMMAND = ["tool", "<(zcat {inputs.reads})", "$(cat {inputs.list})", "2>{output}/log.txt", "--in={inputs.reads}"]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {"reads": ("FILE", {}), "list": ("FILE", {})}, "optional": {}, "hidden": {}}


def test_a_template_s_own_syntax_stays_and_the_values_in_it_are_quoted() -> None:
    command, _ = render_command_for_run(
        TemplateSyntax, {"reads": "a b;id.gz", "list": "l$(id).txt", "output": "/out dir"}
    )

    assert command == (
        "tool <(zcat 'a b;id.gz') $(cat 'l$(id).txt') 2>'/out dir/log.txt' '--in=a b;id.gz'"
    )


# --- through the engine: workflow parameters, the {"value": ...} form, links --


def _registry() -> NodeRegistry:
    registry = NodeRegistry.create_isolated()
    registry.register(CodeBuiltTool)
    return registry


def _workflow(tool: dict[str, Any], *, edges: list[dict[str, Any]] | None = None,
              extra_nodes: list[dict[str, Any]] | None = None, parameters: list[dict[str, Any]] | None = None
              ) -> dict[str, Any]:
    return {
        "nodes": [*(extra_nodes or []), {"id": "tool", "type": CodeBuiltTool.NODE_ID, "position": [300, 0], **tool}],
        "edges": edges or [],
        **({"parameters": parameters} if parameters else {}),
    }


async def _run(tmp_path: Path, workflow: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, dict[str, Any]]]:
    ran: list[tuple[Any, dict[str, Any]]] = []

    async def run_command(self: ExecutionContext, cmd: Any, **kwargs: Any) -> dict[str, Any]:
        ran.append((cmd, kwargs))
        planned = Path(self.node_dir) / CodeBuiltTool.NODE_ID / "args.txt"
        planned.parent.mkdir(parents=True, exist_ok=True)
        planned.write_text("", encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(ExecutionContext, "run_command", run_command)
    executor = WorkflowExecutor(workspace_dir=tmp_path / "ws", cache_dir=tmp_path / "cache", registry=_registry())
    result = await executor.execute("run", workflow, force=True, emit=lambda event, data: None)
    assert result["status"] == "completed", result
    return ran


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "workflow",
    [
        _workflow({"params": {"reads": "r.fq", "delimiter": "{{sep}}"}}, parameters=[{"name": "sep", "value": ";"}]),
        _workflow({"inputs": {"reads": {"value": "r.fq"}, "delimiter": {"value": ";"}}}),
        _workflow(
            {"params": {"reads": "r.fq"}},
            extra_nodes=[{"id": "sep", "type": "string_primitive", "position": [0, 0], "params": {"value": ";"}}],
            edges=[{"id": "e1", "from": {"node": "sep", "output": "value"}, "to": {"node": "tool", "input": "delimiter"}}],
        ),
    ],
    ids=["workflow parameter", "value form", "link"],
)
async def test_a_value_given_any_way_a_workflow_gives_one_is_quoted(
    tmp_path: Path, workflow: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    ran = await _run(tmp_path, workflow, monkeypatch)

    assert "--delimiter ';' >" in ran[0][0]


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["value", "empty value", "link"])
async def test_a_workflow_cannot_choose_the_folder_a_step_runs_in(
    tmp_path: Path, how: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    elsewhere = tmp_path / "elsewhere"
    if how == "link":
        workflow = _workflow(
            {"params": {"reads": "r.fq"}},
            extra_nodes=[
                {"id": "dir", "type": "string_primitive", "position": [0, 0], "params": {"value": str(elsewhere)}}
            ],
            edges=[{"id": "e1", "from": {"node": "dir", "output": "value"}, "to": {"node": "tool", "input": "output_dir"}}],
        )
    else:
        workflow = _workflow({"params": {"reads": "r.fq", "output_dir": "" if how == "empty value" else str(elsewhere)}})

    ran = await _run(tmp_path, workflow, monkeypatch)

    run_dir = tmp_path / "ws"
    assert Path(ran[0][1]["cwd"]).resolve().is_relative_to(run_dir.resolve())
    assert f"{Path(ran[0][1]['cwd']) / CodeBuiltTool.NODE_ID}/args.txt" in ran[0][0]
    assert not elsewhere.exists()


def test_a_preview_renders_the_command_as_the_run_does(tmp_path: Path) -> None:
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_registry())

    command = executor._dry_run_command(CodeBuiltTool, {"reads": "r.fq", "delimiter": ";", "extra": ["id"]}, tmp_path)

    assert isinstance(command, str)
    assert "--delimiter ';' id >" in command


# --- the assistant ---------------------------------------------------------------


def test_a_tool_step_whose_options_are_operators_is_no_code_step_and_the_tool_runs_alone() -> None:
    # The options of a plain tool step are not a code step: the assistant's
    # check names nothing, and the engine passes each option to the tool as one
    # argument, so the step runs the tool and nothing else, whoever starts it.
    registry = _registry()
    params = {"reads": "r.fq", "delimiter": ";", "extra": ["id", "&&", "touch", MARKER], "label": "|"}
    workflow = _workflow({"params": params})
    workflow["nodes"][0]["id"] = "tool_1"

    assert _check_findings(workflow, registry) == {"code_steps": [], "typed_steps": []}
    command, _ = render_command_for_run(CodeBuiltTool, {**params, "output": "."})
    assert command == "printf '%s\\n' '--label=|' r.fq --delimiter ';' id '&&' touch MARKER > ./args.txt"
