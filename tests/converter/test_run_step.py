"""A pipeline run step by step leaves what the engine leaves in one run."""

from __future__ import annotations

import asyncio
import gzip
import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.converter import run_step
from bionodulo.converter.portable import portable_pipeline

pytest.register_assert_rewrite("tests.converter.pipeline_runs")

from tests.converter import pipeline_runs  # noqa: E402
from tests.converter.pipeline_runs import Stepwise, compare, in_shell, registry_with, run_whole  # noqa: E402


def _node(node_id: str, node_type: str, **fields: Any) -> dict[str, Any]:
    extra = {key: fields.pop(key) for key in ("ui", "meta", "outputs", "continue_on_fail") if key in fields}
    return {"id": node_id, "type": node_type, "params": fields, **extra}


def _links(*links: str) -> list[dict[str, Any]]:
    """Links written ``node.output > node.input``."""
    found = []
    for number, link in enumerate(links):
        (source, output), (target, port) = (end.strip().rsplit(".", 1) for end in link.split(">"))
        found.append({"id": f"e{number}", "from": {"node": source, "output": output}, "to": {"node": target, "input": port}})
    return found


def _workflow(nodes: list[dict[str, Any]], *links: str, **fields: Any) -> dict[str, Any]:
    return {"version": "2.0", "name": "Try", "nodes": nodes, "edges": _links(*links), **fields}


FILES = {"data/a.txt": "first\n", "in/b.txt": "second\nthird\n", "top.txt": "top\n"}


def _files_and_values() -> dict[str, Any]:
    return _workflow(
        [
            _node("make-1", "xp_make", text="it's a $word; `x` \"y\""),
            _node("make 2", "xp_make"),
            _node("join", "xp_join", files=[]),
            _node("loud", "xp_loud"),
            _node("bash", "xp_bash", word="a'b $c"),
            _node("prepared", "xp_prepared"),
            _node("reads", "input_file", file="data/a.txt", ui={"validation": {"outputs": {"file": {"min_size_bytes": 1}}}}),
            _node("typed", "xp_loud", file="in/b.txt"),
            _node("kinds", "xp_kinds"),
            _node("told", "xp_told"),
            _node("told-json", "xp_told"),
            _node("told-files", "xp_told", seed=3),
            _node("told-again", "xp_told"),
            _node("silent", "xp_silent"),
        ],
        "make 2.made > join.files", "make-1.made > join.files", "reads.file > join.files",
        "join.joined > loud.file", "loud.twice > bash.file", "loud.loud > prepared.file", "reads.file > kinds.file",
        "kinds.mixed > told.value", "kinds.odd > told.extra", "kinds.json > told-json.value",
        "kinds.nothing > told-json.extra", "kinds.files > told-files.value", "kinds.number > told-files.extra",
        # A value handed on twice still names the file of the first step.
        "told-files.same > told-again.value", "kinds.text > told-again.extra", "typed.loud > silent.value",
    )


def _branches() -> dict[str, Any]:
    return _workflow(
        [
            _node("reads", "input_file", file="data/a.txt"),
            _node("open", "gate", condition_mode="is_not_empty", on_fail="skip"),
            _node("shut", "gate", condition_mode="string_equals", compare_to="never", on_fail="skip"),
            _node("behind-open", "xp_loud"),
            _node("behind-shut", "xp_loud"),
            _node("further", "xp_told"),
            _node("choose", "if_condition", value="b", condition_mode="string_equal", compare_to="a"),
            _node("yes", "xp_told"),
            _node("no", "xp_told"),
            _node("both", "merge", num_inputs=2, strategy="append"),
            _node("after-both", "xp_told"),
        ],
        "reads.file > open.value", "reads.file > shut.value", "open.output > behind-open.file",
        "shut.output > behind-shut.file", "behind-shut.loud > further.value", "choose.true > yes.value",
        "choose.false > no.value", "yes.same > both.input_0", "no.same > both.input_1", "both.merged > after-both.value",
    )


