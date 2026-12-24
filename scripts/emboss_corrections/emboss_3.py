"""Corrections for the EMBOSS nodes oddcomp to showfeat (portion emboss-3).

The entries are listed in the docstring of ``scripts/emboss_corrections``.
"""

from __future__ import annotations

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
            # The ACD counts 1 to 4 as a number of selections; the fourth value is
            # "N- or C-terminus", so the four are one choice, not a list.
            "termini": {
                "options": ["1", "2", "3", "4"],
                "description": "Which terminal residues may be ragged. Values: 1 = none, 2 = N-terminus, 3 = C-terminus, 4 = N- or C-terminus",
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
    "emboss_seqretsplit": {
        "outputs": {"outseq": {"required": False}},
        "more_outputs": [{"name": "sequences", "file": ".", "type": "DIRECTORY"}],
        # outseq is declared ossingle, so every sequence goes to its own file in
        # the working folder and the -outseq name is never written.
        "members": ["RUN_IN_NODE_OUTPUT_DIR = True"],
    },
}
