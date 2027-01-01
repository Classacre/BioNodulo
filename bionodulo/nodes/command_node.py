"""CommandNode class - wraps external bioinformatics tools.

Provides template-based command rendering, output planning, and execution
via the workflow context.
"""
from __future__ import annotations

import asyncio
import contextvars
import copy
import inspect
import logging
import os
import re
import shlex
import shutil
import sys
import tempfile
import threading
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import Any, ClassVar, Optional, TypeVar, Union

from bionodulo.core.credentials import redact_argument_list, redact_error_text, redact_known_values
from bionodulo.execution.errors import NodeExitCodeError
from bionodulo.execution.posix_shell import PosixShellText
from bionodulo.execution.subprocess_runner import display_command, quote_shown_argument
from bionodulo.nodes.base import BaseNode
from bionodulo.workflow.workflow_file import ORDINARY_VALUES_UNDER_SECRET_NAMES

logger = logging.getLogger(__name__)

# Shell metacharacters that must NOT be quoted when building a shell command string.
_SHELL_METACHARS = {">", ">>", "|", "||", "&&", ";", "<", "<<", "$(", "${", "`", "&"}
# Those of them that end one command and start the next.
_COMMAND_SEPARATORS = {"|", "||", "&&", ";", "&"}
_FD_REDIRECT_RE = re.compile(r"^\d*(?:<>|>>|>|<|>&|<&|&>)[^\s]*$")
# Process substitution ( <(...) / >(...) ) that a node's code writes, with any
# value inside quoted by that code, so the whole construct stays bare for bash.
_PROCESS_SUB_RE = re.compile(r"^[<>]\(.*\)$")
# The operator at the start of a redirection a command template writes.
_TEMPLATE_REDIRECT_RE = re.compile(r"\d*(?:&>>|&>|>>|>&|>\||<<<|<<|<>|<&|>|<)")
# Characters that make shell syntax where they stand unquoted: separators,
# pipes, redirections, groups, substitutions and the line end.
_SYNTAX_CHARACTERS = frozenset(";&|<>()$`\n")
# Of those, the ones that still act inside double quotes.
_ACTIVE_IN_DOUBLE_QUOTES = frozenset("$`")


def _is_shell_operator(token: str) -> bool:
    return bool(token in _SHELL_METACHARS or _FD_REDIRECT_RE.match(token) or _PROCESS_SUB_RE.match(token))


class ValueText(str):
    """Text that came from a node's values (an input, a parameter, a file name), not from its own code.

    A shell node's command list is joined into one shell command line, in which
    a token that is exactly an operator (``|``, ``;``, ``2>``, ``<(...)``) stays
    bare so that the node's own pipes and redirections work. Whether a token was
    written by the node or supplied by a value cannot be read from its text, so
    the values are marked on their way into ``render_command`` and a marked
    token is always quoted: a delimiter ``|`` reaches the tool as ``'|'``.

    The string methods a node uses to tidy, split or format a value keep the
    mark, so a value stays a value through ordinary use. Text that joins a
    value to the node's own text (``f"--sep={value}"``, ``">" + value``) is a
    new, unmarked string: it is quoted as a whole unless it is shaped like an
    operator, which :func:`render_command_for_run` then checks.
    """

    __slots__ = ()

    def __str__(self) -> str:
        # pathlib gives str(part) to sys.intern, which refuses a subclass of str.
        # Only its own code gets plain text: what comes out of a path is unmarked anyway.
        # The 3.11 pathlib interns the argument of with_name, match and glob without
        # str(), so a node gives those a text of its own there, never a bare value.
        caller = sys._getframe(1).f_globals.get("__name__") or ""
        return str.__str__(self) if caller == "pathlib" or caller.startswith("pathlib.") else self

    def __format__(self, format_spec: str) -> str:
        return self if not format_spec else ValueText(str.__format__(self, format_spec))

    def __iter__(self) -> Iterator[str]:
        return (ValueText(character) for character in str.__iter__(self))

    def __getattr__(self, name: str) -> Any:
        # Only reached for a name a str does not have: the message a node's
        # error then carries names the type its author and the person know.
        raise AttributeError(f"'str' object has no attribute '{name}'", name=name, obj=self)


def _keeps_the_mark(name: str) -> Callable[..., Any]:
    method = getattr(str, name)

    def marked(self: str, *args: Any, **kwargs: Any) -> Any:
        result = method(self, *args, **kwargs)
        if isinstance(result, str):
            return ValueText(result)
        if isinstance(result, (list, tuple)):
            return type(result)(ValueText(part) if isinstance(part, str) else part for part in result)
        return result

    marked.__name__ = name
    marked.__doc__ = method.__doc__
    return marked


for _name in (
    "__getitem__", "__mod__", "__mul__", "__rmul__", "capitalize", "casefold", "center", "expandtabs", "format",
    "format_map", "join", "ljust", "lower", "lstrip", "partition", "removeprefix", "removesuffix", "replace",
    "rjust", "rpartition", "rsplit", "rstrip", "split", "splitlines", "strip", "swapcase", "title", "translate",
    "upper", "zfill",
):
    setattr(ValueText, _name, _keeps_the_mark(_name))
del _name


class _TemplateShellText(str):
    """Shell text a command template wrote, with every value in it already quoted: joined as it is."""

    __slots__ = ()


