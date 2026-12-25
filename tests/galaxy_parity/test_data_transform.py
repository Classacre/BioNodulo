from __future__ import annotations

import asyncio
import shlex
import subprocess
from pathlib import Path

import pytest

from bionodulo.execution.posix_shell import posix_shell_program
from tests.galaxy_parity._helpers import _galaxy_helper, _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_add_input_name_as_column_exposes_galaxy_metadata_without_citation_doi() -> None:
    info = shared_builtin_registry().object_info()["add_input_name_as_column"]

    assert info["display_name"] == "Add input name as column"
    assert info["category"] == "data_transform"
    assert info["description"] == "Add the input dataset name as an appended or prepended tabular column."
    assert info["input"]["required"]["input"][0] == "TXT"
    assert info["input"]["required"]["label"][0] == "STRING"
    assert info["input"]["optional"]["contains_header"][1]["default"] == "yes"
    assert info["input"]["optional"]["contains_header"][1]["options"] == ["yes", "no"]
    assert info["input"]["optional"]["colname"][1]["default"] == "sample"
    assert info["input"]["optional"]["prepend"][1]["default"] is False
    assert info["input"]["optional"]["script_path"][1]["default"] == "add_input_name_as_column.py"
    assert info["input"]["optional"]["script_path"][1]["advanced"] is True
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["python"]
    assert info["documentation_url"] == (
        "https://github.com/galaxyproject/tools-iuc/tree/main/tools/add_input_name_as_column"
    )
    assert info["citation_dois"] == []
    assert info["citation_urls"] == [
        "https://github.com/galaxyproject/tools-iuc/tree/main/tools/add_input_name_as_column"
    ]
    assert "Add input name as column on an existing tabular file" in info["citation_text"]
    assert "dataset collection labels" in info["search_aliases"]


def test_add_input_name_as_column_renders_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("add_input_name_as_column")
    helper = _galaxy_helper(tmp_path, "add_input_name_as_column.py") / "add_input_name_as_column.py"
    quoted = shlex.quote(str(helper))

    assert node_class.render_command(
        {
            "input": "signature.tab",
            "label": "signature.tab",
            "contains_header": "yes",
            "colname": "sample",
            "script_path": str(helper),
            "output": "/work/add_input_name_as_column",
        }
    ) == (
        f"python {quoted} --input signature.tab "
        "--label signature.tab --output /work/add_input_name_as_column/output.tsv --header sample"
    )

    history_sample = {
        "input": "signature table.tab",
        "label": "history sample",
        "contains_header": "no",
        "prepend": True,
        "output": "/work/add_input_name_as_column",
    }
    with pytest.raises(ValueError, match="needs the helper script add_input_name_as_column.py"):
        node_class.render_command(history_sample)
    assert node_class.render_command({**history_sample, "script_path": str(helper)}) == (
        f"python {quoted} --input 'signature table.tab' --label 'history sample' "
        "--output /work/add_input_name_as_column/output.tsv --prepend"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "add_input_name_as_column" / "output.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"input": "", "label": "sample"}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "signature.tab", "label": ""}) == "label is required"
    assert node_class.VALIDATE_INPUTS(
        {"input": "signature.tab", "label": "sample", "contains_header": "maybe"}
    ) == "contains_header must be one of: yes, no"
    assert node_class.VALIDATE_INPUTS(
        {"input": "signature.tab", "label": "sample", "contains_header": "yes", "colname": ""}
    ) == "colname is required when contains_header is yes"
    assert node_class.VALIDATE_INPUTS({"input": "signature.tab", "label": "sample"}) is True


def test_add_input_name_as_column_galaxy_id_exposes_existing_metadata() -> None:
    node_info = shared_builtin_registry().object_info()

    canonical_info = node_info["add_input_name_as_column"]
    galaxy_info = node_info["addName"]

    assert galaxy_info["display_name"] == "Add input name as column (Galaxy)"
    assert galaxy_info["category"] == canonical_info["category"]
    assert galaxy_info["description"] == canonical_info["description"]
    assert galaxy_info["output"] == canonical_info["output"]
    assert galaxy_info["output_name"] == canonical_info["output_name"]
    assert galaxy_info["required_executables"] == canonical_info["required_executables"]
    assert galaxy_info["required_conda_packages"] == canonical_info["required_conda_packages"]
    assert galaxy_info["documentation_url"] == canonical_info["documentation_url"]
    assert galaxy_info["citation_dois"] == []
    assert galaxy_info["citation_urls"] == canonical_info["citation_urls"]
    assert galaxy_info["citation_text"] == canonical_info["citation_text"]
    assert "addName" in galaxy_info["search_aliases"]


def test_add_input_name_as_column_galaxy_id_renders_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("addName")
    inputs = {
        "input": "signature table.tab",
        "label": "history sample",
        "contains_header": "no",
        "prepend": True,
        "output": "/work/addName",
    }

    with pytest.raises(ValueError, match="addName needs the helper script add_input_name_as_column.py"):
        node_class.render_command(inputs)
    helper = _galaxy_helper(tmp_path, "add_input_name_as_column.py") / "add_input_name_as_column.py"
    assert node_class.render_command({**inputs, "script_path": str(helper)}) == (
        f"python {shlex.quote(str(helper))} --input 'signature table.tab' --label 'history sample' "
        "--output /work/addName/output.tsv --prepend"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "addName" / "output.tsv",
    ]


def test_add_input_name_as_column_galaxy_id_inherits_validation() -> None:
    node_class = _node_class("addName")

    assert node_class.VALIDATE_INPUTS({"input": "", "label": "sample"}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "signature.tab", "label": ""}) == "label is required"
    assert node_class.VALIDATE_INPUTS(
        {"input": "signature.tab", "label": "sample", "contains_header": "maybe"}
    ) == "contains_header must be one of: yes, no"
    assert node_class.VALIDATE_INPUTS({"input": "signature.tab", "label": "sample"}) is True


