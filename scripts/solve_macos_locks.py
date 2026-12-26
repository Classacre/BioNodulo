#!/usr/bin/env python
"""Determine, by solving, which platforms each committed environment supports.

Predicting macOS support from a table of package names does not work. Three
separate mechanisms defeat it:

  * a version pin with no macOS build for that exact version (blast 2.17.0
    publishes osx-arm64 for other versions, just not that one);
  * a pinned build string that only exists on linux (macs2 py311hdad781d_1);
  * a transitive dependency that runs out of candidates several levels down
    (bcftools 1.24 -> htslib >=1.24 -> no osx-64 build).

Only the solver knows. So this script asks it: for each committed lock, try the
widest platform set, drop whichever macOS platform fails, and record the result
in bionodulo/environments/platform_support.py. Manifest rendering then reads
that recorded answer, which keeps it a pure function of the package set while
making the answer a proven one.

Every solve happens in a temporary copy of the lock bundle, so a report, a
check or an interrupted run leaves the committed manifests and locks alone.
Run after changing any pinned version:

    python -m scripts.solve_macos_locks            # report only
    python -m scripts.solve_macos_locks --check    # fail if the table is out of date
    python -m scripts.solve_macos_locks --write    # update the table and the bundles

An environment without a committed lock for a Mac is solved on the Mac that
wants it. What such a Mac gets is asked with

    python -m scripts.solve_macos_locks --library

for each step alone and for each template (some 20 minutes). The table of
templates in the user documentation (getting-started/templates) is written
from it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path

from bionodulo.environments.pixi import get_pixi_path
from bionodulo.environments.plan import (
    MAC_PLATFORMS,
    WorkflowEnvironmentPlan,
    manifest_text,
    nodes_at_every_level,
    runs_on,
    workflow_to_environment_plan,
)
from bionodulo.environments.provision import tools_refused_for
from bionodulo.nodes.registry import NodeRegistry

REPO = Path(__file__).resolve().parents[1]
LOCKS = REPO / "bionodulo" / "environments" / "locks"
TABLE = REPO / "bionodulo" / "environments" / "platform_support.py"
TEMPLATES = REPO / "templates"

BASE = "linux-64"
OPTIONAL = MAC_PLATFORMS
SOLVE_TIMEOUT_S = 1800
# What the report says of a step that no Mac can run, whatever is installed (``LINUX_ONLY`` of its class).
LINUX_ONLY = "runs on Linux only"

_PLATFORMS_LINE = re.compile(r"^platforms = \[.*?\]$", re.M)


def _pixi() -> str:
    pixi = get_pixi_path()
    if pixi is None:
        raise SystemExit("pixi executable not found; install it first")
    return str(pixi)


def _set_platforms(manifest: Path, platforms: list[str]) -> None:
    text = manifest.read_text(encoding="utf-8")
    rendered = ", ".join(f'"{p}"' for p in platforms)
    manifest.write_text(
        _PLATFORMS_LINE.sub(f"platforms = [{rendered}]", text, count=1), encoding="utf-8", newline="\n"
    )


def _solves(pixi: str, manifest: Path) -> bool:
    result = subprocess.run(
        [pixi, "lock", "--manifest-path", str(manifest)],
        capture_output=True,
        text=True,
        timeout=SOLVE_TIMEOUT_S,
    )
    return result.returncode == 0


def _supported_platforms(pixi: str, manifest: Path) -> list[str]:
    """Widest platform set that actually solves, always including linux-64.

    Each optional platform is tested on its own against linux-64 before any are
    combined. Narrowing a single list from the end would lose valid
    combinations: bismark solves on osx-arm64 but not osx-64, so dropping the
    last entry first would discard Apple Silicon support that exists.
    """
    _set_platforms(manifest, [BASE])
    if not _solves(pixi, manifest):
        raise SystemExit(f"{manifest.parent.name} no longer solves for {BASE}")

    supported = []
    for platform in OPTIONAL:
        _set_platforms(manifest, [BASE, platform])
        if _solves(pixi, manifest):
            supported.append(platform)

    # Solving each in isolation does not guarantee they solve together: pixi
    # resolves the manifest as a unit and a shared dependency can be pinned to
    # incompatible builds. Verify the union, and fall back if it fails.
    if len(supported) > 1:
        _set_platforms(manifest, [BASE, *supported])
        if not _solves(pixi, manifest):
            print(f"  {manifest.parent.name}: platforms conflict, keeping {supported[0]}")
            supported = supported[:1]

    result = [BASE, *supported]
    _set_platforms(manifest, result)
    if not _solves(pixi, manifest):  # pragma: no cover - defensive
        raise SystemExit(f"{manifest.parent.name} failed to re-solve its final set")
    return result


def _solve_bundle(pixi: str, bundle: Path, *, write: bool) -> list[str]:
    """The platforms of one lock bundle; with *write*, the bundle solved for them replaces it."""
    with tempfile.TemporaryDirectory(prefix="macos-lock-", ignore_cleanup_errors=True) as scratch:
        copy = Path(scratch) / bundle.name
        shutil.copytree(bundle, copy)
        platforms = _supported_platforms(pixi, copy / "pixi.toml")
        if write:
            for name in ("pixi.toml", "pixi.lock"):
                shutil.copyfile(copy / name, bundle / name)
    return platforms


def _render_table(support: dict[str, list[str]]) -> str:
    lines = [
        '"""Platforms each committed environment is proven to solve for.',
        "",
        "GENERATED by scripts/solve_macos_locks.py -- do not edit by hand.",
        "",
        "Keyed by environment id (the package-set hash used for lock directory",
        "names). An id absent from this table falls back to linux-64 only, so a",
        "new environment is cloud-runnable before anyone has solved it for macOS.",
        "A Mac this table does not name solves the environment for itself.",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "ENVIRONMENT_PLATFORMS: dict[str, tuple[str, ...]] = {",
    ]
    for env_id in sorted(support):
        rendered = ", ".join(f'"{p}"' for p in support[env_id])
        lines.append(f'    "{env_id}": ({rendered},),')
    lines.extend(("}", ""))
    return "\n".join(lines)


