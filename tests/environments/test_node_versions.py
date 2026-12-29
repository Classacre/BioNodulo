"""Every tool node gets the version of its tool it was written for.

A node names that version in its package fields; the environment it runs in
has to ask the solver for it. Where it cannot, the pair stands in ``LEFT``
with the reason -- and a pair that no longer needs a reason fails here too, so
the list cannot quietly outlive its cause.

No network: the versions these environments ask for are compared with the ones
``scripts/check_node_environments.py --write-names`` last saw a channel offer.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.environments.constants import (
    CLASS_NAMED_ENVIRONMENT_VERSIONS,
    ENVIRONMENT_PACKAGE_VERSIONS,
)
from bionodulo.environments.plan import (
    WorkflowEnvironmentPlan,
    _bare_version,
    get_environment_plan_id,
    named_versions,
    node_environment_identity,
    node_environment_name,
    node_packages,
    workflow_to_environment_plan,
)
from bionodulo.environments.tool_versions import (
    ENVIRONMENT_EXTRA_PACKAGES,
    TOOL_ENVIRONMENT_VERSIONS,
    TOOL_ENVIRONMENTS,
    TOOLS_APART_FROM_QUAST,
    TOOLS_APART_FROM_SAMTOOLS,
)
from bionodulo.execution.engine.env_prefix import WorkflowEnv, env_prefix_for_node
from bionodulo.nodes.registry import NodeRegistry

TEMPLATES = Path(__file__).resolve().parents[2] / "templates"
SOLVED_PACKAGES = Path(__file__).resolve().parents[1] / "fixtures" / "conda_packages.json"

# Why a version a node names does not reach its environment.
HELPER = "a helper keeps the one version the whole app shares"
R_RELEASE = "an R package built for another release never installs beside the environment's r-base"
FLOOR = "the app asks for a floor at the version the node names, so a newer release may come instead"
SPELLING = "the same version, written another way"
NO_PACKAGE = "the tool itself has no conda package; the step needs an installation of its own"
OWNER = "raising the pin would move the committed lock of a shipped template (owner decision)"

LEFT: dict[tuple[str, str], str] = {
    ("Add_a_column1", "numpy"): HELPER,
    ("add_input_name_as_column", "python"): HELPER,
    ("addName", "python"): HELPER,
    ("aldex2", "r-data.table"): R_RELEASE,
    ("aldex2", "r-optparse"): R_RELEASE,
    ("aldex2", "r-qgraph"): R_RELEASE,
    ("ampvis2_alpha_diversity", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_alpha_diversity", "r-readr"): R_RELEASE,
    ("ampvis2_boxplot", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_boxplot", "r-readr"): R_RELEASE,
    ("ampvis2_core", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_core", "r-readr"): R_RELEASE,
    ("ampvis2_export_fasta", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_export_fasta", "r-readr"): R_RELEASE,
    ("ampvis2_export_otu", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_export_otu", "r-readr"): R_RELEASE,
    ("ampvis2_frequency", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_frequency", "r-readr"): R_RELEASE,
    ("ampvis2_heatmap", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_heatmap", "r-readr"): R_RELEASE,
    ("ampvis2_load", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_load", "r-readr"): R_RELEASE,
    ("ampvis2_merge_ampvis2", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_merge_ampvis2", "r-readr"): R_RELEASE,
    ("ampvis2_mergereplicates", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_mergereplicates", "r-readr"): R_RELEASE,
    ("ampvis2_octave", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_octave", "r-readr"): R_RELEASE,
    ("ampvis2_ordinate", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_ordinate", "r-readr"): R_RELEASE,
    ("ampvis2_otu_network", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_otu_network", "r-readr"): R_RELEASE,
    ("ampvis2_rankabundance", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_rankabundance", "r-readr"): R_RELEASE,
    ("ampvis2_rarecurve", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_rarecurve", "r-readr"): R_RELEASE,
    ("ampvis2_setmetadata", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_setmetadata", "r-readr"): R_RELEASE,
    ("ampvis2_subset_samples", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_subset_samples", "r-readr"): R_RELEASE,
    ("ampvis2_subset_taxa", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_subset_taxa", "r-readr"): R_RELEASE,
    ("ampvis2_timeseries", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_timeseries", "r-readr"): R_RELEASE,
    ("ampvis2_venn", "bioconductor-phyloseq"): R_RELEASE,
    ("ampvis2_venn", "r-readr"): R_RELEASE,
    ("ancombc", "r-data.table"): R_RELEASE,
    ("ancombc", "r-optparse"): R_RELEASE,
    ("angsd", "python"): HELPER,
    ("angsd", "samtools"): HELPER,
    ("angsd_contamination", "python"): HELPER,
    ("angsd_contamination", "samtools"): HELPER,
    ("bam_to_scidx", "openjdk"): HELPER,
    ("bbtools_bbduk", "samtools"): HELPER,
    ("bbtools_bbmap", "samtools"): HELPER,
    ("bbtools_bbmerge", "samtools"): HELPER,
    ("bbtools_bbnorm", "samtools"): HELPER,
    ("bbtools_callvariants", "samtools"): HELPER,
    ("bbtools_tadpole", "samtools"): HELPER,
    ("bctools_merge_pcr_duplicates", "coreutils"): HELPER,
    ("bctools_remove_spurious_events", "coreutils"): HELPER,
    ("cactus_cactus", "mash"): HELPER,
    ("calculate_contrast_threshold", "numpy"): HELPER,
    ("calculate_contrast_threshold", "python"): HELPER,
    ("cemitool", "r-getopt"): R_RELEASE,
    ("cemitool", "r-ggplot2"): R_RELEASE,
    ("chewbbaca_allelecall", "blast"): HELPER,
    ("chewbbaca_allelecall", "fasttree"): FLOOR,
    ("chewbbaca_allelecall", "zip"): HELPER,
    ("chewbbaca_allelecallevaluator", "blast"): HELPER,
    ("chewbbaca_allelecallevaluator", "fasttree"): FLOOR,
    ("chewbbaca_allelecallevaluator", "zip"): HELPER,
    ("chewbbaca_createschema", "blast"): HELPER,
    ("chewbbaca_createschema", "fasttree"): FLOOR,
    ("chewbbaca_createschema", "zip"): HELPER,
    ("chewbbaca_downloadschema", "blast"): HELPER,
    ("chewbbaca_downloadschema", "fasttree"): FLOOR,
    ("chewbbaca_downloadschema", "zip"): HELPER,
    ("chewbbaca_extractcgmlst", "blast"): HELPER,
    ("chewbbaca_extractcgmlst", "fasttree"): FLOOR,
    ("chewbbaca_extractcgmlst", "zip"): HELPER,
    ("chewbbaca_joinprofiles", "blast"): HELPER,
    ("chewbbaca_joinprofiles", "fasttree"): FLOOR,
    ("chewbbaca_joinprofiles", "zip"): HELPER,
    ("chewbbaca_nsstats", "blast"): HELPER,
    ("chewbbaca_nsstats", "fasttree"): FLOOR,
    ("chewbbaca_nsstats", "zip"): HELPER,
    ("chewbbaca_prepexternalschema", "blast"): HELPER,
    ("chewbbaca_prepexternalschema", "fasttree"): FLOOR,
    ("chewbbaca_prepexternalschema", "zip"): HELPER,
    ("circos", "grep"): HELPER,
    ("circos", "tar"): FLOOR,
    ("circos_tableviewer", "tar"): FLOOR,
    ("cite_seq_count", "pysam"): SPELLING,
    ("clustalo", "clustalo"): FLOOR,
    ("collection_column_join", "coreutils"): HELPER,
    ("column_order_header_sort", "python"): HELPER,
    ("column_remove_by_header", "python"): HELPER,
    ("compress_file", "gzip"): HELPER,
    ("esmfold_predict", "python"): NO_PACKAGE,
    ("Extract genomic DNA 1", "six"): HELPER,
    ("Extract genomic DNA 1", "ucsc-fatotwobit"): HELPER,
    ("fasta-stats", "biopython"): HELPER,
    ("fasta-stats", "numpy"): HELPER,
    ("fasta_regex_finder", "python"): HELPER,
    ("heinz_bum", "r-getopt"): R_RELEASE,
    ("heinz_scoring", "numpy"): HELPER,
    ("heinz_scoring", "pandas"): HELPER,
    ("heinz_visualization", "fonts-conda-ecosystem"): HELPER,
    ("htseq_count", "samtools"): HELPER,
    ("krakentools_extract_kraken_reads", "gzip"): HELPER,
    ("magicblast", "samtools"): HELPER,
    ("metabat2", "metabat2"): SPELLING,
    ("metabat2_jgi_summarize_bam_contig_depths", "metabat2"): SPELLING,
    ("minigraph_cactus", "mash"): HELPER,
    ("modkit_extract", "ont-modkit"): OWNER,
    ("qq_manhattan", "r-optparse"): R_RELEASE,
    ("snippy", "tar"): HELPER,
    ("snippy_clean_full_aln", "tar"): HELPER,
    ("snippy_core", "tar"): HELPER,
    ("snpeff", "openjdk"): HELPER,
    ("snpeff_build", "openjdk"): HELPER,
    ("tximport_salmon", "bioconductor-tximport"): R_RELEASE,
    ("tximport_stringtie", "bioconductor-tximport"): R_RELEASE,
}


def _asked_version(constraint: Any) -> str:
    return constraint if isinstance(constraint, str) else str(constraint["version"])


def _is_met(named: str, asked: str) -> bool:
    """Does an environment that asks for *asked* give a node that names *named* its version?"""
    named, asked = _bare_version(named), _bare_version(asked)
    if named in ("", "*") or named == asked:
        return True
    if named.endswith(".*") and asked.startswith(named[:-1]):
        return True
    if asked.endswith(".*") and (named + ".").startswith(asked[:-1]):
        return True
    # A node that names a lower bound is content with anything above it.
    return named.startswith(">=") and asked[:1] not in ">*<"


def _tool_versions_of(node_id: str, node_class: Any, packages: dict[str, Any]) -> dict[str, str]:
    """What *node_id* says about the versions of the packages it asks for.

    ``VERSION`` counts only for a node that names no version at all and whose
    tool has an environment: that is where the environment was decided from it
    (SeqFu, BiaPy). For the others it is the number of a Galaxy wrapper or of
    the step itself and says nothing about a package.
    """
    wanted = {package: version for package, version in named_versions(node_class).items() if package in packages}
    if wanted:
        return wanted
    tool = next((package for package in packages if package in TOOL_ENVIRONMENTS), None)
    declared = str(getattr(node_class, "VERSION", "")).split("+")[0].strip()
    return {tool: declared} if tool is not None and declared else {}


def _active_nodes(registry: NodeRegistry) -> list[tuple[str, Any]]:
    return [(node_id, node) for node_id, node in sorted(registry.all().items()) if not node.DEPRECATED]


def _identity(node_id: str, registry: NodeRegistry) -> dict[str, Any]:
    identity = node_environment_identity({"type": node_id}, registry)
    assert identity is not None, node_id
    return identity


def _workflow(*node_ids: str) -> dict[str, Any]:
    return {
        "nodes": [{"id": f"n{index}", "type": node_id, "params": {}} for index, node_id in enumerate(node_ids)],
        "edges": [],
    }


def test_barrnap_asks_for_the_release_its_options_belong_to(builtin_registry: NodeRegistry) -> None:
    """barrnap 0.9: the newer releases dropped two options the node always passes."""
    identity = _identity("barrnap", builtin_registry)
    assert identity == {"name": "barrnap", "packages": {"barrnap": "==0.9"}}


def test_ampvis2_keeps_its_r_release_beside_a_workflow_that_uses_another(
    builtin_registry: NodeRegistry,
) -> None:
    identity = _identity("ampvis2_core", builtin_registry)
    assert identity["name"] == "ampvis2"
    assert identity["packages"]["r-ampvis2"] == "==2.8.11"
    assert identity["packages"]["r-base"] == "4.4.*"

    plan = workflow_to_environment_plan(_workflow("ampvis2_core", "deseq2"), builtin_registry)
    assert "r-base" in plan.default_packages
    assert _identity("deseq2", builtin_registry)["packages"]["r-base"] == "4.5.3"
    assert [name for name, _packages in plan.named_environments] == ["ampvis2"]


def test_two_releases_of_one_tool_stand_in_one_workflow(builtin_registry: NodeRegistry) -> None:
    """Chopper 0.13.0 for one step and 0.9.2 for the other, in the same bundle."""
    plan = workflow_to_environment_plan(_workflow("chopper", "chopper_filter"), builtin_registry)

    assert plan.default_packages == ("chopper",)
    assert plan.named_environments == (("chopper-0-13", ("chopper",)),)
    assert _identity("chopper", builtin_registry)["packages"]["chopper"] == "==0.13.0"
    assert _identity("chopper_filter", builtin_registry)["packages"]["chopper"] == "0.9.2"


def test_a_beacon_import_fits_beside_a_python_step(builtin_registry: NodeRegistry) -> None:
    """beacon2-import 2.2.4 needs Python below 3.12 and a Python step asks for 3.12."""
    plan = workflow_to_environment_plan(_workflow("beacon2_analyses", "python_code"), builtin_registry)

    assert _identity("beacon2_analyses", builtin_registry)["name"] == "beacon2"
    assert _identity("python_code", builtin_registry)["name"] == "default"
    assert "python" in plan.default_packages
    assert "python" not in dict(plan.named_environments)["beacon2"]


@pytest.mark.parametrize("node_id", ["sniffles2_call", "busco", "crossmap_bam", "krakentools_combine_kreports"])
def test_a_python_tool_alone_in_its_environment_keeps_the_apps_interpreter(
    node_id: str, builtin_registry: NodeRegistry,
) -> None:
    """Their packages set no ceiling, so the solver would otherwise give them the newest Python."""
    identity = _identity(node_id, builtin_registry)
    assert identity["name"] != "default"
    assert identity["packages"]["python"] == "3.12.*"


def test_the_vcf_decompose_step_gets_a_vcflib_that_starts_on_every_computer(
    builtin_registry: NodeRegistry,
) -> None:
    """The packages of vcflib 1.0.9 and 1.0.10 stop on a processor without AVX-512; 1.0.15 does not.

    The step joins the vcflib family in its environment, so that pggb, which needs
    vcflib 1.0.10 of its own, can stand in the same workflow.
    """
    assert _identity("vcf_decompose", builtin_registry) == {
        "name": "vcflib",
        "packages": {"vcflib": "==1.0.15", "htslib": "1.23.1"},
    }
    assert _identity("vcflib_vcfwave", builtin_registry) == {
        "name": "vcflib",
        "packages": {"vcflib": "==1.0.15"},
    }
    plan = workflow_to_environment_plan(_workflow("vcf_decompose", "pggb"), builtin_registry)
    assert "vcflib" not in plan.default_packages
    assert dict(plan.named_environments)["vcflib"] == ("htslib", "vcflib")

    found = json.loads(SOLVED_PACKAGES.read_text(encoding="utf-8"))["versions"]
    assert "1.0.15" in found["vcflib"]
    assert "1.23.1" in found["htslib"]


def test_every_version_a_node_names_reaches_its_environment(builtin_registry: NodeRegistry) -> None:
    unmet: dict[tuple[str, str], str] = {}
    for node_id, node_class in _active_nodes(builtin_registry):
        identity = node_environment_identity({"type": node_id}, builtin_registry)
        if identity is None:
            continue
        packages = identity["packages"]
        for package, named in _tool_versions_of(node_id, node_class, packages).items():
            asked = _asked_version(packages[package])
            if not _is_met(named, asked):
                unmet[node_id, package] = f"{named} -> {asked}"

    missing = {pair: text for pair, text in unmet.items() if pair not in LEFT}
    assert not missing, (
        "these nodes do not get the version they name: "
        + "; ".join(f"{node} {package} ({text})" for (node, package), text in sorted(missing.items()))
        + ". Add one line to TOOL_ENVIRONMENT_VERSIONS and run "
        "scripts/check_node_environments.py --write-names, or put the pair in LEFT with its reason."
    )
    stale = sorted(pair for pair in LEFT if pair not in unmet)
    assert not stale, f"these pairs no longer need a reason in LEFT: {stale}"


def test_no_node_of_a_shipped_template_runs_another_release_than_the_app_shares(
    builtin_registry: NodeRegistry,
) -> None:
    """A node moved for its version would change what a template computes, and its committed lock with it."""
    for_another_release = set(TOOL_ENVIRONMENT_VERSIONS) - set(TOOLS_APART_FROM_SAMTOOLS) - set(TOOLS_APART_FROM_QUAST)
    for template in sorted(TEMPLATES.glob("*.json")):
        workflow = json.loads(template.read_text(encoding="utf-8"))
        for node in workflow.get("nodes", []):
            packages, node_class = node_packages(node, builtin_registry)
            if not packages or node_class is None:
                continue
            name = node_environment_name(node_class, packages)
            assert name not in for_another_release, (template.name, node.get("type"), name)


def test_the_command_of_a_moved_step_names_its_own_environment(builtin_registry: NodeRegistry) -> None:
    workflow_env = WorkflowEnv(ready=True, manifest_path=Path("/envs/abc/pixi.toml"))
    prefix = env_prefix_for_node(builtin_registry, {"type": "barrnap"}, workflow_env)
    assert prefix[-3:] == ["-e", "barrnap", "--"]


def test_the_environment_a_step_is_installed_into_is_the_one_it_is_started_in(
    builtin_registry: NodeRegistry,
) -> None:
    workflow_env = WorkflowEnv(ready=True, manifest_path=Path("/envs/abc/pixi.toml"))
    for node_id, _node_class in _active_nodes(builtin_registry):
        identity = node_environment_identity({"type": node_id}, builtin_registry)
        if identity is None:
            continue
        prefix = env_prefix_for_node(builtin_registry, {"type": node_id}, workflow_env)
        if not prefix:
            # A declarative CWL step brings its own verified runtime.
            continue
        started_in = prefix[prefix.index("-e") + 1] if "-e" in prefix else "default"
        assert started_in == identity["name"], node_id


def test_every_exact_version_an_environment_asks_for_was_found_in_a_channel(
    builtin_registry: NodeRegistry,
) -> None:
    found = json.loads(SOLVED_PACKAGES.read_text(encoding="utf-8"))["versions"]
    unknown: dict[str, set[str]] = {}
    for node_id, _node_class in _active_nodes(builtin_registry):
        identity = node_environment_identity({"type": node_id}, builtin_registry)
        if identity is None:
            continue
        for package, constraint in identity["packages"].items():
            version = _bare_version(_asked_version(constraint))
            if version and not any(character in version for character in "*<>=,| "):
                if version not in found.get(package, []):
                    unknown.setdefault(package, set()).add(version)
    assert not unknown, (
        "no channel is known to offer these versions: "
        + "; ".join(f"{package} {sorted(versions)}" for package, versions in sorted(unknown.items()))
        + ". Run scripts/check_node_environments.py --write-names once the solver accepts them."
    )


@pytest.mark.parametrize("environment", sorted(TOOL_ENVIRONMENT_VERSIONS))
def test_every_version_of_the_table_is_written_so_pixi_keeps_reading_it(environment: str) -> None:
    """pixi warns that a bare "9.5" will be an error in a future release."""
    for package, version in TOOL_ENVIRONMENT_VERSIONS[environment].items():
        assert version == "*" or version.endswith(".*") or version.startswith(("==", "<", ">")), (
            environment,
            package,
            version,
        )


def test_the_tool_of_an_environment_is_the_package_it_is_named_after() -> None:
    for environment, versions in TOOL_ENVIRONMENT_VERSIONS.items():
        tool = next(iter(versions))
        assert TOOL_ENVIRONMENTS[tool] == environment


def test_no_environment_is_described_twice() -> None:
    """Both tables feed ENVIRONMENT_PACKAGE_VERSIONS; a name in both would lose one entry."""
    assert set(CLASS_NAMED_ENVIRONMENT_VERSIONS).isdisjoint(TOOL_ENVIRONMENT_VERSIONS)
    assert len(ENVIRONMENT_PACKAGE_VERSIONS) == len(CLASS_NAMED_ENVIRONMENT_VERSIONS) + len(
        TOOL_ENVIRONMENT_VERSIONS
    )


def test_every_extra_package_belongs_to_an_environment_of_the_table() -> None:
    assert set(ENVIRONMENT_EXTRA_PACKAGES) <= set(TOOL_ENVIRONMENT_VERSIONS)


def test_a_custom_node_that_names_the_same_tool_and_version_joins_the_same_environment() -> None:
    mine = type("Mine", (), {"REQUIRED_CONDA_PACKAGES": ["vsearch"], "PACKAGE_CONSTRAINT": "vsearch==2.8.3"})
    assert node_environment_name(mine, {"vsearch"}) == "vsearch"
    other = type("Other", (), {"REQUIRED_CONDA_PACKAGES": ["vsearch"], "PACKAGE_CONSTRAINT": "vsearch==2.30.0"})
    assert node_environment_name(other, {"vsearch"}) is None


def test_a_helper_never_moves_a_node() -> None:
    """A step that needs mash 2.3 beside its tool stays where its tool is: mash is not what it runs."""
    mine = type("Mine", (), {
        "REQUIRED_CONDA_PACKAGES": ["odgi", "mash"],
        "PACKAGE_CONSTRAINT": "odgi==0.9.2; mash==2.3",
    })
    assert node_environment_name(mine, {"odgi", "mash"}) is None
    cactus = type("Cactus", (), {
        "REQUIRED_CONDA_PACKAGES": ["cactus", "mash"],
        "PACKAGE_CONSTRAINT": "cactus==2.9.9; mash==2.3",
    })
    assert node_environment_name(cactus, {"cactus", "mash"}) == "cactus"


def test_prose_beside_a_version_names_no_package() -> None:
    mine = type("Mine", (), {
        "PACKAGE_CONSTRAINT": "gffcompare==0.12.10; samtools==1.22.1 in the wrapper",
        "BIOCONDA_CONSTRAINT": "external binary diann 1.9.2",
        "CONDA_PACKAGE_CONSTRAINTS": {"openjdk": "17.*"},
    })
    assert named_versions(mine) == {"gffcompare": "0.12.10", "openjdk": "17.*"}


def test_a_lower_bound_keeps_its_operator() -> None:
    mine = type("Mine", (), {"PACKAGE_CONSTRAINTS": ["gnuplot>=6.0.4", "mummer4 = 4.0.1"]})
    assert named_versions(mine) == {"gnuplot": ">=6.0.4", "mummer4": "4.0.1"}


def test_a_moved_node_changes_the_environment_id_of_its_workflow(builtin_registry: NodeRegistry) -> None:
    """Its tools are installed once more, and its steps computed once more."""
    plan = workflow_to_environment_plan(_workflow("barrnap"), builtin_registry)
    assert plan.named_environments == (("barrnap", ("barrnap",)),)
    assert plan.default_packages == ()
    flat = WorkflowEnvironmentPlan(default_packages=("barrnap",))
    assert get_environment_plan_id(plan) != get_environment_plan_id(flat)
