"""Corrections for the vcflib nodes vcfgenosamplenames to wcfst. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

_ONE_STATISTIC = ("only_one", "average", "median", "min", "max")


def _listed_names(first: str, name: str, names: str, **more: Any) -> dict[str, Any]:
    """A command that takes a VCF file and then names, each an argument of its own."""
    return {
        "arguments": ("input", name),
        "inputs": {
            "input": {"description": first},
            name: {"type": "STRING", "separate": True, "description": f"{names}, separated by commas"},
        },
        **more,
    }


CORRECTIONS: dict[str, dict[str, Any]] = {
    "vcflib_vcfgenotypecompare": {
        "arguments": ("tag", "input"),
        "inputs": {
            "tag": {"type": "STRING", "description": "sample field with the other genotypes, as vcfannotategenotypes wrote it"},
        },
    },
    "vcflib_vcfgtcompare_sh": {
        "arguments": ("tag", "input", "input2"),
        "inputs": {
            "tag": {"type": "STRING", "description": "name of the sample field that gets the genotypes of the second file"},
            "input": {"description": "VCF file to annotate"},
            "input2": {"type": "FILE", "description": "VCF file the genotypes and sites are taken from"},
        },
        "cache": "1.0.15-files",
    },
    "vcflib_vcfinfosummarize": {
        "inputs": {"field": {"required": True}, "info": {"required": True}},
        "rules": (_ONE_STATISTIC,),
        "cache": "1.0.15-statistic",
    },
    "vcflib_vcfintersect": {
        "inputs": {
            "bed": {"path": "file"}, "intersect_vcf": {"path": "file"}, "union_vcf": {"path": "file"},
            "reference": {"path": "file"},
        },
    },
    "vcflib_vcfkeepgeno": _listed_names(
        "Input VCF file", "fields", "FORMAT fields to keep, such as GT,DP", cache="1.0.15-fields",
    ),
    "vcflib_vcfkeepinfo": _listed_names("Input VCF file", "fields", "INFO fields to keep, such as DP,AF"),
    "vcflib_vcfkeepsamples": _listed_names("Input VCF file", "samples", "names of the samples to keep"),
    "vcflib_vcfld": {
        "inputs": {
            "external": {
                "description": "expect the LD from the allele frequencies of the background group instead of the target group",
                "off": ("target",),
            },
        },
        "cache": "1.0.15-switch",
    },
    "vcflib_vcfleftalign": {
        "inputs": {"reference": {"required": True, "path": "file"}},
    },
    "vcflib_vcfoverlay": {
        "inputs": {
            "input": {"several": 2, "description": "Input VCF files, two or more; where they overlap the earlier one counts"},
        },
    },
    "vcflib_vcfprimers": {
        "inputs": {"fasta_reference": {"required": True, "path": "file"}, "primer_length": {"required": True}},
    },
    "vcflib_vcfrandomsample": {
        "inputs": {
            "pseudorandom_seed": {
                "switch": True,
                "description": "read the seed from /dev/urandom, so that every run differs; for a seed of your own use "
                               "random_seed",
            },
        },
        "cache": "1.0.15-switch",
    },
    "vcflib_vcfregionreduce_pipe": {
        "description": "Writes one VCF from the files [directory]/[region1].vcf.gz, [directory]/[region2].vcf.gz, etc. in the "
                       "order in which the regions occur in the region file.",
        "arguments": ("input", "directory"),
        "inputs": {
            "input": {"description": "Region file: one region name per line"},
            "directory": {"type": "DIRECTORY", "description": "Folder with one bgzipped VCF file per region"},
        },
    },
    "vcflib_vcfremap": {
        "inputs": {
            "reference": {"required": True, "path": "file", "description": "FASTA reference file"},
            # src/vcfremap.cpp declares the long option without a value and then reads one.
            "repeat_gap_extend": {"flag": "-R"},
        },
    },
    "vcflib_vcfremovesamples": _listed_names(
        "Input VCF file", "samples", "names of the samples to remove", cache="1.0.15-samples",
    ),
    "vcflib_vcfroc": {
        "inputs": {
            "truth_vcf": {"required": True, "path": "file"},
            "reference": {"required": True, "path": "file"},
            "complex": {"switch": True},
        },
        "cache": "1.0.15-switch",
    },
    "vcflib_vcfsample2info": {
        "inputs": {"field": {"required": True}, "info": {"required": True}},
        "rules": (_ONE_STATISTIC,),
        "cache": "1.0.15-statistic",
    },
    "vcflib_vcfsamplediff": {
        "arguments": ("tag", "germline", "somatic", "input"),
        "inputs": {
            "tag": {"type": "STRING", "description": "INFO field that gets germline, somatic or loh"},
            "germline": {"type": "STRING", "description": "name of the germline sample"},
            "somatic": {"type": "STRING", "description": "name of the somatic sample"},
        },
        "cache": "1.0.15-samples",
    },
    "vcflib_vcfstreamsort": {
        "inputs": {"all": {"switch": True}},
        "cache": "1.0.15-switch",
    },
}
