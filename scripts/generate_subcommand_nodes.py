#!/usr/bin/env python
"""Generate nodes for subcommand-style CLIs from their own ``--help`` output.

Many bioinformatics tools ship one binary with dozens of subcommands (``csvtk``,
``seqkit``, ``seqfu``) and document them with Go's cobra flag tables:

    Flags:
      -w, --decimal-width int    limit floats to N decimal points (default 2)
      -f, --fields strings       operations on these fields. e.g -f 1:count,1:sum

That table is a declaration, not prose: it gives every flag's short name, long
name, value type and default. This reads it and emits one node per subcommand, the
same way ``generate_emboss_nodes.py`` reads ACD files.

The help text comes from a digest-pinned image, so the parameter set is tied to the
same build the nodes declare.

What a page gets wrong or leaves out about one node stands in ``node_corrections``,
one file for each group of nodes; its docstring lists what can be entered.

Generation is not admission. A generated node renders a command; it is not evidence
that the command installs, runs, or produces correct science.

Usage:
    python -m scripts.generate_subcommand_nodes \
        --help-dir artifacts/csvtk-help \
        --binary csvtk \
        --family bionodulo/nodes/builtin/csvtk_family \
        --manifest reports/node-expansion/csvtk-generated.json
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import textwrap

from bionodulo.execution.engine.node_policy import RUN_PLUMBING
from scripts.node_corrections import CORRECTIONS, refuse_unused

GENERATED_MARKER = "Generated from the tool's own --help output"
# The check of a node whose correction says that its tool cannot give a right result.
REFUSES = """
    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        return cls.DEPRECATION_MESSAGE
"""

FLAG_LINE = re.compile(
    r"^\s+(?:-(?P<short>[A-Za-z0-9]),?\s+)?--(?P<long>[A-Za-z0-9][A-Za-z0-9._-]*)"
    r"(?:=(?P<eqtype>[A-Za-z][A-Za-z0-9_]*))?"
    r"(?:\s+(?P<type>[A-Za-z][A-Za-z0-9]*))?"
    r"\s{2,}(?P<desc>.*)$"
)
# seqfu leaves one space where a value name fills its column: "--in-flight-batches INT Maximum".
TIGHT_FLAG_LINE = re.compile(
    r"^\s+(?:-(?P<short>[A-Za-z0-9]),?\s+)?--(?P<long>[A-Za-z0-9][A-Za-z0-9._-]*) (?P<type>[A-Z]+) (?P<desc>\S.*)$"
)
# An option whose line has neither form. It ends the text of the option before it.
OPTION_LIKE = re.compile(r"^\s{0,12}-{1,2}[A-Za-z0-9]")
# Go's cobra writes "(default X)"; seqfu's Nim parser writes "[default: X]" or "(default: X)".
DEFAULT_IN_DESC = re.compile(r"(?:\(default:? (?P<paren>.*?)\)|\[default: (?P<bracket>[^\]]*)\])\s*$")
# Cobra sections its flags under "Flags:"; seqfu uses "Options:".
FLAG_SECTIONS = ("Flags:", "Options:")
# Flags every subcommand inherits from the root. Exposed separately or not at all,
# because they are global concerns rather than this subcommand's contract.
GLOBAL_FLAGS = {
    "help", "out-file", "out-tabs", "tabs", "delimiter", "out-delimiter",
    "comment-char", "delete-header", "ignore-empty-row", "ignore-illegal-row",
    "infile-list", "lazy-quotes", "no-header-row", "num-cpus", "quiet",
    "show-row-number", "help", "version", "verbose",
}
# How a tool names its output varies per subcommand, and the differences are not
# cosmetic. ``unikmer count`` takes ``-o/--out-prefix`` (a prefix), ``unikmer
# encode`` takes ``-o/--out-file`` (a file), ``unikmer split`` takes
# ``-O/--out-dir`` (a directory). Rendering one flag for all three produced nodes
# whose declared output file the tool never writes. Detection order prefers the
# container (``out-dir``) over the name inside it, because a tool declaring both
# (``unikmer tsplit``) writes files *into* the directory.
OUTPUT_FLAG_PRIORITY = ("out-dir", "outdir", "out-file", "out-prefix", "output", "out")

# Cobra writes `("-" for stdout)` in the flag description when a file flag accepts
# the dash. That is what makes stdout capture legal instead of an invented path.
STDOUT_MARKERS = ('"-" for stdout', "for stdout")

# A flag the node exposes may still name something the tool writes: a report file,
# a second output folder, a prefix or suffix of the files it makes, or a scratch
# folder. Its help line says which, and the generated VALIDATE_INPUTS holds the
# value to the matching rule of bionodulo/core/paths.py, so that a step writes only
# inside its own folder (or in a scratch folder a person chose) and a node generated
# again keeps that check. ``written_name_kind`` reads the help line.
WRITTEN_FOLDER_FLAGS = frozenset({"out-dir", "outdir", "output-dir"})
SCRATCH_FOLDER_FLAGS = frozenset({"tmp-dir", "tmpdir", "temp-dir"})
WRITTEN_FILE_DESCRIPTION = re.compile(r"\b(?:save|write)\b.*\bto\b.*\bfile\b|\bfile to save\b", re.IGNORECASE)
SCRATCH_FOLDER_DESCRIPTION = re.compile(r"\btmp directory\b|\bdirectory for intermediate files\b", re.IGNORECASE)
# A switch whose help says it overwrites the scratch folder makes the tool delete
# what it finds there first (unikmer sort and merge remove <tmp-dir>/stdout.tmp).
SCRATCH_OVERWRITE_DESCRIPTION = re.compile(r"\boverwrite tmp dir\b", re.IGNORECASE)
TYPE_MAP = {
    "int": "INT", "int32": "INT", "int64": "INT",
    "INT": "INT", "INTEGER": "INT",
    "float": "FLOAT", "float32": "FLOAT", "float64": "FLOAT",
    "FLOAT": "FLOAT", "NUM": "FLOAT", "NUMBER": "FLOAT", "F": "FLOAT",
    "string": "STRING", "strings": "STRING", "stringSlice": "STRING",
    "duration": "STRING", "bool": "BOOLEAN", "BOOL": "BOOLEAN",
    "MIN_SIZE": "INT", "MIN_LENGTH": "INT", "MAX_LENGTH": "INT",
    "LINE_WIDTH": "INT",
}

SENTENCE_END = re.compile(r"[a-z)]\.(?=\s+[A-Z])")
HEADING = re.compile(r"(?:options|usage|output)\s*:", re.IGNORECASE)
COMMENT_CHARACTER = (
    "character that marks a line to skip. Give one the table does not use, such as $, when its header starts with '#'"
)
# Advice for a command line. A node passes the text without a shell, where quotes would become part of it.
SHELL_ADVICE = re.compile(r"\s*ATTENTION: .*?escape character\.")
# Types a person types or ticks; any other type is a file or folder port.
SCALAR_TYPES = frozenset({"INT", "FLOAT", "STRING", "BOOLEAN"})
# Cobra prints a list with brackets around it, which are not part of the value.
LIST_TYPES = frozenset({"strings", "stringSlice", "ints"})


def parse_required(directory: Path) -> dict[str, list[str]]:
    """Read the empirical required-flag probe.

    Cobra does not mark required flags in its help output, so the only reliable
    source is the tool itself: run the subcommand with no flags and read
    ``flag -n (--name) needed`` from stderr, iterating because it reports one at a
    time. Probing beats guessing here — 7 of 24 sampled csvtk nodes failed purely
    because a required flag was declared optional.
    """
    required: dict[str, list[str]] = {}
    if not directory.is_dir():
        return required
    for path in sorted(directory.glob("*.txt")):
        sub = ""
        flags: list[str] = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("SUB="):
                sub = line[4:].strip()
            elif line.startswith("REQUIRED="):
                flags = [token[2:] for token in line[9:].split() if token.startswith("--")]
        if sub:
            required[sub] = flags
    return required


def parse_subcommands(path: Path) -> list[str]:
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def summary(lines: list[str], limit: int = 300) -> str:
    """The first lines of a help page's paragraph, up to one that ends a sentence."""
    collected = ""
    for line in lines:
        stripped = line.strip()
        if not stripped or HEADING.match(stripped) or stripped.startswith("<img") \
                or collected.endswith(".") and len(collected) > 60:
            break
        collected = f"{collected} {stripped}".strip()
    if len(collected) > limit:
        ends = [found.end() for found in SENTENCE_END.finditer(collected)]
        collected = collected[:next((end for end in reversed(ends) if end <= limit), len(collected))]
    return collected.strip()


