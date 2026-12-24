"""A value marked as text (``ValueText``) builds the same path as the plain text.

``render_command`` gets every value as a ``ValueText``, a ``str`` whose own
``str()`` keeps the mark. The path code of Python 3.11 and 3.12 (and, for the
other system's paths, of 3.13) passes ``str(part)`` to ``sys.intern``, which
takes no subclass of ``str``. Python 3.13 splits its own system's paths in C, so
a fault here can stay hidden on one version and stop most tool nodes on another:
these tests compare with plain text on whatever Python runs them.
"""

from __future__ import annotations

import configparser
import copy
import csv
import fnmatch
import gzip
import hashlib
import io
import json
import os
import pickle
import re
import shlex
import shutil
import string
import subprocess
import sys
import textwrap
import unicodedata
import urllib.parse
from collections.abc import Callable
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import Any
from xml.etree import ElementTree
from xml.sax.saxutils import escape

import pytest

from bionodulo.nodes.command_node import ValueText, _shell_join, render_command_for_run

PATH_TEXTS = [
    "", ".", "..", "reads.fq", ".hidden", "sub/reads.tar.gz", "./reads.fq", "a/./b", "a//b/", "../up/x.fq", "~/x.fq",
    "my reads/sample 1.fq", "/data/reads/a.fastq.gz", "/", "//server/share/a.fq", "C:/data/a.fq", "C:a.fq", "C:\\data\\a.fq",
    "\\\\server\\share\\a.fq", "|", "a;b", "données/é.fq",
]

PATH_FORMS: dict[str, Callable[[Any, str], Any]] = {
    "str": lambda kind, v: str(kind(v)),
    "as_posix": lambda kind, v: kind(v).as_posix(),
    "name": lambda kind, v: kind(v).name,
    "stem": lambda kind, v: kind(v).stem,
    "suffix": lambda kind, v: kind(v).suffix,
    "suffixes": lambda kind, v: kind(v).suffixes,
    "parts": lambda kind, v: kind(v).parts,
    "anchor": lambda kind, v: kind(v).anchor,
    "parent": lambda kind, v: str(kind(v).parent),
    "with_suffix": lambda kind, v: str(kind(v).with_suffix(".bam")),
    "with_name": lambda kind, v: str(kind(v).with_name("x.bam")),
    "folder / value": lambda kind, v: str(kind("/out") / v),
    "value / name": lambda kind, v: str(kind(v) / "x.bam"),
    "value / path": lambda kind, v: str(v / kind("x.bam")),
    "two values": lambda kind, v: str(kind(v, v)),
    "joinpath": lambda kind, v: str(kind("/out").joinpath(v, v)),
    "path of a path": lambda kind, v: str(kind(kind(v)).parent / kind(v).name),
    "relative_to": lambda kind, v: str(kind(v).relative_to(v)),
    "is_relative_to": lambda kind, v: kind("/data/reads/x").is_relative_to(v),
    "is_absolute": lambda kind, v: kind(v).is_absolute(),
    # A drive may keep the mark where the split of the path is Python code: compared as text only.
    "drive and root": lambda kind, v: [part + "" for part in (kind(v).drive, kind(v).root)],
    "equal and same hash": lambda kind, v: (kind(v) == kind(str.__str__(v)), hash(kind(v)) == hash(kind(str.__str__(v)))),
    "suffix from a value": lambda kind, v: str(kind("/out/x.txt").with_suffix(v)),
}


def _outcome(make: Callable[[], Any]) -> Any:
    try:
        return make()
    except Exception as exc:  # noqa: BLE001 - the same refusal for plain and marked text is the point
        return type(exc), str(exc)


def _types(value: Any) -> Any:
    return [_types(item) for item in value] if isinstance(value, (list, tuple)) else type(value)


@pytest.mark.parametrize("form", PATH_FORMS.values(), ids=PATH_FORMS.keys())
@pytest.mark.parametrize("kind", [Path, PurePosixPath, PureWindowsPath])
def test_a_marked_value_builds_the_same_path_as_plain_text(kind: type[PurePath], form: Callable[[Any, str], Any]) -> None:
    for text in PATH_TEXTS:
        plain = _outcome(lambda: form(kind, text))
        marked = _outcome(lambda: form(kind, ValueText(text)))
        assert marked == plain, text
        # What a path hands out is plain text, not a value.
        assert _types(marked) == _types(plain), text


def test_only_path_code_gets_plain_text() -> None:
    value = ValueText("|")
    assert type(PurePosixPath(value).name) is str
    for kept in (str(value), f"{value}", f"{value!s}", next(map(str, [value]))):
        assert type(kept) is ValueText
        assert _shell_join(["cut", "-d", kept]) == "cut -d '|'"


def _csv_row(text: Any) -> str:
    out = io.StringIO()
    csv.writer(out).writerow([text, "b"])
    csv.DictWriter(out, [text]).writerow({text: text})
    return out.getvalue()


def _ini(text: Any) -> str:
    parser = configparser.ConfigParser(interpolation=None)
    parser["step"] = {"value": text}
    out = io.StringIO()
    parser.write(out)
    return out.getvalue()


def _xml(text: Any) -> bytes:
    element = ElementTree.Element("step", {"name": text})
    element.text = text
    return ElementTree.tostring(element) + escape(text).encode()


