"""Corrections for single EMBOSS nodes, read by ``scripts/generate_emboss_nodes.py``.

The node files under ``bionodulo/nodes/builtin/emboss_family`` are written by that
generator from the suite's own ACD definitions; an edit by hand is lost the next
time it runs. A fault that the ACD cannot tell it -- a value the program refuses,
a file it writes elsewhere, a text that misleads -- is entered here instead, as
data, and the generator writes the node again from it.

One file per portion, so that branches working at the same time never touch the
same lines:

    emboss_1.py   emboss-1    aaindexextract ... eprimer3
    emboss_2.py   emboss-2    eprimer32 ... mwfilter
    emboss_3.py   emboss-3    oddcomp ... showfeat
    emboss_4.py   emboss-4    showorf ... wossname

Each file holds one table, ``CORRECTIONS``: the node id to a dictionary. A node
belongs to exactly one file. An unknown node, entry or input stops the generator,
and so does a type for an input that already exists: an input may not change its
type, because a saved workflow holds the value of the old one.

Entries of a node:

``description``   the node's own text.
``program``       the program the node starts, where the suite has renamed it.
``cache``         one word; the same inputs now give another result, so a result
                  made with the fault is not replayed. Becomes
                  ``CACHE_VERSION = "6.6.0-<word>"``.
``inputs``        name to a dictionary:
                  ``description`` the text of the input;
                  ``note`` one sentence added to it;
                  ``no_effect`` why the input changes nothing: it is kept, the
                  text says so, and the value is not passed to the tool;
                  ``options`` the values the tool takes;
                  ``option_labels`` what the field calls a value, where the ACD
                  gives it no words or words that need another;
                  ``min`` / ``max`` limits of a number;
                  ``default`` the value a new node starts with;
                  ``required`` whether a run without it is refused;
                  ``reads_a_file`` the ACD declares the parameter as text, but
                  the program reads a file from the value. The input becomes a
                  file port and joins ``PATH_INPUTS``, so a workspace path is
                  resolved as it is for every other file field and the editor
                  offers the file instead of a box to type a path into. The
                  program still gets its own qualifier with the same value, so a
                  saved absolute path renders the command it rendered before;
                  ``type`` ``"FILE"`` or ``"DIRECTORY"``, for an input the ACD
                  does not declare at all: the program reads a prepared file
                  from its data folder, which the package does not bring. The
                  port comes after the program's own inputs and is never passed
                  to the tool;
                  ``data_file`` where that file or folder belongs beside the
                  run, for example ``"REBASE/embossre.enz"``. The value is put
                  there before the command, and the command runs in the step's
                  own folder, where EMBOSS looks first. Without it, ``members``
                  say what the port does;
                  ``rename`` the name the input carries on the node, where the
                  program's own name is one the engine hands the node itself
                  (``context``, ``output_dir``): a node that declares such an
                  input cannot run at all, because the executor calls
                  ``run(context=ctx, **values)``. The tool still gets its own
                  qualifier, through the node's ``OPTION_NAMES``. A value a
                  workflow saved under the old name is dropped with a line in
                  the run's log, so the node needs a ``cache`` word too.
``outputs``       name of a declared output to ``{"file": ...}`` (its file name)
                  or ``{"required": False}`` (returned when it exists). A plot's
                  file name ends in ``.1.png``; the part before it is where
                  EMBOSS writes every page, so ``"pages/graph.1.png"`` puts the
                  whole plot in one folder.
``more_outputs``  further outputs, each ``{"name", "file"}`` and optionally
                  ``"required": False`` or ``"type": "DIRECTORY"`` for a folder.
                  They come after the ones the ACD gives, so a link in a saved
                  workflow keeps its port. ``"made_before_run": True`` on a
                  folder makes it before the command, for a program that writes
                  into it but does not create it. Leave it out where something
                  after the run fills the folder: an output that is not made has
                  to be absent, not an empty folder handed to the next node.
``check``         lines of Python at the start of ``VALIDATE_INPUTS``; return a
                  sentence to refuse, naming the value and what to use instead.
                  The inputs arrive with the declared defaults already filled, as
                  in a run, so compare a setting against its default and not
                  against emptiness: ``inputs.get("squares")`` is true even when
                  the person set nothing.
``command``       lines of Python that change ``command``, the finished list of
                  words, before ``render_command`` returns it.
``members``       lines of Python added to the class body, for what no entry
                  above can say (``PREPARE_EXECUTION``, ``PLAN_OUTPUTS``).

The sentences are for the people using the app: short, plain, no finding numbers.
"""

