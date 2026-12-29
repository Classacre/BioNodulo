"""Helpers shared by the wrapped-tool node tests in this folder."""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import Any

from bionodulo.core.paths import script_folder_made
from bionodulo.nodes.builtin.amas_family.adapter import AMAS_MODULE
from bionodulo.nodes.command_node import _shell_join
from tests.support.builtin_registry import shared_builtin_registry

# How AMAS starts its module (the code takes the working folder off the module path first).
AMAS_START = _shell_join(AMAS_MODULE)


def _node_class(node_id: str) -> type:
    node_class = shared_builtin_registry().get(node_id)
    assert node_class is not None, f"{node_id} is not registered"
    return node_class


def _script_in_its_own_folder(command: str) -> str:
    """``command``, which writes a script with a here-document and starts it, as the node renders it since the
    script gets a folder made for it (mktemp), which holds nothing else and is removed when the command ends; the
    script itself is unchanged."""
    match = re.fullmatch(r"(.*)cat > (\S+) <<'PY'\n(.*)\nPY\nPYTHONSAFEPATH=1 python \2", command, re.S)
    assert match is not None, command
    head, name, body = match.groups()
    return (
        f'{head}{script_folder_made(name.removesuffix(".py"))}'
        f"cat > \"$script_folder/{name}\" <<'PY' && PYTHONSAFEPATH=1 python \"$script_folder/{name}\"\n{body}\nPY"
    )


def _hyphy_started(command: str) -> str:
    """``command`` as a HyPhy node renders it since HyPhy starts with its installed library named.

    The library lookup of hyphy_family/absrel.py comes first, the .hyphyinit check goes right
    before the start of HyPhy (with whatever the node writes in front of the program: variable
    assignments, an mpirun prefix) and LIBPATH= right after the program; nothing else changes.
    """
    from bionodulo.nodes.builtin.hyphy_family.absrel import HYPHY_INIT_CHECK, HYPHY_LIBPATH, hyphy_library

    program = "HYPHYMPI" if " HYPHYMPI " in command else "hyphy"
    starts = ["${GALAXY_MPIRUN:-", "TOLERATE_NUMERICAL_ERRORS=1 hyphy ", "ENV='TOLERATE_NUMERICAL_ERRORS=1;' hyphy ",
              "&& hyphy ", "hyphy "]
    start = next(text for text in starts if text in command)
    assert command.count(start) == 1, command
    begin = command.index(start) + (3 if start.startswith("&& ") else 0)
    end = command.index(f"{program} ", begin) + len(program)
    return (
        f"{hyphy_library(program)} && {command[:begin]}{HYPHY_INIT_CHECK} && {command[begin:end]} {HYPHY_LIBPATH}"
        f"{command[end:]}"
    )


def _assert_staged_ucsc_command(command: str, output: str, executable: str) -> None:
    assert f"mkdir -p {output}/ucsc-home" in command
    assert f"{output}/ucsc-home/.hg.conf" in command
    assert f"HOME={output}/ucsc-home {executable}" in command


class _RecordingCommandContext:
    def __init__(self, node_dir: Path) -> None:
        self.node_dir = node_dir
        self.commands: list[str | list[str]] = []

    async def run_command(self, cmd: str | list[str], **_: Any) -> dict[str, Any]:
        self.commands.append(cmd)
        if isinstance(cmd, list):
            try:
                output_path = Path(cmd[cmd.index("-o") + 1])
            except (ValueError, IndexError):
                output_path = self.node_dir / "fastani.tsv"
        else:
            parts = shlex.split(cmd)
            if ">" in parts:
                redirect_index = len(parts) - 1 - parts[::-1].index(">")
                try:
                    output_path = Path(parts[redirect_index + 1])
                except IndexError:
                    output_path = self.node_dir / "fastani.tsv"
            else:
                output_path = self.node_dir / "fastani.tsv"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text("q1.fna\tr1.fna\t99.9\t1200\t1200\n", encoding="utf-8")
        output_path.with_suffix(output_path.suffix + ".matrix").write_text("2\nq1\t0\n", encoding="utf-8")
        output_path.with_suffix(output_path.suffix + ".visual").write_text("q1\tr1\t1\t1200\n", encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}


def _galaxy_helper(tmp_path: Path, *names: str) -> Path:
    """A folder outside the workspace holding Galaxy wrapper files BioNodulo does not ship, as a person sets it up."""
    folder = tmp_path / "galaxy tools"
    for name in names:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("# helper\n", encoding="utf-8")
    return folder.resolve()