def _loops() -> dict[str, Any]:
    return _workflow(
        [
            _node("reads", "input_file", file="data/a.txt"),
            _node("each", "foreach", items=["x", "y"]),
            _node("body", "xp_told"),
            _node("inner", "xp_make"),
            _node("results", "xp_told"),
            _node("while", "while_loop", condition_mode="numeric_less", compare_to="2", value=0, max_iterations=5),
            _node("counted", "counter_accumulator", operation="increment"),
            _node("while-told", "xp_told"),
            _node("side", "parallel_for", items=["p", "q", "r"], max_concurrency=2),
            _node("side-body", "xp_told"),
            _node("side-told", "xp_told"),
        ],
        "each.iteration > body.value", "reads.file > body.extra", "body.told > inner.after", "inner.made > each.body_result",
        "each.results > results.value", "each.count > results.extra",
        "while.iteration > counted.operand", "counted.value > while._body_result", "while.results > while-told.value",
        "side.iteration > side-body.value", "side-body.same > side._parallel_results", "side.results > side-told.value",
    )


def _guarded() -> dict[str, Any]:
    return _workflow(
        [
            _node("reads", "input_file", file="data/a.txt"),
            _node("guard", "try_catch", max_retries=1, retry_delay=0),
            _node("breaks", "xp_breaks"),
            _node("instead", "xp_told"),
            _node("told", "xp_told"),
            _node("goes-on", "xp_breaks", value=1, continue_on_fail=True),
            _node("why", "xp_told"),
        ],
        "reads.file > guard.try_input", "guard.try > breaks.value", "breaks.out > guard._try_result",
        "guard.catch > instead.value", "instead.told > guard._catch_result", "guard.output > told.value",
        "guard.succeeded > told.extra", "goes-on.error_type > why.value",
    )


def _nested() -> dict[str, Any]:
    inner = _workflow(
        [_node("in", "xp_told"), _node("loud", "xp_loud", file="in/b.txt")],
        "loud.loud > in.extra",
    )
    return _workflow(
        [
            _node("reads", "input_file", file="{{ reads }}"),
            _node(
                "sub", "subgraph", workflow=inner,
                input_ports=[
                    {"name": "value", "innerNodeId": "in", "innerSlot": "value"},
                    {"name": "seed", "innerNodeId": "in", "innerSlot": "seed"},
                ],
                output_ports=[{"name": "told", "innerNodeId": "in", "innerSlot": "told"}],
            ),
            _node("off", "xp_loud", meta={"muted": True}),
            _node("behind-off", "xp_told"),
            _node("passes", "xp_loud", ui={"bypassed": True}),
            _node("behind-passes", "xp_join"),
            _node("told", "xp_told", seed="{{ seed }}"),
        ],
        "reads.file > sub.value", "sub.told > told.value", "reads.file > off.file", "off.loud > behind-off.value",
        "reads.file > passes.file", "passes.loud > behind-passes.files",
        parameters=[{"name": "seed", "type": "int", "value": 11}, {"name": "reads", "type": "string", "default": "data/a.txt"}],
    )


def _reports_and_switches() -> dict[str, Any]:
    return _workflow(
        [
            _node("reads", "input_file", file="data/a.txt"),
            _node("off", "xp_loud", meta={"muted": True}, ui={"title": "The muted one"}),
            _node("behind-off", "xp_loud"),
            _node("shut", "gate", condition_mode="always_fail", on_fail="skip"),
            _node("loud", "xp_loud"),
            _node("report", "html_report", title="What there is", tables=[]),
            _node("way", "switch", value="two", cases="one,two", num_branches=2),
            _node("first", "xp_told"),
            _node("second", "xp_told"),
            _node("meet", "merge", num_inputs=2, strategy="first_valid"),
            _node("again", "retry", max_retries=2, delay_seconds=0),
            _node("later", "xp_second"),
            _node("switches", "xp_switches_off", which="switched"),
            _node("between", "xp_told"),
            _node("switched", "xp_told"),
            _node("behind-switched", "xp_told"),
        ],
        "reads.file > off.file", "off.loud > behind-off.file", "reads.file > shut.value", "reads.file > loud.file",
        "behind-off.loud > report.tables", "shut.output > report.tables", "loud.loud > report.tables",
        "way.output_1 > first.value", "way.output_2 > second.value", "first.same > meet.input_0",
        "second.same > meet.input_1", "reads.file > again.input", "again.passthrough > later.value",
        "reads.file > switches.value", "switches.out > between.value", "between.same > switched.value",
        "switched.same > behind-switched.value",
    )


