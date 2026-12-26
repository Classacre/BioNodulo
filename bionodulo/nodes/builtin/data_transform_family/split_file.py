"""File splitting utility node."""
from __future__ import annotations

import bz2
import gzip
import lzma
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from itertools import chain
from pathlib import Path
from typing import IO, Any

from .adapter import PythonDataTransformNode, as_number
from .table_rows import Row, comments_above, read_rows, row_text, take_mark

_SEQUENCE_ENDINGS = {
    **dict.fromkeys((".fa", ".fasta", ".fna", ".faa", ".ffn", ".frn", ".fas", ".fsa", ".pep"), "FASTA"),
    **dict.fromkeys((".fq", ".fastq"), "FASTQ"),
}
# How a record begins that is not on the first line.
_FIRST_RECORD = {"FASTA": b"\n>", "FASTQ": b"\n@"}
# Formats without a line of column names.
_NO_HEADER_ENDINGS = {".gtf", ".gff", ".gff3"}
_PACKED_ENDINGS = {".gz", ".bgz", ".bz2", ".xz", ".zst", ".zip"}
# How a packed file begins, and what opens it; None for what Python 3.12 cannot unpack as one file.
_PACKED: tuple[tuple[bytes, str, Callable[..., IO[Any]] | None], ...] = (
    (b"\x1f\x8b", "gzip", gzip.open),
    (b"BZh", "bzip2", bz2.open),
    (b"\xfd7zXZ\x00", "xz", lzma.open),
    (b"\x28\xb5\x2f\xfd", "zstd", None),
    (b"PK\x03\x04", "zip", None),
)


@dataclass(frozen=True)
class _Source:
    """The file to split: its name without a packing ending, what opens it, and the kind of its records."""

    path: Path
    name: Path
    opener: Callable[..., IO[Any]]
    records: str | None  # "FASTA", "FASTQ", or None where every line stands for itself

    def open(self, mode: str, **options: Any) -> IO[Any]:
        return self.opener(self.path, mode, **options)

    def separator(self, output_type: str, output_separator: str) -> str:
        """What divides the columns of a table: its ending tells, and otherwise it is taken for the format of the output."""
        known = {".csv": ",", ".tsv": "\t", ".tab": "\t"}.get(self.name.suffix.lower())
        if known is not None or output_type != "CSV":
            return known or output_separator
        # A GTF, a BED or a text file that is to become CSV can be divided by tabs. A file with a zero byte is no table.
        with self.open("rb") as lines:
            first = next((line for line in lines if not line.startswith(b"#")), b"")
        return "\t" if b"\t" in first and b"\0" not in first else ","

    def starts_record(self, number: int, line: str | bytes) -> bool:
        """Whether *line*, the one at *number* from 0, begins a record. Raises where a FASTQ record is not four lines."""
        if self.records is None:
            return True
        if number == 0:  # A byte order mark is no part of the first record.
            line = line.removeprefix("\ufeff") if isinstance(line, str) else line.removeprefix(b"\xef\xbb\xbf")
        if self.records == "FASTA":
            return line[:1] in (">", b">")
        place = number % 4
        if place in (1, 3) or not line.strip():
            return False
        if line[:1] not in (("@", b"@") if place == 0 else ("+", b"+")):
            raise ValueError(
                f"{self.path.name}: line {number + 1} does not fit a FASTQ file with four lines per record, "
                "the only kind Split File can keep whole"
            )
        return place == 0


