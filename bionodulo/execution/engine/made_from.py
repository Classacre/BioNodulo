"""What the result of a step was made from, as one key that travels with the result to the steps that read it.

A step is replayed from the cache while its key is the same, and that key holds
the content of its inputs. Of a large file or folder only samples are read, so
the key also holds the keys of the steps before: whatever changes there changes
it too. That chain must not end at a step without a result of its own in the
cache. Every step therefore hands a key on to the steps that read it:

* a step with a stored result, its cache key, and which making of it counts
  (:meth:`~bionodulo.execution.cache.CacheStore.key_for_readers`);
* a bypassed step, and one whose class names in ``PASSES_ON`` the outputs that
  are the value of an input, the key of what feeds that input;
* a subgraph, for each output port the key of the inner step behind it;
* a loop or try/catch node, a digest of its own inputs and of every step of
  every pass that counts;
* a step that always runs, a step in a body, and a step whose own key nobody
  can make, what it was made from (:func:`made_from_key`);
* a step that always runs and reads from no other step, such as an input step,
  none: what it hands on is known by its content alone. Only when a person had
  it run again it hands on a key of its settings (:func:`source_key`), which
  says which making it is and nothing about the value (:func:`says_it_all`).

A step that a person had run again adds to a key of its own which making this
is, because the change behind the request may be one that no key sees.

What comes into a Sub-Workflow is written into the text of the steps of its
workflow (:class:`FilledIn`), and those steps take the key of it into their own.

A key is one text, or a mapping by output port where the ports differ.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bionodulo.core.files_read import is_there
from bionodulo.execution.cache import CacheStore, Fingerprints, place_of
from bionodulo.execution.engine.inputs import files_read_besides, values_read_for_key
from bionodulo.execution.engine.node_policy import (
    cache_hash_mode,
    cache_version,
    overrides_is_changed,
    without_run_plumbing,
    without_unchanged_additions,
    without_unnamed_packages,
)

if TYPE_CHECKING:
    from bionodulo.execution.executor import WorkflowExecutor

HandedOn = str | dict[str, str | None] | None

# What stands in a record of files read for a folder or file that only has to be
# there, and for a step nobody can say of what it read.
ONLY_THERE = "there"
NOBODY_KNOWS = "?"

# What stands for a text that names a place in the folder of a run, which is another one every time.
MADE_IN_A_RUN = "<made in a run>"

# In front of a key that does not stand for the value it comes with.
_BESIDE_THE_VALUE = "beside the value:"


def digest(kind: str, *parts: Any) -> str:
    """One key for *parts*, which hold nothing but what JSON can."""
    text = json.dumps([kind, *parts], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def key_behind(handed_on: Mapping[str, HandedOn], source: str, port: str | None) -> str | None:
    """The key step *source* hands on with its output *port*, or None when it hands on none."""
    key = handed_on.get(source)
    return key.get(str(port)) if isinstance(key, dict) else key


def says_it_all(key: str | None) -> bool:
    """Whether a value with *key* is another one only when the key is.

    Otherwise the step that reads it has to count the value as well: one
    without a key, or one that was only partly made from what the key says.
    """
    return key is not None and not key.startswith(_BESIDE_THE_VALUE)


def beside_the_value(key: str) -> str:
    """*key* as one that does not say it all."""
    return key if key.startswith(_BESIDE_THE_VALUE) else _BESIDE_THE_VALUE + key


def together(keys: Sequence[str | None]) -> str | None:
    """One key for everything that is linked into one input; None when nothing there has a key."""
    if len(keys) == 1:
        return keys[0]
    if all(key is None for key in keys):
        return None
    key = digest("together", list(keys))
    return key if all(says_it_all(one) for one in keys) else beside_the_value(key)


def passes_on(node_class: Any) -> dict[str, str]:
    """The outputs of *node_class* that are the value of one of its inputs, unchanged, each with that input."""
    declared = getattr(node_class, "PASSES_ON", None)
    return dict(declared) if isinstance(declared, dict) else {}


def saves_checkpoint(node_class: Any) -> bool:
    """Whether a run can go on from what a step of *node_class* saves."""
    return bool(getattr(node_class, "SAVES_CHECKPOINT", False))


def starts_a_run(node_class: Any) -> bool:
    """Whether a step of *node_class* runs another workflow as a run of its own, as Sub-Workflow does."""
    return bool(getattr(node_class, "STARTS_A_RUN", False))


@dataclass(frozen=True)
class FilledIn:
    """What a Sub-Workflow step wrote into the workflow it runs, in place of the ``{{name}}`` there.

    *key* is that of what came into the step, and *steps* the ids of those
    whose text holds something of it, at any level of the workflow. A step
    reads such a value as if it had been typed there, so nothing else tells it
    that the value was made from something else this time.
    """

    key: str | None = None
    steps: frozenset[str] = frozenset()

    def key_for(self, node_id: str) -> str | None:
        """The key of what was written into step *node_id*, None when nothing was. The text around it is not in it."""
        return beside_the_value(self.key) if self.key is not None and node_id in self.steps else None


def source_key(node_type: str, params: Mapping[str, Any]) -> str:
    """What stands for an always-run step without a link, such as an input step, once a person had it run again.

    It holds no version of the step: with another one, results made before
    that request would be found again.
    """
    return beside_the_value(digest("source", node_type, plain(params)))


def texts_in(value: Any) -> Iterator[str]:
    """Every text *value* holds, at any depth."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from texts_in(item)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            yield from texts_in(item)


