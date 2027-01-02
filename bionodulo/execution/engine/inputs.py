"""The values a node runs on: workflow parameters, connections, defaults and file paths."""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import urllib.parse
import urllib.request
from collections.abc import Callable, Collection, Container, Mapping
from pathlib import Path
from typing import Any

from bionodulo.core.credentials import REDACTED, redact_tree
from bionodulo.core.files_read import beside, each_path, is_looked_up, paths_in, text_shapes
from bionodulo.core.older_inputs import held_values, in_two_words, older_inputs, told, under_todays_names
from bionodulo.core.paths import WalkStopped, app_file_check, app_file_holder_check
from bionodulo.execution.cache import directory_input_roles, lies_in_a_step, writes_to_directory
from bionodulo.execution.engine.context import ExecutionContext
from bionodulo.execution.engine.node_policy import declared_input_types, error_output_ports, node_class_for
from bionodulo.execution.errors import NodeCancelledError
from bionodulo.workflow.graph import edge_source, edge_source_port, edge_target_port

logger = logging.getLogger(__name__)

# What an edge delivers when its source has no value for it.
NO_VALUE: Any = object()


def edge_value(edge: Any, node_outputs: dict[str, dict[str, Any]]) -> Any:
    """The value *edge* delivers from the outputs recorded so far, or :data:`NO_VALUE`.

    The source's output of that name, else its ``default`` output. A source
    that recorded no outputs (it failed and the run went on), or that ran
    without returning that output, delivers nothing: the consumer then keeps
    the value it holds itself for that input. This is the one place that
    rule is decided; a source that was muted, bypassed or skipped never gets
    this far, because its consumer is skipped first.
    """
    outputs = node_outputs.get(edge_source(edge))
    if outputs is None:
        return NO_VALUE
    port = edge_source_port(edge)
    if port in outputs:
        return outputs[port]
    if "default" in outputs:
        return outputs["default"]
    return NO_VALUE


def file_parameter_names(node_class: Any) -> set[str]:
    """The inputs of *node_class* that take a file or a folder, so that a relative path is looked for in the workspace.

    One rule for all types: those that name a place (:func:`_names_a_place`),
    except the ones that take a value of any kind. A folder the node writes to
    is left out too: its name is one in the step's own folder.
    """
    declared = declared_input_types(node_class) or {}
    roles = directory_input_roles(str(getattr(node_class, "NODE_ID", "") or ""), node_class)
    return {
        name
        for section in ("required", "optional", "hidden")
        for name, declaration in (declared.get(section) or {}).items()
        if _names_a_place(token := _type_token(declaration))
        and (names := _type_names(token))
        and names.isdisjoint(_ANY_KIND)
        and not (_is_folder_type(token) and writes_to_directory(name, *roles))
    }


def _looked_up_texts(node_class: Any) -> dict[str, str]:
    """Each input whose paths are looked for in the workspace, with the shape its text has (see ``core/files_read.py``)."""
    declared = {name: shape for name, shape in text_shapes(node_class).items() if is_looked_up(shape)}
    return dict.fromkeys(sorted(file_parameter_names(node_class)), "list") | declared


# Types that hand a node a value of any kind. It may be a path, so the check of
# protected files asks about it, but it may as well be a text like "a/b" that
# is compared or passed on: it reaches the node as it was written.
_ANY_KIND: frozenset[str] = frozenset({"ANY", "*", "LIST"})

# Types whose value a node takes as text or a number, never as a place. Any
# other type token counts as a place on purpose: a new type, a custom node's
# own or a misspelt one is asked like a path (fail closed).
_PLAIN_TYPES: frozenset[str] = frozenset(
    {
        "STRING", "INT", "FLOAT", "BOOLEAN", "STRING_LIST", "INT_LIST", "FLOAT_LIST", "BOOLEAN_LIST",
        "TEXT", "CONTEXT", "LOOP_STATE",
    }
)

# A CWL File or Directory names the file inside the folder of its location
# with these fields; they are names, never places of their own.
_CWL_CLASSES = frozenset({"File", "Directory"})
_CWL_NAME_FIELDS = frozenset({"basename", "nameroot", "nameext"})

# What the nodes that take several paths in one text split it on: commas and
# line breaks (the metabolomics nodes), commas (the GATK sidecar lists) and
# semicolons and tabs (lists pasted from a table).
_LIST_SEPARATORS = re.compile(r"[,;\r\n\t]")


def _is_plain_name(value: Any) -> bool:
    """Whether *value* is one name inside a folder: no separator, no drive, not ``.`` or ``..``."""
    return (
        isinstance(value, str)
        and value not in ("", ".", "..")
        and "/" not in value
        and os.sep not in value
        and Path(value).name == value
    )


# What urlsplit drops in front of an address: every character up to the blank.
_CONTROLS_AND_BLANK = "".join(map(chr, range(0x21)))


def _path_readings(rest: str) -> list[str]:
    """What the path parsers of Python make of *rest*, the part of an address after ``file:``."""
    readers: list[tuple[Callable[[str], Any], str]] = [(urllib.request.url2pathname, rest)]
    if rest[:12].lower() == "//localhost/":
        readers.append((urllib.request.url2pathname, rest[11:]))
    from_uri = getattr(Path, "from_uri", None)
    if from_uri is not None:
        readers.append((from_uri, f"file:{rest}"))
    paths: list[str] = []
    for read, given in readers:
        try:
            paths.append(os.fspath(read(given)))
        except (OSError, ValueError):
            continue
    return paths


