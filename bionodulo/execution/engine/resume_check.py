"""Whether a checkpoint still holds what the steps before it would give now.

A run that goes on from a checkpoint leaves out the steps before it, so nobody
notices when one of them would give something else: a file it reads was
corrected, a setting was changed, the app brought a new version of it, or its
tool comes from another place. An ordinary run sees all of that in the key of
the step. A loop has no key that could be looked up, so the checkpoint keeps
what those keys are made of: the definition of every step at every level, and
the content of every file from outside the run that was read on the way.

A person can also ask for new results without any change that shows: force a
step, switch the cache off for a run, or empty the store. So the checkpoint
keeps as well what the result of each step was called then, and which emptying
of the store was the last one when its run began: a value in it can be older
than one that came later. The app takes no checkpoint from before such a
request. A person who chooses one gets it, with a warning.

The definitions are worked out from the workflow alone. A value that travels
along a link needs no word of its own: it follows from the steps before it.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import logging
import os
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from bionodulo.core.paths import plain_name_problem
from bionodulo.execution.cache import fingerprint_now, place_of
from bionodulo.execution.engine.env_prefix import WorkflowEnv, environment_identity, uses_environment
from bionodulo.execution.engine.inputs import resolve_inputs, with_defaults
from bionodulo.execution.engine.made_from import (
    NOBODY_KNOWS,
    ONLY_THERE,
    digest,
    own_word_on_change,
    passes_on,
    plain,
    saves_checkpoint,
    texts_in,
)
from bionodulo.execution.engine.node_policy import (
    cache_hash_mode,
    cache_version,
    node_class_for,
    without_run_plumbing,
    without_unchanged_additions,
    without_unnamed_packages,
)
from bionodulo.execution.engine.plan import (
    ExecutionPlan,
    PlanError,
    ResumeState,
    build_execution_plan,
    executed_when_resumed,
    workflow_nodes,
)
from bionodulo.execution.engine.subgraph import inner_run_parameters, is_subgraph_node, subgraph_seed
from bionodulo.nodes.packed_files import Reading, look_into, packed_files_in, reading_for
from bionodulo.workflow.graph import edge_source, edge_source_port, edge_target, edge_target_port, listed_edges, reachable
from bionodulo.workflow.ui_nodes import is_ui_only, node_flag

if TYPE_CHECKING:
    from bionodulo.execution.engine.run_state import RunState
    from bionodulo.execution.executor import WorkflowExecutor

logger = logging.getLogger(__name__)

# Where a run says it in run_metadata.json, and a checkpoint in its file.
MADE_FROM = "made_from"
# In that record: by step of the run's own graph, the keys of FilesRead.called.
CALLED = "called"

_FROM_THE_CACHE = "Every step that is still the same is taken from the cache."
_WITHOUT_A_RECORD = "it does not say what it was made from, like every checkpoint of an older version"


def _definitions(
    executor: WorkflowExecutor,
    nodes: Iterable[dict[str, Any]],
    edges: list[dict[str, Any]],
    parameters: dict[str, Any],
    workflow_env: WorkflowEnv | None,
    prefix: str = "",
) -> Iterator[tuple[str, list[str]]]:
    """Each step of a workflow and of the subgraphs in it, by its place, with its definition and where its tool is from.

    The second is empty for a tool of the system PATH, as
    :func:`~bionodulo.execution.engine.env_prefix.result_cache_keys` tells
    the two apart.
    """
    into: dict[str, list[list[str]]] = {}
    for edge in edges:
        into.setdefault(edge_target(edge), []).append(
            [edge_source(edge), str(edge_source_port(edge)), str(edge_target_port(edge))]
        )
    for node in nodes:
        node_id = str(node["id"])
        node_class = node_class_for(executor.registry, node)
        given = resolve_inputs(executor.registry, node_id, node, {}, {}, parameters)
        # The value under a link counts too: the step falls back on it when the link carries nothing.
        values = {
            name: value
            for name, value in with_defaults(node, given, node_class, parameters).items()
            if not name.startswith("_")
        }
        inner = values.pop("workflow", None) if is_subgraph_node(node) else None
        # A class is asked about everything the step is given: an empty input may mean something to it.
        asked = values
        for without in (without_unnamed_packages, without_unchanged_additions, without_run_plumbing):
            values = without(node_class, values)
        if saves_checkpoint(node_class):
            # What it is called and how it is written changes nothing in what it saves.
            asked = values = {name: value for name, value in values.items() if name in passes_on(node_class).values()}
        node_type = str(node.get("type", "unknown"))
        word = own_word_on_change(executor, node_type, node_class, asked)
        if word != own_word_on_change(executor, node_type, node_class, asked):
            # A random seed, drawn anew at every call. The draw that was saved is as good as any.
            word = "?"
        identity = environment_identity(executor.registry, node, workflow_env)
        yield prefix + node_id, [
            digest(
                "definition",
                getattr(node_class, "NODE_ID", "") or str(node.get("type", "")),
                cache_version(node_class),
                plain(values),
                sorted(into.get(node_id, [])),
                [flag for flag in ("muted", "bypassed") if node_flag(node, flag)],
                word,
            ),
            "" if identity is None else digest("tool", identity),
        ]
        if isinstance(inner, dict):
            yield from _definitions(
                executor,
                [
                    step for step in workflow_nodes(inner)
                    if isinstance(step, dict) and step.get("id") is not None and not is_ui_only(step.get("type"))
                ],
                listed_edges(inner),
                inner_run_parameters(subgraph_seed(parameters, node_id)),
                workflow_env,
                f"{prefix}{node_id}/",
            )


def _steps_of(executor: WorkflowExecutor, plan: ExecutionPlan) -> dict[str, list[str]]:
    return dict(
        _definitions(executor, plan.all_nodes.values(), plan.edges, plan.workflow_parameters, plan.workflow_env)
    )


def what_was_read(state: RunState) -> dict[str, Any]:
    """The files that the steps of *state* have read so far, and what their results are called."""
    # Copied at once: a step beside this one may add to it from another thread.
    noted = list((state.files_read or {}).items())
    return {
        "read": {step: files.found.copy() for step, files in noted},
        CALLED: {step: files.called.copy() for step, files in noted},
    }


def record_of(state: RunState, node_id: str) -> dict[str, Any]:
    """What the steps that have finished in *state* were made from, for a checkpoint of *node_id*, and what it hands on.

    Empty when that cannot be said: a run does not fail over its own record.
    """
    try:
        steps = _steps_of(state.executor, state.plan)
    except Exception:
        logger.warning("Could not note what the steps of run %s were made from", state.run_id, exc_info=True)
        return {}
    return {
        "hash_mode": cache_hash_mode(state.executor.settings),
        "tools": "environment" if uses_environment(state.plan.workflow_env) else "path",
        "steps": steps,
        **what_was_read(state),
        "cleared": state.cleared,
        "hands_on": state.node_cache_keys.get(node_id),
    }


@dataclass
class _Now:
    """The present state of the steps a checkpoint leaves out, asked for as far as it is needed."""

    executor: WorkflowExecutor
    plan: ExecutionPlan
    steps: dict[str, list[str]] = field(default_factory=dict)
    # A file many steps read is read once.
    files: dict[tuple[str, str], str | None] = field(default_factory=dict)
    # On whose behalf packed files are read to their end; a dry run reads none.
    reading: Reading | None = None

    def difference(self, record: Any, wanted: set[str]) -> str | None:
        """What is not as *record* says for the steps *wanted* of the run's own graph, as the middle of a sentence."""
        if not isinstance(record, dict) or not isinstance(record.get("steps"), dict) or not isinstance(record.get("read"), dict):
            return _WITHOUT_A_RECORD
        steps, read = record["steps"], record["read"]
        self.steps = self.steps or _steps_of(self.executor, self.plan)
        for place, now in self.steps.items():
            if wanted.isdisjoint(self._run_by(place.split("/", 1)[0])):
                continue
            before = steps.get(place)
            if not isinstance(before, list) or len(before) != 2:
                return f"step '{place}' was not there then"
            if before[0] != now[0]:
                return f"step '{place}' has other settings or links than then, or a new version"
            if self._other_tool(record.get("tools"), before[1], now[1]):
                return f"the tool of step '{place}' comes from another place than then"
        held: dict[str, Any] = {}
        for step in self.plan.order:
            if step not in wanted:
                continue
            files = read.get(step)
            if not isinstance(files, dict):
                if node_flag(self.plan.nodes[step], "muted") or node_flag(self.plan.nodes[step], "bypassed"):
                    continue
                return f"it does not say what step '{step}' read"
            only_named = self._only_named(step)
            for path, noted in files.items():
                changed = self._changed(path, noted, str(record.get("hash_mode") or "fast"))
                if changed:
                    return changed
                if path not in only_named:
                    held.setdefault(path, noted[1])
        return self._broken(held)

    def asked_anew(self, record: dict[str, Any], wanted: set[str]) -> str | None:
        """How a person has asked since *record* for new results of the steps *wanted*, as the middle of a sentence."""
        cache = self.executor.cache
        if record.get("cleared") != cache.last_cleared():
            return "the execution cache was cleared since then"
        called = record.get(CALLED)
        for step, names in called.items() if isinstance(called, dict) else ():
            if step in wanted and isinstance(names, dict) and any(cache.key_for_readers(key) != name for key, name in names.items()):
                return f"step '{step}' was run again on request since then"
        return None

    def _only_named(self, node_id: str) -> set[str]:
        """The files that a person typed into an input of step *node_id* whose file it never opens."""
        node = self.plan.nodes[node_id]
        names = getattr(node_class_for(self.executor.registry, node), "FILES_ONLY_NAMED", ())
        if not names:
            return set()
        given = resolve_inputs(self.executor.registry, node_id, node, {}, {}, self.plan.workflow_parameters)
        return {place_of(text) for name in names for text in texts_in(given.get(name)) if text}

    def _broken(self, files: dict[str, Any]) -> str | None:
        """What a packed file among *files*, each with the step that reads it, lacks when it breaks off.

        A value that was made from it before anybody looked holds a part of
        what it should.
        """
        reading = self.reading
        if reading is None:
            return None
        inside = {packed: path for path in files if os.path.isdir(path) for packed in packed_files_in(path)}
        asked = {**inside, **{path: path for path in files if os.path.isfile(path)}}
        # A reading of its own for each checkpoint: it is over when this block is left.
        with reading_for(replace(reading, stopped=lambda: reading.over or reading.stopped())):
            for packed, found in look_into(asked).items():
                if found.broken and not found.unreadable:
                    return f"{packed}, which step '{files[asked[str(packed)]]}' reads, is not complete"
        return None

    def _run_by(self, node_id: str) -> set[str]:
        """The steps of the run's own graph that run *node_id*: itself, and the control node a body belongs to."""
        found = {node_id}
        while node_id in self.plan.owner_of:
            node_id = self.plan.owner_of[node_id]
            found.add(node_id)
        return found

    def _other_tool(self, then: Any, before: str, now: str) -> bool:
        """Whether an ordinary run would not take the result of a tool from there.

        While the environment is not installed a result it made stays good, as
        for :func:`~bionodulo.execution.engine.env_prefix.result_cache_key`.
        """
        if not now and not before:
            return False
        if then == "environment":
            return before != now
        return uses_environment(self.plan.workflow_env)

    def _changed(self, path: str, noted: Any, mode: str) -> str | None:
        if not isinstance(noted, list) or len(noted) != 2:
            return f"it does not say what was in {path}"
        before, step = str(noted[0]), noted[1]
        if before == NOBODY_KNOWS:
            return f"nobody can tell what step '{step}' read"
        if before == ONLY_THERE:
            return None if os.path.exists(path) else f"{path}, which step '{step}' reads, is no longer there"
        if (path, before) not in self.files:
            self.files[(path, before)] = fingerprint_now(path, before, mode)
        now = self.files[(path, before)]
        if now is None:
            return f"{path}, which step '{step}' reads, is no longer there"
        return None if now == before else f"{path}, which step '{step}' reads, has changed"


