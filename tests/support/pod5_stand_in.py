"""A small stand-in for the pod5 library and for the environment that carries it.

The POD5 Subset step starts its program in the workflow's environment, which no
test installs. Here a "POD5 file" is a JSON list of read ids, and a small script
takes the place of ``pixi run ... --``.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from bionodulo.execution.engine.context import ExecutionContext

# While this names a file, every read appends one byte to it and then waits a moment.
SLOW_READS = "POD5_STAND_IN_SLOW_READS"

POD5_MODULE = f'''
import json
import os
import time


class ReadRecord:
    def __init__(self, read_id):
        self.read_id = read_id

    def to_read(self):
        return Read(self.read_id)


class Read:
    def __init__(self, read_id):
        self.read_id = read_id


class _File:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        pass


class Reader(_File):
    def __init__(self, path):
        with open(path, encoding="utf-8") as handle:
            self._read_ids = json.load(handle)

    @property
    def num_reads(self):
        return len(self._read_ids)

    def reads(self):
        ticks = os.environ.get("{SLOW_READS}")
        for read_id in self._read_ids:
            if ticks:
                with open(ticks, "ab") as handle:
                    handle.write(b".")
                time.sleep(0.02)
            yield ReadRecord(read_id)


class Writer(_File):
    def __init__(self, path):
        self._handle = open(path, "x", encoding="utf-8")
        self._read_ids = []

    def add_read(self, read):
        assert isinstance(read, Read), "Writer.add_read takes a Read, not the reader's record"
        self._read_ids.append(read.read_id)

    def close(self):
        json.dump(self._read_ids, self._handle)
        self._handle.close()
'''

# A reader of a file whose footer does not say how many reads it holds.
POD5_MODULE_WITHOUT_COUNT = f"{POD5_MODULE}\n\ndel Reader.num_reads\n"

# "pixi run ... --": it starts what follows "--", with this interpreter as the environment's Python.
ENVIRONMENT_START = """
import subprocess
import sys

command = sys.argv[sys.argv.index("--") + 1:]
if command[0] == "python":
    command[0] = sys.executable
sys.exit(subprocess.call(command))
"""


def step_context(node_dir: Path, env_prefix: list[str] | None = None) -> ExecutionContext:
    """The context the engine hands to a POD5 Subset step that works in *node_dir*."""
    node_dir.mkdir(parents=True, exist_ok=True)
    return ExecutionContext(
        run_id="run",
        node_id="subset",
        node_type="pod5_subset",
        node_dir=node_dir,
        workspace_dir=node_dir.parent,
        params={},
        api_secrets={},
        emit=lambda *_: None,
        cancel_event=asyncio.Event(),
        env_prefix=list(env_prefix or []),
    )


def install_pod5_stand_in(folder: Path, monkeypatch: pytest.MonkeyPatch, module: str = POD5_MODULE) -> None:
    """Make every Python started from here on import *module* as pod5, before an installed one."""
    library = folder / "stand-in library"
    library.mkdir(parents=True)
    (library / "pod5.py").write_text(module, encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(library))


def stand_in_environment(
    folder: Path, monkeypatch: pytest.MonkeyPatch, module: str = POD5_MODULE
) -> ExecutionContext:
    """A step's context in *folder* whose environment is the stand-in, with *module* as its pod5."""
    install_pod5_stand_in(folder, monkeypatch, module)
    start = folder / "environment.py"
    start.write_text(ENVIRONMENT_START, encoding="utf-8")
    return step_context(folder / "step", [sys.executable, str(start), "--"])