def _address_paths(text: str) -> list[str]:
    """The paths a ``file:`` address names, read the ways its readers read it.

    The part after ``file:`` as written and unquoted (a reader that strips the
    scheme), the unquoted path of the address and what
    :func:`urllib.request.url2pathname` makes of it (what the input nodes and
    ``pathlib`` open), and with a host other than ``localhost`` the host in
    front: a drive (``file://C:/x``) as that drive, any other as a share or a
    device (``file://server/share``, ``file://%3F/C%3A/x`` for ``\\\\?\\C:\\x``).

    ``urlsplit`` ends the path at ``?`` and ``#``. The parsers that do not are
    read as well: :func:`~urllib.request.url2pathname` of everything after
    ``file:``, the same without ``//localhost`` (older Pythons leave the host
    in front off Windows), and ``Path.from_uri`` where Python has it (3.13).
    The address is read as written and as ``urlsplit`` cleans it, because it
    also finds a scheme behind blanks or control characters and across a tab
    or a line break.
    """
    cleaned = text.strip().lstrip(_CONTROLS_AND_BLANK)
    for dropped_anywhere in "\t\r\n":
        cleaned = cleaned.replace(dropped_anywhere, "")
    paths = [
        path
        for spelled in dict.fromkeys((text, cleaned))
        if spelled[:5].lower() == "file:"
        for path in _spelled_address_paths(spelled)
    ]
    return [path for path in dict.fromkeys(paths) if path]


def _spelled_address_paths(text: str) -> list[str]:
    """The readings :func:`_address_paths` describes, of a *text* that begins with ``file:``."""
    rest = text[5:]
    paths = [rest, urllib.parse.unquote(rest), *_path_readings(rest)]
    try:
        address = urllib.parse.urlsplit(text)
    except ValueError:
        return paths
    path = urllib.parse.unquote(address.path)
    paths.append(path)
    try:
        paths.append(urllib.request.url2pathname(address.path))
    except (OSError, ValueError):
        pass
    host = urllib.parse.unquote(address.netloc)
    if host and host.lower() != "localhost":
        is_drive = len(host) == 2 and host[0].isalpha() and host[1] in ":|"
        paths.append(f"{host[0]}:{path}" if is_drive else f"//{host}{path}")
    return paths


def _urlopen_paths(text: str) -> list[str]:
    """The paths :func:`urllib.request.urlopen` opens for *text*, none for one that is no ``file:`` address to it.

    It takes ``<URL:file:...>``, ``URL:file:...`` and ``<file:...>`` as the
    address inside, and ends the path at the last ``#`` only, where
    ``urlsplit`` ends it at the first. ``URLopener`` (Python up to 3.13)
    unwraps the same way and ends it at none, so the path with the part after
    that ``#`` is given too. The request itself is asked, so that the rules
    are the parser's own.
    """
    try:
        request = urllib.request.Request(text)
    except (OSError, ValueError):
        return []
    if request.type != "file":
        return []
    selectors = [request.selector]
    # An attribute of Request that its type stubs do not list.
    fragment = getattr(request, "fragment", None)
    if fragment:
        selectors.append(f"{request.selector}#{fragment}")
    paths: list[str] = []
    for selector in selectors:
        try:
            paths.append(urllib.request.url2pathname(selector))
        except (OSError, ValueError):
            continue
    return [path for path in paths if path]


def _texts(value: Any, *, split: bool) -> list[str]:
    """Every text *value* holds, at any depth, each once.

    A text is a ``str``, a path object or ``bytes``; lists, tuples, sets,
    mapping keys and mapping values are walked, a text that starts like JSON
    and parses to a list or a mapping is walked as well, and a ``file:``
    address also gives the paths it names. With *split* a text that holds a
    list separator also gives each piece, as the nodes that split such a text
    open them. What ``urlopen`` opens for any of these texts (see
    :func:`_urlopen_paths`) is added last and is not walked itself. Nothing
    is bounded by count, depth or length, because a bound lets a padded value
    through; a container that holds itself is walked once.
    """
    texts: dict[str, None] = {}
    # Kept apart from the texts: a path in there would keep the same text from
    # being walked where it stands on its own, and walking the paths would
    # multiply an address nested in addresses.
    opened: dict[str, None] = {}
    # Each container walked so far, kept alive so that its id is not given to
    # a new one (a parsed JSON text) while the walk goes on.
    walked: dict[int, Any] = {}
    pending: list[Any] = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, Mapping):
            if id(item) in walked:
                continue
            walked[id(item)] = item
            kind = item.get("class")
            cwl = isinstance(kind, str) and kind in _CWL_CLASSES
            for key, field in item.items():
                pending.append(key)
                if not (cwl and key in _CWL_NAME_FIELDS and _is_plain_name(field)):
                    pending.append(field)
            continue
        if isinstance(item, (list, tuple, set, frozenset)):
            if id(item) not in walked:
                walked[id(item)] = item
                pending.extend(item)
            continue
        if isinstance(item, str):
            text = item
        elif isinstance(item, (bytes, os.PathLike)):
            try:
                text = os.fsdecode(os.fspath(item))
            except (TypeError, ValueError):
                continue
        else:
            continue
        if not text or text in texts:
            continue
        texts[text] = None
        if text.lstrip()[:1] in ("[", "{"):
            try:
                parsed = json.loads(text)
            except (ValueError, RecursionError):
                parsed = None
            if isinstance(parsed, (list, dict)):
                pending.append(parsed)
        pending.extend(_address_paths(text))
        opened.update(dict.fromkeys(_urlopen_paths(text)))
        if split and _LIST_SEPARATORS.search(text):
            pending.extend(piece.strip() for piece in _LIST_SEPARATORS.split(text))
    return list(texts | opened)


def _home_expanded(path: Path) -> Path:
    try:
        return path.expanduser()
    except RuntimeError:
        return path


def _type_token(declaration: Any) -> Any:
    return declaration[0] if isinstance(declaration, (list, tuple)) and declaration else declaration