def _record_of_the_run(executor: WorkflowExecutor, checkpoint: dict[str, Any], record: Any) -> Any:
    """*record* of a checkpoint with what its run noted until it ended, which knows the steps beside the checkpoint too."""
    run_id = str(checkpoint.get("run_id") or "")
    if not isinstance(record, dict) or not run_id or plain_name_problem(run_id) is not None:
        return record
    try:
        path = executor.workspace_dir / "runs" / run_id / "run_metadata.json"
        ended = json.loads(path.read_text(encoding="utf-8")).get(MADE_FROM)
    except (OSError, ValueError, AttributeError):
        return record
    if not isinstance(ended, dict):
        return record
    more = {part: ended[part] for part in ("read", CALLED) if isinstance(ended.get(part), dict)}
    return {**record, **{part: {**steps, **(record.get(part) or {})} for part, steps in more.items()}}


def _named(checkpoint: dict[str, Any], node_id: str) -> str:
    """The checkpoint as a sentence names it."""
    try:
        moment = datetime.datetime.fromtimestamp(float(checkpoint["timestamp"]), datetime.timezone.utc)
    except (KeyError, TypeError, ValueError, OSError, OverflowError):
        return f"the checkpoint of step '{node_id}'"
    return f"the checkpoint of step '{node_id}' from {moment:%Y-%m-%d %H:%M} UTC"


