"""What the Nextflow exporter writes. That Nextflow takes and runs it was tried with the program itself."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from bionodulo.converter.nextflow_converter import export_to_nextflow, import_from_nextflow
from bionodulo.converter.portable import portable_pipeline, without_plan
from tests.converter.pipeline_runs import registry_with
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.templates import load_template, template_paths


def _workflow(nodes: list[dict[str, Any]], *links: tuple[str, str, str, str], **fields: Any) -> dict[str, Any]:
    edges = [
        {"id": f"e{number}", "from": {"node": source, "output": output}, "to": {"node": target, "input": port}}
        for number, (source, output, target, port) in enumerate(links)
    ]
    return {"name": "Try", "nodes": nodes, "edges": edges, **fields}


def _export(nodes: list[dict[str, Any]], *links: tuple[str, str, str, str], registry: Any = None, **fields: Any) -> dict[str, str]:
    return export_to_nextflow(_workflow(nodes, *links, **fields), registry or shared_builtin_registry())


def _process(files: dict[str, str], name: str) -> str:
    return files["main.nf"].split(f"\nprocess {name} {{\n", 1)[1].split("\n}\n", 1)[0]


def _as_groovy_reads(text: str) -> str:
    """The text between two ''' as Groovy takes it."""
    return re.sub(r"\\(.)", r"\1", text)


def _script(files: dict[str, str], name: str) -> str:
    found = re.search(r"script:\n    '''\n(.*?)\n    '''", _process(files, name), re.DOTALL)
    assert found
    return _as_groovy_reads(found[1])


_SORT = {"type": "samtools_sort", "params": {}}
_BAM = {"id": "bam", "type": "input_file", "params": {"file": "data/a.bam"}}


@pytest.mark.parametrize("name", [path.stem for path in template_paths()])
def test_every_template_is_exported_with_all_its_steps(name: str) -> None:
    registry, workflow = shared_builtin_registry(), load_template(name)
    pipeline = portable_pipeline(workflow, registry)
    files = export_to_nextflow(workflow, registry)
    main = files["main.nf"]
    assert next(iter(files)) == "main.nf"
    assert {"nextflow.config", "workflow.json", "README.md", *pipeline.support} <= set(files)
    for step in pipeline.steps:
        process = step.id.upper()
        text = _process(files, process)
        assert _script(files, process).endswith(f"set +eu; set +o pipefail\n    {step.command}")
        assert f"    output:\n    path '{step.folder}'\n" in text and "    stub:\n" in text
        assert re.findall(r"path 'results/(\w+)'", text.split("    output:")[0]) == list(step.after)
        # Called once, and its results are kept.
        assert len(re.findall(rf"^    {process}\(", main, re.M)) == 1
        assert f"            {process}.out,\n" in main
    environments = set(re.findall(r'conda "\$\{moduleDir\}/(.+)"', main))
    assert environments == {path for path in files if path.startswith("envs/")}
    assert import_from_nextflow(main) == without_plan(pipeline.workflow)


def test_a_step_reads_the_folders_of_the_steps_before_it_and_nothing_else() -> None:
    files = _export(
        [_BAM, {"id": "a", **_SORT}, {"id": "b", **_SORT}, {"id": "both", "type": "samtools_merge", "params": {}}],
        ("bam", "file", "a", "bam"), ("bam", "file", "b", "bam"),
        ("a", "sorted_bam", "both", "bams"), ("b", "sorted_bam", "both", "bams"),
    )
    main = files["main.nf"]
    assert re.search(r"^    BOTH\((?:workflow_json, FIND_BIONODULO\.out, )?(?:BAM\.out, )?A\.out, B\.out\)$", main, re.M)
    # Steps nobody reads are published like the others.
    published = ["BAM", "A", "B", "BOTH"]
    assert "    results = channel.empty()\n        .mix(\n" + "".join(f"            {name}.out,\n" for name in published) in main


def test_a_workflow_of_tools_alone_needs_no_bionodulo(tmp_path: Path) -> None:
    files = _export(
        [{"id": "a", "type": "samtools_sort", "params": {"bam": "data/a.bam", "threads": 6}},
         {"id": "b", "type": "samtools_flagstat", "params": {}}],
        ("a", "sorted_bam", "b", "bam"),
    )
    main = files["main.nf"]
    assert "BIONODULO" not in main.split("// BIONODULO_ROUNDTRIP")[0] and "envs/bionodulo.yaml" not in files
    assert "workflow.json'" not in main
    first = _process(files, "A")
    assert 'conda "${moduleDir}/envs/samtools.yaml"' in first and "    cpus 6\n" in first
    assert "tuple path('data/a.bam'), val(_inside_1)" in first
    assert "availableProcessors(), 6)" in files["nextflow.config"]
    assert "BIONODULO_PYTHON" not in files["README.md"]


def test_a_workflow_without_files_has_no_parameters() -> None:
    files = _export([{"id": "a", "type": "string_primitive", "params": {"value": "x"}}])
    assert "params" not in files["main.nf"].split("// BIONODULO_ROUNDTRIP")[0]
    assert "params.example.yaml" not in files
    assert "def brought" not in files["main.nf"] and "missing" not in files["main.nf"]


# A check that no shell makes, so that the engine runs the step.
_BY_THE_ENGINE = {"ui": {"validation": {"outputs": {"file": {"required_fields": "x"}}}}}


def test_a_file_of_the_person_is_a_parameter_with_its_place_beside_the_pipeline() -> None:
    files = _export([
        {"id": "in 1", "type": "input_file", "params": {"file": "C:/Users/me/my reads (1).bam"}},
        {"id": "in 2", "type": "input_file", "params": {"file": "data/b.bam"}},
        {"id": "again", "type": "input_file", "params": {"file": "data/b.bam"}, **_BY_THE_ENGINE},
    ])
    main = files["main.nf"]
    assert '    in_1_file: String = "${projectDir}/data/my_reads_1_.bam"\n' in main
    assert '    in_2_file: String = "${projectDir}/data/b.bam"\n' in main
    assert main.count("String = ") == 2
    assert "        '--in_1_file': params.in_1_file,\n" in main
    assert "    AGAIN(workflow_json, FIND_BIONODULO.out, brought(params.in_2_file))\n" in main
    assert "tuple path('data/my_reads_1_.bam'), val(_inside_1)" in _process(files, "IN_1")
    assert 'in_1_file: "data/my_reads_1_.bam"' in files["params.example.yaml"]
    assert "`--in_1_file <place>` for `data/my_reads_1_.bam`" in files["README.md"]
    assert "Users" not in json.dumps(files)


def test_an_index_beside_a_file_goes_along_when_it_is_there() -> None:
    files = _export([{"id": "call", "type": "sniffles2", "params": {"bam": "data/a.bam"}}])
    beside = "path('data/a.bam.bai'), path('data/a.bai'), path('data/a.bam.csi'), path('data/a.bam.crai')"
    assert f"tuple path('data/a.bam'), val(_inside_1), {beside}\n" in _process(files, "CALL")
    assert "brought(params.call_bam, ['.bai', '^.bai', '.csi', '.crai'])" in files["main.nf"]


def test_a_file_in_a_folder_that_is_brought_comes_with_the_folder() -> None:
    files = _export([
        {"id": "whole", "type": "input_directory", "params": {"directory": "data/all/"}},
        {"id": "one", "type": "input_file", "params": {"file": "data/all/one.bam"}},
    ])
    assert files["main.nf"].count("String = ") == 1
    for name in ("WHOLE", "ONE"):
        assert "tuple path('data/all'), val(_inside_1)" in _process(files, name)
        assert f"    {name}(brought(params.whole_directory))\n" in files["main.nf"]


def test_what_comes_with_the_pipeline_is_asked_of_nobody() -> None:
    name = "templates/data/smoke/heatmap_data.csv"
    files = _export([{"id": "in", "type": "input_file", "params": {"file": name}, **_BY_THE_ENGINE}])
    assert name in files and "params.example.yaml" not in files
    assert "Nothing: the pipeline brings or downloads everything it reads." in files["README.md"]
    assert "tuple path('templates'), val(_inside_1)" in _process(files, "IN")
    assert '    IN(workflow_json, FIND_BIONODULO.out, brought("${projectDir}/templates"))\n' in files["main.nf"]


def test_a_file_put_beside_the_data_of_a_template_has_its_place_there() -> None:
    files = _export([
        {"id": "in", "type": "input_file", "params": {"file": "templates/data/smoke/heatmap_data.csv"}, **_BY_THE_ENGINE},
        {"id": "own", "type": "input_file", "params": {"file": "templates/data/own.csv"}, **_BY_THE_ENGINE},
    ])
    assert "params {" not in files["main.nf"]
    assert "'templates/data/own.csv': \"${projectDir}/templates/data/own.csv\"," in files["main.nf"]
    assert "path('templates/data/own.csv')" not in files["main.nf"]


def test_any_text_arrives_in_the_shell_as_it_is(tmp_path: Path) -> None:
    text = r"""a 'b' '''c''' "d" \s \\ \' $HOME ${x} {y} ü $(z) `q` \u0041"""
    registry = registry_with(tmp_path)
    workflow = _workflow([{"id": "odd", "type": "xp_make", "params": {"text": text}}])
    step = portable_pipeline(workflow, registry).steps[0]
    files = export_to_nextflow(workflow, registry)
    assert step.kind == "tool"
    assert _script(files, "ODD").endswith(f"\n    {step.command}")
    # Nothing ends the text early: every quote of three is escaped.
    assert len(re.findall(r"(?<!\\)'''", _process(files, "ODD"))) == 4


