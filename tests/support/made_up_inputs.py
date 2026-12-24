"""Made-up inputs for a node of the library, so that one test can ask something of every node.

Nothing here starts a program or opens a connection. The files are real and
small, but only as real as a check of their name, their kind and the files
beside them needs: a node that reads what is in them may still refuse.
"""

from __future__ import annotations

import gzip
import re
import struct
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from bionodulo.execution.engine.inputs import with_defaults, without_empty_numbers
from bionodulo.execution.engine.node_policy import declared_hidden_inputs

# The random part of a folder a node makes with tempfile.mkdtemp while it renders its command.
RANDOM_NAME = re.compile(r"-[a-z0-9_]{8}(?=[/\\])")

# A file name for each kind of file, so that a node's check of an extension passes.
SUFFIXES = {
    "BAM": ".bam", "SAM": ".sam", "CRAM": ".cram", "VCF": ".vcf.gz", "BCF": ".bcf", "FASTA": ".fasta", "FASTQ": ".fastq.gz",
    "BED": ".bed", "GFF": ".gff3", "GTF": ".gtf", "TSV": ".tsv", "CSV": ".csv", "JSON": ".json", "GFA": ".gfa",
    "NEWICK": ".nwk", "TXT": ".txt", "H5AD": ".h5ad", "PDB": ".pdb",
}
# The kinds only a real file is made for. The fictional paths of made_up_value keep the table above.
_FILE_SUFFIXES = SUFFIXES | {
    "VCF_GZ": ".vcf.gz", "GFF3": ".gff3", "GFF_GTF": ".gtf", "BEDGRAPH": ".bedgraph", "BIGWIG": ".bw", "LOOM": ".loom",
    "YAML": ".yaml", "HMM": ".hmm", "PAF": ".paf", "TGZ": ".tar.gz", "ODGI": ".og", "HAL": ".hal", "GBZ": ".gbz",
    "ALIGNMENT": ".fasta", "ASSEMBLY": ".fasta", "CONTIGS": ".fasta", "PHYLOGENY_TREE": ".nwk", "IMAGE": ".png",
}
_PLAIN = {"INT", "FLOAT", "BOOLEAN", "STRING", "STRING_LIST", "FLOAT_LIST", "LIST", "TEXT", "ANY", "*"}
# An input of one of these kinds names the file a tool looks for beside another input's file.
_COMPANIONS = {
    "BAI": (".bam", ".cram"), "VCF_INDEX": (".vcf.gz", ".bcf"), "FASTA_INDEX": (".fasta",),
    "SEQUENCE_DICTIONARY": (".fasta",),
}


def declared_inputs(node_class: Any) -> Iterator[tuple[str, str, Any, dict[str, Any]]]:
    """Section, name, type and options of every input a person can set."""
    declared = node_class.INPUT_TYPES() or {}
    for section in ("required", "optional"):
        for name, spec in (declared.get(section) or {}).items():
            yield section, name, *_kind_and_options(spec)


def _kind_and_options(spec: Any) -> tuple[Any, dict[str, Any]]:
    if isinstance(spec, (list, tuple)) and spec:
        return spec[0], spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    return spec, {}


def made_up_value(name: str, spec: Any) -> Any:
    """A value of the declared type; a file is only a path, and nothing is at it."""
    kind, options = _kind_and_options(spec)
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
    return f"/data/{name}{SUFFIXES.get(first, '.dat')}"


_BGZF_END = bytes.fromhex("1f8b08040000000000ff0600424302001b0003000000000000000000")


def _bgzip(data: bytes) -> bytes:
    """One bgzip block and the empty block that ends such a file, as samtools and tabix want it."""
    packer = zlib.compressobj(wbits=-15)
    packed = packer.compress(data) + packer.flush()
    head = bytes.fromhex("1f8b08040000000000ff060042430200") + struct.pack("<H", len(packed) + 25)
    return head + packed + struct.pack("<II", zlib.crc32(data), len(data)) + _BGZF_END


