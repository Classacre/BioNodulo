#!/usr/bin/env python3
"""Can the tools of every node be installed? Asks the solver, installs nothing.

Builds the manifest the app builds for a workflow that holds one node, for
each active builtin node, and has pixi solve every distinct one for linux-64.
A node is refused by the solver when it asks for a package no channel has, or
for versions that exclude each other. Needs the channels, so it is no part of
the test suite: ``.github/workflows/audit.yml`` runs it every week.

It also solves every named environment with all its nodes in one workflow.
That is the proof that no choice of nodes can fail inside an environment: a
workflow may hold any of them, and a package set that solves still solves when
one of its packages is taken out.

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
from collections.abc import Callable, Iterable, Iterator, Mapping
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
    node_environment_identity,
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


def _manifest_of(node_ids: Iterable[str], registry: Any) -> str | None:
    """The manifest of a workflow holding *node_ids*, or ``None`` when it needs no package."""
    workflow = {
        "nodes": [{"id": f"node{index}", "type": node_id, "params": {}} for index, node_id in enumerate(node_ids)],
        "edges": [],
    }
    plan = workflow_to_environment_plan(workflow, registry)
    if not plan.all_packages:
        return None
    return _PLATFORMS_LINE.sub(f'platforms = ["{DEFAULT_LOCK_PLATFORM}"]', _manifest_text_for_plan(plan))


def _active_nodes(registry: Any) -> list[tuple[str, Any]]:
    return [(node_id, node) for node_id, node in sorted(registry.all().items()) if not node.DEPRECATED]


def manifests_of_nodes(registry: Any) -> dict[str, list[str]]:
    """The distinct manifests of all workflows of one active node, each with its nodes."""
    nodes_by_manifest: dict[str, list[str]] = defaultdict(list)
    for node_id, _node_class in _active_nodes(registry):
        manifest = _manifest_of([node_id], registry)
        if manifest is not None:
            nodes_by_manifest[manifest].append(node_id)
    return dict(nodes_by_manifest)


def manifests_of_named_environments(registry: Any) -> dict[str, list[str]]:
    """The manifest of one workflow per named environment, holding all of that environment's nodes.

    A person may put any of them in one workflow, and the solver must not
    refuse that. Most of these manifests are the ones of single nodes again
    (an environment of one node); the rest are what this adds to the check.
    """
    members: dict[str, list[str]] = defaultdict(list)
    for node_id, _node_class in _active_nodes(registry):
        identity = node_environment_identity({"type": node_id}, registry)
        if identity is not None and identity["name"] != "default":
            members[identity["name"]].append(node_id)
    by_manifest: dict[str, list[str]] = defaultdict(list)
    for name, node_ids in sorted(members.items()):
        manifest = _manifest_of(node_ids, registry)
        if manifest is not None:
            by_manifest[manifest].append(f"environment {name} with all its nodes")
    return dict(by_manifest)


def manifests_to_solve(registry: Any) -> dict[str, list[str]]:
    """Every manifest the check asks about, each with what it stands for."""
    everything: dict[str, list[str]] = defaultdict(list)
    for source in (manifests_of_nodes(registry), manifests_of_named_environments(registry)):
        for manifest, names in source.items():
            everything[manifest].extend(names)
    return dict(everything)


def _dependencies_of_manifest(manifest: str) -> Iterator[tuple[str, Any]]:
    """Every dependency of a manifest, in every one of its environments."""
    document = tomllib.loads(manifest)
    yield from document.get("dependencies", {}).items()
    for feature in document.get("feature", {}).values():
        yield from feature["dependencies"].items()


def packages_of_manifest(manifest: str) -> set[str]:
    """The package names a manifest asks for, in every one of its environments."""
    return {name for name, _constraint in _dependencies_of_manifest(manifest)}


def exact_versions_of_manifest(manifest: str) -> dict[str, set[str]]:
    """The exact versions a manifest asks for, by package.

    A range, a wildcard and a bare ``*`` leave the choice to the solver and
    say nothing about one version being in the channels.
    """
    versions: dict[str, set[str]] = defaultdict(set)
    for name, constraint in _dependencies_of_manifest(manifest):
        version = constraint if isinstance(constraint, str) else str(constraint.get("version", "*"))
        version = version.removeprefix("==").strip()
        if version and not any(character in version for character in "*<>=,| "):
            versions[name].add(version)
    return dict(versions)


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
    """The lines of the summary, by cause, and the exit code.

    A manifest stands for one node or for a whole named environment; both are
    named by the lines the same way.
    """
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
        f"{total} nodes and whole environments need packages, in {len(nodes_by_manifest)} environments; "
        f"{count} cannot get their tools, {len(unanswered)} without an answer"
    ]
    for cause, nodes in sorted(refused.items(), key=lambda item: (-len(item[1]), item[0])):
        lines.append(f"{cause}: {', '.join(sorted(nodes))}")
    if unanswered:
        lines.append(f"no answer: {', '.join(sorted(unanswered))}")
    return lines, 1 if refused else 2 if unanswered else 0


def write_names(path: Path, answers: Mapping[str, Answer], today: date) -> None:
    """Record the package names and exact versions of every environment the solver solved.

    ``packages`` says which names a channel has; ``versions`` says which exact
    versions of them the solver accepted, so a test without a network can hold
    every pinned version of the library to something the channels really had.
    """
    solved = [manifest for manifest, answer in answers.items() if answer.solved]
    names = set[str]().union(set(), *(packages_of_manifest(manifest) for manifest in solved))
    versions: dict[str, set[str]] = defaultdict(set)
    for manifest in solved:
        for package, found in exact_versions_of_manifest(manifest).items():
            versions[package].update(found)
    document = {
        "written_by": "scripts/check_node_environments.py --write-names",
        "checked": today.isoformat(),
        "channels": ["conda-forge", "bioconda"],
        "platform": DEFAULT_LOCK_PLATFORM,
        "packages": sorted(names),
        "versions": {package: sorted(found) for package, found in sorted(versions.items())},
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
    nodes_by_manifest = manifests_to_solve(registry)
    answers = solve_all(nodes_by_manifest, lambda manifest: solve(str(pixi), manifest), jobs=args.jobs, state=args.state)
    lines, code = report(nodes_by_manifest, answers)
    print("\n".join(lines))
    if args.write_names:
        write_names(NAMES_PATH, answers, date.today())
    return code


if __name__ == "__main__":
    raise SystemExit(main())