def read_default(text: str, kind: str) -> str:
    """A default as the tool holds it: cobra quotes a text as Go source and puts a list in brackets."""
    text = text.strip()
    if len(text) > 1 and text[0] == text[-1] == '"':
        try:
            return str(json.loads(text))
        except json.JSONDecodeError:
            return text.strip('"')
    if kind in LIST_TYPES and text.startswith("[") and text.endswith("]"):
        return text[1:-1]
    return text


def take_default(flag: dict) -> None:
    """Move a default at the end of an option's text to where it belongs."""
    found = DEFAULT_IN_DESC.search(flag["description"])
    if found:
        shown = found.group("paren") or found.group("bracket") or ""
        flag["default"] = read_default(shown, flag["type"])
        # The page's own spelling, which a workflow may hold.
        flag["shown_default"] = shown.strip().strip('"')
        flag["description"] = flag["description"][:found.start()].strip()


def parse_help(text: str) -> dict:
    """Return {description, usage, flags: [...]} from a cobra help page."""
    lines = text.splitlines()
    description = ""
    for index, line in enumerate(lines):
        stripped = line.strip()
        # A line of the usage block names the command's arguments, not what it does.
        if stripped and "[options]" not in stripped \
                and not stripped.startswith(("Usage:", "Flags:", "Aliases:", "Examples:")):
            description = summary(lines[index:])
            break

    usage = ""
    for index, line in enumerate(lines):
        if line.strip().startswith("Usage:"):
            for follow in lines[index + 1:]:
                if follow.strip():
                    usage = follow.strip()
                    break
            break

    flags: list[dict] = []
    # Do not require a known section header. cobra writes "Flags:" and seqfu writes
    # "Options:", but seqfu also groups flags under arbitrary headings such as
    # "Name and comment search:" and "Input files:". Gating on a header silently
    # dropped every flag in those groups. FLAG_LINE is specific enough to match on
    # its own, so parsing starts immediately. Flags under "Global Flags:" are still
    # parsed but tagged, because for most tools they are inherited noise (csvtk's
    # --out-file) while for a few they are the operation's whole premise (taxonkit's
    # --data-dir points at the NCBI taxonomy dump, without which nothing works).
    in_flags = True
    in_global = False
    open_flag = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("Global Flags:"):
            in_flags = True
            in_global = True
            continue
        if stripped.startswith(("Use ", "Aliases:", "Examples:")):
            in_flags = False
            continue
        if stripped in FLAG_SECTIONS:
            in_flags = True
            in_global = False
            continue
        if not in_flags:
            continue
        match = FLAG_LINE.match(line) or TIGHT_FLAG_LINE.match(line)
        if match:
            groups = match.groupdict()
            flags.append({
                "short": groups["short"],
                "long": groups["long"],
                "type": (groups.get("eqtype") or groups["type"] or "bool").strip(),
                "description": groups["desc"].strip(),
                "default": None,
                "global": in_global,
            })
            take_default(flags[-1])
            open_flag = True
        elif OPTION_LIKE.match(line):
            open_flag = False
        elif open_flag and line.startswith(" " * 20):
            # Continuation of the previous flag's description.
            flags[-1]["description"] = f"{flags[-1]['description']} {stripped}".strip()
            take_default(flags[-1])
    return {"description": description, "usage": usage, "flags": flags}


