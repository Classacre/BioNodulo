"""Kallisto 0.52.0 transcript indexing and quantification nodes."""

from __future__ import annotations

import json
import mmap
import os
import struct
from pathlib import Path
from typing import Any, Optional

from bionodulo.nodes.command_node import CommandNode
from bionodulo.nodes.in_shell import left_out_in_a_shell


def _path_list(value: Any, name: str) -> list[str]:
    if isinstance(value, (str, os.PathLike)):
        values = [value]
    elif isinstance(value, (list, tuple)):
        values = list(value)
    else:
        raise TypeError(f"{name} must be a path or ordered path collection")

    paths: list[str] = []
    for item in values:
        try:
            path = os.fsdecode(os.fspath(item))
        except TypeError as exc:
            raise TypeError(f"each {name} entry must be path-like") from exc
        if not path.strip():
            raise ValueError(f"{name} paths must be non-empty")
        paths.append(path)
    if not paths:
        raise ValueError(f"{name} must contain at least one path")
    return paths


def _validate_threads(inputs: dict[str, Any], default: int = 1) -> bool | str:
    threads = inputs.get("threads", default)
    if isinstance(threads, bool) or not isinstance(threads, int):
        return "threads must be an integer"
    if threads < 1:
        return "threads must be at least 1"
    return True


def _validate_files(paths: list[str], name: str) -> bool | str:
    for value in paths:
        path = Path(value)
        if not path.is_file():
            return f"{name} path is not a materialized file: {value}"
        try:
            if path.stat().st_size == 0:
                return f"{name} file is empty: {value}"
        except OSError as exc:
            return f"cannot inspect {name} file {value}: {exc}"
    return True


@left_out_in_a_shell(True)
def _validate_kallisto_index(value: Any) -> bool | str:
    """Check the readable binary prefix Kallisto 0.52.0 requires before quant."""
    try:
        index = Path(os.fsdecode(os.fspath(value)))
    except TypeError:
        return "index must be a path-like value"

    file_validation = _validate_files([str(index)], "index")
    if file_validation is not True:
        return file_validation

    # KmerIndex::write stores INDEX_VERSION and the serialized de Bruijn graph
    # length as native size_t values. KmerIndex::load rejects any version other
    # than 13 before reading the graph, so reject a wrong FILE connection here
    # instead of allowing it to reach the external process.
    word_size = struct.calcsize("@N")
    prefix_size = word_size * 2
    try:
        with index.open("rb") as handle:
            prefix = handle.read(prefix_size)
        file_size = index.stat().st_size
    except OSError as exc:
        return f"cannot inspect Kallisto index {index}: {exc}"
    if len(prefix) != prefix_size:
        return f"index is too short for the Kallisto {KallistoIndexNode.INDEX_VERSION} binary header: {index}"

    index_version = struct.unpack("@N", prefix[:word_size])[0]
    if index_version != KallistoIndexNode.INDEX_VERSION:
        return (
            f"index format v{index_version} is incompatible with Kallisto "
            f"{KallistoIndexNode.VERSION}; expected v{KallistoIndexNode.INDEX_VERSION}"
        )

    # KmerIndex::load masks the high bit before consuming this graph size.
    graph_size = struct.unpack("@N", prefix[word_size:])[0]
    graph_size &= (1 << (word_size * 8 - 1)) - 1
    if graph_size == 0:
        return f"index has no serialized de Bruijn graph: {index}"
    if file_size < prefix_size + graph_size:
        return f"index is truncated before its serialized de Bruijn graph: {index}"
    return True


