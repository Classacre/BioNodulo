"""The Galaxy export: what stands in its files, and its tools run as a Galaxy runs them."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest
import yaml

from bionodulo.converter import galaxy_converter
from bionodulo.converter.bundle import BIONODULO_ENVIRONMENT
from bionodulo.converter.galaxy_converter import export_to_galaxy, import_from_galaxy
from bionodulo.converter.portable import PortablePipeline, portable_pipeline
from bionodulo.execution.posix_shell import posix_shell_program
from bionodulo.workflow.export import export_pipeline
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.templates import load_template, template_paths

pytest.register_assert_rewrite("tests.converter.pipeline_runs")

from tests.converter import pipeline_runs  # noqa: E402
from tests.converter.pipeline_runs import REPOSITORY, Stepwise, compare  # noqa: E402

_BASH = posix_shell_program() if os.name == "nt" else "bash"
# The bash of Git for Windows, where no Galaxy runs, drops this letter from a line it evaluates.
_RETURN = "" if os.name == "nt" else "\r"


def _node(node_id: str, node_type: str, title: str = "", **params: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "params": params, "ui": {"title": title}}


def _workflow(nodes: list[dict[str, Any]], *links: str, **fields: Any) -> dict[str, Any]:
    edges = []
    for number, link in enumerate(links):
        (source, output), (target, port) = (end.strip().rsplit(".", 1) for end in link.split(">"))
        edges.append({"id": f"e{number}", "from": {"node": source, "output": output}, "to": {"node": target, "input": port}})
    return {"version": "2.0", "name": "Try", "nodes": nodes, "edges": edges, **fields}


def _tools(files: dict[str, str]) -> dict[str, ET.Element]:
    """The tools of an export by their file's name, each read as XML."""
    return {
        path[len("tools/"):-len(".xml")]: ET.fromstring(text)
        for path, text in files.items() if re.fullmatch(r"tools/[^/]+\.xml", path)
    }


def _script(tool: ET.Element) -> str:
    """The script Galaxy writes: what stands between #raw and #end raw, as it is."""
    text = tool.findtext("configfiles/configfile") or ""
    found = re.fullmatch(r"#raw\n(.*?)#end raw\n", text, re.DOTALL)
    assert found, text
    return found[1]


def _steps(files: dict[str, str]) -> dict[str, dict[str, Any]]:
    return {step["label"]: step for step in json.loads(files["workflow.ga"])["steps"].values()}


# -- run as a Galaxy does --------------------------------------------------


