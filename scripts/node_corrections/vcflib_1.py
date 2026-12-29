"""Corrections for the vcflib nodes abba_baba to vcfgeno2haplo. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

_PHASED_VCF = "Input VCF file, phased and bgzipped, with its .tbi index beside it"
# src/phase.cpp appends both alleles of a genotype to the first haplotype. The packages of 1.0.9 and 1.0.10, which fill
# both, start only on a processor with AVX-512.
LOST_HAPLOTYPE = "cannot give a right result: vcflib 1.0.13 to 1.0.15 lose the second haplotype of every sample, so it"


def samples(which: str) -> dict[str, Any]:
    """An input that lists samples by number. VcflibBase.CHECK_FILES compares the numbers with the VCF."""
    return {
        "description": f"numbers of the {which} samples, separated by commas. They count the samples of the VCF from 0, so the "
                       "first one is 0",
    }


def _table_by_f(description: str) -> dict[str, Any]:
    """A command that reads its table only through -f. A path typed into the older input ``f`` still comes first."""
    return {
        "inputs": {
            "input": {"flag": "-f", "description": description},
            "f": {
                "required": False,
                "passed": False,
                "description": "Not needed: the connected input is used. A path written here is read instead of it",
            },
        },
        "prepare": """
            if str(inputs.get("f") or "").strip():
                inputs["input"] = inputs["f"]
        """,
    }


def _second_file(first: str, second: str, name: str = "input2") -> dict[str, Any]:
    """A command with two files as its arguments."""
    return {
        "arguments": ("input", name),
        "inputs": {"input": {"description": first}, name: {"type": "FILE", "description": second}},
    }


CORRECTIONS: dict[str, dict[str, Any]] = {
    "vcflib_abba_baba": {
        "inputs": {
            "tree": {
                "description": "numbers of four samples, separated by commas, from the most basal to the most derived. They "
                               "count the samples of the VCF from 0, so the first one is 0",
            },
        },
        "cache": "1.0.15-samples",
        "members": 'SAMPLE_LISTS = ("tree",)',
    },
    "vcflib_bfst": {
        "description": "bFst is a Bayesian approach to Fst that accounts for genotype uncertainty by using genotype "
                       "likelihoods. In 1.0.15 columns 3 and 4 of its table hold the background group and columns 5 and 6 "
                       "the target group.",
        "inputs": {"target": samples("target"), "background": samples("background")},
        "cache": "1.0.15-samples",
        "members": 'SAMPLE_LISTS = ("target", "background")',
    },
    "vcflib_genotypesummary": {
        "description": "Counts the genotypes of each target individual over the bi-allelic SNVs and indels: not called, "
                       "homozygous reference, heterozygous and homozygous alternate.",
        "inputs": {"target": samples("target"), "ancestral": {"switch": True}},
        "cache": "1.0.15-samples",
        "members": 'SAMPLE_LISTS = ("target",)',
    },
    "vcflib_haplrt": {
        "description": "HapLRT is a likelihood ratio test for haplotype lengths. The lengths are modeled with an exponential "
                       "distribution. Does not work in vcflib 1.0.15.",
        "refused": f"hapLrt {LOST_HAPLOTYPE} never ends or writes a table without p-values.",
        "cache": "1.0.15-refused",
    },
    "vcflib_ihs": {
        "description": "iHS calculates the integrated ratio of haplotype decay between the reference and non-reference "
                       "allele. Does not work in vcflib 1.0.15.",
        "inputs": {"input": {"description": _PHASED_VCF}},
        "refused": f"iHS {LOST_HAPLOTYPE} crashes.",
        "cache": "1.0.15-refused",
    },
    "vcflib_meltehh": {
        "description": "meltEHH provides the data to plot extended haplotype homozygosity (EHH) curves around one variant. "
                       "The columns of its table are position, EHH, allele (0 is the reference) and direction. Does not work "
                       "in vcflib 1.0.15.",
        "inputs": {"input": {"description": _PHASED_VCF}, "position": {"flag": "--pos"}},
        "refused": f"meltEHH {LOST_HAPLOTYPE} crashes or writes a wrong table.",
        "cache": "1.0.15-refused",
    },
    "vcflib_normalize_ihs": {
        **_table_by_f("Output of iHS or XP-EHH"),
        "description": "normalizes iHS or XP-EHH scores. BioNodulo has no step that makes them: iHS of vcflib 1.0.15 does not "
                       "work, so the table has to come from elsewhere.",
    },
    "vcflib_permutegpat": {
        "inputs": {
            "input": {"flag": "-f", "description": "Output of wcFst"},
            "number": {"type": "INT", "flag": "-n", "default": 1000, "min": 1,
                       "description": "number of permutations to run for each value"},
            "success": {"type": "INT", "flag": "-s", "default": 1, "min": 1,
                        "description": "stop permutations after this many successes"},
        },
    },
    "vcflib_permutesmooth": {
        "arguments": ("input", "smoothed", "format"),
        "inputs": {
            "input": {"flag": "-f", "description": "Output of wcFst"},
            "smoothed": {"type": "FILE", "flag": "-s", "description": "Output of smoother or segmentFst for the same data"},
            "format": {"type": "STRING", "flag": "-y", "default": "swcFst", "options": ["swcFst", "segwcFst"],
                       "description": "swcFst for output of smoother, segwcFst for output of segmentFst"},
            "number": {"type": "INT", "flag": "-n", "default": 1000, "min": 1,
                       "description": "number of permutations to run for each value"},
            "success": {"type": "INT", "flag": "-u", "default": 1, "min": 1,
                        "description": "stop permutations after this many successes"},
        },
    },
    "vcflib_pfst": {
        "inputs": {"target": samples("target"), "background": samples("background")},
        "cache": "1.0.15-samples",
        "members": 'SAMPLE_LISTS = ("target", "background")',
    },
    "vcflib_popstats": {
        "inputs": {"target": samples("target")},
        "cache": "1.0.15-samples",
        "members": 'SAMPLE_LISTS = ("target",)',
    },
    "vcflib_pvst": {
        "description": "pVst calculates vst, a measure of CNV stratification. In 1.0.15 the table lists the copy numbers of "
                       "the background group before those of the target group.",
        "inputs": {
            "target": samples("target"),
            "background": samples("background"),
            "cpu": {"no_effect": "with more than one CPU the tool leaves out the last records, so it always runs with one"},
        },
        "cache": "1.0.15-samples",
        "members": 'SAMPLE_LISTS = ("target", "background")',
    },
    "vcflib_segmentfst": _table_by_f("Output of wcFst"),
    "vcflib_segmentihs": {
        **_table_by_f("Output of normalize-iHS"),
        "description": "Creates genomic segments (bed file) for regions with high normalized iHS scores. BioNodulo has no "
                       "step that makes the scores: iHS of vcflib 1.0.15 does not work, so they have to come from elsewhere.",
    },
    "vcflib_sequencediversity": {
        "description": "The sequenceDiversity program calculates two popular metrics of haplotype diversity: pi and extended "
                       "haplotype homozygosity (eHH). Pi is calculated using the Nei and Li 1979 formulation. Does not work "
                       "in vcflib 1.0.15.",
        "refused": f"sequenceDiversity {LOST_HAPLOTYPE} crashes.",
        "cache": "1.0.15-refused",
    },
    "vcflib_smoother": {
        "inputs": {
            "input": {"description": "Table written by a GPAT++ tool such as pFst, wcFst or xpEHH; for iHS the output of "
                                     "normalize-iHS"},
            "format": {
                "description": "format of the input",
                "options": ["pFst", "col3", "bFst", "wcFst", "xpEHH", "iHS", "cqf", "deltaAf", "abba-baba"],
            },
            # The input once offered this scrap of its help line as the default.
            "truncate": {"off": ("zero based",)},
        },
        "cache": "1.0.15-switch",
    },
    "vcflib_vcf2dag": {
        "inputs": {"reference": {"required": True, "path": "file"}},
    },
    "vcflib_vcf2tsv": {
        "description": "Converts VCF to a tab-delimited table with one row per alternate allele, or with genotypes one row "
                       "per allele and sample. Empty values are written as a dot.",
        "inputs": {
            "genotypes": {"type": "BOOLEAN", "default": False,
                          "description": "write one row per sample, with its genotype fields"},
        },
    },
    "vcflib_vcfaddinfo": _second_file("VCF file that gets the INFO fields", "VCF file the INFO fields are taken from"),
    "vcflib_vcfallelicprimitives": {
        "description": "Realign reference and alternate alleles with SW or WF, parsing out the primitive alleles into "
                       "multiple VCF records. New records have IDs that reference the source record ID.  Genotypes are "
                       "handled. Deletion alleles will result in haploid (missing allele) genotypes. All "
                       "substitutions up to the next insertion or deletion stay together in one record. The authors keep this "
                       "tool for older workflows only: use vcfwave, which writes every substitution as a record of its own.",
        "inputs": {
            "use_mnps": {"no_effect": "it is always on, because without it vcfallelicprimitives 1.0.15 leaves out every "
                                      "substitution of the records it splits"},
        },
        "fixed": ("--use-mnps",),
        "cache": "1.0.15-substitutions",
    },
    "vcflib_vcfannotate": {
        "inputs": {
            "bed": {"required": True, "path": "file"},
            "key": {"required": True},
            "default": {"description": "write this value under key for records that overlap nothing"},
        },
        "cache": "1.0.15-key",
    },
    "vcflib_vcfannotategenotypes": {
        "arguments": ("tag", "input", "input2"),
        "inputs": {
            "tag": {"type": "STRING", "description": "name of the sample field that gets the genotypes of the second file"},
            "input": {"description": "VCF file to annotate"},
            "input2": {"type": "FILE", "description": "VCF file the genotypes are taken from"},
        },
    },
    "vcflib_vcfcat": {
        "inputs": {"input": {"several": 2, "description": "Input VCF files, two or more, written in this order"}},
    },
    "vcflib_vcfcheck": {
        "inputs": {
            "fasta_reference": {"required": True, "path": "file",
                                "description": "FASTA reference file the REF alleles are compared with"},
        },
    },
    "vcflib_vcfcombine": {
        "inputs": {"input": {"several": 1, "description": "Input VCF files whose samples are combined"}},
    },
    "vcflib_vcfcommonsamples": _second_file("VCF file to take samples out of", "VCF file that names the samples to keep"),
    "vcflib_vcfentropy": {
        "inputs": {"fasta_reference": {"required": True, "path": "file"}, "window_size": {"required": True}},
        "check": """
            size = str(inputs.get("window_size") or "0").strip()
            if not size.isdecimal() or int(size) < 1:
                return f"Input 'window_size' is {size!r}; use a whole number of 1 or more"
        """,
    },
    "vcflib_vcfevenregions": {
        "inputs": {
            "fasta_reference": {"required": True, "path": "file",
                                "description": "FASTA reference file; its sequence lengths end the last regions"},
            "number_of_regions": {"note": "Leave it empty when number_of_positions is set"},
            "number_of_positions": {"note": "Leave it empty when number_of_regions is set"},
        },
        # 0 positions is the value of the tool for "not set".
        "check": """
            positions = str(inputs.get("number_of_positions") or "").strip()
            if positions not in ("", "0") and str(inputs.get("number_of_regions") or "").strip():
                return "Inputs number_of_regions and number_of_positions cannot be used together; set only one of them"
        """,
    },
    "vcflib_vcffixup": {
        "description": "Counts the genotypes of the samples and writes AC, AF, AN and NS into each record. Values that are "
                       "already there are replaced.",
    },
    "vcflib_vcffilter": {
        # With a region the file is read through its tabix index.
        "members": 'FILES_BESIDE = {"input": (".tbi",)}',
        "inputs": {
            "info_filter": {"description": "a filter on the INFO fields of records, such as DP > 10; removes alleles that do "
                                           "not pass. This or genotype_filter is needed"},
            "genotype_filter": {"description": "a filter on the genotype fields of records, such as GT = 1|1"},
            "keep_info": {"description": "with genotype_filter: keeps variant info, but removes the genotype"},
            "info_filter_2": {"type": "STRING", "flag": "--info-filter",
                              "description": "a second filter on the INFO fields; both must pass, or one of them with or"},
            "filter_sites": {"note": "Not with a tag or genotype_filter: the tool then writes the records without their "
                                     "samples"},
            "tag_pass": {"note": "Works with info_filter"},
            "tag_fail": {"note": "Works with info_filter and needs tag_pass or allele_tag"},
            "allele_tag": {"description": "write the result of each allele into this INFO field instead of the FILTER column: "
                                          "the text of tag_pass (PASS when that is empty) or of tag_fail. Works with "
                                          "info_filter"},
            "invert": {"note": "Applies to the INFO filters only"},
            "or": {"description": "a record needs to pass only one of info_filter and info_filter_2, not both. Does not "
                                  "apply to genotype_filter"},
        },
        "rules": (
            ("any_of", "info_filter", "genotype_filter"),
            ("needs", "keep_info", "genotype_filter"),
            ("only_one", "filter_sites", "genotype_filter"),
            ("only_one", "filter_sites", "tag_pass"),
            ("only_one", "filter_sites", "tag_fail"),
            ("only_one", "filter_sites", "allele_tag"),
            ("needs", "info_filter_2", "info_filter"),
            ("needs", "invert", "info_filter"),
            ("needs", "tag_pass", "info_filter"),
            ("needs", "tag_fail", "info_filter"),
            ("needs", "allele_tag", "info_filter"),
        ),
        "check": """
            if inputs.get("tag_fail") and not (inputs.get("tag_pass") or inputs.get("allele_tag")):
                return "Input 'tag_fail' works only together with 'tag_pass' or 'allele_tag'; set one of them too or leave 'tag_fail' out"
        """,
        "cache": "1.0.15-samples",
    },
    "vcflib_vcfgeno2haplo": {
        "inputs": {"reference": {"required": True, "path": "file"}},
    },
}
