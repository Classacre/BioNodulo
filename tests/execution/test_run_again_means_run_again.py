"""No older result comes back for a step that was to run again, or whose input is another one now.

Most steps here work on files that look the same to every key: only samples of
a large file are read, and the samples are made small enough here to miss what
the steps before have changed. Then the chain of keys alone says that it did.
"""

from __future__ import annotations

import asyncio
import copy
import gzip
import json
import os
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from bionodulo.execution import cache as cache_module
from bionodulo.execution.cache import CacheStore
from bionodulo.execution.engine import env_prefix, node_runner, resume_check
from bionodulo.execution.engine.env_prefix import WorkflowEnv, result_cache_key, result_cache_keys
from bionodulo.execution.engine.made_from import FilesRead, made_from_key
from bionodulo.execution.engine.node_policy import overrides_is_changed
from bionodulo.execution.errors import NodeCancelledError
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RunStore
from bionodulo.nodes.table_columns import UnpacksTablesNode
from tests.execution.test_stored_results_keep_their_files import (
    Policy,
    Step,
    edge,
    executor_for,
    node,
    step,
)
from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry
from tests.support.executor_doubles import execution_settings

SIZE = 4000
HIDDEN_AT = 1500  # Outside the first, middle and last block of a file of this size.


@pytest.fixture
def small_samples(monkeypatch: pytest.MonkeyPatch) -> None:
    """Files over 64 bytes count as large, and 3 times 16 bytes of them are read."""
    monkeypatch.setattr(cache_module, "_SAMPLE_BLOCK", 16)
    monkeypatch.setattr(cache_module, "_SAMPLES_ARE_ALL", 32)
    monkeypatch.setattr(cache_module, "WHOLE_FILE_LIMIT", 64)


def hide(folder: Path, text: str, name: str = "genome.fa") -> str:
    """A file that holds *text* where no sample is taken."""
    content = bytearray(b"A" * SIZE)
    content[HIDDEN_AT : HIDDEN_AT + len(text)] = text.encode()
    path = folder / name
    path.write_bytes(content)
    return str(path)


