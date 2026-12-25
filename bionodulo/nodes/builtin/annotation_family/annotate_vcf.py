"""Focused vcfanno and BCFtools multi-source annotation pipeline."""

from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from bionodulo.nodes.command_node import CommandNode

from .evidence import attach_evidence
from .staging import stage_file


def _path_values(value: Any, *, key: str) -> list[str] | str:
    if value is None:
        return []
    if isinstance(value, (str, bytes, os.PathLike)):
        decoded = os.fsdecode(os.fspath(value))
        values = re.split(r"[\n,]+", decoded)
    elif isinstance(value, Iterable) and not isinstance(value, Mapping):
        values = list(value)
    else:
        return f"Input '{key}' must contain path-like values"

    paths: list[str] = []
    for item in values:
        try:
            path = os.fsdecode(os.fspath(item)).strip()
        except TypeError:
            return f"Input '{key}' must contain path-like values"
        if path:
            paths.append(path)
    return paths


# vcfanno evaluates a 'lua:' op in gopher-lua, which opens all of Lua 5.1's
# libraries. These globals reach the system (os, io), load or find other code
# (load*, dofile, require, package, module, debug) or the global table and
# metatables, through which the others can be found again. Expressions that
# compute with the annotation's values, string, table and math functions keep
# working.
_LUA_REFUSED_NAMES = frozenset({
    "os", "io", "debug", "package", "require", "module", "load", "loadstring", "loadfile", "dofile",
    "getfenv", "setfenv", "getmetatable", "setmetatable", "rawget", "rawset", "rawequal", "newproxy", "_G",
})
# A lua expression is not read the way Lua reads it; it is accepted only when it
# is, from its first character to its last, a sequence of these tokens, which
# gopher-lua (vcfanno's Lua) cannot split differently:
#   white space  space, tab, line feed
#   name         [A-Za-z_][A-Za-z0-9_]*
#   number       [0-9]+(.[0-9]+)?([eE][+-]?[0-9]+)?, followed by the end, white space or
#                one of + - * / % ^ # < > = ~ ( ) { } [ ] ; : , (never a letter, digit, _ or .)
#   string       '...' or "..." on one line, with no backslash
#   operator     ... .. == ~= <= >= + - * / % ^ # < > = ( ) { } [ ] ; : , .
# Everything else is refused: a comment (--), a long bracket ([[ or [=), a
# backslash, a carriage return or other control character, a character outside
# ASCII, a hexadecimal number, a number that starts with a dot. Then
# _LUA_REFUSED_NAMES is applied to the names. Inside the subset a string cannot
# become a name: that takes _G, getfenv, load, loadstring or the like, all
# refused, and the string metatable gives only the string library.
_LUA_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_LUA_NUMBER_RE = re.compile(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")
_LUA_STRING_RE = re.compile(r"'[^'\n]*'|\"[^\"\n]*\"")
_LUA_HEX_RE = re.compile(r"0[xX][0-9A-Fa-f]*")
_LUA_SPACE = frozenset(" \t\n")
_LUA_AFTER_NUMBER = _LUA_SPACE | frozenset("+-*/%^#<>=~(){}[];:,")
_LUA_OPERATORS = ("...", "..", "==", "~=", "<=", ">=", *"+-*/%^#<>=(){}[];:,.")
_LUA_DIGITS = frozenset("0123456789")
_LUA_SUBSET = (
    "lua expressions are checked against a plain part of Lua: names, decimal numbers, operators and "
    "one-line '...' or \"...\" strings without a backslash"
)


def _lua_character_problem(code: str) -> str | None:
    """The first character of ``code`` that no token of the accepted subset holds, described, or None."""
    for character in code:
        if character in _LUA_SPACE or (" " <= character <= "~" and character != "\\"):
            continue
        if character == "\\":
            return "a backslash; strings may not hold escapes (put a quote of one kind inside quotes of the other)"
        if character == "\r":
            return "a carriage return; only spaces, tabs and line feeds may separate words"
        if ord(character) < 0x80:
            return f"the control character U+{ord(character):04X}; only spaces, tabs and line feeds may separate words"
        return f"the character U+{ord(character):04X}, which is not ASCII"
    return None


def _lua_subset_names(code: str) -> list[str] | str:
    """The names in the lua expression ``code``, or what in it lies outside the accepted subset."""
    problem = _lua_character_problem(code)
    if problem is not None:
        return problem
    names: list[str] = []
    position = 0
    while position < len(code):
        character = code[position]
        if character in _LUA_SPACE:
            position += 1
            continue
        if code.startswith("--", position):
            return "a comment (--); write a note as a # line in the TOML file instead"
        if code.startswith(("[[", "[="), position):
            return "a long bracket ([[ or [=); write text in '...' or \"...\" quotes"
        name = _LUA_NAME_RE.match(code, position)
        if name:
            names.append(name.group())
            position = name.end()
            continue
        number = _LUA_NUMBER_RE.match(code, position)
        if number:
            after = code[number.end():number.end() + 1]
            if after and after not in _LUA_AFTER_NUMBER:
                hexadecimal = _LUA_HEX_RE.match(code, position)
                if hexadecimal:
                    return f"the hexadecimal number {hexadecimal.group()}; write the number in decimal"
                return (
                    f"the number {number.group()} directly followed by '{after}'; a number ends with a digit "
                    "and is followed by a space or an operator"
                )
            position = number.end()
            continue
        if character in "'\"":
            string = _LUA_STRING_RE.match(code, position)
            if not string:
                return "a string that does not end on its line"
            position = string.end()
            continue
        operator = next((operator for operator in _LUA_OPERATORS if code.startswith(operator, position)), None)
        if operator is None:
            return f"'{character}', which is not part of the accepted Lua"
        position += len(operator)
        if operator == "." and code[position:position + 1] in _LUA_DIGITS:
            return "a number that starts with a dot; write 0.5 rather than .5"
    return names


def _lua_op_problem(op: str, where: str) -> str | None:
    """Why the vcfanno op ``op`` (at ``where`` in the configuration) may not run, or None."""
    text = op.lstrip()
    if text[:4].casefold() != "lua:":
        return None
    names = _lua_subset_names(text[4:])
    if isinstance(names, str):
        return f"vcfanno_config {where}: the lua expression holds {names}; {_LUA_SUBSET}"
    refused = sorted(set(names) & _LUA_REFUSED_NAMES)
    if refused:
        return (
            f"vcfanno_config {where}: the lua expression may not use {', '.join(refused)}, which reach the "
            "system, files, other code or the global table; compute with the annotation's values and the "
            "string, table and math functions only"
        )
    return None


def _config_strings(value: Any, path: tuple[str | int, ...]) -> Iterable[tuple[tuple[str | int, ...], str]]:
    """Every string in the parsed TOML ``value``, with the keys and list positions that lead to it."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            yield from _config_strings(item, (*path, key))
    elif isinstance(value, list):
        for number, item in enumerate(value):
            yield from _config_strings(item, (*path, number))


def _config_where(path: tuple[str | int, ...]) -> str:
    """``path`` as the configuration shows it, e.g. '[[annotation]] 2 ops' for the ops of the second block."""
    head, rest = str(path[0]), path[1:]
    if rest and isinstance(rest[0], int):
        head, rest = f"[[{head}]] {rest[0] + 1}", rest[1:]
    keys = ".".join(part for part in rest if isinstance(part, str))
    return f"{head} {keys}" if keys else head


def _lua_problem(payload: Mapping[str, Any]) -> str | None:
    """Why a 'lua:' op anywhere in the vcfanno configuration ``payload`` may not run, or None.

    Every string at any depth is checked, whatever key holds it: vcfanno matches
    keys to its settings without regard to case, so the key does not tell
    whether vcfanno reads the string as an op.
    """
    for path, text in _config_strings(payload, ()):
        problem = _lua_op_problem(text, _config_where(path))
        if problem is not None:
            return problem
    return None


def _uncased_key(value: Any, path: tuple[str, ...] = ()) -> str | None:
    """The first key at any depth of the parsed TOML ``value`` not written in lowercase, as a dotted path, or None."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key != key.casefold():
                return ".".join((*path, key))
            found = _uncased_key(item, (*path, key))
            if found is not None:
                return found
    elif isinstance(value, list):
        for item in value:
            found = _uncased_key(item, path)
            if found is not None:
                return found
    return None


# vcfanno's configuration (Config in its shared/shared.go) has three top-level
# settings: the annotation and postannotation blocks, and base, a folder its
# Sources() puts in front of every annotation file that is not found as written.
# The node stages the annotation files itself and checks their names, so base is
# refused rather than trusted to be overridden by -base-path; any other top-level
# key is one vcfanno ignores and is refused so that what the check reads is what
# vcfanno reads.
_VCFANNO_TOP_LEVEL_KEYS = ("annotation", "postannotation")
_LUA_FILE = "functions.lua"


def _top_level_problem(payload: Mapping[str, Any]) -> str | None:
    """Why a top-level key of the vcfanno configuration ``payload`` may not be there, or None."""
    for key in payload:
        if key == "base":
            return (
                "vcfanno_config key 'base' is not accepted: it puts a folder in front of every annotation file, "
                "and this node stages the annotation files itself; remove base and name each file by its basename"
            )
        if key not in _VCFANNO_TOP_LEVEL_KEYS:
            return (
                f"vcfanno_config top-level key {key!r} is not one vcfanno reads; a configuration holds only "
                "[[annotation]] and [[postannotation]] blocks"
            )
    return None


def _has_lua_op(config_path: str) -> bool:
    """Whether the vcfanno configuration holds a 'lua:' op, which vcfanno runs only with -lua."""
    payload = tomllib.loads(Path(config_path).read_text(encoding="utf-8"))
    return any(text.startswith("lua:") for _, text in _config_strings(payload, ()))


def _index_suffix(annotation: Path, index: Path) -> str | None:
    for suffix in (".csi", ".tbi"):
        if index.name == f"{annotation.name}{suffix}":
            return suffix
    return None


def _safe_output_stem(value: str, default: str) -> str:
    stem = "_".join(str(value or "").strip().split())
    stem = "".join(char if char.isalnum() or char in "._-" else "_" for char in stem)
    stem = stem.strip("._-")
    return stem or default


def _split_annotation_files(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [part.strip() for part in re.split(r"[\n,]+", str(value)) if part.strip()]


def _split_annotation_lines(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [line.strip() for line in str(value).splitlines() if line.strip()]


@attach_evidence
class AnnotateVCFNode(CommandNode):
    """Annotate with either vcfanno 0.3.9 or BCFtools 1.24."""

    NODE_ID = "annotate_vcf"
    DISPLAY_NAME = "Annotate VCF"
    CATEGORY = "annotation"
    DESCRIPTION = (
        "Annotate VCF records with gene names, consequences, and frequencies from multiple sources."
    )
    SEARCH_ALIASES = [
        "annotate vcf",
        "variant annotation",
        "multi-source annotation",
        "vcfanno",
        "bcftools annotate",
        "roadmap",
    ]
    FILES_IN_TEXT = {"header_lines": "lines"}
    RETURN_TYPES = ("VCF_GZ", "VCF_INDEX")
    RETURN_NAMES = ("annotated_vcf", "annotated_vcf_index")
    REQUIRED_EXECUTABLES = ["vcfanno", "bcftools"]
    REQUIRED_CONDA_PACKAGES = ["vcfanno", "bcftools", "htslib"]
    DOCUMENTATION_URL = "https://github.com/brentp/vcfanno"
    SHELL = True
    SECONDARY_SOURCE_URL = "https://github.com/samtools/bcftools/tree/fb9f0f783e0f67d734f6fa7fe4df9d230522f196"
    SECONDARY_GIT_COMMIT = "fb9f0f783e0f67d734f6fa7fe4df9d230522f196"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "vcf": ("VCF_GZ", {"description": "Input bgzipped VCF"}),
                "annotation_files": (
                    "FILE_LIST",
                    {"multiple": True, "description": "Ordered bgzip-compressed annotation sources"},
                ),
                "annotation_indexes": (
                    "FILE_LIST",
                    {
                        "multiple": True,
                        "description": "One matching .tbi or .csi per annotation source",
                    },
                ),
            },
            "optional": {
                "mode": (
                    "STRING",
                    {
                        "default": "vcfanno",
                        "options": ["vcfanno", "bcftools"],
                        "description": "Annotation backend",
                    },
                ),
                "vcfanno_config": (
                    "FILE",
                    {"default": "", "description": "vcfanno TOML configuration"},
                ),
                "columns": (
                    "STRING",
                    {
                        "default": "",
                        "description": (
                            "Newline-separated bcftools column specs matching annotation_files, "
                            "e.g. CHROM,FROM,TO,GENE"
                        ),
                    },
                ),
                "header_lines": (
                    "STRING",
                    {
                        "default": "",
                        "description": (
                            "Newline-separated bcftools header files matching annotation_files; "
                            "use '-' to skip a source"
                        ),
                    },
                ),
                "output_name": (
                    "STRING",
                    {"default": "", "description": "Optional output filename stem"},
                ),
                "threads": ("INT", {"default": 4, "min": 0, "max": 64}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def _paired_sources(cls, inputs: dict[str, Any]) -> tuple[list[str], list[str]] | str:
        files = _path_values(inputs.get("annotation_files"), key="annotation_files")
        if isinstance(files, str):
            return files
        indexes = _path_values(inputs.get("annotation_indexes"), key="annotation_indexes")
        if isinstance(indexes, str):
            return indexes
        if not files:
            return "annotation_files must contain at least one path"
        if len(indexes) != len(files):
            return "annotation_indexes must contain one index for each annotation_files value"

        basenames = [Path(path).name for path in files]
        if len(set(basenames)) != len(basenames):
            return "annotation_files must have unique basenames for deterministic staging"
        for annotation_value, index_value in zip(files, indexes, strict=True):
            annotation = Path(annotation_value)
            index = Path(index_value)
            if _index_suffix(annotation, index) is None:
                return (
                    "Each annotation index basename must equal its annotation basename "
                    "followed by .tbi or .csi"
                )
        return files, indexes

    @classmethod
    def _validate_vcfanno_config(cls, config_path: str, annotation_files: list[str]) -> bool | str:
        config = Path(config_path)
        if not config.is_file():
            return f"vcfanno_config does not exist: {config}"
        try:
            payload = tomllib.loads(config.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
            return f"vcfanno_config is not valid TOML: {exc}"

        # vcfanno's TOML reader (BurntSushi/toml) matches keys to its settings without regard
        # to case, so an [[ANNOTATION]] block, a File key or a Base key would be read like the
        # lowercase ones checked here: every key must be written in lowercase.
        uncased = _uncased_key(payload)
        if uncased is not None:
            return (
                f"vcfanno_config key '{uncased}' must be written in lowercase; vcfanno reads keys "
                "without regard to case"
            )
        annotations = payload.get("annotation", [])
        if not isinstance(annotations, list) or not annotations:
            return "vcfanno_config must contain at least one [[annotation]] block"
        configured_files: list[str] = []
        for annotation in annotations:
            if not isinstance(annotation, dict) or not str(annotation.get("file", "")).strip():
                return "Every vcfanno [[annotation]] block must declare file"
            configured = str(annotation["file"]).strip()
            if Path(configured).name != configured:
                return "vcfanno_config annotation files must use staged basenames without directories"
            configured_files.append(configured)

        expected = {Path(path).name for path in annotation_files}
        if set(configured_files) != expected:
            return "vcfanno_config annotation basenames must exactly match annotation_files"
        return _lua_problem(payload) or _top_level_problem(payload) or True

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        base_validation = super().VALIDATE_INPUTS(inputs)
        if base_validation is not True:
            return base_validation

        mode = str(inputs.get("mode", "vcfanno") or "vcfanno").lower()
        if mode not in {"vcfanno", "bcftools"}:
            return f"Unsupported annotation mode: {mode}"
        if mode == "vcfanno":
            config = str(inputs.get("vcfanno_config", "") or "").strip()
            if not config:
                return "vcfanno_config is required in vcfanno mode"
        else:
            annotation_files = _split_annotation_files(inputs.get("annotation_files"))
            columns = _split_annotation_lines(inputs.get("columns"))
            header_lines = _split_annotation_lines(inputs.get("header_lines"))
            if not annotation_files:
                return "At least one annotation file is required in bcftools mode"
            if not columns:
                return "columns is required in bcftools mode"
            if len(columns) != len(annotation_files):
                return "columns must provide one newline-separated entry per bcftools annotation file"
            if header_lines and len(header_lines) != len(annotation_files):
                return (
                    "header_lines must provide one newline-separated entry per bcftools "
                    "annotation file, using '-' to skip a source"
                )

        paired = cls._paired_sources(inputs)
        if isinstance(paired, str):
            return paired
        if mode == "vcfanno":
            return cls._validate_vcfanno_config(config, paired[0])
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        validation = cls.VALIDATE_INPUTS(inputs)
        if validation is not True:
            raise ValueError(str(validation))

        output_vcf = cls._output_vcf_path(inputs, inputs.get("output", inputs.get("output_dir", ".")))
        mode = str(inputs.get("mode", "vcfanno") or "vcfanno").lower()
        threads = int(inputs.get("threads", 4) or 0)
        if mode == "vcfanno":
            source_dir = Path(str(inputs.get("output", inputs.get("output_dir", ".")))) / "annotation_sources"
            # vcfanno reads an annotation file found under its configured name in its
            # working folder before it puts -base-path in front (Sources() in its
            # shared/shared.go), and the configuration names the files by basename. In
            # the step folder a file of that name left there would be read instead of
            # the staged one, so vcfanno runs in the folder that holds only what
            # PREPARE_EXECUTION staged. The engine gives the other paths absolute.
            command = ["set", "-euo", "pipefail", "&&", "cd", str(source_dir), "&&", "vcfanno"]
            if threads > 0:
                command.extend(["-p", str(threads)])
            if _has_lua_op(str(inputs["vcfanno_config"])):
                command.extend(["-lua", str(source_dir / _LUA_FILE)])
            command.extend(
                [
                    "-base-path",
                    str(source_dir),
                    str(inputs["vcfanno_config"]),
                    str(inputs["vcf"]),
                    "|",
                    "bcftools",
                    "view",
                    "-Oz",
                    "-o",
                    str(output_vcf),
                    "&&",
                    "bcftools",
                    "index",
                    "-f",
                    "-t",
                    str(output_vcf),
                ]
            )
            return command
        return cls._render_bcftools_command(inputs, output_vcf, threads)

    @classmethod
    def _render_vcfanno_command(
        cls,
        inputs: dict[str, Any],
        output_vcf: Path,
        threads: int,
    ) -> list[str]:
        command = ["set", "-euo", "pipefail", "&&", "vcfanno"]
        if threads > 0:
            command.extend(["-p", str(threads)])
        command.extend(
            [
                str(inputs.get("vcfanno_config", "")),
                str(inputs.get("vcf", "")),
                "|",
                "bcftools",
                "view",
                "-Oz",
                "-o",
                str(output_vcf),
                "&&",
                "bcftools",
                "index",
                "-f",
                "-t",
                str(output_vcf),
            ]
        )
        return command

    @classmethod
    def _render_bcftools_command(
        cls,
        inputs: dict[str, Any],
        output_vcf: Path,
        threads: int,
    ) -> list[str]:
        annotation_files = _split_annotation_files(inputs.get("annotation_files"))
        columns = _split_annotation_lines(inputs.get("columns"))
        header_lines = _split_annotation_lines(inputs.get("header_lines"))
        command: list[str] = ["set", "-euo", "pipefail", "&&"]
        for index, annotation_file in enumerate(annotation_files):
            if index > 0:
                command.append("|")
            command.extend(["bcftools", "annotate", "-a", annotation_file])
            command.extend(["-c", columns[index]])
            if header_lines and header_lines[index] != "-":
                command.extend(["-h", header_lines[index]])
            if threads > 0:
                command.extend(["--threads", str(threads)])
            command.append("-Oz" if index == len(annotation_files) - 1 else "-Ou")
            if index == len(annotation_files) - 1:
                command.extend(["-o", str(output_vcf)])
            if index == 0:
                command.append(str(inputs.get("vcf", "")))
            else:
                command.append("-")
        command.extend(["&&", "bcftools", "index", "-f", "-t", str(output_vcf)])
        return command

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        output_vcf = cls._output_vcf_path(inputs, Path(output_dir) / cls.NODE_ID)
        output_index = Path(f"{output_vcf}.tbi")
        output_vcf.parent.mkdir(parents=True, exist_ok=True)
        return [output_vcf, output_index]

    @classmethod
    def _output_vcf_path(cls, inputs: dict[str, Any], output_dir: str | Path) -> Path:
        stem = _safe_output_stem(str(inputs.get("output_name", "") or ""), "annotated_vcf")
        return Path(output_dir) / f"{stem}.annotated.vcf.gz"

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        paired = cls._paired_sources(inputs)
        if isinstance(paired, str):
            raise ValueError(paired)
        files, indexes = paired
        source_dir = outputs[0].parent / "annotation_sources"
        staged_files: list[str] = []
        staged_indexes: list[str] = []
        for annotation_value, index_value in zip(files, indexes, strict=True):
            annotation = Path(annotation_value)
            index = Path(index_value)
            suffix = _index_suffix(annotation, index)
            if suffix is None:
                raise ValueError("Invalid annotation/index pair")
            staged_annotation = stage_file(annotation, source_dir / annotation.name)
            staged_index = stage_file(index, Path(f"{staged_annotation}{suffix}"))
            staged_files.append(str(staged_annotation))
            staged_indexes.append(str(staged_index))
        inputs["annotation_files"] = staged_files
        inputs["annotation_indexes"] = staged_indexes

        if str(inputs.get("mode", "vcfanno") or "vcfanno").lower() == "vcfanno":
            staged_config = stage_file(str(inputs["vcfanno_config"]), source_dir / "vcfanno.toml")
            inputs["vcfanno_config"] = str(staged_config)
            if _has_lua_op(str(staged_config)):
                # The ops are whole expressions, so the file defines no functions.
                (source_dir / _LUA_FILE).write_text("-- no custom functions\n", encoding="utf-8", newline="\n")