class SplitFileNode(PythonDataTransformNode):
    """Split a file into multiple chunks."""

    NODE_ID = "split_file"
    DISPLAY_NAME = "Split File"
    CATEGORY = "data_transform"
    DESCRIPTION = (
        "Split a file into chunks by line count, column value, approximate file size, "
        "or record count."
    )
    SEARCH_ALIASES = [
        "split",
        "chunk",
        "partition",
        "divide",
        "shard",
        "split csv",
        "split fastq",
        "split by chromosome",
        "batch split",
        "file chunks",
    ]
    RETURN_TYPES = ("DIRECTORY",)
    RETURN_NAMES = ("chunks_dir",)
    REQUIRES_EXTERNAL_TOOLS = False
    VERSION = "1.0.0"
    CACHE_VERSION = "1.0.0-comments-and-header-in-every-chunk"
    PRODUCT_SOURCE_COMMIT = "45518cfd3754b40ae44304bd65bc17d5ee6e2816"
    PRODUCT_SOURCE_PATH = "bionodulo/nodes/builtin/data_transform_family/split_file.py"
    PRODUCT_SOURCE_SYMBOL = "SplitFileNode"
    GIT_URL = "https://github.com/Classacre/BioNodulo.git"
    GIT_COMMIT = PRODUCT_SOURCE_COMMIT
    SOURCE_URL = (
        f"https://github.com/Classacre/BioNodulo/blob/{PRODUCT_SOURCE_COMMIT}/"
        f"{PRODUCT_SOURCE_PATH}"
    )
    UPSTREAM_SOURCE = f"{PRODUCT_SOURCE_PATH}:{PRODUCT_SOURCE_SYMBOL}"
    DOCUMENTATION_URL = "https://docs.python.org/3.12/library/csv.html"
    RUNTIME_DOCUMENTATION_URLS = (
        DOCUMENTATION_URL,
        "https://docs.python.org/3.12/library/pathlib.html",
    )
    SOURCE_AUTHORITIES = {
        "product_contract": SOURCE_URL,
        "python_csv_runtime": RUNTIME_DOCUMENTATION_URLS[0],
        "python_pathlib_runtime": RUNTIME_DOCUMENTATION_URLS[1],
    }
    EXIT_SEMANTICS = (
        "This in-process node has no subprocess exit code; unsupported split modes, invalid chunk "
        "sizes, malformed records or tables, missing columns, and file I/O errors raise."
    )

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "file": (
                    "FILE",
                    {
                        "description": "Input file to split; a file packed with gzip, bzip2 or xz is unpacked. With "
                        "has_header, lines of comment above a table, which begin with #, are repeated in every chunk "
                        "like the header. A header that begins with # and a blank, over rows with another number of "
                        "columns, is taken for a comment too: take the blank out"
                    },
                ),
                "split_mode": (
                    "STRING",
                    {
                        "default": "by_line_count",
                        "options": ["by_line_count", "by_column_value", "by_file_size", "by_record_count"],
                        "description": "by_record_count and by_file_size keep FASTA and FASTQ records whole; "
                        "by_line_count and by_column_value are for tables",
                    },
                ),
            },
            "optional": {
                "lines_per_chunk": ("INT", {"default": 1000, "min": 1, "max": 10000000}),
                "split_column": ("STRING", {"default": ""}),
                "max_size_mb": (
                    "FLOAT",
                    {
                        "default": 100.0,
                        "min": 1.0,
                        "max": 10000.0,
                        "description": "Approximate chunk size for by_file_size, unpacked; FASTA and FASTQ chunks end on a whole record",
                    },
                ),
                "records_per_chunk": ("INT", {"default": 1000, "min": 1, "max": 10000000}),
                "has_header": (
                    "BOOLEAN",
                    {
                        "default": True,
                        "description": "Repeat the row of column names in every chunk. A GTF or GFF file has none, and "
                        "below lines of comment a row that holds a number is taken for data, as in a BED file",
                    },
                ),
                "output_type": (
                    "STRING",
                    {
                        "default": "AUTO",
                        "options": ["AUTO", "CSV", "TSV", "FASTQ", "FASTA"],
                        "description": "AUTO goes by the ending of the file (FASTA: .fa .fasta .fna .faa .ffn .frn .fas .fsa "
                        ".pep, FASTQ: .fq .fastq) and takes a file that does not begin like sequences for a table; choose "
                        "FASTA or FASTQ for sequences with another ending",
                    },
                ),
            },
            "hidden": {},
        }

    async def run(self, **kwargs: Any) -> tuple[str]:
        context = kwargs.pop("context", None)
        split_mode = str(kwargs.get("split_mode", "by_line_count") or "by_line_count")
        output_type = str(kwargs.get("output_type", "AUTO") or "AUTO").upper()
        source = self._source(Path(str(kwargs["file"])), output_type, split_mode)
        output_dir = self._chunks_dir(source.name, context)
        output_dir.mkdir(parents=True, exist_ok=True)
        output_separator, extension = self._output_format(output_type, source.name)
        separators = source.separator(output_type, output_separator), output_separator

        if split_mode == "by_line_count":
            self._split_by_line_count(
                source,
                output_dir,
                separators,
                extension,
                int(kwargs.get("lines_per_chunk", 1000) or 1000),
                bool(kwargs.get("has_header", True)),
            )
        elif split_mode == "by_column_value":
            self._split_by_column_value(
                source,
                output_dir,
                separators,
                extension,
                str(kwargs.get("split_column", "") or ""),
                bool(kwargs.get("has_header", True)),
            )
        elif split_mode == "by_file_size":
            self._split_by_file_size(
                source,
                output_dir,
                separators,
                extension,
                float(kwargs.get("max_size_mb", 100.0) or 100.0),
            )
        elif split_mode == "by_record_count":
            self._split_by_record_count(
                source,
                output_dir,
                separators,
                extension,
                int(kwargs.get("records_per_chunk", 1000) or 1000),
                bool(kwargs.get("has_header", True)),
            )
        else:
            raise ValueError(f"Unsupported split_mode: {split_mode}")

        return (str(output_dir),)

    @classmethod
    def _chunks_dir(cls, name: Path, context: Any) -> Path:
        base = Path(getattr(context, "node_dir", ".") if context else ".")
        return base / cls.NODE_ID / f"{name.stem}_chunks"

    @staticmethod
    def _source(path: Path, output_type: str, split_mode: str) -> _Source:
        """How *path* is read, and which records it holds.

        That it holds sequences is said by output_type or by the ending of its
        name. Which of the two kinds they are, its first character tells: an
        ending and a choice can both be wrong about it, and a FASTQ quality
        line may begin with '>'. A file that does not begin like sequences do
        is a table, whatever its ending, unless output_type says otherwise or
        its first record only comes after some lines of comment. Columns before
        that record tell a table in which a later row begins like one.
        """
        name = Path(path.stem) if path.suffix.lower() in _PACKED_ENDINGS else path
        said = output_type if output_type in {"FASTA", "FASTQ"} else _SEQUENCE_ENDINGS.get(name.suffix.lower())
        opener: Callable[..., IO[Any]] = open
        with path.open("rb") as handle:
            start = handle.read(6)
        # by_file_size also cuts a file that is no text, such as a BAM, which begins like a gzip file: that one stays as it is.
        if name != path or said is not None or split_mode != "by_file_size":
            for magic, packing, unpack in _PACKED:
                if start.startswith(magic):
                    if unpack is None:
                        raise ValueError(f"{path.name} is packed with {packing}, which Split File cannot unpack: unpack it first")
                    opener = unpack
        if said is None:
            return _Source(path, name, opener, None)
        with opener(path, "rb") as handle:
            start = handle.read(4096).lstrip(b"\xef\xbb\xbf \t\r\n")
        kind = {b">": "FASTA", b"@": "FASTQ"}.get(start[:1])
        before, begins, _rest = start.partition(_FIRST_RECORD[said])
        columns = any(b"\t" in line and line[:1] not in (b"#", b";", b"+") for line in before.split(b"\n"))
        if kind is None and (output_type == said or not start or output_type == "AUTO" and begins and not columns):
            kind = said
        return _Source(path, name, opener, kind)

    @staticmethod
    def _output_format(output_type: str, name: Path) -> tuple[str, str]:
        """What divides the columns of a table that is written, and the ending of the chunks."""
        if output_type == "CSV":
            return ",", ".csv"
        if output_type in {"TSV", "FASTQ", "FASTA"}:
            return "\t", f".{output_type.lower()}"
        if output_type != "AUTO":
            raise ValueError(f"Unsupported output_type: {output_type}")
        suffix = name.suffix.lower()
        if suffix == ".csv":
            return ",", ".csv"
        return "\t", suffix if suffix in _SEQUENCE_ENDINGS else ".tsv"

    @staticmethod
    def _table(
        lines: IO[str], separators: tuple[str, str], *, strict: bool = False
    ) -> tuple[list[str], Iterator[Row]]:
        """The lines above a table, and its rows from the first one on, each with the text it is written as.

        That is the text it has in the file, unless another character has to
        divide its columns. A quote that is not closed is an error then, since
        other rows would become a part of the cell; with *strict* it always is.
        """
        separator, output_separator = separators
        anew = separator != output_separator
        mark = take_mark(lines)
        rows = read_rows(lines, separator, open_quotes=not anew and not strict)
        first: list[Row] = []
        for row in rows:
            first.append(row)
            if row.cells and not row.text.startswith("#"):
                break
        comments = comments_above([row for row in first if row.cells])
        above: list[str] = []
        while comments or above and not first[0].cells:  # A blank line below a comment goes with it.
            comments -= bool(first[0].cells)
            above.append(first.pop(0).text)

        def divided_anew(row: Row) -> Row:
            return row._replace(text=row_text(row.cells, output_separator))

        if anew:
            first, rows = list(map(divided_anew, first)), map(divided_anew, rows)
        if above:
            above[0] = mark + above[0]
        elif first:
            first[0] = first[0]._replace(text=mark + first[0].text)
        return above, chain(first, rows)

    @classmethod
    def _header_and_rows(
        cls, lines: IO[str], separators: tuple[str, str], name: Path, has_header: bool
    ) -> tuple[str, Iterator[str]]:
        """What every chunk of a table begins with, and the text of each row that goes into one of them."""
        above, table = cls._table(lines, separators)
        if not has_header:
            return "", chain(above, (row.text for row in table))
        first = next(table, None)
        rows: Iterable[Row] = table
        header = "".join(above)
        if first is not None and cls._names_the_columns(first, name, commented=bool(above)):
            header += first.text
        elif first is not None:
            rows = chain([first], table)
        return header, (row.text for row in rows)

    @staticmethod
    def _names_the_columns(row: Row, name: Path, *, commented: bool) -> bool:
        """Whether *row*, the first one of a table, is its header.

        A GTF, GFF or BED file has lines of comment and no header. Its first
        feature must not come back in every chunk; that one holds numbers.
        """
        if not row.cells or row.cells[0].startswith("#"):
            return True
        if name.suffix.lower() in _NO_HEADER_ENDINGS:
            return False
        for cell in row.cells if commented else ():
            try:
                as_number(cell)
            except ValueError:
                continue
            return False
        return True

    def _split_by_line_count(
        self,
        source: _Source,
        output_dir: Path,
        separators: tuple[str, str],
        extension: str,
        lines_per_chunk: int,
        has_header: bool,
    ) -> None:
        if lines_per_chunk < 1:
            raise ValueError("lines_per_chunk must be at least 1")
        stem = source.name.stem
        rows: Iterator[str]
        with source.open("rt", newline="", encoding="utf-8") as fh:
            if source.records is None:
                header, rows = self._header_and_rows(fh, separators, source.name, has_header)
            else:  # A quality line may begin with a quote, which would make a cell of it and the lines after it.
                rows = fh
                header = next(rows, "") if has_header else ""
            chunk: list[str] = []
            index = 1
            for row in rows:
                chunk.append(row)
                if len(chunk) >= lines_per_chunk:
                    self._write_rows(output_dir / f"{stem}.chunk_{index:03d}{extension}", header, chunk)
                    chunk = []
                    index += 1
            if chunk or index == 1:
                self._write_rows(output_dir / f"{stem}.chunk_{index:03d}{extension}", header, chunk)

    def _split_by_column_value(
        self,
        source: _Source,
        output_dir: Path,
        separators: tuple[str, str],
        extension: str,
        split_column: str,
        has_header: bool,
    ) -> None:
        if not has_header:
            raise ValueError("by_column_value requires has_header=True")
        if not split_column.strip():
            raise ValueError("split_column is required for by_column_value")

        with source.open("rt", newline="", encoding="utf-8") as fh:
            above, rows = self._table(fh, separators, strict=True)
            names = next(rows, None)
            if names is None:
                raise ValueError(f"Table has no header row: {source.path}")
            if split_column not in names.cells:
                raise ValueError(f"Split column {split_column!r} not found")

            header = "".join(above) + names.text
            place = names.cells.index(split_column)
            groups: dict[str, list[str]] = {}
            for row in rows:
                if row.cells:
                    groups.setdefault(row.cells[place] if place < len(row.cells) else "", []).append(row.text)

        taken: set[str] = set()
        for value, texts in groups.items():
            safe_value = self._safe_name(value) or "blank"
            name, number = safe_value, 1
            # Two values can give one file name, and some disks do not tell upper from lower case.
            while name.casefold() in taken:
                number += 1
                name = f"{safe_value}_{number}"
            taken.add(name.casefold())
            self._write_rows(output_dir / f"{source.name.stem}.{name}{extension}", header, texts)

    def _split_by_file_size(
        self,
        source: _Source,
        output_dir: Path,
        separators: tuple[str, str],
        extension: str,
        max_size_mb: float,
    ) -> None:
        max_bytes = max(1, int(max_size_mb * 1024 * 1024))
        index = 1
        current_size = 0
        out_fh = None
        # The bytes of the file stay what they are, unless the columns of a table have to be divided anew.
        anew = source.records is None and separators[0] != separators[1]
        try:
            with source.open("rt", newline="", encoding="utf-8") if anew else source.open("rb") as handle:
                lines = map(str.encode, self._header_and_rows(handle, separators, source.name, False)[1]) if anew else handle
                for number, line in enumerate(lines):
                    at_record_start = source.starts_record(number, line)
                    if out_fh is None or (at_record_start and current_size > 0 and current_size + len(line) > max_bytes):
                        if out_fh is not None:
                            out_fh.close()
                        out_fh = (output_dir / f"{source.name.stem}.chunk_{index:03d}{extension}").open("wb")
                        index += 1
                        current_size = 0
                    out_fh.write(line)
                    current_size += len(line)
        finally:
            if out_fh is not None:
                out_fh.close()

    def _split_by_record_count(
        self,
        source: _Source,
        output_dir: Path,
        separators: tuple[str, str],
        extension: str,
        records_per_chunk: int,
        has_header: bool,
    ) -> None:
        if records_per_chunk < 1:
            raise ValueError("records_per_chunk must be at least 1")
        if source.records is None:
            self._split_by_line_count(source, output_dir, separators, extension, records_per_chunk, has_header)
            return

        def write_chunk() -> None:
            path = output_dir / f"{source.name.stem}.chunk_{index:03d}{extension}"
            path.write_text("".join(chunk), encoding="utf-8", newline="\n")

        index = 1
        chunk: list[str] = []
        records = number = 0
        with source.open("rt", encoding="utf-8") as lines:
            for number, line in enumerate(lines, start=1):
                if source.starts_record(number - 1, line):
                    if records == records_per_chunk:
                        write_chunk()
                        index += 1
                        chunk, records = [], 0
                    records += 1
                chunk.append(line)
        if source.records == "FASTQ" and number % 4:
            raise ValueError(f"Incomplete FASTQ record in {source.path}")
        if chunk:
            write_chunk()

    @staticmethod
    def _write_rows(path: Path, header: str, rows: list[str]) -> None:
        with path.open("w", newline="", encoding="utf-8") as fh:
            fh.write(header)
            fh.writelines(rows)

    @staticmethod
    def _safe_name(value: str) -> str:
        return re.sub(r"[^A-Za-z0-9._-]+", "_", str(value).strip()).strip("._")