def hidden(path: Any) -> str:
    return Path(str(path)).read_bytes()[HIDDEN_AT : SIZE // 2 - 100].decode().rstrip("A")


CALLED: list[str] = []
WORLD: dict[str, str] = {}


@pytest.fixture(autouse=True)
def _a_new_world(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("BIONODULO_MAX_WORKERS", "1")
    CALLED.clear()
    WORLD.clear()
    yield


class Noted(Step):
    """A step that says it was called, by its id."""

    def run(self, context: Any, **inputs: Any) -> dict[str, Any]:
        CALLED.append(context.node_id)
        return super().run(context, **inputs)


def noted(work: Callable[..., Any], **policy: Any) -> type[Noted]:
    return type(work.__name__, (Noted,), {"work": staticmethod(work), **policy})


def mask(folder: Path, value: Any = None, file: Any = None, **_: Any) -> str:
    """Another content for another *value*, and for another world, which stands for a file only a script opens."""
    before = hidden(file) + ">" if file else ""
    return hide(folder, f"{before}{value}{WORLD.get('says', '')}")


def index(folder: Path, file: Any = None, **_: Any) -> str:
    return f"index of {hidden(file)}"


CONTROL = ("foreach", "parallel_for", "while_loop", "try_catch", "checkpoint", "sub_workflow", "timer")


def engine(tmp_path: Path, **more: Any) -> WorkflowExecutor:
    classes = {name: builtin_node_class(name) for name in CONTROL}
    return executor_for(
        tmp_path,
        {**classes, "mask": noted(mask), "index": noted(index), "last": noted(lambda folder, value=None, **_: value), **more},
    )


def group(
    node_id: str,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    takes: dict[str, tuple[str, str]] | None = None,
    gives: dict[str, tuple[str, str]],
) -> dict[str, Any]:
    def ports(shown: dict[str, tuple[str, str]]) -> list[dict[str, str]]:
        return [{"name": name, "innerNodeId": inner, "innerSlot": slot} for name, (inner, slot) in shown.items()]

    return {
        "id": node_id,
        "type": "subgraph",
        "params": {
            "workflow": {"nodes": nodes, "edges": edges},
            "input_ports": ports(takes or {}),
            "output_ports": ports(gives),
        },
        "outputs": {name: {} for name in gives},
    }


def _index_in_a_group(node_id: str = "g") -> dict[str, Any]:
    return group(node_id, [node("index")], [], takes={"genome": ("index", "file")}, gives={"out": ("index", "out")})


def _mask_in_a_group(at: Any, node_id: str = "g") -> dict[str, Any]:
    return group(node_id, [node("mask", value=at)], [], gives={"out": ("mask", "out")})


def _through(*between: dict[str, Any], into: str, out: str) -> Callable[[Any], dict[str, Any]]:
    """mask -> the step *between*, which hands the file on -> index."""

    def workflow(at: Any) -> dict[str, Any]:
        step_id = between[0]["id"]
        return {
            "nodes": [node("mask", value=at), *copy.deepcopy(list(between)), node("index")],
            "edges": [edge("mask", step_id, into), edge(step_id, "index", "file", out)],
        }

    return workflow


def _made_in_a_body(control: dict[str, Any], port: str, back: str, out: str) -> Callable[[Any], dict[str, Any]]:
    """The body of *control* makes the file, and the index is made from what *control* hands on."""

    def workflow(at: Any) -> dict[str, Any]:
        return {
            "nodes": [copy.deepcopy(control), node("mask", value=at), node("pick"), node("index")],
            "edges": [
                edge("c", "mask", "after", port),
                edge("mask", "c", back),
                edge("c", "pick", "value", out),
                edge("pick", "index", "file"),
            ],
        }

    return workflow


def _indexed_in_a_body(
    control: dict[str, Any], into: str, port: str, back: str, out: str, *, listed: bool = True
) -> Callable[[Any], dict[str, Any]]:
    """A group in the body of *control* indexes the file that *control* was given, a loop in a list."""

    def workflow(at: Any) -> dict[str, Any]:
        return {
            "nodes": [node("mask", value=at), node("list"), copy.deepcopy(control), _index_in_a_group(), node("last")],
            "edges": [
                edge("mask", "list", "file"),
                edge("list" if listed else "mask", "c", into),
                edge("c", "g", "genome", port),
                edge("g", "c", back),
                edge("c", "last", "value", out),
            ],
        }

    return workflow


def _masked_and_indexed_in_a_body(at: Any) -> dict[str, Any]:
    """Both steps are in the body of a loop, the second one in a group."""
    return {
        "nodes": [_control("foreach", items=["x"]), node("mask", value=at), _index_in_a_group(), node("last")],
        "edges": [
            edge("c", "mask", "after", "iteration"),
            edge("mask", "g", "genome"),
            edge("g", "c", "body_result"),
            edge("c", "last", "value", "results"),
        ],
    }


def _control(node_type: str, **params: Any) -> dict[str, Any]:
    return {"id": "c", "type": node_type, "params": params, "outputs": {}}


def _pick(folder: Path, value: Any = None, **_: Any) -> Any:
    return value[0] if isinstance(value, list) else value


SHAPES: dict[str, Callable[[Any], dict[str, Any]]] = {
    "a plain chain": lambda at: {
        "nodes": [node("mask", value=at), node("index")], "edges": [edge("mask", "index", "file")],
    },
    "the index in a group": lambda at: {
        "nodes": [node("mask", value=at), _index_in_a_group()], "edges": [edge("mask", "g", "genome")],
    },
    "the mask in a group": lambda at: {
        "nodes": [_mask_in_a_group(at), node("index")], "edges": [edge("g", "index", "file")],
    },
    "each in a group two levels down": lambda at: {
        "nodes": [
            group("a", [_mask_in_a_group(at)], [], gives={"out": ("g", "out")}),
            group("b", [_index_in_a_group()], [], takes={"genome": ("g", "genome")}, gives={"out": ("g", "out")}),
        ],
        "edges": [edge("a", "b", "genome")],
    },
    "a checkpoint between them": _through(node("c", "checkpoint"), into="input", out="passthrough"),
    "a timer between them": _through(node("c", "timer"), into="input", out="passthrough"),
    "a step that always runs between them": _through(node("c", "hand_on"), into="file", out="out"),
    "a bypassed step between them": _through({**node("c", "copies"), "ui": {"bypassed": True}}, into="file", out="out"),
    "a checkpoint in a group": lambda at: {
        "nodes": [
            group(
                "g",
                [node("mask", value=at), node("c", "checkpoint")],
                [edge("mask", "c", "input")],
                gives={"out": ("c", "passthrough")},
            ),
            node("index"),
        ],
        "edges": [edge("g", "index", "file")],
    },
    "the mask in a for each": _made_in_a_body(_control("foreach", items=["x"]), "iteration", "body_result", "results"),
    "the mask in a parallel for": _made_in_a_body(
        _control("parallel_for", items=["x"]), "iteration", "body_result", "results"
    ),
    "the mask in a while loop": _made_in_a_body(
        _control("while_loop", value="x", max_iterations=2), "iteration", "body_result", "results"
    ),
    "the mask in a try": _made_in_a_body(_control("try_catch", try_input="x"), "try", "_try_result", "output"),
    "the index in a group in a for each": _indexed_in_a_body(
        _control("foreach"), "items", "iteration", "body_result", "results"
    ),
    "the index in a group in a parallel for": _indexed_in_a_body(
        _control("parallel_for"), "items", "iteration", "body_result", "results"
    ),
    "the index in a group in a try": _indexed_in_a_body(
        _control("try_catch"), "try_input", "try", "_try_result", "output", listed=False
    ),
    "both in a for each, the index in a group": _masked_and_indexed_in_a_body,
}

BETWEEN = {
    "hand_on": step(lambda folder, file=None, **_: file, stored=False),
    "copies": type("Copies", (Step,), {"RETURN_TYPES": ("FILE",), "work": staticmethod(lambda folder, file=None, **_: file)}),
    "pick": step(_pick),
    # A loop reads the lines of a single file as its items.
    "list": step(lambda folder, file=None, **_: [file]),
}


def _index_of(result: dict[str, Any]) -> str:
    """What the index says, in whatever step it was handed out."""
    assert result["status"] == "completed", result
    found = json.dumps([outputs for outputs in result["outputs"].values()], default=str)
    said = {part.split('"')[0].split("\\")[0] for part in found.split("index of ")[1:]}
    assert len(said) == 1, found
    return said.pop()


# --- A change before a step reaches its key ----------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", SHAPES)
async def test_what_changed_before_a_step_reaches_its_key(tmp_path: Path, small_samples: None, shape: str) -> None:
    executor = engine(tmp_path, **BETWEEN)
    said = [_index_of(await executor.execute(f"r{number}", SHAPES[shape](at))) for number, at in enumerate(("one", "two"))]
    assert said == ["one", "two"]

    CALLED.clear()
    again = await executor.execute("again", SHAPES[shape]("two"))
    assert _index_of(again) == "two"
    # The keys are the same from run to run as long as nothing changed.
    assert "index" not in CALLED and "last" not in CALLED


def _selected_in_a_body(**select: Any) -> dict[str, Any]:
    """A loop whose body makes a file and hands it on through Select From List."""
    return {
        "nodes": [
            _control("foreach", items=["x"]), node("mask", value="one"), node("mode"),
            node("select", "select_from_list", **select), node("pick"), node("index"),
        ],
        "edges": [
            edge("c", "mask", "after", "iteration"),
            edge("mask", "select", "items"),
            edge("select", "c", "body_result", "item"),
            edge("c", "pick", "value", "results"),
            edge("pick", "index", "file"),
        ],
    }


async def _called_in_a_second_run(executor: WorkflowExecutor, workflow: dict[str, Any]) -> list[str]:
    assert (await executor.execute("first", workflow))["status"] == "completed"
    CALLED.clear()
    assert (await executor.execute("second", workflow))["status"] == "completed"
    return list(CALLED)


class PutsEveryValueIntoItsWord(Noted):
    """Like Select From List and the CWL steps: its IS_CHANGED holds the paths it is given."""

    @classmethod
    def IS_CHANGED(cls, inputs: dict[str, Any]) -> str:
        return json.dumps(inputs, sort_keys=True, default=str)


@pytest.mark.asyncio
async def test_the_steps_behind_a_loop_are_replayed_when_its_body_selects_from_a_list(tmp_path: Path) -> None:
    executor = engine(
        tmp_path, select_from_list=builtin_node_class("select_from_list"), mode=step(lambda folder, **_: "index"), pick=noted(_pick)
    )
    assert await _called_in_a_second_run(executor, _selected_in_a_body(mode="index", index=0)) == ["mask"]


@pytest.mark.asyncio
async def test_a_path_in_the_word_of_a_step_that_always_runs_does_not_reach_the_steps_behind_it(tmp_path: Path) -> None:
    always = {"work": staticmethod(mask), "EXECUTOR_CACHE_POLICY": "always_run"}
    executor = engine(tmp_path, first=type("First", (Noted,), always), words=type("Words", (PutsEveryValueIntoItsWord,), always))
    workflow = {
        "nodes": [node("first", value="one"), node("words", value="two"), node("index")],
        "edges": [edge("first", "words", "file"), edge("words", "index", "file")],
    }
    assert await _called_in_a_second_run(executor, workflow) == ["first", "words"]


@pytest.mark.asyncio
@pytest.mark.parametrize("linked", [False, True], ids=["typed", "through a link"])
async def test_a_random_draw_in_a_loop_reaches_the_steps_behind_it(tmp_path: Path, linked: bool) -> None:
    """The draw hands on another key each time, also when only a link says that it is one."""
    executor = engine(
        tmp_path, select_from_list=builtin_node_class("select_from_list"), mode=step(lambda folder, **_: "random"), pick=noted(_pick)
    )
    workflow = _selected_in_a_body(mode="index" if linked else "random")
    if linked:
        workflow["edges"].append(edge("mode", "select", "mode"))
    assert await _called_in_a_second_run(executor, workflow) == ["mask", "pick", "index"]


# Every step class of the library whose own IS_CHANGED looks at its settings: what is typed, what comes through a link, and
# whether the step then draws anew in every run. Each case goes on with the input that the loop feeds.
SAYS_ITSELF: dict[str, tuple[str, list[tuple[dict[str, Any], dict[str, Any], bool]]]] = {
    "select_from_list": ("item", [
        ({"mode": "index", "index": 0}, {}, False),
        ({"mode": "last"}, {"mode": "first"}, False),
        ({"mode": "random", "seed": 7}, {}, False),
        ({"mode": "random"}, {"seed": 7}, False),
        ({"mode": "random", "seed": 0}, {"seed": 7}, False),
        ({"mode": "random"}, {"mode": "index"}, False),
        ({}, {"mode": "random", "seed": 7}, False),
        ({"mode": "random"}, {}, True),
        ({"mode": "random", "seed": 7}, {"seed": 0}, True),
        ({"mode": "index", "seed": 0}, {"mode": "random"}, True),
    ]),
    **{seed: ("seed", [
        ({"mode": "fixed", "seed": 3}, {}, False),
        ({"mode": "fixed"}, {"seed": 3}, False),
        ({"mode": "random", "seed": 3}, {"mode": "fixed"}, False),
        ({"mode": "random", "seed": 3}, {}, True),
        ({"mode": "random"}, {"seed": 3}, True),
        ({"mode": "fixed", "seed": 3}, {"mode": "random"}, True),
    ]) for seed in ("seed", "random_seed")},
}  # fmt: skip
FED_BY_THE_LOOP = {"select_from_list": "items", "seed": "increment", "random_seed": "increment"}


def _own_config(folder: Path, table: str) -> dict[str, Any]:
    (folder / "own").mkdir()
    (folder / "own" / "snpEff.config").write_text(f"own.MT.codonTable : {table}\n", encoding="utf-8")
    return {"vcf": "in.vcf", "genome": "own", "data_dir": str(folder)}


def _trees(folder: Path, **settings: Any) -> dict[str, Any]:
    # One tree, begun at three places: the older consensus took them for three.
    trees = {"a.nwk": "((A,B),C,(D,(E,F)));", "b.nwk": "(A,B,(C,(D,(E,F))));", "c.nwk": "(E,F,(D,(C,(A,B))));"}
    for name, tree in trees.items():
        (folder / name).write_text(tree, encoding="utf-8")
    return {"tree_files": "\n".join(str(folder / name) for name in trees), **settings}


def _profile(folder: Path, *behind_the_tax_id: str) -> dict[str, Any]:
    (folder / "profile.tsv").write_text("\t".join(["g__A|s__b", "2|9", *behind_the_tax_id]) + "\n", encoding="utf-8")
    return {"taxonomic_profile": str(folder / "profile.tsv")}


def _table(folder: Path, name: str, content: bytes) -> dict[str, Any]:
    (folder / name).write_bytes(content)
    return {"input": str(folder / name)}


# The other classes with one of their own: it looks into the files, and has something to add for some of them only.
# taxonkit_lineage stands for every step that has it from UnpacksTablesNode.
LOOKS_INTO_FILES: dict[str, list[tuple[Callable[[Path], dict[str, Any]], bool]]] = {
    "snpeff": [
        (lambda folder: _own_config(folder, "Vertebrate_Mitochondrial"), False),
        (lambda folder: _own_config(folder, "Standard"), True),
    ],
    "phylogenetic_tree_builder": [
        (lambda folder: _trees(folder, consensus_method="first"), False),
        (_trees, True),
    ],
    "data_validator": [
        (lambda folder: {"input": [str(folder / "a.fa")], "expected_format": "fasta"}, False),
        (lambda folder: {"input": [str(folder / "a.fa"), 3], "expected_format": "auto"}, True),
    ],
    "taxonkit_lineage": [
        (lambda folder: _table(folder, "ids.txt", b"9606\n"), False),
        (lambda folder: _table(folder, "ids.gz", gzip.compress(b"9606\n")), True),
    ],
    # HUMAnN misreads the second one: its lines end with the abundance.
    "humann": [
        (lambda folder: _profile(folder, "65.2", ""), False),
        (lambda folder: _profile(folder, "65.2"), True),
    ],
    # Not into a file: an empty type used to be sent as protein.
    "rapidnj": [
        (lambda folder: {"alignments": str(folder / "a.fa"), "alignment_type": "p"}, False),
        (lambda folder: {"alignments": str(folder / "a.fa"), "alignment_type": ""}, True),
    ],
    # Nor here: a request that names a stored key used to send the reference itself.
    "http_request": [
        (lambda folder: {"url": "https://example.org/x", "headers": '{"X-Trace": "abc"}'}, False),
        (lambda folder: {"url": "https://example.org/x", "headers": '{"X-Api-Key": "credential://lab"}'}, True),
    ],
}


# These ask a server, and say what it holds now: tests/test_run_again_across_packages.py.
ASKS_A_SERVER = {"s3_download"}


def test_the_tables_name_every_class_of_the_library_with_a_word_of_its_own() -> None:
    classes = shared_builtin_registry().all().items()
    own = {name for name, node_class in classes if overrides_is_changed(node_class)}
    shared = UnpacksTablesNode.IS_CHANGED.__func__
    unpacks = {name for name in own if getattr(builtin_node_class(name).IS_CHANGED, "__func__", None) is shared}
    assert "taxonkit_lineage" in unpacks
    assert own - unpacks == {*SAYS_ITSELF, *LOOKS_INTO_FILES, *ASKS_A_SERVER} - unpacks
    assert set(SAYS_ITSELF) == set(FED_BY_THE_LOOP)


@pytest.mark.parametrize(
    ("node_type", "given", "adds"), [(node_type, *case) for node_type, cases in LOOKS_INTO_FILES.items() for case in cases]
)
def test_what_a_class_finds_in_the_files_of_a_run_reaches_the_key(
    tmp_path: Path, node_type: str, given: Callable[[Path], dict[str, Any]], adds: bool
) -> None:
    executor = engine(tmp_path)
    served = builtin_node_class(node_type)
    silent = type(served.__name__, (served,), {"IS_CHANGED": classmethod(lambda cls, inputs: None)})

    def key(run: str, node_class: Any) -> str:
        folder = tmp_path / "runs" / run / node_class.__name__ / str(node_class is served)
        folder.mkdir(parents=True)
        params = given(folder)
        return made_from_key(
            executor,
            node_type=node_type,
            node_class=node_class,
            params=params,
            linked=dict.fromkeys(params, True),
            upstream_keys={f"before:out->{name}": "the same" for name in params},
            hidden={},
            by="step",
        )

    assert key("one", served) == key("two", served)
    assert (key("three", served) != key("three", silent)) is adds


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("node_type", "typed", "linked", "draws"),
    [(node_type, *case) for node_type, (_, cases) in SAYS_ITSELF.items() for case in cases],
)
async def test_only_a_free_draw_in_a_loop_hands_on_another_key_in_every_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, node_type: str, typed: dict[str, Any], linked: dict[str, Any], draws: bool
) -> None:
    handed_on: list[Any] = []
    write_marker = CacheStore.write_marker

    def note(cache: CacheStore, cache_key: str, outputs: dict[str, Any], **details: Any) -> None:
        if outputs == {"out": "done"}:
            handed_on.append(details["upstream_keys"])
        write_marker(cache, cache_key, outputs, **details)

    monkeypatch.setattr(CacheStore, "write_marker", note)
    feeds = FED_BY_THE_LOOP[node_type]
    given = {f"give_{port}": step(lambda folder, value=value, **_: value) for port, value in linked.items()}
    # What the loop feeds is a file of this run for a list, and a number for a seed.
    made = noted(mask if feeds == "items" else (lambda folder, **_: 0))
    executor = engine(
        tmp_path, said=builtin_node_class(node_type), made=made, behind=noted(lambda folder, value=None, **_: "done"), **given
    )
    workflow = {
        "nodes": [_control("foreach", items=["x"]), node("made"), node("said", **typed), node("behind"), *map(node, given)],
        "edges": [
            edge("c", "made", "after", "iteration"),
            edge("made", "said", feeds),
            edge("said", "c", "body_result", SAYS_ITSELF[node_type][0]),
            edge("c", "behind", "value", "results"),
            *(edge(f"give_{port}", "said", port) for port in linked),
        ],
    }
    assert ("behind" in await _called_in_a_second_run(executor, workflow)) == draws
    assert len(handed_on) == (2 if draws else 1) and all(all(keys.values()) and keys for keys in handed_on)
    assert not draws or handed_on[0] != handed_on[1]