def _levels_in_levels() -> dict[str, Any]:
    innermost = _workflow([_node("told", "xp_told", seed="{{ subgraph_seed }}"), _node("word", "xp_packed")], "word.word > told.extra")
    ports = {
        "input_ports": [{"name": "value", "innerNodeId": "told", "innerSlot": "value"}],
        "output_ports": [{"name": "told", "innerNodeId": "told", "innerSlot": "told"}],
    }
    inner = _workflow(
        [
            _node("each", "foreach", items="p,q"),
            _node("deep", "subgraph", workflow=innermost, **ports),
            _node("all", "xp_join", files=[]),
        ],
        "each.iteration > deep.value", "deep.told > each.body_result", "each.results > all.files",
    )
    return _workflow(
        [
            _node("Äußere 1", "subgraph", workflow=inner, input_ports=[],
                  output_ports=[{"name": "all", "innerNodeId": "all", "innerSlot": "joined"}]),
            _node("each/out".replace("/", " "), "foreach", items=["x"]),
            _node("sub in loop", "subgraph", workflow=innermost, **ports),
            _node("2 told", "xp_told"),
        ],
        "each out.iteration > sub in loop.value", "sub in loop.told > each out.body_result",
        "Äußere 1.all > 2 told.value", "each out.results > 2 told.extra",
    )


_CODE = r'''import re
output = [re.sub("\\.fastq\\.gz$", "", name) for name in ["s1.fastq.gz", "N:\t2"]]
'''
_KINDS = '''import collections, datetime
output = [collections.Counter("aab"), collections.defaultdict(list, a=[1]), {2: "b", 1: "t"}, "a name \\udc80 that is no text"]
unread = {"made": datetime.date(2026, 1, 2)}
'''


def _what_people_write() -> dict[str, Any]:
    """Patterns that look like paths, folders in odd places, values of every kind."""
    return _workflow(
        [
            _node("code", "xp_code", code=_CODE),
            _node("text", "string_format", template=r"ends in \\.fastq, s:/:_:g, N:\t{n} and /root/item/name", variables_json='{"n": 3}'),
            _node("folder", "xp_folder"),
            _node("opens", "xp_opens"),
            _node("kinds", "xp_code", code=_KINDS),
            _node("same", "xp_code", code="output = [type(item).__name__ + repr(item) for item in value]"),
            _node("top", "xp_join", files=["./top.txt"]),
            _node("top-again", "xp_prepared", file="./top.txt"),
            _node("slash", "xp_told", value="in/"),
            _node("with-index", "xp_with_index"),
            _node("sees", "xp_sees_index"),
            _node("moves", "xp_moves"),
            _node("signs", "xp_bash_signs"),
            # A text that is also the name of a file beside the pipeline stays a text.
            _node("each", "foreach", items="in/b.txt"),
            _node("body", "xp_told"),
        ],
        "folder.folder > opens.folder", "folder.option > opens.option", "folder.by_path > opens.by_path",
        "folder.json > opens.json", "kinds.output > same.value", "with-index.made > sees.file", "with-index.made > moves.file",
        "with-index.made > signs.file", "each.iteration > body.value", "body.told > each.body_result",
    )


def _stored_keys() -> dict[str, Any]:
    return _workflow(
        [
            _node("reads", "input_file", file="data/a.txt"), _node("first", "cache_control", cache_key="k"),
            _node("between", "xp_told"), _node("second", "cache_control", cache_key="k"), _node("behind", "xp_told"),
        ],
        "reads.file > first.input", "first.output > between.value", "between.same > second.input", "second.output > behind.value",
    )


WORKFLOWS = [
    _files_and_values, _branches, _loops, _guarded, _nested, _reports_and_switches, _levels_in_levels, _what_people_write,
    _stored_keys,
]


