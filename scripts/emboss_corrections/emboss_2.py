"""Corrections for the EMBOSS nodes eprimer32 to mwfilter (portion emboss-2).

The entries are listed in the docstring of ``scripts/emboss_corrections``.
"""

from __future__ import annotations

from .shared import GENETIC_CODE


def _given(name: str, say: str) -> tuple[str, ...]:
    """Lines of a check that refuses an empty text for an input the tool cannot do without."""
    return (
        f'if inputs.get("{name}") is not None and not str(inputs["{name}"]).strip():',
        f'    return "{name} is empty: {say}"',
    )


def _page_note(with_it: str) -> str:
    return f"With Y {with_it}; only the page of the first sequence is returned"


CORRECTIONS: dict[str, dict] = {
    "emboss_eprimer32": {
        "inputs": {
            # The ACD writes the range of the three formulas as minimum 0 and
            # maximum 2, which reads as a number of selections; only one formula
            # is applied.
            "scorrection": {
                "options": ["0", "1", "2"],
                "description": "Salt correction formula. Values: 0 = Schildkraut and Lifson, 1 = SantaLucia, 2 = Owczarzy et al",
            },
        },
    },
    "emboss_emowse": {
        "inputs": {
            "enzyme": {"note": "Take the one the protein was cut with: with another the masses do not fit"},
        },
    },
    "emboss_extractfeat": {
        "inputs": {
            "sequence": {
                "description": "Sequence with its feature table (EMBL, GenBank or GFF); a plain FASTA file has no features, so nothing is extracted",
            },
        },
    },
    "emboss_featreport": {
        "inputs": {
            # featreport reads the feature table from a file, which the ACD
            # declares as text, so it was the one input of the node a person had
            # to type a full path into.
            "features": {
                "reads_a_file": True,
                "description": "File with the feature table of the sequence (GFF, EMBL or GenBank features)",
            },
        },
        "check": _given("features", "link the file with the feature table"),
    },
    "emboss_freak": {
        "inputs": {
            "plot": {"note": _page_note("the graph is drawn instead of the table, and outfile is empty")},
        },
    },
    "emboss_fuzznuc": {"check": _given("pattern", "type the pattern to search for")},
    "emboss_fuzzpro": {"check": _given("pattern", "type the pattern to search for")},
    "emboss_fuzztran": {
        "inputs": {
            "table": GENETIC_CODE,
            "frame": {
                "option_labels": {
                    "1": "Forward 1", "2": "Forward 2", "3": "Forward 3",
                    "-1": "Reverse 1", "-2": "Reverse 2", "-3": "Reverse 3",
                },
                "note": "Take 6 when you do not know where the genes lie: a match in another frame is missed",
            },
        },
        "check": _given("pattern", "type the pattern to search for"),
    },
    "emboss_getorf": {
        "inputs": {
            "find": {
                "description": "Type of output: protein or DNA, and between which codons",
                # The ACD's words begin alike, and a field shows the beginning.
                "option_labels": {
                    "0": "Protein between STOPs", "1": "Protein, START to STOP", "2": "DNA between STOPs",
                    "3": "DNA, START to STOP", "4": "DNA around START", "5": "DNA around the initial STOP",
                    "6": "DNA around the ending STOP",
                },
                "note": (
                    "Values: 0 = protein between STOPs, 1 = protein START to STOP, 2 = DNA between STOPs, "
                    "3 = DNA START to STOP, 4 = DNA around START, 5 = around initial STOP, "
                    "6 = around ending STOP. Take 1 or 3 for genes; 0 and 2 need no start codon"
                ),
            },
            "table": GENETIC_CODE,
        },
    },
    "emboss_hmoment": {
        "inputs": {
            "plot": {"note": _page_note("the graph is drawn instead of the table, and outfile is empty")},
        },
    },
    "emboss_iep": {
        "inputs": {
            "plot": {"note": _page_note("the graph is returned too")},
            "report": {"note": "With N no table is written and outfile is empty"},
        },
        "check": (
            'if inputs.get("report") == "N" and inputs.get("plot") != "Y":',
            '    return "report is N and plot is N, so iep would write nothing: set report to Y for the table or plot to Y for the graph"',
        ),
    },
    "emboss_infoassembly": {
        "inputs": {
            # The assembly is the program's main input and a file of its own; the
            # ACD declares it as text, so it was not a file field of the node.
            "assembly": {
                "reads_a_file": True,
                "description": "Sequence assembly to report on (BAM or SAM file)",
            },
            "refsequence": {"description": "Reference sequences of the assembly (FASTA)"},
        },
        "check": _given("assembly", "link the BAM or SAM file of the assembly"),
    },
    "emboss_inforesidue": {
        "inputs": {
            "aadata": {
                "required": False,
                "note": "Left empty, the table that comes with EMBOSS (Eamino.dat) is used",
            },
        },
    },
    "emboss_infoseq": {
        "inputs": {
            "delimiter": {"note": "Used only when columns and html are both off"},
        },
    },
    "emboss_jaspscan": {
        # The EMBOSS package brings no JASPAR matrices. jaspscan reads them from
        # the EMBOSS data folder only, so a folder of them has to be named as that.
        "inputs": {
            "jaspar_data": {
                "type": "DIRECTORY",
                "description": (
                    "Folder of JASPAR matrices as jaspextract writes it, holding JASPAR_CORE and the other sets. "
                    "The EMBOSS package brings none: left empty, the run stops unless jaspextract was run on "
                    "the installation"
                ),
            },
            # The ACD also lists the three PBM sets, which jaspscan.c rejects.
            "menu": {
                "options": ["C", "F", "P", "N", "O", "S"],
                "description": "Matrix set. Values: C = Core, F = Fam, P = Phylofacts, N = CNE, O = POLII, S = SPLICE. "
                               "Take Core to look for binding sites of known transcription factors",
            },
        },
        "members": (
            "# EMBOSSRC names the folder EMBOSS reads an .embossrc from: the step's own.",
            'ENV_VARS = {"EMBOSSRC": "."}',
            "RUN_IN_NODE_OUTPUT_DIR = True",
            "JASPAR_FOLDERS = {",
            '    "C": "JASPAR_CORE", "F": "JASPAR_FAM", "P": "JASPAR_PHYLOFACTS",',
            '    "N": "JASPAR_CNE", "O": "JASPAR_POLII", "S": "JASPAR_SPLICE",',
            "}",
            "",
            "@classmethod",
            "def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:",
            '    """Name the folder of jaspar_data as the data folder of this run."""',
            '    settings = outputs[0].parent / ".embossrc"',
            "    settings.unlink(missing_ok=True)",
            '    given = str(inputs.get("jaspar_data") or "").strip()',
            "    if not given:",
            "        return",
            "    folder = Path(given).expanduser().resolve()",
            '    matrix_list = f"{cls.JASPAR_FOLDERS[str(inputs.get(\'menu\') or \'C\')]}/matrix_list.txt"',
            '    if not (folder / matrix_list).is_file() or \'"\' in str(folder):',
            "        raise ValueError(",
            '            f"jaspar_data: {folder} holds no {matrix_list}. Give the folder jaspextract wrote the "',
            '            "matrices into, or choose another matrix set in menu."',
            "        )",
            '    settings.write_text(f\'set emboss_data "{folder.as_posix()}/"\\n\', encoding="utf-8")',
        ),
    },
    "emboss_listor": {
        "description": "Write a list file of two sets of sequences combined with OR, AND, XOR or NOT",
    },
    "emboss_makenucseq": {
        "inputs": {
            "codonfile": {
                "required": False,
                "description": "Codon usage table the sequences follow; left empty, A, C, G and T are equally likely",
            },
        },
    },
    "emboss_makeprotseq": {
        "inputs": {
            "pepstatsfile": {
                "required": False,
                "description": "Pepstats report whose composition the sequences follow; left empty, all amino acids are equally likely",
            },
        },
    },
    "emboss_maskfeat": {
        "inputs": {
            "sequence": {
                "description": "Sequence with its feature table (EMBL, GenBank or GFF); a plain FASTA file has no features and comes back unmasked, without a warning",
            },
        },
    },
    "emboss_mwcontam": {
        "inputs": {
            "files": {
                "description": "Two or more molecular weights files: their full paths with commas between them, or @ and a file that lists them",
            },
        },
        # With one file the program writes an empty result and no error.
        "check": (
            'files = str(inputs.get("files") or "").strip()',
            'listed = files.startswith(("@", "list::")) or "*" in files or "?" in files',
            'if files and not listed and len([part for part in files.split(",") if part.strip()]) < 2:',
            "    return (",
            '        f"files: mwcontam needs at least two molecular weights files, but \'{files}\' is one; "',
            '        "type their full paths with commas between them, or @ and a file that lists them"',
            "    )",
        ),
    },
    "emboss_mwfilter": {
        "inputs": {
            "tolerance": {"description": "Tolerance in whole ppm; the program drops the decimals"},
        },
        "check": (
            'tolerance = inputs.get("tolerance")',
            "if isinstance(tolerance, (int, float)) and not (tolerance >= 0 and float(tolerance).is_integer()):",
            '    return f"tolerance must be a whole number of ppm, 0 or more, not {tolerance}: the program drops the decimals"',
        ),
    },
}
