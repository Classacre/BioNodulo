"""The lines of a log are masked as the one text they are, and what the assistant's model reads of a log is.

Line by line, a password on the line below its name, a YAML block and the
body of a private key say nothing about themselves.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.ai.tools import ToolContext, aexecute_tool, tool_result_for_model
from bionodulo.core.credentials import REDACTED, redact_log_lines, redact_value_text
from tests.support.timing import assert_scales_linearly

BEGIN, END = "-----BEGIN RSA PRIVATE KEY-----", "-----END RSA PRIVATE KEY-----"
KEY = [BEGIN, "MIIfakefakefakeRSAbody111", "Zm9vZm9v", END]
LOG = [
    "starting", "db:", "  user: ada", "  pass: Yq7fakePass1", "api_key:", "  Kq7fakeKey22", "password: |",
    "  Bq7fakeBlock3", "  second secret line", "token=Tq7fakeTok9", *KEY, "done", "+ mysql -h db -u ada -pZq9fakeWx7 reads",
]
PLANTED = [
    "Yq7fakePass1", "Kq7fakeKey22", "Bq7fakeBlock3", "second secret line", "Tq7fakeTok9", "MIIfakefakefakeRSAbody111",
    "Zm9vZm9v", "Zq9fakeWx7",
]


def test_nothing_the_lines_around_it_give_away_is_shown() -> None:
    assert redact_log_lines(LOG) == [
        "starting", "db:", "  user: ada", "  pass: ***", "api_key:", "  ***", "password: |", "  ***",
        # The block became one line, so the masked line behind it stands one line earlier; "done" keeps its place.
        "token=***", REDACTED, REDACTED, REDACTED, REDACTED, REDACTED, "done", "+ mysql -h db -u ada -p*** reads",
    ]


@pytest.mark.parametrize(
    ("lines", "shown"),
    [
        ([], []),
        ([""], [""]),
        (["reads=12", "", "  sample_1.fq", "reads=12"], ["reads=12", "", "  sample_1.fq", "reads=12"]),
        # A log read from its end, or in pages, begins inside a key.
        (["MIIfake", "rest", END, "ok"], [REDACTED, REDACTED, REDACTED, "ok"]),
        (["MIIfake", END, "ok", *KEY, "done"], [REDACTED, REDACTED, "ok", *[REDACTED] * 4, "done"]),
        ([*KEY, "ok", *KEY], [*[REDACTED] * 4, "ok", *[REDACTED] * 4]),
        # A key that goes on past the last line.
        (["ok", BEGIN, "MIIfake"], ["ok", REDACTED, REDACTED]),
        # The whole log is one JSON text.
        (["{", '  "n": 1', "}"], ["{", '  "n": 1', "}"]),
        (["{", '  "password": "x9fake",', '  "n": 1', "}"], ['{"password": "***", "n": 1}', *[REDACTED] * 3]),
        # A line that held asterisks already, and the same line twice.
        (["*** note ***", "a", "a", "*** note ***"], ["*** note ***", "a", "a", "*** note ***"]),
        # An entry that holds line breaks.
        (["a\npassword: |", "  s3cretXq\n", "b"], ["a\npassword: |", "  ***\n", "b"]),
    ],
)
def test_the_lines_come_back_as_many_and_in_their_order(lines: list[str], shown: list[str]) -> None:
    given = list(lines)

    assert redact_log_lines(lines) == shown
    assert lines == given


def test_random_logs_keep_their_number_of_lines_and_show_nothing_the_one_text_hides() -> None:
    pieces = [
        LOG[2:4], LOG[4:6], LOG[6:9], [LOG[9]], KEY, ["done"], ["*** note ***"], [LOG[-1]], ["reading 12 files"],
        ["x"], ["{"], ["}"], ["- a"], ["pass: 12"], ["two\nlines"], ["api_key:\n  Kq7fakeKey22"], [""],
    ]
    rnd = random.Random(157)
    for _ in range(3000):
        # Every fourth log begins inside a key.
        begins_in_a_key = rnd.random() < 0.25
        lines = [*(KEY[1:] if begins_in_a_key else []), *(
            line for piece in rnd.choices(pieces, k=rnd.randint(1, 9)) for line in piece
        )]
        shown = redact_log_lines(lines)

        assert len(shown) == len(lines)
        assert [entry.count("\n") for entry in shown] == [entry.count("\n") for entry in lines]
        text = "\n".join(lines)
        if begins_in_a_key:
            text = REDACTED + text.partition(END)[2]
        masked, together = redact_value_text(text), "\n".join(shown)
        assert set(together.split("\n")) <= {*masked.split("\n"), REDACTED}, lines
        assert not [value for value in PLANTED if together.count(value) > masked.count(value)], lines


def test_a_long_log_costs_as_much_as_it_is_long() -> None:
    def log(size: int) -> list[str]:
        lines = [f"line {number} reads=12 sample_{number}.fq" for number in range(size)]
        lines[1::4] = ["password: |"] * len(lines[1::4])
        return lines

    shown = assert_scales_linearly(redact_log_lines, log, large=8000)

    assert len(shown) == 8000


# --- What the assistant's model reads ---------------------------------------


class _Queue:
    def __init__(self, workspace: Path) -> None:
        self.executor = SimpleNamespace(workspace_dir=workspace)

    def list_runs(self) -> list[dict[str, Any]]:
        return []

    def list_history(self) -> list[dict[str, Any]]:
        return [{"run_id": "r1", "workflow_name": "w", "status": "failed", "node_statuses": [
            {"node_id": "call variants", "status": "failed", "error": "exit 1"}]}]

    def get_run(self, run_id: str) -> dict[str, Any]:
        return {"run_id": run_id, "status": "failed", "result": {}}


@pytest.fixture
def ctx(tmp_path: Path) -> ToolContext:
    for step, stream, lines in (
        ("call variants", "stdout", LOG),
        # Two streams, and two steps, where the last line of one would name the first line of the next.
        ("call variants", "stderr", ["db: ok", "password:"]),
        ("filter", "stdout", ["  kept_as_it_is", "secret:"]),
        ("filter", "stderr", ["  also_kept"]),
    ):
        folder = tmp_path / "runs" / "r1" / step
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{stream}.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path), run_queue=_Queue(tmp_path))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool", "arguments", "streams"),
    [
        ("read_run_logs", {"run_id": "r1", "tail": 200}, 4),
        ("read_run_logs", {"run_id": "r1", "node_id": "call variants", "tail": 200}, 2),
        # The tail begins inside the key: its last lines, "done", the command and stderr.
        ("read_run_logs", {"run_id": "r1", "node_id": "call variants", "tail": 6}, 2),
        ("explain_last_failure", {}, 2),
    ],
)
async def test_the_model_reads_no_password_of_a_log_and_the_person_reads_the_lines(
    tool: str, arguments: dict[str, Any], streams: int, ctx: ToolContext
) -> None:
    answer = await aexecute_tool(tool, arguments, ctx)
    lines = answer["result"]["log_tail"]
    before = json.dumps(answer)

    read = tool_result_for_model(tool, answer, ctx)["result"]["log_tail"]

    assert not [value for value in PLANTED if value in json.dumps(read)]
    assert len(read) == len(lines)
    sources = [line.split("] ")[0] for line in lines]
    assert [line.split("] ")[0] for line in read] == sources
    assert len(set(sources)) == streams
    for kept in ("[call variants/stdout] done", "[call variants/stderr] db: ok", "[call variants/stderr] password:"):
        assert kept in read
    if streams == 4:
        assert read[-3:] == ["[filter/stdout]   kept_as_it_is", "[filter/stdout] secret:", "[filter/stderr]   also_kept"]
    # What the chat shows the person is the answer itself.
    assert json.dumps(answer) == before
    assert "Zq9fakeWx7" in before
