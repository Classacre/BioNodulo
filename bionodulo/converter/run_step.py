"""Run one step of an exported workflow with the engine, from the folders of the steps before it.

    python -m bionodulo.converter.run_step --workflow workflow.json --step <step> --results results

An exported pipeline (:mod:`bionodulo.converter.portable`) calls this for every
step that is more than one command of a tool. It plans the whole workflow as a
run does, puts what the steps before this one left in ``results/`` where a run
would have it, and lets the engine take this one step through its stages. So a
gate, a skipped branch, a loop with its body, a default or a seed means here
what it means in BioNodulo.

What passes between two steps is the folder ``results/<step>/``. Beside its
files the step leaves :data:`RECORD` there: its outputs, and what of the run
the steps behind it have to know. A folder may be moved, linked or read-only
when the next step reads it, so no absolute path is stored: a value that is a
path in the pipeline's folder is written ``./results/<step>/...``, and
:data:`FOLDER` stands for that folder inside a longer text.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import shutil
import signal
import sys
import tempfile
from collections import Counter, OrderedDict, defaultdict
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from bionodulo.execution.engine.run_state import RunState
    from bionodulo.execution.executor import WorkflowExecutor

#: Where the exported workflow says how its steps are called in the pipeline, and what else a step has to know.
PLAN_KEY = "portable"
#: Stands for the pipeline's folder in a text of the workflow or of a result.
FOLDER = "__PIPELINE_FOLDER__"
# It lies among the files of the step, so no pattern such as *.json or * of a shell may find it.
RECORD = ".bionodulo-step"
_RECORD_MARK = "bionodulo_step"

_RUN_ID = "pipeline"
_EXIT_CANCELLED = 130


class StepError(RuntimeError):
    """Why the step was not run, or did not succeed, in a sentence for the person."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one step of an exported BioNodulo workflow")
    parser.add_argument("--workflow", required=True, help="the workflow.json that lies beside the pipeline")
    parser.add_argument("--step", required=True, help="the step's name in the pipeline, or its id in the workflow")
    parser.add_argument("--results", default="results", help="the folder that holds one folder for each step")
    args = parser.parse_args(argv)
    # The code of a person's own steps lies in a folder that other steps read too, and it may be read-only. A tool
    # may start Python for that code as well.
    sys.dont_write_bytecode = True
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr, format="%(levelname)s %(message)s")
    try:
        return asyncio.run(run_step(Path(args.workflow), args.step, Path(args.results)))
    except StepError as exc:
        print(f"Step {args.step}: {exc}", file=sys.stderr)
        return 1