from __future__ import annotations

from . import emboss_1, emboss_2, emboss_3, emboss_4

ENTRY_KEYS = {"description", "program", "cache", "inputs", "outputs", "more_outputs",
              "check", "command", "members"}
INPUT_KEYS = {"description", "note", "no_effect", "options", "option_labels", "min", "max", "default",
              "required", "type", "data_file", "rename", "reads_a_file"}
OUTPUT_KEYS = {"file", "required"}
MORE_OUTPUT_KEYS = {"name", "file", "required", "type", "made_before_run"}
PORT_TYPES = {"FILE", "DIRECTORY"}

PORTIONS = {
    "emboss-1": emboss_1.CORRECTIONS,
    "emboss-2": emboss_2.CORRECTIONS,
    "emboss-3": emboss_3.CORRECTIONS,
    "emboss-4": emboss_4.CORRECTIONS,
}


def _fault(where: str, what: str) -> None:
    raise SystemExit(f"emboss_corrections: {where}: {what}")


def _check_entry(node_id: str, entry: dict) -> None:
    unknown = set(entry) - ENTRY_KEYS
    if unknown:
        _fault(node_id, f"unknown entries {sorted(unknown)}; known are {sorted(ENTRY_KEYS)}")
    for name, correction in (entry.get("inputs") or {}).items():
        unknown = set(correction) - INPUT_KEYS
        if unknown:
            _fault(f"{node_id}.{name}", f"unknown entries {sorted(unknown)}; known are {sorted(INPUT_KEYS)}")
        if "type" in correction and correction["type"] not in PORT_TYPES:
            _fault(f"{node_id}.{name}", f"type must be one of {sorted(PORT_TYPES)}")
        if correction.get("reads_a_file"):
            for other in ("no_effect", "type", "data_file", "options"):
                if correction.get(other):
                    _fault(f"{node_id}.{name}", f"reads_a_file is for a path the program opens, not for {other}")
        if "rename" in correction:
            if not isinstance(correction["rename"], str) or not correction["rename"].isidentifier():
                _fault(f"{node_id}.{name}", "rename must be a name a workflow can store")
            for other in ("no_effect", "type", "data_file"):
                if correction.get(other):
                    _fault(f"{node_id}.{name}", f"rename is for a setting the program takes, not for {other}")
            # A check or a command line of the entry is written against the input's
            # name on the node, so it would still name the one the rename replaced.
            for lines in ("check", "command"):
                if entry.get(lines):
                    _fault(f"{node_id}.{name}", f"rename cannot stand beside the entry's own {lines} lines, "
                                                "which would still name the old name")
    for name, correction in (entry.get("outputs") or {}).items():
        unknown = set(correction) - OUTPUT_KEYS
        if unknown:
            _fault(f"{node_id}.{name}", f"unknown entries {sorted(unknown)}; known are {sorted(OUTPUT_KEYS)}")
    for correction in entry.get("more_outputs") or ():
        unknown = set(correction) - MORE_OUTPUT_KEYS
        if unknown:
            _fault(node_id, f"unknown entries {sorted(unknown)} in more_outputs")
        if not correction.get("name") or not correction.get("file"):
            _fault(node_id, "an output of more_outputs needs a name and a file")
        if "type" in correction and correction["type"] not in PORT_TYPES:
            _fault(node_id, f"type must be one of {sorted(PORT_TYPES)} in more_outputs")
        if correction.get("made_before_run") and correction.get("type") != "DIRECTORY":
            _fault(node_id, "made_before_run belongs to a folder output, so it needs type 'DIRECTORY'")


def _merged() -> dict[str, dict]:
    table: dict[str, dict] = {}
    owner: dict[str, str] = {}
    for portion, corrections in PORTIONS.items():
        for node_id, entry in corrections.items():
            if node_id in table:
                _fault(node_id, f"corrected in {owner[node_id]} and in {portion}; a node belongs to one portion")
            _check_entry(node_id, entry)
            table[node_id] = entry
            owner[node_id] = portion
    return table


CORRECTIONS: dict[str, dict] = _merged()
