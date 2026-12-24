#!/usr/bin/env python3
"""Can the tools of every node be installed? Asks the solver, installs nothing.

Builds the manifest the app builds for a workflow that holds one node, for
each active builtin node, and has pixi solve every distinct one for linux-64.
A node is refused by the solver when it asks for a package no channel has, or
for versions that exclude each other. Needs the channels, so it is no part of
the test suite: ``.github/workflows/audit.yml`` runs it every week.

Usage::

    python scripts/check_node_environments.py
    python scripts/check_node_environments.py --state solved.json --write-names

``--state`` keeps every answer in a file, so that a run that was stopped goes
on where it was. ``--write-names`` also writes the packages the solver found
to ``tests/fixtures/conda_packages.json``, which a test compares with what the
nodes ask for.

Exit codes: 0 every node can get its tools, 1 some cannot, 2 the solver gave
no answer for some (no network, or too slow).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bionodulo.environments.pixi import get_pixi_path  # noqa: E402
from bionodulo.environments.plan import (  # noqa: E402
    DEFAULT_LOCK_PLATFORM,
    _manifest_text_for_plan,
    workflow_to_environment_plan,
)
from bionodulo.execution.subprocess_runner import sanitized_parent_env  # noqa: E402
from bionodulo.nodes.registry import NodeRegistry  # noqa: E402

NAMES_PATH = REPO_ROOT / "tests" / "fixtures" / "conda_packages.json"
SOLVE_TIMEOUT_S = 600

_PLATFORMS_LINE = re.compile(r"^platforms = \[.*?\]$", re.M)
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_NO_CANDIDATE = re.compile(r"No candidates were found for\s+(\S+)")
_NO_NETWORK = re.compile(
    r"error sending request|failed to (?:fetch|download|get)|dns error|connection (?:refused|reset)|timed out"
    r"|\b(?:429|50[0-4]) ",
    re.I,
)


@dataclass(frozen=True)
class Answer:
    """What the solver said about one manifest; ``solved`` is ``None`` when it said nothing."""

    solved: bool | None
    reason: str = ""


def manifests_of_nodes(registry: Any) -> dict[str, list[str]]:
    """The distinct manifests of all workflows of one active node, each with its nodes."""
    nodes_by_manifest: dict[str, list[str]] = defaultdict(list)
    for node_id, node_class in sorted(registry.all().items()):
        if node_class.DEPRECATED:
            continue
        workflow = {"nodes": [{"id": "node", "type": node_id, "params": {}}], "edges": []}
        plan = workflow_to_environment_plan(workflow, registry)
        if plan.all_packages:
            manifest = _PLATFORMS_LINE.sub(f'platforms = ["{DEFAULT_LOCK_PLATFORM}"]', _manifest_text_for_plan(plan))
            nodes_by_manifest[manifest].append(node_id)
    return dict(nodes_by_manifest)


def packages_of_manifest(manifest: str) -> set[str]:
    """The package names a manifest asks for, in every one of its environments."""
    document = tomllib.loads(manifest)
    names = set(document.get("dependencies", {}))
    for feature in document.get("feature", {}).values():
        names.update(feature["dependencies"])
    return names


def cause_of(output: str) -> str:
    """The solver's message as one line that is the same for every node with the same fault."""
    plain = re.sub(r"[│├└╰╭─▶×·┬]", " ", _ANSI.sub("", output))
    # The solver breaks its lines inside a name: "cute-" and "sv" on the next one.
    text = " ".join(re.sub(r"-\n\s*", "-", plain).split())
    if "duplicate key" in text:
        return "one package written twice"
    missing = sorted(set(_NO_CANDIDATE.findall(text)))
    if missing and "would require" not in text:
        return f"no channel has {', '.join(missing)}"
    if "cannot be installed" in text or "would require" in text:
        return "versions exclude each other"
    return f"other: {text[-160:]}"


def solve(pixi: str, manifest: str) -> Answer:
    """Have pixi solve *manifest*, once more when it gives no answer."""
    answer = _solve_once(pixi, manifest)
    return answer if answer.solved is not None else _solve_once(pixi, manifest)


