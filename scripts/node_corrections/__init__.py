"""What the help pages of the tools get wrong or leave out, node by node.

``generate_subcommand_nodes.py`` and ``generate_vcflib_nodes.py`` write a node
from the help page of its command. A page does not say which options exclude
each other, which one the tool cannot do without, that a command takes several
files, or that its table goes to stderr. Such a fact is entered here, with the
node it belongs to, and the generator writes it into the node file.

There is one file for each group of nodes, so that branches that correct
different groups do not meet. Each holds one table, ``CORRECTIONS``, from the
node id to a dictionary of these entries, all optional:

``description``
    The description of the node, in place of the first sentence of the page.
``inputs``
    By input name, what differs from the page. A name the page does not have
    is a new input and needs a ``type``. An option the page lists under its
    global flags is taken from there when it is named here.

    ``type``         type of a new input
    ``flag``         the option as it is written on the command line, when it
                     is not ``--name``; ``None`` for an input that is an argument
    ``description``, ``default``, ``options``, ``min``, ``max``
                     as in INPUT_TYPES; a value outside them is refused
    ``required``     True: the tool stops without it. False: it does not
    ``blanks``       True: a space or tab is a value of this required text, such
                     as a separator or a pattern; otherwise it counts as empty
    ``note``         a sentence to add to the description
    ``path``         "file" or "folder": the text names one the tool reads
    ``several``      how many files the input needs at least; it then takes a
                     list, and each file becomes an argument of its own
    ``separate``     True: a text that lists values, each passed on its own
    ``switch``       True: a text field for an option that takes no value
    ``off``          further texts that leave such a switch off
    ``whole``        True: a decimal number is refused
    ``no_effect``    why the input does nothing; it is kept for saved
                     workflows, says so, and is not passed
    ``passed``       False: declared, but left to ``prepare`` or ``extra``
    ``always``       True: passed also when it equals the default
``arguments``
    The inputs that are arguments, in the order of the command line. Without
    it the one file input of the family is.
``rules``
    What the tool says about several inputs together: ``("only_one", ...)``,
    ``("any_of", ...)``, ``("needs", name, other)``.
``output``
    ``file``, ``type`` and ``from`` of the main output, where they differ.
    ``from`` is ``"stdout"``, ``"stderr"`` or the option that names the place.
``more_outputs``
    Further outputs, behind the main one: ``name``, ``file``, ``from``
    (``"stdout"``, ``"stderr"`` or ``None``) and ``type`` (FILE when absent).
``fixed``
    Arguments the command always gets.
``not_offered``
    Options of the page that no input stands for, by their long name. Never
    one that is an input of the node already: saved workflows hold it.
``delimited``
    False for a csvtk command that does not read a table.
``cache``
    CACHE_VERSION, ``"<tool version>-<word>"``: raise it when the same inputs
    now give another result.
``scratch_files``
    Files the tool writes into its scratch folder without looking first.
``conda``
    The conda packages the node needs, when the package of its executable is
    not all of them (a script that starts a program from another package).
``in_output_dir``
    True: the tool is started in the folder of the step and writes its own
    files there, so nothing is read from its stdout.
``refused``
    One sentence that says why the pinned release cannot give a right result.
    The node is marked deprecated and answers every run with it.
``check``, ``prepare``, ``extra``, ``members``
    Python text for what the entries above cannot say, without indentation:
    lines of VALIDATE_INPUTS (``return`` a sentence to refuse), the first
    lines of render_command (they may change ``inputs``), lines after the
    options and before the files (they may change ``command``), and further
    members of the class.

An unknown entry, input or node stops the generator.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

FILES = (
    "csvtk_1", "csvtk_2", "seqkit_1", "seqkit_2", "seqfu", "taxonkit", "unikmer", "vcflib_1", "vcflib_2",
)
ENTRIES = frozenset({
    "description", "inputs", "arguments", "rules", "output", "more_outputs", "fixed", "delimited", "cache",
    "scratch_files", "not_offered", "conda", "in_output_dir", "refused", "check", "prepare", "extra", "members",
})
INPUT_ENTRIES = frozenset({
    "type", "flag", "description", "default", "options", "min", "max", "required", "blanks", "note", "path", "several",
    "separate", "switch", "off", "whole", "no_effect", "passed", "always",
})


def _read() -> dict[str, dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for name in FILES:
        for node_id, correction in import_module(f"{__name__}.{name}").CORRECTIONS.items():
            if node_id in merged:
                raise ValueError(f"{node_id} is corrected in {name}.py and in another file")
            unknown = set(correction) - ENTRIES
            for entry in correction.get("inputs", {}).values():
                unknown |= set(entry) - INPUT_ENTRIES
            if unknown:
                raise ValueError(f"{node_id} in {name}.py has unknown entries: {', '.join(sorted(unknown))}")
            merged[node_id] = correction
    return merged


CORRECTIONS = _read()


def refuse_unused(prefix: str, generated: list[str]) -> None:
    """Stop when a correction names a node of the family that the generator did not write."""
    unused = sorted(node_id for node_id in CORRECTIONS if node_id.startswith(prefix) and node_id not in generated)
    if unused:
        raise SystemExit(f"these corrected nodes are not generated: {', '.join(unused)}")
