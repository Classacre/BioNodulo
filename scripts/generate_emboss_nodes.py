#!/usr/bin/env python
"""Generate EMBOSS nodes from the suite's own ACD parameter definitions.

EMBOSS ships one ACD file per program describing, in a formal grammar:

* the program's documentation string and functional group,
* every input and output parameter with its type, required flag, default,
  minimum/maximum and human description,
* **EDAM relations** (topic / operation / data) chosen by the EMBOSS authors.

That makes the ACD the authoritative source for exactly the four things an
admission needs — documentation, inputs, modifiable parameters, outputs — plus
verified ontology annotations. Nothing here is inferred from a name or a README.

The ACD is read from a digest-pinned container, so the parameter set is tied to
the same ``emboss==6.6.0`` build the nodes declare.

What the ACD cannot tell -- a value the program refuses, a file it writes beside
the declared ones, a text that misleads -- is entered per node in
``scripts/emboss_corrections`` and applied here. Never edit a generated node file:
the next run of this script overwrites it.

Generation is not admission. A generated node renders a command; it is not
evidence that the command installs, runs, or produces correct science. Only a
real queued run with an independent oracle establishes that.

Usage:
    python -m scripts.generate_emboss_nodes \
        --acd-dir artifacts/emboss-acd \
        --nodes-dir bionodulo/nodes/builtin/emboss_family \
        --manifest reports/node-expansion/emboss-generated.json \
        --snapshot reports/biotools_registry/current/registry.jsonl
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re

try:  # run as ``python scripts/generate_emboss_nodes.py`` ...
    from emboss_corrections import CORRECTIONS
except ModuleNotFoundError:  # ... or as ``python -m scripts.generate_emboss_nodes``
    from scripts.emboss_corrections import CORRECTIONS

EMBOSS_VERSION = "6.6.0"

# What the text of a node or of one of its inputs may take.
DESCRIPTION_ROOM = 300

# ACD parameter types that consume a file path the caller must supply.
# ``outfile`` deliberately does NOT appear here: it is an output kind, and
# listing it as an input made needle, water and seqmatchall look output-less.
INPUT_FILE_TYPES = {
    "seqall", "sequence", "infile", "infilelist", "feat", "featin", "align",
    "codon", "regexp", "inseq", "inseqall", "seqin", "datafile", "dirlist",
    "filelist", "aadata", "mwdata", "protofile", "matrix", "matrixf",
    "translation", "taxon", "discrete", "seqset", "seqsetall",
    "seqallset", "patterns", "words",
}
# Output kinds are not a fixed list. EMBOSS names them by role, so the reliable
# rule is the ``out`` substring (``outseq``, ``outfile``, ``seqoutall``,
# ``outfeat``, ``outfiledata``) plus a few roles that do not contain it. Missing
# ``seqoutall`` is what made seqret and getorf look output-less.
OUTPUT_KIND_HINT = "out"
# ``matrix`` is deliberately absent: EMBOSS uses it for the *scoring matrix input*
# (dotmatcher, prettyplot, showalign), so it must be decided by the section rather
# than treated as an output kind.
EXTRA_OUTPUT_KINDS = {"report", "outtree", "tree", "graph",
                      "graphdata", "xygraph", "barplot", "dotplot", "plot"}
# Types that become a visualisation artifact rather than a data file.
GRAPH_TYPES = {"graph", "graphdata", "xygraph", "barplot", "dotplot", "plot"}
INTEGER_TYPES = {"integer"}
FLOAT_TYPES = {"float"}
BOOLEAN_TYPES = {"boolean"}
# ``selection`` belongs here, not with the outputs: cirdna and lindna declare
# theirs inside ``section: output``, where the section rule below turned a choice
# of In/Out into a file the program then refused.
LIST_TYPES = {"list", "select", "selection"}
# ACD's yes/no switch. It is not a ``list``: it has no values of its own.
TOGGLE_TYPES = {"toggle"}
STRING_TYPES = {"string", "range", "array", "text", "discrete"}
# An ACD value is the regular expression itself; only a value that starts with
# ``@`` is read from a file (ajax/core/ajpat.c, ajPatlistRegexRead).
PATTERN_FILE_TYPES = {"regexp"}
# A standard qualifier with no default is asked for interactively; under ``-auto``
# the empty value reaches the tool, and for these kinds the tool refuses it
# (receipts: fuzznuc/fuzzpro/fuzztran "Too short (pattern)", syco "Codon file is
# required"). Other kinds accept an empty value, so they stay optional.
REQUIRED_WITHOUT_DEFAULT_TYPES = {"pattern", "codon"}
# The names the engine hands a node's ``run`` itself (RUN_PLUMBING in
# bionodulo/execution/engine/node_policy.py). A node that declares an input of
# one of these names cannot run at all: the executor calls
# ``run(context=ctx, **values)`` and Python refuses two values for the same
# argument. A program whose own parameter carries such a name (sirna's
# ``context``) needs a ``rename`` correction, which keeps the tool's qualifier.
ENGINE_OWN_ARGUMENTS = ("context", "output_dir")

EDAM = re.compile(r"EDAM_(topic|operation|data|format|identifier):(\d+)\s*(.*)")
# Present in every file this generator writes, and in no hand-written node. Used
# to tell the two apart so a re-run refreshes its own output instead of skipping
# it as hand-authored.
GENERATED_MARKER = "Generated from the suite's own ACD definition"
KEY_LINE = re.compile(r"^([a-z_]+):\s*(.*)$")
BLOCK_OPEN = re.compile(r"^([a-z_]+):\s*([A-Za-z_][A-Za-z0-9_]*)\s*\[\s*$")
SECTION_OPEN = re.compile(r"^section:\s*([A-Za-z_][A-Za-z0-9_]*)\s*\[\s*$")
SPLIT_BLOCK_NAME = re.compile(r"^[a-z_]+:\s*[A-Za-z_][A-Za-z0-9_]*\s*$")
# The corrected parser discovers file inputs in these previously skipped ACDs.
# Keep the established catalog scope until each new command contract is reviewed;
# inforesidue is already generated and is repaired in this change.
PENDING_SPLIT_BLOCK_REVIEW = {
    "aligncopy", "aligncopypair", "nohtml", "nospace", "notab",
    "seqxref", "seqxrefget", "sizeseq", "skipredundant", "trimspace",
}
# Programs that start another program, which the emboss package does not bring.
EXTRA_CONDA_PACKAGES = {"emma": ["clustalw"], "eprimer3": ["primer3"]}
# The class lines of nodes whose other program no conda channel has.
DEPRECATION_LINES = {
    "eprimer32": '''
    DEPRECATED = True
    DEPRECATION_MESSAGE = (
        "eprimer32 starts the program primer32_core, which is primer3 2.2.3 under another name. No conda "
        "channel has that version, and the emboss package does not bring it. Use EMBOSS eprimer3 instead."
    )''',
}


def strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        return value[1:-1]
    return value


def parse_acd(text: str) -> dict:
    """Parse one ACD file into a program record."""
    lines = text.splitlines()
    program = {"documentation": "", "groups": "", "edam": [], "params": []}
    stack: list[tuple[str, str, dict]] = []  # (kind, name, attrs)
    index = 0

    while index < len(lines):
        raw = lines[index]
        line = raw.strip()
        index += 1
        if not line or line.startswith("#"):
            continue

        # Some shipped ACDs put the opening bracket on the following line for
        # applications, sections, and parameters. Join that declaration before
        # classifying it; otherwise inforesidue loses its description, required
        # code, and outfile despite all three being present in the source.
        if SPLIT_BLOCK_NAME.match(line):
            lookahead = index
            while lookahead < len(lines) and not lines[lookahead].strip():
                lookahead += 1
            if lookahead < len(lines) and lines[lookahead].strip() == "[":
                line += " ["
                index = lookahead + 1

        if line == "]" or line.startswith("]"):
            if stack:
                kind, name, attrs = stack.pop()
                if kind == "param":
                    attrs["name"] = name
                    program["params"].append(attrs)
                elif kind == "application":
                    program.update({k: v for k, v in attrs.items() if k != "params"})
            continue

        section = SECTION_OPEN.match(line)
        if section:
            # An ACD section is NOT a bracketed block. ``section: name [ ... ]``
            # holds only the section's attributes; the parameters follow after
            # that closing bracket and run until ``endsection: name``. Pushing a
            # frame for the attribute block keeps the section on the stack, which
            # is what makes the enclosing section visible to each parameter.
            name = section.group(1)
            stack.append(("section", name, {}))
            stack.append(("section_attrs", name, {}))
            continue
        if line.startswith("endsection:"):
            while stack:
                kind, _name, _attrs = stack.pop()
                if kind == "section":
                    break
            continue

        block = BLOCK_OPEN.match(line)
        if block:
            kind, name = block.group(1), block.group(2)
            if kind == "application":
                stack.append(("application", name, {}))
            else:
                # The declaration kind IS the datatype (``seqall``, ``outseq``,
                # ``integer``, ...). The ``type:`` key inside the block is a
                # sub-type hint such as ``gapany`` and must not be used to
                # classify the parameter. The enclosing section is also recorded:
                # EMBOSS reuses ``align`` and ``sequence`` for both input and
                # output roles, so the section is the only reliable disambiguator.
                section = next((n for k, n, _ in reversed(stack) if k == "section"), "")
                stack.append(("param", name, {"_kind": kind, "_section": section}))
            continue

        match = KEY_LINE.match(line)
        if not match or not stack:
            continue
        key, value = match.group(1), match.group(2)

        # ACD values may be quoted strings spanning several lines.
        if value.startswith('"') and not (len(value) > 1 and value.endswith('"')):
            while index < len(lines):
                value += " " + lines[index].strip()
                index += 1
                if value.rstrip().endswith('"'):
                    break
        value = strip_quotes(re.sub(r"\s+", " ", value))

        kind, _name, attrs = stack[-1]
        if kind == "application":
            if key in ("documentation", "groups"):
                attrs[key] = (attrs.get(key, "") + " " + value).strip()
            elif key == "relations":
                attrs.setdefault("edam", []).append(value)
        else:
            if key == "relations":
                attrs.setdefault("edam", []).append(value)
            else:
                attrs[key] = value

    return program


def edam_buckets(entries: list[str]) -> dict[str, list[dict[str, str]]]:
    out: dict[str, list[dict[str, str]]] = {"topic": [], "operation": [], "data": []}
    seen: set[tuple[str, str]] = set()
    for entry in entries:
        for kind, number, label in EDAM.findall(entry):
            label = label.strip()
            if kind not in out or not label:
                continue
            key = (kind, number)
            if key in seen:
                continue
            seen.add(key)
            out[kind].append({"uri": f"http://edamontology.org/{kind}_{number}", "label": label})
    return out


def classify(param: dict) -> str:
    """Classify by ACD declaration kind, disambiguated by enclosing section.

    Scalar kinds are tunables wherever they appear. For file-like roles the
    section decides, because EMBOSS reuses the same kind (``align``, ``sequence``)
    for both an input and an output: ``water`` declares its alignment output as
    ``align: outfile`` inside ``section: output``, which a kind-only rule
    misreads as an input.
    """
    kind = param.get("_kind", "")
    section = param.get("_section", "")
    if kind in INTEGER_TYPES:
        return "integer"
    if kind in FLOAT_TYPES:
        return "float"
    if kind in BOOLEAN_TYPES:
        return "boolean"
    if kind in TOGGLE_TYPES:
        return "toggle"
    if kind in LIST_TYPES:
        return "list"
    if kind in STRING_TYPES:
        return "string"
    if kind in GRAPH_TYPES:
        return "graph"
    if section == "output" or OUTPUT_KIND_HINT in kind or kind in EXTRA_OUTPUT_KINDS:
        return "output_file"
    if kind in INPUT_FILE_TYPES or kind.endswith("in"):
        return "input_file"
    # An unrecognised kind is treated as a scalar rather than dropped. Returning
    # "other" silently discarded required parameters such as fuzznuc's ``-pattern``,
    # and a node that omits a required qualifier fails inside the tool with a
    # confusing message instead of failing validation up front.
    return "string"


def acd_values(param: dict) -> list[tuple[str, str]]:
    """The value/label pairs of a list or selection, by the file's own separators.

    ACD names the separators per parameter: ``delimiter`` between the values and
    ``codedelimiter`` between a value and its label, ``;`` and ``:`` where the file
    is silent. Splitting on ``;`` alone made every comma-separated list a single
    choice, which is why density, showalign, showfeat and ten others refused their
    own default and why nobody could pick a protease, a frame or a matrix.
    """
    delimiter = param.get("delimiter") or ";"
    code = param.get("codedelimiter") or ":"
    pairs: list[tuple[str, str]] = []
    for item in (param.get("values") or "").split(delimiter):
        item = item.strip()
        if not item:
            continue
        value, _separator, label = item.partition(code)
        pairs.append((value.strip(), label.strip()))
    return pairs


def acd_how_many(param: dict) -> int:
    """How many values of a list may be chosen at once (``maximum``, 1 by default)."""
    try:
        return max(1, int(float(param.get("maximum") or 1)))
    except ValueError:
        return 1


def value_sentence(param: dict, budget: int, how_many: int | None = None,
                   sentence_room: int | None = None) -> str:
    """One sentence naming the values of a list, so a bare code is not left to guess.

    ``budget`` is what the values themselves may take. ``sentence_room``, where it
    is given, is what the whole sentence may take in the finished description: the
    sentence then gives up whole values until it fits, because a text cut at a
    fixed length ends mid-word in front of the person reading it.
    """
    pairs = acd_values(param)
    named = any(label and label != value for value, label in pairs)
    if how_many is None:
        how_many = acd_how_many(param)
    # A choice whose values speak for themselves needs no sentence; the field shows
    # them. One that takes several values does, because then there is no choice
    # field to show them in.
    if not pairs or (not named and how_many <= 1):
        return ""
    parts: list[str] = []
    for value, label in pairs:
        part = value if not label or label == value else f"{value} = {label}"
        if sum(len(shown) + 2 for shown in parts) + len(part) > budget:
            parts.append("...")
            break
        parts.append(part)

    def written(shown: list[str]) -> str:
        sentence = "Values: " + ", ".join(shown)
        return sentence + (f"; up to {how_many}, comma separated" if how_many > 1 else "")

    # The tail and the separators can still take the sentence past the room the
    # description has: showseq and taxgetrank once ended in "comma separat" and
    # "up to 28, c". One whole value less is readable; half a word is not.
    while sentence_room is not None and len(written(parts)) > sentence_room:
        named_values = [part for part in parts if part != "..."]
        if not named_values:
            return ""
        parts = [*named_values[:-1], "..."]
    # Nothing but "..." names no value at all.
    return written(parts) if parts != ["..."] else ""


def option_labels(param: dict, options: list[str], asked: dict[str, str]) -> dict[str, str]:
    """What the field calls the values it offers: the ACD's own words, or the correction's where it has some."""
    known = {value: label.rstrip(".") for value, label in acd_values(param) if label.lower() != value.lower()} | asked
    return {value: known[value] for value in options if known.get(value)}


def followed_by(text: str, more: str) -> str:
    """*text* as a sentence with *more* after it; a list that breaks off keeps its three dots."""
    return f"{text} {more}" if text.endswith("...") else f"{text.rstrip('.')}. {more}"


def with_remarks(description: str, asked: dict) -> str:
    """The text of an input followed by what its correction says about it."""
    if asked.get("note"):
        description = followed_by(description, asked["note"])
    if asked.get("no_effect"):
        description = followed_by(description, f"Has no effect: {asked['no_effect']}")
    return description


def whole_description(node_id: str, name: str, text: str) -> str:
    """*text* as it goes into the node file, or a stop when it is too long.

    Cutting it to length would leave half a word in front of the person reading
    it, so a longer text has to be written shorter in the corrections.
    """
    if len(text) > DESCRIPTION_ROOM:
        raise SystemExit(f"emboss_corrections: {node_id}: the text of {name} has {len(text)} characters "
                         f"where {DESCRIPTION_ROOM} fit; write a shorter one in the corrections")
    return text.replace('"', "'")


def limits(param: dict, number: type[int] | type[float]) -> dict:
    """The ``minimum`` and ``maximum`` of an ACD number; one that EMBOSS works out from other settings is left out."""
    found: dict = {}
    for key, name in (("min", "minimum"), ("max", "maximum")):
        try:
            value = float(param.get(name) or "")
        except ValueError:
            continue
        if math.isfinite(value):
            found[key] = number(value)
    return found


def check_default(node_id: str, name: str, meta: dict) -> None:
    """Stop at a default its own limits refuse: the step could not run as it is offered."""
    default = meta.get("default")
    if isinstance(default, bool) or not isinstance(default, (int, float)):
        return
    if default < meta.get("min", default) or default > meta.get("max", default):
        raise SystemExit(f"{node_id}: the default {default} of {name} lies outside its limits")


def frontend_type(kind: str, param: dict) -> tuple[str, dict]:
    if kind == "input_file":
        return "FILE", {}
    if kind == "integer":
        return "INT", limits(param, int)
    if kind == "float":
        return "FLOAT", limits(param, float)
    if kind == "boolean":
        return "BOOLEAN", {}
    if kind == "toggle":
        # ACD's ``toggle`` is a yes/no switch. It stays a text field with the two
        # values the tool takes, so that the Y and N already stored in saved
        # workflows keep their meaning; as free text any word turned it on.
        return "STRING", {"options": ["Y", "N"]}
    if kind == "list":
        options = [value for value, _label in acd_values(param)]
        # A list that takes several values is given as a comma-separated text, so a
        # single-choice check would refuse what the tool accepts, its own default
        # included (showorf frames, showseq things, taxgetrank rank).
        if not options or acd_how_many(param) > 1:
            return "STRING", {}
        return "STRING", {"options": options}
    return "STRING", {}


def python_literal(value) -> str:
    return repr(value)


def acd_literal_default(value: str | None, declared: str) -> object | None:
    """Return a typed literal, leaving ACD expressions to the EMBOSS runtime."""
    if value in (None, "") or "$" in value or "@" in value:
        return None
    if declared == "INT":
        try:
            number = float(value)
            return int(number) if math.isfinite(number) and number.is_integer() else None
        except ValueError:
            return None
    if declared == "FLOAT":
        try:
            number = float(value)
            return number if math.isfinite(number) else None
        except ValueError:
            return None
    if declared == "BOOLEAN":
        upper = value.upper()
        return upper in ("Y", "YES", "TRUE") if upper in (
            "Y", "YES", "TRUE", "N", "NO", "FALSE") else None
    return value


def generate(program_name: str, program: dict, existing: set[str],
             bio_accessions: set[str], source_sha: str, commit_note: str) -> tuple[str | None, dict]:
    params = program.get("params") or []
    classified = [(classify(p), p) for p in params]
    input_files = [p for k, p in classified if k == "input_file"]
    output_files = [p for k, p in classified if k == "output_file"]
    graphs = [p for k, p in classified if k == "graph"]
    tunables = [(k, p) for k, p in classified if k in
                ("integer", "float", "boolean", "toggle", "list", "string")]

    node_id = f"emboss_{program_name}"
    info = {
        "program": program_name,
        "node_id": node_id,
        "documentation": program.get("documentation", ""),
        "groups": program.get("groups", ""),
        "input_files": [p["name"] for p in input_files],
        "output_files": [p["name"] for p in output_files],
        "graphs": [p["name"] for p in graphs],
        "tunable_params": [p["name"] for _, p in tunables],
        "required_params": [p["name"] for p in params if str(p.get("parameter", "")).upper() == "Y"],
        "edam": edam_buckets(program.get("edam") or []),
        "source_sha256": source_sha,
    }

    if node_id in existing:
        info["status"] = "skipped_already_handwritten"
        return None, info
    if not input_files:
        info["status"] = "skipped_no_file_input"
        return None, info
    # EMBOSS writes its report to stdout when no output qualifier is given, so a
    # program with an input and no declared output is still runnable: the executor
    # captures stdout into the planned file via STDOUT_OUTPUT_INDEX.
    stdout_only = not output_files and not graphs
    info["stdout_only"] = stdout_only

    # A fault the ACD cannot tell is entered in scripts/emboss_corrections; the
    # names are checked against this program so a typo stops the run instead of
    # passing unnoticed.
    correction = CORRECTIONS.get(node_id) or {}
    input_corrections: dict[str, dict] = correction.get("inputs") or {}
    # A parameter the ACD declares as text although the program opens a file at
    # it becomes a file port, so the engine resolves a workspace path for it as
    # it does for every other file field. It keeps its own qualifier and value,
    # so an absolute path renders the command it rendered before.
    opened_as_files = {name for name, asked in input_corrections.items() if asked.get("reads_a_file")}
    if opened_as_files:
        moving = [param for _kind, param in tunables if param["name"] in opened_as_files]
        missing = sorted(opened_as_files - {param["name"] for param in moving})
        if missing:
            raise SystemExit(f"emboss_corrections: {node_id}: {program_name} has no setting "
                             f"{missing}, so it cannot be read as a file")
        tunables = [(k, p) for k, p in tunables if p["name"] not in opened_as_files]
        input_files = [*input_files, *moving]
        # The manifest keeps saying what the ACD declares, and names the moved
        # parameters beside it, so the contract test can hold both apart.
        info["text_params_read_as_files"] = sorted(opened_as_files)
    declared_names = {p["name"] for p in input_files} | {p["name"] for _kind, p in tunables}
    # A program whose data folder the package does not fill (REBASE, PRINTS,
    # PROSITE) has nowhere in its ACD to take that file, so the correction may
    # add the port. Only then: an input the ACD does declare keeps its type,
    # because a saved workflow holds the value of the old one.
    new_inputs = {name: asked for name, asked in input_corrections.items() if asked.get("type")}
    declared_twice = sorted(set(new_inputs) & declared_names)
    if declared_twice:
        raise SystemExit(f"emboss_corrections: {node_id}: {program_name} already has "
                         f"{declared_twice}; an input may not change its type")
    unknown = sorted(set(input_corrections) - declared_names - set(new_inputs))
    if unknown:
        raise SystemExit(f"emboss_corrections: {node_id}: {program_name} has no input {unknown}")
    # Where a prepared file belongs beside the run. EMBOSS looks for REBASE/,
    # PRINTS/ and PROSITE/ relative to the working directory first
    # (ajax/core/ajfiledata.c, ajDatafileNewInNameS), and setting EMBOSS_DATA
    # cannot reach these programs: the bioconda package wraps each one in a
    # shell script that exports its own.
    data_files = {name: asked["data_file"] for name, asked in input_corrections.items()
                  if asked.get("data_file")}
    # A setting whose ACD name the engine uses for its own argument is carried on
    # the node under another name and keeps the program's own qualifier; the node
    # maps the one to the other in ``OPTION_NAMES``.
    tunable_names = {param["name"] for _kind, param in tunables}
    renamed: dict[str, str] = {}
    for name, asked in input_corrections.items():
        new_name = asked.get("rename")
        if not new_name:
            continue
        if name not in tunable_names:
            raise SystemExit(f"emboss_corrections: {node_id}: {name} is not a setting of "
                             f"{program_name}, so it cannot be renamed")
        if new_name in declared_names or new_name in new_inputs or new_name in renamed.values():
            raise SystemExit(f"emboss_corrections: {node_id}: {program_name} already has "
                             f"an input {new_name!r}")
        if new_name in ENGINE_OWN_ARGUMENTS:
            raise SystemExit(f"emboss_corrections: {node_id}: {new_name!r} is a name the engine "
                             "hands the node itself, so no input may carry it")
        renamed[name] = new_name
    # The manifest records the mapping, as it does for the other generators, so
    # tests/test_generated_manifests.py holds the node's inputs against the ACD.
    if renamed:
        info["flags_renamed"] = dict(renamed)
    # The same rule for every input that reaches the node, so a program the suite
    # adds later cannot bring this fault back unnoticed.
    on_the_node = ({renamed.get(name, name) for name in tunable_names}
                   | {param["name"] for param in input_files} | set(new_inputs))
    clashing = sorted(on_the_node.intersection(ENGINE_OWN_ARGUMENTS))
    if clashing:
        raise SystemExit(f"emboss_corrections: {node_id}: {program_name} declares {clashing}, "
                         "which the engine hands the node itself; rename it in the corrections")

    executable = correction.get("program") or program_name

    class_name = "Emboss" + "".join(part.capitalize() for part in program_name.split("_")) + "Node"
    doc = whole_description(node_id, "the node", correction.get("description")
                            or program.get("documentation") or "")
    tool_id = (f"https://bio.tools/{program_name}" if program_name in bio_accessions
               else "https://bio.tools/emboss")
    buckets = info["edam"]

    primary_input = input_files[0]["name"]
    # ACD distinguishes a required parameter from an additional file input.
    # Keep the primary file mandatory for the node contract, and expose every
    # other file with its declared requiredness. Previously only the primary
    # appeared in INPUT_TYPES while validation demanded every input_file.
    required_input_names = {primary_input} | {
        p["name"] for p in input_files
        if str(p.get("parameter", "")).upper() == "Y"
    }
    # A standard qualifier of a kind the tool refuses when empty is required: the
    # node used to pass validation and the program then stopped on it.
    required_input_names |= {
        p["name"] for p in [*(param for _kind, param in tunables), *input_files]
        if p.get("_kind") in REQUIRED_WITHOUT_DEFAULT_TYPES
        and str(p.get("standard", "")).upper() == "Y"
        and not p.get("default") and str(p.get("nullok", "")).upper() != "Y"
    }
    for name, asked in input_corrections.items():
        if "required" in asked:
            required_input_names = (required_input_names | {name} if asked["required"]
                                    else required_input_names - {name})
    # Extensions matter. EMBOSS plot qualifiers are not filenames: ``-graph``
    # takes a DEVICE and the file comes from ``-goutfile <basename>``, which
    # appends a numeric suffix and the device extension, so ``-goutfile g`` with
    # ``-graph png`` yields ``g.1.png``. ACD ``standard:`` conditions mean several
    # graph params are alternatives, so only the first is wired.
    output_corrections: dict[str, dict] = correction.get("outputs") or {}
    output_specs: list[tuple[str, str]] = []
    for param in output_files:
        ext = "txt" if param.get("_kind") == "report" else "out"
        output_specs.append((param["name"], f"{param['name']}.{ext}"))
    if stdout_only:
        output_specs.append(("stdout", "stdout.txt"))
    # The plot is a product of the program, not a side artifact: a run of banana,
    # isochore or tmap leaves its page beside the table and the node dropped it.
    # It is returned after the outputs the ACD declares, so a link in a saved
    # workflow keeps its port. Whether a page appears depends on the settings
    # (``standard: "$(plot)"``), so the page is returned when it is there and does
    # not decide the run; a program whose only output is the plot keeps the plot
    # as its contract.
    graph_name = graphs[0]["name"] if graphs else None
    not_required: list[str] = []
    gained_a_plot = bool(graph_name) and bool(output_specs)
    if graph_name:
        page = f"{graph_name}.1.png"
        if gained_a_plot:
            not_required.append(page)
        output_specs.append((graph_name, page))
    for index, (name, filename) in enumerate(output_specs):
        asked = output_corrections.get(name) or {}
        if asked.get("file"):
            output_specs[index] = (name, asked["file"])
            if filename in not_required:
                not_required[not_required.index(filename)] = asked["file"]
        if asked.get("required") is False and output_specs[index][1] not in not_required:
            not_required.append(output_specs[index][1])
    unknown = sorted(set(output_corrections) - {name for name, _file in output_specs})
    if unknown:
        raise SystemExit(f"emboss_corrections: {node_id}: {program_name} has no output {unknown}")
    # Only the outputs the ACD declares are written as a qualifier of the command;
    # a further output names a file the program writes on its own.
    flag_names = [name for name, _file in output_specs]
    # EMBOSS appends ``.<page>.png`` to the ``-goutfile`` basename, so the part
    # of the plot's file name before ``.1.png`` is where every page lands. A
    # corrected name with a folder in it therefore collects all the pages.
    graph_base = graph_name
    if graph_name:
        page = next(filename for name, filename in output_specs if name == graph_name)
        if page.endswith(".1.png"):
            graph_base = page[: -len(".1.png")]
    port_types: dict[str, str] = {}
    for extra in correction.get("more_outputs") or ():
        output_specs.append((extra["name"], extra["file"]))
        if extra.get("type"):
            port_types[extra["name"]] = extra["type"]
        if extra.get("required") is False:
            not_required.append(extra["file"])
    out_names = [name for name, _file in output_specs]

    # Required/optional split, skipping the outputs which are handled by plan.
    req_lines, opt_lines = [], []
    no_effect_names: list[str] = []
    decimal_limits = False
    # A list that takes several values is a text field, so the only thing that can
    # keep a stray value out is a check of its own. The values the ACD declares are
    # kept here and each comma-separated part is held against them; without it
    # msbar, remap, showorf, showpep, showseq and taxgetrank took any word at all.
    value_lists: dict[str, tuple[str, ...]] = {}
    for kind, param in tunables:
        name = param["name"]
        node_name = renamed.get(name, name)
        asked = input_corrections.get(name) or {}
        declared, meta = frontend_type(kind, param)
        # A correction that names the values makes the input one choice again: the
        # ACD of eprimer32 and pepdigest counts their value range as a number of
        # selections, which no reading of those programs supports.
        how_many = 1 if asked.get("options") else acd_how_many(param)
        description = asked.get("description") or param.get("information") or name
        if kind == "list" and not asked.get("description"):
            head = description.rstrip(".")
            # The room left for the sentence is what the finished description
            # holds beside the text, its ". " and the remarks that follow.
            remarks = len(with_remarks(head, asked)) - len(head)
            values = value_sentence(param, DESCRIPTION_ROOM - len(description) - 20, how_many,
                                    sentence_room=DESCRIPTION_ROOM - len(head) - 2 - remarks)
            if values:
                description = f"{head}. {values}"
        if kind == "list" and how_many > 1 and not asked.get("no_effect"):
            vocabulary = tuple(value for value, _label in acd_values(param))
            if vocabulary:
                value_lists[node_name] = vocabulary
        description = with_remarks(description, asked)
        if asked.get("no_effect"):
            no_effect_names.append(name)
        for limit in ("options", "min", "max"):
            if limit in asked:
                meta[limit] = asked[limit]
        if labels := option_labels(param, meta.get("options") or [], asked.get("option_labels") or {}):
            meta["option_labels"] = labels
        default = acd_literal_default(param.get("default"), declared)
        if "default" in asked:
            default = asked["default"]
        if default is not None:
            meta["default"] = default
        check_default(node_id, name, meta)
        decimal_limits = decimal_limits or (declared == "FLOAT" and bool({"min", "max"} & meta.keys()))
        meta["description"] = whole_description(node_id, name, description)
        line = f'                "{node_name}": ({declared!r}, {meta!r}),'
        if name in required_input_names or str(param.get("parameter", "")).upper() == "Y":
            req_lines.append(line)
        else:
            opt_lines.append(line)

    knowledge_topics = buckets["topic"] or [{"uri": "http://edamontology.org/topic_0080",
                                             "label": "Sequence analysis"}]
    knowledge = [
        '    KNOWLEDGE = {',
        '        **EmbossBase.KNOWLEDGE,',
        f'        "tool_id": {tool_id!r},',
        f'        "topics": {knowledge_topics!r},',
    ]
    if buckets["operation"]:
        knowledge.append(f'        "operations": {buckets["operation"]!r},')
    knowledge.append('        "reviewed_at": "2026-09-26",')
    knowledge.append('    }')

    # Build the literal strings in Python so the f-string does not have to escape
    # braces, which is where the first version of this generator went wrong.
    filenames = tuple(filename for _name, filename in output_specs)
    # RETURN_TYPES must have one entry per output. Emitting a single ("DIRECTORY",)
    # for a multi-output node fails the linter with a length mismatch.
    return_types = repr(tuple(port_types.get(name, "FILE") for name in out_names))
    stdout_line = "    STDOUT_OUTPUT_INDEX = 0\n" if stdout_only else ""
    return_names = repr(tuple(out_names))
    output_filenames = repr(filenames)
    path_names = tuple(p["name"] for p in input_files)
    all_paths = repr(path_names)
    required_paths = repr(tuple([p["name"] for p in input_files
                                 if p["name"] in required_input_names]
                                + [name for name in new_inputs
                                   if name in required_input_names]))
    output_flags = repr(flag_names)
    pattern_files = [p["name"] for p in input_files if p.get("_kind") in PATTERN_FILE_TYPES]
    for param in input_files:
        name = param["name"]
        kind = param.get("_kind", "")
        asked = input_corrections.get(name) or {}
        declared_type = '(("FASTA", "FILE"))' if "seq" in kind else '"FILE"'
        description = (asked.get("description") or param.get("information") or
                       ("Primary input file" if name == primary_input else "Input file"))
        description = with_remarks(description, asked)
        if asked.get("no_effect"):
            no_effect_names.append(name)
        line = f'                {name!r}: ({declared_type}, {{"description": {description!r}}}),'
        (req_lines if name in required_input_names else opt_lines).append(line)
    # A port the ACD does not declare comes last, after everything it does, so
    # the editor shows the program's own inputs first.
    for name, asked in new_inputs.items():
        description = with_remarks(asked.get("description") or name, {"note": asked.get("note")})
        line = (f'                {name!r}: ({asked["type"]!r}, '
                f'{{"description": {whole_description(node_id, name, description)!r}}}),')
        (req_lines if name in required_input_names else opt_lines).append(line)
    required_block = "\n".join(req_lines)
    optional_block = "\n".join(opt_lines)

    # A result made with one of these faults must not be replayed from the cache.
    words = [correction["cache"]] if correction.get("cache") else []
    if decimal_limits:
        # EMBOSS sets a decimal outside its limits to the limit, so a result
        # stored before the step refused one belongs to another setting.
        words.append("limits")
    if gained_a_plot:
        words.append("graph")
    if pattern_files:
        words.append("pattern")
    cache_line = (f"    CACHE_VERSION = {f'{EMBOSS_VERSION}-' + '-'.join(words)!r}\n"
                  if words else "")
    # A corrected name may carry a folder (a plot whose pages are collected in
    # one), while a planned path is held against its own name.
    not_required_names = tuple(name.rsplit("/", 1)[-1] for name in not_required)
    required_outputs_lines = "" if not not_required else f'''
    @classmethod
    def REQUIRED_OUTPUT_PATHS(cls, inputs: dict[str, Any], outputs: list[Path]) -> list[Path]:
        """The files that must be there. One the settings may leave out, such as a plot, is not."""
        return [path for path in outputs if path.name not in {not_required_names!r}]
'''
    value_lists_line = "" if not value_lists else f"    VALUE_LISTS = {value_lists!r}\n"
    # The input's name on the node to the program's own qualifier, for a setting
    # the corrections renamed.
    qualifiers = {new_name: name for name, new_name in renamed.items()}
    option_names_line = "" if not qualifiers else f"    OPTION_NAMES = {qualifiers!r}\n"
    # The rendered command then asks the table for the word; without a rename the
    # loop writes the input's own name, as every other node in the family does.
    flag_word = "cls.OPTION_NAMES.get(name, name)" if qualifiers else "name"
    list_check = [] if not value_lists else [
        "for name, choices in cls.VALUE_LISTS.items():",
        "    given = inputs.get(name)",
        '    if given in (None, ""):',
        "        continue",
        '    for part in str(given).split(","):',
        "        part = part.strip()",
        "        if part and part not in choices:",
        '            return f"{name}: \'{part}\' is not one of: " + ", ".join(choices)',
    ]
    check_body = [*(correction.get("check") or ()), *list_check]
    check_lines = "" if not check_body else "\n".join([
        "", "    @classmethod",
        "    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:",
        *(f"        {line}" for line in check_body),
        "        return super().VALIDATE_INPUTS(inputs)", ""])
    member_lines = "" if not correction.get("members") else "\n".join(
        ["", *(f"    {line}".rstrip() for line in correction["members"]), ""])
    command_lines = "".join(f"        {line}\n" for line in correction.get("command") or ())
    # Folders the tool writes into but does not create itself: a plot collected
    # in one folder, and a folder output that says it is made before the run.
    # A folder that is filled after the run (the pages a plot drew beside the
    # step's own files) is deliberately not made here: an output that is not
    # made has to be absent, not an empty folder handed to the next node.
    made_folders = [extra["file"] for extra in correction.get("more_outputs") or ()
                    if extra.get("made_before_run")]
    made_folders += [filename.rsplit("/", 1)[0] for _name, filename in output_specs
                     if "/" in filename]
    # The step's own folder is already there; only a folder below it is made.
    folders = tuple(name for name in dict.fromkeys(made_folders) if name not in (".", ""))
    data_attrs = "".join([
        f"    DATA_FILES = {data_files!r}\n    RUN_IN_NODE_OUTPUT_DIR = True\n" if data_files else "",
        f"    OUTPUT_FOLDERS = {folders!r}\n" if folders else "",
    ])
    prepare_body = [
        *(["        for name, place in cls.DATA_FILES.items():",
           "            given = inputs.get(name)",
           '            if given in (None, ""):',
           "                continue",
           "            source = Path(str(given))",
           "            target = folder / place",
           "            target.parent.mkdir(parents=True, exist_ok=True)",
           "            if source.is_dir():",
           "                shutil.copytree(source, target, dirs_exist_ok=True)",
           "            else:",
           "                shutil.copy2(source, target)"] if data_files else []),
        *(["        for name in cls.OUTPUT_FOLDERS:",
           "            (folder / name).mkdir(parents=True, exist_ok=True)"] if folders else []),
    ]
    data_lines = "" if not prepare_body else "\n".join([
        "", "    @classmethod",
        "    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:",
        '        """Put a prepared data file where the program looks, and make the folder it writes into."""',
        "        folder = cls.output_dir(inputs)",
        *prepare_body, ""])
    uses_path = bool(not_required) or bool(data_lines) or "Path(" in member_lines or "Path(" in command_lines
    path_import = "from pathlib import Path\n" if uses_path else ""
    if data_files:
        path_import = "import shutil\n" + path_import
    skipped_paths = tuple(name for name in no_effect_names if name in path_names)
    # A prepared data file is put beside the run, not passed as a qualifier:
    # restover closes the same file twice when it is given as -datafile, and
    # remap, recoder, pscan and patmatmotifs have no qualifier for it at all.
    skipped_paths += tuple(name for name in data_files
                           if name in path_names and name not in skipped_paths)
    path_lines = [
        "        for name in cls.PATH_INPUTS:",
        "            value = inputs.get(name)",
        '            if value in (None, ""):',
        "                continue",
        "            text = str(value)",
    ]
    if skipped_paths:
        path_lines += [f"            if name in {skipped_paths!r}:", "                continue"]
    if pattern_files:
        # EMBOSS reads the expression from a file only when the value starts with
        # '@'; a bare path is searched for as the expression itself, which ended in
        # a report of no hits.
        path_lines += [f'            if name in {tuple(pattern_files)!r} and not text.startswith("@"):',
                       '                text = "@" + text']
    path_lines.append('            command.extend([f"-{name}", text])')
    path_loop = "\n".join(path_lines)
    # Settings that are never written on the command line. A port the ACD does
    # not declare is no qualifier of the program, and the loop above skips only
    # the paths the ACD does declare.
    no_effect_settings = tuple(name for name in no_effect_names if name not in skipped_paths)
    unpassed = no_effect_settings + tuple(
        name for name in dict.fromkeys((*new_inputs, *data_files))
        if name not in path_names and name not in no_effect_settings)
    unpassed_skip = ("" if not unpassed else
                     f"                if name in {unpassed!r}:\n"
                     "                    continue\n")

    # The plot's basename is the flag name unless a correction moved the pages
    # into a folder of their own; only then does the rendered command need it.
    moved_graph = graph_base != graph_name
    graph_base_line = f"        graph_base = {graph_base!r}\n" if moved_graph else ""
    in_loop_base = "graph_base" if moved_graph else "flag"
    extra_base = "graph_base" if moved_graph else "graph_flag"

    package_list = json.dumps(["emboss", *EXTRA_CONDA_PACKAGES.get(program_name, [])])
    deprecation_lines = DEPRECATION_LINES.get(program_name, "")

    body = f'''"""EMBOSS {program_name}: {doc[:90]}.