def test_names_that_are_odd_or_alike_give_a_process_each() -> None:
    ids = ["1st", "a b", "a-b", "workflow", "find_bionodulo", "étape", "анализ"]
    files = _export([{"id": node_id, "type": "string_operations", "params": {"string": "x"}} for node_id in ids])
    names = re.findall(r"^process (\w+) \{$", files["main.nf"], re.M)
    assert len({name.casefold() for name in names}) == len(ids) + 1
    assert {"STEP_1ST", "WORKFLOW", "FIND_BIONODULO", "FIND_BIONODULO_", "ETAPE"} <= set(names)
    assert all(re.fullmatch(r"[A-Z][A-Z0-9_]*", name) for name in names)
    assert "    WORKFLOW(workflow_json, FIND_BIONODULO_.out)\n" in files["main.nf"]


@pytest.mark.parametrize("end", ["\n", "\r", "\r\n", "\u2028", "\x0b", "\x85"])
def test_a_title_stays_inside_its_comment(end: str) -> None:
    title = f"BIONODULO_ROUNDTRIP_V1 x{end}}} */ process EVIL {{"
    files = _export([{"id": "a", "type": "string_primitive", "params": {"value": "x"}, "ui": {"title": title}}], name=title)
    main = files["main.nf"]
    assert "// Step a: BIONODULO_ROUNDTRIP_V1 x } */ process EVIL {\n" in main
    assert [line for line in main.splitlines() if "EVIL" in line and not line.startswith("//")] == []
    assert import_from_nextflow(main)["nodes"][0]["ui"]["title"] == title


def test_a_credential_is_asked_for_by_name_and_is_in_no_file() -> None:
    files = _export([
        {"id": "ask", "type": "http_request", "params": {"url": "https://example.org", "headers": '{"Authorization": "Bearer made-up-word"}'}},
    ])
    assert "made-up-word" not in json.dumps(files)
    names = re.search(r"def unset = \[(.+?)\]", files["main.nf"])
    assert names
    for name in names[1].replace("'", "").split(", "):
        assert f"`{name}`" in files["README.md"]


def test_a_changed_main_file_is_not_taken_for_the_workflow() -> None:
    files = _export([{"id": "a", "type": "string_operations", "params": {"string": "x"}}])
    with pytest.raises(ValueError, match="changed"):
        import_from_nextflow(files["main.nf"].replace("cache false", "cache true"))


def test_a_step_on_the_graphics_card_asks_for_one() -> None:
    registry = shared_builtin_registry()
    workflow = load_template("robust_designer")
    wanted = {step.id.upper() for step in portable_pipeline(workflow, registry).steps if step.gpu}
    files = export_to_nextflow(workflow, registry)
    assert wanted == {
        name for name in re.findall(r"^process (\w+) \{$", files["main.nf"], re.M) if "accelerator 1" in _process(files, name)
    }