class InGalaxy(Stepwise):
    """Runs the tools of the export, each in an empty folder, with datasets whose names say nothing."""

    def __init__(self, pipeline: PortablePipeline, files: dict[str, str], folder: Path) -> None:
        super().__init__(pipeline, files, folder)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(galaxy_converter, "portable_pipeline", lambda *_args: pipeline)
            self.export = export_to_galaxy({}, None)
        self.place = folder / "the export"
        pipeline_runs._lay_out(self.export, self.place)
        self.datasets = folder / "datasets"
        self.datasets.mkdir()
        self.shown: dict[int, dict[str, str]] = {}

    def run(self, **environment: str) -> None:
        job = yaml.safe_load(self.export["job.yml"])
        tools = {tool.get("id"): tool for tool in _tools(self.export).values()}
        made: dict[tuple[int, str], str] = {}
        for step in json.loads(self.export["workflow.ga"])["steps"].values():
            if step["type"] == "data_input":
                made[step["id"], "output"] = self._upload(step["id"], job[step["label"]]["path"])
                continue
            given = {
                name: made[link["id"], link["output_name"]] for name, link in step["input_connections"].items()
            }
            tool = tools[step["tool_id"]]
            assert {param.get("name") for param in tool.iterfind("inputs/param")} == set(given)
            assert [output["name"] for output in step["outputs"]] == [output.get("name") for output in tool.find("outputs")]
            made[step["id"], "folder"] = self._job(step, tool, given, environment)

    def _upload(self, number: int, path: str) -> str:
        dataset = self.datasets / f"dataset_{number}.dat"
        if path in self.files:
            dataset.write_text(self.files[path], encoding="utf-8", newline="\n")
            return dataset.name
        folder = path.removesuffix(".tar")
        inside = {name: text for name, text in self.files.items() if name.startswith(f"{folder}/")}
        assert inside, path
        pipeline_runs._lay_out(inside, self.folder / "person")
        _in_bash(f"tar -cf ../datasets/{dataset.name} -C '{folder}' .", self.folder / "person")
        return dataset.name

    def _job(self, step: dict[str, Any], tool: ET.Element, given: dict[str, str], environment: dict[str, str]) -> str:
        work = self.folder / f"job {step['id']}"
        work.mkdir()
        script = self.folder / f"script{step['id']}"
        script.write_text(_script(tool), encoding="utf-8", newline="\n")
        dataset = f"dataset_{step['id']}.dat"
        values = {
            "step": f"../{script.name}", "folder": f"../datasets/{dataset}", "__tool_directory__": "../the export/tools",
            **{name: f"../datasets/{held}" for name, held in given.items()},
            **{f"{name}.ext": "data" for name in given},
        }
        command = re.sub(r"\$([\w.]+\w)", lambda found: values[found[1]], (tool.findtext("command") or "").strip())
        _in_bash(
            command, work, **{"BIONODULO_PYTHON": Path(sys.executable).as_posix(), **environment},
        )
        found = {}
        for pattern in tool.iterfind("outputs/collection/discover_datasets"):
            folder = work / pattern.get("directory", "")
            for path in folder.rglob("*"):
                name = path.relative_to(folder).as_posix()
                if path.is_file() and re.match(f"{pattern.get('pattern')}$", name):
                    assert name not in found, f"{name} is shown twice"
                    found[name] = pattern.get("format", "")
        self.shown[step["id"]] = found
        # The folder of a job is gone when the next one starts.
        shutil.rmtree(work)
        _in_bash(f"tar -xf ../datasets/{dataset} --strip-components=1", self.kept)
        return dataset


def _in_bash(command: str, folder: Path, **environment: str) -> None:
    path = os.pathsep.join([os.path.dirname(sys.executable), os.environ["PATH"]])
    done = subprocess.run(
        [_BASH, "-c", command], cwd=folder, capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, "PATH": path, "PYTHONPATH": str(REPOSITORY), "PYTHONDONTWRITEBYTECODE": "1", **environment},
    )
    assert done.returncode == 0, f"{command}\n{done.stdout}\n{done.stderr}"


def _mixed() -> dict[str, Any]:
    """Tool steps and engine steps, a gate that lets nothing through, a loop, and two steps of one type."""
    return _workflow(
        [
            _node("make-1", "xp_make", text="it's a $word; `x` \"y\" #end raw ]]> \x07 \x0b ü"),
            _node("make 2", "xp_make", text="#end raw"),
            _node("reads", "input_file", file="data/reads.txt"),
            _node("join", "xp_join", files=[]),
            _node("loud", "xp_loud", title='Say "it" <loud>\n& twice'),
            _node("shut", "gate", condition_mode="string_equals", compare_to="never", on_fail="skip"),
            _node("behind-shut", "xp_loud"),
            _node("each", "foreach", items=["x", "y"]),
            _node("body", "xp_told"),
            _node("results", "xp_told"),
        ],
        "make-1.made > join.files", "make 2.made > join.files", "reads.file > join.files", "join.joined > loud.file",
        "reads.file > shut.value", "shut.output > behind-shut.file", "each.iteration > body.value",
        "loud.loud > body.extra", "body.same > each.body_result", "each.results > results.value",
        name='A "mixed" <one> & more',
    )