@pytest.mark.asyncio
@pytest.mark.parametrize("without", ["another word each time", "one word"])
async def test_what_a_class_looks_up_for_a_linked_value_reaches_the_steps_behind_it(
    tmp_path: Path, small_samples: None, without: str
) -> None:
    """It asks what version there is at an address. Of its own values alone it cannot tell, and does not fail either."""

    class Fetch(Noted):
        EXECUTOR_CACHE_POLICY = "always_run"
        work = staticmethod(lambda folder, value=None, **_: hide(folder, WORLD["version"]))

        @classmethod
        def IS_CHANGED(cls, inputs: dict[str, Any]) -> str:
            if not inputs.get("value"):
                return os.urandom(8).hex() if without == "another word each time" else ""
            return WORLD["version"]

    executor = engine(tmp_path, address=step(lambda folder, **_: "https://example.org/genome"), fetch=Fetch)
    workflow = {
        "nodes": [node("address"), node("fetch"), node("index")],
        "edges": [edge("address", "fetch"), edge("fetch", "index", "file")],
    }
    WORLD["version"] = "one"
    assert await _called_in_a_second_run(executor, workflow) == ["fetch"]
    WORLD["version"] = "two"
    assert _index_of(await executor.execute("third", workflow)) == "two"


@pytest.mark.asyncio
async def test_a_step_without_a_key_of_its_own_hands_on_what_it_was_made_from(tmp_path: Path, small_samples: None) -> None:
    """A plugin whose IS_CHANGED fails runs without the cache. The chain of keys must not end there."""

    class Fails(Noted):
        work = staticmethod(lambda folder, value=None, **_: hide(folder, hidden(value)))

        @classmethod
        def IS_CHANGED(cls, inputs: dict[str, Any], strict: bool) -> str:
            raise AssertionError("never reached: the engine hands over one argument")

    executor = engine(tmp_path, fails=Fails)

    def workflow(says: str) -> dict[str, Any]:
        steps = [node("mask", value=says), node("fails"), node("index")]
        return {"nodes": steps, "edges": [edge("mask", "fails"), edge("fails", "index", "file")]}

    assert await _called_in_a_second_run(executor, workflow("one")) == ["fails"]
    assert _index_of(await executor.execute("third", workflow("two"))) == "two"


@pytest.mark.asyncio
async def test_a_class_that_answers_nan_draws_anew_each_time(tmp_path: Path, small_samples: None) -> None:
    """The way a plugin says that its step is another one in every run."""

    class Draw(Noted):
        work = staticmethod(lambda folder, **_: hide(folder, WORLD["draw"]))

        @classmethod
        def IS_CHANGED(cls, inputs: dict[str, Any]) -> float:
            return float("nan")

    executor = engine(tmp_path, draw=Draw)
    workflow = {"nodes": [node("draw"), node("index")], "edges": [edge("draw", "index", "file")]}
    for drawn in ("one", "two"):
        WORLD["draw"] = drawn
        assert _index_of(await executor.execute(drawn, workflow)) == drawn


def test_a_text_that_names_a_place_in_a_run_is_the_same_in_every_run(tmp_path: Path) -> None:
    files = FilesRead(tmp_path)

    def values(run: str) -> dict[str, Any]:
        path = str(tmp_path / "runs" / run / "mask" / "genome.fa")
        return {"path": path, "list": [path], "json": json.dumps([path]), "text": f"made {path} just now"}

    assert files.without_runs(values("one")) == files.without_runs(values("two"))
    kept = {"path": str(tmp_path / "genome.fa"), "list": ["https://example.org/runs/one", 7, None], "long": "x" * 5000}
    assert files.without_runs(kept) == kept


@pytest.mark.asyncio
async def test_a_class_that_cannot_answer_without_the_real_path_is_asked_with_it(tmp_path: Path) -> None:
    class NeedsItsFile(PutsEveryValueIntoItsWord):
        EXECUTOR_CACHE_POLICY = "always_run"
        work = staticmethod(lambda folder, file=None, **_: file)

        @classmethod
        def IS_CHANGED(cls, inputs: dict[str, Any]) -> str:
            return f"{Path(inputs['file']).stat().st_size} {WORLD.get('says', '')}"

    executor = engine(tmp_path, needs=NeedsItsFile)
    workflow = {
        "nodes": [node("mask", value="one"), node("needs"), node("index")],
        "edges": [edge("mask", "needs", "file"), edge("needs", "index", "file")],
    }
    assert await _called_in_a_second_run(executor, workflow) == ["needs"]
    WORLD["says"] = "another version of the tool"
    CALLED.clear()
    await executor.execute("third", workflow)
    assert CALLED == ["needs", "index"]


@pytest.mark.asyncio
async def test_a_group_in_a_while_loop_tells_one_round_from_the_next(tmp_path: Path, small_samples: None) -> None:
    """Each round polishes the genome of the round before, which looks the same to every key."""
    polish = group("g", [node("mask", value="p")], [], takes={"genome": ("mask", "file")}, gives={"out": ("mask", "out")})

    def workflow(rounds: int) -> dict[str, Any]:
        return {
            "nodes": [node("first", "mask", value="raw"), _control("while_loop", condition_mode="file_exists", max_iterations=rounds), polish],
            "edges": [
                edge("first", "c", "value"), edge("c", "g", "genome", "iteration"), edge("g", "c", "body_result"),
            ],
        }  # fmt: skip

    def last_round(result: dict[str, Any]) -> str:
        assert result["status"] == "completed", result
        return hidden(result["outputs"]["c"]["results"][-1])

    executor = engine(tmp_path, **BETWEEN)
    assert last_round(await executor.execute("two", workflow(2))) == "raw>p>p"
    CALLED.clear()
    assert last_round(await executor.execute("three", workflow(3))) == "raw>p>p>p"
    # The rounds that were made already are not made again when only their number grows.
    assert CALLED.count("mask") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("hidden_input", ["_iteration", "_loop_state"])
async def test_a_step_that_reads_the_state_of_a_loop_hands_on_another_key_in_each_pass(
    tmp_path: Path, small_samples: None, hidden_input: str
) -> None:
    """Both items are the same, and what differs from pass to pass comes from the loop itself."""

    class Counts(Step):
        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {"value": ("ANY", {})}, "hidden": {hidden_input: ("ANY", {})}}

        def run(self, context: Any, **inputs: Any) -> dict[str, Any]:
            state = inputs[hidden_input]
            if isinstance(state, dict):
                state["passes"] = number = state.get("passes", -1) + 1
            else:
                number = state
            return {"outputs": {"out": hide(Path(context.node_dir), f"pass {number}")}}

    links = [edge("c", "counts", "value", "iteration"), edge("counts", "g", "genome"), edge("g", "c", "body_result")]
    workflow = {"nodes": [_control("foreach", items=["x", "x"]), node("counts"), _index_in_a_group()], "edges": links}
    result = await engine(tmp_path, counts=Counts).execute("run", workflow)
    assert result["outputs"]["c"]["results"] == ["index of pass 0", "index of pass 1"]


@pytest.mark.asyncio
async def test_a_group_in_a_loop_keeps_the_items_it_has_when_another_one_is_added(tmp_path: Path, small_samples: None) -> None:
    def workflow(*items: str) -> dict[str, Any]:
        return {
            "nodes": [
                _control("foreach", items=list(items)),
                group("g", [node("mask")], [], takes={"name": ("mask", "value")}, gives={"out": ("mask", "out")}),
            ],
            "edges": [edge("c", "g", "name", "iteration"), edge("g", "c", "body_result")],
        }

    executor = engine(tmp_path)
    await executor.execute("two", workflow("a", "b"))
    CALLED.clear()
    result = await executor.execute("three", workflow("new", "a", "b"))
    assert [hidden(path) for path in result["outputs"]["c"]["results"]] == ["new", "a", "b"]
    assert CALLED == ["mask"]


@pytest.mark.asyncio
async def test_a_change_in_one_branch_of_a_group_does_not_reach_the_port_of_another(
    tmp_path: Path, small_samples: None
) -> None:
    def workflow(other: str) -> dict[str, Any]:
        steps = [node("mask", value="same"), node("beside", "mask", value=other)]
        gives = {"out": ("mask", "out"), "other": ("beside", "out")}
        return {"nodes": [group("g", steps, [], gives=gives), node("index")], "edges": [edge("g", "index", "file")]}

    executor = engine(tmp_path)
    await executor.execute("one", workflow("1"))
    CALLED.clear()
    await executor.execute("two", workflow("2"))
    assert CALLED == ["beside"]


# --- The keys that stay ------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["stored", "always runs"])
async def test_only_the_keys_behind_a_border_move(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    """What a key says of the steps before, for each place: the stored results of all other steps stay good."""
    keyed: dict[str, dict[str, Any]] = {}
    write_marker = CacheStore.write_marker

    def note(cache: CacheStore, cache_key: str, outputs: dict[str, Any], **details: Any) -> None:
        keyed[outputs["out"]] = details["upstream_keys"]
        write_marker(cache, cache_key, outputs, **details)

    monkeypatch.setattr(CacheStore, "write_marker", note)
    given = {"src": step(lambda folder, **_: "given", stored=source == "stored"), "say": step(lambda folder, value=None, **_: value)}
    name = {"plain": "p", "inner": "i", "behind": "b", "behind a timer": "t"}
    steps = [
        node("src"),
        node("plain", "tag", tag="p"),
        group("g", [node("inner", "tag", tag="i")], [], takes={"a": ("inner", "value")}, gives={"out": ("inner", "out")}),
        node("behind", "tag", tag="b"),
        node("c", "timer"),
        node("timed", "tag", tag="t"),
    ]
    links = [
        edge("src", "plain"), edge("src", "g", "a"), edge("g", "behind"), edge("src", "c", "input"),
        edge("c", "timed", "value", "passthrough"),
    ]  # fmt: skip

    class Tag(Step):
        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {"value": ("ANY", {}), "tag": ("STRING", {})}, "hidden": {}}

        def run(self, context: Any, tag: str = "", **_: Any) -> dict[str, Any]:
            return {"outputs": {"out": tag}}

    result = await engine(tmp_path, tag=Tag, **given).execute("run", {"nodes": steps, "edges": links})
    assert result["status"] == "completed", result

    before = keyed.get("given") if source == "stored" else None
    assert before == ({} if source == "stored" else None)
    held = {place: {link: key is not None for link, key in keyed[tag].items()} for place, tag in name.items()}
    if source == "always runs":
        # As it always was: such a step is known by what it hands on.
        assert held == {
            "plain": {"src:out->value": False}, "inner": {},
            "behind": {"g:out->value": True}, "behind a timer": {"c:passthrough->value": False},
        }  # fmt: skip
    else:
        assert held == {
            "plain": {"src:out->value": True}, "inner": {"->value": True},
            "behind": {"g:out->value": True}, "behind a timer": {"c:passthrough->value": True},
        }  # fmt: skip
        assert keyed["i"]["->value"] == keyed["t"]["c:passthrough->value"] == keyed["p"]["src:out->value"]


