from __future__ import annotations

import builtins
import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

from bionodulo.converter import cwl_node_runner
from bionodulo.converter.cwl_converter import export_to_cwl
from bionodulo.converter.galaxy_converter import export_to_galaxy
from bionodulo.converter.nextflow_converter import export_to_nextflow, import_from_nextflow
from bionodulo.converter.snakemake_converter import export_to_snakemake
from bionodulo.workflow.export import export_workflow


def _workflow(node_type: str) -> dict:
    return {
        "id": "export-test",
        "name": "Export Test",
        "nodes": [
            {
                "id": "qc",
                "type": node_type,
                "widgets": {},
                "outputs": {
                    "report_dir": {"path": "results/qc/report_dir_output"},
                },
                "meta": {},
            }
        ],
        "edges": [],
    }


def _frontend_connected_workflow() -> dict:
    return {
        "id": "frontend-export-test",
        "name": "Frontend Export Test",
        "nodes": [
            {
                "id": "qc",
                "type": "fastqc",
                "widgets": {},
                "outputs": {
                    "report_dir": {"path": "results/qc/report_dir_output"},
                },
                "meta": {},
            },
            {
                "id": "summary",
                "type": "multiqc",
                "widgets": {},
                "inputs": {"reports": {"type": "FILE"}},
                "outputs": {
                    "report": {"path": "results/summary/report_output"},
                    "data_dir": {"path": "results/summary/data_dir_output"},
                },
                "meta": {},
            },
        ],
        "edges": [
            {
                "id": "edge-qc-summary",
                "from": {"node": "qc", "output": "report_dir"},
                "to": {"node": "summary", "input": "reports"},
            }
        ],
    }


def _frontend_node_info_output_workflow() -> dict:
    workflow = _frontend_connected_workflow()
    for node in workflow["nodes"]:
        node.pop("outputs", None)
        node["node_info"] = ({"return_names": ["report_dir"], "return_types": ["QC_REPORT_DIR"]}
                             if node["type"] == "fastqc" else
                             {"return_names": ["report", "data_dir"],
                              "return_types": ["HTML_REPORT", "DIRECTORY"]})
    return workflow


def _normalize_data_workflow() -> dict:
    return {
        "id": "normalize-export-test",
        "name": "Normalize Export Test",
        "nodes": [
            {
                "id": "norm",
                "type": "normalize_data",
                "inputs": {"table": {"type": "FILE"}},
                "widgets": {
                    "method": "min_max",
                    "id_columns": "gene",
                    "axis": "columns",
                    "output_type": "TSV",
                },
                "outputs": {"normalized_table": {"path": "results/norm/normalized.tsv"}},
                "meta": {},
            }
        ],
        "edges": [],
    }


def _extract_columns_workflow() -> dict:
    return {
        "id": "extract-export-test",
        "name": "Extract Export Test",
        "nodes": [
            {
                "id": "extract",
                "type": "extract_columns",
                "inputs": {"table": {"type": "FILE"}},
                "widgets": {
                    "columns": "status,sample",
                    "rename_map": "status:qc_status",
                    "delimiter": "tsv",
                },
                "outputs": {"extracted_table": {"path": "results/extract/extracted.tsv"}},
                "meta": {},
            }
        ],
        "edges": [],
    }


def _replace_text_workflow() -> dict:
    return {
        "id": "replace-export-test",
        "name": "Replace Export Test",
        "nodes": [
            {
                "id": "replace",
                "type": "replace_text",
                "inputs": {"file": {"type": "FILE"}},
                "widgets": {
                    "search": "chr",
                    "replace": "chrom",
                    "case_sensitive": False,
                    "whole_word": True,
                },
                "outputs": {"replaced_file": {"path": "results/replace/replaced.txt"}},
                "meta": {},
            }
        ],
        "edges": [],
    }


def _filter_rows_workflow() -> dict:
    return {
        "id": "filter-export-test",
        "name": "Filter Export Test",
        "nodes": [
            {
                "id": "filter",
                "type": "filter_rows",
                "inputs": {"table": {"type": "FILE"}},
                "widgets": {
                    "column": "depth",
                    "operator": ">=",
                    "value": "10",
                    "delimiter": "tsv",
                    "output_type": "TSV",
                },
                "outputs": {"filtered_table": {"path": "results/filter/filtered.tsv"}},
                "meta": {},
            }
        ],
        "edges": [],
    }


