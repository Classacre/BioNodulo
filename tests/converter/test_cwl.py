"""The CWL pipeline: one file any CWL runner takes, and the way back from it."""

from __future__ import annotations

import json
import random
import re
import shutil
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest
import yaml

from bionodulo.converter.cwl_converter import _as_text, _package, _yaml, export_to_cwl, import_from_cwl
from bionodulo.converter.portable import portable_pipeline
from bionodulo.converter.roundtrip import stamp_workflow_bundle
from bionodulo.workflow.export import export_pipeline
from tests.converter.pipeline_runs import in_shell, registry_with
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.templates import load_template, template_paths

TEMPLATES = [path.stem for path in template_paths()]


def _node(node_id: str, node_type: str, **fields: Any) -> dict[str, Any]:
    extra = {key: fields.pop(key) for key in ("ui", "meta") if key in fields}
    return {"id": node_id, "type": node_type, "params": fields, **extra}


def _workflow(nodes: list[dict[str, Any]], *links: str, **fields: Any) -> dict[str, Any]:
    """Links are written ``node.output > node.input``."""
    edges = []
    for number, link in enumerate(links):
        (source, output), (target, port) = (end.strip().rsplit(".", 1) for end in link.split(">"))
        edges.append({"id": f"e{number}", "from": {"node": source, "output": output}, "to": {"node": target, "input": port}})
    return {"version": "2.0", "name": "Try", "nodes": nodes, "edges": edges, **fields}


def _export(workflow: dict[str, Any], registry: Any = None) -> dict[str, str]:
    return export_pipeline(workflow, "cwl", registry or shared_builtin_registry())


