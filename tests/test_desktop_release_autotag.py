"""A version bump releases the desktop app, without anyone remembering to.

The desktop app shipped 0.1.0-alpha.10 while the cloud editor served alpha.13,
because `desktop-release.yml` only fired on a `desktop-v*` tag and tagging was a
manual step after every bump. Three bumps in a row, nobody tagged, and the two
halves of one product reported different versions to the same user.

CI now releases on its own. These assert the properties that make that safe --
it is a release trigger, so failing open is worse than it not existing at all.
They read the workflows as data (jobs, needs, conditions, inputs), not as text.
"""

from __future__ import annotations

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
CI = yaml.safe_load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))
RELEASE = yaml.safe_load((WORKFLOWS / "desktop-release.yml").read_text(encoding="utf-8"))

CHECK = CI["jobs"]["check-desktop-release"]
CALL = CI["jobs"]["desktop-release"]
GATE = CI["jobs"]["ci-gate"]
# Jobs that act on a green commit rather than check it.
RELEASE_JOBS = {"ci-gate", "cloud-sync", "check-desktop-release", "desktop-release"}


def _triggers(workflow: dict) -> dict:
    # PyYAML parses the bare `on:` key as the boolean True.
    return workflow.get("on", workflow.get(True))


def _step(job: dict, *, uses: str | None = None, step_id: str | None = None) -> dict:
    for step in job["steps"]:
        if (uses and step.get("uses", "").startswith(uses)) or (step_id and step.get("id") == step_id):
            return step
    raise AssertionError(f"no step {uses or step_id}")


def test_it_only_releases_from_a_push_to_main() -> None:
    # A pull_request run would release someone's branch.
    assert CHECK["if"] == "github.ref == 'refs/heads/main' && github.event_name == 'push'"


def test_the_version_comes_from_the_repo() -> None:
    # A hardcoded version here would be the same manual step in a new place.
    run = _step(CHECK, step_id="check")["run"]
    assert "require('./web/package.json').version" in run
    assert 'tag="desktop-v${version}"' in run


def test_it_calls_the_release_workflow_with_that_tag_instead_of_pushing_one() -> None:
    """A tag pushed with GITHUB_TOKEN does not start another workflow run.

    Tagging from CI would therefore tag every release and build none of them.
    Called from ci.yml, `github.ref_name` is the branch, so the tag is an input.
    """
    assert CALL["uses"] == "./.github/workflows/desktop-release.yml"
    assert CALL["with"]["tag"] == "${{ needs.check-desktop-release.outputs.tag }}"
    assert _triggers(RELEASE)["workflow_call"]["inputs"]["tag"]["required"] is True
    tauri = _step(RELEASE["jobs"]["build"], uses="tauri-apps/tauri-action")
    assert tauri["with"]["tagName"] == "${{ inputs.tag || github.ref_name }}"


def test_it_releases_only_what_is_not_released_yet() -> None:
    # Keyed on what is published, so re-runs and merges cannot release twice.
    assert CALL["if"] == "needs.check-desktop-release.outputs.needed == 'true'"
    assert CHECK["outputs"]["needed"] == "${{ steps.check.outputs.needed }}"


def test_it_waits_for_every_check() -> None:
    # A release built from a red commit is worse than a late release.
    assert "ci-gate" in CALL["needs"]
    checks = set(CI["jobs"]) - RELEASE_JOBS
    assert checks == set(GATE["needs"])
    # The gate itself must run, and fail, when a check failed or was skipped.
    assert GATE["if"] == "always()"


def test_the_release_is_a_draft_until_one_publisher_promotes_it() -> None:
    tauri = _step(RELEASE["jobs"]["build"], uses="tauri-apps/tauri-action")
    assert tauri["with"]["releaseDraft"] is True
    assert tauri["with"]["includeUpdaterJson"] is False
    assert RELEASE["jobs"]["publish-updater"]["needs"] == "build"


def test_the_release_is_named_by_its_version_and_carries_its_notes() -> None:
    # The tag already says "desktop"; naming the release by it said so twice.
    tauri = _step(RELEASE["jobs"]["build"], uses="tauri-apps/tauri-action")
    assert tauri["with"]["releaseName"] == "BioNodulo Desktop __VERSION__"
    assert tauri["with"]["releaseBody"] == "${{ needs.build-web.outputs.release_notes }}"
    web = RELEASE["jobs"]["build-web"]
    assert web["outputs"]["release_notes"] == "${{ steps.notes.outputs.notes }}"
    notes = _step(web, step_id="notes")
    assert notes["run"] == 'node desktop/scripts/release-notes.mjs --tag "$RELEASE_TAG"'
    assert notes["env"]["RELEASE_TAG"] == tauri["with"]["tagName"]


def test_it_ships_the_editor_build_the_tests_checked() -> None:
    """One editor build per run, and no two artifacts of the same name in it."""
    upload = _step(CI["jobs"]["frontend"], uses="actions/upload-artifact")
    assert CALL["with"]["web_artifact"] == upload["with"]["name"]
    download = _step(RELEASE["jobs"]["build"], uses="actions/download-artifact")
    own_build = _step(RELEASE["jobs"]["build-web"], uses="actions/upload-artifact")
    assert download["with"]["name"] == f"${{{{ inputs.web_artifact || '{own_build['with']['name']}' }}}}"
    assert own_build["with"]["name"] != upload["with"]["name"]
    assert own_build["if"] == "inputs.web_artifact == ''"


def test_the_manual_paths_still_work() -> None:
    triggers = _triggers(RELEASE)
    assert any(pattern.startswith("desktop-v") for pattern in triggers["push"]["tags"])
    # An incomplete release can be repaired without a version bump.
    assert "tag" in triggers["workflow_dispatch"]["inputs"]


def test_a_push_cannot_cancel_a_release() -> None:
    """Releases run on main, and cancel-in-progress killed one mid-build."""
    assert CI["concurrency"]["cancel-in-progress"] == "${{ github.ref != 'refs/heads/main' }}"


def test_the_release_may_write_contents() -> None:
    # ci.yml's top-level permission is contents: read, and a called workflow
    # cannot widen it for itself.
    assert CALL["permissions"]["contents"] == "write"
    assert RELEASE["permissions"]["contents"] == "write"
