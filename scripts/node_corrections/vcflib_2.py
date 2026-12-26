"""Corrections for the vcflib nodes vcfgenosamplenames to wcfst. What an entry may hold: scripts/node_corrections/__init__.py."""

from typing import Any

from scripts.node_corrections.vcflib_1 import LOST_HAPLOTYPE, samples

_ONE_STATISTIC = ("only_one", "average", "median", "min", "max")


def _listed_names(first: str, name: str, names: str, **more: Any) -> dict[str, Any]:
    """A command that takes a VCF file and then names, each an argument of its own."""
    return {
        "arguments": ("input", name),
        "inputs": {
            "input": {"description": first},
            name: {"type": "STRING", "separate": True, "description": f"{names}, separated by commas"},
        },
        "check": f"""
            if not parts(inputs[{name!r}]):
                return f"Input '{name}' is {{inputs[{name!r}]!r}}, which holds no name; give one or more, separated by commas"
        """,
        **more,
    }


# These scripts do not quote their paths, so a space would split one into two.
_NO_SPACES = """
    for name in ("input", "directory"):
        value = str(inputs.get(name) or "")
        if any(character.isspace() for character in value):
            return f"Input '{name}' is {value!r}, which holds a space, and the script cannot read such a path; use one without"
"""


def _joined_regions(description: str, extension: str, *more: tuple[str, str],
                    conda: tuple[str, ...] = ()) -> dict[str, Any]:
    """A script that joins the files of a folder and names its results after the folder, where it is started."""
    return {
        **({"conda": conda} if conda else {}),
        "description": description,
        "arguments": ("input", "directory"),
        "inputs": {
            "input": {"description": "Region file: one region name per line"},
            "directory": {"type": "DIRECTORY",
                          "description": f"Folder with one file [region]{extension} per region; the results get its name"},
        },
        "output": {"file": "regions.vcf.gz"},
        "more_outputs": [{"name": name, "file": file} for name, file in (("index", "regions.vcf.gz.tbi"), *more)],
        "check": _NO_SPACES,
        "in_output_dir": True,
        "members": f"""
            REGION_FILE_ENDING = {extension!r}

            @classmethod
            def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
                name = Path(str(inputs.get("directory") or "regions")).name
                planned = super().PLAN_OUTPUTS(inputs, output_dir)
                return [path.with_name(path.name.replace("regions", name, 1)) for path in planned]
        """,
        "cache": "1.0.15-every-region",
    }


