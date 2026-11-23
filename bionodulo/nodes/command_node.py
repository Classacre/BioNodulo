"""CommandNode class - wraps external bioinformatics tools.

Provides template-based command rendering, output planning, and execution
via the workflow context.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import shlex
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any, ClassVar, Optional, Union

from bionodulo.core.credentials import redact_argument_list, redact_error_text
from bionodulo.execution.subprocess_runner import display_command, quote_shown_argument
from bionodulo.nodes.base import BaseNode

logger = logging.getLogger(__name__)

# Shell metacharacters that must NOT be quoted when building a shell command string.
_SHELL_METACHARS = {">", ">>", "|", "||", "&&", ";", "<", "<<", "$(", "${", "`", "&"}
# Those of them that end one command and start the next.
_COMMAND_SEPARATORS = {"|", "||", "&&", ";", "&"}
_FD_REDIRECT_RE = re.compile(r"^\d*(?:<>|>>|>|<|>&|<&|&>)[^\s]*$")
# Process substitution ( <(...) / >(...) ) is emitted by node templates with any
# embedded user value already shlex-quoted inside, so the whole construct must
# stay bare for bash to interpret it.
_PROCESS_SUB_RE = re.compile(r"^[<>]\(.*\)$")


def _is_shell_operator(token: str) -> bool:
    return bool(token in _SHELL_METACHARS or _FD_REDIRECT_RE.match(token) or _PROCESS_SUB_RE.match(token))


def _shown_shell_command(cmd: list[str]) -> str:
    """The command line ``_shell_join`` writes, as it is shown in logs and error messages.

    The arguments of each command are masked before they are quoted
    (``redact_argument_list``): once ``--user=alice:two words`` reads
    ``'--user=alice:two words'``, the text rules no longer find its password.
    """
    shown: list[str] = []
    command: list[str] = []
    for token in [*cmd, ";"]:
        if token not in _COMMAND_SEPARATORS:
            command.append(token)
            continue
        shown += [
            masked if _is_shell_operator(argument) else quote_shown_argument(masked)
            for argument, masked in zip(command, redact_argument_list(command))
        ]
        shown.append(token)
        command = []
    return " ".join(shown[:-1])


def _shell_join(cmd: list[str]) -> str:
    """Join a command list into a shell-safe string.

    Every token is quoted with ``shlex.quote()`` EXCEPT the exact operator
    tokens the node's own template emits: a token that is precisely a known shell
    metacharacter, matches the strict FD-redirect pattern (e.g. ``2>``, ``>>``),
    or is a full process-substitution construct (``<(...)`` / ``>(...)``).
    Previously any token merely *starting* with a metacharacter was left bare
    (audit LOW), which would pass e.g. ``>foo;bar`` through unquoted. Anchoring to
    exact/whole-construct matches keeps the intended operators working while
    ensuring nothing else escapes quoting.
    """
    return " ".join(token if _is_shell_operator(token) else shlex.quote(token) for token in cmd)


class NodeConfigError(ValueError):
    """A node's parameters cannot be rendered into its command template.

    Carries a taxonomy ``code`` like ``bionodulo.execution.errors.NodeError``
    without subclassing it: importing ``bionodulo.execution`` here would be
    circular.
    """

    code = "node_config"


# ``{output}``, ``{inputs.NAME}``, ``{params.NAME}`` or a bare ``{NAME}``.
_PLACEHOLDER_RE = re.compile(r"\{(?:(inputs|params)\.)?([^{}\s]+)\}")
_INDEXED_RE = re.compile(r"(\w+)\[\d+\]")


def _placeholder_value(match: re.Match[str], inputs: dict[str, Any]) -> tuple[bool, Any]:
    """Resolve one placeholder; the flag is False when the braces are literal text."""
    namespace, name = match.groups()
    if namespace is None:
        if name in ("output", "output_dir"):
            return True, inputs.get("output", inputs.get("output_dir", "."))
        # Bare braces that name no set input belong to the command itself,
        # e.g. awk '{print}' or a shell ${VAR}.
        value = inputs.get(name)
        # Indexing (``{reads[0]}``) is not template syntax; left literal it would
        # reach the tool as a bogus argument instead of failing here.
        indexed = _INDEXED_RE.fullmatch(name)
        if value is None and indexed is not None and inputs.get(indexed.group(1)) is not None:
            raise NodeConfigError(f"unsupported command placeholder {match.group(0)!r}")
        return value is not None, value
    if not name.isidentifier():
        raise NodeConfigError(f"unsupported command placeholder {match.group(0)!r}")
    return True, inputs.get(name)


def _format_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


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
    """
    with _io_lock(f"reference:{ref_id}"):
        staged = refcache.stage(ref_id)
    if staged is None:
        return None
    node_out.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []
    for item in Path(staged).iterdir():
        dst = node_out / item.name
        if not dst.exists():
            if item.is_dir():
                shutil.copytree(item, dst)
            else:
                shutil.copy2(item, dst)
            created.append(dst)
    return created


def _publish_reference(refcache: Any, ref_id: str, node_out: Path) -> None:
    with _io_lock(f"reference:{ref_id}"):
        refcache.publish(ref_id, node_out)


