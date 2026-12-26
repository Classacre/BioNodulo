"""Rules of the GitHub workflows whose breach would leave a check green.

The workflows are read as data, the way GitHub reads them, except for the
version comments beside pinned actions, which only the text holds.
"""

from __future__ import annotations

import re
import shlex
import tomllib
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github/workflows").glob("*.yml"))


def workflow(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github/workflows" / name).read_text(encoding="utf-8"))


def triggers(data: dict) -> dict:
    # PyYAML reads the bare key `on` as the boolean True.
    return data[True]


def commands(job: dict) -> list[list[str]]:
    """The words of each step's command; an empty list for a step without one."""
    return [shlex.split(step.get("run", ""), comments=True) for step in job["steps"]]


def position(steps: list[list[str]], *words: str) -> int:
    """The one step whose command holds all the words."""
    found = [index for index, command in enumerate(steps) if set(words) <= set(command)]
    assert len(found) == 1, f"{len(found)} steps run {words}"
    return found[0]


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_an_action_that_is_not_github_s_own_is_pinned_by_commit(path: Path) -> None:
    named = re.findall(r"^\s*(?:- )?uses:\s*(\S+)[ \t]*(.*)$", path.read_text(encoding="utf-8"), re.MULTILINE)
    loose = [
        action
        for action, comment in named
        if not action.startswith(("./", "actions/"))
        # A version, or for an action without versions its branch and the day.
        and not (re.fullmatch(r"[^@]+@[0-9a-f]{40}", action) and re.match(r"# (v?\d+\.\d+|stable, \d{4}-)", comment))
    ]
    assert loose == []
    # The pattern above sees every action that GitHub sees.
    jobs = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].values()
    used = [item["uses"] for job in jobs for item in [job, *job.get("steps", [])] if "uses" in item]
    assert sorted(used) == sorted(action for action, _ in named)


def test_one_action_has_one_spelling_and_one_commit() -> None:
    used = {
        action
        for path in WORKFLOWS
        for action in re.findall(r"^\s*(?:- )?uses:\s*(\S+@[0-9a-f]{40})", path.read_text(encoding="utf-8"), re.MULTILINE)
    }
    names = [action.split("@")[0].lower() for action in used]
    assert sorted(names) == sorted(set(names))


def test_the_secret_scan_of_a_push_reads_the_range_the_script_finds() -> None:
    job = workflow("secret-scan.yml")["jobs"]["gitleaks-range"]
    assert job["if"] == "github.event_name == 'push' || github.event_name == 'pull_request'"
    assert job["steps"][0]["with"]["fetch-depth"] == 0
    # The action reads no merged work for these events.
    assert not any("gitleaks-action" in step.get("uses", "") for step in job["steps"])
    steps = commands(job)
    found = position(steps, "scripts/secret_scan_range.py")
    install = position(steps, "sha256sum", "--check")
    scan = position(steps, "$RUNNER_TEMP/gitleaks", "git")
    assert found < scan and install < scan
    assert any(word.startswith("--log-opts=${LOG_OPTS:?") for word in steps[scan])
    assert job["steps"][scan]["env"]["LOG_OPTS"] == f"${{{{ steps.{job['steps'][found]['id']}.outputs.log_opts }}}}"


def test_a_secret_scan_started_by_hand_reads_the_whole_history() -> None:
    scan = workflow("secret-scan.yml")
    assert not (triggers(scan)["workflow_dispatch"] or {}).get("inputs")
    history = scan["jobs"]["gitleaks-history"]
    assert history["if"] == "github.event_name == 'workflow_dispatch'"
    assert history["steps"][0]["with"]["fetch-depth"] == 0


def test_the_windows_smoke_run_starts_for_everything_the_desktop_bundle_holds() -> None:
    on = triggers(workflow("windows-wsl-smoke.yml"))
    paths = on["push"]["paths"]
    assert paths == on["pull_request"]["paths"]
    # contract/ is no part of the bundle, but the editor in it is built from it.
    staged = (ROOT / "desktop/scripts/backend-files.mjs").read_text(encoding="utf-8")
    listed = re.search(r"BACKEND_DIRECTORY_ENTRIES = new Set\(\[(.*?)\]\)", staged, re.DOTALL)
    assert listed
    folders = {folder.replace("web/dist", "web") for folder in re.findall(r'"([^"]+)"', listed.group(1))}
    assert len(folders) >= 3
    assert {f"{folder}/**" for folder in folders | {"contract"}} <= set(paths)


def test_the_browser_suite_is_split_without_leaving_a_part_out() -> None:
    job = workflow("ci.yml")["jobs"]["e2e"]
    shards = job["strategy"]["matrix"]["shard"]
    assert shards == list(range(1, len(shards) + 1))
    assert set(job["strategy"]["matrix"]) == {"shard"}
    suite = [step["run"] for step in job["steps"] if "playwright test --reporter" in step.get("run", "")]
    assert suite == [f"npx playwright test --reporter=line --shard=${{{{ matrix.shard }}}}/{len(shards)}"]
    # The MCP host regression has a configuration of its own and runs once.
    workbench = [step for step in job["steps"] if "e2e/mcp-workbench.config.ts" in step.get("run", "")]
    assert [step["if"] for step in workbench] == ["matrix.shard == 1"]


def quoted(path: str, before: str) -> str:
    """The value that follows `before` in a file, up to a quote or a space."""
    found = re.findall(re.escape(before) + r"""([^"' ]+)""", (ROOT / path).read_text(encoding="utf-8"))
    assert len(found) == 1, f"{path}: {len(found)} values after {before!r}"
    return found[0]


@pytest.mark.parametrize(
    ("path", "before"),
    [
        ("tests/environments/test_r_script_packages.py", 'KEY_WITHOUT_PACKAGES = "'),
        ("tests/contract/test_known_values.py", "curl -u "),
        ("tests/ai/test_config_ordinary_values.py", '\nKEY = "'),
        ("tests/catalog/test_oci_audit_bad_address.py", "?token="),
        ("web/src/test/secretInputs.test.tsx", "const KEY = '"),
        ("web/src/test/AIWorkflowModal.test.tsx", "type: 'llm_prompt', params: { api_key: '"),
    ],
)
def test_the_secret_scan_excepts_a_made_up_value_and_nothing_near_it(path: str, before: str) -> None:
    value = quoted(path, before)
    config = tomllib.loads((ROOT / ".gitleaks.toml").read_text(encoding="utf-8"))
    # The value is excepted, not the file: a real key in one of these tests is still found.
    assert not any(re.search(pattern, path) for pattern in config["allowlist"]["paths"])

    def excepted(secret: str) -> bool:
        return any(re.search(pattern, secret) for pattern in config["allowlist"]["regexes"])

    assert excepted(value)
    middle = len(value) // 2
    other = "a" if value[middle] != "a" else "b"
    for near in (f"{value[:middle]}{other}{value[middle + 1:]}", f"{other}{value}", f"{value}{other}"):
        assert not excepted(near), "a value that differs by one character is excepted as well"