def _merge_tables_workflow() -> dict:
    return {
        "id": "merge-export-test",
        "name": "Merge Export Test",
        "nodes": [
            {
                "id": "merge",
                "type": "merge_tables",
                "inputs": {
                    "table_a": {"type": "FILE"},
                    "table_b": {"type": "FILE"},
                },
                "widgets": {
                    "join_key": "gene",
                    "join_type": "left",
                    "delimiter": "tsv",
                    "output_type": "TSV",
                },
                "outputs": {"merged_table": {"path": "results/merge/merged.tsv"}},
                "meta": {},
            }
        ],
        "edges": [],
    }


def _cwl_runner_command(tool: dict, replacements: dict[str, str]) -> list[str]:
    def replace(argument: str) -> str:
        if argument.startswith("$(String(inputs.") and argument.endswith("))"):
            argument = "$(inputs." + argument[len("$(String(inputs."):-2] + ")"
        return replacements.get(argument, argument)
    command = [*tool["baseCommand"], *(replace(argument) for argument in tool["arguments"])]
    # Execute the portable export inside this test's installed environment.
    # Windows can otherwise resolve bare "python" to the venv's base runtime.
    if command[0] in {"python", "python3"}:
        command[0] = sys.executable
    return command


@pytest.mark.parametrize("executable", ["python", "python3", "custom-runner"])
def test_cwl_test_runner_preserves_argv_and_only_selects_the_active_python(executable: str) -> None:
    tool = {"baseCommand": [executable, "-m", "example.module"], "arguments": ["--value", "$(inputs.value)"]}
    command = _cwl_runner_command(tool, {"$(inputs.value)": "a path with spaces"})
    assert command == [
        sys.executable if executable in {"python", "python3"} else executable,
        "-m", "example.module", "--value", "a path with spaces",
    ]
    assert tool["baseCommand"][0] == executable


def test_export_workflow_delegates_to_pipeline_converters() -> None:
    snakemake = export_workflow(_workflow("fastqc"), "snakemake", name="qc")
    nextflow = export_workflow(_workflow("fastqc"), "nextflow", name="qc")
    cwl = export_workflow(_normalize_data_workflow(), "cwl", name="norm")
    galaxy = export_workflow(_workflow("fastqc"), "galaxy", name="qc")

    assert "rule qc:" in snakemake
    assert "fastqc --threads" in snakemake
    assert "process qc {" in nextflow
    assert "fastqc --threads" in nextflow
    assert "workflow.cwl" in cwl
    assert "\"a_galaxy_workflow\": \"true\"" in galaxy


@pytest.mark.parametrize("fmt", ["snakemake", "nextflow", "galaxy"])
def test_pipeline_exports_ignore_decorative_notes_without_mutating_the_workflow(fmt: str) -> None:
    workflow = _frontend_connected_workflow()
    workflow["nodes"].insert(0, {"id": "canvas_note", "type": "note", "params": {"text": "Protocol notes"}})
    original = json.dumps(workflow, sort_keys=True)

    exported = export_workflow(workflow, fmt)

    if fmt == "cwl":
        assert "canvas_note" not in json.loads(exported)["workflow.cwl"]
    elif fmt == "galaxy":
        assert "canvas_note" not in json.dumps(json.loads(exported)["steps"])
    else:
        assert "canvas_note" not in exported
    assert "fastqc" in exported
    assert "multiqc" in exported
    assert json.dumps(workflow, sort_keys=True) == original
    assert "canvas_note" in export_workflow(workflow, "json")


def test_nextflow_script_block_roundtrips_the_actual_command() -> None:
    exported = export_to_nextflow(_workflow("fastqc"))
    imported = import_from_nextflow(exported)

    assert len(imported["nodes"]) == 1
    assert imported["nodes"][0]["type"] == "fastqc"


def test_export_workflow_rejects_unavailable_converter_instead_of_placeholder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_import = builtins.__import__

    def import_with_missing_converter(
        name: str,
        globals: dict[str, object] | None = None,
        locals: dict[str, object] | None = None,
        fromlist: tuple[str, ...] = (),
        level: int = 0,
    ) -> object:
        if name == "bionodulo.converter.snakemake_converter":
            raise ImportError("simulated missing converter")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", import_with_missing_converter)

    with pytest.raises(
        RuntimeError,
        match="Cannot export snakemake workflow because the converter module is unavailable",
    ):
        export_workflow(_workflow("fastqc"), "snakemake", name="qc")