def _type_names(token: Any) -> set[str]:
    """The upper-case names in a type token, several for a tuple, which is a union of types."""
    return {member.upper() for member in (token if isinstance(token, tuple) else (token,)) if isinstance(member, str)}


def _names_a_place(token: Any) -> bool:
    """Whether a declared type token names a place: not a choice list and not a plain type.

    A tuple is a union of types and names a place when a member does; an
    empty one, and a token of any other kind, counts as one.
    """
    if isinstance(token, list):
        return False
    if isinstance(token, tuple):
        return not token or any(_names_a_place(member) for member in token)
    return not isinstance(token, str) or token.upper() not in _PLAIN_TYPES


def _is_folder_type(token: Any) -> bool:
    members = token if isinstance(token, tuple) else (token,)
    return any(isinstance(member, str) and "DIR" in member.upper() for member in members)


def _handed_on(workspace_dir: Path, text: str) -> str:
    """The value :func:`resolve_file_paths` hands a step for *text*; *text* itself where it cannot resolve one."""
    try:
        return resolve_single_path(workspace_dir, text)
    except (OSError, ValueError):
        return text


def step_input_places(
    workspace_dir: Path, node_class: Any, kwargs: dict[str, Any], step_dir: Path, *, node_type: str = "",
) -> list[tuple[str, Path, bool]]:
    """The places a step's inputs name, each with its input and whether its folder is asked about too.

    Every text of every input (see :func:`_texts`) is read the ways its
    readers open it, each also trimmed and with a leading ``~`` expanded: from
    the workspace, as written (an in-process node body opens a relative one
    from the server's working folder) and from *step_dir* (a tool started in
    the step's folder); a file-typed input also as the value
    :func:`resolve_single_path` hands on, and the workflow of a class that
    finds it with ``_resolve_workflow_path`` also from ``<workspace>/workflows``.
    An input that holds a path inside a longer text (``FILES_IN_TEXT``) is
    read the same way at that path, and as the value it is handed on as.
    The caller asks of each place whether it is one of the app's own files.

    The flag says the caller also asks whether the place is a folder that
    holds one. It is set for every path the engine looked up and hands on,
    for the reading the input nodes use (from the workspace) of every input of
    a class with ``SOURCE_KEYS``, and for the readings as written and from the
    step's folder of an input whose type names a place (any type that is not
    plain text, a number or a choice list; a union with such a member; an
    input the class does not declare), unless it is a folder the node writes
    to by the cache's rule. The FILE-only places come first.
    """
    declared = declared_input_types(node_class)
    tokens: dict[str, Any] = {}
    for section in ("required", "optional", "hidden"):
        for name, declaration in ((declared or {}).get(section) or {}).items():
            tokens.setdefault(str(name), _type_token(declaration))
    shapes = _looked_up_texts(node_class)
    reads_sources = bool(getattr(node_class, "SOURCE_KEYS", None))
    finds_workflows = hasattr(node_class, "_resolve_workflow_path")
    written, read = directory_input_roles(node_type, node_class)

    places: dict[tuple[str, Path], bool] = {}
    for name in sorted(kwargs, key=str):
        key = str(name)
        undeclared = key not in tokens
        token = tokens.get(key)
        place_typed = undeclared or _names_a_place(token)
        folder_like = undeclared or _is_folder_type(token)
        place_folder = place_typed and not (folder_like and writes_to_directory(key, written, read))
        workflow = key == "workflow_path" and finds_workflows
        value, shape = kwargs[name], shapes.get(key)
        # Each text, and whether the engine looked it up: the step is handed that one.
        texts = dict.fromkeys(_texts(value, split=reads_sources or place_typed), False)
        if shape:
            texts |= dict.fromkeys(paths_in(value, shape), False)
            handed = each_path(value, shape, lambda text: _handed_on(workspace_dir, text))
            texts = dict.fromkeys((*_texts(handed, split=False), *paths_in(handed, shape)), True) | texts
        for text, looked_up in texts.items():
            for variant in dict.fromkeys((text, text.strip())):
                if not variant:
                    continue
                spellings = [variant]
                if variant.startswith("~"):
                    spellings.append(os.fspath(_home_expanded(Path(variant))))
                for spelled in spellings:
                    given = Path(spelled)
                    readings = [
                        (workspace_dir / given, reads_sources),
                        (given, looked_up or place_folder),
                        (step_dir / given, place_folder),
                    ]
                    if workflow:
                        readings.append((workspace_dir / "workflows" / given, False))
                        if not spelled.endswith(".json"):
                            readings.append((workspace_dir / "workflows" / f"{spelled}.json", False))
                    for place, folder in readings:
                        places[(key, place)] = places.get((key, place), False) or folder
    ordered = sorted(places.items(), key=lambda entry: entry[1])
    return [(name, place, folder) for (name, place), folder in ordered]


def _refusal(name: str, found: Path) -> ValueError:
    return ValueError(
        f"Step input '{name}' points at {found.name}, a file BioNodulo keeps its own collaboration, "
        "audit or settings data in; it cannot be a workflow input. Pick another file, or copy what "
        "you need into a sub-folder first."
    )


