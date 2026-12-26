"""A choice that decides the result says what it means.

Many tools take a number or a letter where the choice decides what comes out:
the strand of an RNA library is 0, 1 or 2 for featureCounts. A person who picks
the wrong one gets a wrong result and a green step. Such an input names its
choices in ``option_labels`` and says in its description how to find out which
one is right. ``DECIDING`` lists them by input; a new step with a code for a
strand, a library type, a genetic code, a frame or a quality encoding is found
without being listed.
"""

from __future__ import annotations

import re
from typing import Any

import pytest

DECIDING = {
    "PositionLevel": "CoverageReport2",
    "add_column_mode": "Add_a_column1",
    "addition_mode": "bedtools_flankbed bedtools_slopbed",
    "aldex_test": "aldex2",
    "algo": "bg_diamond",
    "alignment_mode": (
        "mmseqs2_easy_cluster mmseqs2_easy_linclust_clustering mmseqs2_easy_linsearch mmseqs2_easy_rbh "
        "mmseqs2_easy_taxonomy mmseqs2_taxonomy_assignment"
    ),
    "alignment_output_mode": (
        "mmseqs2_easy_cluster mmseqs2_easy_linclust_clustering mmseqs2_easy_linsearch mmseqs2_easy_rbh "
        "mmseqs2_easy_taxonomy mmseqs2_taxonomy_assignment"
    ),
    "alignment_type": "rapidnj",
    "all": "samtools_depth",
    "all_positions": "samtools_mpileup",
    "alnquals_to_use": "lofreq_alnqual lofreq_call",
    "branchSupport": "phyml",
    "branch_annotate": "astral",
    "calibrate_mass": "msfragger",
    "check_ref": "bcftools_norm",
    "chromid": "crossmap_bed crossmap_region",
    "cluster_mode": "mmseqs2_easy_cluster mmseqs2_easy_linclust_clustering",
    "comp_based_stats": "bg_diamond",
    "conflict_mode": "kaiju_merge_outputs",
    "contig_end_mode": "mmseqs2_taxonomy_assignment",
    "contig_start_mode": "mmseqs2_taxonomy_assignment",
    "cov_mode": (
        "mmseqs2_easy_cluster mmseqs2_easy_linclust_clustering mmseqs2_easy_linsearch mmseqs2_easy_rbh "
        "mmseqs2_easy_taxonomy mmseqs2_taxonomy_assignment"
    ),
    "dbtype": (
        "mmseqs2_easy_cluster mmseqs2_easy_linclust_clustering mmseqs2_easy_linsearch mmseqs2_easy_rbh "
        "mmseqs2_easy_taxonomy mmseqs2_taxonomy_assignment"
    ),
    "decoy_search": "comet",
    "discard_single_exon": "gffcompare",
    "distance_mode": "bedtools_closestbed",
    "dnamatrix": "emboss_emma",
    "duplication_selector": "gffcompare",
    "entropymask": "bbtools_bbduk",
    "enzyme": "emboss_emowse",
    "equi_freq": "phyml",
    "ethresh": "bp_genbank2gff3",
    "extended_baq": "lofreq_call",
    "fastq_use": "amplican",
    "filtering": "gffread",
    "find": "emboss_getorf",
    "frame": "emboss_fuzztran emboss_transeq seqkit_translate",
    "genome_size_unit": "rasusa",
    "header": "bam_to_sam samtools_bam_to_sam",
    "iddef": "vsearch_alignment vsearch_cluster vsearch_search",
    "intarna_mode": "chira_extract",
    "ktrim": "bbtools_bbduk",
    "layout": "rseqc_clipping_profile rseqc_insertion_profile",
    "lca_mode": "mmseqs2_easy_taxonomy mmseqs2_taxonomy_assignment",
    "level": "est_abundance krakentools_beta_diversity",
    "lib_type": "salmon_quant",
    "link_end": "circos_binlinks",
    "make_simmatrix_keepgaps": "cialign",
    "markerset": "maxbin",
    "mask": (
        "mmseqs2_easy_cluster mmseqs2_easy_linclust_clustering mmseqs2_easy_linsearch mmseqs2_easy_rbh "
        "mmseqs2_easy_taxonomy mmseqs2_taxonomy_assignment"
    ),
    "mask_lower_case": (
        "mmseqs2_easy_cluster mmseqs2_easy_linclust_clustering mmseqs2_easy_linsearch mmseqs2_easy_rbh "
        "mmseqs2_easy_taxonomy mmseqs2_taxonomy_assignment"
    ),
    "mask_overlap": "bcftools_filter",
    "matrix": "emboss_emma",
    "max_rank": "taxonomy_krona_chart",
    "menu": "emboss_digest emboss_jaspscan emboss_pepdigest emboss_tfscan",
    "mode": "chewbbaca_allelecall",
    "motif_masking": "bg_diamond",
    "multi_overlaps": "bcftools_norm",
    "multifeat": "feature_counts featurecounts",
    "nucmethod": "emboss_distmat",
    "num_bases_unit": "rasusa",
    "optimisationTopology": "phyml",
    "order": "emboss_twofeat",
    "orf_start_mode": "mmseqs2_taxonomy_assignment",
    "output_style": "circos_binlinks",
    "overlap": "emboss_twofeat",
    "percent_scale": "m6a_validation_metrics",
    "phase": "bcftools_csq",
    "phred_base": "iuc_pear",
    "phred_offset": "flash",
    "prefilter_mode": "mmseqs2_taxonomy_assignment",
    "protmethod": "emboss_distmat",
    "pseudo_cnt_mode": "mmseqs2_easy_taxonomy mmseqs2_taxonomy_assignment",
    "pwdnamatrix": "emboss_emma",
    "pwmatrix": "emboss_emma",
    "qtrim": "bbtools_bbmap bbtools_bbmerge",
    "rangetype": "emboss_twofeat",
    "read": "bam_to_scidx",
    "read_numbering": "samtools_fastx",
    "ref_filtering": "gffread",
    "regions_overlap": (
        "bcftools_annotate bcftools_call bcftools_cnv bcftools_concat bcftools_convert_from_vcf bcftools_csq "
        "bcftools_filter bcftools_gtcheck bcftools_isec bcftools_merge bcftools_norm bcftools_plugin_color_chrs "
        "bcftools_plugin_counts bcftools_plugin_dosage bcftools_plugin_fill_an_ac bcftools_plugin_fill_tags "
        "bcftools_plugin_fixploidy bcftools_plugin_frameshifts bcftools_plugin_impute_info "
        "bcftools_plugin_missing2ref bcftools_plugin_setgt bcftools_plugin_split_vep bcftools_plugin_tag2tag "
        "bcftools_query bcftools_roh bcftools_stats bcftools_view"
    ),
    "report": "bedtools_windowbed",
    "require_proper_mate_pairing": "bam_to_scidx",
    "score_method": "iuc_pear",
    "search_type": "mmseqs2_easy_linsearch mmseqs2_easy_rbh mmseqs2_easy_taxonomy mmseqs2_taxonomy_assignment",
    "sense": "emboss_twofeat",
    "seq_id_mode": (
        "mmseqs2_easy_cluster mmseqs2_easy_linclust_clustering mmseqs2_easy_linsearch mmseqs2_easy_rbh "
        "mmseqs2_easy_taxonomy mmseqs2_taxonomy_assignment"
    ),
    "set_gts": "bcftools_filter",
    "show": "emboss_showalign",
    "similarity_type": "mmseqs2_easy_cluster mmseqs2_easy_linclust_clustering",
    "spaced_kmer_mode": (
        "mmseqs2_easy_cluster mmseqs2_easy_linclust_clustering mmseqs2_easy_rbh mmseqs2_easy_taxonomy "
        "mmseqs2_taxonomy_assignment"
    ),
    "strand": "mmseqs2_easy_rbh",
    "strand_specificity": "feature_counts featurecounts",
    "stranded": "chira_map htseq_count",
    "strandedness": "arriba",
    "strandness": "feature_counts featurecounts",
    "table": (
        "emboss_backtranambig emboss_fuzztran emboss_getorf emboss_prettyseq emboss_remap emboss_showorf "
        "emboss_showseq emboss_sixpack emboss_tranalign"
    ),
    "target_search_mode": "mmseqs2_taxonomy_assignment",
    "targets_overlap": (
        "bcftools_cnv bcftools_convert_from_vcf bcftools_csq bcftools_filter bcftools_gtcheck bcftools_isec "
        "bcftools_norm bcftools_plugin_color_chrs bcftools_plugin_counts bcftools_plugin_dosage "
        "bcftools_plugin_fill_an_ac bcftools_plugin_fill_tags bcftools_plugin_fixploidy "
        "bcftools_plugin_frameshifts bcftools_plugin_impute_info bcftools_plugin_missing2ref bcftools_plugin_setgt "
        "bcftools_plugin_split_vep bcftools_plugin_tag2tag bcftools_query bcftools_roh bcftools_stats "
        "bcftools_view"
    ),
    "task": "emboss_eprimer3",
    "taxonomic_level": "metaphlan",
    "termini": "emboss_digest emboss_pepdigest",
    "test_method": "iuc_pear",
    "trans_tab": "roary",
    "trans_table": "prodigal",
    "transl_table": "seqkit_translate",
    "translation_table": "amrfinderplus bakta mmseqs2_taxonomy_assignment",
    "ttable": "checkm2",
    "type": "emboss_prophecy",
    "vote_mode": "mmseqs2_easy_taxonomy mmseqs2_taxonomy_assignment",
    "workflow": "seqsero2",
    "xlinked": "allegro",
}

