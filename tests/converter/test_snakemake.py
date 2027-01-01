"""What the Snakemake exporter writes. That Snakemake takes and runs it was tried with the program itself."""

from __future__ import annotations

import ast
import json
import re
import string
from pathlib import Path
from typing import Any

import pytest

from bionodulo.converter.portable import PortableError, portable_pipeline, without_plan
from bionodulo.converter.snakemake_converter import export_to_snakemake, import_from_snakemake
from tests.converter.pipeline_runs import in_shell, registry_with
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.templates import load_template, template_paths

# A check that no shell makes, so that the engine runs the step.
_CHECKED = {"ui": {"validation": {"outputs": {"file": {"required_fields": "x"}}}}}
_BAM = {"id": "bam", "type": "input_file", "params": {"file": "data/a.bam"}, **_CHECKED}
# A step of the engine with a tool.
_SEQ = {"id": "seq", "type": "seqkit_seq", "params": {}, **_CHECKED}
_MAP = {"id": "map", "type": "minimap2_align", "params": {"reads": "data/r.fq", "reference": "data/ref.fa", "threads": 2}}


def _workflow(nodes: list[dict[str, Any]], *links: tuple[str, str, str, str], **fields: Any) -> dict[str, Any]:
    edges = [
        {"id": f"e{number}", "from": {"node": source, "output": output}, "to": {"node": target, "input": port}}
        for number, (source, output, target, port) in enumerate(links)
    ]
    return {"name": "Try", "nodes": nodes, "edges": edges, **fields}


def _export(nodes: list[dict[str, Any]], *links: tuple[str, str, str, str], registry: Any = None, **fields: Any) -> dict[str, str]:
    return export_to_snakemake(_workflow(nodes, *links, **fields), registry or shared_builtin_registry())


def _rules(files: dict[str, str]) -> dict[str, str]:
    """Name -> the text of each rule."""
    parts = re.split(r"^rule (\w+):\n", files["Snakefile"], flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2]))


def _reads(rule: str) -> list[str]:
    found = re.search(r"^    input:\n((?:        .+\n)+)", rule, re.MULTILINE)
    return [line.strip().rstrip(",") for line in found[1].splitlines()] if found else []


class _AsSnakemake(string.Formatter):
    def format_field(self, value: Any, format_spec: str) -> str:
        return super().format_field(value, "" if format_spec == "q" else format_spec)


def _shell(rule: str) -> str:
    """The script of a rule as bash gets it."""
    found = re.search(r"^    shell:\n        (r\"\"\".*?\"\"\"|'.*'|\".*\")\n", rule, re.MULTILINE | re.DOTALL)
    assert found, rule
    read = type("Input", (), {"bionodulo_python": "envs/bionodulo-python.txt"})
    return _AsSnakemake().format(ast.literal_eval(found[1]), log="LOG", threads="THREADS", input=read, output="OUTPUT")


@pytest.mark.parametrize("name", [path.stem for path in template_paths()])
def test_every_template_is_exported_with_all_its_steps(name: str) -> None:
    registry, workflow = shared_builtin_registry(), load_template(name)
    pipeline = portable_pipeline(workflow, registry)
    files = export_to_snakemake(workflow, registry)
    assert next(iter(files)) == "Snakefile"
    assert {"README.md", "workflow.json", *pipeline.support} <= set(files)
    assert json.loads(files["workflow.json"]) == pipeline.workflow
    rules = _rules(files)
    assert _reads(rules["all"]) == [f'"{step.folder}"' for step in pipeline.steps]
    assert set(rules) - {"bionodulo_python"} == {"all", *(step.id for step in pipeline.steps)}
    for step in pipeline.steps:
        rule = rules[step.id]
        assert _shell(rule).strip().endswith(step.command)
        assert f'    output:\n        directory("{step.folder}"),\n' in rule
        assert f"    threads: {step.threads}\n" in rule and ("gpu=1" in rule) is step.gpu
        assert [entry for entry in _reads(rule) if entry.startswith('"results/')] == [f'"results/{before}"' for before in step.after]
    environments = set(re.findall(r'^    conda:\n        "(.+)"$', files["Snakefile"], re.MULTILINE))
    assert environments == {path for path in files if path.startswith("envs/")}
    assert import_from_snakemake(files["Snakefile"]) == without_plan(pipeline.workflow)