def _solve_once(pixi: str, manifest: str) -> Answer:
    with tempfile.TemporaryDirectory(prefix="node-env-", ignore_cleanup_errors=True) as folder:
        path = Path(folder) / "pixi.toml"
        path.write_text(manifest, encoding="utf-8", newline="\n")
        try:
            done = subprocess.run(
                [pixi, "lock", "--manifest-path", str(path), "--no-progress", "--color", "never"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=SOLVE_TIMEOUT_S,
                env=sanitized_parent_env(),
            )
        except subprocess.TimeoutExpired:
            return Answer(None, f"no answer in {SOLVE_TIMEOUT_S} seconds")
        except OSError as error:
            return Answer(None, str(error))
    if done.returncode == 0:
        return Answer(True)
    output = done.stderr or done.stdout
    if _NO_NETWORK.search(output):
        return Answer(None, " ".join(_ANSI.sub("", output).split())[-300:])
    return Answer(False, f"{cause_of(output)}\n{_ANSI.sub('', output).strip()[-2500:]}")


def read_state(path: Path | None) -> dict[str, Answer]:
    """The answers of an earlier run by manifest, without those the solver never gave."""
    if path is None or not path.exists():
        return {}
    stored = json.loads(path.read_text(encoding="utf-8"))
    answers = {manifest: Answer(**answer) for manifest, answer in stored.items()}
    return {manifest: answer for manifest, answer in answers.items() if answer.solved is not None}


def write_state(path: Path, answers: Mapping[str, Answer]) -> None:
    part = path.with_name(f"{path.name}.part")
    part.write_text(
        json.dumps({manifest: asdict(answer) for manifest, answer in answers.items()}, indent=1),
        encoding="utf-8", newline="\n",
    )
    os.replace(part, path)


def solve_all(
    manifests: Iterable[str],
    ask: Callable[[str], Answer],
    *,
    jobs: int = 2,
    state: Path | None = None,
) -> dict[str, Answer]:
    """Solve every manifest *state* holds no answer for, *jobs* at a time."""
    wanted = list(manifests)
    known = read_state(state)
    answers = {manifest: known[manifest] for manifest in wanted if manifest in known}
    with ThreadPoolExecutor(jobs) as pool:
        waiting = {pool.submit(ask, manifest): manifest for manifest in wanted if manifest not in answers}
        for future in as_completed(waiting):
            answers[waiting[future]] = future.result()
            if state is not None:
                write_state(state, answers)
            if len(answers) % 25 == 0 or len(answers) == len(wanted):
                print(f"{len(answers)} of {len(wanted)} environments", flush=True)
    return answers


def report(nodes_by_manifest: Mapping[str, list[str]], answers: Mapping[str, Answer]) -> tuple[list[str], int]:
    """The lines of the summary, by cause, and the exit code."""
    refused: dict[str, list[str]] = defaultdict(list)
    unanswered: list[str] = []
    for manifest, nodes in nodes_by_manifest.items():
        answer = answers[manifest]
        if answer.solved is None:
            unanswered.extend(nodes)
        elif not answer.solved:
            refused[answer.reason.splitlines()[0]].extend(nodes)
    total = sum(len(nodes) for nodes in nodes_by_manifest.values())
    count = sum(len(nodes) for nodes in refused.values())
    lines = [
        f"{total} nodes need packages, in {len(nodes_by_manifest)} environments; "
        f"{count} cannot get their tools, {len(unanswered)} without an answer"
    ]
    for cause, nodes in sorted(refused.items(), key=lambda item: (-len(item[1]), item[0])):
        lines.append(f"{cause}: {', '.join(sorted(nodes))}")
    if unanswered:
        lines.append(f"no answer: {', '.join(sorted(unanswered))}")
    return lines, 1 if refused else 2 if unanswered else 0


def write_names(path: Path, answers: Mapping[str, Answer], today: date) -> None:
    """Record the package names of every environment the solver found a solution for."""
    names = set[str]().union(*(packages_of_manifest(manifest) for manifest, answer in answers.items() if answer.solved))
    document = {
        "written_by": "scripts/check_node_environments.py --write-names",
        "checked": today.isoformat(),
        "channels": ["conda-forge", "bioconda"],
        "platform": DEFAULT_LOCK_PLATFORM,
        "packages": sorted(names),
    }
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--state", type=Path, help="JSON file that keeps the answers between runs")
    parser.add_argument("--jobs", type=int, default=2, help="how many environments to solve at a time")
    parser.add_argument("--write-names", action="store_true", help=f"write {NAMES_PATH.relative_to(REPO_ROOT).as_posix()}")
    args = parser.parse_args(argv)

    pixi = get_pixi_path()
    if pixi is None:
        print("pixi executable not found; install it first", file=sys.stderr)
        return 2
    registry = NodeRegistry.create_isolated()
    registry.load_builtin_nodes()
    nodes_by_manifest = manifests_of_nodes(registry)
    answers = solve_all(nodes_by_manifest, lambda manifest: solve(str(pixi), manifest), jobs=args.jobs, state=args.state)
    lines, code = report(nodes_by_manifest, answers)
    print("\n".join(lines))
    if args.write_names:
        write_names(NAMES_PATH, answers, date.today())
    return code


if __name__ == "__main__":
    raise SystemExit(main())
