"""Stand-ins for the shared store of genome indexes: the seven steps that use it, their tools, the bucket and tar.

What a tool here says and writes follows its source, as far as the steps look
at it. None of the seven real tools runs in these tests.
"""

from __future__ import annotations

import json
import struct
import tarfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.execution.subprocess_runner import CommandExecutionError
from bionodulo.nodes.builtin.alignment_family.bowtie2_build import Bowtie2BuildNode
from bionodulo.nodes.builtin.alignment_family.hisat2_build import HISAT2BuildNode
from bionodulo.nodes.builtin.alignment_family.index import BWAIndexNode
from bionodulo.nodes.builtin.alignment_family.star_index import STARIndexNode
from bionodulo.nodes.builtin.rna_seq_family.kallisto_adapter import KallistoIndexNode
from bionodulo.nodes.builtin.rna_seq_family.salmon_adapter import SalmonIndexNode
from bionodulo.nodes.builtin.single_cell_spatial_family.cellranger_mkref import CellRangerMkrefNode
from bionodulo.nodes.command_node import CommandNode

GENOME = b">chr1\n" + b"ACGTTGCAAC\n" * 40
GENES = b"chr1\tmade\texon\t1\t90\t.\t+\t.\tgene_id \"g1\";\n" * 4


# --- what the tools write -----------------------------------------------------


def _star_genome(command: list[str], size: int) -> dict[str, str]:
    """The text files of a STAR genome whose Genome and SA have *size* bytes (genomeParametersWrite.cpp)."""
    fasta, gtf = command[command.index("--genomeFastaFiles") + 1], command[command.index("--sjdbGTFfile") + 1]
    return {
        "genomeParameters.txt": (
            f"### {'   '.join(command)}\n### GstrandBit 32\nversionGenome\t2.7.4a\ngenomeType\tFull\n"
            f"genomeFastaFiles\t{fasta} \ngenomeSAindexNbases\t14\ngenomeChrBinNbits\t18\ngenomeSAsparseD\t1\n"
            f"genomeTransformType\tNone\ngenomeTransformVCF\t-\nsjdbOverhang\t100\nsjdbFileChrStartEnd\t- \n"
            f"sjdbGTFfile\t{gtf}\nsjdbGTFchrPrefix\t-\nsjdbGTFfeatureExon\texon\n"
            f"sjdbGTFtagExonParentTranscript\ttranscript_id\nsjdbGTFtagExonParentGene\tgene_id\n"
            f"sjdbInsertSave\tBasic\ngenomeFileSizes\t{size} {size}\n"
        ),
        "chrName.txt": "chr1\n", "chrLength.txt": "400\n", "chrStart.txt": "0\n262144\n", "chrNameLength.txt": "chr1\t400\n",
        "exonGeTrInfo.tab": "1\n0\t89\t1\t0\t0\n", "exonInfo.tab": "1\n0\t89\t0\n", "geneInfo.tab": "1\ng1\t\t\n",
        "transcriptInfo.tab": "1\nt1\t0\t89\t89\t1\t1\t0\t0\n",
        # An annotation without an intron, as in bacteria: no junction to list.
        "sjdbInfo.txt": "0\t100\n", "sjdbList.out.tab": "", "sjdbList.fromGTF.out.tab": "",
    }


def _star_index(command: list[str], _node_out: Path, size: int) -> dict[str, str]:
    genome_dir = command[command.index("--genomeDir") + 1]
    log = f"STAR version=2.7.11b\n##### Command Line:\n{' '.join(command)}\nWriting to {genome_dir}/SA\n"
    return {f"index/{name}": text for name, text in {**_star_genome(command, size), "Log.out": log}.items()}