def _read(files: dict[str, str]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The workflow, and the tool of each step."""
    main, *tools = yaml.safe_load(files["workflow.cwl"])["$graph"]
    by_id = {f"#{tool['id']}": tool for tool in tools}
    assert len(by_id) == len(tools) == len(main["steps"])
    return main, {name: by_id[step["run"]] for name, step in main["steps"].items()}


def _listing(tool: dict[str, Any]) -> dict[str, str]:
    return {entry["entryname"]: entry["entry"] for entry in tool["requirements"]["InitialWorkDirRequirement"]["listing"]}


def _worked_out(text: str, inputs: dict[str, Any]) -> Any:
    """What a CWL runner makes of *text*: its references worked out, as the standard says (v1.2, Expressions)."""
    if "$(" not in text and "${" not in text:
        return text
    pieces, place = [], 0
    for found in re.finditer(r"\\(\$[({]|\\)|\$\(inputs\.(\w+)(?:\[(\d+)\])?\)|\$[({]", text):
        pieces.append(text[place: found.start()])
        place = found.end()
        if found[1]:
            pieces.append(found[1])
            continue
        assert found[2], f"CWL would run this as code: {text[found.start():]:.60}"
        value = inputs[found[2]] if found[3] is None else inputs[found[2]][int(found[3])]
        if found[0] == text:
            return value
        pieces.append(value)
    return "".join([*pieces, text[place:]])


def _run(files: dict[str, str], brought: dict[str, str], folder: Path) -> dict[str, Path]:
    """Run the pipeline with no more than the file says: each tool in an empty folder. The folder each step left."""
    for name, text in {**files, **brought}.items():
        place = folder / "pipeline" / name
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_text(text, encoding="utf-8", newline="\n")

    def given(value: Any) -> Any:
        if isinstance(value, list):
            return [given(item) for item in value]
        if isinstance(value, dict):
            return folder / "pipeline" / (value["path"] if "path" in value else unquote(value["location"]))
        return value

    main, tools = _read(files)
    defaults = {name: entry["default"] for name, entry in main["inputs"].items() if "default" in entry}
    job = {name: given(value) for name, value in {**defaults, **yaml.safe_load(files["job.yml"])}.items()}
    assert set(job) == set(main["inputs"])
    left: dict[str, Path] = {}
    for number, (name, step) in enumerate(main["steps"].items()):
        tool = tools[name]
        assert set(step["in"]) == set(tool["inputs"])
        inputs = {port: left[source.split("/")[0]] if "/" in source else job[source] for port, source in step["in"].items()}
        work = folder / f"work {number}"
        work.mkdir()
        for entryname, entry in _listing(tool).items():
            place, held = work / _worked_out(entryname, {}), _worked_out(entry, inputs)
            place.parent.mkdir(parents=True, exist_ok=True)
            if not isinstance(held, Path):
                place.write_text(held, encoding="utf-8", newline="\n")
            elif held.is_dir():
                shutil.copytree(held, place)
            else:
                shutil.copyfile(held, place)
        variables = {
            key: str(_worked_out(value, inputs)) for key, value in tool["requirements"]["EnvVarRequirement"]["envDef"].items()
        }
        done = in_shell(" ".join(tool["baseCommand"]), work, **variables)
        assert done.returncode == 0, f"{name}: {done.stdout}\n{done.stderr}"
        (output,) = tool["outputs"].values()
        left[name] = work / output["outputBinding"]["glob"]
        assert left[name].is_dir()
    return left


# -- every shipped template -------------------------------------------------


@pytest.mark.parametrize("name", TEMPLATES)
def test_every_shipped_template_is_exported(name: str, tmp_path: Path) -> None:
    workflow = load_template(name)
    files = _export(workflow)
    pipeline = portable_pipeline(workflow, shared_builtin_registry())
    assert next(iter(files)) == "workflow.cwl" and {"job.yml", "README.md", "workflow.json"} <= set(files)
    main, tools = _read(files)
    assert list(main["steps"]) == [step.id for step in pipeline.steps]
    # Every result is one of the workflow's, also of a step that nobody reads.
    assert {output["outputSource"].split("/")[0] for output in main["outputs"].values()} == set(tools)
    # Inputs, steps and outputs share one set of names.
    names = [*main["inputs"], *main["steps"], *main["outputs"]]
    assert len(names) == len(set(names))
    for step in pipeline.steps:
        tool, read = tools[step.id], main["steps"][step.id]["in"]
        assert _worked_out(_listing(tool)["work/command.sh"], {}) == f"{step.command}\n"
        assert {source.split("/")[0] for source in read.values() if "/" in source} == set(step.after)
        assert set(step.files) <= set(_listing(tool))
        assert set(tool["hints"].get("SoftwareRequirement", {}).get("packages", {})) == {
            _package(package)[0] for package in step.packages
        }
        assert tool["hints"]["ResourceRequirement"] == {"coresMin": step.threads}
        assert ("cwltool:CUDARequirement" in tool["hints"]) == step.gpu
    (tmp_path / "workflow.cwl").write_text(files["workflow.cwl"], encoding="utf-8")
    again = import_from_cwl(tmp_path / "workflow.cwl")
    assert [node["id"] for node in again["nodes"]] == [node["id"] for node in workflow["nodes"]]
    assert "portable" not in again and "portable" in json.loads(files["workflow.json"])


# -- what it runs -----------------------------------------------------------


def test_the_pipeline_runs_with_nothing_but_what_the_file_says(tmp_path: Path) -> None:
    word = r"""it's ${HOME} $(x) `y` \ \\ \$( {z} "q" """.strip()
    workflow = _workflow(
        [
            _node("bionodulo_python", "input_file", file="/home/me/my data/Grüße $1 (a).txt"),
            _node("make 1", "xp_make", text=word),
            _node("direct", "xp_loud", file="in/a=b.txt"),
            _node("main", "gate", condition_mode="is_not_empty", on_fail="skip"),
            _node("shut", "gate", condition_mode="always_fail", on_fail="skip"),
            _node("behind-shut", "xp_loud"),
            _node("each", "foreach", items=["x", "y"]),
            _node("body", "xp_told"),
            _node("step folder", "xp_join", files=[]),
        ],
        "bionodulo_python.file > main.value", "direct.loud > shut.value", "shut.output > behind-shut.file",
        "each.iteration > body.value", "main.output > body.extra", "body.told > each.body_result",
        "main.output > step folder.files", "make 1.made > step folder.files", "direct.twice > step folder.files",
    )
    registry = registry_with(tmp_path / "own steps")
    left = _run(_export(workflow, registry), {"data/Grüße_1_a_.txt": "hello\n", "in/a=b.txt": "b\n"}, tmp_path)
    (joined,) = left["step_folder"].rglob("joined.out")
    assert joined.read_text(encoding="utf-8").splitlines() == ["hello", word, "B\tB"]
    def record(step: str) -> dict[str, Any]:
        return json.loads((left[step] / ".bionodulo-step").read_text(encoding="utf-8"))

    assert record("behind_shut")["skipped"] is True and record("main")["skipped"] is False
    assert len(record("each")["outputs"]["results"]) == 2


def test_a_workflow_of_tools_alone_needs_no_bionodulo() -> None:
    files = _export(_workflow(
        [
            _node("view", "samtools_view", alignment="data/reads.sam", threads=3),
            _node("stats", "samtools_flagstat", threads=1),
            _node("unread", "samtools_sort", alignment="reads/b.sam"),
        ],
        "view.bam > stats.bam",
    ))
    assert not any("bionodulo" in name for name in files)
    main, tools = _read(files)
    assert list(main["inputs"]) == ["data_reads_sam", "reads_b_sam"]
    assert yaml.safe_load(files["job.yml"]) == {
        "data_reads_sam": {"class": "File", "path": "data/reads.sam"},
        "reads_b_sam": {"class": "File", "path": "reads/b.sam"},
    }
    view = tools["view"]
    assert view["requirements"]["EnvVarRequirement"]["envDef"] == {"LANG": "C.UTF-8"}
    assert "NetworkAccess" not in view["requirements"]
    assert view["hints"]["ResourceRequirement"] == {"coresMin": 3}
    assert re.fullmatch(r"[\d.]+", view["hints"]["SoftwareRequirement"]["packages"]["samtools"]["version"][0])
    assert set(_listing(tools["stats"])) == {"work/command.sh", "results/view"}
    assert "BioNodulo package" not in files["README.md"] and "bionodulo_python" not in files["README.md"]


def test_a_workflow_without_files_starts_as_it_is(tmp_path: Path) -> None:
    files = _export(_workflow([_node("one", "xp_make"), _node("two", "xp_make")]), registry_with(tmp_path))
    main, tools = _read(files)
    assert not main["inputs"] and yaml.safe_load(files["job.yml"]) == {}
    # Two steps of one type are two tools.
    assert set(tools) == {"one", "two"}


# -- names, files and texts -------------------------------------------------


def test_any_text_arrives_as_it_was_written() -> None:
    signs = ["$", "(", ")", "{", "}", "\\", '"', "'", "`", "a", " ", "#", "é", "\t", "$(", "${", "\\$(", "inputs.x"]
    chosen = random.Random(7)
    for _ in range(3000):
        text = "".join(chosen.choices(signs, k=chosen.randrange(1, 12)))
        assert _worked_out(_as_text(text), {}) == text


@pytest.mark.parametrize("text", [
    "1e5", "0o17", "0x1f", "yes", "null", "~", "12:30", "- a", "a: b", "# a", "a #b", "{a}", "[a", "*a", "&a", "!a", "%a", "é", "'", '"', "",
    " a ", "a\nb", "a\u2028\n", "a\nb\n", "\ta\n", "a\x85b", "\U0001f9ec", "2027-01-01", "=", "<<", "a " * 400,
])
def test_a_text_stays_a_text_in_yaml(text: str) -> None:
    written = _yaml({"label": text, "list": [text]})
    assert yaml.safe_load(written) == {"label": text, "list": [text]}
    # YAML 1.2, which the runners read, takes more words for numbers than PyYAML does.
    plain = re.search(r"list: \[([^\"'\]]*)\]", written)
    assert plain is None or re.match(r"[A-Za-z]", plain[1])


def test_a_label_of_several_lines_and_odd_names_do_no_harm(tmp_path: Path) -> None:
    title = 'first "line"\nsecond: {line} # $(none) \'x\''
    files = _export(_workflow(
        [
            _node("1 a", "xp_loud", file="data/a.txt", ui={"title": title}),
            _node("data_a_txt", "xp_loud", file="data/a.txt"),
            _node("main", "xp_loud", file="data/a.txt"),
            _node("main tool", "xp_loud", file="data/a=b.txt"),
        ],
        name="Name: of\nthe #workflow",
    ), registry_with(tmp_path))
    main, tools = _read(files)
    assert main["label"] == "Name: of the #workflow"
    assert tools["step_1_a"]["label"] == " ".join(title.split())
    names = [*main["inputs"], *main["steps"], *main["outputs"]]
    assert len(names) == len(set(names)) == 2 + 4 + 4
    ids = ["main", *(tool["id"] for tool in tools.values())]
    assert len(ids) == len(set(ids))
    # cwltool takes the sign = in a name only when it is told to.
    assert "--relax-path-checks" in files["README.md"]


@pytest.mark.parametrize("step", ["class", "read"])
def test_no_input_has_the_name_that_cwl_gives_a_kind_of_file(step: str) -> None:
    """A set of inputs with a field named class is taken for a file or a folder by cwltool."""
    files = _export(_workflow(
        [_node(step, "input_file", file="class"), _node(f"from {step}", "gate", condition_mode="file_exists", on_fail="halt"),
         _node("behind", "samtools_flagstat", bam="class/a.bam")],
        f"{step}.file > from {step}.value", f"from {step}.output > behind.bam_index",
    ))
    main, tools = _read(files)
    inputs = [main["inputs"], yaml.safe_load(files["job.yml"]), *(tool["inputs"] for tool in tools.values())]
    assert step in tools and not any("class" in names for names in inputs)
    for name, step in main["steps"].items():
        assert set(step["in"]) == set(tools[name]["inputs"])
        references = re.findall(r"\$\(inputs\.(\w+)", json.dumps(tools[name]["requirements"]))
        assert set(references) == set(step["in"])


def test_an_index_beside_a_file_goes_along() -> None:
    node_class = next(
        node_class for node_type in shared_builtin_registry().object_info()
        if ".bai" in (getattr(node_class := shared_builtin_registry().get(node_type), "FILES_BESIDE", {}) or {}).get("bam", ())
    )
    main, tools = _read(_export(_workflow([_node("call", node_class.NODE_ID, bam="data/a.bam")])))
    wanted = {"pattern": "^.bai", "required": False}
    assert wanted in main["inputs"]["data_a_bam"]["secondaryFiles"]
    assert tools["call"]["inputs"]["data_a_bam"]["secondaryFiles"] == main["inputs"]["data_a_bam"]["secondaryFiles"]


def test_what_comes_with_the_pipeline_is_not_asked_for() -> None:
    files = _export(load_template("deseq2_differential_expression"))
    main, _tools = _read(files)
    (brought,) = [name for name in files if name.startswith("templates/data/")]
    (held,) = [entry for entry in main["inputs"].values() if entry.get("default", {}) == {"class": "File", "location": brought}]
    assert held["type"] == "File"
    assert yaml.safe_load(files["job.yml"]) == {"bionodulo_python": "python"}


def test_a_folder_is_staged_once_with_what_lies_in_it() -> None:
    one = _node("one", "input_file", file="in/a.txt")
    both = _workflow([_node("all", "input_directory", directory="in"), one])
    main, tools = _read(_export(_workflow([_node("sub", "subgraph", workflow=both, input_ports=[], output_ports=[]), one])))
    assert main["inputs"]["in"]["type"] == "Directory"
    assert "in" in _listing(tools["sub"]) and "in/a.txt" not in _listing(tools["sub"])
    assert "in/a.txt" in _listing(tools["one"])


def test_a_credential_is_in_no_file_and_named_in_the_start(tmp_path: Path) -> None:
    files = _export(
        _workflow([_node("asks", "xp_asks", api_key="made-up-value-1", headers="", stored="")]), registry_with(tmp_path)
    )
    assert "made-up-value-1" not in "".join(files.values())
    assert "--preserve-environment SECRET_ASKS_API_KEY" in files["README.md"]


def test_versions_of_packages() -> None:
    assert _package("samtools=1.23.1") == ("samtools", {"version": ["1.23.1"]})
    assert _package("macs2=2.2.9.1=py311hdad781d_1") == ("macs2", {"version": ["2.2.9.1"]})
    assert _package("python=3.12.*") == ("python", {"version": ["3.12"]})
    assert _package("bioconda::argparse=1.4") == ("argparse", {"version": ["1.4"]})
    assert _package("openjdk>=17") == ("openjdk", {}) and _package("perl") == ("perl", {})


# -- the way back -----------------------------------------------------------


def test_the_exported_file_opens_as_the_workflow_it_was_made_of(tmp_path: Path) -> None:
    workflow = _workflow(
        [_node("a b", "input_file", file="data/a.txt", ui={"title": "Mine"}), _node("n", "note", text="Keep\nthis")],
        description="Kept too",
    )
    place = tmp_path / "workflow.cwl"
    text = _export(workflow)["workflow.cwl"]
    place.write_text(text, encoding="utf-8")
    assert import_from_cwl(place) == {**workflow, "groups": []}
    place.write_text(text.replace("Mine", "Changed", 1), encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        import_from_cwl(place)


def test_the_files_of_an_older_export_still_open(tmp_path: Path) -> None:
    workflow = _workflow([_node("a", "input_file", file="data/a.txt")])
    files = stamp_workflow_bundle({"workflow.cwl": "{}", "tools/a.cwl": "{}"}, workflow)
    (tmp_path / "tools").mkdir()
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert import_from_cwl(tmp_path / "workflow.cwl") == workflow


def test_a_foreign_file_in_yaml_is_refused_with_a_reason(tmp_path: Path) -> None:
    place = tmp_path / "workflow.cwl"
    place.write_text("class: Workflow\ncwlVersion: v1.2\nsteps: {}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="written as JSON"):
        import_from_cwl(place)


def test_the_registry_is_the_one_it_is_given(tmp_path: Path) -> None:
    workflow = _workflow([_node("a", "xp_make")])
    with pytest.raises(ValueError, match="not installed here: xp_make"):
        export_to_cwl(workflow, shared_builtin_registry())
    assert "custom_nodes/" not in "".join(export_to_cwl(workflow, registry_with(tmp_path))["workflow.cwl"])