def detect_output(parsed: dict, fallback_flag: str, mode: str) -> dict:
    """Work out how this subcommand names its output.

    Returns ``{"kind", "flag"}`` where kind is one of:

    ``stdout``  the flag accepts ``-``, so the run writes to stdout and the
                executor captures it into the planned file
    ``file``    the flag names one output file
    ``dir``     the flag names a directory the tool fills
    ``none``    no output flag is declared; the tool writes to stdout by default
    """
    if mode == "none":
        return {"kind": "none", "flag": ""}
    if mode == "flag":
        return {"kind": "file", "flag": fallback_flag} if fallback_flag else \
            {"kind": "none", "flag": ""}
    by_long = {flag["long"]: flag for flag in parsed["flags"]}
    for name in OUTPUT_FLAG_PRIORITY:
        flag = by_long.get(name)
        if flag is None:
            continue
        accepts_stdout = any(marker in flag["description"] for marker in STDOUT_MARKERS)
        if name in ("out-dir", "outdir"):
            return {"kind": "dir", "flag": f"--{name}"}
        if name in ("out-prefix", "output-prefix"):
            # A prefix cannot be a declared filename: `-o out` writes `out.unik`, not
            # `out`. Use the dash when the tool offers it and let the executor capture
            # stdout into the planned file. When it does not, the flag still names a
            # location inside the output directory (seqfu shred writes two files,
            # `<prefix>_1.fq` and `<prefix>_2.fq`), so declare a directory rather than
            # promising a filename the tool never creates.
            return {"kind": "stdout" if accepts_stdout else "dir", "flag": f"--{name}"}
        # out-file / output name a real path. Write to it directly rather than through
        # stdout capture: fewer moving parts, and the declared file exists because the
        # tool made it. This is also what the csvtk and seqkit nodes already do.
        return {"kind": "file", "flag": f"--{name}"}
    return {"kind": "none", "flag": ""}


def written_name_kind(flag: dict, declared: str) -> str | None:
    """What an exposed flag's value names that the tool writes, from its help line.

    ``place``      a file or folder the tool writes (a relative name inside the
                   step's folder)
    ``name``       a prefix of the files the tool makes (one plain file name)
    ``extension``  the extension of the files the tool makes
    ``suffix``     the end of an output file name (no separator)
    ``scratch``    a folder for the tool's temporary files
    ``None``       anything else
    """
    if declared != "STRING":
        return None
    description = flag["description"]
    lowered = description.lower()
    if flag["long"] in SCRATCH_FOLDER_FLAGS or SCRATCH_FOLDER_DESCRIPTION.search(description):
        return "scratch"
    if flag["long"] in WRITTEN_FOLDER_FLAGS or lowered.startswith("output directory"):
        return "place"
    if WRITTEN_FILE_DESCRIPTION.search(description):
        return "place"
    if "file prefix" in lowered:
        return "name"
    if "output file extension" in lowered:
        return "extension"
    if "output suffix" in lowered:
        return "suffix"
    return None


def _indented(text: str, depth: int = 8) -> str:
    """Source text of a correction at the depth it is written into; empty for no text."""
    lines = textwrap.indent(textwrap.dedent(text).strip("\n"), " " * depth)
    return f"{lines}\n" if lines else ""


def _name_loop(names: list[str], call: str) -> str:
    return (
        f"        for name in {tuple(names)!r}:\n"
        "            value = inputs.get(name)\n"
        '            if value in (None, ""):\n'
        "                continue\n"
        f"            refusal = {call}\n"
        "            if refusal is not None:\n"
        "                return refusal\n"
    )


def render_checks(binary: str, written: dict[str, list[str]], overwrite_switches: list[str], input_port: str,
                  leftovers: tuple[str, ...], declared_rules: bool, own_check: str) -> tuple[list[str], bool, str]:
    """The VALIDATE_INPUTS of a node, as source text.

    It holds each written name to its rule, then what the node declares about
    its inputs (*declared_rules*), then the lines of *own_check*. Returns the
    names to import from bionodulo.core.paths, whether the module needs ``os``
    and ``Path``, and the method; an empty method when there is nothing to check.
    """
    if not any(written.values()) and not declared_rules and not own_check:
        return [], False, ""
    imports: set[str] = set()
    body = ""
    if written["place"]:
        imports.add("step_path_refusal")
        body += (
            f"        # The help says {binary} writes a file or folder here: a name inside the step's\n"
            "        # own folder, never the folder itself.\n"
            + _name_loop(written["place"], "step_path_refusal(name, str(value))")
        )
    if written["name"]:
        imports.add("file_name_refusal")
        body += (
            f"        # {binary} names the files it makes after this prefix: it is part of one file name.\n"
            + _name_loop(written["name"], "file_name_refusal(name, str(value))")
        )
    if written["extension"]:
        imports.add("extension_refusal")
        body += (
            f"        # {binary} ends the name of each file it makes with this extension.\n"
            + _name_loop(written["extension"], "extension_refusal(name, str(value))")
        )
    if written["suffix"]:
        body += (
            "        # The end of an output file name, which must not carry the name into another folder.\n"
            f"        for name in {tuple(written['suffix'])!r}:\n"
            '            suffix = str(inputs.get(name) or "")\n'
            '            if any(character in "/\\\\:" or not character.isprintable() for character in suffix):\n'
            "                return (\n"
            "                    f\"Input '{name}' is the end of an output file name and must not hold a path \"\n"
            "                    \"separator, ':' or a control character\"\n"
            "                )\n"
        )
    if written["scratch"]:
        imports.add("scratch_place_refusal")
        body += (
            "        # A scratch folder: inside the step's own folder, or an existing folder a person\n"
            "        # chose outside everything BioNodulo owns.\n"
            f"        for name in {tuple(written['scratch'])!r}:\n"
            "            value = inputs.get(name)\n"
            '            if value in (None, ""):\n'
            "                continue\n"
            '            refusal = scratch_place_refusal(name, str(value), output=inputs.get("output"))\n'
            "            if refusal is not None:\n"
            "                return refusal\n"
        )
        if overwrite_switches or leftovers:
            imports.add("is_absolute_name")
            body += "            if not is_absolute_name(str(value)):\n                continue\n"
        for switch in overwrite_switches:
            body += (
                f"            # The help says {switch} overwrites the scratch folder: {binary} first deletes\n"
                "            # what it finds there, whoever made it.\n"
                f"            if bool(inputs.get({switch!r})):\n"
                "                return (\n"
                f"                    f\"Input {switch!r} cannot be used with a {{name}} outside the step's own \"\n"
                f"                    \"folder: {binary} would delete what it finds there, which it may not have made\"\n"
                "                )\n"
            )
        if leftovers:
            body += (
                f"            # {binary} writes these files there without looking first and removes them\n"
                "            # when it is done: files of those names would be someone else's.\n"
                f"            input_name = Path(str(inputs.get({input_port!r}) or \"\")).name\n"
                f"            for pattern in {tuple(leftovers)!r}:\n"
                "                leftover = pattern.format(name=input_name)\n"
                "                if os.path.lexists(Path(str(value)) / leftover):\n"
                "                    return (\n"
                "                        f\"Input '{name}': {str(value)!r} already holds {leftover}, which \"\n"
                f"                        \"{binary} would overwrite and then delete; choose another scratch folder\"\n"
                "                    )\n"
            )
    if declared_rules:
        body += (
            "        refusal = input_refusal(cls, inputs)\n"
            "        if refusal is not None:\n"
            "            return refusal\n"
        )
    body += _indented(own_check)
    method = (
        "\n"
        "    @classmethod\n"
        "    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:\n"
        "        validation = super().VALIDATE_INPUTS(inputs)\n"
        "        if validation is not True:\n"
        "            return validation\n"
        f"{body}"
        "        return True\n"
    )
    return sorted(imports), bool(leftovers and written["scratch"]), method