def _remove_paths(paths: list[Path]) -> None:
    for path in paths:
        try:
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
        except OSError:
            pass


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

    STDOUT_OUTPUT_INDEX: ClassVar[int | None] = None
    """Optional planned-output index that receives the command's stdout."""

    STDERR_OUTPUT_INDEX: ClassVar[int | None] = None
    """Optional planned-output index that receives the command's stderr."""

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str | list[str]:
        """Render the COMMAND template with actual input values.

        A token that is exactly one placeholder becomes one argument per value
        (several for a list, none for an unset value). A placeholder embedded in
        a longer token takes exactly one value; a list or an unset value there
        raises NodeConfigError instead of producing a malformed argument.
        """
        rendered: list[str] = []
        for token in cls.COMMAND:
            whole = _PLACEHOLDER_RE.fullmatch(token)
            if whole is not None:
                is_placeholder, value = _placeholder_value(whole, inputs)
                if is_placeholder:
                    if isinstance(value, (list, tuple)):
                        rendered.extend(str(item) for item in value)
                    elif value is not None and (text := _format_scalar(value)):
                        rendered.append(text)
                    continue

            def _substitute(match: re.Match[str], token: str = token) -> str:
                is_placeholder, value = _placeholder_value(match, inputs)
                if not is_placeholder:
                    return match.group(0)
                if value is None or isinstance(value, (list, tuple)):
                    problem = "has no value" if value is None else "is a list"
                    raise NodeConfigError(
                        f"{cls.NODE_ID}: parameter '{match.group(2)}' {problem}, but the command "
                        f"template embeds it in {token!r}, which takes exactly one value"
                    )
                return _format_scalar(value)

            text = _PLACEHOLDER_RE.sub(_substitute, token)
            if text:
                rendered.append(text)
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
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        """Prepare deterministic artifacts or inputs before command rendering."""
        return None

    @classmethod
    def VERIFY_OUTPUTS(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        """Assert the produced outputs are actually usable. Raise if they are not.

        Runs after the existence check and before the reference cache is written.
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
        ref_id: str | None = None
        staged_from_cache = False
        staged_paths: list[Path] = []
        try:
            ref_id = self.__class__.reference_cache_id(kwargs)
        except Exception:  # noqa: BLE001 — never let a cache-id error break a run
            ref_id = None
        if ref_id:
            try:
                from bionodulo.execution import reference_cache as _refcache

                if _refcache.cache_enabled():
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
                    self.__class__.VERIFY_OUTPUTS(kwargs, outputs)
                except Exception as exc:  # noqa: BLE001 — bad entry → rebuild
                    logger.warning(
                        "[%s] cached reference %s is unusable (%s); rebuilding",
                        self.__class__.NODE_ID, ref_id, exc,
                    )
                    await asyncio.to_thread(_remove_paths, staged_paths)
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

            self.__class__.PREPARE_EXECUTION(kwargs, prepare_outputs)

            # Render command from the prepared inputs.
            cmd: str | list[str] = self.__class__.render_command(kwargs)
            if not cmd:
                raise RuntimeError(f"No command rendered for {self.__class__.NODE_ID}")

            # When SHELL=True, join command list so shell operators (>, |) work.
            # Arguments with whitespace or special chars are safely quoted;
            # shell metacharacters themselves are left bare.
            # What is shown for it is made from the list, masked before quoting.
            shown_cmd: str | None = None
            if getattr(self.__class__, "SHELL", False) and isinstance(cmd, list):
                shown_cmd = _shown_shell_command(cmd)
                cmd = _shell_join(cmd)

            cwd = self.__class__.WORKING_DIR or (
                str(node_out) if self.__class__.RUN_IN_NODE_OUTPUT_DIR else output_dir
            )
            if staged_from_cache:
                # Reference restored from the shared cache — skip the build.
                logger.info("[%s] using cached reference; skipping command",
                            self.__class__.NODE_ID)
                result = {"returncode": 0, "stdout": "", "stderr": ""}
            else:
                logger.info(
                    "[%s] Executing: %s",
                    self.__class__.NODE_ID,
                    redact_error_text(shown_cmd or (cmd if isinstance(cmd, str) else display_command(cmd))),
                )

                # Execute via context if available
                if context is not None and hasattr(context, "run_command"):
                    command_kwargs: dict[str, Any] = {"env": node_env, "cwd": cwd}
                    if shown_cmd is not None:
                        command_kwargs["shown_cmd"] = shown_cmd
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
                        shown_cmd=shown_cmd,
                    )

            if result.get("returncode", 0) != 0:
                stderr = result.get("stderr", "")
                raise RuntimeError(
                    f"Command failed (exit {result.get('returncode')}): {stderr[:500]}"
                )

            required_outputs = self.__class__.REQUIRED_OUTPUT_PATHS(kwargs, outputs)
            missing_outputs = [path for path in required_outputs if not path.exists()]
            if missing_outputs:
                missing = ", ".join(str(path) for path in missing_outputs)
                raise RuntimeError(f"Command completed but did not create expected output(s): {missing}")

            # Node-specific sufficiency check. Existence is not correctness: a
            # bowtie2 index directory can exist and still lack a complete sibling
            # set. Runs before publishing so a node can veto its own result.
            self.__class__.VERIFY_OUTPUTS(kwargs, outputs)

            # Publish a freshly-built reference to the shared cache so every later
            # run (any user) stages it instead of rebuilding. Best-effort.
            #
            # This MUST stay after both checks above. A cache entry is shared by
            # every user, and staging one skips the build entirely — so an entry
            # that does not hold a usable reference poisons every later run, and
            # the damage is self-perpetuating because those runs skip the build
            # that would have replaced it. Publishing on exit-0 alone is how
            # ChIP-Seq's bowtie2 index broke: a build that returned 0 without
            # writing a complete index got cached, and every later run then failed
            # in ~3s with no bowtie2-build subprocess at all.
            if ref_id and not staged_from_cache:
                try:
                    from bionodulo.execution import reference_cache as _refcache

                    if _refcache.cache_enabled():
                        await asyncio.to_thread(_publish_reference, _refcache, ref_id, node_out)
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