def test_the_tools_do_what_the_engine_does(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runs: list[InGalaxy] = []

    def in_galaxy(*args: Any) -> InGalaxy:
        runs.append(InGalaxy(*args))
        return runs[0]

    monkeypatch.setattr(pipeline_runs, "Stepwise", in_galaxy)
    files = {"data/reads.txt": "first\n"}
    pipeline = compare(_mixed(), files, tmp_path)
    assert {step.kind for step in pipeline.steps} == {"tool", "engine"}
    shown = {step.id: runs[0].shown[number] for number, step in enumerate(pipeline.steps, len(pipeline.files))}
    read = {before for step in pipeline.steps for before in step.after}
    # A step nobody reads shows its files, each once and without the engine's record; the others show none.
    assert {step_id for step_id, found in shown.items() if found} == {step.id for step in pipeline.steps} - read - {"behind_shut"}
    assert shown["results"]["told.json"] == "txt"


def test_a_folder_of_the_person_is_one_packed_file() -> None:
    workflow = _workflow([_node("dir", "input_directory", directory="data/all of it")])
    registry = shared_builtin_registry()
    pipeline = portable_pipeline(workflow, registry)
    (folder,) = pipeline.files
    assert folder.kind == "folder"
    files = export_to_galaxy(workflow, registry)
    assert yaml.safe_load(files["job.yml"]) == {
        f"{folder.path} (folder, packed as .tar)": {"class": "File", "path": f"{folder.path}.tar"}
    }
    assert f"tar -cf {folder.path}.tar -C {folder.path} ." in files["README.md"]


def _helper(name: str) -> str:
    return getattr(galaxy_converter, name)


@pytest.mark.parametrize("around", ["", "reads"])
def test_a_folder_is_found_however_it_was_packed(around: str, tmp_path: Path) -> None:
    pipeline_runs._lay_out({"from/reads/a.txt": "a", "from/reads/sub/b.txt": "b"}, tmp_path)
    packed = "-C from reads" if around else "-C from/reads ."
    _in_bash(f"tar -cf packed.dat {packed}\n{_helper('_BRING_FOLDER')}\nunpack packed.dat tar data/reads", tmp_path)
    assert sorted(path.name for path in (tmp_path / "data/reads").iterdir()) == ["a.txt", "sub"]


def test_a_file_comes_under_its_own_name(tmp_path: Path) -> None:
    pipeline_runs._lay_out({"1.dat": "plain\n", "x.bam": "bam", "x.bam.bai": "index"}, tmp_path)
    _in_bash(
        f"{_helper('_BRING_FILE')}\n"
        # Galaxy unpacked it at the upload, and the step opens a packed file.
        "bring 1.dat txt data/a.txt && bring 1.dat txt data/a.txt.gz && gzip -cd data/a.txt.gz | cmp - 1.dat"
        " && gzip -c 1.dat > 2.dat && bring 2.dat txt.gz data/b.gz && cmp 2.dat data/b.gz"
        " && tar -cf 3.dat x.bam x.bam.bai && bring 3.dat tar 'in/x.bam' && cmp x.bam.bai in/x.bam.bai"
        " && bring 3.dat tar in/whole.tar && cmp 3.dat in/whole.tar"
        " && ! bring 3.dat tar in/other.bam 2> /dev/null && test ! -L data/a.txt",
        tmp_path,
    )


# -- what stands in the files ----------------------------------------------


@pytest.mark.parametrize("name", [path.stem for path in template_paths()])
def test_every_template_is_exported(name: str) -> None:
    registry = shared_builtin_registry()
    workflow = load_template(name)
    files = export_pipeline(workflow, "galaxy", registry)
    assert next(iter(files)) == "workflow.ga"
    pipeline = portable_pipeline(workflow, registry)
    tools = _tools(files)
    assert list(tools) == [step.id for step in pipeline.steps]
    assert [tool.get("file") for tool in ET.fromstring(files["tool_conf.xml"]).iter("tool")] == [f"{step_id}.xml" for step_id in tools]
    document = json.loads(files["workflow.ga"])
    inputs = {param.get("name"): step_id for step_id, tool in tools.items() for param in tool.iterfind("inputs/param")}
    for number, step in document["steps"].items():
        assert step["id"] == int(number)
        for port, link in step["input_connections"].items():
            assert link["id"] < step["id"] and port in inputs
            source = document["steps"][str(link["id"])]
            assert source["type"] == "data_input" or link["output_name"] in [output["name"] for output in source["outputs"]]
    marks = [step["uuid"] for step in document["steps"].values()]
    assert len(set(marks)) == len(marks) and all(uuid.UUID(mark).version == 4 for mark in marks)
    labels = [step["label"] for step in document["steps"].values()]
    assert len(set(labels)) == len(labels)
    for tool_id in (step["tool_id"] for step in document["steps"].values()):
        assert tool_id is None or "toolshed" not in tool_id
    for step in pipeline.steps:
        assert step.command in _script(tools[step.id])


def test_the_steps_keep_their_names_notes_and_places() -> None:
    workflow = _workflow(
        [
            {**_node("one", "string_primitive", "Same\nname", value="a"), "position": [10, 20]},
            {**_node("two", "string_primitive", "Same name", value="b"), "position": [30.5, -40]},
            _node("three", "string_primitive", "\x07<&>\"'", value="c"),
        ],
        description="What it is for",
    )
    files = export_to_galaxy(workflow, shared_builtin_registry())
    steps = _steps(files)
    assert list(steps) == ["Same name", "Same name (two)", "<&>\"'"]
    assert steps["Same name"]["position"] == {"left": 10, "top": 20}
    assert steps["Same name (two)"]["position"] == {"left": 30.5, "top": -40}
    assert json.loads(files["workflow.ga"])["annotation"] == "What it is for"
    assert _tools(files)["three"].get("name") == "<&>\"'"


def test_an_input_says_what_to_choose_and_is_asked_for_once() -> None:
    workflow = _workflow([
        _node("a", "input_file", "First", file="data/reads.fq"),
        _node("b", "input_file", "Second", file="data/reads.fq"),
        _node("c", "input_file", file="/home/somebody/Grüße & more.txt"),
    ])
    steps = _steps(export_to_galaxy(workflow, shared_builtin_registry()))
    inputs = {label: step for label, step in steps.items() if step["type"] == "data_input"}
    assert list(inputs) == ["data/reads.fq", "data/Grüße_more.txt"]
    assert inputs["data/reads.fq"]["annotation"] == "The file data/reads.fq. Read by: First, Second."
    assert "it was Grüße & more.txt" in inputs["data/Grüße_more.txt"]["annotation"]
    assert steps["First"]["input_connections"] == {"file_1": {"id": 0, "output_name": "output"}}


def test_an_input_names_the_index_a_step_looks_for_beside_it() -> None:
    steps = _steps(export_to_galaxy(
        _workflow([_node("call", "vcflib_vcffilter", input="data/a.vcf.gz")]), shared_builtin_registry()
    ))
    assert "With its index (a.vcf.gz.tbi) choose a .tar file of both." in steps["data/a.vcf.gz"]["annotation"]


def test_what_comes_along_is_asked_of_nobody() -> None:
    files = export_to_galaxy(load_template("r_visualization_pipeline"), shared_builtin_registry())
    assert files["job.yml"] == "{}\n"
    assert "tools/pipeline/templates/data/smoke/heatmap_data.csv" in files
    assert "heatmap_data.csv" not in files["README.md"]
    assert not any(step["type"] == "data_input" for step in _steps(files).values())


def test_no_two_tools_share_an_id() -> None:
    registry = shared_builtin_registry()

    def ids(text: str) -> list[str]:
        workflow = _workflow([_node("n1", "string_primitive", value=text), _node("n2", "string_primitive", value=text)])
        return [tool.get("id", "") for tool in _tools(export_to_galaxy(workflow, registry)).values()]

    # Two steps of a type, and two workflows that differ in one value only.
    assert len({*ids("a"), *ids("b")}) == 4
    # The same workflow again is the same tools.
    assert ids("a") == ids("a")
    assert all(re.fullmatch(r"bionodulo_[a-z0-9_]+", tool_id) for tool_id in ids("a"))


def test_a_workflow_of_tools_needs_no_bionodulo() -> None:
    workflow = _workflow(
        [
            _node("sort", "samtools_sort", alignment="data/a.bam", threads=2),
            _node("stats", "samtools_flagstat"),
        ],
        "sort.sorted_bam > stats.bam",
    )
    registry = shared_builtin_registry()
    pipeline = portable_pipeline(workflow, registry)
    assert [step.kind for step in pipeline.steps] == ["tool", "tool"]
    files = export_to_galaxy(workflow, registry)
    assert BIONODULO_ENVIRONMENT not in files and not any(path.startswith("tools/pipeline/") for path in files)
    assert "BIONODULO_PYTHON" not in "".join(files[f"tools/{step.id}.xml"] for step in pipeline.steps) + files["README.md"]
    sort = _tools(files)["sort"]
    assert [(found.text, found.get("version")) for found in sort.iterfind("requirements/requirement")] == [
        tuple(package.split("=")) for package in pipeline.steps[0].packages
    ]
    assert [(found.get("type"), found.text) for found in sort.iterfind("requirements/resource")] == [("cores_min", "2")]


@pytest.mark.parametrize(("spec", "expected"), [
    ("fastp=0.24.0", ("fastp", "0.24.0", "")),
    ("bash", ("bash", "", "")),
    ("python=3.12.*", ("python", "3.12", "")),
    ("macs2=2.2.9.1=py311_1", ("macs2", "2.2.9.1=py311_1", "")),
    ("openjdk>=17", ("openjdk", "", "the version >=17")),
    ("bioconda::x=1", ("x", "1", "")),
    ("other::x>=1,<2", ("x", "", "the channel other, the version >=1,<2")),
])
def test_a_package_as_galaxy_writes_it(spec: str, expected: tuple[str, str, str]) -> None:
    assert galaxy_converter._package(spec) == expected


def test_a_key_is_named_and_never_written() -> None:
    # Made up, and like no real key.
    secret = "not-a-real-one-" + "7" * 9
    workflow = _workflow([_node("ask", "http_request", url="https://example.org", auth_token=secret, auth_type="bearer")])
    registry = shared_builtin_registry()
    pipeline = portable_pipeline(workflow, registry)
    files = export_to_galaxy(workflow, registry)
    assert pipeline.secrets and all(name in files["README.md"] for name in pipeline.secrets)
    assert secret not in "".join(files.values())


@pytest.mark.parametrize("line", ["a 'b' \\ $x", "\x01\x7f" + _RETURN, "x #end raw", "x # END raw", "]]>", "ü \u2028 \ud800"])
def test_a_line_gets_through_a_tool_file(line: str) -> None:
    text = f"printf '%s' {galaxy_converter.shlex.quote(line)}"
    written = galaxy_converter._bash(text)
    inside = f"#raw\n{written}\n#end raw\n"
    assert ET.fromstring(f"<a><![CDATA[{inside}]]></a>").text == inside
    assert len(re.findall(r"#\s*end", written, re.IGNORECASE)) == 0
    done = subprocess.run([_BASH], input=f"{written}\n".encode(), capture_output=True, check=True)
    assert done.stdout == line.encode("utf-8", "surrogatepass")


def test_a_workflow_comes_back_from_its_file() -> None:
    workflow = load_template("fastq_qc_pipeline")
    files = export_to_galaxy(workflow, shared_builtin_registry())
    assert import_from_galaxy(files["workflow.ga"]) == json.loads(json.dumps(workflow))
    changed = json.loads(files["workflow.ga"])
    changed["steps"]["0"]["label"] = "another"
    with pytest.raises(ValueError, match="changed"):
        import_from_galaxy(json.dumps(changed))


def test_a_file_of_galaxy_itself_has_its_settings_as_text() -> None:
    imported = import_from_galaxy(json.dumps({
        "a_galaxy_workflow": "true", "name": "Theirs", "steps": {
            "0": {"id": 0, "type": "data_input", "label": "Reads", "tool_state": '{"format": ["fastq"]}'},
            "1": {
                "id": 1, "type": "tool", "label": "qc", "tool_id": "fastqc", "tool_state": '{"kmers": "7"}',
                "inputs": [{"name": "input_file"}], "input_connections": {"input_file": {"id": 0, "output_name": "output"}},
            },
        },
    }))
    assert [node["params"] for node in imported["nodes"]] == [{"format": ["fastq"]}, {"kmers": "7"}]