def _note(level: str, message: str) -> dict[str, str]:
    return {"level": level, "message": message}


def _plan_with_a_checkpoint_that_fits(
    executor: WorkflowExecutor,
    workflow: dict[str, Any],
    options: dict[str, Any],
    resolve_env: Callable[[], WorkflowEnv],
    reading: Reading | None,
) -> tuple[ExecutionPlan, list[dict[str, str]]]:
    """:func:`plan_run` for a run that is to go on from a checkpoint. It reads files."""
    base = {name: value for name, value in options.items() if name != "resume_checkpoint"}
    earlier = options.get("resume_earlier")
    whole = build_execution_plan(workflow, base, executor.registry, resolve_env=resolve_env)
    now = _Now(executor, whole, reading=reading)
    notes: list[dict[str, str]] = []

    def resumed(checkpoint: Any) -> tuple[ExecutionPlan, ResumeState]:
        plan = build_execution_plan(
            workflow, {**base, "resume_checkpoint": checkpoint}, executor.registry, resolve_env=resolve_env
        )
        assert plan.resume is not None
        return plan, plan.resume

    if not isinstance(earlier, list):
        # A person chose it. What the steps before it would give now decides.
        plan, resume = resumed(options["resume_checkpoint"])
        name = _named(resume.checkpoint, resume.node_id)
        if not resume.record:
            return plan, [_note(
                "warn",
                f"Goes on from {name}. Nobody can tell whether a file or a setting before it has changed since: "
                f"{_WITHOUT_A_RECORD}.",
            )]
        before = reachable({resume.node_id}, whole.upstream_of)
        different = now.difference(resume.record, before)
        if different is not None:
            raise PlanError(
                f"{name[0].upper()}{name[1:]} no longer fits this workflow: {different}. Run without the checkpoint: "
                "every step that is still the same is taken from the cache."
            )
        asked = now.asked_anew(resume.record, before)
        if asked is not None:
            return plan, [_note(
                "warn",
                f"Goes on from {name}, because it was chosen, although {asked}. It holds the older value: the steps "
                "before it do not run again.",
            )]
        return plan, [_note("info", f"Goes on from {name}. The steps before it do not run again.")]

    for checkpoint in (options["resume_checkpoint"], *earlier):
        try:
            plan, resume = resumed(checkpoint)
        except PlanError:
            continue
        name = _named(resume.checkpoint, resume.node_id)
        # The steps beside it are left out as well, and nobody has said that they may be.
        run_again = executed_when_resumed(resume.node_id, whole.upstream_of, whole.downstream_of)
        left_out = {resume.node_id} | (set(whole.nodes) - run_again)
        record = _record_of_the_run(executor, resume.checkpoint, resume.record)
        different = now.difference(record, left_out) or now.asked_anew(record, left_out)
        if different is None:
            return plan, [*notes, _note("info", f"Goes on from {name}. The steps before it do not run again.")]
        notes.append(_note("warn", f"Does not go on from {name}: {different}."))
    if notes:
        notes.append(_note("info", f"Starts from the beginning. {_FROM_THE_CACHE}"))
    return whole, notes


