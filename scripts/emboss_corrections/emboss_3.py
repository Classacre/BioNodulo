"""Corrections for the EMBOSS nodes oddcomp to showfeat (portion emboss-3).

The entries are listed in the docstring of ``scripts/emboss_corrections``.
"""

from __future__ import annotations

from .shared import GENETIC_CODE, RAGGED_ENDS

# The restriction enzyme file is the same for every program that needs it, and
# the text people read for it is the same too.
ENZYME_FILE = "Restriction enzyme file embossre.enz, made by EMBOSS rebaseextract"
REBASE_PLACE = "REBASE/embossre.enz"

CORRECTIONS: dict[str, dict] = {
    "emboss_patmatmotifs": {
        "inputs": {
            "prosite": {
                "type": "DIRECTORY",
                "data_file": "PROSITE",
                "required": True,
                "description": "Folder made by EMBOSS prosextract, holding prosite.lines",
                "note": "With full documentation on, the motif files in the same folder are read too",
            },
        },
    },
    "emboss_pepdigest": {
        "inputs": {
            "termini": RAGGED_ENDS,
            # The ACD's own "Select number" says nothing about what is selected.
            "menu": {
                "description": "Protease or reagent to cut with. Values: 1 = Trypsin, 2 = Lys-C, 3 = Arg-C, 4 = Asp-N, 5 = V8-bicarb, 6 = V8-phosph, 7 = Chymotrypsin, 8 = CNBr. Take the one you cut the protein with, or mean to",
            },
        },
    },
    "emboss_pepinfo": {
        "cache": "pages",
        "outputs": {"graph": {"file": "pages/graph.1.png"}},
        "more_outputs": [{"name": "pages", "file": "pages", "type": "DIRECTORY"}],
    },
    "emboss_pepnet": {
        "cache": "pages",
        "outputs": {"graph": {"file": "pages/graph.1.png"}},
        "more_outputs": [{"name": "pages", "file": "pages", "type": "DIRECTORY"}],
        "inputs": {
            "amphipathic": {
                "description": "Mark the amphipathic residues",
                "note": "Y replaces the squares, diamonds and octagons below by the amphipathic set",
            },
        },
    },
    "emboss_pepwheel": {
        "inputs": {
            "amphipathic": {
                "description": "Mark the amphipathic residues",
                "note": "Y replaces the squares, diamonds and octagons below by the amphipathic set",
            },
        },
    },
    "emboss_polydot": {
        "inputs": {
            "dumpfeat": {
                "note": "The feature file stays empty unless this is Y",
            },
        },
    },
    # Both programs write their files into the EMBOSS data folder of the
    # environment they run in and print nothing, so the step's own output is an
    # empty file. Nothing in the node can change where they write: the package
    # wraps each program in a shell script that exports its own EMBOSS_DATA.
    # The text is kept short enough for the module summary, which is cut at 90.
    "emboss_printsextract": {
        "description": "Extract PRINTS data for pscan; it lands in the EMBOSS data folder, not in this step",
    },
    "emboss_rebaseextract": {
        "description": "Process REBASE for the enzyme programs; it lands in the EMBOSS data folder, not this step",
    },
    "emboss_preg": {
        "inputs": {
            "pattern": {
                "description": "File holding the regular expression to search for; the expression is read from the file, not typed in this field",
            },
        },
    },
    "emboss_prettyplot": {
        "cache": "pages",
        "outputs": {"graph": {"file": "pages/graph.1.png"}},
        "more_outputs": [{"name": "pages", "file": "pages", "type": "DIRECTORY"}],
        "inputs": {
            # The ACD's own words fill several lines; the text of the input holds them.
            "alternative": {
                "option_labels": {
                    "0": "Normal collision check",
                    "1": "A match equal to the best score collides",
                    "2": "An equal or better score that does not match collides",
                    "3": "A best score outside the consensus collides",
                },
            },
        },
    },
    "emboss_prettyseq": {"inputs": {"table": GENETIC_CODE}},
    "emboss_prophecy": {
        "inputs": {
            "type": {"note": "EMBOSS profit reads a frequency matrix, prophet a Gribskov or Henikoff profile"},
            "open": {"note": "Used for the Gribskov and Henikoff profile types only"},
            "extension": {"note": "Used for the Gribskov and Henikoff profile types only"},
            # prophecy.c passes the matrix to the Henikoff routine only; the
            # Gribskov routine opens a matrix of its own.
            "datafile": {"note": "Used for the Henikoff profile type only"},
        },
    },
    "emboss_prophet": {
        "inputs": {
            "infile": {
                "description": "Gribskov or Henikoff profile, as prophecy writes with type G or H",
            },
        },
    },
    "emboss_pscan": {
        "inputs": {
            "prints": {
                "type": "FILE",
                "data_file": "PRINTS/prints.mat",
                "required": True,
                "description": "Fingerprint file prints.mat, made by EMBOSS printsextract",
            },
        },
    },
    "emboss_psiphi": {
        "inputs": {
            "infile": {
                "description": "Clean coordinate file (CCF) written by pdbparse, not a PDB or mmCIF file",
            },
        },
    },
    "emboss_recoder": {
        "inputs": {
            "datafile": {
                "type": "FILE",
                "data_file": REBASE_PLACE,
                "required": True,
                "description": ENZYME_FILE,
            },
        },
    },
    "emboss_remap": {
        "inputs": {
            "table": GENETIC_CODE,
            "datafile": {
                "type": "FILE",
                "data_file": REBASE_PLACE,
                "required": True,
                "description": ENZYME_FILE,
            },
        },
    },
    "emboss_restover": {
        "inputs": {
            # restover sets its enzyme file to the one given as -datafile and
            # then closes both, which is the same object, so the run ends in a
            # double free. The file is put beside the run instead.
            "datafile": {
                "data_file": REBASE_PLACE,
                "required": True,
                "description": ENZYME_FILE,
            },
            "sequence": {
                "note": "One sequence per file: restover stops on the second record it finds a site in",
            },
        },
    },
    "emboss_restrict": {
        # restrict keeps the given file in one place and closes it once, so here
        # the program's own -datafile is the way.
        "inputs": {
            "datafile": {"required": True, "description": ENZYME_FILE},
        },
    },
    "emboss_showfeat": {
        "inputs": {
            # The ACD's own text breaks off mid-sentence and offers a joining
            # order that is not a value of this list.
            "sort": {
                "description": "Order of the features; joinfeatures joins coding regions. Values: source, start = start position, type, nosort = input order",
            },
        },
    },
    "emboss_seqretsplit": {
        "outputs": {"outseq": {"required": False}},
        "more_outputs": [{"name": "sequences", "file": ".", "type": "DIRECTORY"}],
        # outseq is declared ossingle, so every sequence goes to its own file in
        # the working folder and the -outseq name is never written.
        "members": ["RUN_IN_NODE_OUTPUT_DIR = True"],
    },
    "emboss_showalign": {
        "inputs": {
            "show": {"note": "Except with A, a dot stands for a letter that is not shown; it is no gap"},
        },
    },
}