def input_name(flag: dict) -> str:
    """The name of the node input for an option."""
    return re.sub(r"[^A-Za-z0-9]+", "_", flag["long"])


def _with_sentence(text: str, more: str) -> str:
    text = text.strip()
    return f"{text}{'' if text.endswith(('.', '?', '!')) else '.'} {more}" if text else more


def corrected_description(text: str, entry: dict) -> str:
    """The text of an input: the page's or the corrected one, with what its declaration implies."""
    text = entry.get("description", SHELL_ADVICE.sub("", text))
    if entry.get("note"):
        text = _with_sentence(text, _with_sentence(entry["note"], "").strip())
    if entry.get("path"):
        text = _with_sentence(text, f"Give the full path of the {entry['path']}.")
    if entry.get("switch"):
        text = _with_sentence(text, "Write yes to turn it on; empty or no leaves it off.")
    if entry.get("no_effect"):
        text = _with_sentence(text, f"No effect: {entry['no_effect'].rstrip('.')}.")
    return text


def page_default(flag: dict, declared: str) -> object:
    """The default of an option in the type of its input."""
    shown = flag["default"]
    if shown is None:
        return False if declared == "BOOLEAN" else ""
    if declared == "INT":
        try:
            return int(float(shown))
        except (ValueError, OverflowError):
            return 0
    if declared == "FLOAT":
        # A help table can print "(default nan)" or "inf". float() accepts
        # those, but repr() emits bare `nan`, which is not valid Python and
        # breaks the module on import.
        try:
            number = float(shown)
        except (ValueError, OverflowError):
            return 0.0
        return number if math.isfinite(number) else 0.0
    if declared == "BOOLEAN":
        return shown.strip().lower() in ("true", "yes", "1")
    return shown


def default_lines(name: str, flag: dict, shown: str, default: str) -> str:
    """Lines that read a value copied from the help page as the tool would, when the page spells it differently."""
    if "\t" in default:
        # The page writes a tab as backslash and t, which the tool would take for two characters.
        return f'        inputs[{name!r}] = str(inputs.get({name!r}) or "").replace("\\\\t", "\\t")\n'
    if flag["type"] in LIST_TYPES:
        return (
            # Not ``value``: the loop over the options below binds that name too.
            "        # The page prints a list in brackets, which are not part of the value.\n"
            f'        listed = str(inputs.get({name!r}) or "")\n'
            '        if listed.startswith("[") and listed.endswith("]"):\n'
            f"            inputs[{name!r}] = listed[1:-1]\n"
        )
    return (
        f"        # {shown!r} is how the page spells the default.\n"
        f"        if inputs.get({name!r}) == {shown!r}:\n"
        f'            inputs[{name!r}] = ""\n'
    )


def _tuple_source(items: list[str]) -> str:
    """A tuple of texts in the double quotes the node files use."""
    return f"({', '.join(json.dumps(item) for item in items)}{',' if len(items) == 1 else ''})"


def option_lines(name: str, token: str, entry: dict, off: tuple[str, ...]) -> str | None:
    """How an input that is not simply "option, value" reaches the command; None for one that is."""
    if entry.get("no_effect") or entry.get("passed") is False:
        return ""
    if entry.get("switch"):
        words = f", {off!r}" if off else ""
        return f"        if switched_on(inputs.get({name!r}){words}):\n            command.append({token!r})\n"
    if entry.get("separate") or entry.get("several"):
        reader = "parts" if entry.get("separate") else "paths"
        return (f"        for value in {reader}(inputs.get({name!r})):\n"
                f"            command.extend([{token!r}, value])\n")
    if entry.get("always"):
        return (f'        if inputs.get({name!r}) not in (None, ""):\n'
                f"            command.extend([{token!r}, str(inputs[{name!r}])])\n")
    return None


def argument_lines(name: str, entry: dict) -> str:
    """How a file or text of the ``arguments`` reaches the command."""
    flag = entry.get("flag")
    if entry.get("separate") or entry.get("several"):
        reader = "parts" if entry.get("separate") else "paths"
        if flag:
            return (f"        for value in {reader}(inputs.get({name!r})):\n"
                    f"            command.extend([{flag!r}, value])\n")
        return f"        command.extend({reader}(inputs.get({name!r})))\n"
    value = f'str(inputs.get({name!r}, ""))'
    line = f"command.extend([{flag!r}, {value}])" if flag else f"command.append({value})"
    if entry.get("required", True):
        return f"        {line}\n"
    return f"        if inputs.get({name!r}):\n            {line}\n"


