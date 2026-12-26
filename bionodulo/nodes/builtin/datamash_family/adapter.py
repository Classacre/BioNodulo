"""Focused datamash node contracts."""
# ruff: noqa: F403,F405
from __future__ import annotations

import asyncio

from bionodulo.nodes.builtin._wrapped_tool_utils import *

from bionodulo.nodes.builtin.data_transform_family.table_rows import table_for_program

TABLE_DESCRIPTION = (
    "Input tabular, TSV, or CSV dataset. The step stops and names the line where a cell holds a tab or a line break, "
    "where a row has another number of cells than the first one, and where lines of comment stand above the table. "
    "datamash knows no quotes, Windows line ends or byte order mark: a table with them, or with blank lines, is given "
    "to it as a copy without them"
)


class _DatamashBaseNode(CommandNode):
    """Shared metadata and helpers for GNU Datamash Galaxy wrappers."""

    REQUIRED_CONDA_PACKAGES = ["datamash"]
    CATEGORY = "data_transform"
    RETURN_TYPES = ("TSV",)
    RETURN_NAMES = ("out_file",)
    DOCUMENTATION_URL = DATAMASH_DOCUMENTATION_URL
    CITATION_DOIS: list[str] = []
    CITATION_URLS = [DATAMASH_CITATION_URL]
    CITATION_TEXT = DATAMASH_CITATION_TEXT
    VERSION = "1.9"
    CACHE_VERSION = "1.9-tab-output-commas-said"
    SHELL = True

    INPUT_EXT_OPTIONS = ["tabular", "tsv", "csv"]

    async def run(self, **kwargs: Any) -> Any:
        if self.VALIDATE_INPUTS(kwargs) is True:
            context = kwargs.get("context")
            folder = Path(kwargs.get("output_dir") or getattr(context, "node_dir", "."), self.NODE_ID)
            # The table is read off the event loop, which serves the app meanwhile.
            changed, note = await asyncio.to_thread(self._with_table_for_datamash, kwargs, folder)
            kwargs.update(changed)
            if note and hasattr(context, "log"):
                context.log("info", note)
        return await super().run(**kwargs)

    @classmethod
    def _with_table_for_datamash(cls, inputs: dict[str, Any], folder: Path) -> tuple[dict[str, Any], str]:
        """The inputs that change so that datamash reads the table right, and what to say about it.

        Raises ValueError for a table of which it would divide, move or lose a cell, and for one with commas that is
        said to have tabs: each of its lines would be one cell.
        """
        given = Path(str(inputs["in_file"]))
        delimiter = "," if cls._input_ext(inputs) == "csv" else "\t"
        if delimiter == "\t" and cls._has_commas(given):
            raise ValueError(
                f"{given.name} has commas between its columns, but input_ext is {cls._input_ext(inputs)}, which stands "
                "for tabs: every line would be one cell. Set input_ext to csv"
            )
        table = table_for_program(given, delimiter, folder / "table_without_quotes.tsv", program="datamash", takes=",\t")
        return ({} if table.path == given else {"in_file": str(table.path), "input_ext": "tsv"}), table.note

    @staticmethod
    def _has_commas(path: Path) -> bool:
        """Whether *path* is called .csv and its first line has commas between cells and no tab."""
        if path.suffix.lower() != ".csv":
            return False
        with path.open("rb") as lines:
            first = next((line for line in lines if line.strip()), b"")
        return b"\t" not in first and b"," in re.sub(rb'"[^"]*"', b"", first)

    @classmethod
    def _input_ext(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("input_ext", "tabular") or "tabular")

    @classmethod
    def _output_path(cls, inputs: dict[str, Any]) -> str:
        return f"{_out(inputs)}/out_file.tsv"

    @classmethod
    def _separator_args(cls, inputs: dict[str, Any]) -> list[str]:
        return ["-t", ",", "--output-delimiter", "\t"] if cls._input_ext(inputs) == "csv" else []

    @classmethod
    def _redirect_stdin_stdout(cls, cmd: list[str], inputs: dict[str, Any]) -> str:
        cmd.extend([">", cls._output_path(inputs)])
        input_file = shlex.quote(str(inputs.get("in_file", "")))
        return _shell_join(cmd).replace(" > ", f" < {input_file} > ")

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / "out_file.tsv"]

    @classmethod
    def _validate_common(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("in_file", "")).strip():
            return "in_file is required"
        input_ext = cls._input_ext(inputs)
        if input_ext not in cls.INPUT_EXT_OPTIONS:
            return f"input_ext must be one of: {', '.join(cls.INPUT_EXT_OPTIONS)}"
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "in_file": ("TSV", {"description": TABLE_DESCRIPTION}),
            },
            "optional": {
                "input_ext": (
                    "STRING",
                    {
                        "default": "tabular",
                        "options": cls.INPUT_EXT_OPTIONS,
                        "description": "What stands between the columns: a tab for tabular and tsv, a comma for csv. "
                        "The step stops when a file called .csv has commas and this does not say so",
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

class DatamashOpsNode(_DatamashBaseNode):
    """Perform GNU Datamash statistical operations on tabular data."""

    LEGACY_NODE_ID = "datamash_ops"
    VERSION = "1.9+galaxy0"
    DISPLAY_NAME = "Datamash"
    DESCRIPTION = "Perform statistical and text operations on tabular data, optionally grouped by fields."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Datamash",
        "GNU Datamash",
        "datamash_ops",
        "group by fields",
        "tabular statistics",
        "column operations",
        "sum mean median",
    ]
    REQUIRED_EXECUTABLES = ["datamash"]

    OPERATIONS = [
        "count",
        "sum",
        "min",
        "max",
        "absmin",
        "absmax",
        "mean",
        "pstdev",
        "sstdev",
        "median",
        "q1",
        "q3",
        "iqr",
        "mad",
        "pvar",
        "svar",
        "sskew",
        "pskew",
        "skurt",
        "pkurt",
        "jarque",
        "dpo",
        "mode",
        "antimode",
        "rand",
        "unique",
        "collapse",
        "countunique",
    ]

    @classmethod
    def _operations(cls, inputs: dict[str, Any]) -> list[dict[str, Any]]:
        raw = inputs.get("operations")
        if raw is None or raw == "" or raw == []:
            return [{"op_name": str(inputs.get("op_name", "count") or "count"), "op_column": inputs.get("op_column", 1)}]
        if isinstance(raw, list):
            return [op for op in raw if isinstance(op, dict)]
        return []

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        cmd = ["datamash"]
        for key, flag in (
            ("header_in", "--header-in"),
            ("header_out", "--header-out"),
            ("need_sort", "--sort"),
            ("print_full_line", "--full"),
            ("ignore_case", "--ignore-case"),
            ("narm", "--narm"),
        ):
            if inputs.get(key):
                cmd.append(flag)
        cmd.extend(cls._separator_args(inputs))
        grouping = str(inputs.get("grouping", "") or "").replace(" ", "")
        if grouping:
            cmd.extend(["--group", grouping])
        for operation in cls._operations(inputs):
            cmd.extend([str(operation.get("op_name", "")), str(operation.get("op_column", ""))])
        return cls._redirect_stdin_stdout(cmd, inputs)

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        common = cls._validate_common(inputs)
        if common is not True:
            return common
        grouping = str(inputs.get("grouping", "") or "").replace(" ", "")
        if grouping and not re.fullmatch(r"\d+(,\d+)*", grouping):
            return "grouping must be a comma-separated list of integer fields"
        operations = cls._operations(inputs)
        if not operations:
            return "at least one operation is required"
        for operation in operations:
            op_name = str(operation.get("op_name", "") or "")
            if op_name not in cls.OPERATIONS:
                return f"op_name must be one of: {', '.join(cls.OPERATIONS)}"
            try:
                column = int(operation.get("op_column", ""))
            except (TypeError, ValueError):
                return "op_column must be an integer"
            if column < 1:
                return "op_column must be greater than or equal to 1"
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        spec = super().INPUT_TYPES()
        spec["optional"].update(
            {
                "grouping": (
                    "STRING",
                    {"default": "", "description": "Comma-separated field numbers used to group consecutive rows"},
                ),
                "need_sort": ("BOOLEAN", {"default": False, "description": "Sort input by grouping fields before operation"}),
                "header_in": ("BOOLEAN", {"default": False, "description": "Input file has a header line"}),
                "header_out": ("BOOLEAN", {"default": False, "description": "Print a header line"}),
                "print_full_line": ("BOOLEAN", {"default": False, "description": "Print all fields from input file"}),
                "ignore_case": ("BOOLEAN", {"default": False, "description": "Ignore case while grouping"}),
                "narm": ("BOOLEAN", {"default": False, "description": "Skip NA and NaN values"}),
                "operations": (
                    "JSON",
                    {
                        "default": [],
                        "is_list": True,
                        "description": "Datamash operation objects with op_name and op_column; when empty, op_name and op_column give a single operation",
                    },
                ),
                "op_name": (
                    "STRING",
                    {
                        "default": "count",
                        "options": cls.OPERATIONS,
                        "description": "Operation type for simple forms. unique and collapse put commas between the "
                        "values, so a comma in a value cannot be told from them",
                    },
                ),
                "op_column": ("INT", {"default": 1, "min": 1, "description": "Column number for simple forms"}),
            }
        )
        return spec

class DatamashTransposeNode(_DatamashBaseNode):
    """Transpose rows and columns with GNU Datamash."""

    LEGACY_NODE_ID = "datamash_transpose"
    VERSION = "1.9+galaxy1"
    DISPLAY_NAME = "Transpose"
    REQUIRED_CONDA_PACKAGES = ["datamash", "coreutils"]
    DESCRIPTION = "Transpose rows and columns in a tabular or CSV file with GNU Datamash."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Datamash",
        "GNU Datamash",
        "datamash_transpose",
        "transpose rows columns",
        "matrix transpose",
    ]
    REQUIRED_EXECUTABLES = ["datamash", "split", "paste"]

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        input_file = str(inputs.get("in_file", ""))
        output = cls._output_path(inputs)
        if inputs.get("large_file_mode"):
            chunk_count = str(inputs.get("chunk_count", 2) or 2)
            transpose_cmd = _shell_join(["datamash", "transpose", *cls._separator_args(inputs)])
            return (
                f"{_shell_join(['split', '-n', f'l/{chunk_count}', input_file, 'split_input_'])} && "
                f"for chunk in $(ls split_input*); do {transpose_cmd} < $chunk > ${{chunk}}_transposed; done && "
                f"paste split_input_*_transposed > {shlex.quote(output)}"
            )
        cmd = ["datamash", "transpose", *cls._separator_args(inputs)]
        return cls._redirect_stdin_stdout(cmd, inputs)

    @classmethod
    def _with_table_for_datamash(cls, inputs: dict[str, Any], folder: Path) -> tuple[dict[str, Any], str]:
        changed, note = super()._with_table_for_datamash(inputs, folder)
        if inputs.get("large_file_mode"):
            # split puts a line into the chunk it begins in. A chunk in which none begins is empty, and paste would
            # make a column of empty cells of it. There is none as long as no line is longer than a chunk.
            table = Path(changed.get("in_file", inputs["in_file"]))
            with table.open("rb") as lines:
                longest = max(map(len, lines), default=1)
            most = max(1, table.stat().st_size // longest)
            if int(inputs.get("chunk_count", 2) or 2) > most:
                changed["chunk_count"] = most
        return changed, note

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        common = cls._validate_common(inputs)
        if common is not True:
            return common
        chunk_count = inputs.get("chunk_count", 2)
        if str(chunk_count) != "":
            try:
                value = int(chunk_count)
            except (TypeError, ValueError):
                return "chunk_count must be an integer"
            if value < 1:
                return "chunk_count must be greater than or equal to 1"
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        spec = super().INPUT_TYPES()
        spec["optional"].update(
            {
                "large_file_mode": (
                    "BOOLEAN",
                    {"default": False, "description": "Use split and paste chunking for very large matrices"},
                ),
                "chunk_count": (
                    "INT",
                    {
                        "default": 2,
                        "min": 1,
                        "description": "Number of chunks for large-file transpose; a table too short for them gets fewer",
                    },
                ),
            }
        )
        return spec

class DatamashReverseNode(_DatamashBaseNode):
    """Reverse column order with GNU Datamash."""

    LEGACY_NODE_ID = "datamash_reverse"
    VERSION = "1.9+galaxy0"
    DISPLAY_NAME = "Reverse"
    DESCRIPTION = "Reverse column order in a tabular or CSV file with GNU Datamash."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Datamash",
        "GNU Datamash",
        "datamash_reverse",
        "reverse columns",
        "column order",
    ]
    REQUIRED_EXECUTABLES = ["datamash"]

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        cmd = ["datamash", "reverse", *cls._separator_args(inputs)]
        return cls._redirect_stdin_stdout(cmd, inputs)

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        return cls._validate_common(inputs)

# wrapped_core_data_family imports the base class above from here, so it can only be imported behind it. At the top,
# a datamash step that was the first of these families to be loaded could not be loaded at all.
from bionodulo.nodes.builtin.wrapped_core_data_family.evidence import pin_contract  # noqa: E402

pin_contract(DatamashOpsNode)
pin_contract(DatamashTransposeNode)
pin_contract(DatamashReverseNode)

__all__ = ['DatamashOpsNode', 'DatamashTransposeNode', 'DatamashReverseNode']