def test_snakemake_export_rejects_unsupported_node_types_instead_of_placeholder_commands() -> None:
    with pytest.raises(ValueError, match=r"\ACannot export to Snakemake: unsupported node type for 'qc' \(custom_python\)\. "):
        export_to_snakemake(_workflow("custom_python"))


def test_nextflow_export_rejects_unsupported_node_types_instead_of_placeholder_commands() -> None:
    with pytest.raises(ValueError, match=r"\ACannot export to Nextflow: unsupported node type for 'qc' \(custom_python\)\. "):
        export_to_nextflow(_workflow("custom_python"))


def test_cwl_export_rejects_unsupported_node_types_instead_of_placeholder_commands() -> None:
    with pytest.raises(ValueError, match=r"\ACannot export to CWL: unsupported node type for 'qc' \(custom_python\)\. "):
        export_to_cwl(_workflow("custom_python"))


def test_cwl_export_supports_normalize_data_with_builtin_node_runner() -> None:
    exported = export_to_cwl(_normalize_data_workflow())
    workflow = json.loads(exported["workflow.cwl"])
    tool = json.loads(exported["tools/norm.cwl"])

    assert workflow["inputs"] == {"norm_table": "File"}
    assert workflow["steps"]["norm"]["in"] == {"table": "norm_table"}
    assert tool["baseCommand"] == ["python", "-m", "bionodulo.converter.cwl_node_runner"]
    assert tool["arguments"] == [
        "--node-type",
        "normalize_data",
        "--output-dir",
        ".",
        "--input",
        "table",
        "$(inputs.table.path)",
        "--input",
        "method",
        "$(inputs.method)",
        "--input",
        "id_columns",
        "$(inputs.id_columns)",
        "--input",
        "axis",
        "$(inputs.axis)",
        "--input",
        "pseudocount",
        "$(inputs.pseudocount)",
        "--input",
        "min_max_range",
        "$(inputs.min_max_range)",
        "--input",
        "output_type",
        "$(inputs.output_type)",
    ]
    assert tool["inputs"]["method"]["default"] == "min_max"
    assert tool["inputs"]["pseudocount"]["default"] == 1.0
    assert tool["outputs"] == {
        "normalized_table": {
            "type": "File",
            "outputBinding": {"glob": "normalized_table_output"},
        }
    }


@pytest.mark.parametrize(
    ("workflow", "node_id", "node_type", "root_input", "output_name"),
    [
        (_extract_columns_workflow(), "extract", "extract_columns", "extract_table", "extracted_table"),
        (_replace_text_workflow(), "replace", "replace_text", "replace_file", "replaced_file"),
    ],
)
def test_cwl_export_supports_additional_data_transform_nodes_with_builtin_runner(
    workflow: dict,
    node_id: str,
    node_type: str,
    root_input: str,
    output_name: str,
) -> None:
    exported = export_to_cwl(workflow)
    cwl_workflow = json.loads(exported["workflow.cwl"])
    tool = json.loads(exported[f"tools/{node_id}.cwl"])

    assert cwl_workflow["inputs"] == {root_input: "File"}
    assert cwl_workflow["steps"][node_id]["in"] == {root_input.rsplit("_", 1)[1]: root_input}
    assert tool["baseCommand"] == ["python", "-m", "bionodulo.converter.cwl_node_runner"]
    assert tool["arguments"][:6] == [
        "--node-type",
        node_type,
        "--output-dir",
        ".",
        "--input",
        root_input.rsplit("_", 1)[1],
    ]
    assert tool["outputs"] == {
        output_name: {
            "type": "File",
            "outputBinding": {"glob": f"{output_name}_output"},
        }
    }


@pytest.mark.parametrize(
    ("workflow", "node_id", "node_type", "root_inputs", "output_name"),
    [
        (
            _filter_rows_workflow(),
            "filter",
            "filter_rows",
            {"filter_table": "File"},
            "filtered_table",
        ),
        (
            _merge_tables_workflow(),
            "merge",
            "merge_tables",
            {"merge_table_a": "File", "merge_table_b": "File"},
            "merged_table",
        ),
    ],
)
def test_cwl_export_supports_core_table_transform_nodes_with_builtin_runner(
    workflow: dict,
    node_id: str,
    node_type: str,
    root_inputs: dict[str, str],
    output_name: str,
) -> None:
    exported = export_to_cwl(workflow)
    cwl_workflow = json.loads(exported["workflow.cwl"])
    tool = json.loads(exported[f"tools/{node_id}.cwl"])

    assert cwl_workflow["inputs"] == root_inputs
    assert tool["baseCommand"] == ["python", "-m", "bionodulo.converter.cwl_node_runner"]
    assert tool["arguments"][:4] == [
        "--node-type",
        node_type,
        "--output-dir",
        ".",
    ]
    assert tool["outputs"] == {
        output_name: {
            "type": "File",
            "outputBinding": {"glob": f"{output_name}_output"},
        }
    }