def refuse_app_files(
    workspace_dir: Path,
    node_class: Any,
    kwargs: dict[str, Any],
    settings: Any,
    step_dir: Path,
    *,
    node_type: str = "",
    stop: Callable[[], bool] | None = None,
) -> None:
    """Raise ValueError when a step input reaches one of the app's own files.

    Every place :func:`step_input_places` finds in *kwargs* is asked whether
    it is one of them (by place or by file identity, see
    :func:`~bionodulo.core.paths.app_file_check`), all of them before any
    folder is listed; then each place it marks is asked whether it is a
    folder that holds one, itself or through a link below it (see
    :func:`~bionodulo.core.paths.app_file_holder_check`). *step_dir* is the
    step's own folder and *node_type* its registry type, which decides with
    the class which folder inputs the node writes to. The folder walk asks
    *stop* before each folder it lists; when it answers True the step ends
    with :class:`NodeCancelledError`. Empty values and texts that cannot
    name a file are left to the step.
    """
    places = step_input_places(workspace_dir, node_class, kwargs, step_dir, node_type=node_type)
    if not places:
        return
    is_app_file = app_file_check(settings, root=workspace_dir)
    for name, place, _folder in places:
        if is_app_file(place):
            raise _refusal(name, place)
    folders = [(name, place) for name, place, folder in places if folder]
    if not folders:
        return
    held_in = app_file_holder_check(settings, root=workspace_dir, stop=stop)
    for name, place in folders:
        try:
            found = held_in(place)
        except WalkStopped as exc:
            raise NodeCancelledError(f"Step input '{name}' was not checked: the run was cancelled") from exc
        if found is not None:
            raise _refusal(name, found)


def resolve_file_paths(
    workspace_dir: Path,
    node_class: Any,
    inputs: dict[str, Any],
) -> dict[str, Any]:
    """*inputs* with each relative path in a file input written in full, from the workspace first.

    An input that holds paths inside a longer text (``FILES_IN_TEXT`` of the
    class) gets them replaced in that text.
    """
    shapes = _looked_up_texts(node_class)
    if not shapes:
        return inputs
    return {
        name: each_path(value, shapes[name], lambda text: resolve_single_path(workspace_dir, text))
        if name in shapes else value
        for name, value in inputs.items()
    }


def _is_looked_for(path_str: str) -> bool:
    """Whether :func:`resolve_single_path` looks for *path_str* instead of handing it on as written.

    It leaves alone an address, a path under ``/`` or ``~``, and a name with
    no folder in front of it: the default of many file inputs is one that the
    tool finds by itself (``BLOSUM62``, ``column_maker.py``), and a file of
    that name in the workspace must not take its place. Windows also writes a
    relative path with backslashes; an absolute one written so is handed on.
    """
    if not path_str or path_str.startswith(("/", "~")) or "://" in path_str:
        return False
    return "/" in path_str or (os.sep in path_str and not Path(path_str).anchor)


def resolve_single_path(workspace_dir: Path, path_str: str) -> str:
    """Convert a relative path to absolute against the workspace root.

    One that is there only without the blanks around it (they come with a
    pasted path) is taken without them.
    """
    for text in dict.fromkeys((path_str, path_str.strip())):
        if not _is_looked_for(text):
            continue
        # The workspace first, then the start folder (the repo root when the server starts from the repo).
        for place in (workspace_dir / text, Path(text)):
            try:
                # A link keeps its own name: a pipeline program hands a file on as a link to one of another name,
                # and a step goes by the name and its ending, and by what lies beside it.
                place = place.parent.resolve() / place.name if place.is_symlink() else place.resolve()
                if place.exists():
                    return str(place)
            except OSError:
                # Longer than a file name can be: data, not a path.
                continue
    return path_str


def _is_not_found(text: str) -> bool:
    return _is_looked_for(text) and not os.path.isabs(text)


def _leads_nowhere(value: Any, shape: str, *, declared: bool) -> bool:
    """Whether a file input that :func:`resolve_file_paths` has seen still holds a relative path: no such file is there.

    Where the class has *declared* the shape of the text, each path in it
    counts. Otherwise the value is one path or a list of them; an address, a
    full path (either may hold a comma) and data written into the field itself
    (JSON, several lines) are none that was looked for. The shapes that allow
    plain data as well (``path``, ``json``) never tell.
    """
    if shape in ("path", "json"):
        return False
    texts = [text for text in (value if isinstance(value, (list, tuple)) else (value,)) if isinstance(text, str)]
    if not declared:
        texts = [
            text for text in texts
            if _is_not_found(text.strip()) and "\n" not in text and text.lstrip()[:1] not in ("[", "{")
        ]
    return any(_is_not_found(path.strip()) for text in texts for path in paths_in(text, shape) or [text])


def values_read_for_key(
    workspace_dir: Path, node_type: str, node_class: Any, values: dict[str, Any]
) -> dict[str, Any] | None:
    """*values* with each file and folder where the step will open it, for its cache key; None for no key.

    The files are found by :func:`resolve_file_paths`, which the run calls
    before it hands the step its values, so the key holds the content of the
    very file the step reads, whatever folder the app was started in. A
    folder input that holds a bare name is read from the start folder, where a
    step that works in the app's own Python opens it.

    None when a file input holds a relative path that leads nowhere, or that
    cannot be looked up. Without the file the key could only hold its name,
    and a result found or stored under that would say nothing about the file:
    it may be there a moment later, and it may have been there before. The
    step runs, and says itself what it misses.
    """
    try:
        read = dict(resolve_file_paths(workspace_dir, node_class, values))
    except (OSError, RuntimeError, ValueError):
        # RuntimeError: a link that leads in a circle, before Python 3.13.
        return None
    in_texts = text_shapes(node_class)
    if any(
        _leads_nowhere(read.get(name), shape, declared=name in in_texts)
        for name, shape in _looked_up_texts(node_class).items()
    ):
        return None
    declared = declared_input_types(node_class) or {}
    for section in ("required", "optional", "hidden"):
        for name, declaration in (declared.get(section) or {}).items():
            if name not in read or not _is_folder_type(_type_token(declaration)):
                continue
            value = read[name]
            if isinstance(value, str):
                read[name] = _bare_folder_as_path(value)
            elif isinstance(value, (list, tuple)):
                read[name] = [_bare_folder_as_path(item) if isinstance(item, str) else item for item in value]
    return read


