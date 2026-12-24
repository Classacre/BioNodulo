"""Corrections for the vcflib nodes abba_baba to vcfgeno2haplo. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

_VCF = "Input VCF file"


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
    "vcflib_bfst": {
        "description": "bFst is a Bayesian approach to Fst that accounts for genotype uncertainty by using genotype "
                       "likelihoods. In 1.0.15 columns 3 and 4 of its table hold the background group and columns 5 and 6 "
                       "the target group.",
    },
    "vcflib_genotypesummary": {
        "inputs": {"ancestral": {"switch": True}},
        "cache": "1.0.15-switch",
    },
    "vcflib_ihs": {
        "inputs": {"input": {"description": "Input VCF file, phased and bgzipped, with its .tbi index beside it"}},
    },
    "vcflib_normalize_ihs": _table_by_f("Output of iHS or XP-EHH"),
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
        "cache": "1.0.15-switch",
    },
    "vcflib_segmentfst": _table_by_f("Output of wcFst"),
    "vcflib_segmentihs": {
        **_table_by_f("Output of normalize-iHS"),
        "description": "Creates genomic segments (bed file) for regions with high normalized iHS scores",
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
    "vcflib_vcfaddinfo": _second_file("VCF file that gets the INFO fields", "VCF file the INFO fields are taken from"),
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
    },
    "vcflib_vcfevenregions": {
        "inputs": {
            "fasta_reference": {"required": True, "path": "file",
                                "description": "FASTA reference file; its sequence lengths end the last regions"},
        },
    },
    "vcflib_vcffilter": {
        "inputs": {
            "info_filter": {"description": "a filter on the INFO fields of records, such as DP > 10; removes alleles that do "
                                           "not pass. This or genotype_filter is needed"},
            "genotype_filter": {"description": "a filter on the genotype fields of records, such as GT = 1|1"},
            "keep_info": {"description": "with genotype_filter: keeps variant info, but removes the genotype"},
        },
        "rules": (("any_of", "info_filter", "genotype_filter"), ("needs", "keep_info", "genotype_filter")),
    },
    "vcflib_vcfgeno2haplo": {
        "inputs": {"reference": {"required": True, "path": "file"}},
    },
}