# What an input is about, by its name. The strand bias of a variant filter is no strand to choose.
KNOWN_BY_NAME = re.compile(
    r"strand(?!_bias)|lib(rary)?_?type|g(en(etic)?_?)?code|trans(l|lation)?_?tab|^t?table$|(^|_)frames?$|phred_(base|offset)|qual_ascii_base"
)
# A number or up to three letters: "2", "-1", "ISR", "yes".
CODE = re.compile(r"[-+]?\d+|[A-Za-z]{1,3}")


def _inputs(node: Any) -> dict[str, tuple[Any, dict[str, Any]]]:
    declared = node.INPUT_TYPES()
    return {
        name: (spec[0], spec[1] if len(spec) > 1 else {})
        for section in ("required", "optional")
        for name, spec in (declared.get(section) or {}).items()
    }


def _faults(options: list[Any], config: dict[str, Any]) -> list[str]:
    """What keeps a person from knowing what the choices mean."""
    values = [str(option) for option in options]
    names = config.get("option_labels") or {}
    faults = []
    if set(names) != set(values) or not all(str(name).strip() for name in names.values()):
        faults.append(f"names {sorted(names)} for the choices {sorted(values)}")
    # The editor finds a choice by its name too, in any case, so a name stands for one choice only.
    small = [name.lower() for name in names.values()]
    if len(set(small)) != len(small) or set(small) & {value.lower() for value in values}:
        faults.append(f"a name that stands for two choices: {sorted(small)}")
    if len(str(config.get("description") or "").split()) < 8:
        faults.append(f"no help to choose by: {config.get('description')!r}")
    return faults