def test_tool_steps_alone_need_no_bionodulo() -> None:
    files = _export([_MAP, {"id": "sort", "type": "samtools_sort", "params": {}}], ("map", "alignment", "sort", "alignment"))
    assert set(files) == {"Snakefile", "README.md", "workflow.json", "envs/minimap2.yaml", "envs/samtools.yaml"}
    source = files["Snakefile"].split("# BIONODULO_ROUNDTRIP")[0]
    assert "WORKFLOW" not in source and "run_step" not in source and "BIONODULO_PYTHON" not in files["README.md"]
    rules = _rules(files)
    assert _reads(rules["map"]) == ['"data/r.fq"', '"data/ref.fa"']
    assert _reads(rules["sort"]) == ['"results/map"']


def test_a_step_with_a_tool_finds_bionodulo_in_another_environment_than_its_own() -> None:
    files = _export([_BAM, _SEQ], ("bam", "file", "seq", "sequence"))
    rules = _rules(files)
    # A step without a tool works in BioNodulo's environment.
    assert _reads(rules["bam"]) == ['"data/a.bam"', "WORKFLOW"]
    assert '"envs/bionodulo.yaml"' in rules["bam"] and "export BIONODULO_PYTHON" not in rules["bam"]
    assert _reads(rules["seq"]) == ['"results/bam"', "WORKFLOW", 'bionodulo_python=ancient("envs/bionodulo-python.txt")']
    assert '"envs/seqkit.yaml"' in rules["seq"]
    script = _shell(rules["seq"])
    assert 'export BIONODULO_PYTHON="$(cat envs/bionodulo-python.txt)"' in script
    assert "export BIONODULO_MAX_THREADS=THREADS\n" in script
    assert re.search(r"^# BioNodulo runs: seqkit seq ", files["Snakefile"], re.MULTILINE)


def test_the_python_of_bionodulo_is_looked_for_in_bash(tmp_path: Path) -> None:
    files = _export([_BAM, _SEQ], ("bam", "file", "seq", "sequence"))
    script = _shell(_rules(files)["bionodulo_python"])
    done = in_shell(script, tmp_path)
    assert done.returncode == 0, (tmp_path / "LOG").read_text(encoding="utf-8")
    assert Path((tmp_path / "OUTPUT").read_text(encoding="utf-8").strip()).name.startswith("python")
    assert in_shell(script, tmp_path, BIONODULO_PYTHON="no-such-python").returncode != 0


def test_a_command_reaches_bash_as_it_is(tmp_path: Path) -> None:
    hostile = "it's \"{input}\" {{x}} $HOME `id` \\t \\\\ %s ${y} \"\"\" ''' #"
    registry = registry_with(tmp_path)
    nodes = [
        {"id": "plain", "type": "xp_make", "params": {"text": "a {word} in $braces"}},
        {"id": "hostile", "type": "xp_make", "params": {"text": hostile}},
        {"id": "sign", "type": "xp_make", "params": {"text": "a\rb\x0cc"}},
    ]
    steps = {step.id: step for step in portable_pipeline(_workflow(nodes), registry).steps}
    assert all(step.kind == "tool" for step in steps.values())
    files = _export(nodes, registry=registry)
    for name, rule in _rules(files).items():
        if name != "all":
            assert _shell(rule).splitlines()[0 if name != "plain" else 1].strip() == "exec > LOG 2>&1"
            assert _shell(rule).strip().endswith(steps[name].command)


def test_labels_and_names_stay_in_their_comments() -> None:
    label = "First\nrule evil:\n    shell: 'rm'\u2028\x00 {x} \"quoted\" # BIONODULO_ROUNDTRIP_V1"
    files = _export([{**_MAP, "ui": {"title": label}}], name="BIONODULO_ROUNDTRIP_V1\nrule evil:")
    assert set(_rules(files)) == {"all", "map"}
    assert "\x00" not in files["Snakefile"]
    assert re.search(r"^# 1\. First rule evil: .*\nrule map:$", files["Snakefile"], re.MULTILINE)