_VCF = (
    b"##fileformat=VCFv4.2\n##contig=<ID=chr1,length=1000>\n"
    b"#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\nchr1\t10\t.\tA\tG\t50\tPASS\t.\n"
)
_FASTA = b">chr1\n" + b"ACGTTGCAAC" * 12 + b"\n"
_FASTQ = b"@read1\nACGTACGTAC\n+\nIIIIIIIIII\n@read2\nTTGGCCAATT\n+\nHHHHHHHHHH\n"
_SAM = b"@HD\tVN:1.6\tSO:coordinate\n@SQ\tSN:chr1\tLN:1000\n"
# Magic, text, and no reference sequences: a BAM without a read.
_BAM = _bgzip(b"BAM\x01" + struct.pack("<I", len(_SAM)) + _SAM + struct.pack("<I", 0))
_GTF = b'chr1\tmade\texon\t1\t90\t.\t+\t.\tgene_id "g1"; transcript_id "t1";\n'
_CONTENT = {
    ".bam": _BAM, ".sam": _SAM, ".vcf": _VCF, ".vcf.gz": _bgzip(_VCF), ".fasta": _FASTA, ".fa": _FASTA, ".fastq": _FASTQ,
    ".fastq.gz": gzip.compress(_FASTQ, mtime=0), ".fasta.gz": _bgzip(_FASTA), ".bed": b"chr1\t1\t90\tr1\t0\t+\n",
    ".bed.gz": _bgzip(b"chr1\t1\t90\tr1\t0\t+\n"), ".gtf": _GTF, ".gff3": b"##gff-version 3\n" + _GTF.replace(b"_id ", b"_id="),
    ".json": b"{}\n", ".csv": b"name,a,b\ng1,1,2\ng2,3,4\n", ".nwk": b"(a:1,b:2);\n",
    ".gfa": b"H\tVN:Z:1.0\nS\ts1\tACGT\n",
}
_TABLE = b"name\ta\tb\ng1\t1\t2\ng2\t3\t4\n"
# What tools and nodes look for beside a file: by suffix, the endings of its companions; "^" replaces the suffix.
_BESIDE = {
    ".bam": (".bai", ".csi", "^.bai"), ".cram": (".crai",), ".vcf.gz": (".tbi", ".csi"), ".bcf": (".csi",),
    ".fasta": (".fai", "^.dict"), ".fa": (".fai", "^.dict"), ".bed.gz": (".tbi",),
}


def _suffix(name: str) -> str:
    """``.fastq.gz`` of ``a.fastq.gz``, ``.bam`` of ``a.b.bam``."""
    parts = name.split(".")
    return "." + ".".join(parts[-2:] if len(parts) > 2 and parts[-1] == "gz" else parts[-1:])


def made_up_file(folder: Path, name: str) -> str:
    """The path of a small file called *name* below *folder*, with the files a tool wants beside it.

    A *name* that ends in ``/`` is a folder with one file in it.
    """
    path = folder / name
    if name.endswith("/"):
        path.mkdir(parents=True, exist_ok=True)
        (path / "file.txt").write_bytes(_TABLE)
    elif not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_CONTENT.get(_suffix(name), _TABLE))
        for ending in _BESIDE.get(_suffix(name), ()):
            _beside(path, ending).write_bytes(b"made up\n")
    return path.as_posix()


def _beside(path: Path, ending: str) -> Path:
    stem = path.name.removesuffix(_suffix(path.name)) if ending.startswith("^") else path.name
    return path.with_name(stem + ending.removeprefix("^"))


def _takes_several(kind: Any, options: dict[str, Any]) -> bool:
    return options.get("multiple") is True or (isinstance(kind, str) and kind.endswith("_LIST"))


def _is_choice(kind: Any) -> bool:
    """Whether a type is itself the options a person chooses from; a tuple of type names is a union of types."""
    return isinstance(kind, list) or (isinstance(kind, tuple) and any(name != str(name).upper() for name in kind))