def _cell_ranger_reference(command: list[str], node_out: Path, size: int) -> dict[str, str]:
    """Cell Ranger copies its two files into the folder of a pipeline stage and starts STAR on the copies there."""
    stage = f"{node_out}/mkref_custom_ref/MAKE_REFERENCE/fork0/files/reference"
    star = [
        "/opt/cellranger-9.0.1/lib/bin/STAR", "--runMode", "genomeGenerate", "--genomeDir", f"{stage}/star",
        "--genomeFastaFiles", f"{stage}/fasta/genome.fa", "--sjdbGTFfile", f"{stage}/genes/genes.gtf",
    ]
    made_from = [Path(command[command.index(option) + 1]).name for option in ("--fasta", "--genes")]
    reference = {"genomes": ["custom_ref"], "input_fasta_files": made_from[:1], "input_gtf_files": made_from[1:]}
    return {
        "custom_ref/reference.json": json.dumps(reference), "custom_ref/fasta/genome.fa": GENOME.decode(),
        "custom_ref/genes/genes.gtf.gz": "gzipped genes",
        **{f"custom_ref/star/{name}": text for name, text in _star_genome(star, size).items()},
    }


def kallisto_index(content: bytes, kmer: int = 31, graph: bytes = b"graph", names: tuple[str, ...] = ("t1", "t2")) -> bytes:
    """A Kallisto index file with *content* in its last part (KmerIndex::BuildDeBruijnGraph and KmerIndex::write)."""
    word = struct.Struct("@N").pack
    nodes = [b"A" * kmer + struct.pack("@I", len(data)) + data for data in (b"node 1", b"")]
    targets = [word(len(name)) + name.encode() for name in names]
    return b"".join([
        word(KallistoIndexNode.INDEX_VERSION), word(len(graph)), graph, word(4), b"mphf", word(0), word(1),
        word(len(nodes)), *nodes, struct.pack("@i", len(names)), struct.pack("@I", 90) * len(names), *targets,
        word(len(content)), content,
    ])


# --- the steps ----------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    """One step whose result is shared: what its index depends on, and what its tool prints and writes."""

    node: type[CommandNode]
    files: tuple[str, ...]
    # Every setting that changes the index, with another value for it.
    settings: dict[str, Any]
    # What the tool answers to the question for its version (from its source), and that version.
    says: str
    version: str
    # The files made from the content of the genome, below the step's output folder.
    built: tuple[str, ...]
    takes_several: bool = False
    exit_code: int = 0
    # Settings that say how the index is made, not what is in it.
    how: tuple[str, ...] = ("threads",)
    name_counts: bool = False
    # What stands before that content.
    head: bytes = b""
    # The other files, from the command, the step's output folder and the size of that content.
    notes: Callable[[list[str], Path, int], dict[str, str]] = field(default=lambda _command, _node_out, _size: {})
    # Files the tool leaves in the index that nobody needs to use it.
    spare: tuple[str, ...] = ()
    # Files that may be empty in a finished index.
    may_be_empty: tuple[str, ...] = ()


BWA_USAGE = """
Program: bwa (alignment via Burrows-Wheeler transformation)
Version: 0.7.19-r1273
Contact: Heng Li <hli@ds.dfci.harvard.edu>

Usage:   bwa <command> [options]
"""
BUILT_BY = " version {}\n64-bit\nBuilt on fv-az1234\nCompiler: gcc version 13.3.0 (conda-forge gcc 13.3.0-1)\n"