def test_cwl_step_runs_on_the_default_of_an_emptied_number(tmp_path: Path) -> None:
    table = tmp_path / "counts.tsv"
    table.write_text("gene\ts1\ts2\ng1\t1\t3\ng2\t7\t0\n", encoding="utf-8")

    def normalized(pseudocount: str) -> str:
        out = tmp_path / f"out{pseudocount}"
        out.mkdir()
        given = {"table": str(table), "method": "log2", "id_columns": "gene", "pseudocount": pseudocount}
        arguments = [part for name, value in given.items() for part in ("--input", name, value)]
        assert cwl_node_runner.main(["--node-type", "normalize_data", "--output-dir", str(out), *arguments]) == 0
        return (out / "normalized_table_output").read_text(encoding="utf-8")

    assert normalized("") == normalized("1.0")
    assert normalized("4") != normalized("1")


def test_cwl_step_goes_without_an_emptied_number_that_has_no_default() -> None:
    class Counts:
        @classmethod
        def INPUT_TYPES(cls) -> dict:
            return {
                "required": {"size": ("INT", {"default": 5}), "share": ("FLOAT", {})},
                "optional": {"depth": ("INT", {"default": ""}), "ratio": ("FLOAT", {}), "label": ("STRING", {"default": ""})},
            }

    given = {"size": "", "share": "0.5", "depth": "", "ratio": "", "label": ""}
    assert cwl_node_runner._coerce_inputs(Counts, given) == {"size": 5, "share": 0.5, "label": ""}
    # A number the step needs is still refused.
    with pytest.raises(ValueError, match="could not convert"):
        cwl_node_runner._coerce_inputs(Counts, {**given, "share": ""})


def test_cwl_exported_extract_columns_command_executes(tmp_path: Path) -> None:
    exported = export_to_cwl(_extract_columns_workflow())
    tool = json.loads(exported["tools/extract.cwl"])
    table = tmp_path / "samples.tsv"
    with table.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["sample", "depth", "status"], delimiter="\t")
        writer.writeheader()
        writer.writerows([
            {"sample": "S1", "depth": "8", "status": "fail"},
            {"sample": "S2", "depth": "12", "status": "pass"},
        ])

    defaults = {name: spec.get("default") for name, spec in tool["inputs"].items()}
    command = _cwl_runner_command(tool, {
        "$(inputs.table.path)": str(table),
        **{f"$(inputs.{name})": str(value) for name, value in defaults.items() if value is not None},
    })
    completed = subprocess.run(command, cwd=tmp_path, check=False, capture_output=True, text=True)

    assert completed.returncode == 0, completed.stderr
    with (tmp_path / "extracted_table_output").open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    assert list(rows[0]) == ["qc_status", "sample"]
    assert rows == [
        {"qc_status": "fail", "sample": "S1"},
        {"qc_status": "pass", "sample": "S2"},
    ]


def test_cwl_exported_replace_text_command_executes(tmp_path: Path) -> None:
    exported = export_to_cwl(_replace_text_workflow())
    tool = json.loads(exported["tools/replace.cwl"])
    source = tmp_path / "notes.txt"
    source.write_text("chr1\t100\nchromosome chr2\nCHR and chr\n", encoding="utf-8")

    defaults = {name: spec.get("default") for name, spec in tool["inputs"].items()}
    command = _cwl_runner_command(tool, {
        "$(inputs.file.path)": str(source),
        **{f"$(inputs.{name})": str(value) for name, value in defaults.items() if value is not None},
    })
    completed = subprocess.run(command, cwd=tmp_path, check=False, capture_output=True, text=True)

    assert completed.returncode == 0, completed.stderr
    assert (tmp_path / "replaced_file_output").read_text(encoding="utf-8") == (
        "chr1\t100\nchromosome chr2\nchrom and chrom\n"
    )