# --- A step that is run again without the cache ------------------------------------------------------


def _save(tmp_path: Path, workflow: dict[str, Any], name: str = "inner") -> dict[str, Any]:
    """*workflow* as a saved one, and the step that runs it."""
    (tmp_path / "workflows").mkdir(exist_ok=True)
    (tmp_path / "workflows" / f"{name}.json").write_text(json.dumps(workflow), encoding="utf-8")
    return {"id": "sub", "type": "sub_workflow", "params": {"workflow_path": name}, "outputs": {"outputs": {}}}


def _in(place: str, tmp_path: Path) -> tuple[dict[str, Any], str]:
    """A workflow with mask -> index in *place*, and the step of its own graph that holds them."""
    chain = {"nodes": [node("mask", value="v"), node("index")], "edges": [edge("mask", "index", "file")]}
    if place == "the workflow itself":
        return chain, "mask"
    inner = group("g", chain["nodes"], chain["edges"], gives={"out": ("index", "out")})
    if place == "a group":
        return {"nodes": [inner], "edges": []}, "g"
    if place == "a group in a loop":
        links = [edge("c", "g", "none", "iteration"), edge("g", "c", "body_result")]
        return {"nodes": [_control("foreach", items=["x"]), inner], "edges": links}, "c"
    if place == "a group in a try":
        links = [edge("c", "g", "none", "try"), edge("g", "c", "_try_result")]
        return {"nodes": [_control("try_catch", try_input="x"), inner], "edges": links}, "c"
    if place == "a sub-workflow":
        return {"nodes": [_save(tmp_path, chain)], "edges": []}, "sub"
    assert place == "a group in a sub-workflow"
    return {"nodes": [_save(tmp_path, {"nodes": [inner], "edges": []})], "edges": []}, "sub"


PLACES = (
    "the workflow itself", "a group", "a group in a loop", "a group in a try", "a sub-workflow",
    "a group in a sub-workflow",
)  # fmt: skip


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["the cache is off", "the step is forced"])
@pytest.mark.parametrize("place", PLACES)
async def test_a_step_that_is_run_again_gives_the_new_result_from_then_on(
    tmp_path: Path, small_samples: None, place: str, how: str
) -> None:
    workflow, holder = _in(place, tmp_path)
    executor = engine(tmp_path)
    assert _index_of(await executor.execute("first", workflow)) == "v"
    assert sorted(CALLED) == ["index", "mask"]

    # A file only a script opens was changed: no key sees it, so the person asks for a new result.
    WORLD["says"] = " new"
    CALLED.clear()
    asked = {"force": True} if how == "the cache is off" else {"force_nodes": {holder}}
    assert _index_of(await executor.execute("asked", workflow, **asked)) == "v new"
    assert sorted(CALLED) == ["index", "mask"]

    CALLED.clear()
    after = await executor.execute("after", workflow)
    assert _index_of(after) == "v new"
    assert CALLED == []


def _made_by(source: str) -> Callable[[Any], dict[str, Any]]:
    """The steps of *source*, whose result is not stored, and an index outside of them that is."""
    if source in SHAPES:
        return SHAPES[source]
    return lambda at: {
        "nodes": [node("seed"), node("c", source, value=at), node("index")],
        "edges": [edge("seed", "c", "after"), edge("c", "index", "file")],
    }


def _no_answer(cls: type, **_: Any) -> str:
    raise RuntimeError("no answer")


NOT_STORED = {
    "seed": step(lambda folder, **_: 1),
    "always_makes": noted(mask, EXECUTOR_CACHE_POLICY="always_run"),
    "has_no_key": noted(mask, IS_CHANGED=classmethod(_no_answer)),
}
LOOPS = ("the mask in a for each", "the mask in a parallel for", "the mask in a while loop", "the mask in a try")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("source", "asked"),
    [
        *((source, {"force_nodes": {"c"}}) for source in (*LOOPS, "always_makes", "has_no_key")),
        *((source, {"force": True, "options": {"target_nodes": ["c"]}}) for source in (*LOOPS, "always_makes", "has_no_key")),
        *((source, {"force_nodes": {"mask"}}) for source in LOOPS),
    ],
    ids=lambda value: value if isinstance(value, str) else " ".join(value) + (" in the body" if value.get("force_nodes") == {"mask"} else ""),
)
async def test_what_is_made_from_a_step_without_a_stored_result_follows_when_that_step_is_run_again(
    tmp_path: Path, small_samples: None, source: str, asked: dict[str, Any]
) -> None:
    workflow = _made_by(source)("v")
    executor = engine(tmp_path, **BETWEEN, **NOT_STORED)
    assert _index_of(await executor.execute("first", workflow)) == "v"
    CALLED.clear()
    assert _index_of(await executor.execute("again", workflow)) == "v"
    assert "index" not in CALLED

    WORLD["says"] = " new"
    result = await executor.execute("asked", workflow, **asked)
    assert result["status"] == "completed", result
    if "options" not in asked:
        assert _index_of(result) == "v new"

    assert _index_of(await executor.execute("after", workflow)) == "v new"
    CALLED.clear()
    assert _index_of(await executor.execute("and after", workflow)) == "v new"
    assert "index" not in CALLED


@pytest.mark.asyncio
@pytest.mark.parametrize("ends", ["failed", "cancelled"])
async def test_a_loop_that_did_not_finish_when_it_was_run_again(tmp_path: Path, small_samples: None, ends: str) -> None:
    """As for a stored result: after a failure nothing older counts any more, a run that was stopped changes nothing."""
    cancel = asyncio.Event()

    def makes(folder: Path, **_: Any) -> str:
        if WORLD.get("breaks") == "failed":
            raise RuntimeError("the script's own file is empty")
        if WORLD.get("breaks") == "cancelled":
            cancel.set()
            raise NodeCancelledError("stopped")
        return hide(folder, WORLD.get("says", "old"))

    executor = engine(tmp_path, **{**BETWEEN, "mask": noted(makes)})
    workflow = SHAPES["the mask in a for each"]("v")
    assert _index_of(await executor.execute("first", workflow)) == "old"
    WORLD["breaks"] = ends
    assert (await executor.execute("asked", workflow, force=True, cancel_event=cancel))["status"] == ends

    WORLD.clear()
    if ends == "failed":
        WORLD["says"] = "new"
    CALLED.clear()
    assert _index_of(await executor.execute("after", workflow)) == ("new" if ends == "failed" else "old")
    assert CALLED == (["mask", "index"] if ends == "failed" else ["mask"])


@pytest.mark.asyncio
async def test_a_step_that_fails_when_it_is_run_again_does_not_leave_its_older_result(tmp_path: Path) -> None:
    def broken(folder: Path, **_: Any) -> str:
        if WORLD:
            raise RuntimeError("the script's own file is empty")
        return "old"

    executor = engine(tmp_path, broken=noted(broken))
    workflow = {"nodes": [node("broken")], "edges": []}
    await executor.execute("first", workflow)
    WORLD["says"] = "new"
    assert (await executor.execute("asked", workflow, force=True))["status"] == "failed"
    after = await executor.execute("after", workflow)
    assert after["node_results"]["broken"]["status"] == "failed"


@pytest.mark.asyncio
async def test_a_run_that_is_cancelled_leaves_the_older_results_of_what_did_not_finish(tmp_path: Path) -> None:
    cancel = asyncio.Event()

    class Stops(Noted):
        async def run(self, context: Any, **_: Any) -> dict[str, Any]:
            CALLED.append(context.node_id)
            if WORLD:
                cancel.set()
                await asyncio.sleep(0)
                raise NodeCancelledError("stopped")
            return {"outputs": {"out": "old"}}

    executor = engine(tmp_path, stops=Stops)
    workflow = {"nodes": [node("mask", value="v"), node("stops")], "edges": [edge("mask", "stops", "file")]}
    await executor.execute("first", workflow)
    WORLD["says"] = "new"
    assert (await executor.execute("asked", workflow, force=True, cancel_event=cancel))["status"] == "cancelled"
    CALLED.clear()
    after = await executor.execute("after", {"nodes": [node("stops")], "edges": []})
    assert after["status"] == "failed"  # It has another key alone, and was never made.
    assert (await executor.execute("chain", workflow))["node_results"]["mask"]["status"] == "cached"


@pytest.mark.asyncio
async def test_a_new_result_that_is_lost_is_made_again_and_not_taken_for_the_older_one(
    tmp_path: Path, small_samples: None
) -> None:
    """The files of the forced run are deleted. What was once made from the older result must stay unknown."""
    workflow, _holder = _in("the workflow itself", tmp_path)
    executor = engine(tmp_path)
    await executor.execute("first", workflow)
    WORLD["says"] = " new"
    result = await executor.execute("asked", workflow, force_nodes={"mask"})
    Path(result["outputs"]["mask"]["out"]).unlink()

    assert _index_of(await executor.execute("after", workflow)) == "v new"


@pytest.mark.asyncio
async def test_a_group_that_is_tried_again_in_a_forced_run_leaves_the_results_of_its_last_attempt(
    tmp_path: Path, small_samples: None
) -> None:
    failed_in: set[str] = set()

    def flaky(folder: Path, value: Any = None, **_: Any) -> Any:
        """Fails the first attempt of every run."""
        run_id = folder.relative_to(tmp_path / "runs").parts[0]
        if run_id not in failed_in:
            failed_in.add(run_id)
            raise RuntimeError("transient failure")
        return value

    classes = {
        "policy": type("Retries", (Policy,), {"targets": ("g",)}),
        "flaky": step(flaky, stored=False),
        "counted": noted(lambda folder, **_: hide(folder, f"made {len(CALLED)}")),
    }
    inner = [node("counted"), node("index"), node("flaky")]
    links = [edge("counted", "index", "file"), edge("index", "flaky")]
    workflow = {
        "nodes": [node("policy"), group("g", inner, links, gives={"out": ("flaky", "out")})],
        "edges": [edge("policy", "g", "none")],
    }
    executor = engine(tmp_path, **classes)
    assert _index_of(await executor.execute("first", workflow)) == "made 1"
    assert CALLED == ["counted", "index"]  # The second attempt takes both from the cache.

    asked = await executor.execute("asked", workflow, force=True)
    assert CALLED[2:] == ["counted", "index", "counted", "index"]
    assert _index_of(asked) == "made 5"

    after = await executor.execute("after", workflow)
    assert _index_of(after) == "made 5" and len(CALLED) == 6