async def run_step(workflow_file: Path, step: str, results: Path) -> int:
    """Run *step* from the current folder, the pipeline's, and write its folder in *results*; the exit code."""
    try:
        workflow = json.loads(workflow_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise StepError(f"{workflow_file} cannot be read: {exc}") from exc
    exported = workflow.pop(PLAN_KEY, None) or {}
    steps: dict[str, dict[str, Any]] = exported.get("steps") or {}
    step_of = {str(entry["node"]): step_id for step_id, entry in steps.items()}
    step_id = step if step in steps else step_of.get(step)
    if step_id is None:
        raise StepError(f"{workflow_file} has no such step")
    node_id = str(steps[step_id]["node"])
    # A tool gets the cores the pipeline keeps for the step, not all of the machine.
    os.environ.setdefault("BIONODULO_MAX_THREADS", str(steps[step_id].get("threads") or 1))

    workflow = in_every_text(workflow, lambda text: text.replace(FOLDER, Path.cwd().as_posix()))
    unset = _fill_in_secrets(workflow, exported.get("secrets") or [])
    results = Path(os.path.abspath(results))
    places = Places(Path.cwd(), results, steps, exported.get("files") or [])

    scratch = Path(tempfile.mkdtemp(prefix="bionodulo-step-"))
    executor = _executor(scratch, exported.get("stored_keys") or {})
    try:
        # The app is started in its own folder. A text that happens to be the name of a file beside the
        # pipeline is no more a file here than it is there.
        os.chdir(scratch)
        return await _run(executor, workflow, node_id, step_id, step_of, steps, places, unset)
    finally:
        os.chdir(places.folder)
        executor.cache.close()
        shutil.rmtree(scratch, ignore_errors=True)


def _executor(scratch: Path, stored_keys: Mapping[str, str]) -> WorkflowExecutor:
    """An executor that works in the pipeline's folder and takes the tools from the PATH."""
    from bionodulo.core.config import Settings
    from bionodulo.execution.headless import build_executor

    settings = Settings.from_env(Path.cwd())
    # The pipeline brings the tools itself, and it decides what is run again.
    settings.execution.env_isolation = "none"
    settings.execution.content_hashing = "off"
    for variable, name in stored_keys.items():
        if os.environ.get(variable):
            settings.api_secrets[name] = os.environ[variable]
    return build_executor(Path.cwd(), settings=settings, cache_dir=scratch / "cache")


def _fill_in_secrets(workflow: dict[str, Any], secrets: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Put the credentials of the environment back where the export left them out; returns those that are not set."""
    unset = []
    for secret in secrets:
        given = os.environ.get(secret["variable"])
        if not given:
            unset.append(secret)
            continue
        *way, last = secret["place"]
        holder: Any = workflow
        for key in way:
            holder = holder[key]
        if secret.get("inside"):
            holder[last] = holder[last].replace("***", given)
        else:
            holder[last] = json.loads(given) if secret.get("json") else given
    return unset


def in_every_text(value: Any, change: Callable[[str], str], *, keys: bool = False) -> Any:
    """*value* with every text in it, names of fields aside (*keys*), as *change* makes it."""
    if isinstance(value, str):
        return change(value)
    if isinstance(value, dict):
        return {change(key) if keys else key: in_every_text(item, change, keys=keys) for key, item in value.items()}
    return [in_every_text(item, change, keys=keys) for item in value] if isinstance(value, list) else value


async def _run(
    executor: WorkflowExecutor,
    workflow: dict[str, Any],
    node_id: str,
    step_id: str,
    step_of: Mapping[str, str],
    steps: Mapping[str, Mapping[str, Any]],
    places: Places,
    unset: list[Mapping[str, Any]],
) -> int:
    from bionodulo.execution.engine.env_prefix import resolve_workflow_env
    from bionodulo.execution.engine.node_policy import continues_on_fail, evaluating_input_types_once
    from bionodulo.execution.engine.node_runner import process_node
    from bionodulo.execution.engine.plan import PlanError
    from bionodulo.execution.engine.resume_check import plan_run
    from bionodulo.execution.engine.run_state import start_run
    from bionodulo.execution.events import LOG

    _refuse_unset([secret for secret in unset if secret.get("node") is None])
    try:
        semantics = executor.check_semantics(workflow, {})
        if not semantics.ok:
            raise StepError("; ".join(violation.explanation() for violation in semantics.violations))
        plan, _notes = await plan_run(executor, workflow, {}, lambda: resolve_workflow_env(executor, workflow))
    except (PlanError, ValueError) as exc:
        raise StepError(str(exc)) from exc
    if node_id not in plan.nodes:
        raise StepError("it is no step of its own in this workflow")
    _refuse_unset([secret for secret in unset if _run_by(str(secret.get("node")), plan.owner_of) == node_id])

    cancel = asyncio.Event()
    _stop_on_signals(cancel)

    def show(event: str, data: dict[str, Any]) -> None:
        if event == LOG:
            print(data.get("message", ""), file=sys.stderr, flush=True)

    folder = places.results / step_id
    # What an attempt before this one left would be taken for this one's.
    if folder.is_dir() and not folder.is_symlink():
        shutil.rmtree(folder)

    executor.run_folders[_RUN_ID] = places.results
    with evaluating_input_types_once():
        state = start_run(
            executor, _RUN_ID, workflow, plan,
            semantics=semantics.to_dict(), force=False, force_nodes=set(), options={}, cancel_event=cancel, emit=show,
            input_overrides={}, run_root=places.results, subgraph_path="",
        )
        state.folder_names[node_id] = step_id
        for source in dict.fromkeys(plan.upstream_of[node_id]):
            await _hand_in(state, source, step_of, steps, places)
        outcome = await process_node(state, plan.order.index(node_id), node_id)

    result = state.node_results.get(node_id, {})
    if cancel.is_set():
        print(f"Step {step_id} was stopped", file=sys.stderr)
        return _EXIT_CANCELLED
    if outcome != "done" or (node_id in state.failed_nodes and not continues_on_fail(plan.nodes[node_id])):
        raise StepError(str(result.get("error") or "it did not succeed"))
    folder.mkdir(parents=True, exist_ok=True)
    await _write_record(state, node_id, step_id, folder, places)
    return 0


def _run_by(node_id: str, owner_of: Mapping[str, str]) -> str:
    """The step of the outer graph that runs *node_id*: itself, or the loop or Try/Catch around it."""
    while node_id in owner_of:
        node_id = owner_of[node_id]
    return node_id


def _refuse_unset(secrets: list[Mapping[str, Any]]) -> None:
    if secrets:
        named = "; ".join(dict.fromkeys(f"{secret['variable']} ({secret['what']})" for secret in secrets))
        raise StepError(f"set the environment variable with the credential it needs: {named}")


def _stop_on_signals(cancel: asyncio.Event) -> None:
    """End the tool with the step: it runs in a process group of its own and would work on without it."""
    loop = asyncio.get_running_loop()
    for number in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(number, cancel.set)
        except (NotImplementedError, RuntimeError, ValueError):
            return  # Windows, or not the main thread


async def _hand_in(
    state: RunState,
    node_id: str,
    step_of: Mapping[str, str],
    steps: Mapping[str, Mapping[str, Any]],
    places: Places,
) -> None:
    """Put what the step *node_id* left into *state*, as if it had just run here."""
    from bionodulo.execution.engine.node_runner import process_node
    from bionodulo.workflow.ui_nodes import node_flag

    if node_id in state.node_results:
        return
    plan = state.plan
    node = plan.nodes[node_id]
    if node_flag(node, "muted") or node_flag(node, "bypassed"):
        # No step of the pipeline: what it hands on follows from the steps before it, and a muted one hands on nothing.
        for source in dict.fromkeys(() if node_flag(node, "muted") else plan.upstream_of[node_id]):
            await _hand_in(state, source, step_of, steps, places)
        await process_node(state, plan.order.index(node_id), node_id)
        return

    step_id = step_of[node_id]
    folder = places.results / step_id
    if not folder.is_dir():
        raise StepError(f"the folder of the step before it is missing: {folder}")
    if steps[step_id].get("kind") == "tool":
        state.node_outputs[node_id] = places.read(steps[step_id].get("outputs") or {})
        state.node_results[node_id] = {"status": "completed", "outputs": state.node_outputs[node_id]}
        return

    record = _read_record(folder)
    around = record["run"]
    for skipped in around["skipped"]:
        state.skipped_nodes.add(skipped)
        # A step that another one switched off is told apart by its result.
        state.node_results.setdefault(skipped, {"status": "skipped"})
    for source, ports in around["empty"].items():
        state.node_inactive_outputs.setdefault(source, set()).update(ports)
    state.node_withheld_outputs.update(around["withheld"])
    for failed in around["failed"]:
        state.failed_nodes.add(failed)
        state.node_records.setdefault(failed, {"status": "failed"})
    policies = state.run_metadata.setdefault("retry_policies", [])
    policies += [policy for policy in around["retry_policies"] if policy not in policies]
    _store_again(state, around["stored"], places)
    if record["outputs"] is not None:
        state.node_outputs[node_id] = places.read(record["outputs"])
    state.node_results.setdefault(node_id, {"status": record["status"]})


def _read_record(folder: Path) -> dict[str, Any]:
    try:
        record = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    except FileNotFoundError:
        record = None
    except (OSError, ValueError) as exc:
        raise StepError(f"{folder / RECORD} cannot be read: {exc}") from exc
    if isinstance(record, dict) and record.get(_RECORD_MARK):
        return record
    raise StepError(f"the step before it did not finish: {folder} has no {RECORD}")


async def _write_record(state: RunState, node_id: str, step_id: str, folder: Path, places: Places) -> None:
    skipped = node_id in state.skipped_nodes
    result = state.node_results.get(node_id, {})
    outputs = state.node_outputs.get(node_id)
    bring = _Bring(folder, step_id, places, state.executor.cache.cache_dir.parent)
    if outputs is not None:
        outputs = in_every_text(_listed_outputs(state, node_id, outputs), bring, keys=True)
    stored = in_every_text(await _stored_by_cache_control(state), bring, keys=True)
    _without_links_out(folder)
    record = {
        _RECORD_MARK: 1,
        "step": step_id,
        "node": node_id,
        "status": str(result.get("status") or "completed"),
        "skipped": skipped,
        **({"why": result.get("reason") or result.get("status")} if skipped else {}),
        "outputs": None if outputs is None else places.stored(outputs),
        "empty": sorted(state.node_inactive_outputs.get(node_id, ())),
        # What a run knows of the steps before this one and the steps behind it have to know as well.
        "run": {
            "skipped": sorted(state.skipped_nodes),
            "empty": {source: sorted(ports) for source, ports in state.node_inactive_outputs.items() if ports},
            "withheld": state.node_withheld_outputs,
            "failed": sorted(state.failed_nodes),
            "retry_policies": _listed(state.run_metadata.get("retry_policies") or []),
            "stored": places.stored(stored),
        },
    }
    # In plain ASCII: Python may hold a file name that is no text in any encoding.
    (folder / RECORD).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n")


def _listed_outputs(state: RunState, node_id: str, outputs: Mapping[str, Any]) -> dict[str, Any]:
    """*outputs* in the forms of JSON; one that has none is an error when another step reads it, else a mark."""
    from bionodulo.workflow.graph import edge_source, edge_source_port, edge_target, edge_target_port

    plan = state.plan
    read = {
        edge_source_port(edge) for edge in plan.edges
        if edge_source(edge) == node_id and edge_target_port(edge) is not None
        and _run_by(str(edge_target(edge)), plan.owner_of) != node_id
    }
    found: dict[str, Any] = {}
    for port, value in outputs.items():
        try:
            found[port] = _listed(value)
        except _NoForm as exc:
            if port in read:
                raise StepError(
                    f"its output {port} holds a value of the kind {exc}, which only exists inside a running BioNodulo. "
                    "Let the step write a file and hand that on"
                ) from exc
            found[port] = {"$not stored": [str(exc)]}
    return found


async def _stored_by_cache_control(state: RunState) -> list[dict[str, Any]]:
    """What the Cache Control steps of this run have stored: one with the same key further on goes by it."""
    from bionodulo.execution.cache import CacheStore

    found = []
    root = state.executor.cache.cache_dir
    for entry in state.run_metadata.get("cache_control_keys") or []:
        folder, _, key = str(entry).rpartition("|")
        cache = CacheStore(Path(folder))
        try:
            marker, _why_not = await cache.find(key)
        finally:
            cache.close()
        if marker:
            held = {name: marker[name] for name in ("outputs", "params")}
            try:
                found.append({"folder": os.path.relpath(folder, root).replace("\\", "/"), "key": key, **_listed(held)})
            except _NoForm:
                continue  # Then the value is an output that nobody reads, or the step has failed over it.
    return found


def _store_again(state: RunState, stored: list[dict[str, Any]], places: Places) -> None:
    from bionodulo.execution.cache import CacheStore

    known = state.run_metadata.setdefault("cache_control_keys", [])
    for entry in stored:
        folder = Path(state.executor.cache.cache_dir, entry["folder"])
        name = f"{folder}|{entry['key']}"
        if name in known:
            continue
        folder.mkdir(parents=True, exist_ok=True)
        cache = CacheStore(folder)
        try:
            cache.write_marker(entry["key"], outputs=places.read(entry["outputs"]), params=places.read(entry["params"]))
        finally:
            cache.close()
        known.append(name)


def _default_of(pairs: list[Any]) -> Any:
    kind, held = pairs
    return defaultdict(_MADE_BY[kind], held)


_MADE_BY: dict[str, Any] = {kind.__name__: kind for kind in (list, dict, set, int, float, str)}
# JSON has lists and names of text only; the other forms a step may hand on are marked.
_FORMS: dict[str, Callable[[list[Any]], Any]] = {
    "$tuple": tuple, "$set": set, "$pairs": dict, "$text": lambda texts: texts[0],
    "$counter": lambda pairs: Counter(dict(pairs)), "$ordered": OrderedDict, "$default": _default_of,
    "$not stored": lambda _kind: None,
}


class _NoForm(TypeError):
    """The kind of a value that cannot be written down."""


def _listed(value: Any) -> Any:
    """*value* in the forms of JSON, so that :meth:`Places.read` gives the same value back."""
    if value is None or isinstance(value, (bool, int, float, str)) and type(value).__module__ == "builtins":
        return value
    if isinstance(value, str):
        return str.__str__(value)
    if isinstance(value, os.PathLike):
        return os.fsdecode(os.fspath(value))
    if isinstance(value, dict):
        pairs = [[_listed(key), _listed(item)] for key, item in value.items()]
        made_by = getattr(getattr(value, "default_factory", None), "__name__", "")
        if isinstance(value, defaultdict) and _MADE_BY.get(made_by) is value.default_factory:
            return {"$default": [made_by, pairs]}
        if isinstance(value, (Counter, OrderedDict)):
            return {"$counter" if isinstance(value, Counter) else "$ordered": pairs}
        if all(isinstance(key, str) for key in value) and not (len(value) == 1 and next(iter(value)) in _FORMS):
            return {str(key): item for key, item in pairs}
        return {"$pairs": pairs}
    if isinstance(value, list):
        return [_listed(item) for item in value]
    if isinstance(value, tuple):
        return {"$tuple": [_listed(item) for item in value]}
    if isinstance(value, (set, frozenset)):
        return {"$set": [_listed(item) for item in sorted(value, key=repr)]}
    as_python = getattr(value, "tolist", None)  # numbers and arrays of numpy
    if callable(as_python):
        return _listed(as_python())
    raise _NoForm(type(value).__name__)


class Places:
    """The paths of the pipeline: what a step sees as an absolute path, and how it is stored.

    A folder may be a link to another place, and a step may have followed it,
    so the place it leads to is known as well.
    """

    def __init__(
        self, folder: Path, results: Path, steps: Iterable[str], files: Iterable[str]
    ) -> None:
        self.folder = folder
        self.results = results
        known: dict[str, str] = {str(folder): "", str(results): "results"}
        for name in files:
            known[os.path.realpath(folder / name)] = name
        for step in steps:
            known[os.path.realpath(results / step)] = f"results/{step}"
        for place, name in list(known.items()):
            known.setdefault(os.path.realpath(place), name)
        self._known = {self._folded(place): name for place, name in known.items()}
        places = sorted(self._known, key=len, reverse=True)
        # In a JSON text a backslash is written twice.
        spelled = "|".join(r"(?:/|\\{1,2})".join(map(re.escape, re.split(r"[\\/]", place))) for place in places)
        self._place_re = re.compile(
            r"(?:(?<![\w.\\/-])|(?<=file://)|(?<=file:///)"
            # Glued to the letter of an option: -L/folder.
            r"|(?<=\A-[A-Za-z])|(?<=[\s\"'=,;]-[A-Za-z]))"
            rf"(?:{spelled})(?=[\\/\s\"',;:|&<>()\[\]{{}}]|\Z)",
            re.IGNORECASE if os.name == "nt" else 0,
        )

    @staticmethod
    def _folded(place: str) -> str:
        return os.path.normcase(place).replace("\\", "/")

    def _name_of(self, place: str) -> str:
        return self._known[self._folded(place.replace("\\\\", "\\") if os.name == "nt" else place)]

    def name_in_pipeline(self, text: str) -> str | None:
        """The path of *text* from the pipeline's folder when it is one absolute path in there, else None."""
        found = list(self._place_re.finditer(text)) if "\n" not in text else []
        if len(found) != 1 or found[0].start() != 0:
            return None
        rest = text[found[0].end():]
        if rest and rest[0] not in "\\/":
            return None
        if os.name == "nt":
            rest = rest.replace("\\", "/")
        return f"{self._name_of(found[0].group())}{rest}".lstrip("/")

    def travels(self, name: str) -> bool:
        """Whether the path *name* is in ``results/`` or one of the person's files."""
        return any(name == known or name.startswith(f"{known}/") for known in self._known.values() if known)

    def with_paths_changed(self, text: str, change: Callable[[str], str]) -> str:
        """*text* with each path of the pipeline in it, to the next blank, quote or bracket, as *change* makes it."""
        pieces, end = [], 0
        for found in self._place_re.finditer(text):
            if found.start() < end:
                continue
            quote = text[found.start() - 1: found.start()]
            behind = re.compile(rf"[^{quote}\r\n]*(?={quote})" if quote in ('"', "'") and quote else r"[^\s\"',;|&<>()\[\]{}]*")
            rest = behind.match(text, found.end())
            path = text[found.start(): rest.end() if rest else found.end()].rstrip(".:!?")
            pieces += [text[end: found.start()], change(path)]
            end = found.start() + len(path)
        return "".join([*pieces, text[end:]])

    def stored(self, value: Any) -> Any:
        """*value*, in the forms of JSON, without an absolute path of this computer."""
        if isinstance(value, str):
            name = self.name_in_pipeline(value)
            if name is not None:
                return f"./{name}"
            if value.startswith("./"):
                return {"$text": [value]}
            return self._place_re.sub(lambda found: f"{FOLDER}/{self._name_of(found.group())}".rstrip("/"), value)
        if isinstance(value, dict):
            pairs = [[self.stored(key), self.stored(item)] for key, item in value.items()]
            if all(key == new for key, (new, _item) in zip(value, pairs)):
                return dict(pairs)
            return {"$pairs": pairs}  # Only there a path in the place of a name is read as one.
        return [self.stored(item) for item in value] if isinstance(value, list) else value

    def read(self, value: Any) -> Any:
        """What :meth:`stored` was given, with the paths as they are here."""
        if isinstance(value, str):
            if value.startswith("./"):
                name = value[2:]
                below = name == "results" or name.startswith("results/")
                place = self.results if below else self.folder
                rest = name[len("results"):].lstrip("/") if below else name
                return str(place) + (os.sep + rest.replace("/", os.sep) if rest else "")
            return value.replace(f"{FOLDER}/results", self.results.as_posix()).replace(FOLDER, self.folder.as_posix())
        if isinstance(value, dict):
            if len(value) == 1 and (form := next(iter(value))) in _FORMS:
                items = value[form]
                return _FORMS[form](items if form == "$text" else [self.read(item) for item in items])
            return {key: self.read(item) for key, item in value.items()}
        return [self.read(item) for item in value] if isinstance(value, list) else value


class _Bring:
    """Gives a text with each path in it that the next step would not find replaced by that of a copy in the step's folder.

    Only ``results/`` and the person's files travel with the pipeline. A step
    that starts a run of its own leaves the files of that in ``runs/``, and
    code of a person may put one in the folder for temporary files.
    """

    def __init__(self, folder: Path, step_id: str, places: Places, scratch: Path) -> None:
        self._folder, self._step_id, self._places = folder, step_id, places
        self._temporary = tuple(
            os.path.normcase(place) + os.sep for place in (tempfile.gettempdir(), os.path.realpath(tempfile.gettempdir()))
        )
        self._scratch = os.path.normcase(scratch) + os.sep
        self._copies: dict[str, str] = {}

    def __call__(self, text: str) -> str:
        whole = self._copy_of(text)
        if whole is not None:
            return whole
        if text.lstrip()[:1] in ("{", "["):
            try:
                held = json.loads(text)
            except (ValueError, RecursionError):
                held = None
            if held is not None:
                return self._in_json(text, held)
        return self._places.with_paths_changed(text, lambda path: self._copy_of(path) or path)

    def _in_json(self, text: str, held: Any) -> str:
        """*text*, which reads as *held*, in the spacing it has."""
        changed: dict[str, str] = {}

        def note(path: str) -> str:
            new = self._copy_of(path)
            if new is not None:
                for ascii_only in (True, False):
                    changed[json.dumps(path, ensure_ascii=ascii_only)] = json.dumps(new, ensure_ascii=ascii_only)
            return path

        in_every_text(held, note, keys=True)
        for old, new in changed.items():
            text = text.replace(old, new)
        return text

    def _copy_of(self, path: str) -> str | None:
        """Where the copy of *path* is, None when it is no path or needs none."""
        if "\n" in path or len(path) > 4096:
            return None
        name = self._places.name_in_pipeline(path)
        own = f"results/{self._step_id}"
        if name is None:
            place = os.path.normcase(os.path.normpath(path))
            if not os.path.isabs(path) or not place.startswith(self._temporary) or place.startswith(self._scratch):
                return None
        elif name and name.rstrip("/") != own and self._places.travels(name):
            return None
        if name == "" or not os.path.exists(path):
            return None
        if path not in self._copies:
            self._copies[path] = str(self._copied(path, (name or "").rstrip("/"), own))
        return self._copies[path]

    def _copied(self, path: str, name: str, own: str) -> Path:
        run = re.match(r"runs/([^/]+)/(.+)", name)
        if run:
            # A run goes along as a whole, with what lies beside the file that is named.
            kept = self._folder / "runs" / run[1]
            if not kept.exists():
                shutil.copytree(self._places.folder / "runs" / run[1], kept, copy_function=_copy)
            return kept / run[2]
        number, target = 1, self._folder / "brought" / Path(path).name
        while target.exists():
            number += 1
            target = self._folder / "brought" / str(number) / Path(path).name
        if name == own:
            # The whole folder of the step is handed on. Its copy is without the record.
            held = list(self._folder.iterdir())
            target.mkdir(parents=True)
            for entry in held:
                shutil.copytree(entry, target / entry.name, copy_function=_copy) if entry.is_dir() else _copy(entry, target / entry.name)
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        if os.path.isdir(path):
            shutil.copytree(path, target, copy_function=_copy)
        else:
            _copy(path, target)
        return target


def _copy(source: str | Path, target: str | Path) -> None:
    """Another name for the same file where the disk can do that, else a copy."""
    source = os.path.realpath(source)
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def _without_links_out(folder: Path) -> None:
    """Put the file itself in place of each link that leads out of *folder*: it leads nowhere once that is moved."""
    root = os.path.realpath(folder)
    for place, folders, files in os.walk(folder):
        for name in [*folders, *files]:
            link = os.path.join(place, name)
            if not os.path.islink(link):
                continue
            target = os.path.realpath(link)
            if not os.path.exists(target):
                continue
            os.unlink(link)
            if target.startswith(root + os.sep):
                os.symlink(os.path.relpath(target, os.path.realpath(place)), link)
            elif os.path.isdir(target):
                shutil.copytree(target, link)
            else:
                _copy(target, link)


if __name__ == "__main__":
    raise SystemExit(main())
