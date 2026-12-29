"""A password a step passes as a plain argument is hidden in the log of a real run, as it is in the preview.

Nothing around such an argument says that it holds a credential: no option, no
name, no URL. Only the step's own parameters tell, and the run knows them as
well as the dry run does, so both lines hide the same places.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.dry_run import redact_command
from bionodulo.execution.executor import ExecutionContext
from bionodulo.execution.subprocess_runner import CommandExecutionError, display_command
from bionodulo.nodes.builtin.assembly_family.biscot import BiSCoTNode
from bionodulo.nodes.builtin.csvtk_family.csvtk_gather import CsvtkGatherNode
from bionodulo.nodes.command_node import CommandNode, render_command_for_run

# Eight characters, so it is hidden wherever it stands.
SECRET = "Zq7xKv9w"
STARTING = "[subprocess] Starting: "
# Whatever this is given, it fails, so the run ends in the error the engine words.
FAILS = [sys.executable, "-c", "raise SystemExit(2)"]


class PlainArgumentList(CommandNode):
    """A step that hands its api_key to the tool as an argument of its own."""

    NODE_ID = "plain_argument_list"
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("table",)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        return [*FAILS, "fetchtool", str(inputs["api_key"]), "--out", "table.tsv"]


class PlainArgumentShell(CommandNode):
    """The same step as a shell node, whose command line is one joined string."""

    NODE_ID = "plain_argument_shell"
    SHELL = True
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("table",)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        return [*FAILS, "fetchtool", str(inputs["api_key"]), "--out", "table.tsv"]


def _context(tmp_path: Path, events: list[dict[str, Any]]) -> ExecutionContext:
    return ExecutionContext(
        run_id="run",
        node_id="fetch",
        node_type="download",
        node_dir=tmp_path,
        workspace_dir=tmp_path,
        params={},
        api_secrets={},
        emit=lambda _name, data: events.append(data),
        cancel_event=asyncio.Event(),
    )


async def _line_and_error(node_class: type[CommandNode], tmp_path: Path, **inputs: Any) -> tuple[str, str]:
    """The command line the engine shows for a real run of *node_class*, and the text of the error it ends in."""
    events: list[dict[str, Any]] = []
    # Without a shell a tool that is not installed here is a file that is not found.
    with pytest.raises((CommandExecutionError, FileNotFoundError)) as raised:
        await node_class().run(context=_context(tmp_path, events), output_dir=tmp_path, **inputs)
    line = next(
        event["message"][len(STARTING) :] for event in events if event["message"].startswith(STARTING)
    )
    return line, str(raised.value)


async def _shown_by_the_run(node_class: type[CommandNode], tmp_path: Path, **inputs: Any) -> str:
    return (await _line_and_error(node_class, tmp_path, **inputs))[0]


@pytest.mark.asyncio
async def test_a_secret_argument_of_an_argument_list_is_hidden_in_the_run_s_own_line(tmp_path: Path) -> None:
    shown = await _shown_by_the_run(PlainArgumentList, tmp_path, api_key=SECRET)

    preview = redact_command(PlainArgumentList.render_command({"api_key": SECRET}), {"api_key": SECRET})

    assert SECRET not in shown
    assert "fetchtool *** --out table.tsv" in shown
    # The same places: the preview's list, shown as one line, is that line.
    assert display_command(preview) == shown


@pytest.mark.asyncio
async def test_a_secret_argument_of_a_shell_command_is_hidden_in_the_run_s_own_line(tmp_path: Path) -> None:
    shown = await _shown_by_the_run(PlainArgumentShell, tmp_path, api_key=SECRET)

    _command, joined = render_command_for_run(PlainArgumentShell, {"api_key": SECRET})
    preview = redact_command(joined, {"api_key": SECRET})

    assert SECRET not in shown
    assert "fetchtool *** --out table.tsv" in shown
    # The same places: the preview hides the same command line in the same way.
    assert preview == shown


@pytest.mark.asyncio
@pytest.mark.parametrize("node_class", [PlainArgumentList, PlainArgumentShell])
@pytest.mark.parametrize("secret", ["it's$mine99", "a'b\"c99xx", "O'Brien\\2024", "q9'`x`", "ab'$1", "two w'rds $9"])
async def test_a_password_that_is_quoted_for_showing_is_hidden_in_the_line_and_in_the_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, node_class: type[CommandNode], secret: str
) -> None:
    # An argument with an apostrophe is shown in double quotes, where the shell's own characters are escaped: the value
    # does not stand there as it is, so it has to be masked before.
    with caplog.at_level("INFO"):
        line, error = await _line_and_error(node_class, tmp_path, api_key=secret)

    assert "fetchtool *** --out table.tsv" in line
    assert "fetchtool *** --out table.tsv" in error
    logged = [record.getMessage() for record in caplog.records if "fetchtool" in record.getMessage()]
    assert logged and all("fetchtool *** --out table.tsv" in message for message in logged)


@pytest.mark.asyncio
async def test_a_column_name_is_readable_also_where_it_is_part_of_a_path(tmp_path: Path) -> None:
    # The ``key`` of CSVTK Gather names a column. It is long enough to be hidden inside a longer text as well.
    folder = tmp_path / "treatment"
    folder.mkdir()
    inputs = {"table": f"{folder.as_posix()}/in.tsv", "fields": "2-", "key": "treatment", "value": "count"}

    shown = await _shown_by_the_run(CsvtkGatherNode, folder, **inputs)

    assert "--key treatment --value count" in shown
    assert f"{folder.as_posix()}/in.tsv" in shown
    assert "***" not in shown
    # A step that is not in the list keeps hiding it, in the path too.
    hidden = redact_command(["tool", "--in", "/data/treatment/in.tsv", "treatment"], {"key": "treatment"}, "another_step")
    assert hidden == ["tool", "--in", "/data/***/in.tsv", "***"]


@pytest.mark.asyncio
async def test_an_ordinary_value_under_a_secret_like_name_is_readable_in_both_lines(tmp_path: Path) -> None:
    # The ``key`` of the BiSCoT step is a table that names its maps, no credential.
    inputs = {"cmap_ref": "ref.cmap", "cmap_1": "one.cmap", "xmap_1": "one.xmap", "key": "maps_of_ada.tsv", "contigs": "c.fa"}

    shown = await _shown_by_the_run(BiSCoTNode, tmp_path, **inputs)
    command, _joined = render_command_for_run(BiSCoTNode, {**inputs, "output": "out", "output_dir": "out"})
    preview = redact_command(command, inputs, BiSCoTNode.NODE_ID)

    assert "--key maps_of_ada.tsv --contigs c.fa" in shown
    assert isinstance(preview, str) and "--key maps_of_ada.tsv --contigs c.fa" in preview


def test_the_same_name_is_a_credential_in_any_other_step() -> None:
    command = ["fetchtool", SECRET]

    assert redact_command(command, {"key": SECRET}, "a_step_somebody_added") == ["fetchtool", "***"]
    assert redact_command(command, {"key": SECRET}) == ["fetchtool", "***"]
    # And where another input of the step holds the same text as a credential.
    assert redact_command(command, {"key": SECRET, "api_key": SECRET}, BiSCoTNode.NODE_ID) == ["fetchtool", "***"]


@pytest.mark.asyncio
async def test_the_tool_itself_still_receives_the_password(tmp_path: Path) -> None:
    # The command the process gets is unchanged: this one exits 7 only when it
    # reads the real value, and the engine reports that exit code.
    class ReadsTheKey(CommandNode):
        NODE_ID = "reads_the_key"
        RETURN_TYPES = ("FILE",)
        RETURN_NAMES = ("table",)

        @classmethod
        def render_command(cls, inputs: dict[str, Any]) -> list[str]:
            return [
                sys.executable,
                "-c",
                f"import sys;sys.exit(7 if sys.argv[1]=={SECRET!r} else 3)",
                str(inputs["api_key"]),
            ]

    events: list[dict[str, Any]] = []
    with pytest.raises(CommandExecutionError) as raised:
        await ReadsTheKey().run(context=_context(tmp_path, events), output_dir=tmp_path, api_key=SECRET)

    assert "exit code 7" in str(raised.value)
    assert SECRET not in str(raised.value)
