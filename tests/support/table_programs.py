"""The programs behind the table steps, for a test that runs such a step.

awk, sort, join and paste come with the shell that every test machine has. GNU
datamash does not, so ``datamash_1_9.json`` holds what datamash 1.9 made of the
tables of the tests. Where datamash is installed it runs itself, and with
RECORD_DATAMASH=1 its answers go into the file.
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from bionodulo.execution.posix_shell import posix_shell_program

DATAMASH = shutil.which("datamash")
RECORDS = Path(__file__).with_name("datamash_1_9.json")
RECORDED: dict[tuple[str, str], str | None] = {
    (record["command"], record["given"]): record["gave"] for record in json.loads(RECORDS.read_text("utf-8"))
}
# So many shells at a time: each starts some fifteen programs, which takes a second on Windows.
SHELLS = ThreadPoolExecutor(max_workers=4)


def _in_a_shell(command: str, cwd: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([posix_shell_program(), "-c", command], cwd=cwd, capture_output=True, text=True, timeout=60)


def _datamash(command: str, given: str) -> str | None:
    """What datamash writes for the table *given*, or None where it stops."""
    if DATAMASH:
        ran = subprocess.run(shlex.split(command), input=given.encode("utf-8", "surrogateescape"), capture_output=True, timeout=30)
        gave = None if ran.returncode else ran.stdout.decode("utf-8", "surrogateescape")
        if os.environ.get("RECORD_DATAMASH"):
            RECORDED[command, given] = gave
            records = [json.dumps({"command": c, "given": g, "gave": w}) for (c, g), w in sorted(RECORDED.items())]
            RECORDS.write_text("[\n" + ",\n".join(records) + "\n]\n", encoding="utf-8", newline="\n")
        return gave
    assert (command, given) in RECORDED, f"Run this test with datamash 1.9 and RECORD_DATAMASH=1: {command} of {given!r}"
    return RECORDED[command, given]


class TableStep(SimpleNamespace):
    """The context of a step that hands a table to such a program: what ran, and what the step said."""

    def __init__(self, node_dir: Path) -> None:
        super().__init__(node_dir=node_dir, commands=[], said=[])

    def log(self, level: str, message: str) -> None:
        self.said.append((level, message))

    async def run_command(self, command: str, cwd: str | Path, **_options: Any) -> dict[str, Any]:
        self.commands.append(command)
        if command.startswith("datamash "):
            asked, _, files = command.partition(" < ")
            given, _, result = shlex.split(files)
            gave = _datamash(asked, Path(given).read_bytes().decode("utf-8", "surrogateescape"))
            Path(result).write_bytes((gave or "").encode("utf-8", "surrogateescape"))
            return {"returncode": 1 if gave is None else 0, "stderr": "datamash stopped"}
        ran = await asyncio.get_running_loop().run_in_executor(SHELLS, _in_a_shell, command, cwd)
        return {"returncode": ran.returncode, "stderr": ran.stderr}
