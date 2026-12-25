"""The pangenomics pipeline: a PGGB graph of HLA haplotypes, its statistics and picture.

With BIONODULO_DOWNLOAD_EXAMPLES=1 the real haplotype file is downloaded as
well, and checked by its checksum.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import os
import tomllib
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from bionodulo.manager import example_data
from bionodulo.manager.example_data import EXAMPLE_DATA_MANIFEST
from bionodulo.nodes.builtin.input_family.fasta import InputFASTANode
from bionodulo.nodes.registry import NodeRegistry
from tests.support.templates import TEMPLATES_DIR, assert_graph, assert_output_rules, load_template, param_of

NAME = "pangenomics_graph_pipeline"

NODES = {
    "haplotypes_001": "input_fasta",
    "pggb_001": "pggb",
    "odgi_build_001": "odgi_build",
    "odgi_viz_001": "odgi_viz",
    "odgi_stats_001": "odgi_stats",
    "graph_image_preview_001": "image_preview",
}
WIRING = [
    "haplotypes_001.reference -> pggb_001.input_fasta",
    "pggb_001.smooth_gfa -> odgi_build_001.gfa_graph",
    "odgi_build_001.graph_odgi -> odgi_viz_001.gfa_graph",
    "odgi_build_001.graph_odgi -> odgi_stats_001.gfa_graph",
    "odgi_viz_001.viz_image -> graph_image_preview_001.file",
]
OUTPUTS = {
    "validated_haplotypes": "haplotypes_001",
    "pggb_graph": "pggb_001",
    "validated_graph_gfa": "pggb_001",
    "odgi_graph": "odgi_build_001",
    "odgi_build_stats": "odgi_build_001",
    "odgi_stats": "odgi_stats_001",
    "graph_visualization": "odgi_viz_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "haplotypes_001.reference": ("fasta", 12),
    "pggb_001.smooth_gfa": ("text", None),
    "odgi_build_001.stats": ("json", None),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_pggb_gets_as_many_haplotypes_as_it_is_told_about() -> None:
    workflow = load_template(NAME)

    # PGGB needs num_haplotypes distinct sequences each at least segment_length
    # long, so a single-contig reference, an easy wrong substitution, would
    # silently produce a meaningless graph. The pinned upstream file carries 12
    # sequences of 11,065 to 15,931 bp.
    assert param_of(workflow, "haplotypes_001", "reference") == (
        "https://raw.githubusercontent.com/pangenome/pggb/"
        "4225c6ce010553ef353c5ea13805e38c2016b503/data/HLA/DRB1-3123.fa.gz"
    )
    assert param_of(workflow, "pggb_001", "num_haplotypes") == 12
    assert param_of(workflow, "pggb_001", "segment_length") <= 11_065


def test_pggb_environment_resolves_the_portable_wfa_build_and_invalidates_unsafe_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from bionodulo.environments.constants import PACKAGE_BUILD_CONSTRAINTS
    from bionodulo.environments.lockfiles import materialize_committed_environment
    from bionodulo.environments.plan import (
        _manifest_text_for_plan,
        get_environment_plan_id,
        workflow_to_environment_plan,
    )

    workflow = load_template(NAME)
    plan = workflow_to_environment_plan(workflow, NodeRegistry.create_isolated())
    environment_id = get_environment_plan_id(plan)
    assert environment_id != "5f56c77e87adf0dc"
    bundle = TEMPLATES_DIR.parent / "bionodulo/environments/locks" / environment_id
    manifest_text = (bundle / "pixi.toml").read_text(encoding="utf-8")
    assert manifest_text == _manifest_text_for_plan(plan)
    manifest = tomllib.loads(manifest_text)
    assert manifest["workspace"]["platforms"] == ["linux-64"]
    assert manifest["dependencies"]["wfa2-lib"] == {"version": "==2.3.5", "build": "h9948957_3"}
    lock = yaml.safe_load((bundle / "pixi.lock").read_text(encoding="utf-8"))
    package_url = "https://conda.anaconda.org/bioconda/linux-64/wfa2-lib-2.3.5-h9948957_3.tar.bz2"
    selected = [package["conda"] for package in lock["environments"]["default"]["packages"]["linux-64"]]
    assert [url for url in selected if "/wfa2-lib-" in url] == [package_url]
    package = next(package for package in lock["packages"] if package["conda"] == package_url)
    # Independently downloaded official package, verified by SHA and disassembly:
    # _3 has no AVX512; 2.3.6 _0 and 2.3.5 _2 cannot run on the tested Milan CPU.
    assert package["sha256"] == "7f72dd792fb72d80b0b0c49d397b5cb50431c672c88b5a9b3e67fbdda005a60a"
    assert materialize_committed_environment(tmp_path / "portable", plan) == hashlib.sha256((bundle / "pixi.lock").read_bytes()).hexdigest()
    assert (tmp_path / "portable/pixi.lock").read_bytes() == (bundle / "pixi.lock").read_bytes()
    monkeypatch.setitem(PACKAGE_BUILD_CONSTRAINTS, "wfa2-lib", "h4ac6f70_2")
    assert get_environment_plan_id(plan) != environment_id
    assert materialize_committed_environment(tmp_path / "unsafe", plan) is None


async def _import_example_haplotypes(tmp_path: Path) -> Path:
    """The file the FASTA input step hands on for the example path the manifest lists."""
    context = SimpleNamespace(
        workspace_dir=tmp_path,
        node_dir=tmp_path / "input_fasta",
        register_preview=lambda path, label=None: None,
    )
    result = await InputFASTANode().run(
        reference="examples/data/pangenomics/haplotypes.fa",
        output_dir=tmp_path / "node-output",
        context=context,
    )
    return Path(result["outputs"]["reference"])


@pytest.mark.asyncio
async def test_pangenomics_example_haplotypes_are_materialized_from_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = next(
        spec for spec in EXAMPLE_DATA_MANIFEST if spec.category == "pangenomics" and spec.filename == "haplotypes.fa"
    )
    assert fixture.url == (
        "https://raw.githubusercontent.com/pangenome/pggb/"
        "e25486b9b219877eca82631a13953129386c8b09/data/HLA/DRB1-3123.fa.gz"
    )
    assert fixture.gunzip is True

    haplotypes = b"".join(b">haplotype_%d\nACGTACGT\n" % number for number in range(12))
    requested: list[str] = []

    def serve(request: urllib.request.Request, **_kwargs: object) -> io.BytesIO:
        requested.append(request.full_url)
        return io.BytesIO(gzip.compress(haplotypes))

    # In place of GitHub's file server, which may be down.
    monkeypatch.setattr(example_data.urllib.request, "urlopen", serve)

    fasta_path = await _import_example_haplotypes(tmp_path)

    assert requested == [fixture.url]
    assert fasta_path.exists()
    assert fasta_path.name == "haplotypes.fa"
    assert fasta_path.read_bytes() == haplotypes


@pytest.mark.optin
@pytest.mark.skipif(not os.environ.get("BIONODULO_DOWNLOAD_EXAMPLES"), reason="downloads the real example file")
@pytest.mark.asyncio
async def test_the_real_example_file_holds_the_twelve_haplotypes(tmp_path: Path) -> None:
    fasta_path = await _import_example_haplotypes(tmp_path)

    assert sum(line.startswith(">") for line in fasta_path.read_text(encoding="utf-8").splitlines()) == 12
    assert hashlib.sha256(fasta_path.read_bytes()).hexdigest() == (
        "ec471ac09235e0f9214eb46ebf2c0108cecdea52eca609de9e52ad51a6bf7a91"
    )
