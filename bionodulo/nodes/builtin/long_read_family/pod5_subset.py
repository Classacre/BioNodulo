"""Deterministic seeded subsetting of a POD5 file via the pod5 Python API."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, ClassVar

from bionodulo.core.paths import python_code_start
from bionodulo.execution.errors import NodeExitCodeError
from bionodulo.execution.subprocess_runner import CommandExecutionError, CommandOOMError
from bionodulo.nodes.base import BaseNode, path_probe_is_file

from .adapter import require_success, run_direct_argv

POD5_VERSION = "0.3.49"
POD5_GIT_URL = "https://github.com/nanoporetech/pod5-file-format.git"
POD5_GIT_COMMIT = "3f3f240a91c02ce9499e291991c02402ef925529"
POD5_SOURCE_TAG = POD5_VERSION
MAX_NUM_READS = 50_000_000

# Runs in the Python of the workflow's environment, which has pod5; the backend's
# own Python need not. Arguments: input, output, summary, number of reads, seed.
SUBSET_PROGRAM = r"""
import dataclasses
import hashlib
import json
import os
import random
import sys


def selected_indices(n_total, num_reads, seed):
    # The sorted file-order indices that form the subset.
    if n_total <= 0:
        return []
    return sorted(random.Random(seed).sample(range(n_total), min(num_reads, n_total)))


def count_reads(reader):
    footer_count = getattr(reader, "num_reads", None)
    if isinstance(footer_count, int) and footer_count >= 0:
        return footer_count, True
    return sum(1 for _ in reader.reads()), False


def signal_is_compressed(reader):
    # In bioconda's build pyarrow knows the type the library gives to a compressed
    # signal; everywhere else it sees the bytes the type stands for.
    kind = reader.signal_table.schema.field("signal").type
    return str(getattr(kind, "storage_type", kind)) == "large_binary"


def compressed_read(pod5, np, reader, batch, row):
    # The read with its signal as it lies in the file. Decoding it would cost time,
    # and the library cannot do that in bioconda's build.
    record = batch.get_read(row)
    chunks, lengths = [], []
    for signal_row in batch.columns.signal[row].as_py():
        number, place = divmod(signal_row, reader.signal_batch_row_count)
        signal_batch = reader.signal_table.get_batch(number)
        signal = signal_batch.column("signal")
        signal = getattr(signal, "storage", signal)
        chunks.append(np.frombuffer(signal[place].as_buffer(), dtype=np.uint8))
        lengths.append(signal_batch.column("samples")[place].as_py())
    values = {
        field.name: getattr(record, field.name)
        for field in dataclasses.fields(pod5.CompressedRead)
        if field.name not in ("signal_chunks", "signal_chunk_lengths")
    }
    return pod5.CompressedRead(signal_chunks=chunks, signal_chunk_lengths=lengths, **values)


def copy_reads(pod5, np, reader, writer, selected):
    # One read after the other: the library's Repacker works in several threads and
    # mixes up the order of a file with more than one batch of reads.
    compressed = signal_is_compressed(reader)
    first = 0
    for batch in reader.read_batches():
        for row in range(batch.num_reads):
            if first + row not in selected:
                continue
            if compressed:
                writer.add_read(compressed_read(pod5, np, reader, batch, row))
            else:
                writer.add_read(batch.get_read(row).to_read())
        first += batch.num_reads


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(source, output, summary, num_reads, seed):
    try:
        import numpy as np
        import pod5
    except ImportError as exc:
        sys.exit(
            f"the pod5 library is missing from the Python this step starts ({exc}). "
            "Install the workflow's tools and run it again."
        )
    with pod5.Reader(source) as reader:
        n_total, counted_from_footer = count_reads(reader)
        selected = set(selected_indices(n_total, num_reads, seed))
        if os.path.exists(output):
            os.unlink(output)
        with pod5.Writer(output) as writer:
            copy_reads(pod5, np, reader, writer, selected)
    payload = {
        "input_pod5": source,
        "output_pod5": output,
        "n_input_reads": n_total,
        "n_output_reads": len(selected),
        "num_reads_requested": num_reads,
        "seed": seed,
        "sha256": sha256_file(output),
        "counted_from_footer": counted_from_footer,
        "selection": "random.Random(seed).sample over deterministic POD5 file order",
    }
    with open(summary, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:4], int(sys.argv[4]), int(sys.argv[5]))