def files_read_besides(node_class: Any, values: dict[str, Any]) -> list[str]:
    """The files a step reads that no value of *values* is the path of, for its cache key.

    *values* are those of :func:`values_read_for_key`. The files are the ones
    inside a longer text, a list of paths in a file input included, the ones
    next to an input and those the class lists itself (``FILES_IN_TEXT``,
    ``FILES_BESIDE`` and ``OTHER_FILES_READ`` of
    :class:`~bionodulo.nodes.base.BaseNode`). Some may not be there: only a
    file that is counts for the key.
    """
    shapes = dict.fromkeys(sorted(file_parameter_names(node_class)), "list") | text_shapes(node_class)
    found = [path for name, shape in shapes.items() for path in paths_in(values.get(name), shape)]
    # A name with neither a folder nor an ending is a word of the text: a field
    # may hold thousands of them, and each would be looked for.
    found = [path for path in found if "/" in path or os.sep in path or "." in path]
    for name, endings in (getattr(node_class, "FILES_BESIDE", None) or {}).items():
        found += beside(values.get(name), endings)
    others = getattr(node_class, "OTHER_FILES_READ", None)
    if others is not None:
        found += map(str, others(dict(values)))
    # A path that is a value is in the key already, also with a blank around it.
    held = {
        item.strip()
        for value in values.values()
        for item in (value if isinstance(value, (list, tuple)) else (value,))
        if isinstance(item, str)
    }
    return [path for path in dict.fromkeys(found) if path not in held]


def files_brought_in(
    workspace_dir: Path,
    node_class: Any,
    values: dict[str, Any],
    linked: Collection[str] = (),
    *,
    node_type: str = "",
) -> dict[str, str]:
    """The files from outside the run that a step is given, each with what a person can do besides when it is broken.

    *values* are what the step runs on and *linked* the inputs whose value
    came through a link. The files are those the key of a stored result holds:
    the value of an input, a path inside a longer text, a file beside another
    one and those a sheet names. Of a folder they are the packed files in it.

    A file in the folder of a step that came through a link is left out: a
    step that finished has made it. One a person typed counts wherever it is,
    because the run it lies in may have been stopped while the file was
    written. A folder the step writes to, a plain text whose name says it is
    such a place, and an input in ``FILES_ONLY_NAMED`` are no files that were
    brought in.
    """
    # Imported here: reading a plan takes this module and loads nothing of the nodes.
    from bionodulo.nodes.packed_files import packed_files_in

    runs = os.path.normcase(os.path.abspath(workspace_dir / "runs"))
    only_named = getattr(node_class, "FILES_ONLY_NAMED", ())
    given = {name: value for name, value in values.items() if not str(name).startswith("_") and name not in only_named}
    try:
        given = resolve_file_paths(workspace_dir, node_class, given)
    except (OSError, RuntimeError, ValueError):
        return {}  # The step is not handed its values either, and says why.
    declared = declared_input_types(node_class) or {}
    tokens = {
        str(name): _type_token(declaration)
        for section in ("required", "optional", "hidden")
        for name, declaration in (declared.get(section) or {}).items()
    }
    roles = directory_input_roles(node_type, node_class)
    shapes = dict.fromkeys(file_parameter_names(node_class), "list") | text_shapes(node_class)
    found: dict[str, str] = {}

    for name, value in sorted(given.items(), key=lambda item: str(item[0])):
        token = tokens.get(name)
        is_place = name not in tokens or _names_a_place(token)
        if writes_to_directory(name, *roles) and (not is_place or name not in tokens or _is_folder_type(token)):
            continue
        shape = shapes.get(name, "")
        inside = paths_in(value, shape) if shape else []
        for text in dict.fromkeys((*_texts(value, split=False), *inside)):
            path = os.path.expanduser(text.strip())
            if not 0 < len(path) < 4096 or not os.path.isabs(path) or (name in linked and lies_in_a_step(path, runs)):
                continue
            try:
                path = os.path.normpath(path)
                if os.path.isfile(path):
                    # A command may name the file it writes.
                    writes = shape == "words" and text in inside
                    found.setdefault(path, ". If the command only writes this file, delete it first" if writes else "")
                elif is_place and os.path.isdir(path):
                    found = packed_files_in(path, leave_out=runs) | found
            except (OSError, ValueError):
                continue
    try:
        besides = files_read_besides(node_class, given)
    except Exception:
        logger.warning("Could not list the files %s reads besides its inputs", node_type or node_class, exc_info=True)
        besides = []
    for text in besides:
        path = os.path.abspath(os.path.expanduser(text))
        if path not in found and os.path.isfile(path) and not lies_in_a_step(path, runs):
            found[path] = ""
    return found


def _bare_folder_as_path(text: str) -> str:
    """``./db`` for ``db`` when the start folder has a folder of that name; any other text as it is."""
    return os.path.join(os.curdir, text) if _is_plain_name(text) and os.path.isdir(text) else text


def note_older_names(ctx: ExecutionContext, node_class: Any, given: Mapping[str, Any]) -> None:
    """Say in the step's log, and once per step in the run's metadata, what it takes from a field its type no longer has.

    *given* are the values the workflow holds, without the defaults of the
    type: the default of today's input is nobody's choice.
    """
    found = held_values(node_class, given)
    if not found:
        return
    noted = ctx.run_metadata.setdefault("older_input_names", [])
    if any(entry.get("node_id") == ctx.node_id for entry in noted):
        return
    for held in found:
        shown = redact_tree({held.older: held.value, held.now: held.beside})
        if in_two_words(held):
            ctx.log("warn", f"{told(held, shown[held.older], shown[held.now])}.")
        elif held.used:
            ctx.log("info", f"'{held.older}' is an older name of '{held.now}': the step uses {shown[held.older]}.")
        noted.append({"node_id": ctx.node_id, "older": held.older, "now": held.now, "used": held.used})