@pytest.mark.asyncio
async def test_two_steps_with_one_key_give_their_readers_one_answer_after_a_forced_run(tmp_path: Path) -> None:
    twins = [node("mask", value="v"), node("twin", "mask", value="v"), node("index"), node("other", "index")]
    workflow = {"nodes": twins, "edges": [edge("mask", "index", "file"), edge("twin", "other", "file")]}
    executor = engine(tmp_path)
    for number, force in enumerate((True, True, False)):
        CALLED.clear()
        await executor.execute(f"r{number}", workflow, force=force)
        assert len(CALLED) == (4 if force else 0)


@pytest.mark.asyncio
async def test_a_value_no_key_can_hold_does_not_stop_a_step_that_is_run_without_the_cache(tmp_path: Path) -> None:
    classes = {"make": step(lambda folder, **_: {Path("x")}, stored=False), "take": step(lambda folder, value=None, **_: len(value))}
    workflow = {"nodes": [node("make"), node("take")], "edges": [edge("make", "take")]}
    result = await engine(tmp_path, **classes).execute("run", workflow, force=True)
    assert result["outputs"]["take"]["out"] == 1


@pytest.mark.asyncio
async def test_a_new_result_from_the_system_path_takes_the_place_of_one_of_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While the environment is not installed its results are looked for first, so the older one there has to go too."""
    monkeypatch.setattr(env_prefix, "node_environment_identity", lambda *_: {"packages": {"samtools": "1"}})
    executor = engine(tmp_path)
    tool, installed, missing = node("mask"), WorkflowEnv(ready=True), WorkflowEnv(ready=False)
    made_there, _found_under = result_cache_keys(executor, tool, "key", installed)
    executor.cache.write_marker(made_there, outputs={"out": "older"})
    assert (await result_cache_key(executor, tool, "key", missing))[0] == made_there

    made_now, older = result_cache_keys(executor, tool, "key", missing)
    assert (made_now, set(older)) == ("key", {made_there, "key"})
    for key in older:
        executor.cache.made_again(key, "run")
    executor.cache.write_marker(made_now, outputs={"out": "new"})
    key, stored, _why_not = await result_cache_key(executor, tool, "key", missing)
    assert stored is not None and (key, stored["outputs"]) == ("key", {"out": "new"})
    # With the tools installed the result from the PATH is none of theirs, as before.
    assert await result_cache_key(executor, tool, "key", installed) == (made_there, None, None)


@pytest.mark.asyncio
async def test_the_dry_run_foretells_what_a_forced_run_runs(tmp_path: Path) -> None:
    workflow, holder = _in("a group in a loop", tmp_path)
    executor = engine(tmp_path)
    await executor.execute("first", workflow)
    for asked, hit in (({}, True), ({"force": True}, False), ({"force_nodes": {holder}}, False), ({"force_nodes": {"mask"}}, True)):
        plan = await executor.dry_run("plan", workflow, **asked)
        found = {entry["node_id"]: entry["cache"]["hit"] for entry in plan["nodes"]}
        assert found["g/mask"] is hit, asked


# --- Every kind of step in front of another, and every kind behind it ---------------------------------


class Works(Noted):
    """A step that fails while the world says that it breaks."""

    def run(self, context: Any, **inputs: Any) -> dict[str, Any]:
        result = super().run(context, **inputs)
        if WORLD.get("breaks") == context.node_id:
            raise RuntimeError("broken")
        return result


def _works(work: Callable[..., Any], **policy: Any) -> type[Works]:
    return type(work.__name__, (Works,), {"work": staticmethod(work), **policy})


def carry(folder: Path, file: Any = None, **_: Any) -> str:
    """The same content in a file of its own."""
    return hide(folder, hidden(file))


KEPT = {"": {}, "_always": {"EXECUTOR_CACHE_POLICY": "always_run"}, "_nokey": {"IS_CHANGED": classmethod(_no_answer)}}
TABLE_STEPS = {
    **{name: builtin_node_class(name) for name in (*CONTROL, "retry", "memoize", "resource_monitor")},
    **{f"mask{kept}": _works(mask, **policy) for kept, policy in KEPT.items()},
    **{f"carry{kept}": _works(carry, **policy) for kept, policy in KEPT.items()},
    **BETWEEN,
    "seed": NOT_STORED["seed"],
    "index": _works(index),
    "named": step(lambda folder, file=None, **_: {"f": file}),
    "out_of": step(lambda folder, value=None, **_: next(iter(json.loads(value).values()))["out"]),
}

# The control nodes: what is typed into them, the input that takes a value, the outputs for the body and for the result.
CONTROLS: dict[str, tuple[dict[str, Any], str, str, str, str]] = {
    "foreach": ({"items": ["x"]}, "items", "iteration", "body_result", "results"),
    "parallel_for": ({"items": ["x"]}, "items", "iteration", "body_result", "results"),
    "while_loop": (
        {"value": "x", "condition": "no such file", "max_iterations": 1}, "value", "iteration", "body_result", "results",
    ),
    "try_catch": ({"try_input": "x"}, "try_input", "try", "_try_result", "output"),
}  # fmt: skip
HANDS_ON = {
    "checkpoint": "passthrough", "retry": "passthrough", "timer": "passthrough", "resource_monitor": "passthrough",
    "memoize": "output",
}  # fmt: skip
WITHOUT_A_LINK = "a step that always runs, without a link"
KINDS = (
    "a plain step", "a step that always runs", "a step without a key", *CONTROLS,
    "a group in foreach", "a group in try_catch", "a group", "a step that always runs in a group", "foreach in a group",
    "sub_workflow", "a bypassed step", *HANDS_ON,
)  # fmt: skip
WAYS = (
    "a setting is changed", "the step is forced", "the cache is off", "the cache is off, up to the step",
    "the step in the body is forced", "the first step fails", "the step behind it fails", "the last step fails",
)  # fmt: skip


@dataclass
class Placed:
    """One kind of step in a workflow: what hands its file on, what to force, and the steps that do the work."""

    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    out: tuple[str, str]
    asked: str
    works: str
    in_the_body: str | None = None


def _placed(tmp_path: Path, kind: str, name: str, at: str, behind: tuple[str, str] | None) -> Placed:
    """*kind* of step as *name*: the first of a workflow, which makes a file of *at*, or the one *behind* another."""
    worker = "mask" if behind is None else "carry"
    settings = {"value": at} if behind is None else {}
    takes = "after" if behind is None else "file"

    def link(target: str, port: str) -> list[dict[str, Any]]:
        return [] if behind is None else [edge(behind[0], target, port, behind[1])]

    kept = {
        "a plain step": "", "a step that always runs": "_always", WITHOUT_A_LINK: "_always", "a step without a key": "_nokey",
    }  # fmt: skip
    if kind in kept:
        made = Placed([node(name, worker + kept[kind], **settings)], link(name, "file"), (name, "out"), name, name)
        if behind is None and kind != WITHOUT_A_LINK:
            made.nodes.append(node(f"{name}-seed", "seed"))
            made.edges.append(edge(f"{name}-seed", name, "after"))
        return made

    if kind in HANDS_ON or kind == "a bypassed step":
        # The work is done by the step before it.
        nodes, edges = [], []
        if behind is None:
            nodes, behind = [node(f"{name}-made", "mask", value=at)], (f"{name}-made", "out")
        own = node(name, "copies" if kind == "a bypassed step" else kind, **({"delay_seconds": 0} if kind == "retry" else {}))
        if kind == "a bypassed step":
            own["ui"] = {"bypassed": True}
        into = "file" if kind == "a bypassed step" else "input"
        return Placed([*nodes, own], [*edges, *link(name, into)], (name, HANDS_ON.get(kind, "out")), behind[0], behind[0])

    work = f"{name}-work"
    if kind in ("a group", "a step that always runs in a group"):
        inner = node(work, f"{worker}_always" if "always" in kind else worker, **settings)
        held = group(name, [inner], [], takes={"x": (work, takes)}, gives={"out": (work, "out")})
        return Placed([held], link(name, "x"), (name, "out"), name, work)
    if kind == "foreach in a group":
        loop = _placed(tmp_path, "foreach", f"{name}-loop", at, None if behind is None else ("outside", "out"))
        held = group(
            name,
            loop.nodes,
            [link for link in loop.edges if link["source_node"] != "outside"],
            takes={} if behind is None else {"x": (f"{name}-loop-list", "file")},
            gives={"out": loop.out},
        )
        return Placed([held], link(name, "x"), (name, "out"), name, loop.works)
    if kind == "sub_workflow":
        if behind is not None:
            settings = {"file": "{{f}}"}
        saved = _save(tmp_path, {"nodes": [node(work, worker, **settings)], "edges": []}, name)
        nodes = [{**saved, "id": name}, node(f"{name}-file", "out_of")]
        edges = [edge(name, f"{name}-file", "value", "outputs")]
        if behind is not None:
            nodes.append(node(f"{name}-named", "named"))
            edges += [*link(f"{name}-named", "file"), edge(f"{name}-named", name, "inputs")]
        return Placed(nodes, edges, (f"{name}-file", "out"), name, work)

    typed, given, port, back, out = CONTROLS[kind.split()[-1]]
    body = f"{name}-group" if kind.startswith("a group in") else work
    inner = node(work, worker, **settings)
    if body != work:
        inner = group(body, [inner], [], takes={"x": (work, takes)}, gives={"out": (work, "out")})
    nodes = [inner, node(f"{name}-pick", "pick")]
    edges = [
        edge(name, body, "x" if body != work else takes, port),
        edge(body, name, back),
        edge(name, f"{name}-pick", "value", out),
    ]
    if behind is not None:
        typed = {key: value for key, value in typed.items() if key != given}
        if given == "items":
            nodes.append(node(f"{name}-list", "list"))
            edges += [*link(f"{name}-list", "file"), edge(f"{name}-list", name, given)]
        else:
            edges += link(name, given)
    nodes.append({**node(name, kind.split()[-1], **typed), "outputs": {}})
    return Placed(nodes, edges, (f"{name}-pick", "out"), name, work, body)


def _said(result: dict[str, Any]) -> str:
    said = result["outputs"].get("index", {}).get("out")
    return str(said).removeprefix("index of ") if said else str({**result, "outputs": None, "metadata": None})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("first", "second"),
    [
        *((first, second) for first in (WITHOUT_A_LINK, *KINDS) for second in ("a plain step", "a group in foreach")),
        *(
            (first, second)
            for first in ("a plain step", "a step that always runs")
            for second in KINDS
            if second not in ("a plain step", "a group in foreach")
        ),
    ],
)
async def test_whatever_stands_in_front_and_behind_the_new_result_counts(
    tmp_path: Path, small_samples: None, first: str, second: str
) -> None:
    """*first* makes a file, *second* reads it, and an index is made of what comes out, all of it hidden from the samples.

    Each way to get a new result is followed by an ordinary run. All of them
    use one cache, so what the way before has left could come back as well.
    """
    executor = executor_for(tmp_path, TABLE_STEPS)
    plain = {"embed_provenance": False}

    def workflow(at: str) -> tuple[dict[str, Any], Placed, Placed]:
        front = _placed(tmp_path, first, "a", at, None)
        back = _placed(tmp_path, second, "b", at, front.out)
        return {
            "nodes": [*front.nodes, *back.nodes, node("index")],
            "edges": [*front.edges, *back.edges, edge(back.out[0], "index", "file", back.out[1])],
        }, front, back

    at, wrong = "at0", {}
    steps, front, back = workflow(at)
    assert _said(await executor.execute("first", steps, options=plain)) == at
    for number, way in enumerate(WAYS, 1):
        asked: dict[str, Any] = {"force": True}
        if way == "a setting is changed":
            if first in (WITHOUT_A_LINK, "a step that always runs in a group"):
                continue  # Known by its samples, as docs/architecture/limits.md says.
            at, asked = f"at{number}", {}
            steps, front, back = workflow(at)
        else:
            WORLD["says"] = f" world{number}"
        if way == "the step is forced":
            asked = {"force_nodes": {front.asked}}
        elif way == "the cache is off, up to the step":
            asked["options"] = {**plain, "target_nodes": [front.asked]}
        elif way == "the step in the body is forced":
            if front.in_the_body is None:
                continue
            asked = {"force_nodes": {front.in_the_body}}
        elif way.endswith("fails"):
            WORLD["breaks"] = {"the first": front.works, "the step": back.works, "the last": "index"}[way[: way.index(" ", 4)]]
        result = await executor.execute(f"asked{number}", steps, **{"options": plain, **asked})
        told = [] if way.endswith("fails") or "options" in asked else [_said(result)]
        WORLD.pop("breaks", None)
        told.append(_said(await executor.execute(f"after{number}", steps, options=plain)))
        if set(told) != {at + WORLD.get("says", "")}:
            wrong[way] = told
    assert not wrong

    CALLED.clear()
    assert _said(await executor.execute("again", steps, options=plain)) == at + WORLD["says"]
    assert "index" not in CALLED


@pytest.mark.asyncio
@pytest.mark.parametrize("asked", [{"force_nodes": {"c"}}, {"force": True}], ids=["the loop is forced", "the cache is off"])
@pytest.mark.parametrize("breaks", ["work", "between"])
@pytest.mark.parametrize("holder", ["a group", "a sub-workflow", "a group in an inner loop"])
@pytest.mark.parametrize("control", CONTROLS)
async def test_a_body_that_failed_before_its_group_leaves_no_older_result_in_it(
    tmp_path: Path, small_samples: None, control: str, holder: str, breaks: str, asked: dict[str, Any]
) -> None:
    """In a body only what a group or a Sub-Workflow holds is stored. The step before it made a new file, or was to."""
    typed, _given, port, back, out = CONTROLS[control]
    nodes = [{**node("c", control, **typed), "outputs": {}}, node("work", "mask", value="v "), node("between", "carry")]
    edges = [edge("c", "work", "after", port), edge("work", "between", "file"), edge("c", "last", "value", out)]
    if holder == "a sub-workflow":
        saved = _save(tmp_path, {"nodes": [node("index", file="{{f}}")], "edges": []})
        nodes += [node("named"), saved, node("out_of")]
        edges += [edge("between", "named", "file"), edge("named", "sub", "inputs"), edge("sub", "out_of", "value", "outputs")]
        edges.append(edge("out_of", "c", back))
    elif holder == "a group":
        nodes.append(_index_in_a_group())
        edges += [edge("between", "g", "genome"), edge("g", "c", back)]
    else:
        nodes += [node("list"), {**node("inner", "foreach"), "outputs": {}}, _index_in_a_group(), node("pick")]
        edges += [
            edge("between", "list", "file"), edge("list", "inner", "items"), edge("inner", "g", "genome", "iteration"),
            edge("g", "inner", "body_result"), edge("inner", "pick", "value", "results"), edge("pick", "c", back),
        ]  # fmt: skip
    workflow = {"nodes": [*nodes, node("last", "pick")], "edges": edges}
    executor = executor_for(tmp_path, TABLE_STEPS)

    WORLD["says"] = "old"
    assert (await executor.execute("first", workflow))["outputs"]["last"]["out"] == "index of v old"
    WORLD.update(says="new", breaks=breaks)
    await executor.execute("asked", workflow, **asked)
    del WORLD["breaks"]
    for run in ("after", "and after"):
        CALLED.clear()
        assert (await executor.execute(run, workflow))["outputs"]["last"]["out"] == "index of v new"
    assert "index" not in CALLED


FILLED_IN: dict[str, Callable[[], tuple[list[dict[str, Any]], list[dict[str, Any]]]]] = {
    "a step": lambda: ([node("index", file="{{f}}")], []),
    "an input step": lambda: ([node("input", "hand_on", file="{{f}}"), node("index")], [edge("input", "index", "file")]),
    "a checkpoint": lambda: (
        [node("saved", "checkpoint", input="{{f}}"), node("index")], [edge("saved", "index", "file", "passthrough")],
    ),
    "a step in a group": lambda: ([group("g", [node("index", file="{{f}}")], [], gives={"out": ("index", "out")})], []),
    "a port of a group": lambda: (
        [group("g", [node("index")], [], takes={"x": ("index", "file")}, gives={"out": ("index", "out")}) | {
            "params": _index_in_a_group()["params"] | {"genome": "{{f}}"},
        }], [],
    ),
    "the items of a loop with a group": lambda: (
        [{**_control("foreach", items=["{{f}}"])}, _index_in_a_group()],
        [edge("c", "g", "genome", "iteration"), edge("g", "c", "body_result")],
    ),
    "a group in a loop": lambda: (
        [_control("foreach", items=["x"]), group("g", [node("index", file="{{f}}")], [], gives={"out": ("index", "out")})],
        [edge("c", "g", "none", "iteration"), edge("g", "c", "body_result")],
    ),
    "another sub-workflow": lambda: ([{**node("deeper", "sub_workflow", workflow_path="deeper"), "params": {
        "workflow_path": "deeper", "inputs": {"g": "{{f}}"},
    }}], []),
}  # fmt: skip


@pytest.mark.asyncio
@pytest.mark.parametrize("place", [*FILLED_IN, "the default of a parameter"])
async def test_a_change_before_a_sub_workflow_reaches_the_steps_it_was_written_into(
    tmp_path: Path, small_samples: None, place: str
) -> None:
    """No run is forced: a setting before the Sub-Workflow is another one, and no sample shows what that changed."""
    nodes, edges = FILLED_IN.get(place, lambda: ([node("index", file="{{genome}}")], []))()
    beside = node("beside", "mask", value="nothing written in")
    saved = _save(tmp_path, {"nodes": [*nodes, beside], "edges": edges})
    if place == "the default of a parameter":
        given = {"nodes": [*nodes, beside], "edges": [], "parameters": [{"name": "genome", "type": "string", "default": "{{f}}"}]}
        saved = _save(tmp_path, given)
    _save(tmp_path, {"nodes": [node("index", file="{{g}}")], "edges": []}, "deeper")

    def workflow(at: str) -> dict[str, Any]:
        return {
            "nodes": [node("mask", value=at), node("named"), saved],
            "edges": [edge("mask", "named", "file"), edge("named", "sub", "inputs")],
        }

    executor = executor_for(tmp_path, TABLE_STEPS)
    for at in ("one", "two"):
        CALLED.clear()
        result = await executor.execute(f"run {at}", workflow(at))
        assert result["status"] == "completed", result
        assert f"index of {at}" in result["outputs"]["sub"]["outputs"].replace("\\", "")
    assert "beside" not in CALLED  # What came in is nowhere in its text.

    CALLED.clear()
    assert (await executor.execute("again", workflow("two")))["status"] == "completed"
    assert "index" not in CALLED


@pytest.mark.asyncio
@pytest.mark.parametrize("reader", ["always runs", "a group in a loop"])
async def test_the_value_of_an_input_step_that_was_forced_still_counts(
    tmp_path: Path, small_samples: None, reader: str
) -> None:
    """Its key says that it was run again, and nothing about a value that is another one without a request."""
    table = tmp_path / "table.txt"
    table.write_text("one")
    classes = {
        **TABLE_STEPS,
        "table": noted(lambda folder, **_: [table.read_text()], EXECUTOR_CACHE_POLICY="always_run"),
        "makes_always": noted(lambda folder, value=None, **_: mask(folder, _pick(folder, value)), **KEPT["_always"]),
    }
    if reader == "always runs":
        workflow = {
            "nodes": [node("table"), node("made", "makes_always"), node("index")],
            "edges": [edge("table", "made"), edge("made", "index", "file")],
        }
    else:
        workflow = {
            "nodes": [node("table"), _control("foreach"), node("mask"), _index_in_a_group(), node("last", "pick")],
            "edges": [
                edge("table", "c", "items"), edge("c", "mask", "value", "iteration"), edge("mask", "g", "genome"),
                edge("g", "c", "body_result"), edge("c", "last", "value", "results"),
            ],
        }  # fmt: skip
    executor = executor_for(tmp_path, classes)
    assert _index_of(await executor.execute("asked", workflow, force_nodes={"table"})) == "one"
    table.write_text("two")
    assert _index_of(await executor.execute("after", workflow)) == "two"


@pytest.mark.asyncio
async def test_a_value_without_a_key_still_counts_beside_one_that_has_one(tmp_path: Path, small_samples: None) -> None:
    """Two ports of a group lead into one input, and only one of them has a key."""

    class Gathers(Noted):
        EXECUTOR_CACHE_POLICY = "always_run"
        work = staticmethod(lambda folder, values=(), **_: hide(folder, "+".join(values)))

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {"values": ("LIST", {})}, "hidden": {}}

    ports = {"a": ("gathers", "values"), "b": ("gathers", "values")}
    workflow = {
        "nodes": [
            node("always"), node("stored"), group("g", [node("gathers")], [], takes=ports, gives={"out": ("gathers", "out")}),
            node("index"),
        ],
        "edges": [edge("always", "g", "a"), edge("stored", "g", "b"), edge("g", "index", "file")],
    }  # fmt: skip
    classes = {"always": step(lambda folder, **_: WORLD["says"], stored=False), "stored": step(lambda folder, **_: "same")}
    executor = engine(tmp_path, gathers=Gathers, **classes)
    for says in ("one", "two"):
        WORLD["says"] = says
        assert _index_of(await executor.execute(says, workflow)) == f"{says}+same"


@pytest.mark.asyncio
async def test_the_text_around_what_was_written_in_still_counts(tmp_path: Path, small_samples: None) -> None:
    """The items of a loop in a saved workflow are typed around ``{{f}}``, and then that text is edited."""
    links = [edge("c", "mask", "value", "iteration"), edge("mask", "g", "genome"), edge("g", "c", "body_result")]
    executor = executor_for(tmp_path, {**TABLE_STEPS, "names": step(lambda folder, **_: {"f": "sample"})})
    for text in ("one", "two"):
        loop = _control("foreach", items=["{{f}} " + text])
        saved = _save(tmp_path, {"nodes": [loop, node("mask"), _index_in_a_group(), node("last", "pick")], "edges": [
            *links, edge("c", "last", "value", "results"),
        ]})  # fmt: skip
        nodes = [node("mask", value="same"), node("name", "names"), saved]
        result = await executor.execute(text, {"nodes": nodes, "edges": [edge("mask", "name"), edge("name", "sub", "inputs")]})
        assert f"index of sample {text}" in result["outputs"]["sub"]["outputs"], result


@pytest.mark.asyncio
async def test_an_older_result_that_was_dropped_still_makes_way_for_the_new_one(tmp_path: Path, small_samples: None) -> None:
    """A result of an older version is forgotten when its file is gone. What was made from it is not."""
    executor = executor_for(tmp_path, TABLE_STEPS)
    workflow = {"nodes": [node("mask", value="v"), node("index")], "edges": [edge("mask", "index", "file")]}
    first = await executor.execute("first", workflow)
    key = first["node_results"]["mask"]["cache_key"]
    executor.cache.write_marker(key, outputs=first["outputs"]["mask"])  # As it was stored without a note of its files.
    Path(first["outputs"]["mask"]["out"]).unlink()
    WORLD["breaks"] = "mask"
    assert (await executor.execute("dropped", workflow))["status"] == "failed"
    assert executor.cache.stored(key) is None

    WORLD.update(says=" new", breaks="nothing")
    assert _index_of(await executor.execute("asked", workflow, force_nodes={"mask"})) == "v new"
    assert _index_of(await executor.execute("after", workflow)) == "v new"


@pytest.mark.asyncio
async def test_a_result_that_is_dropped_keeps_the_note_that_it_was_made_again(tmp_path: Path, small_samples: None) -> None:
    executor = executor_for(tmp_path, TABLE_STEPS)
    workflow = {"nodes": [node("mask", value="v"), node("index")], "edges": [edge("mask", "index", "file")]}
    assert _index_of(await executor.execute("first", workflow)) == "v"
    WORLD["says"] = " new"
    asked = await executor.execute("asked", workflow, force_nodes={"mask"})
    key = asked["node_results"]["mask"]["cache_key"]
    executor.cache.write_marker(key, outputs=asked["outputs"]["mask"])
    Path(asked["outputs"]["mask"]["out"]).unlink()

    after = await executor.execute("after", workflow)
    assert after["node_results"]["mask"]["status"] == "completed"
    assert _index_of(after) == "v new"
    assert after["node_results"]["index"]["status"] == "cached"


# --- A retry, and a checkpoint a person chose --------------------------------------------------------


@pytest_asyncio.fixture()
async def queue(tmp_path: Path) -> AsyncIterator[RunQueue]:
    run_queue = RunQueue(executor=_with_files(tmp_path))
    yield run_queue
    await run_queue.shutdown()


def _with_files(tmp_path: Path) -> WorkflowExecutor:
    def read(folder: Path, file: Any = None, **_: Any) -> str:
        return Path(file).read_text(encoding="utf-8")

    def named(folder: Path, value: Any = None, **_: Any) -> str:
        """The path of a file, put together from a name: no setting names the file itself."""
        return str(tmp_path / "data" / f"{value}.txt")

    def analyse(folder: Path, value: Any = None, **_: Any) -> str:
        if WORLD.get("broken"):
            raise RuntimeError("disk full")
        return f"analysed {value}"

    (tmp_path / "data").mkdir(exist_ok=True)
    for name in ("a", "b"):
        (tmp_path / "data" / f"{name}.txt").write_text("wrong", encoding="utf-8")
    return engine(
        tmp_path, read=noted(read), named=step(named, stored=False), analyse=noted(analyse), say=noted(lambda folder, value=None, **_: value),
    )  # fmt: skip


def _with_a_checkpoint(before: list[dict[str, Any]], links: list[dict[str, Any]], port: str = "out") -> dict[str, Any]:
    """*before* -> cp -> say -> analyse; the last of *before* feeds the checkpoint."""
    return {
        "nodes": [*before, node("cp", "checkpoint"), node("say"), node("analyse")],
        "edges": [
            *links, edge(before[-1]["id"], "cp", "input", port), edge("cp", "say", "value", "passthrough"),
            edge("say", "analyse"),
        ],
    }  # fmt: skip


def _read_in(place: str, tmp_path: Path) -> dict[str, Any]:
    """A checkpoint behind a step that reads data/a.txt, in *place*."""
    typed = node("read", file=str(tmp_path / "data" / "a.txt"))
    if place == "a step":
        return _with_a_checkpoint([typed], [])
    if place == "a step that always runs":
        return _with_a_checkpoint([node("input", "input_file", file=typed["params"]["file"]), node("read")], [edge("input", "read", "file", "file")])
    if place == "a group":
        return _with_a_checkpoint([group("g", [typed], [], gives={"out": ("read", "out")})], [])
    named = [node("named"), node("read")]
    if place == "a loop, by its name":
        links = [edge("c", "named", "value", "iteration"), edge("named", "read", "file"), edge("read", "c", "body_result")]
        return _with_a_checkpoint([*named, _control("foreach", items=["a", "b"])], links, "results")
    if place == "a group in a loop, by its name":
        inner = group("g", named, [edge("named", "read", "file")], takes={"name": ("named", "value")}, gives={"out": ("read", "out")})
        links = [edge("c", "g", "name", "iteration"), edge("g", "c", "body_result")]
        return _with_a_checkpoint([inner, _control("parallel_for", items=["a", "b"])], links, "results")
    if place == "a try, by its name":
        links = [edge("c", "named", "value", "try"), edge("named", "read", "file"), edge("read", "c", "_try_result")]
        return _with_a_checkpoint([*named, _control("try_catch", try_input="a")], links, "output")
    assert place == "a sub-workflow"
    return _with_a_checkpoint([_save(tmp_path, {"nodes": [typed], "edges": []})], [], "outputs")


READERS = (
    "a step", "a step that always runs", "a group", "a loop, by its name", "a group in a loop, by its name",
    "a try, by its name", "a sub-workflow",
)  # fmt: skip


async def _failed_behind_the_checkpoint(queue: RunQueue, workflow: dict[str, Any], run_id: str = "orig") -> None:
    WORLD["broken"] = "yes"
    await queue.submit(workflow, run_id=run_id)
    await asyncio.wait_for(queue.drain(), 60)
    WORLD.clear()
    run = queue.get_run(run_id)
    assert run is not None and run["status"] == "failed"
    assert run["result"]["node_results"]["cp"]["status"] == "completed", run["result"]["node_results"]
    CALLED.clear()


async def _retried(queue: RunQueue, run_id: str = "orig", new: str = "retry") -> tuple[dict[str, Any], str]:
    """The result of a retry, and what its log says about where it starts."""
    lines: list[str] = []
    queue.emit = lambda event, data: lines.append(data["message"]) if event == "log" and data["node_id"] == "engine" else None
    await queue.retry(run_id, new_run_id=new)
    await asyncio.wait_for(queue.drain(), 60)
    run = queue.get_run(new)
    assert run is not None and run["status"] == "completed", run
    result = run["result"]
    assert [note["message"] for note in result["metadata"].get("start_notes", [])] == lines
    return result, "\n".join(lines)


@pytest.mark.asyncio
@pytest.mark.parametrize("place", READERS)
async def test_a_retry_goes_on_from_a_checkpoint_only_while_nothing_before_it_has_changed(
    tmp_path: Path, queue: RunQueue, place: str
) -> None:
    queue.executor.registry._classes["input_file"] = builtin_node_class("input_file")
    workflow = _read_in(place, tmp_path)
    await _failed_behind_the_checkpoint(queue, workflow)

    same, log = await _retried(queue, new="same")
    assert same["node_results"]["cp"]["status"] == "resumed"
    assert "Goes on from the checkpoint of step 'cp'" in log
    # What stood behind the checkpoint and had finished is taken from the cache.
    assert CALLED == ["analyse"] and same["node_results"]["say"]["status"] == "cached"

    (tmp_path / "data" / "a.txt").write_text("right", encoding="utf-8")
    changed, log = await _retried(queue, new="changed")
    assert changed["node_results"]["cp"]["status"] == "completed"
    assert "right" in changed["outputs"]["analyse"]["out"] and "a.txt" in log
    assert "Does not go on from the checkpoint of step 'cp'" in log and "Starts from the beginning" in log


@pytest.mark.asyncio
async def test_a_retry_takes_an_earlier_checkpoint_when_only_the_later_one_is_out_of_date(
    tmp_path: Path, queue: RunQueue
) -> None:
    a, b = (str(tmp_path / "data" / name) for name in ("a.txt", "b.txt"))
    workflow = _with_a_checkpoint(
        [node("first", "read", file=a), node("cp0", "checkpoint"), node("read", file=b)],
        [edge("first", "cp0", "input"), edge("cp0", "read", "after", "passthrough")],
    )
    await _failed_behind_the_checkpoint(queue, workflow)
    Path(b).write_text("right", encoding="utf-8")

    result, log = await _retried(queue)

    assert {name: info["status"] for name, info in result["node_results"].items()} == {
        "cp0": "resumed", "read": "completed", "cp": "completed", "say": "completed", "analyse": "completed",
    }  # fmt: skip
    assert result["outputs"]["analyse"]["out"] == "analysed right"
    assert "Does not go on from the checkpoint of step 'cp'" in log and "Goes on from the checkpoint of step 'cp0'" in log


@pytest.mark.asyncio
async def test_a_retry_sees_a_change_beside_the_checkpoint_too(tmp_path: Path, queue: RunQueue) -> None:
    """A step beside the checkpoint had finished, so a resume would leave it out."""
    a, b = (str(tmp_path / "data" / name) for name in ("a.txt", "b.txt"))
    workflow = _with_a_checkpoint([node("read", file=a)], [])
    workflow["nodes"].insert(0, node("beside", "read", file=b))
    await _failed_behind_the_checkpoint(queue, workflow)
    Path(b).write_text("right", encoding="utf-8")

    result, log = await _retried(queue)

    assert result["outputs"]["beside"]["out"] == "right" and "'beside'" in log


@pytest.mark.asyncio
async def test_a_retry_of_a_resumed_run_checks_the_steps_before_its_checkpoint_again(
    tmp_path: Path, queue: RunQueue
) -> None:
    workflow = _read_in("a step", tmp_path)
    await _failed_behind_the_checkpoint(queue, workflow)
    WORLD["broken"] = "yes"
    await queue.retry("orig", new_run_id="second")
    await asyncio.wait_for(queue.drain(), 60)
    assert queue.get_run("second")["result"]["node_results"]["cp"]["status"] == "resumed"  # type: ignore[index]
    WORLD.clear()
    (tmp_path / "data" / "a.txt").write_text("right", encoding="utf-8")

    result, _log = await _retried(queue, "second")
    assert result["outputs"]["analyse"]["out"] == "analysed right"


@pytest.mark.asyncio
@pytest.mark.parametrize("changed", [False, True], ids=["nothing changed", "the file changed"])
async def test_a_run_that_was_killed_is_checked_like_a_retry_when_the_app_resumes_it(tmp_path: Path, changed: bool) -> None:
    """It recorded nothing itself. What its checkpoint says is all there is."""
    cancel = asyncio.Event()

    class Killed(Noted):
        async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
            CALLED.append(context.node_id)
            if WORLD:
                cancel.set()
                await asyncio.sleep(0)
            return {"outputs": {"out": f"analysed {value}"}}

    executor = _with_files(tmp_path)
    executor.settings = execution_settings(on_interrupt="auto_resume", content_hashing="fast", env_isolation="off")
    executor.registry._classes["analyse"] = Killed
    workflow = _read_in("a loop, by its name", tmp_path)
    WORLD["broken"] = "yes"
    await executor.execute("orig", workflow, cancel_event=cancel)
    (tmp_path / "runs" / "orig" / "run_metadata.json").unlink()
    WORLD.clear()
    CALLED.clear()
    store = RunStore(tmp_path / "runs.db")
    store.upsert({"run_id": "orig", "status": "running", "workflow": workflow, "options": {}, "metadata": {}, "force": False, "force_nodes": []})
    if changed:
        (tmp_path / "data" / "a.txt").write_text("right", encoding="utf-8")

    queue = RunQueue(executor=executor, store=store)
    try:
        (resumed,) = queue.recover()["resumed"]
        await asyncio.wait_for(queue.drain(), 60)
        run = queue.get_run(resumed)
    finally:
        await queue.shutdown()
        store.close()

    assert run is not None and run["status"] == "completed", run
    assert run["result"]["node_results"]["cp"]["status"] == ("completed" if changed else "resumed")
    assert run["result"]["outputs"]["analyse"]["out"] == f"analysed {['right' if changed else 'wrong', 'wrong']}"


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["a new version of a step", "an older checkpoint without a record", "a deleted file"])
async def test_a_retry_starts_over_when_it_cannot_be_sure(tmp_path: Path, queue: RunQueue, change: str) -> None:
    await _failed_behind_the_checkpoint(queue, _read_in("a step", tmp_path))
    if change == "a new version of a step":
        queue.executor.registry.get("read").VERSION = "2"
    elif change == "a deleted file":
        # The file is only read again, so the run fails as it does without a checkpoint.
        (tmp_path / "data" / "a.txt").unlink()
        await queue.retry("orig", new_run_id="retry")
        await asyncio.wait_for(queue.drain(), 60)
        assert queue.get_run("retry")["result"]["node_results"]["read"]["status"] == "failed"  # type: ignore[index]
        return
    else:
        _without_a_record(tmp_path)
    result, log = await _retried(queue)
    assert result["node_results"]["cp"]["status"] == "completed"
    assert ("a new version" if change == "a new version of a step" else "of an older version") in log


def _the_checkpoint(tmp_path: Path) -> dict[str, Any]:
    manifest = json.loads((tmp_path / "checkpoints" / "checkpoint_manifest.json").read_text(encoding="utf-8"))
    return manifest["latest_by_run_node"]["orig:cp"]


def _without_a_record(tmp_path: Path) -> dict[str, Any]:
    """The checkpoint as an older version saved it."""
    entry = _the_checkpoint(tmp_path)
    path = Path(entry["checkpoint_path"])
    saved = json.loads(gzip.decompress(path.read_bytes()))
    del saved["made_from"]
    path.write_bytes(gzip.compress(json.dumps(saved).encode()))
    return entry


async def _go_on_from(queue: RunQueue, workflow: dict[str, Any], entry: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The run and its preview that a person starts from the checkpoint of *entry*."""
    options = {"resume_checkpoint": entry}
    preview = await queue.executor.dry_run("preview", workflow, options=options)
    return await queue.executor.execute("by-hand", workflow, options=options), preview


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("change", "says"),
    [
        ("the file", "a.txt, which step 'read' reads, has changed"),
        ("the file is gone", "a.txt, which step 'read' reads, is no longer there"),
        ("a setting", "step 'read' has other settings or links"),
        ("a step between", "step 'between' was not there then"),
        ("the saved file", None),
    ],
)
async def test_a_chosen_checkpoint_that_no_longer_fits_is_refused_with_the_reason(
    tmp_path: Path, queue: RunQueue, change: str, says: str | None
) -> None:
    workflow = _read_in("a step", tmp_path)
    if change == "the saved file":
        workflow["nodes"].insert(1, node("mask", value="v"))
        workflow["edges"][0] = edge("read", "mask", "after")
        workflow["edges"].insert(1, edge("mask", "cp", "input"))
    await _failed_behind_the_checkpoint(queue, workflow)
    file, changed = tmp_path / "data" / "a.txt", copy.deepcopy(workflow)
    if change == "the file":
        file.write_text("right", encoding="utf-8")
    elif change == "the file is gone":
        file.unlink()
    elif change == "a setting":
        changed["nodes"][0]["params"]["file"] = str(tmp_path / "data" / "b.txt")
    elif change == "a step between":
        changed["nodes"].insert(1, node("between", "say"))
        changed["edges"][0] = edge("read", "between")
        changed["edges"].insert(1, edge("between", "cp", "input"))
    else:
        saved = json.loads(json.dumps(queue.get_run("orig")))["result"]["outputs"]["mask"]["out"]  # type: ignore[index]
        Path(saved).write_text("edited by hand", encoding="utf-8")
        says = "genome.fa, which step 'cp' reads, has changed"

    result, preview = await _go_on_from(queue, changed, _the_checkpoint(tmp_path))

    assert result["status"] == preview["status"] == "failed"
    assert says is not None and says in result["error"] and result["error"] == preview["error"]
    assert "Run without the checkpoint" in result["error"]
    assert CALLED == []