@left_out_in_a_shell(True)
def _validate_kallisto_index_end(index: Path, kmer: int) -> bool | str:
    """Follow the parts of an index `kallisto index` has just written to the last one.

    Kallisto never asks its output stream whether a write worked: on a full
    disk it exits with 0 and leaves the beginning of the file, and later reads
    it without a word. Every part says its own length, in this order
    (KmerIndex::BuildDeBruijnGraph and KmerIndex::write in src/KmerIndex.cpp):
    the graph, the hash of its minimizers, the D-list, per node its first
    k-mer and its data, the length and the name of each target, and the list
    of the targets that count.
    """
    word, count, length = struct.Struct("@N"), struct.Struct("@i"), struct.Struct("@I")
    with index.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
        try:
            position = word.size
            graph_size = word.unpack_from(data, position)[0] & ((1 << (word.size * 8 - 1)) - 1)
            position += word.size + graph_size
            position += word.size + word.unpack_from(data, position)[0]
            if word.unpack_from(data, position)[0]:
                # The size of a D-list entry depends on how Kallisto was compiled; this node never asks for a D-list.
                return True
            position += 2 * word.size
            nodes = word.unpack_from(data, position)[0]
            position += word.size
            for _ in range(nodes):
                position += kmer
                position += length.size + length.unpack_from(data, position)[0]
            targets = count.unpack_from(data, position)[0]
            position += count.size + targets * length.size
            for _ in range(targets):
                position += word.size + word.unpack_from(data, position)[0]
            position += word.size + word.unpack_from(data, position)[0]
        except struct.error:
            position = len(data) + 1
        if position > len(data):
            return f"index ends before its last part: {index}"
    return True


class _KallistoCommandNode(CommandNode):
    CATEGORY = "rna_seq"
    REQUIRED_EXECUTABLES = ["kallisto"]
    REQUIRED_CONDA_PACKAGES = ["kallisto"]
    VERSION = "0.52.0"
    GIT_URL = "https://github.com/pachterlab/kallisto.git"
    GIT_COMMIT = "4e9f29cf3b021260415430c057a22469ca081391"
    UPSTREAM_TAG = "v0.52.0"
    UPSTREAM_CLI_SOURCE = "src/main.cpp"
    DOCUMENTATION_URL = "https://github.com/pachterlab/kallisto/tree/v0.52.0"
    # Kallisto is one of the most widely cited tools in the catalog and shipped with
    # no DOI at all. Crossref-checked 2026-09-28: 10.1038/nbt.3519 is "Near-optimal
    # probabilistic RNA-seq quantification", Nature Biotechnology 2016. An earlier
    # candidate, 10.1038/nbt.2727, resolved to a chromatin-scaffolding paper and was
    # discarded.
    CITATION_DOIS = ["10.1038/nbt.3519"]
    CITATION_URLS = [f"https://doi.org/{doi}" for doi in CITATION_DOIS]
    CITATION_TEXT = "Near-optimal probabilistic RNA-seq quantification."
    CONDA_PACKAGE_CONSTRAINTS = {"kallisto": VERSION}
    PACKAGE_CONSTRAINTS = (f"kallisto=={VERSION}",)
    PACKAGE_CONSTRAINT = PACKAGE_CONSTRAINTS[0]
    SOURCE_REF = f"tag {UPSTREAM_TAG} at {GIT_COMMIT}"
    SOURCE_REVISION = GIT_COMMIT
    SOURCE_URL = f"https://github.com/pachterlab/kallisto/tree/{GIT_COMMIT}"
    SOURCE_AUTHORITIES = {
        "cli_contract": "src/main.cpp",
        "index_format": "src/KmerIndex.h; src/KmerIndex.cpp",
        "quant_outputs": "src/main.cpp; src/PlaintextWriter.cpp",
    }
    AUDIT_STATUS = "contract-checked-no-external-execution"
    EXIT_SEMANTICS = (
        "Kallisto returns non-zero for missing inputs, malformed options, invalid index versions, "
        "invalid read pairing, and invalid fragment-length/bootstrap settings; BioNodulo additionally "
        "rejects a mismatched or truncated index before launch and validates required native outputs after exit 0."
    )
    SHELL = False