def test_column_remove_by_header_exposes_galaxy_metadata_without_citations() -> None:
    info = shared_builtin_registry().object_info()["column_remove_by_header"]

    assert info["display_name"] == "Remove columns"
    assert info["category"] == "data_transform"
    assert info["description"] == "Remove or keep columns from a tabular file by matching header names."
    assert info["input"]["required"]["input_tabular"][0] == "TSV"
    assert info["input"]["required"]["headers"][0] == "STRING"
    assert info["input"]["required"]["headers"][1]["is_list"] is True
    assert info["input"]["optional"]["keep_columns"][1]["default"] is False
    assert info["input"]["optional"]["strip_characters"][1]["default"] == "#"
    assert info["input"]["optional"]["delimiter"][1]["default"] == "\\t"
    assert info["input"]["optional"]["script_path"][1]["default"] == "column_remove_by_header.py"
    assert info["input"]["optional"]["script_path"][1]["advanced"] is True
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output_tabular"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["python"]
    assert info["documentation_url"] == (
        "https://github.com/galaxyproject/tools-iuc/tree/main/tools/column_remove_by_header"
    )
    assert info["citation_dois"] == []
    assert info["citation_urls"] == [
        "https://github.com/galaxyproject/tools-iuc/tree/main/tools/column_remove_by_header"
    ]
    assert "Removes or keeps columns based upon user provided values" in info["citation_text"]
    assert "header names" in info["search_aliases"]
    assert info["version"] == "1.0"


def test_column_remove_by_header_renders_remove_keep_commands_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("column_remove_by_header")
    helper = _galaxy_helper(tmp_path, "column_remove_by_header.py") / "column_remove_by_header.py"
    quoted = shlex.quote(str(helper))
    inputs = {
        "input_tabular": "input table.tsv",
        "headers": ["a", "\\xf6"],
        "output": "/work/column_remove_by_header",
    }

    with pytest.raises(ValueError, match="needs the helper script column_remove_by_header.py"):
        node_class.render_command(inputs)
    assert node_class.render_command({**inputs, "script_path": str(helper)}) == (
        f"python {quoted} -i 'input table.tsv' "
        "-o /work/column_remove_by_header/output_tabular.tsv -d '\t' -s '#' --unicode-escaped-cols "
        "--columns a '\\xf6'"
    )

    assert node_class.render_command(
        {
            "input_tabular": "input.tsv",
            "headers": "a,KEY",
            "keep_columns": True,
            "strip_characters": "",
            "delimiter": ",",
            "script_path": str(helper),
            "output": "/work/column_remove_by_header",
        }
    ) == (
        f"python {quoted} -i input.tsv "
        "-o /work/column_remove_by_header/output_tabular.tsv -d , --keep -s '' "
        "--unicode-escaped-cols --columns a KEY"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "column_remove_by_header" / "output_tabular.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "input_tabular is required"
    assert node_class.VALIDATE_INPUTS({"input_tabular": "input.tsv"}) == "at least one header is required"
    assert node_class.VALIDATE_INPUTS({"input_tabular": "input.tsv", "headers": []}) == "at least one header is required"
    assert node_class.VALIDATE_INPUTS({"input_tabular": "input.tsv", "headers": ["a"], "delimiter": ""}) == (
        "delimiter is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_tabular": "input.tsv", "headers": ["a"], "delimiter": "\xf6"}) == (
        "delimiter must contain only ASCII characters"
    )
    assert node_class.VALIDATE_INPUTS({"input_tabular": "input.tsv", "headers": ["a"]}) is True


def test_column_order_header_sort_exposes_galaxy_metadata_without_citations() -> None:
    info = shared_builtin_registry().object_info()["column_order_header_sort"]

    assert info["display_name"] == "Sort Column Order"
    assert info["category"] == "data_transform"
    assert info["description"] == "Reorder tabular columns by sorted header values, with an optional identifier column first."
    assert info["input"]["required"]["input_tabular"][0] == "TSV"
    assert info["input"]["optional"]["key_column"][1]["default"] == 0
    assert info["input"]["optional"]["key_column"][1]["min"] == 0
    assert info["input"]["optional"]["delimiter"][1]["default"] == "\\t"
    assert info["input"]["optional"]["script_path"][1]["default"] == "column_order_header_sort.py"
    assert info["input"]["optional"]["script_path"][1]["advanced"] is True
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output_tabular"]
    assert info["required_executables"] == ["python", "gawk"]
    assert info["required_conda_packages"] == ["python", "gawk"]
    assert info["documentation_url"] == (
        "https://github.com/galaxyproject/tools-iuc/tree/main/tools/column_order_header_sort"
    )
    assert info["citation_dois"] == []
    assert info["citation_urls"] == [
        "https://github.com/galaxyproject/tools-iuc/tree/main/tools/column_order_header_sort"
    ]
    assert "Reorders a file's columns by sorted value of header fields" in info["citation_text"]
    assert "sorted header fields" in info["search_aliases"]
    assert info["version"] == "0.0.1"


