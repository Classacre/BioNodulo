"""Corrections for the EMBOSS nodes aaindexextract to eprimer3 (portion emboss-1).

The entries are listed in the docstring of ``scripts/emboss_corrections``.
"""

from __future__ import annotations

from .shared import GENETIC_CODE, RAGGED_ENDS

# A program that draws one page per sequence, or per block of one, writes
# graph.1.png, graph.2.png and so on; ``graph`` returns the first of them.
_PAGES_OUTPUT = {"name": "graph_pages", "file": "graph_pages", "type": "DIRECTORY", "required": False}
_PAGES_MEMBERS = (
    "@classmethod",
    "def VERIFY_OUTPUTS(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:",
    '    """Put every page the program drew into ``graph_pages``."""',
    '    folder = next(path for path in outputs if path.name == "graph_pages")',
    '    for page in folder.parent.glob("graph.*.png"):',
    "        folder.mkdir(exist_ok=True)",
    "        (folder / page.name).write_bytes(page.read_bytes())",
)
_PAGES = {"more_outputs": [_PAGES_OUTPUT], "members": _PAGES_MEMBERS}

# A program that writes its results into the EMBOSS data folder is pointed at the
# node's output folder. The conda package starts it through a script that sets
# EMBOSS_DATA itself, so the program behind that script (_name) is started with
# the same definitions folder the script would give it.
_INTO_DATA_FOLDER = (
    "# The conda package starts this program through a script that sets EMBOSS_DATA to its",
    "# own folder, so the program behind the script (_name) is started when it is there.",
    "INTO_DATA_FOLDER = (",
    "    'data=$1; folder=$2; program=$3; shift 3; mkdir -p \"$data/$folder\" || exit 1; '",
    "    'real=$(command -v \"_$program\"); '",
    "    'if [ -n \"$real\" ]; then export EMBOSS_ACDROOT=\"$(dirname \"$real\")/../share/EMBOSS/acd/\"; '",
    "    'program=$real; fi; '",
    "    'EMBOSS_DATA=\"$data/\" exec \"$program\" \"$@\"'",
    ")",
)


def _into_data_folder(folder: str) -> tuple[str, ...]:
    return (f'command = ["sh", "-c", cls.INTO_DATA_FOLDER, "sh", str(output_dir), "{folder}", *command]',)


# With -stretch the dot plot is drawn on xygraph; -goutfile names the plot before it.
_STRETCHED_PLOT = (
    'if inputs.get("stretch") == "Y":',
    '    command[command.index("-graph")] = "-xygraph"',
)
_STRETCH_TEXT = "Y draws the plot stretched to fill the page instead of keeping the proportions of the sequences"