def _missing_on(pixi: str, plan: WorkflowEnvironmentPlan, platform: str) -> str:
    """What keeps *plan* from being installed on *platform*; empty when nothing does."""
    with tempfile.TemporaryDirectory(prefix="macos-library-", ignore_cleanup_errors=True) as scratch:
        manifest = Path(scratch) / "pixi.toml"
        manifest.write_text(manifest_text(plan, [platform]), encoding="utf-8", newline="\n")
        if _solves(pixi, manifest):
            return ""
    groups = asyncio.run(tools_refused_for(plan, platform))
    return ", ".join(" beside ".join(group) for group in groups) or "no answer"


def _report_library(pixi: str) -> None:
    """Print for each Mac which templates and how many steps get their tools there, and what the others lack."""
    registry = NodeRegistry.create_isolated()
    registry.load_builtin_nodes()
    steps: dict[WorkflowEnvironmentPlan, list[str]] = defaultdict(list)
    for node_id, node_class in sorted(registry.all().items()):
        plan = workflow_to_environment_plan({"nodes": [{"id": "step", "type": node_id}]}, registry)
        if plan.all_packages and not node_class.DEPRECATED:
            steps[plan].append(node_id)
    templates = {
        path.stem: json.loads(path.read_text(encoding="utf-8")) for path in sorted(TEMPLATES.glob("*.json"))
    }
    for platform in OPTIONAL:
        print(f"\n{platform}, templates", flush=True)
        for name, workflow in templates.items():
            plan = workflow_to_environment_plan(workflow, registry, platform)
            missing = _missing_on(pixi, plan, platform) if plan.all_packages else ""
            types = dict.fromkeys(node["type"] for node in nodes_at_every_level(workflow))
            left_out = [node_type for node_type in types if not runs_on(registry.get(node_type), platform)]
            but = f", but {', '.join(left_out)}: {LINUX_ONLY}" if left_out else ""
            print(f"  {name}: {f'no ({missing})' if missing else 'yes'}{but}", flush=True)
        lacking: dict[str, list[str]] = defaultdict(list)
        for plan, all_ids in steps.items():
            node_ids = [node_id for node_id in all_ids if runs_on(registry.get(node_id), platform)]
            if len(node_ids) < len(all_ids):
                lacking[LINUX_ONLY].extend(node_id for node_id in all_ids if node_id not in node_ids)
            if not node_ids:
                continue
            missing = _missing_on(pixi, plan, platform)
            if missing:
                lacking[missing].extend(node_ids)
        total, without = sum(map(len, steps.values())), sum(map(len, lacking.values()))
        print(f"{platform}, steps: {total - without} of {total} get their tools; the others lack", flush=True)
        for missing, node_ids in sorted(lacking.items(), key=lambda item: (-len(item[1]), item[0])):
            print(f"  {missing}: {', '.join(node_ids)}", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="update the generated table and the lock bundles")
    mode.add_argument("--check", action="store_true", help="exit 1 if the generated table is out of date")
    mode.add_argument("--library", action="store_true", help="report what a Mac gets of every step and template")
    args = parser.parse_args(argv)

    pixi = _pixi()
    if args.library:
        _report_library(pixi)
        return 0
    manifests = sorted(LOCKS.glob("*/pixi.toml"))
    if not manifests:
        raise SystemExit(f"no committed locks under {LOCKS}")

    support: dict[str, list[str]] = {}
    for manifest in manifests:
        env_id = manifest.parent.name
        support[env_id] = _solve_bundle(pixi, manifest.parent, write=args.write)
        print(f"{env_id}  {', '.join(support[env_id])}", flush=True)

    both = sum(1 for p in support.values() if len(p) == 3)
    intel = sum(1 for p in support.values() if p == [BASE, "osx-64"])
    print(
        f"\n{len(support)} environments: {both} all platforms, "
        f"{intel} linux+intel-mac, {len(support) - both - intel} linux only"
    )

    if args.write:
        TABLE.write_text(_render_table(support), encoding="utf-8", newline="\n")
        print(f"wrote {TABLE.name}")
    elif args.check and TABLE.read_text(encoding="utf-8") != _render_table(support):
        print(f"{TABLE.name} is out of date. Run: python -m scripts.solve_macos_locks --write")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