def test_column_order_header_sort_renders_commands_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("column_order_header_sort")
    helper = _galaxy_helper(tmp_path, "column_order_header_sort.py") / "column_order_header_sort.py"
    quoted = shlex.quote(str(helper))
    inputs = {
        "input_tabular": "input table.tsv",
        "key_column": 1,
        "output": "/work/column_order_header_sort",
    }

    with pytest.raises(ValueError, match="needs the helper script column_order_header_sort.py"):
        node_class.render_command(inputs)
    assert node_class.render_command({**inputs, "script_path": str(helper)}) == (
        f"python {quoted} 'input table.tsv' "
        "/work/column_order_header_sort/output_tabular.tsv '\t' 1"
    )

    assert node_class.render_command(
        {
            "input_tabular": "input.csv",
            "key_column": 0,
            "delimiter": ",",
            "script_path": str(helper),
            "output": "/work/column_order_header_sort",
        }
    ) == f"python {quoted} input.csv /work/column_order_header_sort/output_tabular.tsv , None"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "column_order_header_sort" / "output_tabular.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "input_tabular is required"
    assert node_class.VALIDATE_INPUTS({"input_tabular": "input.tsv", "key_column": "x"}) == (
        "key_column must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"input_tabular": "input.tsv", "key_column": -1}) == (
        "key_column must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"input_tabular": "input.tsv", "delimiter": ""}) == "delimiter is required"
    assert node_class.VALIDATE_INPUTS({"input_tabular": "input.tsv", "delimiter": "\xf6"}) == (
        "delimiter must contain only ASCII characters"
    )
    assert node_class.VALIDATE_INPUTS({"input_tabular": "input.tsv"}) is True


def test_datamash_nodes_expose_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()

    ops = info["datamash_ops"]
    assert ops["display_name"] == "Datamash"
    assert ops["category"] == "data_transform"
    assert ops["description"] == "Perform statistical and text operations on tabular data, optionally grouped by fields."
    assert ops["output"] == ["TSV"]
    assert ops["output_name"] == ["out_file"]
    assert ops["required_executables"] == ["datamash"]
    assert ops["required_conda_packages"] == ["datamash"]
    assert ops["documentation_url"] == "https://www.gnu.org/software/datamash/manual/"
    assert ops["citation_dois"] == []
    assert ops["citation_urls"] == ["https://www.gnu.org/software/datamash/"]
    assert "GNU Datamash" in ops["citation_text"]
    assert "BioNodulo builtin" in ops["search_aliases"]
    assert "group by fields" in ops["search_aliases"]
    assert ops["input"]["required"]["in_file"][0] == "TSV"
    assert ops["input"]["optional"]["operations"][0] == "JSON"
    assert ops["input"]["optional"]["operations"][1]["is_list"] is True
    assert ops["input"]["optional"]["op_name"][1]["options"][:4] == ["count", "sum", "min", "max"]
    assert ops["input"]["optional"]["grouping"][1]["default"] == ""
    assert ops["input"]["optional"]["need_sort"][0] == "BOOLEAN"
    assert ops["input"]["optional"]["narm"][0] == "BOOLEAN"
    assert ops["input"]["optional"]["input_ext"][1]["options"] == ["tabular", "tsv", "csv"]

    transpose = info["datamash_transpose"]
    assert transpose["display_name"] == "Transpose"
    assert transpose["category"] == "data_transform"
    assert transpose["description"] == "Transpose rows and columns in a tabular or CSV file with GNU Datamash."
    assert transpose["required_conda_packages"] == ["datamash", "coreutils"]
    assert transpose["required_executables"] == ["datamash", "split", "paste"]
    assert transpose["citation_urls"] == ["https://www.gnu.org/software/datamash/"]
    assert transpose["input"]["optional"]["input_ext"][1]["options"] == ["tabular", "tsv", "csv"]
    assert transpose["input"]["optional"]["large_file_mode"][0] == "BOOLEAN"

    reverse = info["datamash_reverse"]
    assert reverse["display_name"] == "Reverse"
    assert reverse["category"] == "data_transform"
    assert reverse["description"] == "Reverse column order in a tabular or CSV file with GNU Datamash."
    assert reverse["required_conda_packages"] == ["datamash"]
    assert reverse["required_executables"] == ["datamash"]
    assert reverse["citation_urls"] == ["https://www.gnu.org/software/datamash/"]
    assert reverse["input"]["required"]["in_file"][0] == "TSV"


def test_datamash_ops_renders_grouped_operations_csv_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("datamash_ops")

    assert node_class.render_command(
        {
            "in_file": "scores.csv",
            "input_ext": "csv",
            "grouping": "2",
            "header_in": True,
            "header_out": True,
            "need_sort": True,
            "print_full_line": True,
            "ignore_case": True,
            "narm": True,
            "operations": [{"op_name": "sum", "op_column": 3}, {"op_name": "mean", "op_column": 3}],
            "output": "/work/datamash_ops",
        }
    ) == (
        "datamash --header-in --header-out --sort --full --ignore-case --narm -t , --output-delimiter '\t' "
        "--group 2 sum 3 mean 3 < scores.csv > /work/datamash_ops/out_file.tsv"
    )
    assert node_class.render_command(
        {"in_file": "table.tsv", "operations": [{"op_name": "count", "op_column": 1}], "output": "/work/datamash_ops"}
    ) == "datamash count 1 < table.tsv > /work/datamash_ops/out_file.tsv"
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "datamash_ops" / "out_file.tsv"]


