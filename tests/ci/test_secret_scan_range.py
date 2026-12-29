"""The range of the secret scan, on a small repository with a merge.

Each commit writes one line of its own, and `git log` is run the way gitleaks
runs it (`git log -p -U0 <options>`), so a test names the lines the scanner reads.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/secret_scan_range.py"
NO_COMMIT = "0" * 40


class Repository:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir()
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> str:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.test", "-c", "commit.gpgsign=false"]
        run = subprocess.run(["git", *identity, *args], cwd=self.folder, capture_output=True, text=True, check=True)
        return run.stdout.strip()

    def write(self, *lines: str) -> None:
        for line in lines:
            (self.folder / f"{line}.txt").write_text(f"{line}\n", encoding="utf-8")
        self.git("add", "-A")

    def commit(self, line: str) -> str:
        self.write(line)
        self.git("commit", "-q", "-m", "work")
        return self.git("rev-parse", "HEAD")

    def scan(self, event_name: str, event: dict) -> tuple[subprocess.CompletedProcess[str], str]:
        payload, output = self.folder.parent / "event.json", self.folder.parent / "output"
        payload.write_text(json.dumps({"repository": {"default_branch": "main"}, **event}), encoding="utf-8")
        output.write_text("", encoding="utf-8")
        run = subprocess.run(
            [sys.executable, str(SCRIPT)],
            cwd=self.folder,
            env={
                **os.environ,
                "GITHUB_EVENT_NAME": event_name,
                "GITHUB_EVENT_PATH": str(payload),
                "GITHUB_OUTPUT": str(output),
            },
            capture_output=True,
            text=True,
        )
        return run, output.read_text(encoding="utf-8")

    def lines_read(self, event_name: str, event: dict) -> set[str]:
        run, output = self.scan(event_name, event)
        assert run.returncode == 0, run.stderr
        name, options = output.removesuffix("\n").split("=", 1)
        assert name == "log_opts"
        # gitleaks splits the options at each space.
        patch = self.git("log", "-p", "-U0", *options.split(" "))
        return {line[1:] for line in patch.splitlines() if line.startswith("+") and not line.startswith("+++")}


@pytest.fixture
def merged(tmp_path: Path) -> tuple[Repository, dict[str, str]]:
    """main: old, then direct, then a merge of topic (added, then removed again) that wrote a line itself."""
    repo = Repository(tmp_path / "repo")
    ids = {"old": repo.commit("old")}
    repo.git("update-ref", "refs/remotes/origin/main", ids["old"])
    repo.git("checkout", "-q", "-b", "topic")
    repo.commit("from-the-branch")
    repo.git("rm", "-q", "from-the-branch.txt")
    ids["topic"] = repo.commit("later-on-the-branch")
    repo.git("checkout", "-q", "main")
    repo.commit("direct")
    repo.git("merge", "-q", "--no-ff", "--no-commit", "topic")
    repo.write("only-in-the-merge")
    repo.git("commit", "-q", "-m", "merge")
    ids["merge"] = repo.git("rev-parse", "HEAD")
    return repo, ids


NEW = {"direct", "from-the-branch", "later-on-the-branch", "only-in-the-merge"}


def test_a_push_reads_merged_work_and_the_merge_itself(merged: tuple[Repository, dict[str, str]]) -> None:
    repo, ids = merged
    event = {"ref": "refs/heads/main", "before": ids["old"], "after": ids["merge"]}
    assert repo.lines_read("push", event) == NEW


def test_a_pull_request_reads_everything_its_branch_adds(merged: tuple[Repository, dict[str, str]]) -> None:
    repo, ids = merged
    # GitHub checks out a merge of its own; the event names the two sides.
    event = {"pull_request": {"base": {"sha": ids["old"]}, "head": {"sha": ids["merge"]}}}
    assert repo.lines_read("pull_request", event) == NEW


@pytest.mark.parametrize("before", [NO_COMMIT, "1" * 40], ids=["new branch", "forced push"])
def test_without_a_known_commit_before_the_default_branch_is_the_base(
    merged: tuple[Repository, dict[str, str]], before: str
) -> None:
    repo, ids = merged
    event = {"ref": "refs/heads/topic", "before": before, "after": ids["topic"]}
    assert repo.lines_read("push", event) == {"from-the-branch", "later-on-the-branch"}


def test_a_default_branch_without_a_known_commit_before_is_read_whole(
    merged: tuple[Repository, dict[str, str]],
) -> None:
    repo, ids = merged
    repo.git("update-ref", "refs/remotes/origin/main", ids["merge"])
    event = {"ref": "refs/heads/main", "before": "1" * 40, "after": ids["merge"]}
    assert repo.lines_read("push", event) == {"old", *NEW}


def test_a_commit_that_was_not_fetched_stops_the_scan(merged: tuple[Repository, dict[str, str]]) -> None:
    repo, ids = merged
    run, output = repo.scan("push", {"ref": "refs/heads/main", "before": ids["old"], "after": "2" * 40})
    assert (run.returncode, output) == (1, "")
    assert "cannot be scanned" in run.stderr


def test_an_event_without_a_range_is_refused(merged: tuple[Repository, dict[str, str]]) -> None:
    run, output = merged[0].scan("schedule", {})
    assert (run.returncode, output) == (1, "")