@pytest.mark.parametrize("made", WORKFLOWS, ids=lambda made: made.__name__[1:])
def test_steps_by_themselves_leave_what_the_whole_run_leaves(made: Any, tmp_path: Path) -> None:
    pipeline = compare(made(), FILES, tmp_path)
    kinds = {step.node_id: step.kind for step in pipeline.steps}
    if made is _files_and_values:
        assert {node_id for node_id, kind in kinds.items() if kind == "tool"} == {
            "make-1", "make 2", "join", "loud", "bash", "typed", "reads"
        }
    if made is _nested:
        assert "off" not in kinds and "passes" not in kinds
        # What a bypassed step hands on is known, so the tool behind it stays a tool.
        assert kinds["behind-passes"] == "tool"
    if made is _what_people_write:
        assert {node_id: kinds[node_id] for node_id in ("top", "signs", "sees", "moves")} == {
            "top": "tool", "signs": "tool", "sees": "engine", "moves": "tool"
        }


def test_a_step_leaves_the_code_of_the_person_as_it_is(tmp_path: Path) -> None:
    pipeline = portable_pipeline(_workflow([_node("p", "xp_packed")]), registry_with(tmp_path / "own steps"))
    folder = tmp_path / "pipeline"
    pipeline_runs._lay_out({**pipeline.support, "workflow.json": json.dumps(pipeline.workflow)}, folder)
    # An empty variable is none: byte code is written, as on the computer of a person.
    done = in_shell(pipeline.steps[0].command, folder, PYTHONDONTWRITEBYTECODE="")
    assert done.returncode == 0, done.stderr
    left = {path.relative_to(folder).as_posix() for path in (folder / "custom_nodes").rglob("*") if path.is_file()}
    assert left == set(pipeline.support)


def test_two_files_of_a_like_name_stay_two(tmp_path: Path) -> None:
    files = {"data/sample 1.txt": "with a blank\n", "data/sample_1.txt": "with a line\n"}
    workflow = _workflow(
        [_node("a", "input_file", file="data/sample 1.txt"), _node("b", "input_file", file="data/sample_1.txt"), _node("j", "xp_join", files=[])],
        "a.file > j.files", "b.file > j.files",
    )
    pipeline = portable_pipeline(workflow, registry_with(tmp_path / "own steps"))
    other = {entry.original: entry.path for entry in pipeline.files}["data/sample 1.txt"]
    assert other != "data/sample_1.txt"
    steps = Stepwise(pipeline, {**files, other: "with a blank\n"}, tmp_path / "steps")
    steps.run()
    assert (steps.kept / "j" / "xp_join" / "joined.out").read_text() == "with a blank\nwith a line\n"


def test_an_inner_workflow_brings_its_files_and_the_steps_of_a_person(tmp_path: Path) -> None:
    inner = _workflow([_node("m", "xp_make", text="{{ word }}"), _node("l", "xp_loud"), _node("p", "xp_packed")], "m.made > l.file",
                      parameters=[{"name": "word", "type": "string", "default": "none"}])
    workflow = _workflow(
        [_node("by-path", "sub_workflow", workflow_path="flows/inner.json", inputs='{"word": "hello"}'),
         _node("by-name", "sub_workflow", workflow_path="inner"), _node("reads", "xp_told"), _node("reads-too", "xp_told")],
        "by-path.outputs > reads.value", "by-name.outputs > reads-too.value",
    )
    pipeline = portable_pipeline(workflow, registry_with(tmp_path / "own steps"))
    assert [step.files for step in pipeline.steps[:2]] == [("flows/inner.json",), ("workflows/inner.json",)]
    text = json.dumps(inner)
    steps = Stepwise(pipeline, {"flows/inner.json": text, "workflows/inner.json": text}, tmp_path / "steps")
    steps.run()
    assert "HELLO" in (steps.kept / "reads" / "told.json").read_text()
    assert "NONE" in (steps.kept / "reads_too" / "told.json").read_text()