async def plan_run(
    executor: WorkflowExecutor,
    workflow: dict[str, Any],
    options: dict[str, Any],
    resolve_env: Callable[[], WorkflowEnv],
    reading: Reading | None = None,
) -> tuple[ExecutionPlan, list[dict[str, str]]]:
    """The plan of a run, and what its log says about where it starts.

    ``resume_checkpoint`` in *options* names the checkpoint to go on from. One
    that a person chose is refused with a :class:`PlanError` when the steps
    before it would give something else now: running them again without being
    asked could take days, and handing on the old value would be wrong. With
    ``resume_earlier``, a list of further checkpoints that may be empty, the app
    made the choice (a Retry, a restart). Then the next one is tried, and when
    none fits the run starts from the beginning. ``resume_earlier`` alone says
    that the run has checkpoints, and that none covers what has to run again.

    With *reading* a checkpoint does not fit either when a packed file before
    it breaks off. Raises :class:`~bionodulo.execution.errors.NodeCancelledError`
    when that reading is stopped.
    """
    if not options.get("resume_checkpoint"):
        passed_over = options.get("resume_earlier") is not None
        return build_execution_plan(workflow, options, executor.registry, resolve_env=resolve_env), [
            _note(
                "info",
                "Starts from the beginning: no checkpoint of the run it repeats covers the steps that have to run again. "
                f"{_FROM_THE_CACHE}",
            )
        ] if passed_over else []
    decided: list[WorkflowEnv] = []

    def env_once() -> WorkflowEnv:
        if not decided:
            decided.append(resolve_env())
        return decided[0]

    return await asyncio.to_thread(_plan_with_a_checkpoint_that_fits, executor, workflow, options, env_once, reading)