STANDARD_LIBRARY: dict[str, Callable[[Any], Any]] = {
    "os.path": lambda v: [
        os.path.join("/out", v), os.path.join(v, "x"), os.path.basename(v), os.path.dirname(v), os.path.splitext(v),
        os.path.normpath(v), os.path.abspath(v), os.path.expanduser(v), os.path.isabs(v), os.path.exists(v),
        os.path.relpath(v, "."), os.path.commonpath([v, v]), os.fspath(v),
    ],
    "json": lambda v: [json.dumps({v: [v]}), json.dumps({v: v}, indent=1, sort_keys=True), json.loads(json.dumps(v))],
    "shlex": lambda v: [shlex.quote(v), shlex.split(v), shlex.join([v, v])],
    "re": lambda v: [
        re.sub(r"\W", "_", v), re.split(r"\s", v), re.escape(v), re.search(re.escape(v), "x" + v).group(0),
        re.compile("(" + re.escape(v) + ")").sub(lambda match: match[1], v),
    ],
    "csv": _csv_row,
    "configparser": _ini,
    "urllib.parse": lambda v: [
        urllib.parse.quote(v), urllib.parse.urlencode({v: v}), urllib.parse.urlsplit(v).path, urllib.parse.urljoin("https://x/y", v),
    ],
    "string.Template": lambda v: [string.Template("a $x").substitute(x=v), string.Template(v).safe_substitute(x="1")],
    "pickle and copy": lambda v: [pickle.loads(pickle.dumps(v)), copy.deepcopy([v]), copy.copy(v)],
    "subprocess": lambda v: subprocess.list2cmdline([v, v]),
    "xml": _xml,
    "gzip, hashlib, unicodedata": lambda v: [
        gzip.decompress(gzip.compress(v.encode())), hashlib.sha256(v.encode()).hexdigest(), unicodedata.normalize("NFC", v),
    ],
    "fnmatch, textwrap, shutil": lambda v: [fnmatch.fnmatch(v, v), textwrap.dedent(v), textwrap.indent(v, " "), shutil.which(v)],
}


@pytest.mark.parametrize("use", STANDARD_LIBRARY.values(), ids=STANDARD_LIBRARY.keys())
def test_the_standard_library_reads_a_marked_value_as_plain_text(use: Callable[[Any], Any]) -> None:
    for text in ("reads.fq", "/data/my reads/a.fq", "a,b;c", "it's $x", "|", "2>x", "é"):
        assert _outcome(lambda: use(ValueText(text))) == _outcome(lambda: use(text)), text


def test_a_program_gets_a_marked_argument_as_plain_text() -> None:
    script = "import sys; print(ascii(sys.argv[1:]))"
    done = subprocess.run([sys.executable, "-c", script, ValueText("a b|c")], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "['a b|c']"


# A file name for each kind of file, so that a node's check of an extension passes.
_SUFFIXES = {
    "BAM": ".bam", "SAM": ".sam", "CRAM": ".cram", "VCF": ".vcf.gz", "BCF": ".bcf", "FASTA": ".fasta", "FASTQ": ".fastq.gz",
    "BED": ".bed", "GFF": ".gff3", "GTF": ".gtf", "TSV": ".tsv", "CSV": ".csv", "JSON": ".json", "GFA": ".gfa",
    "NEWICK": ".nwk", "TXT": ".txt", "H5AD": ".h5ad", "PDB": ".pdb",
}


def _made_up_value(name: str, spec: Any) -> Any:
    kind, options = spec, {}
    if isinstance(spec, (list, tuple)) and spec:
        kind = spec[0]
        options = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    if isinstance(kind, (list, tuple)):
        return options.get("default", kind[0] if kind else "")
    if kind == "INT":
        return options.get("default", max(1, int(options.get("min", 1) or 1)))
    if kind == "FLOAT":
        return options.get("default", 1.0)
    if kind == "BOOLEAN":
        return bool(options.get("default", False))
    if kind == "STRING":
        return options.get("default") or "sampleA"
    first = str(kind).split("|")[0].strip().upper()
    if first.startswith("LIST"):
        return [f"/data/{name}_1.txt", f"/data/{name}_2.txt"]
    return f"/data/{name}{_SUFFIXES.get(first, '.dat')}"


# The random part of a folder a node makes with tempfile.mkdtemp while it renders.
_RANDOM_NAME = re.compile(r"-[a-z0-9_]{8}(?=[/\\])")


@pytest.mark.parametrize("sections", [("required",), ("required", "optional")], ids=["required inputs", "every input"])
def test_every_builtin_command_renders_the_same_with_marked_values(
    builtin_registry: Any, tmp_path: Path, sections: tuple[str, ...]
) -> None:
    """No node's own code, and nothing it calls, may trip over the mark: not a TypeError, not another command."""
    rendered = 0
    differences: dict[str, tuple[Any, Any]] = {}
    for node_id, node_class in sorted(builtin_registry.all().items()):
        if not hasattr(node_class, "render_command"):
            continue
        declared = node_class.INPUT_TYPES() or {}
        output = tmp_path / node_id
        # Two ids differ only in case, which is one folder on Windows and macOS.
        output.mkdir(exist_ok=True)
        inputs = {
            name: _made_up_value(name, spec) for section in sections for name, spec in (declared.get(section) or {}).items()
        }
        inputs |= {"output": str(output), "output_dir": str(output)}

        def plain() -> Any:
            command = node_class.render_command(dict(inputs))
            return _shell_join(command) if isinstance(command, list) and getattr(node_class, "SHELL", False) else command

        outcomes = [_outcome(plain), _outcome(lambda: render_command_for_run(node_class, dict(inputs))[0])]
        rendered += not isinstance(outcomes[0], tuple)
        expected, marked = (_RANDOM_NAME.sub("-RANDOM", str(outcome)) for outcome in outcomes)
        if marked != expected:
            differences[node_id] = (expected[:300], marked[:300])
    assert not differences, f"{len(differences)} nodes: {dict(list(differences.items())[:5])}"
    assert rendered > 900
