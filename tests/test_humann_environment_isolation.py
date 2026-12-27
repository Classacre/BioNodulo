"""HUMAnN must never share a Pixi environment with bowtie2.

The bioconda `humann` package vendors bowtie2 2.2.3 binaries at the same file
paths the real `bowtie2` package owns. In a merged environment the last package
unpacked wins, so a lock pinning bowtie2 2.5.5 can still put 2.2.3 on PATH. The
only symptom is "Encountered internal Bowtie 2 exception (#1)", which names
neither package nor version -- so this needs a test, not a comment.
"""

from __future__ import annotations

import tomllib

from bionodulo.environments.manifest import workflow_to_environment_plan
from bionodulo.environments.plan import manifest_text
from bionodulo.nodes.builtin.humann_family.humann import HUMAnNNode
from tests.support.builtin_registry import shared_builtin_registry


PACKAGES = ("humann", "metaphlan", "python", "setuptools")


def _plan(node_types: list[str]):
    workflow = {
        "nodes": [
            {"id": f"{node_type}_001", "type": node_type} for node_type in node_types
        ]
    }
    return workflow_to_environment_plan(workflow, shared_builtin_registry())


def test_humann_declares_an_isolated_pixi_environment() -> None:
    assert HUMAnNNode.ENVIRONMENT == {"type": "pixi", "name": "humann"}


def test_humann_never_lands_in_the_same_environment_as_bowtie2() -> None:
    plan = _plan(["humann", "metaphlan", "metaphlan_build_index"])

    default = set(plan.default_packages)
    named = dict(plan.named_environments)

    assert "bowtie2" in default, "the build node still needs a real bowtie2"
    assert "humann" not in default, "humann would clobber bowtie2 in a shared env"
    assert named["humann"] == PACKAGES


def test_humann_alone_still_gets_its_environment() -> None:
    """A workflow with no bowtie2 consumer must not silently merge it back."""
    plan = _plan(["humann"])

    assert plan.default_packages == ()
    assert dict(plan.named_environments)["humann"] == PACKAGES


def test_humann_gets_a_metaphlan_whose_version_it_can_read() -> None:
    """HUMAnN 3.9 takes the version from the last line of ``metaphlan --version``.

    From 4.1.2 on that line is about the databases, and every run stops with
    "Can not call software version for metaphlan". The MetaPhlAn step beside it
    keeps the release the app shares. MetaPhlAn 4.1.1 imports distutils, which
    Python 3.12 has through setuptools only.
    """
    plan = _plan(["humann", "metaphlan"])
    manifest = tomllib.loads(manifest_text(plan, ["linux-64"]))

    assert manifest["feature"]["humann"]["dependencies"] == {
        "humann": "3.9",
        "metaphlan": "4.1.1",
        "python": "3.12.*",
        "setuptools": "80.10.2",
    }
    assert manifest["dependencies"]["metaphlan"] == "4.2.4"
    assert manifest["environments"]["humann"] == {"features": ["humann"], "no-default-feature": True}


def test_python_is_pinned_so_the_humann_build_matches_its_interpreter() -> None:
    """bioconda humann 3.9 is a py312 build declaring only `python >=3`.

    Left unpinned the solver picks 3.13, humann's modules land in
    lib/python3.12/site-packages, and `humann` dies with ModuleNotFoundError.
    """
    from bionodulo.environments.constants import PACKAGE_MIN_VERSIONS

    assert PACKAGE_MIN_VERSIONS["python"] == "3.12.*"