def test_datamash_transpose_and_reverse_render_commands_and_outputs(tmp_path: Path) -> None:
    transpose = _node_class("datamash_transpose")
    reverse = _node_class("datamash_reverse")

    assert transpose.render_command({"in_file": "matrix.csv", "input_ext": "csv", "output": "/work/datamash_transpose"}) == (
        "datamash transpose -t , --output-delimiter '\t' < matrix.csv > /work/datamash_transpose/out_file.tsv"
    )
    assert transpose.render_command(
        {"in_file": "large matrix.tsv", "large_file_mode": True, "chunk_count": 4, "output": "/work/datamash_transpose"}
    ) == (
        "split -n l/4 'large matrix.tsv' split_input_ && "
        "for chunk in $(ls split_input*); do datamash transpose < $chunk > ${chunk}_transposed; done && "
        "paste split_input_*_transposed > /work/datamash_transpose/out_file.tsv"
    )
    assert reverse.render_command({"in_file": "matrix.tsv", "input_ext": "tsv", "output": "/work/datamash_reverse"}) == (
        "datamash reverse < matrix.tsv > /work/datamash_reverse/out_file.tsv"
    )
    assert reverse.render_command({"in_file": "matrix.csv", "input_ext": "csv", "output": "/work/datamash_reverse"}) == (
        "datamash reverse -t , --output-delimiter '\t' < matrix.csv > /work/datamash_reverse/out_file.tsv"
    )
    assert transpose.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "datamash_transpose" / "out_file.tsv"]
    assert reverse.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "datamash_reverse" / "out_file.tsv"]


def test_datamash_nodes_validate_inputs_operations_and_ranges() -> None:
    ops = _node_class("datamash_ops")
    transpose = _node_class("datamash_transpose")
    reverse = _node_class("datamash_reverse")

    assert ops.VALIDATE_INPUTS({}) == "in_file is required"
    assert ops.VALIDATE_INPUTS({"in_file": "scores.tsv", "operations": ["count"]}) == "at least one operation is required"
    assert ops.VALIDATE_INPUTS({"in_file": "scores.tsv", "operations": []}) is True
    assert ops.VALIDATE_INPUTS({"in_file": "scores.tsv", "grouping": "1,a"}) == (
        "grouping must be a comma-separated list of integer fields"
    )
    assert ops.VALIDATE_INPUTS({"in_file": "scores.tsv", "operations": [{"op_name": "bad", "op_column": 3}]}) == (
        "op_name must be one of: count, sum, min, max, absmin, absmax, mean, pstdev, sstdev, median, q1, q3, iqr, mad, pvar, svar, sskew, pskew, skurt, pkurt, jarque, dpo, mode, antimode, rand, unique, collapse, countunique"
    )
    assert ops.VALIDATE_INPUTS({"in_file": "scores.tsv", "operations": [{"op_name": "sum", "op_column": 0}]}) == (
        "op_column must be greater than or equal to 1"
    )
    assert ops.VALIDATE_INPUTS({"in_file": "scores.tsv", "input_ext": "xlsx"}) == (
        "input_ext must be one of: tabular, tsv, csv"
    )
    assert ops.VALIDATE_INPUTS({"in_file": "scores.tsv", "operations": [{"op_name": "sum", "op_column": 3}]}) is True

    assert transpose.VALIDATE_INPUTS({}) == "in_file is required"
    assert transpose.VALIDATE_INPUTS({"in_file": "matrix.tsv", "chunk_count": 0}) == (
        "chunk_count must be greater than or equal to 1"
    )
    assert transpose.VALIDATE_INPUTS({"in_file": "matrix.tsv"}) is True
    assert reverse.VALIDATE_INPUTS({}) == "in_file is required"
    assert reverse.VALIDATE_INPUTS({"in_file": "matrix.tsv"}) is True