def plain(value: Any) -> Any:
    """*value* as JSON can hold it. The steps of a body may hand each other any object: its type stands for it."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((plain(item) for item in value), key=repr)
    return f"<{type(value).__name__}>"


def _without_file_names(value: Any) -> Any:
    """*value* with a word in place of every path of a file or folder that is there."""
    if isinstance(value, str):
        return "<file>" if is_there(value) else value
    if isinstance(value, dict):
        return {key: _without_file_names(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_without_file_names(item) for item in value]
    return value


class FilesRead:
    """The files that one step of a run's own graph read, with the steps inside it, and what each of them held.

    A file that a step of a run made and handed on is left out: it is no input
    of the run, and it is made again when what it was made from has changed.
    *also* notes the same files: it belongs to the Sub-Workflow step whose run
    this one is.

    *called* holds beside them the key of each of these steps, with what its
    result was called for its readers then: it is called something else once a
    person had it made again.
    """

    def __init__(self, workspace_dir: Path, also: FilesRead | None = None) -> None:
        self._runs = os.path.join(_comparable(workspace_dir / "runs"), "")
        self._also = also
        self.found: dict[str, list[str]] = {}
        self.called: dict[str, str] = {}

    def made_in_a_run(self, path: str) -> bool:
        """Whether *path* lies in the folder of a run."""
        return os.path.join(_comparable(path), "").startswith(self._runs)

    def without_runs(self, value: Any) -> Any:
        """*value*, as :func:`plain` gives it, with one word in place of every text that names a place in a run."""
        if isinstance(value, str):
            # A list written as JSON doubles the backslashes of a path.
            inside = self._runs in os.path.normcase(value).replace("\\\\", "\\")
            return MADE_IN_A_RUN if inside or (len(value) < 4096 and self.made_in_a_run(place_of(value))) else value
        if isinstance(value, dict):
            return {key: self.without_runs(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.without_runs(item) for item in value]
        return value

    def note(self, seen: Fingerprints, by: str, handed_on: Iterable[str] = ()) -> None:
        """Note the files of *seen*, which step *by* reads. *handed_on* are the texts that came to it through links."""
        linked = {text for text in handed_on if "/" in text or os.sep in text}
        for path, fingerprint in list(seen.items()):
            if fingerprint is None:
                continue
            place = place_of(path)
            # A path inside a longer text, or that of a file beside another one, is not a text of its own.
            if self.made_in_a_run(place) and (path in linked or any(text in path or path in text for text in linked)):
                continue
            self._add(place, fingerprint, by)

    def note_value(self, value: Any, mode: str, by: str) -> None:
        """Note the files that *value*, which step *by* saves, names, wherever they are.

        A folder has only to be there: a later step may have added to it.
        """
        for text in dict.fromkeys(texts_in(value)):
            if not is_there(text):
                continue
            seen = Fingerprints()
            place = place_of(text)
            if os.path.isfile(place):
                _fingerprints([text], mode, seen)
            self._add(place, seen.get(text) or ONLY_THERE, by)

    def note_unknown(self, by: str) -> None:
        """Note that nobody can say what step *by* read."""
        self._add(by, NOBODY_KNOWS, by)

    def note_called(self, key: str, name: str) -> None:
        """Note that readers know the result of *key* as *name* (:meth:`~bionodulo.execution.cache.CacheStore.key_for_readers`)."""
        self.called[key] = name
        if self._also is not None:
            self._also.note_called(key, name)

    def _add(self, place: str, held: str, by: str) -> None:
        self.found[place] = [held, by]
        if self._also is not None:
            self._also._add(place, held, by)


def _comparable(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def _fingerprints(paths: Sequence[str], mode: str, seen: Fingerprints) -> list[str]:
    """The fingerprint of each of *paths* that is a file or folder, in their order."""
    return list(CacheStore.fingerprint_inputs({"read": list(paths)}, mode, seen=seen).values())


def _key_of_values(
    executor: WorkflowExecutor, node_type: str, node_class: Any, values: dict[str, Any], seen: Fingerprints
) -> str:
    """What :func:`~bionodulo.execution.engine.node_policy.node_cache_key` makes of *values* alone.

    A value that names a file which is not there counts by its text here: the
    step runs in any case, and only the steps behind it ask for this key.
    """
    values = without_run_plumbing(
        node_class, without_unchanged_additions(node_class, without_unnamed_packages(node_class, values))
    )
    read = values_read_for_key(executor.workspace_dir, node_type, node_class, values)
    read = values if read is None else read
    return executor.cache.compute_key(
        node_type=node_type,
        params=plain(values),
        inputs={},
        read_params=plain(read),
        also_read=_read_besides(node_class, read),
        upstream_keys={},
        tool_version=cache_version(node_class),
        hash_mode=cache_hash_mode(executor.settings),
        node_class=node_class,
        seen=seen,
    )


def _read_besides(node_class: Any, values: dict[str, Any]) -> list[str]:
    try:
        return files_read_besides(node_class, values)
    except Exception:  # noqa: BLE001 - asked with a part of a step's values, which a class need not expect
        return []


def own_word_on_change(
    executor: WorkflowExecutor, node_type: str, node_class: Any, values: dict[str, Any]
) -> str | None:
    """What a class with its own ``IS_CHANGED`` says about *values*; None for any other class, and when it adds nothing.

    It is asked as for the key of a stored result
    (:func:`~bionodulo.execution.engine.node_policy.node_cache_key`): about
    everything the step is given, also what is empty, with each file where the
    step will open it. NaN means "always another one", so it is a new word
    each time.
    """
    if not overrides_is_changed(node_class):
        return None
    try:
        asked = {**values, **(values_read_for_key(executor.workspace_dir, node_type, node_class, values) or {})}
        word = node_class.IS_CHANGED({name: value for name, value in asked.items() if not name.startswith("_")})
        if word is None:
            return None
        return uuid.uuid4().hex if isinstance(word, float) and math.isnan(word) else str(word)
    except Exception:  # noqa: BLE001 - it says nothing then; the step itself runs all the same
        return "?"


def _word_on_change(
    executor: WorkflowExecutor, node_type: str, node_class: Any, params: dict[str, Any], files: FilesRead
) -> str | None:
    """What :func:`own_word_on_change` adds to a key that already holds what came through links.

    Most classes put every value into their word, and the path of a file that a
    run made is another one every time. So the class is asked about the values
    as they are, but for the places in a run. It has to see every setting,
    typed or linked: a random mode with a seed is a fixed draw, and without
    one it is a new draw each time. A class that then has nothing to add, or
    cannot answer, may have to look into the files: it is asked with their
    real paths.
    """
    if not overrides_is_changed(node_class):
        return None
    elsewhere = {name: files.without_runs(plain(value)) for name, value in params.items()}
    word = own_word_on_change(executor, node_type, node_class, elsewhere)
    return own_word_on_change(executor, node_type, node_class, params) if word in (None, "?") else word


def made_from_key(
    executor: WorkflowExecutor,
    *,
    node_type: str,
    node_class: Any,
    params: dict[str, Any],
    linked: Mapping[str, bool],
    upstream_keys: Mapping[str, str | None],
    hidden: Mapping[str, str],
    by: str,
    runs_others: bool = False,
    settled: dict[str, str] | None = None,
    reads: FilesRead | None = None,
) -> str:
    """What a step without a stored result of its own hands on: a key of everything its result was made from.

    *params* are all the values it runs on. *linked* names those that came
    through a link, each with whether the keys of the links into it say it all. Then
    *upstream_keys* say what the value is, and the value itself is left out: a
    text may hold the folder of the run, which is another one every time. Only
    the files it names that no run made are read for their content. *hidden*
    says what a loop hands the step beside its links. A class with its own
    ``IS_CHANGED`` is asked about all values without the places in a run, for
    the same reason (:func:`_word_on_change`).

    For a control node (*runs_others*) a file in a list counts as a name only,
    because the steps that read it are part of its key themselves. A single
    path it opens itself: a loop takes the lines of the file as its items. In a
    loop the part that is the same in every pass is worked out once and kept
    in *settled*. The files are noted in *reads*. This reads files, so
    callers run it in a worker thread.
    """
    own = {name: value for name, value in params.items() if name not in linked and name not in hidden}
    part = settled.get(by) if settled is not None else None
    if part is None:
        seen = Fingerprints()
        part = _key_of_values(executor, node_type, node_class, own, seen)
        if reads is not None:
            reads.note(seen, by)
        if settled is not None:
            settled[by] = part
    values = {name: params[name] for name in linked if name in params}
    unknown = {name: plain(value) for name, value in values.items() if not linked[name]}
    unknown_key: str | None = None
    if runs_others:
        unknown_key = digest("values", _without_file_names(unknown)) if unknown else None
        unknown = {}
    files = reads if reads is not None else FilesRead(executor.workspace_dir)
    seen = Fingerprints()
    outside: list[str] = []
    if values:
        if unknown:
            unknown_key = _key_of_values(executor, node_type, node_class, unknown, seen)
        if runs_others:
            texts = [value for value in values.values() if isinstance(value, str)]
        else:
            read = values_read_for_key(executor.workspace_dir, node_type, node_class, params) or params
            texts = [text for name, value in values.items() if linked[name] for text in texts_in(read.get(name, value))]
            beside_own = set(_read_besides(node_class, {name: read.get(name) for name in own}))
            texts += [path for path in _read_besides(node_class, read) if path not in beside_own]
        outside = _fingerprints(
            [text for text in dict.fromkeys(texts) if text and len(text) < 4096 and not files.made_in_a_run(place_of(text))],
            cache_hash_mode(executor.settings),
            seen,
        )
        if reads is not None:
            reads.note(seen, by, texts_in(list(values.values())))
    return digest(
        "step",
        part,
        {label: key for label, key in upstream_keys.items() if key is not None},
        dict(hidden),
        unknown_key,
        outside,
        _word_on_change(executor, node_type, node_class, params, files),
    )