STEPS = {
    "star": Step(
        STARIndexNode, ("reference", "gtf"), {"genome_sa_index_nbases": 11, "sjdb_overhang": 75},
        "2.7.11b\n", "2.7.11b", ("index/SA", "index/Genome", "index/SAindex"), notes=_star_index,
        spare=("index/Log.out", "index/sjdbList.fromGTF.out.tab"), may_be_empty=("index/sjdbList.out.tab",),
    ),
    "hisat2": Step(
        HISAT2BuildNode, ("reference",), {}, "hisat2-build" + BUILT_BY.format("2.2.2"), "2.2.2",
        tuple(f"index/index.{number}.ht2" for number in range(1, 9)),
    ),
    "bowtie2": Step(
        Bowtie2BuildNode, ("reference",), {}, "/envs/default/bin/bowtie2-build-s" + BUILT_BY.format("2.5.5"), "2.5.5",
        tuple(f"index/index.{part}.bt2" for part in ("1", "2", "3", "4", "rev.1", "rev.2")),
    ),
    "bwa": Step(
        BWAIndexNode, ("reference",), {"algorithm": "bwtsw"}, BWA_USAGE, "0.7.19-r1273",
        tuple(f"index/reference.fa.{part}" for part in ("bwt", "amb", "ann", "pac", "sa")),
        exit_code=1, how=(),
    ),
    "salmon": Step(
        SalmonIndexNode, ("transcripts",), {"kmer": 23}, "salmon 2.3.4\n", "2.3.4",
        tuple(f"index/{name}" for name in (*SalmonIndexNode.REQUIRED_INDEX_FILES, "index.ectab")),
        takes_several=True,
        notes=lambda _command, _node_out, _size: {
            "index/info.json": json.dumps({"index_version": 1, "has_ec_table": True})
        },
    ),
    "kallisto": Step(
        KallistoIndexNode, ("transcripts",), {"kmer": 21}, "kallisto, version 0.52.0", "0.52.0",
        ("transcripts.idx",), takes_several=True, head=kallisto_index(GENOME).removesuffix(GENOME),
    ),
    "cellranger": Step(
        CellRangerMkrefNode, ("fasta", "gtf"), {"genome_name": "other", "memory": 64, "ref_version": "2026-A"},
        "cellranger cellranger-9.0.1\n", "cellranger-9.0.1",
        ("custom_ref/star/SA", "custom_ref/star/Genome", "custom_ref/star/SAindex"),
        name_counts=True, notes=_cell_ranger_reference, spare=("custom_ref/star/sjdbList.fromGTF.out.tab",),
        may_be_empty=("custom_ref/star/sjdbList.out.tab",),
    ),
}
EVERY_STEP = pytest.mark.parametrize("step", STEPS.values(), ids=STEPS)


def step_inputs(step: Step, folder: Path, genome: bytes = GENOME) -> dict[str, Any]:
    """The files of a step in *folder*, always under the same names, and its other required values."""
    folder.mkdir(parents=True, exist_ok=True)
    values: dict[str, Any] = {}
    for name in step.files:
        path = folder / ("genes.gtf" if name == "gtf" else "genome.fa")
        path.write_bytes(GENES if name == "gtf" else genome)
        values[name] = [str(path)] if step.takes_several else str(path)
    if step.node is CellRangerMkrefNode:
        values["genome_name"] = "custom_ref"
    return values if step.how == () else {**values, "threads": 2}


def file_of(inputs: dict[str, Any], name: str) -> Path:
    value = inputs[name]
    return Path(value[0] if isinstance(value, list) else value)


def content_of(step: Step, genome: bytes = GENOME) -> bytes:
    return b"".join(GENES if name == "gtf" else genome for name in step.files)


class Machine:
    """Runs the commands of a step: answers the question for the version and builds an index of the files it got."""

    def __init__(
        self,
        step: Step,
        says: str | None = None,
        while_building: Callable[[], None] | None = None,
        damage: Callable[[Path], None] | None = None,
    ) -> None:
        self.step = step
        self.says = step.says if says is None else says
        self.while_building = while_building
        # Happens to the step's output folder before the tool reports success.
        self.damage = damage
        self.commands: list[list[str]] = []
        self.events: list[Any] = []
        self.inputs: dict[str, Any] = {}

    def emit(self, *event: Any) -> None:
        self.events.append(event)

    async def run_command(self, command: list[str], **kwargs: Any) -> dict[str, Any]:
        self.commands.append(command)
        if tuple(command) == self.step.node.TOOL_VERSION_COMMAND:
            self.emit("log", self.says)
            if self.step.exit_code:
                raise CommandExecutionError(command[0], self.step.exit_code, "out", "err", stderr_tail=self.says)
            return {"returncode": 0, "stdout": self.says, "stderr": ""}
        content = b"".join(file_of(self.inputs, name).read_bytes() for name in self.step.files)
        if self.while_building is not None:
            self.while_building()
        node_out = Path(kwargs["cwd"])
        if not self.step.node.RUN_IN_NODE_OUTPUT_DIR:
            node_out = node_out / self.step.node.NODE_ID
        written = {name: self.step.head + content for name in self.step.built}
        for name, text in self.step.notes(command, node_out, len(content)).items():
            written[name] = text.encode()
        for name, data in written.items():
            path = node_out / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        if self.damage is not None:
            self.damage(node_out)
        return {"returncode": 0, "stdout": "", "stderr": ""}

    @property
    def built(self) -> bool:
        return any(tuple(command) != self.step.node.TOOL_VERSION_COMMAND for command in self.commands)