def build_node(binary: str, sub: str, parsed: dict, source_sha: str, commit: str,
               required_longs: frozenset[str] = frozenset(),
               options: dict | None = None) -> tuple[str, dict]:
    options = options or {}
    base_class = options.get("base_class", "CsvtkBase")
    input_port = options.get("input_port", "table")
    output_flag = options.get("output_flag", "--out-file")
    documentation_url = options.get("documentation_url", "https://github.com/shenwei356/csvtk")
    tabular = options.get("tabular", True)
    # A flat family ships one binary per operation (vcflib: vcfcheck, vcf2tsv, ...)
    # rather than one binary with subcommands. ``sub`` is then empty and the binary
    # name is the operation. ``id_prefix`` groups the family in the UI without
    # changing the argv, which must stay the real binary name.
    id_prefix = options.get("id_prefix", "")
    stem = sub if sub else binary
    safe_stem = re.sub(r"[^A-Za-z0-9]+", "_", stem).strip("_").lower()
    # Subcommand families are named <binary>_<sub> (seqfu_head). Flat families, where
    # the binary is the operation, take an explicit prefix so the family still groups
    # (vcflib_ + vcfcheck). Getting this wrong silently renames every node.
    node_id = f"{id_prefix}{binary}_{safe_stem}" if sub else f"{id_prefix}{safe_stem}"
    camel = "".join(part.capitalize() for part in safe_stem.split("_"))
    if sub:
        # Unchanged for every subcommand family: csvtk + add-header -> CsvtkAddHeaderNode.
        class_name = binary.capitalize() + camel + "Node"
    else:
        prefix_camel = "".join(
            part.capitalize() for part in id_prefix.strip("_").split("_")) if id_prefix else ""
        class_name = prefix_camel + camel + "Node"

    correction = CORRECTIONS.get(node_id, {})
    entries: dict[str, dict] = {name: dict(entry) for name, entry in correction.get("inputs", {}).items()}
    parsed = {**parsed, "description": correction.get("description", parsed["description"])}
    output = options.get("output")
    if output is None:
        output = detect_output(parsed, output_flag, options.get("output_mode", "flag"))
    changed_output = correction.get("output", {})
    if "from" in changed_output:
        source = changed_output["from"]
        kind = {"stdout": "none", "stderr": "stderr"}.get(source)
        output = {"kind": kind or ("dir" if changed_output.get("type") == "DIRECTORY" else "file"),
                  "flag": "" if kind else source}

    # The files and texts that are arguments of the command, in its order. Some tools
    # take their file through an option instead (vcflib's GPAT tools all use --file).
    arguments = tuple(correction.get("arguments", (input_port,)))
    if input_port in arguments:
        entry = entries.setdefault(input_port, {})
        entry.setdefault("type", "FILE")
        entry.setdefault("description", options.get("input_description", "Input table file"))
        if options.get("input_flag"):
            entry.setdefault("flag", options["input_flag"])
    reads_table = tabular and correction.get("delimited", True)
    if reads_table:
        # Also a header is skipped when it starts with the comment character.
        entries.setdefault("comment_char", {}).setdefault("description", COMMENT_CHARACTER)
        if input_port in arguments:
            entries[input_port].setdefault("note", "Lines that start with '#' are skipped, a header too; see comment_char")

    usable: list[dict] = []
    skipped: list[str] = []
    # The detected output flag must not also be exposed as an ordinary parameter,
    # or render_command emits it twice. The same goes for the option that names an
    # argument of the node, and for one the node sets itself.
    reserved = {output["flag"][2:]} if output["flag"] else set()
    reserved.update(correction.get("not_offered", ()))
    reserved.update(entries[name]["flag"].lstrip("-") for name in arguments if entries[name].get("flag"))
    promote = options.get("promote_global") or frozenset()
    page_names: set[str] = set()
    for flag in parsed["flags"]:
        name = input_name(flag)
        inherited = flag["long"] in GLOBAL_FLAGS or bool(flag.get("global"))
        wanted = name in entries and name not in arguments and not (tabular and name == "delimiter")
        if flag["long"] == "help" or not wanted and (
            inherited and flag["long"] not in promote or flag["long"] in reserved
        ):
            skipped.append(flag["long"])
            continue
        if "type" in entries.get(name, {}) and not (inherited and flag["long"] not in promote):
            raise ValueError(f"{node_id}: {name} is on the help page; the type of an existing input is kept")
        page_names.add(name)
        usable.append(flag)

    # What the node declares and how each input reaches the command.
    port_lines, req_lines, opt_lines = [], [], []
    # Options whose spelling does not follow from the input's name need their literal
    # token recorded, because the default renderer would emit `--f` for `-f`.
    flag_tokens: dict[str, str] = {}
    # A tool flag can be named `output`. The generator owns
    # that name for its own output-directory port, and a collision makes
    # render_command read the user's chosen file path as the run directory. A flag
    # named like something the engine hands the node itself (`context`) would end
    # every run: the executor calls ``run(context=ctx, **values)`` and Python
    # refuses two values for one argument. Rename the tool's parameter and remember
    # the token it maps back to.
    reserved_names = {"output", input_port, *RUN_PLUMBING}
    renamed: dict[str, str] = {}
    # The name on the node of each option that is renamed; a correction names the option.
    on_the_node: dict[str, str] = {}
    exposed: list[str] = []
    written: dict[str, list[str]] = {kind: [] for kind in ("place", "name", "extension", "suffix", "scratch")}
    overwrite_switches: list[str] = []
    extra_files: list[str] = []
    own_lines: dict[str, str] = {}
    prepare = ""
    checked = bool(correction.get("rules"))

    def declare(name: str, declared: str, meta: dict, entry: dict, required: bool) -> None:
        nonlocal checked
        # An option is renamed below; an argument or an input a correction adds is
        # named by hand, so it needs another name there.
        if name in RUN_PLUMBING:
            raise ValueError(f"{node_id}: {name} is a name the engine hands the node itself")
        if entry.get("several"):
            meta["multiple"] = True
        for key in ("default", "options", "min", "max"):
            if key in entry:
                meta[key] = entry[key]
        if declared in ("INT", "FLOAT") and meta.get("default") == "":
            # The page names no default, and an empty text is no number.
            del meta["default"]
        checked = checked or bool(entry.get("several") or entry.get("whole")) \
            or any(key in entry for key in ("options", "min", "max")) or required and declared == "STRING"
        line = f'                "{name}": ({declared!r}, {meta!r}),'
        if name in arguments and required:
            port_lines.append(line if len(meta) > 1 else
                              f'                {name!r}: ("{declared}", {{"description": {meta["description"]!r}}}),')
        else:
            (req_lines if required else opt_lines).append(line)

    for name in arguments:
        entry = entries[name]
        meta = {"description": corrected_description("", entry)}
        if entry["type"] == "STRING":
            meta["default"] = ""
        declare(name, entry["type"], meta, entry, entry.get("required", True))
        if entry["type"] in SCALAR_TYPES:
            exposed.append(name)

    for flag in usable:
        name = input_name(flag)
        entry = {"switch": flag.get("switch", False), **entries.get(name, {})}
        literal = f"-{flag['short']}" if flag.get("short_only") or entry.get("switch") and flag["short"] \
            else f"--{flag['long']}"
        if name in reserved_names:
            on_the_node[name] = f"{name}_flag"
            name = on_the_node[name]
        token = entry.get("flag", literal)
        if token != f"--{name.replace('_', '-')}":
            flag_tokens[name] = token
        if name != flag["long"].replace("-", "_"):
            renamed[flag["long"]] = name
        declared = entry.get("type", TYPE_MAP.get(flag["type"], "STRING"))
        kind = written_name_kind(flag, declared)
        if kind is not None:
            written[kind].append(name)
        if declared == "BOOLEAN" and SCRATCH_OVERWRITE_DESCRIPTION.search(flag["description"]):
            overwrite_switches.append(name)
        meta = {"description": corrected_description(flag["description"], entry)}
        if declared in SCALAR_TYPES:
            exposed.append(flag["long"])
            # This path is the pinned container's home directory, not a portable
            # project default. An explicit data_dir still renders --data-dir.
            if (binary, flag["long"]) != ("taxonkit", "data-dir"):
                meta["default"] = page_default(flag, declared)
        declare(name, declared, meta, entry, entry.get("required", flag["long"] in required_longs))

        shown = flag.get("shown_default") if declared == "STRING" else None
        off = tuple(entry.get("off", ()))
        if entry.get("switch"):
            off = tuple(sorted({*off, *([shown.lower()] if shown else [])}))
        elif shown and shown != meta.get("default", shown):
            prepare += default_lines(name, flag, shown, str(meta["default"]))
        lines = option_lines(name, token, entry, off)
        if lines is None and kind == "place" and flag["long"] not in WRITTEN_FOLDER_FLAGS \
                and not flag["description"].lower().startswith("output directory"):
            extra_files.append(name)
            lines = (f"        if inputs.get({name!r}):\n"
                     f"            command.extend([{token!r}, str(output_dir / str(inputs[{name!r}]))])\n")
        if lines is not None:
            own_lines[name] = lines

    for name, entry in entries.items():
        if name in page_names or name in arguments or tabular and name == "delimiter":
            continue
        if "type" not in entry:
            raise ValueError(f"{node_id}: {name} is not on the help page; a new input needs a type")
        token = entry.get("flag") or f"--{name.replace('_', '-')}"
        if token != f"--{name.replace('_', '-')}":
            flag_tokens[name] = token
        meta = {"description": corrected_description("", entry)}
        if entry["type"] in SCALAR_TYPES:
            exposed.append(name)
            if "default" not in entry and entry["type"] in ("STRING", "BOOLEAN"):
                meta["default"] = "" if entry["type"] == "STRING" else False
        declare(name, entry["type"], meta, entry, entry.get("required", False))
        lines = option_lines(name, token, entry, tuple(entry.get("off", ())))
        if lines is not None:
            own_lines[name] = lines

    whole = tuple(on_the_node.get(name, name) for name, entry in entries.items() if entry.get("whole"))
    if whole:
        prepare += (
            f"        for name in {whole!r}:\n"
            "            value = inputs.get(name)\n"
            "            if isinstance(value, float) and value.is_integer():\n"
            "                inputs[name] = int(value)\n"
        )
    prepare += _indented(correction.get("prepare", ""))
    if prepare:
        prepare = f"        inputs = dict(inputs)\n{prepare}"

    info = {
        "node_id": node_id,
        "subcommand": sub,
        "description": parsed["description"],
        "flags_total": len(parsed["flags"]),
        "flags_exposed": exposed,
        "flags_skipped_global": skipped,
        "output_kind": output["kind"],
        "output_flag": "" if output["flag"].lstrip("-") in exposed else output["flag"],
        "source_sha256": source_sha,
        "flags_renamed": renamed,
    }

    # Delimited-text tools get a delimiter parameter; sequence tools do not.
    delimiter_text = corrected_description("Input delimiter", entries.get("delimiter", {}))
    delimiter_block = (
        '                "delimiter": (\n'
        '                    "STRING",\n'
        '                    {\n'
        '                        "default": "tab",\n'
        '                        "options": ["tab", "comma"],\n'
        f'                        "description": {json.dumps(delimiter_text)},\n'
        '                    },\n'
        '                ),\n'
    ) if tabular else ""
    tabs_block = (
        '        mode = str(inputs.get("delimiter", "tab") or "tab")\n'
        '        if mode == "tab":\n'
        '            command.append("--tabs")\n'
    ) if tabular else ""
    # How the run reports its output. ``stdout`` passes the flag's own dash value
    # and lets the executor capture stdout into the planned file; ``dir`` declares a
    # directory the tool fills, so no filename can be promised in advance.
    output_kind = output["kind"]
    output_block = ""
    return_types, return_names = ["FILE"], ["output"]
    filenames = [changed_output.get("file", f"{node_id}.out")]
    streams: dict[str, int | None] = {"stdout": None, "stderr": None}
    if output_kind == "stdout":
        output_block = f'        command.extend([{output["flag"]!r}, "-"])\n'
        streams["stdout"] = 0
    elif output_kind == "dir":
        # CommandNode.run injects output_dir as the node's own planned directory.
        # A prefix needs a basename inside it; an out-dir flag names it directly.
        target = 'output_dir' if output["flag"] in ("--out-dir", "--outdir", "--output-dir") \
            else 'output_dir / "output"'
        output_block = (f'        command.extend([{output["flag"]!r}, '
                        f'str({target})])\n')
        return_types, return_names, filenames = ["DIRECTORY"], ["output_dir"], []
    elif output_kind == "file":
        output_block = (f'        command.extend([{output["flag"]!r}, '
                        f'str(output_dir / cls.OUTPUT_FILENAMES[0])])\n')
    elif output_kind == "stderr":
        streams["stderr"] = 0
    else:
        # No output flag declared: the tool writes to stdout by default (seqfu).
        streams["stdout"] = 0
    if correction.get("in_output_dir"):
        # The tool writes its own files in the folder it runs in, so nothing is
        # read from stdout.
        streams["stdout"] = None
    if output_kind != "dir" and "type" in changed_output:
        return_types = [changed_output["type"]]
    for name in extra_files:
        return_types.append("FILE")
        return_names.append(name)
        filenames.append(f"{node_id}.{name}")
    for more in correction.get("more_outputs", ()):
        if more.get("from"):
            streams[more["from"]] = len(return_names)
        return_types.append(more.get("type", "FILE"))
        return_names.append(more["name"])
        filenames.append(more["file"])
    if output_kind == "dir" and len(return_names) > 1:
        raise ValueError(f"{node_id}: a node that returns a folder has no second output")
    stream_lines = "".join(f"    {stream.upper()}_OUTPUT_INDEX = {index}\n"
                           for stream, index in streams.items() if index is not None)
    folder_lines = (
        "    # The tool is started in the folder of the step, writes its own files\n"
        "    # there and prints nothing.\n"
        "    RUN_IN_NODE_OUTPUT_DIR = True\n"
    ) if correction.get("in_output_dir") else ""
    fixed_block = f"        command.extend({list(correction['fixed'])!r})\n" if correction.get("fixed") else ""

    check_imports, needs_os, validate_block = render_checks(
        binary, written, overwrite_switches, input_port, tuple(correction.get("scratch_files", ())),
        checked, correction.get("check", ""))
    refused = correction.get("refused", "")
    if refused:
        # Nothing a person changes in the inputs helps, so no other refusal comes first.
        check_imports, needs_os, validate_block = [], False, REFUSES
    options_block = "".join(own_lines.values())
    extra_block = _indented(correction.get("extra", ""))
    argument_block = "".join(argument_lines(name, entries[name]) for name in arguments)
    members_block = _indented(correction.get("members", ""), 4)
    needs_output_dir = "output_dir" in f"{prepare}{output_block}{options_block}{extra_block}{argument_block}"
    code = f"{validate_block}{prepare}{options_block}{extra_block}{argument_block}{members_block}"
    os_import = "import os\n" if needs_os else ""
    path_import = "from pathlib import Path\n" if needs_output_dir or re.search(r"\bPath\b", code) else ""
    helpers = [name for name in ("ExtraFiles", "input_refusal", "parts", "paths", "switched_on")
               if re.search(rf"\b{name}\(", code) or name == "ExtraFiles" and extra_files]
    paths_import = (f"from bionodulo.core.paths import {', '.join(check_imports)}\n" if check_imports else "") + (
        f"from bionodulo.nodes.builtin._generated_inputs import {', '.join(helpers)}\n" if helpers else "")
    if paths_import:
        paths_import += "\n"
    output_dir_line = (
        '        output_dir = Path(str(inputs.get("output", inputs.get("output_dir", "."))))\n'
        if needs_output_dir else ""
    )

    # Flat families invoke the binary itself; subcommand families invoke
    # ``<binary> <sub>``. Everything below adapts to the difference.
    display_name = f"{binary} {sub}".strip() if sub else binary
    subcommand_line = f"    SUBCOMMAND = {sub!r}\n" if sub else ""
    aliases = [binary] + ([sub] if sub else [])
    command_head = (f"[{binary!r}, cls.SUBCOMMAND]" if sub else f"[{binary!r}]")
    # The conda package that provides the executable is not always the executable
    # name (vcflib ships vcfcheck, vcf2tsv, ...), and a script may start a program
    # from a second package.
    conda_packages = list(correction.get("conda") or (options.get("conda_package") or binary,))
    several = {on_the_node.get(name, name): entry["several"] for name, entry in entries.items() if entry.get("several")}
    declarations = "".join(f"    {name} = {value!r}\n" for name, value in (
        ("DEPRECATED", bool(refused)),
        ("DEPRECATION_MESSAGE", refused),
        ("CACHE_VERSION", correction.get("cache")),
        ("FLAG_TOKENS", flag_tokens),
        ("EXTRA_FILES", tuple(extra_files)),
        ("AT_LEAST", several),
        ("WHOLE_NUMBERS", whole),
        ("BLANK_TEXTS", tuple(on_the_node.get(name, name) for name, entry in entries.items() if entry.get("blanks"))),
        ("INPUT_RULES", tuple(correction.get("rules", ()))),
    ) if value)
    if base_class == "CsvtkBase" and (input_port not in arguments or input_port in several):
        declarations += "    REQUIRED_PATH_INPUTS = ()\n"
    bases = f"ExtraFiles, {base_class}" if extra_files else base_class
    skip_names = repr((*(("delimiter",) if tabular else ()), *arguments, *own_lines))

    body = f'''"""``{binary} {sub}``: {parsed["description"][:80]}.

{GENERATED_MARKER} in the pinned {binary} {commit} image.
Help page SHA-256: {source_sha}

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

{os_import}{path_import}from typing import Any

{paths_import}from .adapter import {base_class}


class {class_name}({bases}):
    """{parsed["description"][:150]}"""

    NODE_ID = {node_id!r}
    DISPLAY_NAME = {display_name!r}
{subcommand_line}    DESCRIPTION = {parsed["description"]!r}
    SEARCH_ALIASES = {aliases!r}
    RETURN_TYPES = {_tuple_source(return_types)}
    RETURN_NAMES = {_tuple_source(return_names)}
    OUTPUT_FILENAMES = {tuple(filenames)!r}
{stream_lines}{folder_lines}{declarations}    DOCUMENTATION_URL = {documentation_url!r}
    REQUIRED_EXECUTABLES = [{binary!r}]
    REQUIRED_CONDA_PACKAGES = {conda_packages!r}

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {{
            "required": {{
{chr(10).join(port_lines)}
{chr(10).join(req_lines)}
            }},
            "optional": {{
{delimiter_block}{chr(10).join(opt_lines)}
            }},
            "hidden": {{"output": ("STRING", {{}})}},
        }}
{validate_block}
    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
{output_dir_line}{prepare}        command = {command_head}
{tabs_block}        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {{}}).items():
                if name in {skip_names}:
                    continue
                value = inputs.get(name)
                if value in (None, ""):
                    continue
                declared = spec[0] if isinstance(spec, (list, tuple)) else spec
                default = spec[1].get("default") if isinstance(spec, tuple) and len(spec) > 1 else None
                token = getattr(cls, "FLAG_TOKENS", {{}}).get(name) or f"--{{name.replace('_', '-')}}"
                if declared == "BOOLEAN":
                    if bool(value):
                        command.append(token)
                    continue
                if value == default:
                    continue
                command.extend([token, str(value)])
{fixed_block}{options_block}{output_block}{extra_block}{argument_block}        return command
{chr(10) + members_block if members_block else ""}'''
    info["status"] = "generated"
    return body, info


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--help-dir", type=Path, required=True)
    parser.add_argument("--binary", required=True)
    parser.add_argument("--family", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--commit", default="")
    parser.add_argument("--required-dir", type=Path, default=None,
                        help="Directory of empirical required-flag probes (see parse_required).")
    parser.add_argument("--base-class", default="CsvtkBase",
                        help="Family base class name every generated node subclasses.")
    parser.add_argument("--input-port", default="table",
                        help="Name of the primary file input port.")
    parser.add_argument("--input-description", default="Input table file")
    parser.add_argument("--output-flag", default="--out-file",
                        help="Flag that names the output file (used when "
                             "--output-mode is 'flag').")
    parser.add_argument("--output-mode", choices=("auto", "flag", "none"), default="auto",
                        help="'auto' reads the output flag from each subcommand's own "
                             "help page (a tool may use --out-file for one subcommand "
                             "and --out-prefix for the next); 'flag' forces "
                             "--output-flag; 'none' captures stdout.")
    parser.add_argument("--documentation-url", default="https://github.com/shenwei356/csvtk")
    parser.add_argument("--tabular", default="true",
                        help="'true' adds the delimiter parameter and --tabs flag "
                             "(delimited-text tools); 'false' for sequence tools.")
    parser.add_argument("--skip-subcommands", default="",
                        help="Comma-separated subcommands not to generate (non-data commands).")
    parser.add_argument("--promote-global", default="",
                        help="Comma-separated flags inherited from the root that this "
                             "family should still declare, because they are the "
                             "operation's premise rather than noise (e.g. taxonkit's "
                             "--data-dir, the NCBI taxonomy dump).")
    args = parser.parse_args()

    tabular = args.tabular.strip().lower() in ("true", "1", "yes")
    skip = {s.strip() for s in args.skip_subcommands.split(",") if s.strip()}
    promote_global = frozenset(s.strip() for s in args.promote_global.split(",") if s.strip())
    required = parse_required(args.required_dir) if args.required_dir else {}

    existing: set[str] = set()
    covered_subcommands: set[str] = set()
    # An existing hand-written node may be named differently from the subcommand it
    # drives: ``stats.py`` renders ``csvtk summary``. Matching on filename alone
    # therefore produced a duplicate ``csvtk_summary`` alongside ``csvtk_stats``.
    # Read the subcommand each hand-written node actually invokes instead.
    invoked = re.compile(r'["\']' + re.escape(args.binary) + r'["\']\s*,\s*["\']([a-z0-9][a-z0-9-]*)["\']')
    # A hand-written node may deliberately absorb several subcommands. ``convert.py``
    # declares COVERS_SUBCOMMANDS for the format-conversion cluster, which is one
    # operation with six encodings rather than six operations.
    covers = re.compile(r"COVERS_SUBCOMMANDS[^=]*=\s*\(([^)]*)\)", re.S)
    for path in args.family.glob("*.py"):
        text = path.read_text(encoding="utf-8", errors="replace")
        if GENERATED_MARKER in text:
            continue
        existing.add(path.stem)
        existing.add(f"{args.binary}_{path.stem}")
        for match in invoked.finditer(text):
            covered_subcommands.add(match.group(1))
        for match in covers.finditer(text):
            covered_subcommands.update(re.findall(r'["\']([a-z0-9][a-z0-9-]*)["\']', match.group(1)))

    subcommands = parse_subcommands(args.help_dir / "_subcommands.txt")
    results = []
    for sub in subcommands:
        page = args.help_dir / f"{sub}.txt"
        if not page.is_file():
            results.append({"subcommand": sub, "status": "skipped_no_help"})
            continue
        text = page.read_text(encoding="utf-8", errors="replace")
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        parsed = parse_help(text)
        node_id = f"{args.binary}_{sub.replace('-', '_')}"
        if node_id in existing:
            results.append({"subcommand": sub, "node_id": node_id,
                            "status": "skipped_already_handwritten"})
            continue
        if sub in covered_subcommands:
            results.append({"subcommand": sub, "node_id": node_id,
                            "status": "skipped_subcommand_already_covered"})
            continue
        if not parsed["flags"]:
            results.append({"subcommand": sub, "node_id": node_id,
                            "status": "skipped_no_flags", "description": parsed["description"]})
            continue
        if sub in skip:
            results.append({"subcommand": sub, "node_id": node_id,
                            "status": "skipped_non_data_command"})
            continue
        body, info = build_node(args.binary, sub, parsed, sha, args.commit,
                                frozenset(required.get(sub, [])), {
                                    "base_class": args.base_class,
                                    "input_port": args.input_port,
                                    "input_description": args.input_description,
                                    "output_flag": args.output_flag,
                                    "output": detect_output(parsed, args.output_flag,
                                                            args.output_mode),
                                    "documentation_url": args.documentation_url,
                                    "tabular": tabular,
                                    "promote_global": promote_global,
                                })
        info["required_flags"] = required.get(sub, [])
        (args.family / f"{node_id}.py").write_text(body, encoding="utf-8", newline="\n")
        results.append(info)

    refuse_unused(f"{args.binary}_", [r["node_id"] for r in results if r["status"] == "generated"])
    statuses = Counter(r["status"] for r in results)
    manifest = {
        "schema_version": 1,
        "binary": args.binary,
        "subcommands_seen": len(subcommands),
        "statuses": dict(statuses.most_common()),
        "generated_node_ids": sorted(r["node_id"] for r in results if r["status"] == "generated"),
        "scope": (
            "Contracts generated from the tool's own --help output. No tool was executed "
            "and no scientific result was validated."
        ),
        "records": results,
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in manifest.items() if k != "records"}, indent=2)[:2500])


if __name__ == "__main__":
    main()
