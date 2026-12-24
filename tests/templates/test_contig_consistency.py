"""Region/target contigs must name a sequence the workflow's own genome has.

This is a recurring failure class, not a one-off: a template's reference gets
swapped and a hardcoded `chr9:1-1000` or `NC_000913.3:1-50000` is left behind.
Nothing rejects it at submit time, so a spot VM boots, the pipeline runs for
minutes, and the region node dies -- after the credit is spent.

Contig names are asserted against the CONTIG WE EXPECT the pinned URL to serve,
recorded here from a real download (except the yeast genome, see its entry).
That keeps the check offline and fast while still failing if either side drifts.
"""

from __future__ import annotations

import pytest

from tests.support.templates import load_template, template_paths

# genome URL substring -> the contig names that FASTA actually contains.
# Verified by downloading each and reading its headers, the yeast genome excepted.
KNOWN_GENOME_CONTIGS = {
    "sarscov2/genome/genome.fasta": {"MT192765.1"},
    "CRISPResso2/2b4430da9d14adb1a2d1205f7cb6c1ba6ce8f5d9/tests/smallGenome/smallGenome.fa": {"chr9", "chr11"},
    # nf-core methylseq lambda reference: single contig literally named "chr".
    "test-datasets/e7e1fb8940fc14e2336101147a31ce8e0eda6264/reference/genome.fa": {"chr"},
    "zenodo.org/record/582600/files/wildtype.fna": {"Wildtype"},
    # nf-core chipseq yeast genome. NOT read from the FASTA: the names come from
    # the earlier ChIP-Seq template test (contigs I..XVI). The file has a 17th
    # contig, which is not listed here.
    "test-datasets/dc342f94ec86799d7bd635e7192b1cbb3654b559/reference/genome.fa": {
        "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII", "XIV", "XV", "XVI",
    },
}


def _templates() -> list[tuple[str, dict]]:
    return [(path.name, load_template(path.stem)) for path in template_paths()]


def _genome_contigs(workflow: dict) -> set[str] | None:
    """Return the contig set of this workflow's reference, if we know it."""
    for node in workflow.get("nodes", []):
        params = node.get("params")
        if not isinstance(params, dict):
            continue
        reference = str(params.get("reference", ""))
        for marker, contigs in KNOWN_GENOME_CONTIGS.items():
            if marker in reference:
                return contigs
    return None


@pytest.mark.parametrize("name,workflow", _templates(), ids=lambda value: value if isinstance(value, str) else "")
def test_region_contigs_exist_in_the_referenced_genome(name: str, workflow: dict) -> None:
    contigs = _genome_contigs(workflow)
    if contigs is None:
        pytest.skip(f"{name}: reference genome not in the verified set")

    for node in workflow.get("nodes", []):
        params = node.get("params")
        if not isinstance(params, dict):
            continue
        for key in ("region", "target", "contig", "chromosome"):
            value = params.get(key)
            if not value:
                continue
            contig = str(value).split(":", 1)[0]
            assert contig in contigs, (
                f"{name}: node {node['id']} {key}={value!r} names contig {contig!r}, "
                f"but this workflow's genome contains {sorted(contigs)}. "
                "A reference was probably swapped without updating the region."
            )


def _sample_count(workflow: dict) -> int:
    """How many samples this workflow actually produces columns for."""
    return sum(
        1
        for node in workflow.get("nodes", [])
        if node.get("type") == "input_fastq"
    )


@pytest.mark.parametrize("name,workflow", _templates(), ids=lambda value: value if isinstance(value, str) else "")
def test_heatmaps_do_not_cluster_columns_a_template_cannot_produce(name: str, workflow: dict) -> None:
    """A single-sample pipeline yields one matrix column.

    pheatmap stops with "Column clustering requires at least two matrix
    columns", and scale="row" over a single column is all-NaN (zero variance).
    Both are only discoverable after the whole pipeline has run, so pin the
    template-level invariant instead.
    """
    # Only meaningful for pipelines whose matrix columns come from sequencing
    # inputs. A CSV-driven heatmap (DESeq2, R Visualization) carries its own
    # multi-sample matrix and legitimately clusters columns.
    if _sample_count(workflow) != 1:
        return
    for node in workflow.get("nodes", []):
        if node.get("type") != "r_pheatmap":
            continue
        params = node.get("params", {})
        assert params.get("cluster_cols") is not True, (
            f"{name}: {node['id']} clusters columns, but this workflow has a single sample"
        )
        assert params.get("scale") != "row", (
            f"{name}: {node['id']} uses scale='row' on a single-column matrix (all NaN)"
        )


@pytest.mark.parametrize("name,workflow", _templates(), ids=lambda value: value if isinstance(value, str) else "")
def test_url_inputs_are_not_marked_local(name: str, workflow: dict) -> None:
    """source="local" on a URL makes the resolver treat it as a filesystem path.

    Observed in production as:
        Source not found: /tmp/workspace/https:/raw.githubusercontent.com/...
    which reads like a missing file rather than a mis-tagged input.
    """
    for node in workflow.get("nodes", []):
        params = node.get("params")
        if not isinstance(params, dict):
            continue
        if str(params.get("source", "")).lower() != "local":
            continue
        for key in ("file", "directory", "reference"):
            value = params.get(key)
            if isinstance(value, str) and value.startswith(("http://", "https://")):
                raise AssertionError(
                    f"{name}: node {node['id']} has a URL in {key!r} but source='local'; "
                    "use source='url' or the path is resolved against the workspace"
                )