CORRECTIONS: dict[str, dict[str, Any]] = {
    "vcflib_vcfgenosamplenames": {
        "description": "Adds a sample field SN with the name of the sample to every record. For a list of the names use "
                       "vcfsamplenames.",
    },
    "vcflib_vcfgenotypecompare": {
        "arguments": ("tag", "input"),
        "inputs": {
            "tag": {"type": "STRING", "description": "sample field with the other genotypes, as vcfannotategenotypes wrote it"},
        },
    },
    "vcflib_vcfglbound": {
        "description": "Shifts the genotype likelihoods (GL) of each sample so that the largest is 0, and raises those below "
                       "the bound to the bound.",
        "inputs": {
            "bound": {"type": "FLOAT", "required": True, "default": -10.0, "always": True,
                      "description": "lowest GL to keep, a number below 0"},
            "exclude_broken": {"type": "BOOLEAN", "description": "remove records with a GL above 0"},
        },
        "check": """
            bound = inputs["bound"]
            if bound >= 0:
                return f"Input 'bound' is {bound}; use a number below 0, such as -10"
        """,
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
    "vcflib_vcfhetcount": {
        "description": "Counts the alternate alleles in the heterozygous genotypes of each sample. The table has a line of "
                       "sample names and a line of counts.",
    },
    "vcflib_vcfinfosummarize": {
        "description": "Writes the mean, median, min or max of the values of one INFO field of a record into another INFO "
                       "field.",
        "inputs": {"field": {"required": True}, "info": {"required": True}},
        "rules": (_ONE_STATISTIC,),
        "cache": "1.0.15-statistic",
    },
    "vcflib_vcfintersect": {
        "description": "Keeps the records inside the regions of a BED file or a list, or makes the intersection or the union "
                       "with a second VCF file. Set one of bed, region, intersect_vcf and union_vcf.",
        "inputs": {
            "bed": {"path": "file"}, "intersect_vcf": {"path": "file"}, "union_vcf": {"path": "file"},
            "reference": {"path": "file"},
            "region": {"separate": True,
                       "description": "use 1-based tabix-style regions (e.g. chrZ:10-20), separated by commas or spaces"},
        },
        "rules": (
            ("only_one", "bed", "region", "intersect_vcf", "union_vcf"),
            ("any_of", "bed", "region", "intersect_vcf", "union_vcf"),
            ("needs", "intersect_vcf", "reference"),
            ("needs", "union_vcf", "reference"),
        ),
        "check": """
            try:
                cls._regions(inputs.get("region"))
            except ValueError as error:
                return str(error)
        """,
        "prepare": """
            inputs["region"] = cls._regions(inputs.get("region"))
        """,
        "members": r"""
            # Paths, declared as STRING, so their type does not say that they are tables.
            PACKED_TABLES = ("intersect_vcf", "union_vcf")

            @staticmethod
            def _regions(value: Any) -> list[str]:
                import re

                region = str(value or "")
                # The tool skips blanks beside ':' and the range sign, so they do not end a region.
                text = re.sub(r"[^\S\r\n]*:[^\S\r\n]*", ":", region)
                text = re.sub(r"(:[0-9]+)[^\S\r\n]*(-|\.\.)[^\S\r\n]*", r"\1\2", text)
                pieces = text.replace(",", " ").split()
                if region and not pieces:
                    raise ValueError(f"Input 'region' is {region!r}, which holds no region; write regions such as chr1:10-20")
                rests = [re.split(r"-|\.\.", piece)[0] for before, piece in zip(pieces, pieces[1:]) if ":" in before]
                if any(re.fullmatch("[0-9]{3}", rest) for rest in rests):
                    raise ValueError(
                        f"Input 'region' is {region!r}; write positions without commas or blanks, which separate the regions"
                    )
                for piece in pieces:
                    known = re.fullmatch(r"[^:;]+(:[0-9]+((-|\.\.)[0-9]*)?)?", piece)
                    # A range alone has lost its sequence name.
                    if not known or re.fullmatch(r"[0-9]*(-|\.\.)[0-9]*", piece):
                        raise ValueError(
                            f"Input 'region' holds {piece!r}, which is no region; "
                            "write chr1, chr1:10, chr1:10- or chr1:10-20, separated by commas"
                        )
                return pieces
        """,
        "cache": "1.0.15-regions",
    },
    # At v1.0.15 scripts/vcfjoincalls pipes into scripts/bgziptabix, which reads a file and no standard input, and hides
    # the errors of vt.
    "vcflib_vcfjoincalls": {
        "description": "Overlays two VCF files, using the QUAL and GT of the second. Does not work in vcflib 1.0.15.",
        "refused": "vcfjoincalls does not work in vcflib 1.0.15: its script needs the program vt, which vcflib does not "
                   "bring, and calls bgziptabix in a way that fails. Use vcfintersect with union_vcf to join two VCF files.",
    },
    "vcflib_vcfkeepgeno": _listed_names(
        "Input VCF file", "fields", "FORMAT fields to keep, such as GT,DP", cache="1.0.15-fields",
    ),
    "vcflib_vcfkeepinfo": _listed_names("Input VCF file", "fields", "INFO fields to keep, such as DP,AF"),
    "vcflib_vcfkeepsamples": _listed_names("Input VCF file", "samples", "names of the samples to keep"),
    "vcflib_vcfld": {
        "description": "Computes the linkage disequilibrium (LD) between the variants. Does not work in vcflib 1.0.15.",
        "refused": f"vcfld {LOST_HAPLOTYPE} crashes.",
        "inputs": {
            "input": {"description": "Input VCF file; every sequence in it needs at least 100 variants"},
            "window": {"no_effect": "vcfld 1.0.15 always averages over 100 variants"},
            "derived": {"switch": False, "description": "count the haplotype \"11\" instead of \"00\"",
                        "no_effect": "vcfld 1.0.15 always counts \"00\""},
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
    "vcflib_vcfnullgenofields": {
        "inputs": {"input": {"flag": "<", "description": "Input VCF file, not compressed"}},
        # The tool reads standard input only, whatever its usage line says, and that as plain text.
        "check": """
            path = str(inputs.get("input") or "")
            if path.lower().endswith((".gz", ".bgz")):
                return f"Input 'input' is {path!r}, and vcfnullgenofields reads no compressed file; use an uncompressed VCF file"
        """,
        "members": "SHELL = True",
    },
    "vcflib_vcfnumalt": {
        "description": "Adds the INFO field NUMALT, the number of ALT alleles listed in the record.",
    },
    "vcflib_vcfoverlay": {
        "inputs": {
            "input": {"several": 2, "description": "Input VCF files, two or more; where they overlap the earlier one counts"},
        },
    },
    "vcflib_vcfprimers": {
        "inputs": {"fasta_reference": {"required": True, "path": "file"}, "primer_length": {"required": True}},
    },
    "vcflib_vcfrandom": {
        "description": "Writes a small VCF file with nine random records of one sample, for tests.",
        "arguments": (),
        "inputs": {
            "input": {"type": "FILE", "description": "Not needed", "no_effect": "vcfrandom reads no file"},
        },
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
    "vcflib_vcfregionreduce": _joined_regions(
        "Joins the files [directory]/[region1].vcf.gz, [directory]/[region2].vcf.gz, etc. in the order of the region file into "
        "one bgzipped VCF file with a tabix index.",
        ".vcf.gz",
    ),
    "vcflib_vcfregionreduce_and_cut": _joined_regions(
        "Joins the files [directory]/[region1].vcf.gz, [directory]/[region2].vcf.gz, etc. in the order of the region file into "
        "one bgzipped VCF file, and into a second one without the samples, each with a tabix index.",
        ".vcf.gz", ("sites", "regions.sites.vcf.gz"), ("sites_index", "regions.sites.vcf.gz.tbi"),
        # The script starts pee, which is in moreutils.
        conda=("vcflib", "moreutils"),
    ),
    "vcflib_vcfregionreduce_uncompressed": _joined_regions(
        "Joins the uncompressed files [directory]/[region1].vcf, [directory]/[region2].vcf, etc. in the order of the region "
        "file into one bgzipped VCF file with a tabix index.",
        ".vcf",
    ),
    "vcflib_vcfregionreduce_pipe": {
        "description": "Writes one VCF from the files [directory]/[region1].vcf.gz, [directory]/[region2].vcf.gz, etc. in the "
                       "order in which the regions occur in the region file.",
        "arguments": ("input", "directory"),
        "inputs": {
            "input": {"description": "Region file: one region name per line"},
            "directory": {"type": "DIRECTORY", "description": "Folder with one file [region].vcf.gz per region"},
        },
        "check": _NO_SPACES,
        "members": "REGION_FILE_ENDING = '.vcf.gz'",
        "cache": "1.0.15-every-region",
    },
    "vcflib_vcfremap": {
        "description": "For each alternate allele, attempt to realign against the reference with lowered gap open penalty. "
                       "The output is a report for reading: alignments and CIGAR strings stand between the VCF records, so "
                       "other steps cannot read it as a VCF file.",
        "inputs": {
            "reference": {"required": True, "path": "file", "description": "FASTA reference file"},
            "adjust_vcf": {"description": "print each record a second time, adjusted, with its new CIGAR in an INFO field of "
                                          "this name"},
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
            "window_size": {"no_effect": "vcfroc 1.0.15 always compares records up to 50 bp away"},
        },
        "members": '''
            # A path, declared as STRING, so its type does not say that it is a table.
            PACKED_TABLES = ("truth_vcf",)
        ''',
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
    "vcflib_vcfuniqalleles": {
        "description": "For each record, remove any duplicate alternate alleles that may have resulted from merging separate "
                       "VCF files.",
    },
    # src/vcfwave.cpp takes the whole genotype of a sample away where one of its haplotypes has a deletion, and gives a
    # change that two ALT alleles share the genotypes of one of them.
    "vcflib_vcfwave": {
        "description": "Realign reference and alternate alleles with WFA, parsing out the 'primitive' alleles into multiple "
                       "VCF records. New records have IDs that reference the source record ID. Split records with several ALT "
                       "alleles first, with BCFtools Norm and multiallelics -any. From such a record vcfwave 1.0.15 can write "
                       "a wrong genotype: .|. for a sample with the change on one haplotype and a deletion on the other, and "
                       "0|0 for a sample that has the change when two ALT alleles share it.",
    },
    "vcflib_wcfst": {
        "description": "wcFst is Weir & Cockerham's Fst for two populations. Negative values are VALID, they are sites which "
                       "can be treated as zero Fst. For more information see Evolution, Vol. 38 N. 6 Nov 1984. A site where a "
                       "group has fewer than five samples with a genotype is left out.",
        "inputs": {
            "target": {**samples("target"), "note": "At least five samples"},
            "background": {**samples("background"), "note": "At least five samples"},
        },
        "check": """
            for name in ("target", "background"):
                samples = {int(item) for item in str(inputs[name]).split(",") if item.strip().isdecimal()}
                if len(samples) < 5:
                    return (
                        f"Input '{name}' names {len(samples)} {'sample' if len(samples) == 1 else 'samples'}, and wcFst leaves "
                        "out every site where a group has fewer than five; give five or more sample numbers, such as 0,1,2,3,4"
                    )
        """,
        "cache": "1.0.15-samples",
        "members": 'SAMPLE_LISTS = ("target", "background")',
    },
}
