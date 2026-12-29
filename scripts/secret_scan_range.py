"""Say which commits the secret scan of a push or pull request reads.

    python <this file>

Reads the GitHub event (GITHUB_EVENT_NAME, GITHUB_EVENT_PATH) and appends
`log_opts=<options>` to GITHUB_OUTPUT: what `gitleaks git --log-opts` hands to
`git log`. The range holds every commit the event brings, those that came in
through a merge included, and shows a merge as its difference from the branch
it was merged into, so a line that only the merge itself wrote is read too.
gitleaks-action cannot be told to do this: for these events it always passes
`--no-merges --first-parent`, which leaves out all merged work.

Both BioNodulo repositories carry this file.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys


def commit(name: str) -> str | None:
    """The commit id `name` stands for in this checkout, or None when it is not here."""
    run = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", "--end-of-options", f"{name}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    return run.stdout.strip() if run.returncode == 0 else None


def revisions(event_name: str, event: dict) -> str:
    """The commits of the event, as `git log` takes them."""
    if event_name == "pull_request":
        before, after = event["pull_request"]["base"]["sha"], event["pull_request"]["head"]["sha"]
    elif event_name == "push":
        before, after = event["before"], event["after"]
    else:
        raise SystemExit(f"::error::no range of commits belongs to the event {event_name}")
    head = commit(after)
    if head is None:
        raise SystemExit(f"::error::the commit {after} is not in this checkout, so it cannot be scanned")
    base = commit(before)
    if base is None:
        # A new branch has no commit before it, and a forced push can name one
        # that nothing holds any more. What the default branch lacks is new.
        # For the default branch itself nothing says what is new: all of it is read.
        default = event["repository"]["default_branch"]
        if event.get("ref") != f"refs/heads/{default}":
            base = commit(f"refs/remotes/origin/{default}")
    return f"{base}..{head}" if base else head


def main() -> int:
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as file:
        event = json.load(file)
    scanned = revisions(os.environ["GITHUB_EVENT_NAME"], event)
    count = subprocess.run(["git", "rev-list", "--count", scanned], capture_output=True, text=True, check=True)
    print(f"{count.stdout.strip()} commits to scan: {scanned}")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8", newline="\n") as output:
        output.write(f"log_opts=--diff-merges=first-parent {scanned}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
