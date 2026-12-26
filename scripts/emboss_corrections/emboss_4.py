"""Corrections for the EMBOSS nodes showorf to wossname (portion emboss-4).

The entries are listed in the docstring of ``scripts/emboss_corrections``.
"""

from __future__ import annotations

from .shared import GENETIC_CODE

# showseq opens REBASE/embossre.enz only when the display string holds R, and that
# is format 7, format 8, and R or -R in things. In every other display nothing
# that picks enzymes is read at all.
_REBASE_ONLY = {
    "note": "Only the restriction map uses it (format 7 or 8, or R in things), and REBASE "
            "data for that is not in the package",
}
_TAXON_QUERY = (
    "Taxon to read: a query on the taxon database that comes with EMBOSS, such as "
    "taxon:9606, or a file of taxon records in NCBI format. A list of queries needs an "
    "@ in front of the file name."
)
# taxgetdown, taxgetrank, taxgetspecies and taxgetup look the neighbouring taxons up
# with the database name in front of the identifier, which a record out of a file has not.
_TAXON_TREE = _TAXON_QUERY + (
    " A record read from a plain file carries no database name, so the taxons around it "
    "cannot be looked up."
)

CORRECTIONS: dict[str, dict] = {
    "emboss_showorf": {"inputs": {"table": GENETIC_CODE}},
    "emboss_showpep": {"inputs": {"format": {"option_labels": {"3": "Pretty sequence"}}}},
    "emboss_showseq": {
        "inputs": {
            "table": GENETIC_CODE,
            "enzymes": _REBASE_ONLY,
            "flatreformat": _REBASE_ONLY,
            "mincuts": _REBASE_ONLY,
            "maxcuts": _REBASE_ONLY,
            "sitelen": _REBASE_ONLY,
            "single": _REBASE_ONLY,
            "blunt": _REBASE_ONLY,
            "sticky": _REBASE_ONLY,
            "ambiguity": _REBASE_ONLY,
            "plasmid": _REBASE_ONLY,
            "methylation": _REBASE_ONLY,
            "commercial": _REBASE_ONLY,
            "limit": _REBASE_ONLY,
            "mfile": _REBASE_ONLY,
        },
    },
    "emboss_silent": {
        # The first line of the node file holds 90 characters of this text, so the
        # whole of why a run stops belongs with the setting that needs the table.
        "description": "Find restriction sites to insert (mutate) with no translation change. "
                       "Needs REBASE data",
        "inputs": {
            "enzymes": {"note": "The REBASE enzyme table that silent reads is not in the EMBOSS "
                                "package: run EMBOSS rebaseextract in the same environment first"},
        },
    },
    "emboss_sirna": {
        # The program's own switch is called context, the name the engine hands
        # every node's run, so a node that declares it cannot start at all. It
        # runs under another name and still writes -context on the command.
        "cache": "context",
        "inputs": {
            "sequence": {"description": "mRNA sequence to scan, one record per file: with more "
                                        "than one the program stops after the first"},
            "context": {"rename": "show_context",
                        "note": "The program calls this option -context"},
        },
    },
    "emboss_sixpack": {"inputs": {"table": GENETIC_CODE}},
    "emboss_splitsource": {
        "inputs": {
            "sequence": {"description": "Annotated entry with source features, GenBank or EMBL; a "
                                        "plain FASTA has no feature table and the program stops"},
        },
        "check": [
            'sequence = str(inputs.get("sequence") or "")',
            'if sequence.lower().rsplit(".", 1)[-1] in ("fa", "fasta", "fna", "fas", "faa", "fsa", "ffn"):',
            '    return (f"{sequence} looks like a plain FASTA file and has no source features; "',
            '            "splitsource needs an annotated entry, GenBank or EMBL.")',
        ],
    },
    "emboss_syco": {
        "inputs": {
            "cfile": {"description": "Codon usage table, for example Ehum.cut; a table that comes "
                                     "with EMBOSS can be given by its name alone"},
            "uncommon": {"description": "Mark uncommon codons in the plot: those whose fraction is "
                                        "at or below minimum"},
            "minimum": {"note": "Only the marks in the plot use it; the table does not change"},
        },
    },
    "emboss_tcode": {
        "inputs": {
            "plot": {"note": "One page is drawn per sequence and the port returns the first"},
        },
    },
    "emboss_taxget": {
        "inputs": {"taxons": {"description": _TAXON_QUERY}},
    },
    "emboss_taxgetdown": {
        "inputs": {"taxons": {"description": _TAXON_TREE}},
    },
    "emboss_taxgetrank": {
        "inputs": {"taxons": {"description": _TAXON_TREE}},
    },
    "emboss_taxgetspecies": {
        "inputs": {"taxons": {"description": _TAXON_TREE}},
    },
    "emboss_taxgetup": {
        "inputs": {"taxons": {"description": _TAXON_TREE}},
    },
    "emboss_tfextract": {
        "description": "Process TRANSFAC transcription factor database for use by tfscan. "
                       "Returns an empty file",
        "inputs": {
            "infile": {"note": "The tables made from it go into the data folder of the "
                               "environment, where a later tfscan finds them; this node returns "
                               "only the program's screen output, and that is empty"},
        },
    },
    "emboss_tfscan": {
        "inputs": {
            "menu": {"note": "Take the group your sequence comes from. Classes F, I, P, V and O read a table that EMBOSS tfextract must "
                             "have written into the environment; C reads the file below"},
            "custom": {"note": "Read only when the class is C"},
        },
        "check": [
            'if str(inputs.get("menu") or "").strip().upper() == "C" and not inputs.get("custom"):',
            '    return "Class C (Custom) needs a Transfac database data file; give one or choose another class."',
        ],
    },
    "emboss_tranalign": {"inputs": {"table": GENETIC_CODE}},
    "emboss_twofeat": {
        "inputs": {
            "overlap": {"option_labels": {"NW": "Not within, but overlap required"},
                        "note": "Take AW for features that lie inside others, such as sites inside genes"},
            "rangetype": {"note": "It says between which ends minrange and maxrange are measured"},
            "sense": {"note": "Not used for proteins. Take S or O when the two must lie on the same or on opposite "
                              "strands"},
            "order": {"note": "Take AB or BA when one must come before the other, such as a signal before a gene"},
        },
    },
    "emboss_vectorstrip": {
        "inputs": {
            "vectorsfile": {"note": "Needed when the vector sequences are in a file"},
            "alinker": {"note": "Used only when the vector sequences are not in a file"},
            "blinker": {"note": "Used only when the vector sequences are not in a file"},
        },
        "check": [
            'if str(inputs.get("readfile") or "Y").strip().upper() == "N":',
            '    if not (inputs.get("alinker") or inputs.get("blinker")):',
            '        return ("Without a vector file, at least one linker sequence is needed: give the 5\' "',
            '                "linker, the 3\' linker, or both.")',
            'elif not inputs.get("vectorsfile"):',
            '    return ("With the vector sequences in a file, a cloning vector definition file is "',
            '            "needed; answer the question with N to type the two linkers instead.")',
        ],
    },
}