Generated from the suite's own ACD definition for {program_name} in the pinned
emboss==6.6.0 image. ACD SHA-256: {source_sha}

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

{path_import}from typing import Any

from .adapter import EMBOSS_VERSION, EmbossBase


class {class_name}(EmbossBase):
    """{doc[:150]}"""

    NODE_ID = {node_id!r}
    DISPLAY_NAME = {("EMBOSS " + program_name)!r}
    CATEGORY = "emboss"
    DESCRIPTION = {doc!r}
    SEARCH_ALIASES = ["emboss", {program_name!r}]
    RETURN_TYPES = {return_types}
    RETURN_NAMES = {return_names}
    OUTPUT_FILENAMES = {output_filenames}
{stdout_line}    REQUIRED_EXECUTABLES = [{executable!r}]
    REQUIRED_CONDA_PACKAGES = {package_list}{deprecation_lines}
    VERSION = EMBOSS_VERSION
{cache_line}    DOCUMENTATION_URL = "https://emboss.sourceforge.net/apps/release/6.6/emboss/apps/{executable}.html"
    PATH_INPUTS = {all_paths}
    REQUIRED_PATH_INPUTS = {required_paths}
{option_names_line}{value_lists_line}{data_attrs}{chr(10).join(knowledge)}

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {{
            "required": {{
{required_block}
            }},
            "optional": {{
{optional_block}
            }},
            "hidden": {{"output": ("STRING", {{}})}},
        }}
{required_outputs_lines}{check_lines}{data_lines}{member_lines}
    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = [{executable!r}]
{path_loop}
        output_dir = cls.output_dir(inputs)
        graph_flag = {graph_name!r}
{graph_base_line}        # A stdout-only program has no output qualifier at all; its planned file
        # is filled by the executor's stdout capture instead.
        declared: list[str] = [] if {stdout_only!r} else list({output_flags})
        for index, flag in enumerate(declared):
            if flag == graph_flag:
                command.extend([f"-{{flag}}", "png", "-goutfile", str(output_dir / {in_loop_base})])
            else:
                command.extend([f"-{{flag}}", str(output_dir / cls.OUTPUT_FILENAMES[index])])
        # Request the plot even when it is not a required output, so EMBOSS does
        # not fall back to an interactive device and hang.
        if graph_flag and graph_flag not in declared:
            command.extend([f"-{{graph_flag}}", "png", "-goutfile", str(output_dir / {extra_base})])
        # Required scalar parameters must be rendered too. Emitting only the
        # optional ones silently dropped inputs like fuzznuc's ``-pattern`` and
        # made the tool fail with "Bad value for '-pattern'".
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {{}}).items():
                if name in cls.PATH_INPUTS:
                    continue
{unpassed_skip}                value = inputs.get(name)
                if value in (None, ""):
                    continue
                declared = spec[0] if isinstance(spec, (list, tuple)) else spec
                if declared == "FILE":
                    continue
                default = spec[1].get("default") if isinstance(spec, tuple) and len(spec) > 1 else None
                if declared == "BOOLEAN":
                    command.extend([f"-{{{flag_word}}}", "Y" if value else "N"])
                    continue
                if value == default:
                    continue
                command.extend([f"-{{{flag_word}}}", str(value)])
        # EMBOSS prompts for confirmation on some programs; -auto makes it
        # non-interactive, which is required in a batch runner.
        command.append("-auto")
{command_lines}        return command
'''
    info["status"] = "generated"
    return body, info


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--acd-dir", type=Path, required=True)
    parser.add_argument("--nodes-dir", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--commit", default="emboss 6.6.0")
    args = parser.parse_args()

    accessions: set[str] = set()
    with args.snapshot.open(encoding="utf-8") as handle:
        for line in handle:
            accessions.add(json.loads(line)["biotoolsID"].casefold())

    # Existing ownership must come from the real node index, not from a filename
    # glob: the hand-written EMBOSS nodes are named ``transeq.py``/``pepstats.py``
    # while generated ones are ``emboss_<program>.py``, so a glob on the generated
    # pattern silently misses them and produces two owners for one NODE_ID.
    # Files this generator wrote are recognised by their marker and are excluded,
    # so re-running can refresh them instead of skipping them as "hand-written".
    existing: set[str] = set()
    for path in args.nodes_dir.glob("*.py"):
        text = path.read_text(encoding="utf-8", errors="replace")
        if GENERATED_MARKER in text:
            continue
        existing.add(path.stem)
        existing.add(f"emboss_{path.stem}")

    results = []
    for acd in sorted(args.acd_dir.glob("*.acd")):
        program_name = acd.stem
        import hashlib
        text = acd.read_text(encoding="utf-8", errors="replace")
        source_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        program = parse_acd(text)
        body, info = generate(program_name, program, existing, accessions, source_sha, args.commit)
        if program_name in PENDING_SPLIT_BLOCK_REVIEW and body:
            body = None
            info["status"] = "skipped_pending_contract_review"
            info["reason"] = (
                "The split-bracket ACD was previously unparsed; newly visible "
                "inputs and outputs require a separate command-contract review."
            )
        if body:
            (args.nodes_dir / f"emboss_{program_name}.py").write_text(body, encoding="utf-8", newline="\n")
        results.append(info)

    # A correction for a node this run does not write changes nothing, and a typed
    # node id is easy to get wrong, so it stops here instead of passing unnoticed.
    written = {r["node_id"] for r in results if r["status"] == "generated"}
    leftover = sorted(set(CORRECTIONS) - written)
    if leftover:
        raise SystemExit(f"emboss_corrections: no node of this run is {leftover}; "
                         "a correction names a node the generator does not write")

    statuses = Counter(r["status"] for r in results)
    manifest = {
        "schema_version": 1,
        "source": "EMBOSS ACD files from quay.io/biocontainers/emboss:6.6.0--h0f19ade_14",
        "programs_seen": len(results),
        "statuses": dict(statuses.most_common()),
        "generated_node_ids": sorted(r["node_id"] for r in results if r["status"] == "generated"),
        "scope": (
            "Generated contracts from the suite's own parameter definitions. No tool was "
            "executed; no scientific result was validated. ACD parameters describe the "
            "upstream program, not this project's admission of it."
        ),
        "records": results,
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in manifest.items() if k != "records"}, indent=2)[:2500])


if __name__ == "__main__":
    main()