def test_column_maker_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["Add_a_column1"]

    assert info["display_name"] == "Compute on rows"
    assert info["category"] == "data_transform"
    assert info["description"] == "Compute one or more expressions on each tabular row and add, insert, or replace columns."
    assert info["input"]["required"]["input"][0] == "TSV"
    assert info["input"]["optional"]["expressions"][0] == "JSON"
    assert info["input"]["optional"]["expressions"][1]["default"] == []
    assert info["input"]["optional"]["expressions"][1]["is_list"] is True
    assert info["input"]["optional"]["cond"][1]["default"] == "c3-c2"
    assert info["input"]["optional"]["add_column_mode"][1]["options"] == ["", "I", "R"]
    assert info["input"]["optional"]["header_lines_select"][1]["options"] == ["no", "yes"]
    assert info["input"]["optional"]["avoid_scientific_notation"][1]["default"] is False
    assert info["input"]["optional"]["auto_col_types"][1]["default"] is True
    assert info["input"]["optional"]["fail_on_non_existent_columns"][1]["default"] is True
    assert info["input"]["optional"]["non_computable_action"][1]["default"] == "--fail-on-non-computable"
    assert info["input"]["optional"]["script_path"][1]["default"] == "column_maker.py"
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["out_file1"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["python", "numpy"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/column_maker"
    assert info["citation_dois"] == ["10.1093/nar/gkae410"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/nar/gkae410"]
    assert "Galaxy platform for accessible" in info["citation_text"]
    assert "computed columns" in info["search_aliases"]


def test_column_maker_renders_default_append_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("Add_a_column1")
    inputs = {"input": "intervals.bed", "column_types": "str,int,int,str", "output": "/work/Add_a_column1"}

    with pytest.raises(ValueError, match="needs the helper script column_maker.py"):
        node_class.render_command(inputs)
    helper = _galaxy_helper(tmp_path, "column_maker.py") / "column_maker.py"
    assert node_class.render_command({**inputs, "script_path": str(helper)}) == (
        "mkdir -p /work/Add_a_column1 && printf '%s\\n' 'c3-c2;;' > /work/Add_a_column1/expressions.txt && "
        f"python {shlex.quote(str(helper))} --column-types str,int,int,str --file /work/Add_a_column1/expressions.txt "
        "--fail-on-non-existent-columns --fail-on-non-computable intervals.bed /work/Add_a_column1/out_file1.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "Add_a_column1" / "out_file1.tsv"]


def test_column_maker_renders_header_multiple_expressions_and_error_defaults(tmp_path: Path) -> None:
    node_class = _node_class("Add_a_column1")
    helper = _galaxy_helper(tmp_path, "column_maker.py") / "column_maker.py"

    assert node_class.render_command(
        {
            "input": "olympics data.tsv",
            "column_types": "str,str,str,int,int,int,int,int",
            "header_lines_select": "yes",
            "expressions": [
                {
                    "cond": "int(c8) / (int(c7) * int(c7)) * 10000",
                    "mode": "",
                    "new_column_name": "BMI",
                },
                {
                    "cond": "round(c4*1)",
                    "mode": "R",
                    "pos": 4,
                    "new_column_name": "rounded_score",
                },
            ],
            "avoid_scientific_notation": True,
            "auto_col_types": False,
            "fail_on_non_existent_columns": False,
            "non_computable_action": "--non-computable-default",
            "non_computable_default": "NA",
            "script_path": str(helper),
            "output": "/work/Add_a_column1",
        }
    ) == (
        "mkdir -p /work/Add_a_column1 && printf '%s\\n' "
        "'int(c8) / (int(c7) * int(c7)) * 10000;;BMI' 'round(c4*1);4R;rounded_score' "
        f"> /work/Add_a_column1/expressions.txt && python {shlex.quote(str(helper))} "
        "--column-types str,str,str,str,str,str,str,str --avoid-scientific-notation --header "
        "--file /work/Add_a_column1/expressions.txt --non-computable-default NA 'olympics data.tsv' "
        "/work/Add_a_column1/out_file1.tsv"
    )


def test_column_maker_validates_required_inputs_actions_and_options() -> None:
    node_class = _node_class("Add_a_column1")

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "table.tsv", "column_types": ""}) == "column_types is required"
    assert node_class.VALIDATE_INPUTS({"input": "table.tsv", "column_types": "str", "add_column_mode": "bad"}) == (
        "add_column_mode must be one of: , I, R"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input": "table.tsv", "column_types": "str", "add_column_mode": "I", "pos": 0}
    ) == "pos must be at least 1 when inserting or replacing"
    assert node_class.VALIDATE_INPUTS(
        {"input": "table.tsv", "column_types": "str", "header_lines_select": "maybe"}
    ) == "header_lines_select must be one of: no, yes"
    assert node_class.VALIDATE_INPUTS(
        {"input": "table.tsv", "column_types": "str", "non_computable_action": "bad"}
    ) == (
        "non_computable_action must be one of: --fail-on-non-computable, --skip-non-computable, "
        "--keep-non-computable, --non-computable-blank, --non-computable-default"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "input": "table.tsv",
            "column_types": "str",
            "expressions": [{"cond": "c1", "mode": "R", "pos": 1, "new_column_name": "fixed"}],
            "header_lines_select": "yes",
        }
    ) is True


def test_calculate_numeric_param_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["calculate_numeric_param"]

    assert info["display_name"] == "Calculate numeric parameter value"
    assert info["category"] == "data_transform"
    assert info["description"] == "Calculate an integer or floating-point parameter from simple arithmetic components."
    assert info["input"]["required"]["components"][0] == "JSON"
    assert info["input"]["required"]["components"][1]["is_list"] is True
    assert info["input"]["optional"]["component_value"][0] == "FLOAT"
    assert info["input"]["optional"]["arith"][1]["options"] == ["+", "-", "*", "/", "**", "%", ""]
    assert info["input"]["optional"]["output_type"][1]["default"] == "integer"
    assert info["input"]["optional"]["output_type"][1]["options"] == ["integer", "float"]
    assert info["output"] == ["FLOAT", "INT"]
    assert info["output_name"] == ["float_param", "integer_param"]
    assert info["required_executables"] == []
    assert info["required_conda_packages"] == []
    assert info["documentation_url"] == (
        "https://github.com/galaxyproject/tools-iuc/tree/main/tools/calculate_numeric_param"
    )
    assert info["citation_dois"] == []
    assert info["citation_urls"] == [
        "https://github.com/galaxyproject/tools-iuc/tree/main/tools/calculate_numeric_param"
    ]
    assert "Galaxy calculate_numeric_param expression tool" in info["citation_text"]
    assert "arithmetic parameter" in info["search_aliases"]


def test_calculate_numeric_param_runs_components_and_output_modes() -> None:
    node_class = _node_class("calculate_numeric_param")

    integer_result = asyncio.run(
        node_class().run(
            components=[
                {"param_type": {"select_param_type": "float", "component_value": 1.5}, "arith": "*"},
                {"param_type": {"select_param_type": "float", "component_value": 1.5}, "arith": ""},
            ],
            output_type="integer",
        )
    )
    assert integer_result == (2.0, 2)

    float_result = asyncio.run(
        node_class().run(
            components=[
                {"param_type": {"select_param_type": "integer", "component_value": 2}, "arith": "**"},
                {"param_type": {"select_param_type": "integer", "component_value": 3}, "arith": "+"},
                {"param_type": {"select_param_type": "float", "component_value": 0.5}, "arith": ""},
            ],
            output_type="float",
        )
    )
    assert float_result == (8.5, 8)


def test_calculate_numeric_param_validates_components_and_operators() -> None:
    node_class = _node_class("calculate_numeric_param")

    assert node_class.VALIDATE_INPUTS({}) == "at least two components are required"
    assert node_class.VALIDATE_INPUTS({"components": [{"component_value": 1}, {"component_value": 2}]}) is True
    assert node_class.VALIDATE_INPUTS({"components": [{"component_value": 1}, {"component_value": 2}], "output_type": "bad"}) == (
        "output_type must be one of: integer, float"
    )
    assert node_class.VALIDATE_INPUTS(
        {"components": [{"component_value": 1, "arith": "x"}, {"component_value": 2}]}
    ) == "component arithmetic operator must be one of: +, -, *, /, **, %, "
    assert node_class.VALIDATE_INPUTS({"components": [{"component_value": 1}, {"component_value": "two"}]}) == (
        "component_value must be numeric"
    )
    assert node_class.VALIDATE_INPUTS({"components": [{"component_value": 1}, {"component_value": 0}], "arith": "/"}) is True
    assert node_class.VALIDATE_INPUTS(
        {"components": [{"component_value": 1, "arith": "/"}, {"component_value": 0, "arith": ""}]}
    ) == "division by zero is not allowed"


def test_compose_text_param_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["compose_text_param"]

    assert info["display_name"] == "Compose text parameter value"
    assert info["category"] == "data_transform"
    assert info["description"] == "Concatenate text, integer, and float parameters into a workflow text value."
    assert info["input"]["required"]["components"][0] == "JSON"
    assert info["input"]["required"]["components"][1]["is_list"] is True
    assert info["input"]["optional"]["select_param_type"][1]["options"] == ["text", "integer", "float"]
    assert info["input"]["optional"]["component_value"][0] == "STRING"
    assert info["output"] == ["STRING"]
    assert info["output_name"] == ["out1"]
    assert info["required_executables"] == []
    assert info["required_conda_packages"] == []
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/compose_text_param"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/galaxyproject/tools-iuc/tree/main/tools/compose_text_param"]
    assert "concatenates each parameter value" in info["citation_text"]
    assert "workflow text parameter" in info["search_aliases"]
    assert info["version"] == "0.1.1"