def test_a_file_in_the_folder_for_temporary_files_is_handed_on(tmp_path: Path) -> None:
    code = "import tempfile\nplace = tempfile.NamedTemporaryFile('w', delete=False)\nplace.write('kept')\nplace.close()\noutput = place.name\n"
    workflow = _workflow([_node("makes", "xp_code", code=code), _node("told", "xp_told")], "makes.output > told.value")
    steps = Stepwise(portable_pipeline(workflow, registry_with(tmp_path / "own steps")), {}, tmp_path / "steps")
    makes, told = steps.pipeline.steps
    gone = tmp_path / "gone"
    gone.mkdir()
    done = steps.run_one(makes, 0, TMP=str(gone), TEMP=str(gone), TMPDIR=str(gone))
    assert done.returncode == 0, done.stderr
    for left in gone.iterdir():
        left.unlink()
    assert steps.run_one(told, 1).returncode == 0
    assert '"kept"' in (steps.kept / "told" / "told.json").read_text()


def test_a_value_that_cannot_be_written_stops_only_a_step_whose_reader_needs_it(tmp_path: Path) -> None:
    workflow = _workflow([_node("kinds", "xp_code", code=_KINDS), _node("told", "xp_told")], "kinds.unread > told.value")
    steps = Stepwise(portable_pipeline(workflow, registry_with(tmp_path / "own steps")), {}, tmp_path / "steps")
    done = steps.run_one(steps.pipeline.steps[0], 0)
    assert done.returncode == 1 and "its output unread holds a value of the kind date" in done.stderr


def _with_link(folder: Path) -> None:
    """data/a.txt as a pipeline program hands a file on: a link to one of another name."""
    (folder / "store").mkdir(parents=True)
    (folder / "store" / "dataset_7.dat").write_text("first\n")
    (folder / "data").mkdir()
    try:
        (folder / "data" / "a.txt").symlink_to(folder / "store" / "dataset_7.dat")
    except OSError as exc:
        pytest.skip(f"host cannot create symlinks: {exc}")


def test_a_linked_file_keeps_its_own_name(tmp_path: Path) -> None:
    workflow = _workflow(
        [_node("reads", "input_file", file="data/a.txt"), _node("loud", "xp_loud"), _node("told", "xp_told", value="x"),
         _node("direct", "xp_moves", file="data/a.txt")],
        "reads.file > loud.file",
    )
    registry = registry_with(tmp_path / "own steps")
    _with_link(tmp_path / "whole")
    whole = run_whole(workflow, {}, tmp_path / "whole", registry)
    assert Path(whole["node_results"]["reads"]["outputs"]["file"]).name == "a.txt"
    pipeline = portable_pipeline(workflow, registry)
    _with_link(tmp_path / "pipeline")
    (tmp_path / "pipeline" / "workflow.json").write_text(json.dumps(pipeline.workflow))
    pipeline_runs._lay_out(dict(pipeline.support), tmp_path / "pipeline")
    for step in pipeline.steps:
        done = in_shell(step.command, tmp_path / "pipeline")
        assert done.returncode == 0, done.stderr
    assert (tmp_path / "pipeline/results/reads/a.txt").is_file()
    assert (tmp_path / "pipeline/results/loud/xp_loud/loud.txt").read_text() == "FIRST\n"


@pytest.mark.parametrize("held, code", [
    (gzip.compress(b"read\n" * 9999), 0), (gzip.compress(b"read\n" * 9999)[:-20], 1), (b"not packed\n", 0),
    (gzip.compress(b"read\n") + b"behind", 0),
], ids=["whole", "breaks off", "not packed", "more behind"])
def test_a_tool_step_stops_at_a_packed_file_that_breaks_off(held: bytes, code: int, tmp_path: Path) -> None:
    pipeline = portable_pipeline(_workflow([_node("c", "compress_file", input="data/r.fq.gz")]), registry_with(tmp_path / "own steps"))
    assert pipeline.steps[0].kind == "tool"
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "r.fq.gz").write_bytes(held)
    done = in_shell(pipeline.steps[0].command, tmp_path)
    assert done.returncode == code, done.stderr
    assert ("data/r.fq.gz breaks off" in done.stderr) == bool(code)