def _file_kind(kind: Any) -> str | None:
    """The first kind of file an input takes, or None when it takes no file: ``("VCF", "BCF")`` and ``SAM,BAM`` are unions."""
    if _is_choice(kind):
        return None
    if isinstance(kind, tuple):
        kind = kind[0] if kind else "ANY"
    if kind in _PLAIN or not isinstance(kind, str):
        return None
    return kind.replace(",", "|").split("|")[0].strip().upper().removesuffix("_LIST")


def _made_up_input(folder: Path, name: str, kind: Any, options: dict[str, Any], inputs: dict[str, Any]) -> Any:
    """A value for one input; *inputs* are those made before it, whose companions an index input names."""
    several = _takes_several(kind, options)
    file_kind = _file_kind(kind)
    if file_kind is None:
        offered = _options(kind, options)
        if options.get("default") not in (None, ""):
            return options["default"]
        if offered:
            return offered[:1] if several else offered[0]
        value = 1 if kind == "FLOAT_LIST" else made_up_value(name, (str(kind).removesuffix("_LIST"), options))
        return [value] if several else value
    if file_kind in _COMPANIONS:
        paths = _companions(file_kind, name, inputs)
        if paths:
            return paths if several else paths[0]
    ending = "/" if "DIR" in file_kind else _FILE_SUFFIXES.get(file_kind, ".dat")
    if several:
        return [made_up_file(folder, f"{name}_{number}{ending}") for number in (1, 2)]
    return made_up_file(folder, name + ending)


def _companions(file_kind: str, name: str, inputs: dict[str, Any]) -> list[str]:
    """The index files beside the input an index input belongs to: ``bam_index`` to ``bam``, else to the first that has one."""
    fitting = {
        other: [path for path in (value if isinstance(value, list) else [value]) if str(path).endswith(_COMPANIONS[file_kind])]
        for other, value in inputs.items()
    }
    fitting = {other: paths for other, paths in fitting.items() if paths}
    if not fitting:
        return []
    stem = name.removesuffix("es").removesuffix("_index").removesuffix("_bai").rstrip("s")
    owner = next((other for other in fitting if other.startswith(stem)), next(iter(fitting)))
    ending = 1 if file_kind == "SEQUENCE_DICTIONARY" else 0
    return [_beside(Path(path), _BESIDE[_suffix(Path(path).name)][ending]).as_posix() for path in fitting[owner]]


def _options(kind: Any, options: dict[str, Any]) -> list[Any]:
    """What a choice offers; empty for an input that is no choice."""
    offered = options.get("options") or options.get("choices") or (kind if _is_choice(kind) else ())
    return [item.get("value") if isinstance(item, dict) else item for item in offered]