class KallistoIndexNode(_KallistoCommandNode):
    """Build Kallisto's single binary transcript index file."""

    LEGACY_NODE_ID = "kallisto_index"
    DISPLAY_NAME = "Kallisto Index"
    DESCRIPTION = "Build a Kallisto 0.52.0 transcript index"
    SEARCH_ALIASES = ["kallisto", "index", "transcriptome", "pseudoalign"]
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("index",)
    INDEX_FILENAME = "transcripts.idx"
    INDEX_VERSION = 13
    TOOL_VERSION_COMMAND = ("kallisto", "version")
    TOOL_VERSION_PATTERN = r"^kallisto, version (\S+)"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "transcripts": (
                    "FASTA",
                    {
                        "multiple": True,
                        "description": "One or more transcript FASTA files",
                    },
                ),
                "threads": (
                    "INT",
                    {"default": 1, "min": 1},
                ),
            },
            "optional": {
                "kmer": (
                    "INT",
                    {
                        "default": 31,
                        "min": 3,
                        "max": 31,
                        "description": "Odd k-mer length, at most 31 in this node; Kallisto default is 31",
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_out = Path(output_dir) / cls.NODE_ID
        node_out.mkdir(parents=True, exist_ok=True)
        return [node_out / cls.INDEX_FILENAME]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        try:
            transcripts = _path_list(inputs.get("transcripts"), "transcripts")
        except (TypeError, ValueError) as exc:
            return str(exc)
        validation = _validate_files(transcripts, "transcripts")
        if validation is not True:
            return validation
        validation = _validate_threads(inputs)
        if validation is not True:
            return validation
        kmer = inputs.get("kmer", 31)
        if isinstance(kmer, bool) or not isinstance(kmer, int):
            return "kmer must be an integer"
        if not 3 <= kmer <= 31 or kmer % 2 == 0:
            return "kmer must be odd and between 3 and 31"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        output = Path(str(inputs.get("output", inputs.get("output_dir", "."))))
        return [
            "kallisto",
            "index",
            "-i",
            str(output / cls.INDEX_FILENAME),
            "-k",
            str(inputs.get("kmer", 31)),
            "-t",
            str(inputs.get("threads", 1)),
            *_path_list(inputs.get("transcripts"), "transcripts"),
        ]

    @classmethod
    def reference_cache_id(cls, inputs: dict[str, Any], tool_version: Optional[str]) -> Optional[str]:
        from bionodulo.execution import reference_cache as _rc

        return _rc.compute_ref_id(
            "kallisto",
            files=_path_list(inputs.get("transcripts"), "transcripts"),
            tool_version=tool_version,
            settings={"kmer": inputs.get("kmer", 31)},
        )

    @classmethod
    def VERIFY_OUTPUTS(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        """Verify before the shared cache is written, not after run() returns."""
        if outputs:
            validation = _validate_kallisto_index(outputs[0])
            if validation is True:
                validation = _validate_kallisto_index_end(outputs[0], inputs.get("kmer", 31))
            if validation is not True:
                raise RuntimeError(f"Kallisto index output is invalid: {validation}")


class KallistoQuantNode(_KallistoCommandNode):
    """Quantify single-end or paired-end reads with Kallisto."""

    LEGACY_NODE_ID = "kallisto_quant"
    DISPLAY_NAME = "Kallisto Quant"
    DESCRIPTION = "Estimate transcript abundance with Kallisto 0.52.0"
    SEARCH_ALIASES = ["kallisto", "quant", "expression", "pseudoalign"]
    RETURN_TYPES = ("ABUNDANCE", "TXT")
    RETURN_NAMES = ("abundance", "report")
    STDERR_OUTPUT_INDEX = 1
    ABUNDANCE_FILENAME = "abundance.tsv"
    RUN_INFO_FILENAME = "run_info.json"
    HDF5_FILENAME = "abundance.h5"
    REPORT_FILENAME = "kallisto.stderr.log"
    ABUNDANCE_COLUMNS = ("target_id", "length", "eff_length", "est_counts", "tpm")

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "index": ("FILE", {"description": "Kallisto binary index file"}),
                "threads": (
                    "INT",
                    {"default": 1, "min": 1},
                ),
            },
            "optional": {
                "reads": (
                    "FASTQ_LIST",
                    {"description": ("Single-end reads, or paired reads ordered as [R1a, R2a, R1b, R2b, ...]")},
                ),
                "r1": ("FASTQ", {"multiple": True, "description": "Mate-1 FASTQ file(s)"}),
                "r2": ("FASTQ", {"multiple": True, "description": "Mate-2 FASTQ file(s)"}),
                "bootstrap": (
                    "INT",
                    {
                        "default": 0,
                        "min": 0,
                        "description": "Number of bootstrap samples; Kallisto accepts any non-negative integer",
                    },
                ),
                "bias": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "label": "Sequence-specific bias correction",
                        "advanced": True,
                    },
                ),
                "single_end": (
                    "BOOLEAN",
                    {"default": False, "label": "Single-end reads", "advanced": True},
                ),
                "fragment_length": (
                    "FLOAT",
                    {
                        "default": None,
                        "min": 0.0,
                        "label": "Fragment Length",
                        "advanced": True,
                    },
                ),
                "sd": (
                    "FLOAT",
                    {
                        "default": None,
                        "min": 0.0,
                        "label": "Fragment SD",
                        "advanced": True,
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def _read_mode(cls, inputs: dict[str, Any]) -> tuple[str, list[str], list[str]]:
        reads_value = inputs.get("reads")
        has_reads = reads_value not in (None, "", [], ())
        has_aliases = inputs.get("r1") not in (None, "", [], ()) or inputs.get("r2") not in (
            None,
            "",
            [],
            (),
        )
        if has_reads and has_aliases:
            raise ValueError("use reads or r1/r2 aliases, not both")

        single_end = bool(inputs.get("single_end", False))
        if has_reads:
            reads = _path_list(reads_value, "reads")
            if single_end or len(reads) == 1:
                return "single", reads, []
            if len(reads) % 2:
                raise ValueError("paired reads must contain an even number of FASTQ paths")
            return "paired", reads[0::2], reads[1::2]

        mate1 = _path_list(inputs.get("r1"), "r1") if inputs.get("r1") not in (None, "", [], ()) else []
        mate2 = _path_list(inputs.get("r2"), "r2") if inputs.get("r2") not in (None, "", [], ()) else []
        if single_end or (mate1 and not mate2 and len(mate1) == 1):
            if mate2:
                raise ValueError("r2 cannot be supplied in single-end mode")
            if not mate1:
                raise ValueError("single-end mode requires at least one read file")
            return "single", mate1, []
        if not mate1 or not mate2:
            raise ValueError("paired mode requires both r1 and r2")
        if len(mate1) != len(mate2):
            raise ValueError("r1 and r2 must contain the same number of files")
        return "paired", mate1, mate2

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_out = Path(output_dir) / cls.NODE_ID
        node_out.mkdir(parents=True, exist_ok=True)
        return [node_out / cls.ABUNDANCE_FILENAME, node_out / cls.REPORT_FILENAME]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        index = inputs.get("index")
        if not isinstance(index, (str, os.PathLike)) or not os.fsdecode(os.fspath(index)).strip():
            return "index must be a non-empty path"
        validation = _validate_kallisto_index(index)
        if validation is not True:
            return validation
        validation = _validate_threads(inputs)
        if validation is not True:
            return validation
        bootstrap = inputs.get("bootstrap", 0)
        if isinstance(bootstrap, bool) or not isinstance(bootstrap, int):
            return "bootstrap must be an integer"
        if bootstrap < 0:
            return "bootstrap must be zero or greater"
        try:
            mode, first_reads, second_reads = cls._read_mode(inputs)
        except (TypeError, ValueError) as exc:
            return str(exc)
        validation = _validate_files([*first_reads, *second_reads], "reads")
        if validation is not True:
            return validation

        fragment_length = inputs.get("fragment_length")
        sd = inputs.get("sd")
        if (fragment_length is None) != (sd is None):
            return "fragment_length and sd must be supplied together"
        for name, value in (("fragment_length", fragment_length), ("sd", sd)):
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return f"{name} must be a number"
            if value < 0:
                return f"{name} must be zero or greater"
        if mode == "single" and (fragment_length is None or fragment_length <= 0 or sd is None or sd <= 0):
            return "single-end mode requires positive fragment_length and sd"
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        mode, first_reads, second_reads = cls._read_mode(inputs)
        output = str(inputs.get("output", inputs.get("output_dir", ".")))
        command = [
            "kallisto",
            "quant",
            "-i",
            str(inputs.get("index", "")),
            "-o",
            output,
            "-t",
            str(inputs.get("threads", 1)),
        ]
        bootstrap = inputs.get("bootstrap", 0)
        if bootstrap:
            command.extend(["-b", str(bootstrap)])
        if inputs.get("bias", False):
            command.append("--bias")
        if mode == "single":
            command.append("--single")
        if inputs.get("fragment_length") is not None:
            command.extend(
                [
                    "-l",
                    str(inputs.get("fragment_length")),
                    "-s",
                    str(inputs.get("sd")),
                ]
            )
        if mode == "single":
            command.extend(first_reads)
        else:
            paired_reads = [path for pair in zip(first_reads, second_reads) for path in pair]
            command.extend(paired_reads)
        return command

    @classmethod
    @left_out_in_a_shell([])
    def _misread(cls, written: list[Path]) -> list[str]:
        """What is wrong with the contents of the files *written*."""
        invalid = []
        abundance = next((path for path in written if path.name == cls.ABUNDANCE_FILENAME), None)
        if abundance is not None:
            try:
                with abundance.open(encoding="utf-8") as handle:
                    header = handle.readline().rstrip("\r\n").split("\t")
            except (OSError, UnicodeError) as exc:
                invalid.append(f"{cls.ABUNDANCE_FILENAME} ({exc})")
            else:
                if tuple(header) != cls.ABUNDANCE_COLUMNS:
                    invalid.append(f"{cls.ABUNDANCE_FILENAME} (unexpected columns)")

        run_info = next((path for path in written if path.name == cls.RUN_INFO_FILENAME), None)
        if run_info is not None:
            try:
                info = json.loads(run_info.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                invalid.append(f"{cls.RUN_INFO_FILENAME} ({exc})")
            else:
                if not isinstance(info, dict):
                    invalid.append(f"{cls.RUN_INFO_FILENAME} (expected a JSON object)")
                elif info.get("kallisto_version") != cls.VERSION:
                    invalid.append(f"{cls.RUN_INFO_FILENAME} (unexpected kallisto_version)")
                elif info.get("index_version") != KallistoIndexNode.INDEX_VERSION:
                    invalid.append(f"{cls.RUN_INFO_FILENAME} (unexpected index_version)")
        return invalid

    @classmethod
    def VERIFY_OUTPUTS(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        output_dir = outputs[0].parent
        required = {
            cls.ABUNDANCE_FILENAME: output_dir / cls.ABUNDANCE_FILENAME,
            cls.RUN_INFO_FILENAME: output_dir / cls.RUN_INFO_FILENAME,
            cls.REPORT_FILENAME: output_dir / cls.REPORT_FILENAME,
        }
        invalid = [name for name, path in required.items() if not path.is_file() or path.stat().st_size == 0]

        invalid += cls._misread([path for name, path in required.items() if name not in invalid])

        hdf5 = output_dir / cls.HDF5_FILENAME
        if hdf5.exists() and (not hdf5.is_file() or hdf5.stat().st_size == 0):
            invalid.append(cls.HDF5_FILENAME)
        if invalid:
            raise RuntimeError(f"Kallisto quant output contract failed: {', '.join(invalid)}")