async def run_step(machine: Machine, inputs: dict[str, Any], folder: Path) -> bytes:
    """Run the step in *folder* and return the content its index was made from."""
    step = machine.step
    machine.inputs = inputs
    await step.node().run(context=machine, output_dir=str(folder), **inputs)
    return (folder / step.node.NODE_ID / step.built[0]).read_bytes().removeprefix(step.head)


# --- the store and tar --------------------------------------------------------


class Store:
    """The bucket. An object appears in it whole or not at all, as in object storage."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.asked: list[str] = []
        self.while_downloading: Callable[[], None] | None = None
        self.while_uploading: Callable[[], None] | None = None

    def head_object(self, *, Bucket: str, Key: str) -> None:
        self.asked.append(Key)
        if Key not in self.objects:
            raise KeyError(Key)

    def download_file(self, _bucket: str, key: str, destination: str) -> None:
        self._once("while_downloading")
        Path(destination).write_bytes(self.objects[key])

    def upload_file(self, source: str, _bucket: str, key: str) -> None:
        self._once("while_uploading")
        self.objects[key] = Path(source).read_bytes()

    def _once(self, name: str) -> None:
        happens = getattr(self, name)
        setattr(self, name, None)
        if happens is not None:
            happens()

    def only(self) -> bytes:
        [archive] = self.objects.values()
        return archive


class PlayedTar:
    """tar as far as it is asked here, without compression. Like GNU tar it takes an early end between two files."""

    def run(self, command: list[str], **_kwargs: Any) -> SimpleNamespace:
        arguments = command[2:]
        archive = Path(arguments[1])
        try:
            if arguments[0] == "-xf":
                with tarfile.open(archive) as packed:
                    packed.extractall(arguments[3], filter="tar")
            else:
                folder = Path()
                rest = iter(arguments[2:])
                with tarfile.open(archive, "w") as packing:
                    for argument in rest:
                        if argument == "-C":
                            folder = folder / next(rest)
                        elif argument == "--null":
                            assert next(rest) == "-T"
                            for name in Path(next(rest)).read_text(encoding="utf-8").split("\0")[:-1]:
                                packing.add(folder / name, arcname=name)
                        else:
                            packing.add(folder / argument, arcname=argument)
        except (tarfile.TarError, OSError) as exc:
            return SimpleNamespace(returncode=2, stdout="", stderr=str(exc))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def opened(self, archive: bytes) -> bytes:
        return archive

    def closed(self, stream: bytes) -> bytes:
        return stream


def use_store(monkeypatch: pytest.MonkeyPatch, refs: Path) -> Store:
    """Switch a new, empty store on, with *refs* as this machine's folder for what comes out of it."""
    from bionodulo.execution import reference_cache

    bucket = Store()
    monkeypatch.setenv("REFERENCE_CACHE_BUCKET", "bucket")
    monkeypatch.delenv("REFERENCE_CACHE_PREFIX", raising=False)
    monkeypatch.setenv("REFERENCE_LOCAL_DIR", str(refs))
    monkeypatch.setattr(reference_cache, "_s3", lambda: bucket)
    return bucket


def on_another_machine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    refs = tmp_path / "another machine" / "refs"
    monkeypatch.setenv("REFERENCE_LOCAL_DIR", str(refs))
    return refs