def test_files_from_elsewhere_and_credentials_reach_the_step(tmp_path: Path) -> None:
    elsewhere = tmp_path / "some where" / "c.txt"
    elsewhere.parent.mkdir()
    elsewhere.write_text("third\n")
    workflow = _workflow(
        [
            _node("reads", "input_file", file=str(elsewhere)),
            _node("any", "xp_told", value=str(elsewhere)),
            _node("asks", "xp_asks", api_key="made-up-value-1", headers='{"Authorization": "Bearer made-up-value-2", "X": "1"}',
                  stored="credential://my_key"),
            _node("told", "xp_told"),
        ],
        "asks.length > told.value",
    )
    variables = {"BIONODULO_API_SECRETS__MY_KEY": "seven77"}
    pipeline = portable_pipeline(workflow, registry_with(tmp_path / "ask"))
    # A person sets what the pipeline asks for.
    for entry in pipeline.workflow["portable"]["secrets"]:
        variables[entry["variable"]] = "made-up-value-1" if entry["place"][-1] == "api_key" else "made-up-value-2"
    assert set(variables) == set(pipeline.secrets)
    pipeline = compare(
        workflow, {}, tmp_path, stored_keys={"my_key": "seven77"}, beside={"data/c.txt": "third\n"}, **variables
    )
    assert "made-up" not in json.dumps(pipeline.workflow)


def test_a_credential_that_is_not_set_is_asked_for_by_name(tmp_path: Path) -> None:
    workflow = _workflow([_node("asks", "xp_asks", api_key="made-up-value-1"), _node("other", "xp_packed")])
    pipeline = portable_pipeline(workflow, registry_with(tmp_path / "own steps"))
    steps = Stepwise(pipeline, {}, tmp_path / "steps")
    asks, other = pipeline.steps
    done = steps.run_one(asks, 0)
    assert done.returncode == 1 and pipeline.secrets[0] in done.stderr
    # A step that does not need it runs.
    assert steps.run_one(other, 1).returncode == 0


def test_a_step_that_fails_ends_with_an_error_and_leaves_no_record(tmp_path: Path) -> None:
    workflow = _workflow(
        [_node("breaks", "xp_breaks", value=1), _node("behind", "xp_told")], "breaks.out > behind.value"
    )
    pipeline = portable_pipeline(workflow, registry_with(tmp_path / "own steps"))
    steps = Stepwise(pipeline, {}, tmp_path / "steps")
    done = steps.run_one(pipeline.steps[0], 0)
    assert done.returncode == 1 and "broken on purpose" in done.stderr
    (steps.kept / "breaks").mkdir()
    done = steps.run_one(pipeline.steps[1], 1)
    assert done.returncode == 1 and "did not finish" in done.stderr


def test_a_step_is_told_that_the_pipeline_made_its_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pipeline = portable_pipeline(_workflow([_node("told", "xp_told", value=1)]), registry_with(tmp_path / "own steps"))
    (tmp_path / "workflow.json").write_text(json.dumps(pipeline.workflow), encoding="utf-8")
    given = []

    async def plan_run(_executor: Any, _workflow: Any, _options: Any, environment: Any) -> Any:
        given.append(environment())
        raise ValueError("seen")

    monkeypatch.setattr("bionodulo.execution.engine.resume_check.plan_run", plan_run)
    # The step sets it for its process, which is that of the other tests here.
    monkeypatch.setenv("BIONODULO_MAX_THREADS", "1")
    with pytest.raises(run_step.StepError, match="seen"):
        asyncio.run(run_step.run_step(tmp_path / "workflow.json", "told", tmp_path / "results"))
    assert [environment.on_path for environment in given] == [True]


def test_a_tool_that_fails_is_an_error(tmp_path: Path) -> None:
    pipeline = portable_pipeline(
        _workflow([_node("t", "xp_join", files=["data/none.txt"])]), registry_with(tmp_path / "own steps")
    )
    assert pipeline.steps[0].kind == "tool"
    assert in_shell(pipeline.steps[0].command, tmp_path).returncode != 0