def test_compose_text_param_runs_components_with_nested_galaxy_conditionals() -> None:
    node_class = _node_class("compose_text_param")

    result = asyncio.run(
        node_class().run(
            components=[
                {"param_type": {"select_param_type": "text", "component_value": "Text: "}},
                {"param_type": {"select_param_type": "text", "component_value": "value,"}},
                {"param_type": {"select_param_type": "text", "component_value": " Integer: "}},
                {"param_type": {"select_param_type": "integer", "component_value": 1}},
                {"param_type": {"select_param_type": "text", "component_value": ", Float: "}},
                {"param_type": {"select_param_type": "float", "component_value": 1.5}},
            ]
        )
    )
    assert result == ("Text: value, Integer: 1, Float: 1.5",)

    flat_result = asyncio.run(
        node_class().run(
            components=[
                {"select_param_type": "text", "component_value": "Text: "},
                {"select_param_type": "text", "component_value": "value with; > & and !"},
            ]
        )
    )
    assert flat_result == ("Text: value with; > & and !",)


def test_compose_text_param_validates_components_and_parameter_types() -> None:
    node_class = _node_class("compose_text_param")

    assert node_class.VALIDATE_INPUTS({}) == "at least one component is required"
    assert node_class.VALIDATE_INPUTS({"components": [{"component_value": "x", "select_param_type": "bad"}]}) == (
        "select_param_type must be one of: text, integer, float"
    )
    assert node_class.VALIDATE_INPUTS({"components": [{"select_param_type": "text"}]}) == "component_value is required"
    assert node_class.VALIDATE_INPUTS({"components": [{"select_param_type": "integer", "component_value": "1.2"}]}) == (
        "integer component_value must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"components": [{"select_param_type": "float", "component_value": "x"}]}) == (
        "float component_value must be numeric"
    )
    assert node_class.VALIDATE_INPUTS({"components": [{"select_param_type": "text", "component_value": "ok"}]}) is True