"""


class Pod5SubsetNode(BaseNode):
    """Write a seeded random subset of reads from one POD5 file."""

    NODE_ID = "pod5_subset"
    DISPLAY_NAME = "POD5 Subset"
    CATEGORY = "long_read"
    DESCRIPTION = (
        "Subset a POD5 file to a seeded random sample of reads with the pod5 Python "
        "API: a first pass counts reads (the footer num_reads lookup when present, "
        "otherwise a full serial counting pass), then indices are drawn with "
        "random.Random(seed).sample over the file order and copied with Writer.add_read, "
        "so the same seed always yields the same subset. Emits the subset POD5 plus a "
        "JSON summary with input/output read counts, seed, and output sha256."
    )
    SEARCH_ALIASES = [
        "BioNodulo builtin",
        "POD5",
        "pod5",
        "subsetting",
        "downsampling",
        "Oxford Nanopore",
        "ONT",
    ]
    RETURN_TYPES = ("FILE", "JSON")
    RETURN_NAMES = ("subset_pod5", "summary")
    REQUIRES_EXTERNAL_TOOLS = True
    REQUIRED_EXECUTABLES: ClassVar[list[str]] = []
    REQUIRED_CONDA_PACKAGES = ["pod5"]
    CONDA_PACKAGE_CONSTRAINTS = {"pod5": POD5_VERSION}
    PACKAGE_CONSTRAINT = f"pod5 = {POD5_VERSION}"
    VERSION = POD5_VERSION
    GIT_URL = POD5_GIT_URL
    GIT_COMMIT = POD5_GIT_COMMIT
    SOURCE_TAG = POD5_SOURCE_TAG
    SOURCE_REF = f"tag {POD5_SOURCE_TAG} at {POD5_GIT_COMMIT}"
    DOCUMENTATION_URL = "https://pod5-file-format.readthedocs.io/en/latest"
    ENVIRONMENT = {"conda_package": f"pod5 = {POD5_VERSION}"}
    EXIT_SEMANTICS = (
        "Input validation, unreadable POD5 files, and writer failures raise the "
        "standard node runtime error; only the declared outputs are successful artifacts."
    )

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "pod5_path": ("FILE", {"description": "Input POD5 file"}),
            },
            "optional": {
                "num_reads": (
                    "INT",
                    {"default": 1_000_000, "min": 1, "max": MAX_NUM_READS, "description": "Reads to keep"},
                ),
                "seed": ("INT", {"default": 0, "min": 0, "max": 2_147_483_647}),
                "output_name": (
                    "STRING",
                    {"default": "subset.pod5", "description": "Output file name inside the node directory"},
                ),
            },
            "hidden": {},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        for key, default, minimum, maximum in (
            ("num_reads", 1_000_000, 1, MAX_NUM_READS),
            ("seed", 0, 0, 2_147_483_647),
        ):
            value = inputs.get(key, default)
            if isinstance(value, bool) or not isinstance(value, int):
                return f"Input '{key}' must be an integer"
            if value < minimum:
                return f"Input '{key}' must be at least {minimum}"
            if value > maximum:
                return f"Input '{key}' must be at most {maximum}"
        name = str(inputs.get("output_name", "subset.pod5") or "subset.pod5").strip()
        if not name or Path(name).name != name or name in {".", ".."}:
            return "Input 'output_name' must be a plain file name without path separators"
        return True

    async def run(self, **kwargs: Any) -> tuple[str, str]:
        context = kwargs.pop("context", None)
        validation = self.VALIDATE_INPUTS(kwargs)
        if validation is not True:
            raise ValueError(str(validation))
        source_text = str(kwargs["pod5_path"]).strip()
        source = Path(source_text).expanduser()
        if not path_probe_is_file(source_text):
            raise ValueError(f"Input file does not exist: {source}")
        num_reads = int(kwargs.get("num_reads", 1_000_000))
        seed = int(kwargs.get("seed", 0))
        output_name = str(kwargs.get("output_name", "subset.pod5") or "subset.pod5").strip()
        if not output_name.endswith(".pod5"):
            output_name = f"{output_name}.pod5"

        base = Path(getattr(context, "node_dir", ".") if context else ".")
        output_dir = base / self.NODE_ID
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / output_name
        summary_path = output_dir / "summary.json"

        command = [
            *python_code_start(SUBSET_PROGRAM),
            str(source.absolute()),
            str(output_path.absolute()),
            str(summary_path.absolute()),
            str(num_reads),
            str(seed),
        ]
        if not getattr(context, "env_prefix", None):
            # Without an environment: this backend's own Python, which may have pod5
            # and need not be the "python" on the PATH.
            command[0] = sys.executable
        try:
            result = await run_direct_argv(
                command,
                context=context,
                cwd=output_dir,
                env={"PYTHONSAFEPATH": "1"},
                stdout_path=base / "stdout.log",
                stderr_path=base / "stderr.log",
            )
        except CommandOOMError:
            raise
        except CommandExecutionError as exc:
            # The error's own text starts with the whole program; the last line on stderr says what happened.
            lines = exc.stderr_tail.strip().splitlines()
            reason = lines[-1].strip() if lines else f"exit code {exc.exit_code}"
            raise NodeExitCodeError(
                exc.exit_code, exc.stderr_tail, f"{self.DISPLAY_NAME} failed: {reason}"
            ) from exc
        require_success(result, label=self.DISPLAY_NAME)
        return (str(output_path), str(summary_path))