def test_cwl_exported_filter_rows_command_executes(tmp_path: Path) -> None:
    exported = export_to_cwl(_filter_rows_workflow())
    tool = json.loads(exported["tools/filter.cwl"])
    table = tmp_path / "samples.tsv"
    with table.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["sample", "depth", "status"], delimiter="\t")
        writer.writeheader()
        writer.writerows([
            {"sample": "S1", "depth": "8", "status": "fail"},
            {"sample": "S2", "depth": "12", "status": "pass"},
            {"sample": "S3", "depth": "40", "status": "pass"},
        ])

    defaults = {name: spec.get("default") for name, spec in tool["inputs"].items()}
    command = _cwl_runner_command(tool, {
        "$(inputs.table.path)": str(table),
        **{f"$(inputs.{name})": str(value) for name, value in defaults.items() if value is not None},
    })
    completed = subprocess.run(command, cwd=tmp_path, check=False, capture_output=True, text=True)

    assert completed.returncode == 0, completed.stderr
    with (tmp_path / "filtered_table_output").open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    assert [row["sample"] for row in rows] == ["S2", "S3"]


def test_cwl_exported_merge_tables_command_executes(tmp_path: Path) -> None:
    exported = export_to_cwl(_merge_tables_workflow())
    tool = json.loads(exported["tools/merge.cwl"])
    expression = tmp_path / "expression.tsv"
    annotation = tmp_path / "annotation.tsv"
    with expression.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["gene", "logfc"], delimiter="\t")
        writer.writeheader()
        writer.writerows([
            {"gene": "g1", "logfc": "2.0"},
            {"gene": "g2", "logfc": "-1.2"},
        ])
    with annotation.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["gene", "symbol"], delimiter="\t")
        writer.writeheader()
        writer.writerows([
            {"gene": "g1", "symbol": "ABC1"},
            {"gene": "g3", "symbol": "XYZ3"},
        ])

    defaults = {name: spec.get("default") for name, spec in tool["inputs"].items()}
    command = _cwl_runner_command(tool, {
        "$(inputs.table_a.path)": str(expression),
        "$(inputs.table_b.path)": str(annotation),
        **{f"$(inputs.{name})": str(value) for name, value in defaults.items() if value is not None},
    })
    completed = subprocess.run(command, cwd=tmp_path, check=False, capture_output=True, text=True)

    assert completed.returncode == 0, completed.stderr
    with (tmp_path / "merged_table_output").open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    assert rows == [
        {"gene": "g1", "logfc": "2.0", "symbol": "ABC1"},
        {"gene": "g2", "logfc": "-1.2", "symbol": ""},
    ]


def test_cwl_exported_normalize_data_command_executes(tmp_path: Path) -> None:
    exported = export_to_cwl(_normalize_data_workflow())
    tool = json.loads(exported["tools/norm.cwl"])
    table = tmp_path / "counts.tsv"
    with table.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["gene", "s1", "s2"], delimiter="\t")
        writer.writeheader()
        writer.writerows([
            {"gene": "A", "s1": "10", "s2": "20"},
            {"gene": "B", "s1": "5", "s2": "5"},
        ])

    defaults = {name: spec.get("default") for name, spec in tool["inputs"].items()}
    replacements = {
        "$(inputs.table.path)": str(table),
        **{f"$(inputs.{name})": str(value) for name, value in defaults.items() if value is not None},
    }
    command = _cwl_runner_command(tool, replacements)
    completed = subprocess.run(command, cwd=tmp_path, check=False, capture_output=True, text=True)

    assert completed.returncode == 0, completed.stderr
    with (tmp_path / "normalized_table_output").open(newline="", encoding="utf-8") as fh:
        assert list(csv.DictReader(fh, delimiter="\t")) == [
            {"gene": "A", "s1": "0", "s2": "1"},
            {"gene": "B", "s1": "0", "s2": "0"},
        ]


def test_cwl_node_runner_executes_normalize_data_node(tmp_path: Path) -> None:
    table = tmp_path / "counts.tsv"
    with table.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["gene", "s1", "s2"], delimiter="\t")
        writer.writeheader()
        writer.writerows([
            {"gene": "A", "s1": "10", "s2": "20"},
            {"gene": "B", "s1": "5", "s2": "5"},
        ])

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "bionodulo.converter.cwl_node_runner",
            "--node-type",
            "normalize_data",
            "--output-dir",
            ".",
            "--input",
            "table",
            str(table),
            "--input",
            "method",
            "min_max",
            "--input",
            "id_columns",
            "gene",
            "--input",
            "axis",
            "columns",
            "--input",
            "output_type",
            "TSV",
        ],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr
    with (tmp_path / "normalized_table_output").open(newline="", encoding="utf-8") as fh:
        assert list(csv.DictReader(fh, delimiter="\t")) == [
            {"gene": "A", "s1": "0", "s2": "1"},
            {"gene": "B", "s1": "0", "s2": "0"},
        ]