def note_links_without_a_value(ctx: ExecutionContext, sentences: list[str]) -> None:
    """Say *sentences* of :func:`links_without_a_value` in the step's log, and each once per step in the run's metadata.

    The step goes on, on another value or with a shorter list, so without
    this nothing would tell its result from one made of everything.
    """
    noted = ctx.run_metadata.setdefault("links_without_a_value", []) if sentences else []
    for message in sentences:
        ctx.log("warn", message)
        entry = {"node_id": ctx.node_id, "message": message}
        if entry not in noted:
            noted.append(entry)


def note_ignored_run_plumbing(ctx: ExecutionContext, names: list[str]) -> None:
    """Warn once per step, in its log and in the run's metadata, that the workflow's values for *names* were dropped.

    An older workflow that carries such a value still runs, in the step's
    own folder; the warning says why the value had no effect.
    """
    noted = ctx.run_metadata.setdefault("ignored_run_plumbing", [])
    if any(entry.get("node_id") == ctx.node_id for entry in noted):
        return
    message = (
        f"Ignored the workflow's value for {' and '.join(names)}: the engine sets "
        f"{'these' if len(names) > 1 else 'it'} itself, and the step works in its own folder."
    )
    noted.append({"node_id": ctx.node_id, "names": names, "message": message})
    ctx.log("warn", message)