def _marked(value: Any) -> Any:
    """``value`` with every piece of text in it marked as a value (lists, tuples and dicts, keys too, are walked).

    A container of a derived type (an ``OrderedDict``, a ``defaultdict``, a
    named tuple) comes back as the plain container: its text is marked all
    the same, and the shell join reads only the text.
    """
    if type(value) is ValueText:
        return value
    if isinstance(value, str):
        return ValueText(value)
    if isinstance(value, list):
        return [_marked(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_marked(item) for item in value)
    if isinstance(value, dict):
        return {_marked(key): _marked(item) for key, item in value.items()}
    return value


def _plain(value: Any) -> Any:
    """``value`` without the marks, for what leaves the renderer."""
    if isinstance(value, str):
        return str.__str__(value)
    if type(value) is list:
        return [_plain(item) for item in value]
    return value


def _written_bare(token: str) -> bool:
    """Whether a token of a shell node's command list stays unquoted in the joined command line."""
    return isinstance(token, _TemplateShellText) or (not isinstance(token, ValueText) and _is_shell_operator(token))


@dataclass
class _Rendering:
    """What the joins of one render wrote: per join, per token, whether it stayed bare and its text.

    ``quote`` names tokens (join, position) a probe showed to hold a value's
    syntax: those are quoted whatever they look like.
    """

    quote: frozenset[tuple[int, int]] = frozenset()
    joins: list[list[tuple[bool, str]]] = field(default_factory=list)

    def bare(self) -> list[str]:
        return [text for tokens in self.joins for bare, text in tokens if bare]


_RENDERING: contextvars.ContextVar[_Rendering | None] = contextvars.ContextVar("command_rendering", default=None)


def _shown_shell_command(cmd: list[str], known: Sequence[str] | None = None) -> str:
    """The command line ``_shell_join`` writes, as it is shown in logs and error messages.

    The arguments of each command are masked before they are quoted
    (``redact_argument_list``): once ``--user=alice:two words`` reads
    ``'--user=alice:two words'``, the text rules no longer find its password.
    ``known`` holds the same tokens with the values of the node's secret
    parameters masked (``redact_known_values``), for the same reason: in double
    quotes ``it's$x`` reads ``"it's\\$x"``. A separator that came from a value is
    an argument, as in the joined line.
    """
    shown: list[str] = []
    command: list[str] = []
    readable: list[str] = []
    for token, masked_token in [*zip(cmd, known or cmd), (";", ";")]:
        if token not in _COMMAND_SEPARATORS or isinstance(token, ValueText):
            command.append(token)
            readable.append(masked_token)
            continue
        shown += [
            masked if _written_bare(argument) else quote_shown_argument(masked)
            for argument, masked in zip(command, redact_argument_list(readable))
        ]
        shown.append(token)
        command, readable = [], []
    return " ".join(shown[:-1])


def _shell_join(cmd: list[str]) -> str:
    """Join a command list into one shell command line.

    Every token is quoted with ``shlex.quote()`` except shell syntax the node's
    own code wrote: a token that is exactly a known shell metacharacter, a
    redirection (``2>``, ``>>``, ``2>&1``, ``>out.txt``) or a whole process
    substitution (``<(...)`` / ``>(...)``). A token that came from a value
    (:class:`ValueText`) is always quoted, whatever it looks like, so a
    parameter set to ``;`` or ``2>x`` is an argument, never a command end or a
    redirection. What stays bare is recorded for :func:`render_command_for_run`,
    which checks that no value reached it by a way the mark does not follow.
    """
    rendering = _RENDERING.get()
    call = len(rendering.joins) if rendering is not None else 0
    tokens: list[tuple[bool, str]] = []
    words: list[str] = []
    for position, token in enumerate(cmd):
        bare = _written_bare(token) and not (rendering is not None and (call, position) in rendering.quote)
        tokens.append((bare and not isinstance(token, _TemplateShellText), str.__str__(token)))
        words.append(token if bare else shlex.quote(token))
    if rendering is not None:
        rendering.joins.append(tokens)
    return " ".join(words)


class NodeConfigError(ValueError):
    """A node's parameters cannot be rendered into its command template.

    Carries a taxonomy ``code`` like ``bionodulo.execution.errors.NodeError``
    without subclassing it: importing ``bionodulo.execution`` here would be
    circular.
    """

    code = "node_config"


def _texts(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, PurePath):
        yield str(value)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _texts(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _texts(key)
            yield from _texts(item)


# The probe render writes each syntax character of a value as a private-use
# character of plane 15: the same text to every string method, never syntax.
_PROBE_OFFSET = 0xF0000


def _probe_text(text: str) -> str:
    return "".join(chr(_PROBE_OFFSET + ord(c)) if c in _SYNTAX_CHARACTERS else c for c in text)


def _probe_value(value: Any) -> Any:
    if isinstance(value, str):
        return _probe_text(value)
    if isinstance(value, PurePath):
        return type(value)(_probe_text(str(value)))
    if isinstance(value, list):
        return [_probe_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_probe_value(item) for item in value)
    if isinstance(value, dict):
        return {_probe_value(key): _probe_value(item) for key, item in value.items()}
    return value


def _unprobed(text: str) -> str:
    return "".join(
        chr(ord(c) - _PROBE_OFFSET) if _PROBE_OFFSET <= ord(c) < _PROBE_OFFSET + 128 else c for c in text
    )


def _probe_stays_text(token: str) -> bool:
    """Whether every probed character in ``token`` sits where the shell reads it as text.

    Unquoted, a syntax character is syntax; inside double quotes ``$`` and a
    backtick still are; inside single quotes nothing is.
    """
    quote = ""
    escaped = False
    for character in token:
        if escaped:
            escaped = False
            continue
        if quote == "'":
            if character == "'":
                quote = ""
            continue
        if character == "\\":
            escaped = True
            continue
        if quote == '"':
            if character == '"':
                quote = ""
            elif _PROBE_OFFSET <= ord(character) < _PROBE_OFFSET + 128:
                if chr(ord(character) - _PROBE_OFFSET) in _ACTIVE_IN_DOUBLE_QUOTES:
                    return False
            continue
        if character in "'\"":
            quote = character
        elif _PROBE_OFFSET <= ord(character) < _PROBE_OFFSET + 128:
            return False
    return True


@dataclass
class _Rendered:
    command: str | list[str]
    shown: str | None
    rendering: _Rendering


def _render_once(
    node_class: Any, inputs: dict[str, Any], quote: frozenset[tuple[int, int]] = frozenset()
) -> _Rendered:
    """Render ``node_class``'s command with every value marked, joining a shell node's list.

    ``render_command`` gets a marked copy of ``inputs``; what it sets or
    removes there is carried back, as when it got ``inputs`` itself.
    """
    marked = {key: _marked(value) for key, value in inputs.items()}
    given = dict(marked)
    rendering = _Rendering(quote=quote)
    token = _RENDERING.set(rendering)
    try:
        command = node_class.render_command(marked)
        shown: str | None = None
        if isinstance(command, list) and getattr(node_class, "SHELL", False):
            call = len(rendering.joins)
            command = [
                ValueText(part) if (call, position) in quote else part for position, part in enumerate(command)
            ]
            ordinary = ORDINARY_VALUES_UNDER_SECRET_NAMES.get(getattr(node_class, "NODE_ID", ""), ())
            shown = _shown_shell_command(command, redact_known_values(command, marked, ordinary=ordinary))
            command = _shell_join(command)
    finally:
        _RENDERING.reset(token)
    for key in [key for key in inputs if key not in marked]:
        del inputs[key]
    for key, value in marked.items():
        if key not in given or value is not given[key]:
            inputs[key] = value
    return _Rendered(_plain(command), shown, rendering)


def _syntax_from_values(rendered: _Rendered, inputs: dict[str, Any]) -> list[str]:
    """The inputs whose text holds a syntax character that the command left bare somewhere."""
    bare = rendered.rendering.bare()
    if isinstance(rendered.command, list) or not bare:
        return []
    bare_syntax = set().union(*(set(token) for token in bare)) & _SYNTAX_CHARACTERS
    return [
        name for name, value in inputs.items()
        if any(bare_syntax.intersection(text) for text in _texts(value))
    ]


def _syntax_of_values(real: _Rendering, probe: _Rendering) -> frozenset[tuple[int, int]] | None:
    """The bare tokens of the real render whose syntax a value supplied; None when that cannot be told.

    The probe made the same joins with the suspect values' syntax written as
    private-use characters. A token bare in both was written by the node:
    the value's characters in it must stay text there. A token bare only in
    the real render got its syntax from a value. Joins that differ in number
    or length mean the node took another path for the probe.
    """
    if len(real.joins) != len(probe.joins):
        return None
    from_values: set[tuple[int, int]] = set()
    for call, (tokens, probed) in enumerate(zip(real.joins, probe.joins)):
        if len(tokens) != len(probed):
            return None
        for position, ((bare, text), (probe_bare, probe_text)) in enumerate(zip(tokens, probed)):
            if bare and probe_bare:
                if _unprobed(probe_text) != text or not _probe_stays_text(probe_text):
                    return None
            elif bare:
                from_values.add((call, position))
            elif probe_bare:
                return None
    return frozenset(from_values)


def render_command_for_run(node_class: Any, inputs: dict[str, Any]) -> tuple[str | list[str], str | None]:
    """The command ``node_class`` runs for ``inputs``, and the line shown for a joined list.

    A shell node's list is joined with every value quoted (:class:`ValueText`).
    When a value holds a syntax character that the command also left bare
    somewhere, the mark alone does not prove where that bare syntax came from:
    a node can take a value apart with something that does not keep the mark
    (``",".join``, a regular expression, ``Path(value).name``, an f-string)
    or write a value into a redirection or a process substitution of its own.
    Then the command is rendered once more with those values' syntax
    characters written as private-use characters, which no shell reads, and
    the two renders are compared join by join and token by token: a token
    that is bare only with the real values took its syntax from a value and
    is quoted; one bare in both is the node's own and every value character
    in it must sit where the shell reads it as text (single quotes, or double
    quotes for all but ``$`` and a backtick). When that cannot be told, or a
    node's own syntax holds a value's syntax unquoted, nothing runs:
    NodeConfigError names the inputs. The command is rendered a last time
    with the real values, so a node that writes a file while it renders
    leaves that file as the run needs it.
    """
    given = dict(inputs)
    rendered = _render_once(node_class, inputs)
    suspects = _syntax_from_values(rendered, given)
    if not suspects:
        return rendered.command, rendered.shown
    probe_inputs = {key: _probe_value(value) if key in suspects else value for key, value in given.items()}
    try:
        probe = _render_once(node_class, probe_inputs)
    except Exception as exc:  # noqa: BLE001 - any failure means the bare syntax cannot be traced
        raise NodeConfigError(_syntax_refusal(node_class, suspects)) from exc
    quote = _syntax_of_values(rendered.rendering, probe.rendering)
    if quote is None:
        raise NodeConfigError(_syntax_refusal(node_class, suspects))
    inputs.clear()
    inputs.update(given)
    final = _render_once(node_class, inputs, quote)
    if [len(tokens) for tokens in final.rendering.joins] != [len(tokens) for tokens in rendered.rendering.joins]:
        raise NodeConfigError(_syntax_refusal(node_class, suspects))
    return final.command, final.shown


def _syntax_refusal(node_class: Any, names: list[str]) -> str:
    listed = ", ".join(f"'{name}'" for name in names)
    which = "parameter" if len(names) == 1 else "parameters"
    return (
        f"{getattr(node_class, 'NODE_ID', node_class)}: the {which} {listed} hold shell characters "
        "(; & | < > ( ) $ ` or a line break) that this tool's command would not keep as text, "
        "so it was not run; remove those characters from the value"
    )


# ``{output}``, ``{inputs.NAME}``, ``{params.NAME}`` or a bare ``{NAME}``.
_PLACEHOLDER_RE = re.compile(r"\{(?:(inputs|params)\.)?([^{}\s]+)\}")
_INDEXED_RE = re.compile(r"(\w+)\[\d+\]")
# Names the engine fills itself: the node's output folder.
_ENGINE_TEMPLATE_NAMES = frozenset({"output", "output_dir"})


def _template_names(node_class: Any) -> frozenset[str]:
    """The names a command template may take a value for: the inputs the type declares and the engine's own."""
    try:
        declared = node_class.INPUT_TYPES() or {}
    except Exception:  # noqa: BLE001 - a type that cannot list its inputs fills nothing
        declared = {}
    names = {str(name) for section in ("required", "optional", "hidden") for name in declared.get(section) or {}}
    return frozenset(names) | _ENGINE_TEMPLATE_NAMES


def _placeholder_value(match: re.Match[str], inputs: dict[str, Any], names: frozenset[str]) -> tuple[bool, Any]:
    """Resolve one placeholder; the flag is False when the braces are literal text.

    Only a name in ``names`` takes a value: a key the node was given that its
    type does not declare is not a template value.
    """
    namespace, name = match.groups()
    if namespace is None:
        if name in ("output", "output_dir"):
            return True, inputs.get("output", inputs.get("output_dir", "."))
        # Bare braces that name no set input belong to the command itself,
        # e.g. awk '{print}' or a shell ${VAR}.
        value = inputs.get(name) if name in names else None
        # Indexing (``{reads[0]}``) is not template syntax; left literal it would
        # reach the tool as a bogus argument instead of failing here.
        indexed = _INDEXED_RE.fullmatch(name)
        if (
            value is None
            and indexed is not None
            and indexed.group(1) in names
            and inputs.get(indexed.group(1)) is not None
        ):
            raise NodeConfigError(f"unsupported command placeholder {match.group(0)!r}")
        return value is not None, value
    if not name.isidentifier():
        raise NodeConfigError(f"unsupported command placeholder {match.group(0)!r}")
    return True, inputs.get(name) if name in names else None


def _format_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _is_template_construct(token: str) -> bool:
    """A whole process or command substitution: ``<(...)``, ``>(...)``, ``$(...)`` or a backtick pair."""
    return (token.startswith(("<(", ">(", "$(")) and token.endswith(")")) or (
        len(token) > 1 and token.startswith("`") and token.endswith("`")
    )


def _render_template_token(
    node_class: Any, token: str, inputs: dict[str, Any], names: frozenset[str], shell: bool
) -> str | None:
    """One template token that is not a single placeholder, with its values filled in; None when it is empty.

    For a shell node, text that holds a value is a value and is quoted as a
    whole, except where the template itself writes shell syntax around it: in
    a whole substitution each value is quoted and the template's text stays
    syntax; in a redirection the operator stays and its target is quoted.
    """
    filled: list[bool] = []

    def value_of(match: re.Match[str], quote: bool = False) -> str:
        is_placeholder, value = _placeholder_value(match, inputs, names)
        if not is_placeholder:
            return match.group(0)
        if value is None or isinstance(value, (list, tuple)):
            problem = "has no value" if value is None else "is a list"
            raise NodeConfigError(
                f"{node_class.NODE_ID}: parameter '{match.group(2)}' {problem}, but the command "
                f"template embeds it in {token!r}, which takes exactly one value"
            )
        filled.append(True)
        text = _format_scalar(value)
        return shlex.quote(text) if quote else text

    if shell and _is_template_construct(token):
        return _TemplateShellText(_PLACEHOLDER_RE.sub(lambda match: value_of(match, quote=True), token))
    redirect = _TEMPLATE_REDIRECT_RE.match(token) if shell else None
    first = _PLACEHOLDER_RE.search(token)
    if redirect is not None and first is not None and redirect.end() <= first.start():
        target = _PLACEHOLDER_RE.sub(value_of, token[redirect.end():])
        if filled:
            return _TemplateShellText(redirect.group(0) + shlex.quote(target))
        return token
    text = _PLACEHOLDER_RE.sub(value_of, token)
    if not text:
        return None
    return ValueText(text) if shell and filled else text


# Serialises blocking calls that share a staged reference on disk now that they
# run in worker threads instead of on the loop.
_IO_LOCKS: dict[str, threading.Lock] = {}
_IO_LOCKS_GUARD = threading.Lock()


def _io_lock(key: str) -> threading.Lock:
    with _IO_LOCKS_GUARD:
        return _IO_LOCKS.setdefault(key, threading.Lock())


def _stage_cached_reference(refcache: Any, ref_id: str, node_out: Path) -> list[Path] | None:
    """Copy a cached reference into ``node_out``; None on a cache miss.

    Returns the paths it created, so a rejected entry can be removed again.
    What an interrupted attempt left in their place is replaced: it would
    otherwise be handed on as the stored reference.
    """
    with _io_lock(f"reference:{ref_id}"):
        staged = refcache.stage(ref_id)
    if staged is None:
        return None
    node_out.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []
    try:
        for item in Path(staged).iterdir():
            dst = node_out / item.name
            _remove_paths([dst])
            created.append(dst)
            if item.is_dir():
                shutil.copytree(item, dst)
            else:
                shutil.copy2(item, dst)
    except BaseException:
        _remove_paths(created)
        raise
    return created


def _discard_staged(refcache: Any, ref_id: str, staged: list[Path]) -> None:
    """Remove an unusable reference from the step's folder and from this machine's copies."""
    _remove_paths(staged)
    with _io_lock(f"reference:{ref_id}"):
        refcache.discard(ref_id)


def _publish_reference(
    refcache: Any, ref_id: str, node_out: Path, instead: dict[str, bytes | None], private: list[str]
) -> None:
    with _io_lock(f"reference:{ref_id}"):
        refcache.publish(ref_id, node_out, instead=instead, private=private)


def _folders_of_the_run(inputs: dict[str, Any], *folders: Any) -> list[str]:
    """How a path in a folder of this run or of one of its input files begins.

    Only the person who runs the step knows these folders; a shared result may
    not name them.
    """
    places = {str(folder) for folder in folders if folder}
    places.update(os.path.dirname(text) for text in _texts(list(inputs.values())) if os.path.isabs(text))
    # A tool may note the place a link leads to.
    places.update([os.path.realpath(place) for place in places])
    return sorted(
        os.path.join(place, "") for place in places if os.path.isabs(place) and place != os.path.dirname(place)
    )


def _check_outputs(node_class: type[CommandNode], inputs: dict[str, Any], outputs: list[Path]) -> None:
    """Raise unless every required output is there and the node finds them usable.

    Existence is not correctness: a bowtie2 index directory can exist and
    still lack a complete sibling set.
    """
    missing = [path for path in node_class.REQUIRED_OUTPUT_PATHS(inputs, outputs) if not path.exists()]
    if missing:
        raise RuntimeError(
            f"Command completed but did not create expected output(s): {', '.join(str(path) for path in missing)}"
        )
    node_class.VERIFY_OUTPUTS(inputs, outputs)


def _has_output_check(node_class: type[CommandNode]) -> bool:
    """Whether the node looks at its outputs itself, beyond asking that they exist."""
    return any(
        inspect.getattr_static(node_class, hook) is not inspect.getattr_static(CommandNode, hook)
        for hook in ("REQUIRED_OUTPUT_PATHS", "VERIFY_OUTPUTS")
    )


def _has_file_check(node_class: type[CommandNode]) -> bool:
    """Whether the node looks into its input files before its command; every other one needs no pool thread."""
    return inspect.getattr_static(node_class, "CHECK_FILES") is not inspect.getattr_static(CommandNode, "CHECK_FILES")


def _remove_paths(paths: list[Path]) -> None:
    for path in paths:
        try:
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
        except OSError:
            pass


async def _running_tool_version(node_class: type[CommandNode], context: Any, cwd: Path) -> str | None:
    """The version the step's tool gives itself, or None when it does not say.

    ``VERSION`` is the release the step was written for. What runs is what the
    workflow's environment or the PATH holds, so the program is asked, and it
    is started the way the step starts it.
    """
    if not node_class.TOOL_VERSION_COMMAND:
        return None
    if context is not None and hasattr(context, "run_command"):
        # Not in the log of the step: BWA has no option for this and answers
        # with its usage and a failing exit code.
        asking = copy.copy(context)
        asking.emit = lambda *_event: None
        start = asking.run_command
    else:
        from bionodulo.execution.subprocess_runner import run_subprocess

        start = run_subprocess
    try:
        answer = await start(
            list(node_class.TOOL_VERSION_COMMAND),
            env=node_class.ENV_VARS or None,
            cwd=cwd,
            timeout=120,
            stdout_path=os.devnull,
            stderr_path=os.devnull,
        )
        said = f"{answer.get('stdout', '')}\n{answer.get('stderr', '')}"
    except NodeExitCodeError as exc:
        said = exc.stderr_tail
    found = re.search(node_class.TOOL_VERSION_PATTERN, said, re.MULTILINE)
    if found is None:
        # Said aloud: the step would otherwise never share an index again and nobody would know why.
        logger.warning(
            "[%s] shared reference store not used: %s did not say its version",
            node_class.NODE_ID, node_class.TOOL_VERSION_COMMAND[0],
        )
        return None
    return found.group(1)


async def _shared_reference_id(
    node_class: type[CommandNode], inputs: dict[str, Any], context: Any, cwd: Path
) -> tuple[str | None, str | None]:
    """The id of the step's result in the shared reference store and the tool version in it.

    No id where the step does not use the store, the store is not configured or
    what the result is made from cannot be told: the step then neither reads
    nor writes it. Never fails the step.
    """
    if next(owner for owner in node_class.__mro__ if "reference_cache_id" in vars(owner)) is BaseNode:
        return None, None
    try:
        from bionodulo.execution import reference_cache

        if not reference_cache.cache_enabled():
            return None, None
        tool_version = await _running_tool_version(node_class, context, cwd)
        # Off the loop: it reads whole genomes.
        return await asyncio.to_thread(node_class.reference_cache_id, inputs, tool_version), tool_version
    except Exception as exc:  # noqa: BLE001 — a store nobody can use must not break a run
        logger.info("[%s] shared reference store not used: %s", node_class.NODE_ID, exc)
        return None, None


_Run = TypeVar("_Run", bound=Callable[..., Any])


def only_runs_its_command(run: _Run) -> _Run:
    """Say of a ``run`` method that it starts what :meth:`CommandNode.run` starts, once, and changes nothing about it.

    It may name the outputs, as ``MAP_PLANNED_OUTPUTS`` or
    ``OUTPUTS_BEFORE_THE_RUN`` do, and write into the log. An exported
    pipeline then runs the command without BioNodulo. It is said of this very
    method: a class that changes ``run`` says it anew, or the engine runs it.
    """
    setattr(run, "only_runs_its_command", True)
    return run


def runs_as_its_command(node_class: Any) -> bool:
    """Whether a run of *node_class* is the run of :class:`CommandNode`, with no more than names and notes around it."""
    for owner in getattr(node_class, "__mro__", ()):
        if owner is CommandNode:
            return True
        run = vars(owner).get("run")
        if run is not None and not getattr(run, "only_runs_its_command", False):
            return False
        if run is not None and "super" not in run.__code__.co_names:
            return True  # It calls CommandNode.run itself, past the classes between.
    return False


class CommandNode(BaseNode):
    """Base class for nodes that execute external bioinformatics commands.

    Subclasses define a COMMAND template that gets rendered with input values
    and executed via the workflow context.
    """

    # Template command as list of strings with {params.name} placeholders
    COMMAND: ClassVar[list[str]] = []
    """Command template, e.g. ["fastqc", "--threads", "{params.threads}", "{inputs.reads}"]."""

    # Shell execution settings
    SHELL: ClassVar[bool] = False
    """If True, execute command through a shell interpreter."""

    # Working directory override
    WORKING_DIR: ClassVar[Optional[str]] = None
    """Optional working directory for command execution."""

    RUN_IN_NODE_OUTPUT_DIR: ClassVar[bool] = False
    """Run commands in the node output directory when a tool writes cwd-relative files."""

    # Environment variable overrides
    ENV_VARS: ClassVar[dict[str, str]] = {}
    """Additional environment variables for the command."""

    TOOL_VERSION_COMMAND: ClassVar[tuple[str, ...]] = ()
    """Command that makes the tool say its version, for a node with a :meth:`reference_cache_id`."""

    TOOL_VERSION_PATTERN: ClassVar[str] = ""
    """Regular expression whose first group is the version in what that command prints."""

    STDOUT_OUTPUT_INDEX: ClassVar[int | None] = None
    """Optional planned-output index that receives the command's stdout."""

    STDERR_OUTPUT_INDEX: ClassVar[int | None] = None
    """Optional planned-output index that receives the command's stderr."""

    # Without ClassVar, as the contracts that had such a table first declare it: a type checker takes no mix.
    OUTPUT_NAME_BY_BASENAME: dict[str, str] = {}
    """The last part of each path PLAN_OUTPUTS can plan, and the output that file belongs to.

    Declare it when the settings decide which files are written: without it a file belongs to the output at its
    position, and that is another output as soon as one before it is left out. Two files of one output reach it as a
    list. A node whose file names vary with its inputs declares a class method ``MAP_PLANNED_OUTPUTS(planned_paths)``
    instead, which returns the paths by output name.
    """

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str | list[str]:
        """Render the COMMAND template with actual input values.

        A token that is exactly one placeholder becomes one argument per value
        (several for a list, none for an unset value). A placeholder embedded in
        a longer token takes exactly one value; a list or an unset value there
        raises NodeConfigError instead of producing a malformed argument. A
        placeholder takes a value only for an input the type declares
        (required, optional or hidden) or for the engine's ``output``.

        In a shell node every value stays an argument: see
        :func:`_render_template_token` for text that mixes a value with the
        template's own shell syntax.
        """
        names = _template_names(cls)
        shell = bool(cls.SHELL)
        rendered: list[str] = []
        for token in cls.COMMAND:
            whole = _PLACEHOLDER_RE.fullmatch(token)
            if whole is not None:
                is_placeholder, value = _placeholder_value(whole, inputs, names)
                if is_placeholder:
                    if isinstance(value, (list, tuple)):
                        rendered.extend(ValueText(item) for item in value)
                    elif value is not None and (text := _format_scalar(value)):
                        rendered.append(ValueText(text))
                    continue
            filled = _render_template_token(cls, token, inputs, names, shell)
            if filled is not None:
                rendered.append(filled)
        return rendered

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        """Plan output paths and create the node's output directory."""
        paths = super().PLAN_OUTPUTS(inputs, output_dir)
        (Path(output_dir) / cls.NODE_ID).mkdir(parents=True, exist_ok=True)
        return paths

    @classmethod
    def REQUIRED_OUTPUT_PATHS(
        cls,
        inputs: dict[str, Any],
        outputs: list[Path],
    ) -> list[Path]:
        """Return the planned paths that must be created for success.

        Most commands have a fixed artifact set, so every planned path is
        required by default.  A source tool may, however, conditionally omit
        an artifact after inspecting its inputs (for example, a plot emitted
        only when enough usable samples remain).  Such a node can override
        this hook while keeping the rest of the command execution and
        fail-closed checks unchanged.
        """
        return outputs

    @classmethod
    def CHECK_FILES(cls, inputs: dict[str, Any]) -> None:
        """Raise when an input file lacks what another input asks it for, such as a column.

        Runs on inputs that are valid by themselves, before :meth:`PREPARE_EXECUTION`
        and off the event loop, because a file can be large.
        """
        return None

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        """Prepare deterministic artifacts or inputs before command rendering."""
        return None

    @classmethod
    def SHARED_CHANGES(cls, inputs: dict[str, Any], node_out: Path) -> dict[str, bytes | None]:
        """Files of the result that others get with another content, or not at all (None).

        For a node with a :meth:`reference_cache_id` whose tool writes the
        paths it was given into its result. The names are relative to
        ``node_out``, which stays as it is: the change goes into the shared
        store only. A result that still names a folder of the run is not shared.
        """
        return {}

    @classmethod
    def VERIFY_OUTPUTS(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        """Assert the produced outputs are actually usable. Raise if they are not.

        Runs after the existence check and before the reference cache is written,
        and on what comes out of that cache, which is built again when this raises.
        Override when existence is weaker than correctness — an index directory
        can exist while missing half its sibling files. A node that publishes to
        the shared cache should verify here rather than after `run()` returns,
        because by then the result has already been offered to every other user.
        """
        return None

    async def run(self, **kwargs: Any) -> Union[tuple[Any, ...], dict[str, Any]]:
        """Execute the command via the workflow context.

        Args:
            **kwargs: Input values from connected upstream nodes.

        Returns:
            Tuple or dict of output values matching RETURN_TYPES.
        """
        # Resolve context from kwargs
        context = kwargs.pop("context", None)
        output_dir = kwargs.pop("output_dir", None)
        if output_dir is None and context is not None:
            output_dir = getattr(context, "node_dir", ".")

        real_output_dir = output_dir
        symlink: Path | None = None
        temp_workspace: tempfile.TemporaryDirectory[str] | None = None
        # Some bioinformatics tools crash when paths contain spaces.
        # Create a temporary symlink to a space-free path for command execution,
        # while keeping the real output_dir for planning returns.
        if output_dir is not None and " " in str(output_dir):
            real_output_path = Path(output_dir)
            real_output_path.mkdir(parents=True, exist_ok=True)
            temp_workspace = tempfile.TemporaryDirectory(prefix=f"{self.__class__.NODE_ID}_")
            symlink = Path(temp_workspace.name) / "out"
            try:
                os.symlink(str(real_output_path), symlink, target_is_directory=True)
                output_dir = symlink
            except OSError:
                temp_workspace.cleanup()
                temp_workspace = None
                symlink = None

        # Compute the node's output directory (where PLAN_OUTPUTS places files).
        # Use this for command rendering so that commands which write to
        # {output}/filename end up in the same directory as the planned outputs.
        node_out = Path(output_dir) / self.__class__.NODE_ID if output_dir else Path(".")
        node_out.mkdir(parents=True, exist_ok=True)

        # Inject back so render_command sees {output} and {output_dir}
        kwargs["output"] = str(node_out)
        kwargs["output_dir"] = str(node_out)

        # --- Shared reference-data cache (perf §15 #3) ---------------------------
        # Index-building nodes (STAR/kraken/cellranger) override reference_cache_id
        # to opt in. On a cache HIT we populate node_out from the shared store and
        # SKIP the (30+ min) build; on a miss we build normally then publish the
        # result for every later run (any user). No-op unless the cache is
        # configured (REFERENCE_CACHE_BUCKET) and the node opts in.
        staged_from_cache = False
        staged_paths: list[Path] = []
        ref_id, tool_version = await _shared_reference_id(
            self.__class__, kwargs, context, Path(output_dir or ".")
        )
        # PREPARE_EXECUTION may point an input at a copy in the step's own folder.
        given_inputs = dict(kwargs)
        if ref_id:
            try:
                from bionodulo.execution import reference_cache as _refcache

                # Download, unpack and copy of a multi-GB index: off the loop,
                # so concurrently running branches keep making progress.
                created = await asyncio.to_thread(_stage_cached_reference, _refcache, ref_id, node_out)
                if created is not None:
                    staged_paths = created
                    staged_from_cache = True
                    logger.info(
                        "[%s] reference cache HIT %s — skipping build",
                        self.__class__.NODE_ID, ref_id,
                    )
            except Exception as exc:  # noqa: BLE001 — miss/error → build normally
                logger.info("[%s] reference cache stage skipped: %s",
                            self.__class__.NODE_ID, exc)

        try:
            # Validate inputs
            validation = self.__class__.VALIDATE_INPUTS(kwargs)
            if validation is not True:
                raise ValueError(f"Input validation failed: {validation}")

            # Plan outputs using the REAL output dir so returned paths are stable.
            # Preparation may use those paths and update inputs consumed by rendering.
            outputs = self.__class__.PLAN_OUTPUTS(kwargs, real_output_dir)

            # Trust, but verify what we staged. A cache entry that does not hold
            # a usable reference would otherwise skip the build forever: every
            # run stages it, skips, and fails, so nothing ever republishes a good
            # one. Treating a bad entry as a miss makes that self-healing —
            # this run rebuilds and overwrites it — and it repairs entries
            # poisoned before this check existed, without any manual purge.
            if staged_from_cache:
                try:
                    await asyncio.to_thread(_check_outputs, self.__class__, kwargs, outputs)
                except Exception as exc:  # noqa: BLE001 — bad entry → rebuild
                    logger.warning(
                        "[%s] cached reference %s is unusable (%s); rebuilding",
                        self.__class__.NODE_ID, ref_id, exc,
                    )
                    await asyncio.to_thread(_discard_staged, _refcache, ref_id, staged_paths)
                    staged_paths = []
                    staged_from_cache = False
            stdout_output_index = self.__class__.STDOUT_OUTPUT_INDEX
            stderr_output_index = self.__class__.STDERR_OUTPUT_INDEX
            stdout_path: Path | None = None
            stderr_path: Path | None = None
            if stdout_output_index is not None:
                if (
                    isinstance(stdout_output_index, bool)
                    or not isinstance(stdout_output_index, int)
                    or not 0 <= stdout_output_index < len(outputs)
                ):
                    raise ValueError(
                        f"{self.__class__.NODE_ID}.STDOUT_OUTPUT_INDEX "
                        f"{stdout_output_index!r} is invalid for {len(outputs)} planned output(s)"
                    )
                stdout_path = outputs[stdout_output_index]
            if stderr_output_index is not None:
                if (
                    isinstance(stderr_output_index, bool)
                    or not isinstance(stderr_output_index, int)
                    or not 0 <= stderr_output_index < len(outputs)
                ):
                    raise ValueError(
                        f"{self.__class__.NODE_ID}.STDERR_OUTPUT_INDEX "
                        f"{stderr_output_index!r} is invalid for {len(outputs)} planned output(s)"
                    )
                stderr_path = outputs[stderr_output_index]
            if stdout_path is not None and stderr_path == stdout_path:
                raise ValueError(
                    f"{self.__class__.NODE_ID} cannot capture stdout and stderr "
                    "to the same planned output"
                )

            prepare_outputs = outputs
            if symlink is not None:
                real_output_path = Path(real_output_dir)
                execution_output_path = Path(output_dir)
                prepare_outputs = []
                for path in outputs:
                    try:
                        relative_path = path.relative_to(real_output_path)
                    except ValueError:
                        prepare_outputs.append(path)
                    else:
                        prepare_outputs.append(execution_output_path / relative_path)

            # --- Vendor-only binaries (no conda package exists) ------------------
            # A node declaring ENVIRONMENT["provisioning"] == "external_worker_binary"
            # needs its tarball fetched and put on PATH; without this the tool is
            # simply absent and the run dies as exit 127, naming nothing. Raises on
            # failure rather than letting that happen. Only such a node can block
            # here, so every other node resolves its env without waiting for a
            # pool thread that may be busy with other nodes' bodies.
            from bionodulo.execution import external_binary

            env_vars = self.__class__.ENV_VARS or None
            if external_binary.spec_for(self.__class__) is None:
                node_env = external_binary.env_with_binary(self.__class__, env_vars)
            else:
                node_env = await asyncio.to_thread(external_binary.env_with_binary, self.__class__, env_vars)

            if _has_file_check(self.__class__):
                await asyncio.to_thread(self.__class__.CHECK_FILES, kwargs)
            self.__class__.PREPARE_EXECUTION(kwargs, prepare_outputs)

            # Render command from the prepared inputs. A shell node's list is
            # joined with its values quoted and its own operators bare; what is
            # shown for it is made from the list, masked before quoting.
            cmd, shown_cmd = render_command_for_run(self.__class__, kwargs)
            if not cmd:
                raise RuntimeError(f"No command rendered for {self.__class__.NODE_ID}")
            if isinstance(cmd, str):
                cmd = PosixShellText(cmd)
            # The general rules find a password by an option, a name or a URL
            # around it; a value this step passes as a plain argument only the
            # values themselves tell, as in the dry run's preview. Masked
            # first, so what is shown, logged and quoted afterwards holds no
            # value of a secret parameter (in the line of a shell node's list
            # it is masked already). The process gets ``cmd`` as it is.
            ordinary = ORDINARY_VALUES_UNDER_SECRET_NAMES.get(self.__class__.NODE_ID, ())
            known = redact_known_values(shown_cmd or cmd, kwargs, ordinary=ordinary)
            shown_line = known if isinstance(known, str) else display_command(known)
            # An argument list that runs inside an environment is shown with
            # that environment's prefix, which a line given here would replace:
            # give one only where the values have something to hide.
            shown_for_run = shown_line if isinstance(known, str) or known != list(cmd) else None

            cwd = self.__class__.WORKING_DIR or (
                str(node_out) if self.__class__.RUN_IN_NODE_OUTPUT_DIR else output_dir
            )
            if staged_from_cache:
                # Reference restored from the shared cache — skip the build.
                logger.info("[%s] using cached reference; skipping command",
                            self.__class__.NODE_ID)
                result = {"returncode": 0, "stdout": "", "stderr": ""}
            else:
                logger.info("[%s] Executing: %s", self.__class__.NODE_ID, redact_error_text(shown_line))

                # Execute via context if available
                if context is not None and hasattr(context, "run_command"):
                    command_kwargs: dict[str, Any] = {"env": node_env, "cwd": cwd}
                    if shown_for_run is not None:
                        command_kwargs["shown_cmd"] = shown_for_run
                    if stdout_path is not None:
                        command_kwargs["stdout_path"] = stdout_path
                    if stderr_path is not None:
                        command_kwargs["stderr_path"] = stderr_path
                    result = await context.run_command(cmd, **command_kwargs)
                else:
                    # Fallback: direct subprocess execution via run_subprocess
                    # for consistency and proper shell handling.
                    from bionodulo.execution.subprocess_runner import run_subprocess
                    result = await run_subprocess(
                        cmd,
                        env=node_env,
                        cwd=cwd,
                        stdout_path=(
                            stdout_path
                            if stdout_path is not None
                            else Path(output_dir) / "stdout.log" if output_dir else None
                        ),
                        stderr_path=(
                            stderr_path
                            if stderr_path is not None
                            else Path(output_dir) / "stderr.log" if output_dir else None
                        ),
                        shown_cmd=shown_for_run,
                    )

            if result.get("returncode", 0) != 0:
                stderr = result.get("stderr", "")
                raise RuntimeError(
                    f"Command failed (exit {result.get('returncode')}): {stderr[:500]}"
                )

            # Runs before publishing so a node can veto its own result. A check of
            # the node's own may read a large index, so it leaves the loop free;
            # every other node ends without waiting for a pool thread.
            if _has_output_check(self.__class__):
                await asyncio.to_thread(_check_outputs, self.__class__, kwargs, outputs)
            else:
                _check_outputs(self.__class__, kwargs, outputs)

            # Publish a freshly-built reference to the shared cache so every later
            # run (any user) stages it instead of rebuilding. Best-effort.
            #
            # This MUST stay after the checks above. A cache entry is shared by
            # every user, and staging one skips the build entirely — so an entry
            # that does not hold a usable reference poisons every later run, and
            # the damage is self-perpetuating because those runs skip the build
            # that would have replaced it. Publishing on exit-0 alone is how
            # ChIP-Seq's bowtie2 index broke: a build that returned 0 without
            # writing a complete index got cached, and every later run then failed
            # in ~3s with no bowtie2-build subprocess at all.
            #
            # The files are read once more first: the build took them after the id
            # was made, and one that changed in between is not what the id says.
            if ref_id and not staged_from_cache:
                try:
                    from bionodulo.execution import reference_cache as _refcache

                    built_from = await asyncio.to_thread(self.__class__.reference_cache_id, kwargs, tool_version)
                    if built_from == ref_id:
                        await asyncio.to_thread(
                            _publish_reference, _refcache, ref_id, node_out,
                            self.__class__.SHARED_CHANGES(kwargs, node_out),
                            _folders_of_the_run(
                                given_inputs, output_dir, real_output_dir, getattr(context, "workspace_dir", None)
                            ),
                        )
                    else:
                        logger.warning(
                            "[%s] an input changed while the reference was built; it is not shared",
                            self.__class__.NODE_ID,
                        )
                except Exception as exc:  # noqa: BLE001 — publish is best-effort
                    logger.info("[%s] reference cache publish skipped: %s",
                                self.__class__.NODE_ID, exc)

            # Return output paths as tuple
            if len(outputs) == 1:
                return (str(outputs[0]),)
            return tuple(str(p) for p in outputs)
        finally:
            if symlink is not None:
                try:
                    symlink.unlink()
                except OSError:
                    pass
            if temp_workspace is not None:
                temp_workspace.cleanup()