def test_cwl_node_runner_rejects_unmapped_builtin_nodes(tmp_path: Path) -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "bionodulo.converter.cwl_node_runner",
            "--node-type",
            "fastqc",
            "--output-dir",
            ".",
        ],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 1
    assert "Cannot execute unsupported CWL runner node type: fastqc" in completed.stderr


def test_galaxy_export_rejects_unsupported_node_types_instead_of_placeholder_tools() -> None:
    with pytest.raises(ValueError, match=r"\ACannot export to Galaxy: unsupported node type for 'qc' \(custom_python\)\. "):
        export_to_galaxy(_workflow("custom_python"))


def test_snakemake_export_preserves_frontend_shaped_edges() -> None:
    exported = export_to_snakemake(_frontend_connected_workflow())

    assert (
        'rule summary:\n'
        '    input:\n'
        "        'results/qc/report_dir_output',\n"
        '    output:'
    ) in exported


def test_nextflow_export_preserves_frontend_shaped_edges() -> None:
    exported = export_to_nextflow(_frontend_connected_workflow())

    assert "process summary {\n" in exported
    assert "    input:\n        path input_0" in exported
    assert "path input_0 from qc" not in exported
    assert "    summary(qc.out.report_dir)" in exported


def test_cwl_export_preserves_frontend_shaped_edges() -> None:
    with pytest.raises(ValueError, match=r"unsupported node type for '[^']+' \(fastqc\)"):
        export_to_cwl(_frontend_connected_workflow())


def test_galaxy_export_preserves_frontend_shaped_edges() -> None:
    exported = json.loads(export_to_galaxy(_frontend_connected_workflow()))
    summary_step = next(step for step in exported["steps"].values() if step["label"] == "summary")

    assert summary_step["input_connections"] == {
        "reports": {
            "id": 1,
            "output_name": "report_dir",
        }
    }


def test_galaxy_export_carries_a_link_into_a_string_parameter() -> None:
    """The editor marks a linked parameter by its link alone (no ui.promotedInputs)."""
    from bionodulo.nodes.registry import NodeRegistry

    workflow = {
        "nodes": [
            {"id": "qc", "type": "fastqc", "params": {}},
            {"id": "summary", "type": "multiqc", "params": {"title": "stored"}},
        ],
        "edges": [
            {"id": "e1", "from": {"node": "qc", "output": "report_dir"}, "to": {"node": "summary", "input": "reports"}},
            {"id": "e2", "from": {"node": "qc", "output": "report_dir"}, "to": {"node": "summary", "input": "title"}},
        ],
    }

    exported = json.loads(export_to_galaxy(workflow, catalogue=NodeRegistry.create_isolated().object_info()))
    summary_step = next(step for step in exported["steps"].values() if step["label"] == "summary")

    assert summary_step["input_connections"]["title"] == {"id": 1, "output_name": "report_dir"}
    assert summary_step["inputs"] == []


def test_snakemake_export_derives_outputs_from_frontend_node_info() -> None:
    exported = export_to_snakemake(_frontend_node_info_output_workflow())

    assert "'results/summary/report_output'," in exported
    assert (
        'rule summary:\n'
        '    input:\n'
        "        'results/qc/report_dir_output',\n"
        '    output:\n'
        "        report='results/summary/report_output',"
    ) in exported


def test_nextflow_export_derives_outputs_from_frontend_node_info() -> None:
    exported = export_to_nextflow(_frontend_node_info_output_workflow())

    assert "process summary {\n" in exported
    assert '    output:\n        path "report_output", emit: report' in exported


def test_cwl_export_derives_outputs_from_frontend_node_info() -> None:
    with pytest.raises(ValueError, match=r"unsupported node type for '[^']+' \(fastqc\)"):
        export_to_cwl(_frontend_node_info_output_workflow())


def test_galaxy_export_derives_outputs_from_frontend_node_info() -> None:
    exported = json.loads(export_to_galaxy(_frontend_node_info_output_workflow()))
    summary_step = next(step for step in exported["steps"].values() if step["label"] == "summary")

    assert [item["name"] for item in summary_step["outputs"]] == ["report", "data_dir"]