@pytest.mark.asyncio
async def test_a_chosen_checkpoint_serves_a_workflow_that_was_changed_behind_it(tmp_path: Path, queue: RunQueue) -> None:
    workflow = _read_in("a loop, by its name", tmp_path)
    await _failed_behind_the_checkpoint(queue, workflow)
    changed = copy.deepcopy(workflow)
    changed["nodes"][-1]["params"]["after"] = "another setting"
    changed["nodes"].append(node("more", "say", value="x"))
    next(item for item in changed["nodes"] if item["id"] == "cp")["params"]["checkpoint_name"] = "renamed"

    result, preview = await _go_on_from(queue, changed, _the_checkpoint(tmp_path))

    assert result["status"] == "completed" and preview["status"] == "dry_run", (result, preview)
    assert result["node_results"]["cp"]["status"] == "resumed"
    assert CALLED == ["analyse"]


@pytest.mark.asyncio
async def test_a_chosen_checkpoint_of_an_older_version_is_used_and_the_log_says_what_nobody_knows(
    tmp_path: Path, queue: RunQueue
) -> None:
    workflow = _read_in("a step", tmp_path)
    await _failed_behind_the_checkpoint(queue, workflow)
    entry = _without_a_record(tmp_path)
    (tmp_path / "data" / "a.txt").write_text("right", encoding="utf-8")

    result, _preview = await _go_on_from(queue, workflow, entry)

    assert result["status"] == "completed"
    (note,) = result["metadata"]["start_notes"]
    assert note["level"] == "warn" and "does not say what it was made from" in note["message"]
    # A checkpoint further on, saved by a run that went on from this one, does not claim to know it either.
    later = copy.deepcopy(workflow)
    later["nodes"].append(node("cp2", "checkpoint"))
    later["edges"].append(edge("say", "cp2", "input"))
    made = await queue.executor.execute("further", later, options={"resume_checkpoint": entry})
    assert made["status"] == "completed"
    assert "made_from" not in json.loads(gzip.decompress(Path(made["outputs"]["cp2"]["checkpoint_file"]).read_bytes()))