def test_rules_have_names_of_their_own_whatever_the_steps_are_called() -> None:
    nodes = [{**_BAM, "id": name} for name in ("all", "bionodulo_python", "1st step", "Zählung", "if")]
    files = _export([*nodes, _SEQ], ("all", "file", "seq", "sequence"))
    names = re.findall(r"^rule (\w+):$", files["Snakefile"], re.MULTILINE)
    assert len(set(names)) == len(names) == len(nodes) + 3
    assert {"all", "all_", "bionodulo_python", "bionodulo_python_", "if"} <= set(names)
    # The folder keeps the step's name: the step's command knows no other.
    assert 'directory("results/all")' in _rules(files)["all_"]


def test_files_with_odd_names_are_read_under_plain_ones() -> None:
    names = ["data/my reads (1).bam", "data/o'brien $HOME.bam", "C:\\lab\\a {1}.bam", "data/Grüße.bam"]
    files = _export([{"id": f"f{at}", "type": "input_file", "params": {"file": name}} for at, name in enumerate(names)])
    rules = _rules(files)
    for at in range(len(names)):
        path = json.loads(_reads(rules[f"f{at}"])[0])
        assert re.fullmatch(r"data/[\w.]+", path) and f"`{path}`" in files["README.md"]


def test_a_name_in_braces_is_not_taken_for_a_wildcard() -> None:
    files = _export([{"id": "inner", "type": "sub_workflow", "params": {"workflow_path": "part {1}"}}])
    assert _reads(_rules(files)["inner"]) == ["WORKFLOW"] and "`workflows/part {1}.json`" in files["README.md"]


def test_logs_do_not_lie_among_the_files_of_the_person() -> None:
    files = _export([{**_BAM, "params": {"file": "logs/bam.log"}}])
    assert '"logs/bam.log"' in _rules(files)["bam"] and _reads(_rules(files)["bam"])[0] == '"data/bam.log"'


def test_a_workflow_without_files_and_a_step_nobody_reads(tmp_path: Path) -> None:
    registry = registry_with(tmp_path)
    files = _export(
        [{"id": "a", "type": "xp_make", "params": {}}, {"id": "quiet", "type": "xp_silent", "params": {}}],
        ("a", "made", "quiet", "value"), registry=registry,
    )
    rules = _rules(files)
    assert _reads(rules["a"]) == [] and "    input:" not in rules["a"]
    assert _reads(rules["all"]) == ['"results/a"', '"results/quiet"']
    assert "Nothing: the pipeline brings" in files["README.md"]
    # The code of the person's own step is read by the steps BioNodulo runs.
    assert '    "custom_nodes/xp_steps.py",' in files["Snakefile"] and "custom_nodes/xp_steps.py" in files


def test_a_password_is_named_and_never_written(tmp_path: Path) -> None:
    files = _export(
        [{"id": "asks", "type": "xp_asks", "params": {"api_key": "made-up-value"}}], registry=registry_with(tmp_path),
    )
    assert "made-up-value" not in "".join(text for name, text in files.items() if not name.startswith("custom_nodes/"))
    assert 'for name in [\n    "SECRET_ASKS_API_KEY",\n]:\n    if name in os.environ:\n\n        envvars:\n' in files["Snakefile"]
    assert "`SECRET_ASKS_API_KEY`" in files["README.md"]
    assert "made-up-value" not in json.dumps(import_from_snakemake(files["Snakefile"]))


def test_what_was_changed_after_the_export_is_not_taken_for_the_old_workflow() -> None:
    source = _export([_MAP])["Snakefile"]
    # Snakemake's --lint needs minutes for one long line.
    assert max(map(len, source.splitlines())) < 1000
    assert import_from_snakemake(source.replace("\n", "\r\n"))["nodes"][0]["id"] == "map"
    for changed in (source.replace("-t 2", "-t 9"), source + "rule more:\n", source[:-40] + "\n"):
        assert changed != source
        with pytest.raises(ValueError):
            import_from_snakemake(changed)


def test_a_workflow_bionodulo_cannot_run_is_refused() -> None:
    with pytest.raises(PortableError, match="no step"):
        _export([])