def made_up_inputs(node_class: Any, folder: Path, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """A value for every required input of *node_class*, then *extra*.

    *extra* holds the few inputs a node needs besides. ``"@"`` in it stands
    for the file the input's declared type asks for, ``"@name"`` for a
    made-up file of that name below *folder*, and ``{"@name/": [...]}`` for a
    folder that holds files of the listed names.
    """
    inputs: dict[str, Any] = {}
    late: list[tuple[str, Any, dict[str, Any]]] = []
    declared = {name: (kind, options) for _section, name, kind, options in declared_inputs(node_class)}
    for section, name, kind, options in declared_inputs(node_class):
        if section != "required" or name in (extra or {}):
            continue
        if _file_kind(kind) in _COMPANIONS:
            late.append((name, kind, options))
        else:
            inputs[name] = _made_up_input(folder, name, kind, options, inputs)

    def made(name: str, value: Any) -> Any:
        if value == "@":
            return _made_up_input(folder, name, *declared[name], inputs)
        if isinstance(value, str) and value.startswith("@"):
            return made_up_file(folder, value[1:])
        if isinstance(value, list):
            return [made(name, item) for item in value]
        if isinstance(value, dict) and (own := next(iter(value), "")).startswith("@"):
            for file in value[own]:
                made_up_file(folder / own[1:], file)
            return (folder / own[1:]).as_posix()
        if isinstance(value, dict):
            return {key: made(name, item) for key, item in value.items()}
        return value

    for name, value in (extra or {}).items():
        inputs[name] = made(name, value)
    for name, kind, options in late:
        inputs[name] = _made_up_input(folder, name, kind, options, inputs)
    return inputs


def as_the_engine_gives_them(node_class: Any, inputs: dict[str, Any]) -> dict[str, Any]:
    """What ``run`` gets when a person set *inputs* and nothing else.

    Without the raising of ``threads`` to the cores of the machine, so that
    the result is the same on every machine.
    """
    given = with_defaults({"type": node_class.NODE_ID}, inputs, node_class)
    hidden = declared_hidden_inputs(node_class)
    return without_empty_numbers(
        node_class, {name: value for name, value in given.items() if not name.startswith("_") or name in hidden}
    )


def choices(node_class: Any, inputs: dict[str, Any], folder: Path) -> Iterator[tuple[str, dict[str, Any]]]:
    """*inputs* as they are, and with each setting changed: a label and the inputs of every variation.

    Each switch turned round, each option of a choice, each single one, all
    and none of a choice of several, each empty optional file filled; then
    "everything on" (all switches, all of a choice of several, all files),
    and each of those changes on top of it.
    """
    single: list[tuple[str, dict[str, Any]]] = []
    everything: dict[str, Any] = {}
    for _section, name, kind, options in declared_inputs(node_class):
        offered = _options(kind, options)
        if kind == "BOOLEAN":
            single += [(f"{name}={value}", {name: value}) for value in (True, False)]
            everything[name] = True
        elif offered and _takes_several(kind, options):
            single += [(f"{name}={value}", {name: value}) for value in ([], *([item] for item in offered), offered)]
            everything[name] = offered
        elif offered:
            single += [(f"{name}={value}", {name: value}) for value in offered]
        elif _file_kind(kind) is not None and not inputs.get(name):
            filled = {name: _made_up_input(folder, name, kind, options, inputs | everything)}
            single.append((f"{name} filled", filled))
            everything |= filled
    yield "the defaults", dict(inputs)
    for label, change in single:
        if inputs.get(name := next(iter(change))) != change[name]:
            yield label, inputs | change
    if everything:
        full = inputs | everything
        yield "everything on", dict(full)
        for label, change in single:
            if full.get(name := next(iter(change))) != change[name]:
                yield f"everything on, {label}", full | change


class WritesWhatIsPlanned:
    """Stands in for the context of a step: no tool is started, and each file the step plans is written.

    Whatever command the node hands over, the files are those of ``PLAN_OUTPUTS`` for *inputs*, and the ones that
    take what the tool prints.
    """

    def __init__(self, node_class: Any, inputs: dict[str, Any], node_dir: Path) -> None:
        self.node_class, self.params, self.node_dir = node_class, inputs, node_dir
        self.node_id = self.run_id = "made_up"
        self.workspace_dir = node_dir
        self.env_prefix: list[str] = []
        self.run_metadata: dict[str, Any] = {}

    async def run_command(self, _cmd: Any, **kwargs: Any) -> dict[str, Any]:
        printed = [Path(kwargs[name]) for name in ("stdout_path", "stderr_path") if kwargs.get(name)]
        planned = [*map(Path, self.node_class.PLAN_OUTPUTS(dict(self.params), self.node_dir)), *printed]
        folders = {parent for path in planned for parent in path.parents}
        for path in planned:
            (path if path in folders else path.parent).mkdir(parents=True, exist_ok=True)
            if not path.exists():
                path.write_text("made up\n", encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    def log(self, *_args: Any, **_kwargs: Any) -> None:
        """Nobody reads it here."""

    emit = register_preview = log