def resolve_inputs(
    registry: Any,
    node_id: str,
    node: dict[str, Any],
    edge_map: dict[str, list[dict[str, Any]]],
    node_outputs: dict[str, dict[str, str]],
    workflow_parameters: dict[str, Any] | None = None,
    input_overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Resolve edge connections to actual values from upstream outputs."""
    inputs: dict[str, Any] = {}
    node_def_inputs = node.get("inputs", {})
    workflow_parameters = workflow_parameters or {}

    # Start with literal/default values from node definition
    for inp_name, inp_val in node_def_inputs.items():
        if isinstance(inp_val, dict) and "value" in inp_val:
            inputs[inp_name] = bind_workflow_parameters(inp_val["value"], workflow_parameters)
        else:
            inputs[inp_name] = bind_workflow_parameters(inp_val, workflow_parameters)

    # Fallback: use params if no inputs defined (frontend/template format)
    if not inputs:
        for pname, pval in node.get("params", {}).items():
            inputs[pname] = bind_workflow_parameters(pval, workflow_parameters)

    # Override with upstream connections.
    #
    # Multiple edges may target the SAME input port (fan-in), e.g. several
    # QC nodes feeding MultiQC's `reports`. For a LIST-typed port that
    # receives 2+ edges we ACCUMULATE the upstream values into a flat list;
    # the previous code did `inputs[tgt_port] = value` unconditionally, so
    # the last edge silently overwrote the rest (MultiQC then received only
    # one report and produced "No analysis results found"). A port with a
    # single edge is assigned its value directly — unchanged behaviour, so
    # this only affects genuine fan-in and can't perturb existing runs.
    list_ports = list_input_ports(registry, node)
    edge_count: dict[str, int] = {}
    for edge in edge_map.get(node_id, []):
        edge_count[edge_target_port(edge)] = edge_count.get(edge_target_port(edge), 0) + 1
    collected_list: dict[str, list[Any]] = {}
    linked: set[str] = set()
    for edge in edge_map.get(node_id, []):
        tgt_port = edge_target_port(edge)
        value = edge_value(edge, node_outputs)
        if value is NO_VALUE:
            continue
        linked.add(tgt_port)
        if tgt_port in list_ports and edge_count.get(tgt_port, 0) > 1:
            collected_list.setdefault(tgt_port, []).append(value)
        else:
            inputs[tgt_port] = value

    for port, values in collected_list.items():
        inputs[port] = gathered(values)

    # What the subgraph around this node hands in through its ports wins over
    # everything resolved above, except where the input gathers: there the
    # ports' values come first and those of the links inside after them.
    for port, value in ((input_overrides or {}).get(node_id) or {}).items():
        inputs[port] = gathered([value, inputs[port]]) if port in list_ports and port in linked else value

    return inputs


def gathered(values: list[Any]) -> list[Any]:
    """The values of several connections into one gathering input as one flat list, in their order."""
    flat: list[Any] = []
    for value in values:
        if isinstance(value, (list, tuple)):
            flat.extend(value)
        else:
            flat.append(value)
    return flat


def list_input_ports(registry: Any, node: dict[str, Any]) -> set[str]:
    """Names of this node's inputs whose declared type is a LIST type.

    Read from the node class's INPUT_TYPES via the registry; a port counts
    as a list when its type token contains 'LIST' (e.g. FILE_LIST,
    FASTQ_LIST) or its input metadata declares ``multiple=True``. The latter
    keeps the artifact type exact (for example FILE -> FILE) while still
    preserving all fan-in values. Returns an empty set when the
    class/registry is unavailable so behaviour is unchanged for unknown
    nodes.
    """
    spec = declared_input_types(node_class_for(registry, node))
    if spec is None:
        return set()
    ports: set[str] = set()
    for section in ("required", "optional"):
        for name, decl in (spec.get(section, {}) or {}).items():
            type_token = decl[0] if isinstance(decl, (list, tuple)) and decl else decl
            config = (
                decl[1]
                if isinstance(decl, (list, tuple))
                and len(decl) > 1
                and isinstance(decl[1], dict)
                else {}
            )
            if (
                isinstance(type_token, str)
                and "LIST" in type_token.upper()
            ) or config.get("multiple") is True:
                ports.add(name)
    return ports


def with_defaults(
    node: dict[str, Any],
    inputs: dict[str, Any],
    node_class: Any = None,
    workflow_parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fill in default parameter values from node definition."""
    params: dict[str, Any] = {}
    workflow_parameters = workflow_parameters or {}
    # Widget values / parameters
    widgets = node.get("widgets", {})
    params.update(bind_workflow_parameters(widgets, workflow_parameters))
    # Fallback: params from frontend/template format
    for pname, pval in node.get("params", {}).items():
        if pname not in params:
            params[pname] = bind_workflow_parameters(pval, workflow_parameters)
    # Pull defaults from node class INPUT_TYPES if available
    input_types = declared_input_types(node_class)
    if input_types is not None:
        try:
            for section in ("required", "optional", "hidden"):
                for name, spec in input_types.get(section, {}).items():
                    if name not in params and isinstance(spec, (list, tuple)) and len(spec) > 1:
                        config = spec[1]
                        if isinstance(config, dict) and "default" in config:
                            # INPUT_TYPES is shared between runs now, so a
                            # mutable default must not be handed out as is.
                            params[name] = copy.deepcopy(config["default"])
        except Exception:
            pass
    # Override with resolved inputs
    params.update(inputs)
    # Add metadata. Both keys are part of every node's cache key.
    params["_node_type"] = node.get("type", "unknown")
    params["_output_ports"] = list(node.get("outputs", {}).keys()) or ["default"]
    return params


def inputs_without_a_value(node_class: Any, values: dict[str, Any]) -> list[str]:
    """The required inputs of *node_class* for which *values*, what its run is handed, hold nothing.

    An input that takes a value of any kind takes none as well: If chooses on
    it, Reroute hands it on, and a step behind the error output of another
    one is told by it that nothing failed.
    """
    required = (declared_input_types(node_class) or {}).get("required") or {}
    return [
        str(name)
        for name, declaration in required.items()
        if values.get(name) is None and _type_names(_type_token(declaration)).isdisjoint({"ANY", "*"})
    ]


def missing_input_reason(
    registry: Any, node: dict[str, Any], names: list[str], edges: list[dict[str, Any]], nodes: dict[str, dict[str, Any]]
) -> str:
    """Why the step *node* cannot start: the required inputs *names* got no value, and the links that carried none.

    *edges* are the links into the step and *nodes* the steps they come from, by id.
    """
    older = older_inputs(node_class_for(registry, node))
    sentences: list[str] = []
    for name in names:
        ports = {name, *(older_name for older_name, entry in older.items() if entry.now == name)}
        links = [_carried_nothing(registry, edge, nodes) for edge in edges if edge_target_port(edge) in ports]
        why = " and ".join(links) if links else "none is set there, and none was handed in"
        step = _named_step(registry, node, str(node.get("id", "")))
        sentences.append(f"Step {step} got no value for its required input '{name}': {why}.")
    return " ".join(sentences)


def _named_step(registry: Any, step: dict[str, Any], node_id: str) -> str:
    ui = step.get("ui")
    title = ui.get("title") if isinstance(ui, dict) else ""
    title = title or getattr(node_class_for(registry, step), "DISPLAY_NAME", "") or step.get("type", "")
    return f"'{node_id}' ({title})"


def _carried_nothing(registry: Any, edge: dict[str, Any], nodes: dict[str, dict[str, Any]]) -> str:
    source = edge_source(edge)
    return f"the link from {_named_step(registry, nodes.get(source, {}), source)}, output '{edge_source_port(edge)}', carried nothing"


def links_without_a_value(
    registry: Any,
    node: dict[str, Any],
    edges: list[dict[str, Any]],
    nodes: dict[str, dict[str, Any]],
    node_outputs: dict[str, dict[str, Any]],
    failed_nodes: Container[str],
    handed_in: Container[str] = (),
) -> list[str]:
    """One sentence for each input of the step *node* that a link left empty, or whose list a link left short.

    *edges* are the links the step waited for, *nodes* the steps they come
    from by id, and *handed_in* the inputs a port of the subgraph around it
    fills. A link carries nothing when the step it comes from failed, when it
    did not make that output, or when it runs where this step cannot read it.
    An input that takes one value lacks nothing when another link brought it.
    The error outputs of a step that did not fail are empty as they should be.
    """
    empty: dict[str, list[tuple[dict[str, Any], Any]]] = {}
    filled: set[str] = set()
    for edge in edges:
        source, name = edge_source(edge), edge_target_port(edge)
        value = edge_value(edge, node_outputs)
        # A failed step that lists its outputs hands on None for each it did not make.
        if value is not NO_VALUE and not (value is None and source in failed_nodes):
            filled.add(name)
        elif edge_source_port(edge) not in error_output_ports(nodes.get(source, {})):
            empty.setdefault(name, []).append((edge, value))

    if not empty:
        return []
    lists = list_input_ports(registry, node)
    sentences: list[str] = []
    for name, links in empty.items():
        holds_others = name in filled or name in handed_in
        if holds_others and name not in lists:
            continue
        why = ", and ".join(
            _carried_nothing(registry, edge, nodes) + (", because that step failed" if edge_source(edge) in failed_nodes else "")
            for edge, _value in links
        )
        if holds_others:
            sentences.append(f"The list in input '{name}' is not complete: {why}.")
        elif all(value is NO_VALUE for _edge, value in links):
            sentences.append(f"Input '{name}' got nothing: {why}. The step uses the value of its own field, or its default.")
        else:
            sentences.append(f"Input '{name}' got nothing: {why}. The step runs without it.")
    return sentences


# A number as the editor writes a choice: "33", "0.5", "1e-7".
_CHOICE_TEXT = re.compile(r"-?\d+(\.\d+)?(e[+-]\d+)?", re.ASCII)


def _chosen_number(choices: Any, text: str) -> int | float | None:
    """The number among *choices* that *text* names, or None.

    A whole number is named by its digits only. For one with a fraction the
    value counts, because the editor writes 1.0 as "1" and 0.00001 in full.
    """
    for choice in choices if isinstance(choices, (list, tuple)) else ():
        if isinstance(choice, float):
            if _CHOICE_TEXT.fullmatch(text) and float(text) == choice:
                return choice
        elif isinstance(choice, int) and not isinstance(choice, bool) and text == str(choice):
            return choice
    return None


def values_for_step(node_class: Any, values: dict[str, Any]) -> dict[str, Any]:
    """*values* of a workflow, defaults included, as the step gets them.

    A value under an older name of an input stands under the name the input
    has today (:func:`~bionodulo.core.older_inputs.under_todays_names`), and an
    empty text is no number (:func:`without_empty_numbers`). Every place that
    hands a step its values asks here, and never before the cache key.
    """
    return without_empty_numbers(node_class, under_todays_names(node_class, values))


def without_empty_numbers(node_class: Any, values: dict[str, Any]) -> dict[str, Any]:
    """*values* as a node gets them: an empty text where it takes a number is no number given.

    Such an input gets its declared default when that is a number, and is
    left out when it is optional. A required one without such a default keeps
    the empty text, for the node's own check to refuse. A text that names one
    of the numbers the input lets a person choose from is that number: the
    editor used to store a choice as text. Any other value, also a blank, a
    text that is no number and a number that is no choice, stays what it is.

    Called where a step's values are handed to its node, in the run and in
    the dry run, and never before the cache key: the key of a step says what
    the workflow holds, so no stored result is lost to this rule. Returns
    *values* itself when nothing changes, and never changes them.
    """
    input_types = declared_input_types(node_class) or {}
    given = values
    for section in ("required", "optional"):
        for name, declaration in (input_types.get(section) or {}).items():
            value = given.get(name)
            if _type_token(declaration) not in ("INT", "FLOAT") or not isinstance(value, str):
                continue
            options = declaration[1] if isinstance(declaration, (list, tuple)) and len(declaration) > 1 else None
            if not isinstance(options, dict):
                options = {}
            number = _chosen_number(options.get("options"), value) if value else options.get("default")
            is_number = isinstance(number, (int, float)) and not isinstance(number, bool)
            if value and not is_number:
                continue
            if given is values:
                given = dict(values)
            if is_number:
                given[name] = number
            elif section == "optional":
                del given[name]
    return given


def masked_parameter(parameter: Any, given: Mapping[str, Any]) -> str | None:
    """The name of the workflow parameter *parameter* when its value is only ``***``, with the run's values *given*; else None.

    That stands where an export left a password out. No parameter means it, so
    the name does not matter here.
    """
    if not isinstance(parameter, dict):
        return None
    name = str(parameter.get("name", "") or "").strip()
    value = next(
        (value for value in (given.get(name), parameter.get("value"), parameter.get("default")) if value is not None), None
    )
    return name if name and value == REDACTED else None


def masked_parameter_text(name: str) -> str:
    return f"Workflow parameter '{name}' holds *** where a credential belongs. Enter the real value: a run would send the asterisks."


def resolve_workflow_parameters(raw_parameters: Any, runtime_values: Any) -> dict[str, Any]:
    """Resolve workflow parameter definitions plus runtime overrides."""
    if raw_parameters in (None, {}):
        raw_parameters = []
    if runtime_values in (None, ""):
        runtime_values = {}
    if not isinstance(raw_parameters, list):
        raise ValueError("Workflow parameters must be a list")
    if not isinstance(runtime_values, dict):
        raise ValueError("Runtime workflow parameters must be an object")

    resolved: dict[str, Any] = {}
    missing_required: list[str] = []
    for index, parameter in enumerate(raw_parameters):
        if hasattr(parameter, "model_dump"):
            parameter = parameter.model_dump()
        if not isinstance(parameter, dict):
            raise ValueError(f"Workflow parameter at index {index} must be an object")
        name = str(parameter.get("name", "") or "").strip()
        if not name:
            raise ValueError(f"Workflow parameter at index {index} must have a non-empty name")

        if masked_parameter(parameter, runtime_values) is not None:
            raise ValueError(masked_parameter_text(name))
        if name in runtime_values:
            value = runtime_values[name]
        elif parameter.get("value") is not None:
            value = parameter.get("value")
        elif parameter.get("default") is not None:
            value = parameter.get("default")
        else:
            value = None

        if value is None and bool(parameter.get("required", False)):
            missing_required.append(name)
        elif value is not None:
            resolved[name] = value

    for name, value in runtime_values.items():
        key = str(name).strip()
        if key and key not in resolved:
            resolved[key] = value

    if missing_required:
        if len(missing_required) == 1:
            raise ValueError(f"Missing required workflow parameter: {missing_required[0]}")
        raise ValueError(f"Missing required workflow parameters: {', '.join(missing_required)}")
    return resolved


def bind_workflow_parameters(value: Any, parameters: dict[str, Any]) -> Any:
    """Recursively replace ``{{name}}`` workflow parameter placeholders."""
    if not parameters:
        return value
    if isinstance(value, dict):
        return {
            key: bind_workflow_parameters(item, parameters)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [bind_workflow_parameters(item, parameters) for item in value]
    if not isinstance(value, str):
        return value

    exact = re.fullmatch(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*\}\}", value)
    if exact:
        name = exact.group(1)
        if name not in parameters:
            return value
        return parameters[name]

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in parameters:
            return match.group(0)
        return str(parameters[name])

    return re.sub(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*\}\}", replace, value)