def test_an_input_that_was_emptied_counts_before_a_checkpoint_where_that_means_something(tmp_path: Path) -> None:
    """An empty mitochondrial code of SnpEff is another one than its default, though neither stands in a key."""
    executor = engine(tmp_path, snpeff=builtin_node_class("snpeff"))

    def definition(**code: str) -> list[str]:
        steps = [node("snpeff", vcf="in.vcf", genome="GRCh38.105", **code)]
        return dict(resume_check._definitions(executor, steps, [], {}, None))["snpeff"]

    assert definition() == definition(mitochondrial_code="Vertebrate_Mitochondrial") != definition(mitochondrial_code="")


@pytest.mark.asyncio
async def test_what_is_made_from_one_checkpoint_is_not_taken_for_what_is_made_from_another(
    tmp_path: Path, small_samples: None
) -> None:
    """Two checkpoints of an older version, with files that look the same to every key."""
    workflow = {"nodes": [node("cp", "checkpoint"), node("index")], "edges": [edge("cp", "index", "file", "passthrough")]}
    executor = engine(tmp_path)
    for number, content in enumerate(("one", "two")):
        folder = tmp_path / content
        folder.mkdir()
        (folder / "cp.json").write_text(json.dumps({"data": hide(folder, content)}), encoding="utf-8")
        entry = {"node_id": "cp", "node_type": "checkpoint", "checkpoint_path": str(folder / "cp.json")}
        result = await executor.execute(f"r{number}", workflow, options={"resume_checkpoint": entry})
        assert result["outputs"]["index"]["out"] == f"index of {content}"