def test_compose_text_param_single_component_is_used_when_components_is_empty() -> None:
    node_class = _node_class("compose_text_param")

    assert node_class.VALIDATE_INPUTS({"components": [], "select_param_type": "text", "component_value": "abc"}) is True
    assert asyncio.run(node_class().run(components=[], select_param_type="text", component_value="abc")) == ("abc",)
    assert asyncio.run(node_class().run(components=[], select_param_type="integer", component_value="7")) == ("7",)
    assert asyncio.run(
        node_class().run(
            components=[{"select_param_type": "text", "component_value": "x"}], component_value="ignored"
        )
    ) == ("x",)
    assert node_class.VALIDATE_INPUTS({"components": [], "select_param_type": "integer", "component_value": "1.5"}) == (
        "integer component_value must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"components": [], "component_value": ""}) == "at least one component is required"


def test_calculate_numeric_param_single_value_inputs_do_not_replace_components() -> None:
    node_class = _node_class("calculate_numeric_param")
    inputs = node_class.INPUT_TYPES()["optional"]

    assert "no effect" in inputs["component_value"][1]["description"]
    assert "no effect" in inputs["arith"][1]["description"]
    assert node_class.VALIDATE_INPUTS({"components": [], "component_value": 5, "arith": "+"}) == (
        "at least two components are required"
    )


def test_compress_file_exposes_galaxy_metadata_without_citations() -> None:
    info = shared_builtin_registry().object_info()["compress_file"]

    assert info["display_name"] == "Compress file(s)"
    assert info["category"] == "data_transform"
    assert info["description"] == "Compress a dataset with gzip, preserving the original content in a .gz file."
    assert info["input"]["required"]["input"][0] == "FILE"
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["output_file"]
    assert info["required_executables"] == ["gzip"]
    assert info["required_conda_packages"] == ["gzip"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/compress_file"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/galaxyproject/tools-iuc/tree/main/tools/compress_file"]
    assert "Compress files with gzip" in info["citation_text"]
    assert "gzip compression" in info["search_aliases"]
    assert info["version"] == "0.1.0"


def test_compress_file_renders_gzip_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("compress_file")

    assert node_class.render_command({"input": "table 1.csv", "output": "/work/compress_file"}) == (
        "gzip -cf 'table 1.csv' > /work/compress_file/output_file.gz"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "compress_file" / "output_file.gz",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "table.csv"}) is True


def test_collection_column_join_exposes_galaxy_metadata_without_citations() -> None:
    info = shared_builtin_registry().object_info()["collection_column_join"]

    assert info["display_name"] == "Column join"
    assert info["category"] == "data_transform"
    assert info["description"] == "Join multiple tabular datasets together on an identifier field."
    assert info["input"]["required"]["input_tabular"][0] == "JSON"
    assert info["input"]["required"]["input_tabular"][1]["is_list"] is True
    assert info["input"]["optional"]["identifier_column"][1]["default"] == 1
    assert info["input"]["optional"]["identifier_column"][1]["min"] == 0
    assert info["input"]["optional"]["has_header"][1]["default"] == 0
    assert info["input"]["optional"]["old_col_in_header"][1]["default"] is True
    assert info["input"]["optional"]["fill_char"][1]["default"] == "."
    assert info["input"]["optional"]["include_outputs"][1]["options"] == ["output_shell_script"]
    assert info["output"] == ["TSV", "TXT"]
    assert info["output_name"] == ["tabular_output", "script_output"]
    assert info["required_executables"] == ["sh", "awk", "sort", "join", "paste", "head", "tail"]
    assert info["required_conda_packages"] == ["coreutils"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/collection_column_join"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/galaxyproject/tools-iuc/tree/main/tools/collection_column_join"]
    assert "Joins lists of tabular datasets together on a field" in info["citation_text"]
    assert "join tabular datasets" in info["search_aliases"]
    assert info["version"] == "0.0.3"


def test_collection_column_join_renders_script_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("collection_column_join")

    command = node_class.render_command(
        {
            "input_tabular": [
                {"element_identifier": "in_1.tabular", "path": "/data/in 1.tabular"},
                {"element_identifier": "in_2.tabular", "path": "/data/in_2.tabular"},
                {"element_identifier": "in_3.tabular", "path": "/data/in_3.tabular"},
            ],
            "identifier_column": 1,
            "has_header": 1,
            "old_col_in_header": True,
            "fill_char": ".",
            "include_outputs": ["output_shell_script"],
            "output": "/work/collection_column_join",
        }
    )
    assert command.startswith(
        "mkdir -p /work/collection_column_join && "
        "cat > /work/collection_column_join/collection_column_join.sh <<'SH'\n"
        "#!/bin/sh\n"
        "touch header0.tmp &&\n"
        "touch output0.tmp &&\n"
    )
    assert (
        "head -n 1 '/data/in 1.tabular' | BIONODULO_COLUMN_LABEL=in_1.tabular awk '{ n = split($0,arr,\"\\t\"); "
        "ctr=1; for(i=1;i<=n;i++){ if( i != 1 ){ if( ctr > 1) {printf(\"\\t\")}; "
        "printf( \"%s_%s\", ENVIRON[\"BIONODULO_COLUMN_LABEL\"], arr[i] ); ctr++ } }; printf( \"\\n\" ); }' "
        "> input_header.tmp &&"
    ) in command
    assert (
        "LC_ALL=C join -o auto -a 1 -a 2 -1 1 -2 1 -t \"\t\" -e '.' output1.tmp input_file.tmp "
        "> output0.tmp &&"
    ) in command
    assert 'cat header1.tmp output1.tmp > "/work/collection_column_join/tabular_output.tsv"\n' in command
    assert command.endswith(
        "SH\n"
        "cp /work/collection_column_join/collection_column_join.sh "
        "/work/collection_column_join/script_output.txt && "
        "cd /work/collection_column_join && sh collection_column_join.sh"
    )

    no_header_command = node_class.render_command(
        {
            "input_tabular": "a.tsv,b.tsv",
            "identifier_column": 1,
            "has_header": 0,
            "old_col_in_header": False,
            "fill_char": "NA",
            "output": "/work/join_no_header",
        }
    )
    assert "BIONODULO_COLUMN_LABEL=a.tsv awk '" in no_header_command
    assert 'printf( "%s", ENVIRON["BIONODULO_COLUMN_LABEL"]); ctr++' in no_header_command
    assert 'echo "#KEY" > header0.tmp &&' in no_header_command
    assert "script_output.txt" not in no_header_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "collection_column_join" / "tabular_output.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"include_outputs": ["output_shell_script"]}, tmp_path) == [
        tmp_path / "collection_column_join" / "tabular_output.tsv",
        tmp_path / "collection_column_join" / "script_output.txt",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "at least two input_tabular files are required"
    assert node_class.VALIDATE_INPUTS({"input_tabular": ["one.tsv"]}) == "at least two input_tabular files are required"
    assert node_class.VALIDATE_INPUTS({"input_tabular": ["one.tsv", "two.tsv"], "identifier_column": -1}) == (
        "identifier_column must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"input_tabular": ["one.tsv", "two.tsv"], "has_header": -1}) == (
        "has_header must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"input_tabular": ["one.tsv", "two.tsv"], "fill_char": ""}) == (
        "fill_char is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_tabular": ["one.tsv", "two.tsv"], "include_outputs": ["bad_output"]}
    ) == "include_outputs must be one of: output_shell_script"
    assert node_class.VALIDATE_INPUTS({"input_tabular": ["one.tsv", "two.tsv"]}) is True