CORRECTIONS: dict[str, dict] = {
    "emboss_aaindexextract": {
        "description": "Split an AAINDEX database into one file per index, returned in the folder 'indices'",
        "cache": "folder",
        "more_outputs": [{"name": "indices", "file": "AAINDEX", "type": "DIRECTORY",
                          "made_before_run": True}],
        "members": _INTO_DATA_FOLDER,
        "command": _into_data_folder("AAINDEX"),
    },
    "emboss_abiview": {
        "inputs": {
            "startbase": {"note": "Changes the plot only; the sequence output always starts at the first base"},
            "separate": {"note": "Changes the plot only"},
            "yticks": {"note": "Changes the plot only"},
            "sequence": {"note": "Changes the plot only"},
            "window": {"description": "Number of bases drawn on each page of the plot"},
            "bases": {"note": "Changes the plot only"},
        },
        **_PAGES,
    },
    "emboss_backtranambig": {"inputs": {"table": GENETIC_CODE}},
    "emboss_backtranseq": {
        "inputs": {
            "cfile": {
                "description": "Codon usage table used for the back-translation; left empty, the human table (Ehuman.cut) is used",
            },
        },
    },
    "emboss_banana": {
        "inputs": {"residuesperline": {"note": "Changes the plot only"}},
        **_PAGES,
    },
    "emboss_cai": {
        "inputs": {
            "cfile": {
                "description": "Reference codon usage table; left empty, yeast (Eyeast_cai.cut) is used",
            },
        },
    },
    "emboss_charge": {**_PAGES},
    "emboss_coderet": {
        "inputs": {
            "seqall": {
                "description": "DNA entries with their feature table (EMBL or GenBank); plain FASTA has none and gives empty sequence outputs",
            },
        },
    },
    "emboss_compseq": {
        "inputs": {
            "word": {
                "max": 6,
                "note": "At most 6 for nucleotide and 4 for protein sequences; a larger size is cut back by the tool",
            },
        },
    },
    "emboss_cpgplot": {
        "inputs": {
            "obsexp": {"note": "Changes the plot only"},
            "cg": {"note": "Changes the plot only"},
            "pc": {"note": "Changes the plot only"},
        },
        **_PAGES,
    },
    "emboss_cutgextract": {
        "description": "Extract codon usage tables from CUTG, returned in 'tables'; 'outfile' is the log",
        "cache": "tables",
        "inputs": {
            "directory": {
                "description": "Full path of the folder that holds the CUTG *.codon files (a folder, not a file)",
            },
        },
        "more_outputs": [{"name": "tables", "file": "CODONS", "type": "DIRECTORY",
                          "made_before_run": True}],
        "check": (
            "import os",
            'directory = str(inputs.get("directory") or "")',
            "if os.path.isfile(directory):",
            '    return f"directory: {directory} is a file; give the folder that holds the *.codon files"',
        ),
        "members": _INTO_DATA_FOLDER,
        "command": _into_data_folder("CODONS"),
    },
    "emboss_cutseq": {
        "inputs": {
            "from": {
                "min": 1,
                "description": "First position of the region to remove; left empty, the start of the sequence",
            },
            "to": {
                "min": 1,
                "description": "Last position of the region to remove; left empty, the end of the sequence",
            },
        },
        "check": (
            'if inputs.get("from") in (None, "") and inputs.get("to") in (None, ""):',
            '    return "from and to are both empty, which cuts away the whole sequence: give one or both of them"',
        ),
    },
    "emboss_dan": {
        "inputs": {
            "product": {"description": "Y uses formamide, mismatch and prodlen in the calculation"},
            "formamide": {"note": "Used only when product is Y"},
            "mismatch": {"note": "Used only when product is Y"},
            "prodlen": {"note": "Used only when product is Y"},
            "thermo": {"description": "Y adds DeltaG, DeltaH and DeltaS, taken at the temperature below, to the table"},
            "temperature": {"note": "Used only when thermo is Y"},
            "mintemp": {"note": "Changes the plot only"},
        },
        **_PAGES,
    },
    "emboss_density": {**_PAGES},
    "emboss_digest": {
        "description": "Report on protein cleavage sites. Runs pepdigest, the new name of EMBOSS digest",
        "program": "pepdigest",
        "inputs": {
            "termini": RAGGED_ENDS,
            "menu": {"note": "Take the enzyme you cut the protein with, or mean to"},
        },
    },
    "emboss_distmat": {
        "inputs": {
            "nucmethod": {"note": "For nucleotide alignments. Uncorrected distances are too short between sequences "
                                  "that differ much; distances of two methods cannot be compared"},
            "protmethod": {"note": "For protein alignments. Uncorrected distances are too short between sequences "
                                   "that differ much; distances of two methods cannot be compared"},
            "position": {
                "description": "Codon positions of a nucleotide alignment to compare: 1, 2, 3, 12 (first two) or 123 (all). Leave 123 for proteins",
            },
        },
        "check": (
            'position = inputs.get("position")',
            'if position not in (None, "", 1, 2, 3, 12, 123):',
            '    return f"position {position} is not one the program takes: use 1, 2, 3, 12 or 123"',
        ),
    },
    "emboss_dotmatcher": {
        "inputs": {"stretch": {"description": _STRETCH_TEXT}},
        "command": _STRETCHED_PLOT,
    },
    "emboss_dottup": {
        "inputs": {
            "stretch": {"description": _STRETCH_TEXT},
            "boxit": {"note": "Not used with stretch"},
        },
        "command": _STRETCHED_PLOT,
    },
    "emboss_dreg": {
        "inputs": {
            "pattern": {
                "description": "File holding the regular expression to search for; the expression is read from the file, not typed in this field",
            },
        },
    },
    "emboss_emma": {
        "inputs": {
            **{name: {
                "note": "For proteins. blosum and gonnet are newer and more sensitive than pam; id counts identical "
                        "residues only",
            } for name in ("pwmatrix", "matrix")},
            **{name: {
                "note": "For nucleotides. iub and clustalw score mismatches and ambiguity codes each in their own "
                        "way, so keep one for alignments you compare",
            } for name in ("pwdnamatrix", "dnamatrix")},
            "pairwisedatafile": {
                "description": "Your own matrix for the pairwise alignments (needed for 'o'); used whenever it is given",
            },
            "mamatrixfile": {
                "description": "Your own matrix for the multiple alignment (needed for 'o'); used whenever it is given",
            },
        },
        "check": (
            'for name in ("pwmatrix", "pwdnamatrix"):',
            '    if inputs.get(name) == "o" and not inputs.get("pairwisedatafile"):',
            "        return f\"{name} 'o' is your own matrix: give it in pairwisedatafile, or choose another matrix\"",
            'for name in ("matrix", "dnamatrix"):',
            '    if inputs.get(name) == "o" and not inputs.get("mamatrixfile"):',
            "        return f\"{name} 'o' is your own matrix: give it in mamatrixfile, or choose another matrix\"",
        ),
    },
    "emboss_eprimer3": {
        "inputs": {"task": {"note": "Take 2 or 3 when you have the other primer already"}},
    },
}