@pytest.mark.asyncio
async def test_a_random_draw_before_a_checkpoint_does_not_make_it_useless(tmp_path: Path, queue: RunQueue) -> None:
    draws: list[int] = []

    class Seed(Step):
        @classmethod
        def IS_CHANGED(cls, inputs: dict[str, Any]) -> str:
            return os.urandom(8).hex()

        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            draws.append(1)
            return {"outputs": {"out": len(draws)}}

    queue.executor.registry._classes["seed"] = Seed
    await _failed_behind_the_checkpoint(queue, _with_a_checkpoint([node("seed")], []))
    result, _log = await _retried(queue)
    assert (result["outputs"]["analyse"]["out"], len(draws)) == ("analysed 1", 1)


@pytest.mark.asyncio
async def test_a_step_does_not_fail_over_what_it_hands_on(
    tmp_path: Path, queue: RunQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where nobody can say what a step was made from, everything behind it runs again."""

    def broken(*_: Any, **__: Any) -> str:
        raise RuntimeError("a class with a declaration nobody can read")

    monkeypatch.setattr(node_runner, "made_from_key", broken)
    workflow = _read_in("a loop, by its name", tmp_path)
    await _failed_behind_the_checkpoint(queue, workflow)
    result, log = await _retried(queue)
    assert result["node_results"]["cp"]["status"] == "completed" and "nobody can tell what step" in log
    CALLED.clear()
    await queue.executor.execute("again", workflow)
    assert CALLED == ["read", "read", "say", "analyse"]