def test_collection_column_join_executes_coreutils_script_with_literal_tab_delimiters(tmp_path: Path) -> None:
    node_class = _node_class("collection_column_join")
    input_a = tmp_path / "in_a.tsv"
    input_b = tmp_path / "in_b.tsv"
    # The inputs as the tools write them: with LF, also on Windows.
    input_a.write_bytes(b"#KEY\tc2\tc3\none\tA1\tA2\ntwo\tA3\tA4\n")
    input_b.write_bytes(b"#KEY\tc2\tc3\none\tB1\tB2\ntwo\tB3\tB4\n")
    output_dir = tmp_path / "out"
    command = node_class.render_command(
        {
            "input_tabular": [
                {"element_identifier": "in_a.tsv", "path": str(input_a)},
                {"element_identifier": "in_b.tsv", "path": str(input_b)},
            ],
            "identifier_column": 1,
            "has_header": 1,
            "old_col_in_header": True,
            "fill_char": ".",
            "output": str(output_dir),
        }
    )

    subprocess.run([posix_shell_program(), "-c", command], check=True, cwd=tmp_path)

    assert (output_dir / "tabular_output.tsv").read_text(encoding="utf-8") == (
        "#KEY\tin_a.tsv_c2\tin_a.tsv_c3\tin_b.tsv_c2\tin_b.tsv_c3\n"
        "one\tA1\tA2\tB1\tB2\n"
        "two\tA3\tA4\tB3\tB4\n"
    )


def test_collection_element_identifiers_exposes_galaxy_metadata_without_citations() -> None:
    info = shared_builtin_registry().object_info()["collection_element_identifiers"]

    assert info["display_name"] == "Extract element identifiers"
    assert info["category"] == "data_transform"
    assert info["description"] == "Extract top-level element identifiers from a list or list:paired collection."
    assert info["input"]["required"]["input_collection"][0] == "JSON"
    assert info["input"]["required"]["input_collection"][1]["is_list"] is True
    assert info["output"] == ["TXT"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == []
    assert info["required_conda_packages"] == []
    assert info["documentation_url"] == (
        "https://github.com/galaxyproject/tools-iuc/tree/main/tools/collection_element_identifiers"
    )
    assert info["citation_dois"] == []
    assert info["citation_urls"] == [
        "https://github.com/galaxyproject/tools-iuc/tree/main/tools/collection_element_identifiers"
    ]
    assert "Extracts the element identifiers" in info["citation_text"]
    assert "list:paired collection" in info["search_aliases"]
    assert info["version"] == "0.0.3"


def test_collection_element_identifiers_runs_collections_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("collection_element_identifiers")

    assert asyncio.run(
        node_class().run(
            input_collection=[
                {"element_identifier": "e1", "path": "simple_line.txt"},
                {"element_identifier": "e2", "path": "simple_line.txt"},
                {"element_identifier": "e3", "path": "simple_line.txt"},
            ]
        )
    ) == ("e1\ne2\ne3\n",)
    assert asyncio.run(
        node_class().run(
            input_collection=[
                {"name": "pair1", "elements": [{"name": "forward"}, {"name": "reverse"}]},
                {"name": "pair2", "elements": [{"name": "forward"}, {"name": "reverse"}]},
            ]
        )
    ) == ("pair1\npair2\n",)
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "collection_element_identifiers" / "output.txt",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "input_collection is required"
    assert node_class.VALIDATE_INPUTS({"input_collection": []}) == "input_collection is required"
    assert node_class.VALIDATE_INPUTS({"input_collection": [{"path": "sample.fastq"}]}) == (
        "each collection element requires an identifier"
    )
    assert node_class.VALIDATE_INPUTS({"input_collection": ["sample_A"]}) is True