@pytest.mark.parametrize("name", sorted(DECIDING))
def test_a_choice_that_decides_the_result_is_named_and_explained(name: str, builtin_registry: Any) -> None:
    for node_id in DECIDING[name].split():
        _type, config = _inputs(builtin_registry.get(node_id))[name]
        assert _faults(config.get("options") or [], config) == [], f"{node_id}.{name}"


def test_no_step_offers_a_bare_code_for_a_strand_a_library_or_a_genetic_code(builtin_registry: Any) -> None:
    found = {}
    for node_id, node in builtin_registry.all().items():
        for name, (_type, config) in _inputs(node).items():
            options = config.get("options") or []
            if KNOWN_BY_NAME.search(name) and any(CODE.fullmatch(str(option)) for option in options):
                if faults := _faults(options, config):
                    found[f"{node_id}.{name}"] = faults
    assert found == {}


def test_a_code_that_is_typed_is_explained_beside_the_field(builtin_registry: Any) -> None:
    found = [
        f"{node_id}.{name}"
        for node_id, node in builtin_registry.all().items()
        for name, (declared, config) in _inputs(node).items()
        if KNOWN_BY_NAME.search(name)
        and declared in ("INT", "STRING")
        and not config.get("options")
        and len(str(config.get("description") or "").split()) < 8
    ]
    assert found == []


@pytest.mark.parametrize("node_id", ["featurecounts", "feature_counts"])
def test_featurecounts_names_the_strands_also_when_it_refuses_one(node_id: str, builtin_registry: Any) -> None:
    node = builtin_registry.get(node_id)
    inputs = _inputs(node)
    for name in ("strand_specificity", "strandness"):
        assert inputs[name][1]["option_labels"] == {
            "0": "Unstranded", "1": "Forward stranded", "2": "Reversely stranded",
        }
        assert "RSeQC Infer Experiment" in inputs[name][1]["description"]

    answer = node.VALIDATE_INPUTS({"alignment": "a.bam", "reference_gene_sets": "g.gtf", "strand_specificity": "yes"})

    assert "0 = Unstranded, 1 = Forward stranded, 2 = Reversely stranded" in str(answer)
