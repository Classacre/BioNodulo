"""A Mac installs the tools of any workflow, as far as the tools exist for it.

The committed locks cover some shipped templates for a Mac. For every other
set of tools the Mac asks the solver itself, with a manifest that names its
own platform; the committed manifests, the environment ids and all that Linux
and the cloud do stay as they are. When the solver refuses, the tools in the
way are named, in the message and in the next look at the workflow.

One test does it for real and needs a Mac and the internet. It runs with
``BIONODULO_INSTALL_ON_THIS_MAC=1``, as in the macOS job of
``.github/workflows/ci.yml``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
import tomllib
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.environments import lockfiles, pixi, provision, store
from bionodulo.environments.custom_steps import NamedVersion, named_versions_note
from bionodulo.environments.lockfiles import (
    environment_lock_available,
    materialize_committed_environment,
    set_lock_cache,
)
from bionodulo.environments.plan import (
    MAC_PLATFORMS,
    WorkflowEnvironmentPlan,
    _manifest_text_for_plan,
    generate_environment_manifest,
    get_environment_plan_id,
    needs_own_solve,
)
from bionodulo.environments.platform_support import ENVIRONMENT_PLATFORMS

LOCKS = Path(lockfiles.__file__).with_name("locks")
SAMTOOLS = WorkflowEnvironmentPlan(default_packages=("samtools",))
# In no table, with a tool in an environment of its own.
OWN_TOOLS = WorkflowEnvironmentPlan(
    default_packages=("fastp", "seqkit"), named_environments=(("manta", ("manta",)),),
)
ARM = "osx-arm64"


def _plan_of(manifest: Path) -> WorkflowEnvironmentPlan:
    document = tomllib.loads(manifest.read_text(encoding="utf-8"))
    return WorkflowEnvironmentPlan(
        default_packages=tuple(document.get("dependencies", {})),
        named_environments=tuple(
            (name, tuple(feature["dependencies"])) for name, feature in document.get("feature", {}).items()
        ),
    )


def _platforms(manifest_text: str) -> list[str]:
    return tomllib.loads(manifest_text)["workspace"]["platforms"]


# A few committed locks were made for versions the app no longer asks for; no plan has their id today.
COMMITTED = {
    path.name: plan for path in sorted(LOCKS.iterdir())
    if get_environment_plan_id(plan := _plan_of(path / "pixi.toml")) == path.name
}


@pytest.fixture(autouse=True)
def _no_lock_cache() -> Iterator[None]:
    set_lock_cache(None)
    yield
    set_lock_cache(None)


@pytest.mark.parametrize("env_id", COMMITTED)
def test_a_committed_manifest_is_what_every_computer_it_covers_asks_for(env_id: str, tmp_path: Path) -> None:
    committed = (LOCKS / env_id / "pixi.toml").read_text(encoding="utf-8")
    plan = COMMITTED[env_id]
    covered = ENVIRONMENT_PLATFORMS.get(env_id, ("linux-64",))

    for platform in ("linux-64", "linux-aarch64", "win-64", *MAC_PLATFORMS):
        text = _manifest_text_for_plan(plan, platform)
        if platform in MAC_PLATFORMS and platform not in covered:
            # The same request, for this Mac alone.
            assert _platforms(text) == [platform]
            assert text.splitlines()[5:] == committed.splitlines()[5:]
            assert materialize_committed_environment(tmp_path / platform, plan, platform=platform) is None
            assert not (tmp_path / platform).exists()
            assert environment_lock_available(plan, platform=platform) is False
        else:
            assert text == committed
            assert materialize_committed_environment(tmp_path / platform, plan, platform=platform) is not None


def test_a_set_of_tools_in_no_table_is_asked_for_linux_everywhere_but_on_a_mac() -> None:
    env_id = get_environment_plan_id(OWN_TOOLS)

    assert _platforms(_manifest_text_for_plan(OWN_TOOLS)) == ["linux-64"]
    assert [
        platform for platform in ("linux-64", "linux-aarch64", "win-64", *MAC_PLATFORMS)
        if needs_own_solve(env_id, platform)
    ] == list(MAC_PLATFORMS)


def test_a_stored_lock_for_a_mac_has_to_belong_to_the_mac_s_manifest(tmp_path: Path) -> None:
    asked: list[tuple[str, str]] = []

    def cache(env_id: str, platform: str) -> tuple[str, bytes]:
        asked.append((env_id, platform))
        return _manifest_text_for_plan(OWN_TOOLS, ARM), b"version: 7\n"

    set_lock_cache(cache)

    assert materialize_committed_environment(tmp_path, OWN_TOOLS, platform=ARM) is not None
    assert asked == [(get_environment_plan_id(OWN_TOOLS), ARM)]
    with pytest.raises(RuntimeError, match="stale"):
        materialize_committed_environment(tmp_path, OWN_TOOLS, platform="osx-64")


# The answers of the solver ------------------------------------------------------------------------------------------

# As pixi 0.75.0 printed them for a Mac, read line by line.
HEAD = ["Error:   × failed to solve requirements of environment 'default' for platform 'osx-", "│ arm64'",
        "├─▶   × failed to solve the environment", "│"]
A_NAME_BROKEN_AT_ITS_HYPHEN = [
    *HEAD, "╰─▶ Cannot solve the request because of: No candidates were found for bx-", "python ==0.7.1.",
]
A_PINNED_BUILD = [
    " WARN Encountered ambiguous version specifier `2.2.9.1`, could be `2.2.9.1.*` but assuming you meant `==2.2.9.1`.",
    *HEAD, "╰─▶ Cannot solve the request because of: No candidates were found for macs2", "==2.2.9.1 py311hdad781d_1.",
]
ANY_VERSION = [
    *HEAD, "╰─▶ Cannot solve the request because of: No candidates were found for r-", "qgraph *.",
]
SOMETHING_IT_NEEDS = [
    *HEAD,
    "╰─▶ Cannot solve the request because of: bioconductor-ancombc ==1.4.0 cannot",
    "be installed because there are no viable options:",
    "└─ bioconductor-ancombc 1.4.0 would require",
    "└─ bioconductor-phyloseq >=1.38.0,<1.39.0, which cannot be installed",
    "because there are no viable options:",
    "└─ bioconductor-phyloseq 1.38.0 would require",
    "└─ bioconductor-biobase >=2.54.0,<2.55.0, for which no",
    "candidates were found.",
]
A_RANGE = [
    *HEAD,
    "╰─▶ Cannot solve the request because of: python >=3.9,<3.10 cannot be installed",
    "because there are no viable options:",
    "└─ python 3.9.23 would require",
    "└─ libzlib >=1.2,<1.3, for which no candidates were found.",
]
ALONE_UNDER_THE_HEADING = [
    *HEAD,
    "╰─▶ Cannot solve the request because of: The following packages are",
    "incompatible",
    "└─ compleasm ==0.2.6 cannot be installed because there are no viable",
    "options:",
    "└─ compleasm 0.2.6 would require",
    "├─ sepp *, which cannot be installed because there are no viable",
    "options:",
    "│  ├─ sepp 4.5.6 would require",
]
TWO_THAT_EXCLUDE_EACH_OTHER = [
    *HEAD,
    "╰─▶ Cannot solve the request because of: The following packages are",
    "incompatible",
    "├─ samtools ==1.23.1 can be installed with any of the following options:",
    "│  └─ samtools 1.23.1 would require",
    "│     └─ htslib >=1.23.1,<1.24.0a0, which can be installed with any of",
    "the following options:",
    "│        └─ htslib 1.23.1",
    "└─ ivar ==1.4.4 cannot be installed because there are no viable options:",
    "└─ ivar 1.4.4 would require",
    "└─ htslib >=1.21,<1.22.0a0, which cannot be installed because",
    "there are no viable options:",
]


@pytest.mark.parametrize("lines, tools", [
    (A_NAME_BROKEN_AT_ITS_HYPHEN, ["bx-python ==0.7.1"]),
    (A_PINNED_BUILD, ["macs2 ==2.2.9.1"]),
    (ANY_VERSION, ["r-qgraph *"]),
    (SOMETHING_IT_NEEDS, ["bioconductor-ancombc ==1.4.0"]),
    (A_RANGE, ["python >=3.9,<3.10"]),
    (ALONE_UNDER_THE_HEADING, ["compleasm ==0.2.6"]),
    (TWO_THAT_EXCLUDE_EACH_OTHER, ["samtools ==1.23.1", "ivar ==1.4.4"]),
    (["Error:   × failed to fetch repodata", "╰─▶ error sending request for url (https://conda.anaconda.org/)"], []),
])
def test_the_tools_in_the_way_are_read_from_pixi_s_words(lines: list[str], tools: list[str]) -> None:
    assert pixi.refused_tools(lines) == tools


def test_a_person_reads_which_tools_and_what_to_do() -> None:
    assert pixi.explain_refused_tools([["manta 1.6.0"], ["samtools 1.23.1", "fastp 0.24.0"], ["angsd 0.940"]], ARM) == (
        "Not available for this Mac (Apple Silicon): manta 1.6.0, angsd 0.940. "
        "These cannot be installed together on this Mac (Apple Silicon): samtools 1.23.1, fastp 0.24.0. "
        "Run the workflow on the cloud, or take out the steps that need them."
    )
    assert pixi.explain_refused_tools([["samtools 1.23.1", "fastp 0.24.0"]], "osx-64") == (
        "These cannot be installed together on this Mac (Intel): samtools 1.23.1, fastp 0.24.0. "
        "Run the workflow on the cloud, or put the steps that need them into separate workflows."
    )


# Installing ---------------------------------------------------------------------------------------------------------


class _Pixi:
    """Stands in for ``pixi lock`` and ``pixi install`` on a Mac.

    The solver has none of *missing* and refuses *apart* side by side. Like
    the real one it stops at the first thing in its way.
    """

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, *, host: str = ARM, missing: tuple[str, ...] = (),
        apart: tuple[str, str] | None = None, offline: bool = False,
    ) -> None:
        self.missing, self.apart, self.offline = missing, apart, offline
        self.solved: list[dict[str, Any]] = []
        self.installed: list[tuple[list[str], bool]] = []
        monkeypatch.setattr(pixi, "host_conda_subdir", lambda: host)
        monkeypatch.setattr(pixi, "has_pinned_pixi", lambda: True)
        monkeypatch.setattr(pixi, "run_pixi_lock", self.lock)
        monkeypatch.setattr(pixi, "run_pixi_install", self.install)

    async def lock(
        self, env_dir: str | Path, *, explain: Callable[[list[str]], str] = pixi.explain_incompatible_tools, **_: Any,
    ) -> tuple[bool, str]:
        manifest = tomllib.loads((Path(env_dir) / "pixi.toml").read_text(encoding="utf-8"))
        assert not (Path(env_dir) / "pixi.lock").exists(), "the lock of another manifest was left in place"
        self.solved.append(manifest)
        lines = self._refusal(manifest)
        if lines:
            sentence = explain(lines)
            return False, f"pixi lock failed: {sentence}{lines[-1]}"
        (Path(env_dir) / "pixi.lock").write_text("version: 7\n", encoding="utf-8")
        return True, "Lockfile updated"

    def _refusal(self, manifest: dict[str, Any]) -> list[str]:
        if self.offline:
            return ["error sending request for url"]
        features = [feature["dependencies"] for feature in manifest.get("feature", {}).values()]
        for dependencies in (manifest["dependencies"], *features):
            for name, version in dependencies.items():
                if name in self.missing:
                    wanted = version if version == "*" else f"=={version.removeprefix('==')}"
                    return [f"╰─▶ Cannot solve the request because of: No candidates were found for {name} {wanted}."]
            if self.apart is not None and set(self.apart) <= set(dependencies):
                return [
                    "╰─▶ Cannot solve the request because of: The following packages are incompatible",
                    *(f"├─ {name} =={dependencies[name].removeprefix('==')} cannot be installed because" for name in self.apart),
                ]
        return []

    async def install(self, env_dir: str | Path, *, locked: bool, **_: Any) -> tuple[bool, str]:
        text = (Path(env_dir) / "pixi.toml").read_text(encoding="utf-8")
        self.installed.append((_platforms(text), locked))
        for name in ("default", *tomllib.loads(text).get("environments", {})):
            (Path(env_dir) / ".pixi" / "envs" / name / "bin").mkdir(parents=True, exist_ok=True)
        return True, "Environment installed"


@pytest.mark.asyncio
@pytest.mark.parametrize("host", MAC_PLATFORMS)
async def test_a_mac_solves_a_workflow_of_its_own_for_itself(
    host: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    solver = _Pixi(monkeypatch, host=host)
    # What an earlier release left when it refused: a lock for Linux.
    generate_environment_manifest(tmp_path, OWN_TOOLS)
    (tmp_path / "pixi.lock").write_text("a lock for linux-64\n", encoding="utf-8")

    result = await provision.provision(OWN_TOOLS, tmp_path, allow_solve=True)

    assert result == provision.ProvisionResult(True, "Environment installed")
    assert solver.installed == [([host], False)]
    assert (tmp_path / "pixi.toml").read_text(encoding="utf-8") == _manifest_text_for_plan(OWN_TOOLS, host)
    assert not (tmp_path / "meta.json").exists()

    again = await provision.provision(OWN_TOOLS, tmp_path, allow_solve=True)

    assert again.ok is True
    assert len(solver.solved) == len(solver.installed) == 1


@pytest.mark.asyncio
async def test_a_mac_solves_a_template_that_is_locked_for_linux_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    solver = _Pixi(monkeypatch)
    locked_for_linux = next(env_id for env_id in COMMITTED if ENVIRONMENT_PLATFORMS.get(env_id) == ("linux-64",))

    result = await provision.provision(COMMITTED[locked_for_linux], tmp_path, allow_solve=True)

    assert result.ok is True
    assert solver.installed == [([ARM], False)]


@pytest.mark.asyncio
async def test_a_mac_takes_the_committed_lock_that_covers_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    solver = _Pixi(monkeypatch)
    covered = next(env_id for env_id in COMMITTED if ARM in ENVIRONMENT_PLATFORMS.get(env_id, ()))

    result = await provision.provision(COMMITTED[covered], tmp_path, allow_solve=True)

    assert result.ok is True and result.lock_digest is not None
    assert solver.solved == []
    assert solver.installed == [(list(ENVIRONMENT_PLATFORMS[covered]), True)]


@pytest.mark.asyncio
@pytest.mark.parametrize("host", ["linux-64", "linux-aarch64", "win-64"])
async def test_every_other_computer_asks_for_linux_as_before(
    host: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    solver = _Pixi(monkeypatch, host=host, missing=("seqkit",))

    result = await provision.provision(OWN_TOOLS, tmp_path, allow_solve=True)

    assert (tmp_path / "pixi.toml").read_text(encoding="utf-8") == _manifest_text_for_plan(OWN_TOOLS)
    assert result.message.startswith("pixi lock failed: ")
    assert result.refused_tools == ()
    assert len(solver.solved) == 1
    assert not (tmp_path / "meta.json").exists()


@pytest.mark.asyncio
async def test_a_cloud_worker_never_solves_for_a_mac(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    solver = _Pixi(monkeypatch, host="linux-64")

    refused = await provision.provision(OWN_TOOLS, tmp_path / "own", allow_solve=False, platform="linux-64")
    installed = await provision.provision(SAMTOOLS, tmp_path / "samtools", allow_solve=False, platform="linux-64")

    assert "has no committed or cached Pixi lock" in refused.message
    assert installed.lock_digest is not None
    assert solver.solved == []


@pytest.mark.asyncio
async def test_every_tool_in_the_way_is_named_in_every_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _Pixi(monkeypatch, missing=("angsd", "manta", "delly"), apart=("fastp", "samtools"))
    plan = WorkflowEnvironmentPlan(
        default_packages=("angsd", "delly", "fastp", "samtools"), named_environments=(("manta", ("manta",)),),
    )
    steps: list[str] = []

    result = await provision.provision(plan, tmp_path, allow_solve=True, on_step=steps.append)

    assert [[tool.split(" ")[0] for tool in group] for group in result.refused_tools] == [
        ["angsd"], ["delly"], ["fastp", "samtools"], ["manta"],
    ]
    assert result.ok is False
    assert result.message == pixi.explain_refused_tools(result.refused_tools, ARM)
    assert "manta 1.6.0" in result.message and "==" not in result.message
    assert steps[-1] == provision.FINDING_REFUSED_TOOLS
    assert store.remembered_refusal(tmp_path, ARM) == [list(group) for group in result.refused_tools]
    assert store.remembered_refusal(tmp_path, "osx-64") == []


@pytest.mark.asyncio
async def test_a_version_of_a_person_s_own_step_is_asked_for_and_explained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    solver = _Pixi(monkeypatch, missing=("manta", "seqkit"))
    own = (NamedVersion("default", "seqkit", "==0.1", ("my_step",)), NamedVersion("manta", "manta", "==9.9", ("my_step",)))

    result = await provision.provision(replace(OWN_TOOLS, named_versions=own), tmp_path, allow_solve=True)

    assert result.refused_tools == (("seqkit 0.1",), ("manta 9.9",))
    assert [manifest["dependencies"].get("seqkit", "left out") for manifest in solver.solved] == [
        "==0.1", "==0.1", "left out", "left out",
    ]
    assert result.message == f"{pixi.explain_refused_tools(result.refused_tools, ARM)} {named_versions_note(own)}"


@pytest.mark.asyncio
async def test_the_first_answer_is_kept_when_there_is_no_time_for_more(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    solver = _Pixi(monkeypatch, missing=("manta", "seqkit"))
    monkeypatch.setattr(provision, "_REFUSED_TOOLS_SECONDS", 0)

    result = await provision.provision(OWN_TOOLS, tmp_path, allow_solve=True)

    assert [group[0].split(" ")[0] for group in result.refused_tools] == ["seqkit"]
    assert len(solver.solved) == 1


@pytest.mark.asyncio
async def test_a_solver_that_was_not_reached_refuses_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    solver = _Pixi(monkeypatch, offline=True)
    store.remember_refusal(tmp_path, ARM, [["manta 1.6.0"]])

    result = await provision.provision(OWN_TOOLS, tmp_path, allow_solve=True)

    assert result == provision.ProvisionResult(False, "pixi lock failed: error sending request for url")
    assert len(solver.solved) == 1
    # What the solver said before still counts.
    assert store.remembered_refusal(tmp_path, ARM) == [["manta 1.6.0"]]


@pytest.mark.asyncio
async def test_a_refusal_is_forgotten_when_the_solver_agrees_or_after_a_week(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _Pixi(monkeypatch)
    store.set_env_meta(tmp_path, name="Mine")
    store.remember_refusal(tmp_path, ARM, [["manta 1.6.0"]])

    later = time.time() + store.REFUSAL_KEPT_SECONDS
    with monkeypatch.context() as clock:
        clock.setattr(store.time, "time", lambda: later)
        assert store.remembered_refusal(tmp_path, ARM) == []
    assert store.remembered_refusal(tmp_path, ARM) == [["manta 1.6.0"]]

    assert (await provision.provision(OWN_TOOLS, tmp_path, allow_solve=True)).ok is True

    assert store.remembered_refusal(tmp_path, ARM) == []
    assert store.get_env_name(tmp_path) == "Mine"


@pytest.mark.parametrize("kept", [None, "x", {"platform": ARM}, {"platform": ARM, "at": 1, "tools": "manta"}, []])
def test_a_damaged_note_of_a_refusal_counts_as_none(kept: Any, tmp_path: Path) -> None:
    (tmp_path / "meta.json").write_text(json.dumps({"refused": kept}), encoding="utf-8")

    assert store.remembered_refusal(tmp_path, ARM) == []


# What the editor reads ----------------------------------------------------------------------------------------------


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    from server import create_app

    workspace = tmp_path / "ws"
    (workspace / "custom_nodes").mkdir(parents=True)
    monkeypatch.setenv("BIONODULO_ROOT", str(workspace))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    monkeypatch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-a-mac-of-its-own-32-bytes")
    with TestClient(create_app()) as http:

        def post(path: str, workflow: dict[str, Any]) -> dict[str, Any]:
            response = http.post(path, json={"workflow": workflow})
            assert response.status_code == 200, response.text
            return response.json()

        def until_over(path: str, seconds: float) -> dict[str, Any]:
            end = time.monotonic() + seconds
            while True:
                state = http.get(path).json()
                if state["status"] not in ("pending", "queued", "running"):
                    return state
                assert time.monotonic() < end, state
                time.sleep(0.05)

        def install(workflow: dict[str, Any], seconds: float = 30) -> dict[str, Any]:
            job = post("/api/manager/ensure-workflow-env", workflow)
            return until_over(f"/api/manager/status/{job['job_id']}", seconds)

        yield SimpleNamespace(
            http=http, workspace=workspace, post=post, until_over=until_over, install=install,
            resolve=lambda workflow: post("/api/manager/resolve", workflow),
        )


def _workflow(*types: str) -> dict[str, Any]:
    nodes = [{"id": f"step{index}", "type": node_type, "params": {}} for index, node_type in enumerate(types)]
    return {"name": "Mine", "nodes": nodes, "edges": []}


def test_the_look_before_a_run_says_what_the_installation_will_and_what_it_did(
    app: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
) -> None:
    solver = _Pixi(monkeypatch, missing=("manta",))
    mine = _workflow("seqkit_stats", "manta_call")

    before = app.resolve(mine)
    job = app.install(mine)
    after = app.resolve(mine)

    assert (before["own_platform"], before["refused_tools"], before["installable"]) == (ARM, [], True)
    assert (job["status"], job["refused_tools"]) == ("failed", [["manta 1.6.0"]])
    assert job["message"] == pixi.explain_refused_tools([["manta 1.6.0"]], ARM)
    assert (after["refused_tools"], after["installable"], after["execution_ready"]) == ([["manta 1.6.0"]], False, False)
    assert job["message"] in after["summary"]

    # Without that step the rest is offered, installed and ready.
    rest = _workflow("seqkit_stats")
    assert app.resolve(rest)["installable"] is True
    assert app.install(rest)["status"] == "completed"
    ready = app.resolve(rest)
    assert (ready["env_ready"], ready["own_platform"], ready["refused_tools"]) == (True, "", [])
    assert solver.installed == [([ARM], False)]


@pytest.mark.parametrize("host, types", [
    ("linux-64", ("seqkit_stats", "manta_call")),
    ("win-64", ("seqkit_stats", "manta_call")),
    (ARM, ("samtools_flagstat",)),
    (ARM, ("string_primitive",)),
])
def test_nothing_is_uncertain_on_linux_with_a_lock_or_without_tools(
    host: str, types: tuple[str, ...], app: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _Pixi(monkeypatch, host=host)

    report = app.resolve(_workflow(*types))

    assert (report["own_platform"], report["refused_tools"], report["installable"]) == ("", [], True)


def test_no_committed_lock_gives_a_mac_a_star_that_reads_nothing() -> None:
    """Build 8 of STAR 2.7.11b for macOS and those before it take no reads and may end well all the same (bioconda-recipes 70025)."""
    builds = [
        int(build)
        for lock in lockfiles._COMMITTED_LOCKS_ROOT.glob("*/pixi.lock")
        for build in re.findall(r"/osx-(?:64|arm64)/star-2\.7\.11b-\w+_(\d+)\.", lock.read_text(encoding="utf-8"))
    ]
    assert builds and min(builds) >= 9


# Where the tools are ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("workspace, home, expected", [
    ("Library/Application Support/com.bionodulo.desktop/workspace", "", ".bionodulo/envs"),
    (".local/share/com.bionodulo.desktop/workspace", "", ".local/share/com.bionodulo.desktop/workspace/envs"),
    # A home folder with a space of its own: no place is better than the workspace.
    ("My Files/workspace", "Jo Smith", "My Files/workspace/envs"),
])
def test_the_tools_are_installed_below_a_path_without_a_space(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, workspace: str, home: str, expected: str,
) -> None:
    """The start script of R holds its own path without quotes. The app's folder on every Mac has a space in it."""
    home_folder = tmp_path / home
    monkeypatch.setattr(store, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(Path, "home", lambda: home_folder)
    env_id = "0123456789abcdef"

    env_dir = store.get_env_dir(env_id, home_folder / workspace)

    assert env_dir == home_folder / expected / env_id
    env_dir.mkdir(parents=True)
    (env_dir / "pixi.toml").write_text("[dependencies]\nr-base = \"4.5.3\"\n", encoding="utf-8")
    assert [env["id"] for env in store.list_all_envs(home_folder / workspace)] == [env_id]
    copied, _message, new_id = store.duplicate_env_dir(env_dir, home_folder / workspace)
    assert copied and new_id is not None
    assert (home_folder / expected / new_id / "pixi.toml").is_file()


# On a Mac -----------------------------------------------------------------------------------------------------------


@pytest.mark.optin
@pytest.mark.skipif(
    sys.platform != "darwin" or not os.environ.get("BIONODULO_INSTALL_ON_THIS_MAC"),
    reason="needs a Mac, the internet and BIONODULO_INSTALL_ON_THIS_MAC=1",
)
def test_this_mac_installs_a_workflow_that_is_no_template_and_runs_it(
    app: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BIONODULO_PIXI_ROOT", str(tmp_path / "pixi"))
    # Only the installed environment can have them.
    assert [shutil.which(program) for program in ("seqtk", "seqkit")] == [None, None]
    if not pixi.has_pinned_pixi():
        assert app.http.post("/api/host_status/install-pixi").json()["success"] is True
    reads = app.workspace / "reads.fastq"
    reads.write_text("@one\nACGTACGT\n+\nIIIIIIII\n@two\nACGT\n+\nIIII\n", encoding="utf-8")
    mine = {
        "name": "Mine",
        "nodes": [
            {"id": "fasta", "type": "seqtk_seq", "params": {"in_file": str(reads), "A": True}},
            {"id": "stats", "type": "seqkit_stats", "params": {}},
        ],
        "edges": [{"from": {"node": "fasta", "output": "transformed_records"}, "to": {"node": "stats", "input": "input"}}],
    }
    host = pixi.host_conda_subdir()
    before = app.resolve(mine)
    assert before["env_id"] not in ENVIRONMENT_PLATFORMS
    assert (before["own_platform"], before["installable"], before["env_ready"]) == (host, True, False)

    installed = app.install(mine, seconds=900)

    assert installed["status"] == "completed", installed
    environment = app.workspace / "envs" / before["env_id"]
    assert _platforms((environment / "pixi.toml").read_text(encoding="utf-8")) == [host]
    packages = [json.loads(note.read_text(encoding="utf-8")) for note in environment.glob(".pixi/envs/default/conda-meta/*.json")]
    built_for = {package["name"]: package["subdir"] for package in packages}
    assert (built_for["seqtk"], built_for["seqkit"]) == (host, host)
    assert app.resolve(mine)["execution_ready"] is True

    run = app.until_over(f"/api/runs/{app.post('/api/runs', mine)['run_id']}", 300)

    assert run["status"] == "completed", json.dumps(run, indent=1)
    (table,) = [path for path in app.workspace.rglob("*.tsv") if "stats" in path.as_posix()]
    header, row = (line.split("\t") for line in table.read_text(encoding="utf-8").splitlines())
    counted = dict(zip(header, row, strict=True))
    assert (counted["format"], counted["num_seqs"], counted["sum_len"]) == ("FASTA", "2", "12")

    # The app pins one build of MACS2, and that build is for Linux. No new
    # package in the channels can change this answer.
    refused = app.install(_workflow("seqkit_stats", "macs2_callpeak"), seconds=600)

    assert refused["status"] == "failed"
    assert refused["refused_tools"] == [["macs2 2.2.9.1"]]
    assert refused["message"] == pixi.explain_refused_tools([["macs2 2.2.9.1"]], host)
