"""Compact contract coverage for the focused BCFtools 1.24 family."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes.planned_outputs import outputs_by_name
from bionodulo.nodes.registry import NodeRegistry
from tests.support.paths import posix


OUTPUT = "/work/node"
FORMAT = r"%CHROM\t%POS\n"


CASES: list[tuple[str, dict[str, object], list[str]]] = [
    (
        "bcftools_mpileup",
        {"input_bams": ["a.bam"], "no_reference": True},
        ["bcftools", "mpileup", "--no-reference", "--threads", "4", "-Oz", "-o", f"{OUTPUT}/mpileup.vcf.gz", "a.bam"],
    ),
    (
        "bcftools_call",
        {"input_file": "in.vcf"},
        ["bcftools", "call", "-m", "--threads", "4", "-Oz", "-o", f"{OUTPUT}/called.vcf.gz", "in.vcf"],
    ),
    (
        "bcftools_filter",
        {"input_file": "in.vcf"},
        ["bcftools", "filter", "--threads", "4", "-Oz", "-o", f"{OUTPUT}/filtered.vcf.gz", "in.vcf"],
    ),
    (
        "bcftools_norm",
        {"input_file": "in.vcf", "multiallelics": "-both"},
        [
            "bcftools",
            "norm",
            "--multiallelics",
            "-both",
            "--sort",
            "pos",
            "--threads",
            "4",
            "-Oz",
            "-o",
            f"{OUTPUT}/normalized.vcf.gz",
            "in.vcf",
        ],
    ),
    (
        "bcftools_view",
        {"input_file": "in.vcf"},
        ["bcftools", "view", "--threads", "4", "-Oz", "-o", f"{OUTPUT}/view.vcf.gz", "in.vcf"],
    ),
    (
        "bcftools_concat",
        {"input_files": ["a.vcf", "b.vcf"]},
        ["bcftools", "concat", "--threads", "4", "-Oz", "-o", f"{OUTPUT}/concat.vcf.gz", "a.vcf", "b.vcf"],
    ),
    (
        "bcftools_merge",
        {"input_files": ["a.vcf", "b.vcf"], "no_index": True},
        ["bcftools", "merge", "--no-index", "--threads", "4", "-Oz", "-o", f"{OUTPUT}/merged.vcf.gz", "a.vcf", "b.vcf"],
    ),
    (
        "bcftools_isec",
        {"input_files": ["a.vcf.gz", "b.vcf.gz"], "input_indexes": ["a.vcf.gz.tbi", "b.vcf.gz.tbi"]},
        [
            "bcftools",
            "isec",
            "--nfiles",
            "=2",
            "--write",
            "1",
            "--collapse",
            "none",
            "-Oz",
            "-o",
            f"{OUTPUT}/isec.vcf.gz",
            "a.vcf.gz",
            "b.vcf.gz",
        ],
    ),
    (
        "bcftools_reheader",
        {"input_file": "in.vcf.gz", "samples": ["S1"]},
        ["bcftools", "reheader", "--samples-list", "S1", "-o", f"{OUTPUT}/reheadered.vcf.gz", "in.vcf.gz"],
    ),
    (
        "bcftools_stats",
        {"input_file": "in.vcf"},
        ["bcftools", "stats", "--collapse", "none", "in.vcf"],
    ),
    (
        "bcftools_consensus",
        {"input_file": "in.vcf.gz", "input_index": "in.vcf.gz.tbi", "reference": "ref.fa"},
        ["bcftools", "consensus", "--fasta-ref", "ref.fa", "in.vcf.gz"],
    ),
    (
        "bcftools_query",
        {"input_files": ["in.vcf"], "format": FORMAT},
        ["bcftools", "query", "-f", FORMAT, "-o", f"{OUTPUT}/query.tsv", "in.vcf"],
    ),
    (
        "bcftools_query_list_samples",
        {"input_file": "in.vcf"},
        ["bcftools", "query", "-l", "in.vcf"],
    ),
    (
        "bcftools_gtcheck",
        {"input_file": "in.vcf"},
        ["bcftools", "gtcheck", "-o", f"{OUTPUT}/gtcheck.tsv", "in.vcf"],
    ),
    (
        "bcftools_roh",
        {"input_file": "in.vcf"},
        ["bcftools", "roh", "-Or", "-o", f"{OUTPUT}/roh.tsv", "in.vcf"],
    ),
    (
        "bcftools_convert_to_vcf",
        {"mode": "gen_sample", "input_file": "in.gen", "sample_file": "in.samples"},
        [
            "bcftools",
            "convert",
            "--gensample2vcf",
            "in.gen,in.samples",
            "--threads",
            "4",
            "-Oz",
            "-o",
            f"{OUTPUT}/converted.vcf.gz",
        ],
    ),
    (
        "bcftools_convert_from_vcf",
        {"input_file": "in.vcf"},
        [
            "bcftools",
            "convert",
            "--gensample",
            f"{OUTPUT}/results/converted.gen,{OUTPUT}/results/converted.samples",
            "--threads",
            "4",
            "in.vcf",
        ],
    ),
    (
        "bcftools_cnv",
        {"input_file": "in.vcf", "query_sample": "S1"},
        ["bcftools", "cnv", "--output-dir", f"{OUTPUT}/results", "--query-sample", "S1", "in.vcf"],
    ),
    (
        "bcftools_csq",
        {"input_file": "in.vcf", "reference": "ref.fa", "reference_index": "ref.fa.fai", "gff_annot": "genes.gff3"},
        ["bcftools", "csq", "-f", "ref.fa", "-g", "genes.gff3", "-Oz", "-o", f"{OUTPUT}/csq.vcf.gz", "in.vcf"],
    ),
    ("bcftools_plugin_counts", {"input_file": "in.vcf"}, ["bcftools", "+counts", "in.vcf"]),
    (
        "bcftools_plugin_dosage",
        {"input_file": "in.vcf"},
        ["bcftools", "+dosage", "in.vcf", "--", "-t", "PL,GL,GT"],
    ),
    (
        "bcftools_plugin_missing2ref",
        {"input_file": "in.vcf"},
        ["bcftools", "+missing2ref", "-Oz", "-o", f"{OUTPUT}/missing2ref.vcf.gz", "in.vcf"],
    ),
    (
        "bcftools_plugin_tag2tag",
        {"input_file": "in.vcf"},
        ["bcftools", "+tag2tag", "-Oz", "-o", f"{OUTPUT}/tag2tag.vcf.gz", "in.vcf", "--", "--GP-to-GL"],
    ),
    (
        "bcftools_plugin_fill_an_ac",
        {"input_file": "in.vcf"},
        ["bcftools", "+fill-AN-AC", "-Oz", "-o", f"{OUTPUT}/fill_an_ac.vcf.gz", "in.vcf"],
    ),
    (
        "bcftools_plugin_fill_tags",
        {"input_file": "in.vcf"},
        ["bcftools", "+fill-tags", "-Oz", "-o", f"{OUTPUT}/fill_tags.vcf.gz", "in.vcf", "--", "--tags", "all"],
    ),
    (
        "bcftools_plugin_setgt",
        {"input_file": "in.vcf"},
        ["bcftools", "+setGT", "-Oz", "-o", f"{OUTPUT}/setgt.vcf.gz", "in.vcf", "--", "-t", ".", "-n", "0"],
    ),
    (
        "bcftools_plugin_fixploidy",
        {"input_file": "in.vcf"},
        [
            "bcftools",
            "+fixploidy",
            "-Oz",
            "-o",
            f"{OUTPUT}/fixploidy.vcf.gz",
            "in.vcf",
            "--",
            "--tags",
            "GT",
        ],
    ),
    (
        "bcftools_plugin_mendelian",
        {"input_file": "in.vcf", "child": "C", "father": "F", "mother": "M"},
        [
            "bcftools",
            "+mendelian2",
            "-Oz",
            "-o",
            f"{OUTPUT}/mendelian.vcf.gz",
            "--mode",
            "a",
            "--pfm",
            "2X:C,F,M",
            "--rules",
            "GRCh37",
            "in.vcf",
        ],
    ),
    (
        "bcftools_plugin_impute_info",
        {"input_file": "in.vcf"},
        ["bcftools", "+impute-info", "-Oz", "-o", f"{OUTPUT}/impute_info.vcf.gz", "in.vcf"],
    ),
    (
        "bcftools_plugin_color_chrs",
        {"input_file": "in.vcf", "sample_a": "A", "sample_b": "B"},
        ["bcftools", "+color-chrs", "in.vcf", "--", "--unrelated", "A,B", "-p", f"{OUTPUT}/color_chrs"],
    ),
    (
        "bcftools_plugin_frameshifts",
        {"input_file": "in.vcf", "exons": "exons.bed.gz", "exons_index": "exons.bed.gz.tbi"},
        [
            "bcftools",
            "+frameshifts",
            "-Oz",
            "-o",
            f"{OUTPUT}/frameshifts.vcf.gz",
            "in.vcf",
            "--",
            "--exons",
            "exons.bed.gz",
        ],
    ),
    (
        "bcftools_plugin_split_vep",
        {"input_file": "in.vcf", "columns": "Consequence"},
        ["bcftools", "+split-vep", "--columns", "Consequence", "-Oz", "-o", f"{OUTPUT}/split_vep.vcf.gz", "in.vcf"],
    ),
]


CORE_NODE_IDS = {case[0] for case in CASES[:19]}
PLUGIN_NODE_IDS = {case[0] for case in CASES[19:]}


@pytest.fixture(scope="module")
def registry() -> NodeRegistry:
    result = NodeRegistry.create_isolated()
    result.load_builtin_nodes()
    return result


@pytest.mark.parametrize("node_id,inputs,expected", CASES, ids=[case[0] for case in CASES])
def test_bcftools_contract_renders_native_argv(
    registry: NodeRegistry,
    node_id: str,
    inputs: dict[str, object],
    expected: list[str],
) -> None:
    node_class = registry.get(node_id)
    rendered_inputs = {"output": OUTPUT, **inputs}
    assert node_class.VALIDATE_INPUTS(rendered_inputs) is True
    assert posix(node_class.render_command(rendered_inputs)) == posix(expected)
    assert not {">", "|", "&&"}.intersection(expected)


@pytest.mark.parametrize("node_id,_,__", CASES, ids=[case[0] for case in CASES])
def test_bcftools_family_metadata_and_outputs(
    registry: NodeRegistry,
    node_id: str,
    _: dict[str, object],
    __: list[str],
    tmp_path: Path,
) -> None:
    node_class = registry.get(node_id)
    assert node_class.VERSION == "1.24"
    assert node_class.GIT_COMMIT == "fb9f0f783e0f67d734f6fa7fe4df9d230522f196"
    if node_id == "bcftools_cnv":
        assert node_class.REQUIRED_EXECUTABLES == ["bcftools", "python"]
        assert node_class.REQUIRED_CONDA_PACKAGES == [
            "bcftools",
            "htslib",
            "python",
            "numpy",
            "matplotlib",
        ]
    else:
        assert node_class.REQUIRED_EXECUTABLES == ["bcftools"]
        assert node_class.REQUIRED_CONDA_PACKAGES == ["bcftools", "htslib"]
    if node_id in CORE_NODE_IDS | PLUGIN_NODE_IDS:
        assert node_class.SOURCE_REVISION == node_class.GIT_COMMIT
        assert node_class.UPSTREAM_SOURCE
        assert node_class.UPSTREAM_SOURCE in node_class.SOURCE_PATHS
        assert node_class.UPSTREAM_DOC in node_class.SOURCE_PATHS
        assert all(url.startswith("https://github.com/samtools/bcftools/blob/") for url in node_class.SOURCE_URLS)
        assert node_class.AUDIT_STATUS == "contract-checked-no-external-execution"
        assert node_class.EXECUTION_EVIDENCE == "not-run"
    assert node_class.DOCUMENTATION_URL.startswith("https://")
    assert node_class.SHELL is False
    outputs = node_class.PLAN_OUTPUTS({}, tmp_path)
    assert outputs
    assert outputs[0].parent == tmp_path / node_id or outputs[0].parent.parent == tmp_path / node_id


def test_bcftools_registry_moves_exactly_the_wrapped_family_ids(registry: NodeRegistry) -> None:
    expected = {case[0] for case in CASES}
    assert len(expected) == 32
    assert expected.issubset(registry.all())
    for node_id in expected:
        assert registry.get(node_id).__module__.startswith("bionodulo.nodes.builtin.bcftools_family")
    assert not {
        node_id
        for node_id, node_class in registry.all().items()
        if node_id.startswith("bcftools_") and node_class.__module__.endswith("wrapped_bcftools")
    }


@pytest.mark.parametrize(
    "node_id,inputs",
    [
        ("bcftools_mpileup", {"input_bams": ["a.bam"], "reference": "ref.fa"}),
        ("bcftools_mpileup", {"input_bams": ["a.bam"], "no_reference": True, "regions": "chr1"}),
        ("bcftools_norm", {"input_file": "in.vcf", "reference": "ref.fa"}),
        ("bcftools_merge", {"input_files": ["a.vcf.gz", "b.vcf.gz"]}),
        ("bcftools_isec", {"input_files": ["a.vcf.gz", "b.vcf.gz"], "input_indexes": ["wrong.tbi"]}),
        ("bcftools_consensus", {"input_file": "in.vcf.gz", "input_index": "wrong.tbi", "reference": "ref.fa"}),
        ("bcftools_view", {"input_file": "in.bcf", "input_index": "in.bcf.tbi", "regions": "chr1"}),
        ("bcftools_plugin_frameshifts", {"input_file": "in.vcf", "exons": "exons.bed.gz", "exons_index": "wrong.tbi"}),
    ],
)
def test_bcftools_random_access_contracts_fail_closed(
    registry: NodeRegistry,
    node_id: str,
    inputs: dict[str, object],
) -> None:
    assert registry.get(node_id).VALIDATE_INPUTS(inputs) is not True


def test_bcftools_filter_preserves_official_template_expr_alias(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_filter")
    command = posix(node_class.render_command({"vcf": "in.vcf", "expr": "QUAL>=20", "output": OUTPUT, "threads": 0}))
    assert command == [
        "bcftools",
        "filter",
        "--include",
        "QUAL>=20",
        "-Oz",
        "-o",
        f"{OUTPUT}/filtered.vcf.gz",
        "in.vcf",
    ]


def test_bcftools_filter_requires_soft_filter_for_mask_modes(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_filter")
    assert "soft_filter" in str(node_class.VALIDATE_INPUTS({"input_file": "in.vcf", "mask": "chr1:1-10"}))
    assert (
        node_class.VALIDATE_INPUTS(
            {
                "input_file": "in.vcf",
                "mask": "chr1:1-10",
                "soft_filter": "Masked",
            }
        )
        is True
    )


@pytest.mark.parametrize(
    "value",
    ["-1", "3:bad", "3:indel,bad", "3:"],
)
def test_bcftools_filter_rejects_source_invalid_snp_gap_syntax(
    registry: NodeRegistry,
    value: str,
) -> None:
    node_class = registry.get("bcftools_filter")
    assert node_class.VALIDATE_INPUTS({"input_file": "in.vcf", "snp_gap": value}) is not True


def test_bcftools_filter_accepts_documented_unbounded_threads_and_gap_types(
    registry: NodeRegistry,
) -> None:
    node_class = registry.get("bcftools_filter")
    inputs = {
        "input_file": "in.vcf",
        "threads": 256,
        "snp_gap": "3:indel,mnp,bnd,other,overlap",
        "soft_filter": "Gap",
        "mask_file": "regions.bed",
    }
    assert node_class.VALIDATE_INPUTS(inputs) is True
    assert node_class.render_command({**inputs, "output": OUTPUT})[:4] == [
        "bcftools",
        "filter",
        "--soft-filter",
        "Gap",
    ]


@pytest.mark.parametrize("target", ["r:0", "r:1", ".,r:0.5"])
def test_bcftools_setgt_rejects_source_invalid_target_syntax(
    registry: NodeRegistry,
    target: str,
) -> None:
    node_class = registry.get("bcftools_plugin_setgt")
    assert node_class.VALIDATE_INPUTS({"input_file": "in.vcf", "target_gt": target}) is not True


def test_bcftools_stdout_and_dynamic_output_modes(registry: NodeRegistry) -> None:
    stdout_nodes = {
        "bcftools_stats",
        "bcftools_consensus",
        "bcftools_query_list_samples",
        "bcftools_plugin_counts",
        "bcftools_plugin_dosage",
    }
    directory_nodes = {"bcftools_cnv", "bcftools_convert_from_vcf"}
    for node_id, _, _ in CASES:
        node_class = registry.get(node_id)
        assert (node_class.STDOUT_OUTPUT_INDEX == 0) is (node_id in stdout_nodes)
        if node_id in directory_nodes:
            assert node_class.RETURN_TYPES == ("DIRECTORY",)


@pytest.mark.parametrize(
    "node_id,inputs",
    [
        ("bcftools_call", {"input_file": "in.vcf", "regions": "chr1", "regions_file": "regions.txt"}),
        ("bcftools_view", {"input_file": "in.vcf", "targets": "chr1", "targets_file": "targets.txt"}),
        ("bcftools_stats", {"input_file": "in.vcf", "samples": "S1", "samples_file": "samples.txt"}),
        ("bcftools_filter", {"input_file": "in.vcf", "threads": -1}),
        ("bcftools_filter", {"input_file": "in.vcf", "regions_overlap": "bad"}),
    ],
)
def test_bcftools_common_parser_invariants_fail_closed(
    registry: NodeRegistry,
    node_id: str,
    inputs: dict[str, object],
) -> None:
    assert registry.get(node_id).VALIDATE_INPUTS(inputs) is not True


def test_bcftools_mpileup_zero_depth_means_unlimited(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_mpileup")
    inputs = {"input_bams": ["a.bam"], "no_reference": True, "max_depth": 0, "threads": 0}
    assert node_class.VALIDATE_INPUTS(inputs) is True
    assert posix(node_class.render_command({**inputs, "output": OUTPUT})) == [
        "bcftools",
        "mpileup",
        "--no-reference",
        "--max-depth",
        "0",
        "-Oz",
        "-o",
        f"{OUTPUT}/mpileup.vcf.gz",
        "a.bam",
    ]


@pytest.mark.parametrize(
    "extra",
    [
        {"constrain": "trio"},
        {"constrain": "alleles"},
        {"constrain": "alleles", "caller": "consensus", "targets": "chr1"},
        {"insert_missed": True},
        {"gvcf": ["5"], "variants_only": True},
        {"caller": "consensus", "group_samples": "groups.tsv"},
        {"group_samples_tag": "AD"},
        {"caller": "consensus", "prior_freqs": "AN,AC"},
        {"caller": "consensus", "prior": 0.001},
        {"pval_threshold": 0.5},
        {"novel_rate": "1e-8"},
        {"ploidy": "GRCh38", "ploidy_file": "ploidy.tsv"},
    ],
)
def test_bcftools_call_rejects_source_invalid_or_nonfunctional_modes(
    registry: NodeRegistry,
    extra: dict[str, object],
) -> None:
    assert registry.get("bcftools_call").VALIDATE_INPUTS({"input_file": "in.vcf", **extra}) is not True


def test_bcftools_call_accepts_allele_constraint_with_targets(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_call")
    inputs = {
        "input_file": "in.vcf",
        "constrain": "alleles",
        "targets_file": "alleles.tsv.gz",
        "insert_missed": True,
        "threads": 0,
        "output": OUTPUT,
    }
    assert node_class.VALIDATE_INPUTS(inputs) is True
    assert posix(node_class.render_command(inputs)) == [
        "bcftools",
        "call",
        "-m",
        "--constrain",
        "alleles",
        "--targets-file",
        "alleles.tsv.gz",
        "--insert-missed",
        "-Oz",
        "-o",
        f"{OUTPUT}/called.vcf.gz",
        "in.vcf",
    ]


def test_bcftools_filter_accepts_combined_append_reset_mode(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_filter")
    inputs = {"input_file": "in.vcf", "mode": "+x", "threads": 0, "output": OUTPUT}
    assert node_class.VALIDATE_INPUTS(inputs) is True
    assert node_class.render_command(inputs)[2:4] == ["--mode", "+x"]


@pytest.mark.parametrize(
    "inputs",
    [
        {"input_file": "in.vcf"},
        {"input_file": "in.vcf", "atom_overlaps": ".", "rm_dup": "exact"},
        {"input_file": "in.vcf", "multi_overlaps": ".", "atomize": True},
        {"input_file": "in.vcf", "strict_filter": True, "multiallelics": "-both"},
    ],
)
def test_bcftools_norm_rejects_missing_or_mismatched_operations(
    registry: NodeRegistry,
    inputs: dict[str, object],
) -> None:
    assert registry.get("bcftools_norm").VALIDATE_INPUTS(inputs) is not True


def test_bcftools_norm_accepts_unbounded_nonnegative_threads(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_norm")
    inputs = {"input_file": "in.vcf", "atomize": True, "threads": 256}
    assert node_class.VALIDATE_INPUTS(inputs) is True


@pytest.mark.parametrize(
    "extra",
    [
        {"ligate_force": True},
        {"ligate_warn": True},
        {"naive": True, "naive_force": True},
        {"allow_overlaps": True, "rm_duplicates": True, "rm_dups": "exact"},
        {"ligate": True, "ligate_force": True, "ligate_warn": True},
    ],
)
def test_bcftools_concat_rejects_silent_or_conflicting_modes(
    registry: NodeRegistry,
    extra: dict[str, object],
) -> None:
    inputs = {"input_files": ["a.vcf", "b.vcf"], **extra}
    assert registry.get("bcftools_concat").VALIDATE_INPUTS(inputs) is not True


def test_bcftools_merge_force_single_allows_one_indexed_input(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_merge")
    inputs = {
        "input_files": ["a.vcf.gz"],
        "input_indexes": ["a.vcf.gz.tbi"],
        "force_single": True,
        "threads": 0,
        "output": OUTPUT,
    }
    assert node_class.VALIDATE_INPUTS(inputs) is True
    assert posix(node_class.render_command(inputs)) == [
        "bcftools",
        "merge",
        "--force-single",
        "-Oz",
        "-o",
        f"{OUTPUT}/merged.vcf.gz",
        "a.vcf.gz",
    ]
    assert node_class.VALIDATE_INPUTS({"input_files": ["a.vcf"], "no_index": True}) is not True


def test_bcftools_consensus_binds_each_replacement_to_its_mask(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_consensus")
    inputs = {
        "input_file": "in.vcf.gz",
        "input_index": "in.vcf.gz.tbi",
        "reference": "ref.fa",
        "iupac_codes": False,
        "masks": ["first.bed", "second.bed"],
        "mask_with": ["lc", "?"],
    }
    assert node_class.VALIDATE_INPUTS(inputs) is True
    assert node_class.render_command(inputs) == [
        "bcftools",
        "consensus",
        "--fasta-ref",
        "ref.fa",
        "--mask",
        "first.bed",
        "--mask-with",
        "lc",
        "--mask",
        "second.bed",
        "--mask-with",
        "?",
        "in.vcf.gz",
    ]
    assert node_class.VALIDATE_INPUTS({**inputs, "haplotype": "1"}) is True


@pytest.mark.parametrize(
    "extra",
    [
        {"mask_with": ["N"]},
        {"masks": ["a.bed", "b.bed"], "mask_with": ["N", "lc", "uc"]},
        {"masks": ["a.bed"], "mask_with": ["many"]},
        {"absent": "NA"},
        {"mark_ins": "upper"},
        {"mark_snv": "\n"},
    ],
)
def test_bcftools_consensus_rejects_source_invalid_marking_options(
    registry: NodeRegistry,
    extra: dict[str, object],
) -> None:
    inputs = {
        "input_file": "in.vcf.gz",
        "input_index": "in.vcf.gz.tbi",
        "reference": "ref.fa",
        **extra,
    }
    assert registry.get("bcftools_consensus").VALIDATE_INPUTS(inputs) is not True


@pytest.mark.parametrize(
    "extra",
    [
        {"samples": "S1"},
        {"use": "GT,DP"},
        {"use": "GT,PL,GT"},
        {"use": "GT,PL"},
        {"pairs": "A,B,C"},
        {"homs_only": True},
        {"samples": "gt:G"},
        {"samples_file": "list.txt"},
        {"samples_file": "gt:list.txt", "samples_file_source": "gt"},
        {"samples_file_source": "qry"},
    ],
)
def test_bcftools_gtcheck_rejects_invalid_selectors_and_modes(
    registry: NodeRegistry,
    extra: dict[str, object],
) -> None:
    assert registry.get("bcftools_gtcheck").VALIDATE_INPUTS({"input_file": "in.vcf", **extra}) is not True


def test_bcftools_gtcheck_accepts_distinct_prefixed_selectors(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_gtcheck")
    inputs = {
        "input_file": "in.vcf.gz",
        "input_index": "in.vcf.gz.tbi",
        "genotypes": "reference.vcf.gz",
        "genotypes_index": "reference.vcf.gz.tbi",
        "samples": "qry:A",
        "samples_file": "list.txt",
        "samples_file_source": "gt",
        "use": "GT,PL",
        "output": OUTPUT,
    }
    assert node_class.VALIDATE_INPUTS(inputs) is True
    assert posix(node_class.render_command(inputs)) == [
        "bcftools",
        "gtcheck",
        "--genotypes",
        "reference.vcf.gz",
        "--samples",
        "qry:A",
        "--samples-file",
        "gt:list.txt",
        "--use",
        "GT,PL",
        "-o",
        f"{OUTPUT}/gtcheck.tsv",
        "in.vcf.gz",
    ]


def test_bcftools_roh_af_fallback_and_plain_output_contract(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_roh")
    valid = {"input_file": "in.vcf", "af_default": 0.1, "af_tag": "AF"}
    assert node_class.VALIDATE_INPUTS(valid) is True
    assert node_class.VALIDATE_INPUTS({"input_file": "in.vcf", "af_tag": "AF", "estimate_af": "-"}) is not True
    assert node_class.VALIDATE_INPUTS({"input_file": "in.vcf", "af_file": "af.tsv", "targets": "chr1"}) is not True
    assert node_class.VALIDATE_INPUTS({"input_file": "in.vcf", "output_type": "rz"}) is not True
    rendered = posix(node_class.render_command({"input_file": "in.vcf", "output_type": "sr", "threads": 8, "output": OUTPUT}))
    assert rendered[-6:] == ["--threads", "8", "-Osr", "-o", f"{OUTPUT}/roh.tsv", "in.vcf"]


@pytest.mark.asyncio
async def test_bcftools_query_list_samples_takes_the_names_from_stdout(
    registry: NodeRegistry,
    tmp_path: Path,
) -> None:
    class Context:
        node_dir = tmp_path / "run"

        async def run_command(self, command: list[str], **kwargs: Any) -> dict[str, Any]:
            Path(kwargs["stdout_path"]).write_text("S1\nS2\n", encoding="utf-8")
            return {"returncode": 0, "stdout": "", "stderr": ""}

    node_class = registry.get("bcftools_query_list_samples")
    result = await node_class().run(input_file="in.vcf", context=Context())
    assert Path(result[0]).name == "samples.tsv"
    assert Path(result[0]).read_text(encoding="utf-8") == "S1\nS2\n"


def test_bcftools_query_writes_the_list_that_vcf_list_reads(registry: NodeRegistry, tmp_path: Path) -> None:
    node_class = registry.get("bcftools_query")
    inputs: dict[str, object] = {"input_files": ["a.vcf", "b.vcf"], "format": FORMAT, "output": str(tmp_path)}
    assert node_class.VALIDATE_INPUTS(inputs) is True
    node_class.PREPARE_EXECUTION(inputs, [tmp_path / "query.tsv"])
    command = node_class.render_command(inputs)
    listing = Path(command[command.index("--vcf-list") + 1])
    assert listing == tmp_path / "vcf_list.txt"
    assert listing.read_bytes() == b"a.vcf\nb.vcf\n"
    assert "a.vcf" not in command and "b.vcf" not in command
    assert "index" in str(node_class.VALIDATE_INPUTS({**inputs, "regions": "chr1"}))


def test_bcftools_query_one_file_stays_a_positional_argument(registry: NodeRegistry, tmp_path: Path) -> None:
    node_class = registry.get("bcftools_query")
    inputs: dict[str, object] = {
        "input_files": ["a.vcf.gz"],
        "input_indexes": ["a.vcf.gz.tbi"],
        "format": FORMAT,
        "regions": "chr1",
        "regions_overlap": "2",
        "output": str(tmp_path),
    }
    assert node_class.VALIDATE_INPUTS(inputs) is True
    node_class.PREPARE_EXECUTION(inputs, [tmp_path / "query.tsv"])
    command = node_class.render_command(inputs)
    assert command[-1] == "a.vcf.gz"
    assert "--vcf-list" not in command
    assert not (tmp_path / "vcf_list.txt").exists()


def test_bcftools_roh_frequency_file_goes_with_its_own_index(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_roh")
    inputs = {"input_file": "in.vcf", "af_file": "af.tab.gz", "af_file_index": "af.tab.gz.tbi", "output": OUTPUT}
    assert node_class.VALIDATE_INPUTS(inputs) is True
    command = node_class.render_command(inputs)
    assert command[command.index("--AF-file") + 1] == "af.tab.gz"
    assert "af.tab.gz.tbi" not in command
    assert "af_file_index" in str(node_class.VALIDATE_INPUTS({**inputs, "af_file_index": "other.tbi"}))
    assert node_class.VALIDATE_INPUTS({"input_file": "in.vcf", "af_file_index": "af.tab.gz.tbi"}) is not True


@pytest.mark.parametrize("suffix", [".tbi", ".csi"])
def test_bcftools_roh_frequency_file_index_beside_it_is_enough(
    registry: NodeRegistry,
    tmp_path: Path,
    suffix: str,
) -> None:
    node_class = registry.get("bcftools_roh")
    af_file = tmp_path / "af.tab.gz"
    inputs = {"input_file": "in.vcf", "af_file": str(af_file), "af_file_index": ""}
    assert "tabix" in str(node_class.VALIDATE_INPUTS(inputs))
    Path(f"{af_file}{suffix}").write_bytes(b"index")
    assert node_class.VALIDATE_INPUTS(inputs) is True


@pytest.mark.parametrize(
    "inputs",
    [
        {"mode": "gen_sample", "input_file": "in.gen", "sample_file": "in.samples", "sex_file": "sex.tsv"},
        {"mode": "gen_sample", "input_file": "in.gen", "sample_file": "in.samples", "haploid2diploid": True},
        {"mode": "hap_sample", "input_file": "in.hap", "sample_file": "in.samples", "convert_3n6": True},
        {
            "mode": "hap_legend_sample",
            "input_file": "in.hap",
            "legend_file": "in.legend",
            "sample_file": "in.samples",
            "vcf_ids": True,
        },
    ],
)
def test_bcftools_convert_to_vcf_rejects_noop_or_unsupported_flags(
    registry: NodeRegistry,
    inputs: dict[str, object],
) -> None:
    assert registry.get("bcftools_convert_to_vcf").VALIDATE_INPUTS(inputs) is not True


def test_bcftools_convert_to_vcf_renders_gen_format_controls(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_convert_to_vcf")
    inputs = {
        "mode": "gen_sample",
        "input_file": "in.gen",
        "sample_file": "in.samples",
        "convert_3n6": True,
        "vcf_ids": True,
        "threads": 0,
        "output": OUTPUT,
    }
    assert node_class.VALIDATE_INPUTS(inputs) is True
    assert posix(node_class.render_command(inputs)) == [
        "bcftools",
        "convert",
        "--gensample2vcf",
        "in.gen,in.samples",
        "--3N6",
        "--vcf-ids",
        "-Oz",
        "-o",
        f"{OUTPUT}/converted.vcf.gz",
    ]


def test_bcftools_convert_from_vcf_restores_documented_controls(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_convert_from_vcf")
    inputs = {
        "input_file": "in.vcf",
        "convert_to": "gen_sample",
        "tag": "GP",
        "convert_3n6": True,
        "vcf_ids": True,
        "sex_file": "sex.tsv",
        "keep_duplicates": True,
        "include": "QUAL>20",
        "targets": "chr1",
        "samples": "S1",
        "threads": 0,
        "output": OUTPUT,
    }
    assert node_class.VALIDATE_INPUTS(inputs) is True
    command = posix(node_class.render_command(inputs))
    assert command[:4] == [
        "bcftools",
        "convert",
        "--gensample",
        f"{OUTPUT}/results/converted.gen,{OUTPUT}/results/converted.samples",
    ]
    assert command[4:] == [
        "--tag",
        "GP",
        "--3N6",
        "--vcf-ids",
        "--sex",
        "sex.tsv",
        "--keep-duplicates",
        "--include",
        "QUAL>20",
        "--samples",
        "S1",
        "--targets",
        "chr1",
        "in.vcf",
    ]


@pytest.mark.parametrize(
    "extra",
    [
        {"tag": "GL"},
        {"haploid2diploid": True},
        {"convert_to": "hap_sample", "tag": "GT"},
        {"convert_to": "hap_legend_sample", "keep_duplicates": True},
    ],
)
def test_bcftools_convert_from_vcf_rejects_mode_specific_noops(
    registry: NodeRegistry,
    extra: dict[str, object],
) -> None:
    assert registry.get("bcftools_convert_from_vcf").VALIDATE_INPUTS({"input_file": "in.vcf", **extra}) is not True


def test_bcftools_cnv_allows_source_default_single_sample(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_cnv")
    inputs = {"input_file": "in.vcf", "output": OUTPUT}
    assert node_class.VALIDATE_INPUTS(inputs) is True
    assert posix(node_class.render_command(inputs)) == [
        "bcftools",
        "cnv",
        "--output-dir",
        f"{OUTPUT}/results",
        "in.vcf",
    ]
    assert node_class.VALIDATE_INPUTS({"input_file": "in.vcf", "control_sample": "control"}) is not True


def test_bcftools_csq_enforces_trim_bound_and_renders_threads(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_csq")
    base = {
        "input_file": "in.vcf",
        "reference": "ref.fa",
        "reference_index": "ref.fa.fai",
        "gff_annot": "genes.gff3",
    }
    assert node_class.VALIDATE_INPUTS({**base, "trim_protein_seq": 0}) is not True
    command = posix(node_class.render_command({**base, "threads": 6, "output": OUTPUT}))
    assert command[-6:] == [
        "--threads",
        "6",
        "-Oz",
        "-o",
        f"{OUTPUT}/csq.vcf.gz",
        "in.vcf",
    ]


def test_bcftools_plugin_general_options_are_native_and_indexed(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_plugin_missing2ref")
    inputs = {
        "input_file": "in.vcf.gz",
        "input_index": "in.vcf.gz.tbi",
        "regions": "chr1",
        "regions_overlap": "record",
        "targets": "chr1:10-20",
        "targets_overlap": "pos",
        "threads": 3,
        "phased": True,
        "output": OUTPUT,
    }
    assert node_class.VALIDATE_INPUTS(inputs) is True
    assert posix(node_class.render_command(inputs)) == [
        "bcftools",
        "+missing2ref",
        "--regions",
        "chr1",
        "--regions-overlap",
        "record",
        "--targets",
        "chr1:10-20",
        "--targets-overlap",
        "pos",
        "--threads",
        "3",
        "-Oz",
        "-o",
        f"{OUTPUT}/missing2ref.vcf.gz",
        "in.vcf.gz",
        "--",
        "--phased",
    ]
    assert node_class.VALIDATE_INPUTS({**inputs, "input_index": "wrong.tbi"}) is not True


def test_bcftools_plugin_dosage_supports_general_record_filters(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_plugin_dosage")
    inputs = {
        "input_file": "in.vcf.gz",
        "input_index": "in.vcf.gz.tbi",
        "regions": "chr2",
        "include": "QUAL>20",
        "tags": ["GT"],
    }
    assert node_class.VALIDATE_INPUTS(inputs) is True
    assert node_class.render_command(inputs) == [
        "bcftools",
        "+dosage",
        "--include",
        "QUAL>20",
        "--regions",
        "chr2",
        "in.vcf.gz",
        "--",
        "-t",
        "GT",
    ]


@pytest.mark.parametrize("conversion", ["XX-to-LXX", "PL-to-LPL", "AD-to-LAD"])
def test_bcftools_plugin_tag2tag_rejects_upstream_todo_modes(
    registry: NodeRegistry,
    conversion: str,
) -> None:
    node_class = registry.get("bcftools_plugin_tag2tag")
    assert node_class.VALIDATE_INPUTS({"input_file": "in.vcf", "conversion": conversion}) is not True


@pytest.mark.parametrize(
    "extra",
    [
        {"defaults": "bad"},
        {"defaults": "AD:.,AD:0", "conversion": "LXX-to-XX"},
        {"defaults": "AD:.", "conversion": "GP-to-GL"},
        {"defaults": "AD:.", "conversion": "LPL-to-PL"},
        {"defaults": "PL:.", "conversion": "LAD-to-AD"},
        {"skip_nalt": 2, "conversion": "PL-to-GT"},
        {"threshold": 0.2, "conversion": "PL-to-GP"},
    ],
)
def test_bcftools_plugin_tag2tag_rejects_invalid_or_noop_controls(
    registry: NodeRegistry,
    extra: dict[str, object],
) -> None:
    node_class = registry.get("bcftools_plugin_tag2tag")
    assert node_class.VALIDATE_INPUTS({"input_file": "in.vcf", **extra}) is not True


def test_bcftools_plugin_tag2tag_preserves_zero_hard_call_threshold(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_plugin_tag2tag")
    inputs = {
        "input_file": "in.vcf",
        "conversion": "GP-to-GT",
        "threshold": 0,
        "output": OUTPUT,
    }
    assert node_class.VALIDATE_INPUTS(inputs) is True
    assert node_class.render_command(inputs)[-3:] == ["--GP-to-GT", "--threshold", "0"]
    assert node_class.INPUT_TYPES()["optional"]["threshold"][1]["default"] == 0.1


@pytest.mark.parametrize(
    "extra",
    [
        {"target_gt": "a,r:0.5"},
        {"target_gt": "b:AD"},
        {"new_gt": "c:0/"},
        {"seed": 7},
    ],
)
def test_bcftools_plugin_setgt_rejects_parser_invalid_or_noop_controls(
    registry: NodeRegistry,
    extra: dict[str, object],
) -> None:
    assert registry.get("bcftools_plugin_setgt").VALIDATE_INPUTS({"input_file": "in.vcf", **extra}) is not True


def test_bcftools_plugin_setgt_accepts_source_valid_random_and_binomial_modes(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_plugin_setgt")
    assert node_class.VALIDATE_INPUTS({"input_file": "in.vcf", "target_gt": "b:AD<1e-3", "new_gt": "Mp"}) is True
    random_inputs = {
        "input_file": "in.vcf",
        "target_gt": "r:0.25",
        "new_gt": "0p",
        "seed": 7,
        "output": OUTPUT,
    }
    assert node_class.VALIDATE_INPUTS(random_inputs) is True
    assert node_class.render_command(random_inputs)[-6:] == [
        "-t",
        "r:0.25",
        "-n",
        "0p",
        "--seed",
        "7",
    ]


@pytest.mark.parametrize(
    "extra",
    [
        {"force_ploidy": 1, "sex": "sex.tsv"},
        {"force_ploidy": 1, "ploidy_file": "ploidy.tsv"},
        {"default_ploidy": 3},
        {"default_ploidy": 1.5, "ploidy_file": "ploidy.tsv"},
    ],
)
def test_bcftools_plugin_fixploidy_rejects_ignored_or_noninteger_controls(
    registry: NodeRegistry,
    extra: dict[str, object],
) -> None:
    assert registry.get("bcftools_plugin_fixploidy").VALIDATE_INPUTS({"input_file": "in.vcf", **extra}) is not True


def test_bcftools_plugin_fixploidy_binds_default_to_map(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_plugin_fixploidy")
    inputs = {
        "input_file": "in.vcf",
        "ploidy_file": "ploidy.tsv",
        "sex": "sex.tsv",
        "default_ploidy": 3,
        "threads": 2,
        "output": OUTPUT,
    }
    assert node_class.VALIDATE_INPUTS(inputs) is True
    command = posix(node_class.render_command(inputs))
    assert command[2:8] == ["--threads", "2", "-Oz", "-o", f"{OUTPUT}/fixploidy.vcf.gz", "in.vcf"]
    assert command[-8:] == [
        "--tags",
        "GT",
        "--default-ploidy",
        "3",
        "--ploidy",
        "ploidy.tsv",
        "--sex",
        "sex.tsv",
    ]


def test_bcftools_plugin_mendelian_run_parser_has_no_plugin_separator(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_plugin_mendelian")
    inputs = {
        "input_file": "in.vcf.gz",
        "input_index": "in.vcf.gz.tbi",
        "child": "C",
        "father": "F",
        "mother": "M",
        "regions": "chr1",
        "targets": "chr1:10-20",
        "output": OUTPUT,
    }
    assert node_class.VALIDATE_INPUTS(inputs) is True
    command = node_class.render_command(inputs)
    assert "--" not in command
    assert command[-1] == "in.vcf.gz"
    assert command[2:6] == ["--regions", "chr1", "--targets", "chr1:10-20"]


@pytest.mark.parametrize(
    "extra",
    [
        {"mode": "S"},
        {"mode": "s"},
        {"num_x": "3X"},
        {"rules": "unknown"},
        {"ped": "one.ped", "trio_file": "two.ped"},
    ],
)
def test_bcftools_plugin_mendelian_rejects_broken_or_ignored_controls(
    registry: NodeRegistry,
    extra: dict[str, object],
) -> None:
    inputs: dict[str, object] = {
        "input_file": "in.vcf",
        "child": "C",
        "father": "F",
        "mother": "M",
        **extra,
    }
    if extra.get("ped"):
        inputs.pop("child")
        inputs.pop("father")
        inputs.pop("mother")
    assert registry.get("bcftools_plugin_mendelian").VALIDATE_INPUTS(inputs) is not True


def test_bcftools_plugin_color_chrs_rejects_removed_legacy_noop(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_plugin_color_chrs")
    assert (
        node_class.VALIDATE_INPUTS(
            {
                "input_file": "in.vcf",
                "sample_a": "A",
                "sample_b": "B",
                "sample_rel_sel": "legacy",
            }
        )
        is not True
    )


@pytest.mark.parametrize(
    "extra",
    [
        {"columns": "Consequence", "format": "%CHROM\\n"},
        {"columns": "Consequence", "allow_undef_tags": True},
        {"columns": "Consequence", "c": "IMPACT"},
        {"columns": "Consequence", "annotation": "CSQ", "a": "ANN"},
        {"select": "mane", "columns_types": "types.tsv"},
        {"select": "mane", "keep_sites": True},
        {"columns": "Consequence", "prioritize_genes": True},
        {"columns": "Consequence", "gene_list_fields": "SYMBOL"},
        {"columns": "Consequence", "columns_types": "-"},
        {"columns": "Consequence", "severity": "?"},
        {"select": "all"},
        {"select": "all:missense"},
    ],
)
def test_bcftools_plugin_split_vep_rejects_wrong_output_or_unbound_controls(
    registry: NodeRegistry,
    extra: dict[str, object],
) -> None:
    assert registry.get("bcftools_plugin_split_vep").VALIDATE_INPUTS({"input_file": "in.vcf", **extra}) is not True


def test_bcftools_plugin_split_vep_renders_staged_vcf_controls(registry: NodeRegistry) -> None:
    node_class = registry.get("bcftools_plugin_split_vep")
    select_only = {"input_file": "in.vcf", "select": "mane", "output": OUTPUT}
    assert node_class.VALIDATE_INPUTS(select_only) is True
    assert posix(node_class.render_command(select_only)) == [
        "bcftools",
        "+split-vep",
        "--select",
        "mane",
        "-Oz",
        "-o",
        f"{OUTPUT}/split_vep.vcf.gz",
        "in.vcf",
    ]

    consequence_filter = {
        "input_file": "in.vcf",
        "select": "all:missense",
        "drop_sites": True,
        "output": OUTPUT,
    }
    assert node_class.VALIDATE_INPUTS(consequence_filter) is True
    assert "--drop-sites" in node_class.render_command(consequence_filter)

    inputs = {
        "input_file": "in.vcf",
        "columns": "Consequence,IMPACT",
        "columns_types": "types.tsv",
        "consequence_field": "Annotation",
        "severity": "severity.tsv",
        "gene_list": "genes.txt",
        "prioritize_genes": True,
        "gene_list_fields": "SYMBOL,Gene",
        "output": OUTPUT,
    }
    assert node_class.VALIDATE_INPUTS(inputs) is True
    command = node_class.render_command(inputs)
    assert ["--gene-list", "+genes.txt"] == command[command.index("--gene-list") : command.index("--gene-list") + 2]
    assert ["--columns-types", "types.tsv"] == command[
        command.index("--columns-types") : command.index("--columns-types") + 2
    ]
    assert ["--severity", "severity.tsv"] == command[command.index("--severity") : command.index("--severity") + 2]


@pytest.mark.parametrize("haplotype", ["", "I", "1pIu", "2PIU"])
def test_bcftools_consensus_keeps_iupac_codes_with_haplotypes_that_write_them(
    registry: NodeRegistry,
    haplotype: str,
) -> None:
    node_class = registry.get("bcftools_consensus")
    inputs = {
        "input_file": "in.vcf.gz",
        "input_index": "in.vcf.gz.tbi",
        "reference": "ref.fa",
        "iupac_codes": True,
        "haplotype": haplotype,
        "output": OUTPUT,
    }
    assert node_class.VALIDATE_INPUTS(inputs) is True
    assert "-I" in node_class.render_command(inputs)


def test_bcftools_consensus_hands_its_chain_file_to_a_liftover_step(registry: NodeRegistry, tmp_path: Path) -> None:
    node_class = registry.get("bcftools_consensus")
    inputs = {"input_file": "in.vcf.gz", "input_index": "in.vcf.gz.tbi", "reference": "ref.fa", "output": OUTPUT}
    folder = tmp_path / "bcftools_consensus"

    assert outputs_by_name(node_class, node_class.PLAN_OUTPUTS(inputs, tmp_path)) == {
        "consensus_fasta": str(folder / "consensus.fa"),
    }
    with_chain = {**inputs, "chain": True}
    assert outputs_by_name(node_class, node_class.PLAN_OUTPUTS(with_chain, tmp_path)) == {
        "consensus_fasta": str(folder / "consensus.fa"), "chain": str(folder / "consensus.chain"),
    }
    command = node_class.render_command(with_chain)
    assert Path(command[command.index("--chain") + 1]).name == "consensus.chain"
    # What CrossMap takes for its chain file.
    offered = dict(zip(node_class.RETURN_NAMES, node_class.RETURN_TYPES, strict=True))
    assert offered["chain"] == registry.get("crossmap_bed").INPUT_TYPES()["required"]["input_chain"][0]


def test_bcftools_older_input_names_do_not_replace_a_chosen_value(registry: NodeRegistry) -> None:
    call = registry.get("bcftools_call")
    command = call.render_command(
        {"input_file": "in.vcf", "caller": "consensus", "method": "multiallelic", "output": OUTPUT}
    )
    assert command[:3] == ["bcftools", "call", "-c"]
    refusal = call.VALIDATE_INPUTS({"input_file": "in.vcf", "caller": "multiallelic", "method": "both"})
    assert "method 'both'" in str(refusal)
    convert = registry.get("bcftools_convert_to_vcf")
    command = convert.render_command(
        {
            "input_file": "in.gen",
            "sample_file": "in.samples",
            "mode": "gen_sample",
            "convert_from": "hap_sample",
            "output": OUTPUT,
        }
    )
    assert command[2] == "--gensample2vcf"


@pytest.mark.parametrize(
    "node_id,name,words",
    [
        ("bcftools_gtcheck", "use", "for the query file, then for the genotype file"),
        ("bcftools_isec", "write", "records it does not have are not in the output"),
        ("bcftools_norm", "include", "stay in the output unchanged"),
        ("bcftools_norm", "exclude", "stay in the output unchanged"),
        ("bcftools_call", "targets", "No effect"),
        ("bcftools_call", "targets_overlap", "No effect"),
        ("bcftools_mpileup", "regions_overlap", "No effect"),
        ("bcftools_mpileup", "targets_overlap", "No effect"),
    ],
)
def test_bcftools_input_descriptions_say_what_the_tool_does(
    registry: NodeRegistry,
    node_id: str,
    name: str,
    words: str,
) -> None:
    assert words in registry.get(node_id).INPUT_TYPES()["optional"][name][1]["description"]


def test_bcftools_isec_does_not_promise_a_union(registry: NodeRegistry) -> None:
    assert "union" not in registry.get("bcftools_isec").DESCRIPTION
