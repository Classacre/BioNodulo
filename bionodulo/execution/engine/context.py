"""What a node's ``run()`` is handed: the run, the step's folder, and how to start a command in it."""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from bionodulo.core.config import named_as_in
from bionodulo.core.credentials import merge_api_secrets, redact_error_text
from bionodulo.execution.engine.attempts import FinishedSteps
from bionodulo.execution.engine.env_prefix import (
    WorkflowEnv,
    missing_environment_reason,
    tool_bin_dirs_for_node,
)
from bionodulo.execution.errors import EnvironmentMissingError
from bionodulo.execution.events import LOG, PREVIEW
from bionodulo.execution.posix_shell import posix_shell_arguments, posix_shell_program
from bionodulo.execution.subprocess_runner import display_command, run_subprocess

if TYPE_CHECKING:
    from bionodulo.execution.engine.made_from import FilesRead, FilledIn
    from bionodulo.execution.engine.mute_bypass import MissingResult
    from bionodulo.execution.known_credentials import TypedCredentials


@dataclass
class ExecutionContext:
    """Runtime context passed to each node's ``run()`` method.

    Attributes:
        run_id: Unique identifier for this workflow run.
        node_id: The node's identifier in the workflow graph.
        node_type: The node's type string.
        node_dir: Working directory for this node's execution.
        params: Resolved parameters for the node.
        api_secrets: Dictionary of resolved API secrets.
        emit: Callback for emitting WebSocket events.
        cancel_event: Asyncio event that signals cancellation.
        env_prefix: Optional command prefix for environment isolation
            (e.g. ["pixi", "run", "-e", "qc", "--"]).
        run_metadata: Mutable metadata for the whole workflow run.
        executor: The active workflow executor instance.
        registry: The active node registry for type resolution.
        workflow_env: The run's environment decision, handed on to the
            nodes of loop and try/catch bodies and to a subgraph's inner run.
        scope_tags: Where this node runs (``scope``, and ``scoped_id`` when
            it does not run in the run's own graph), as its events say it.
        finished_steps: What finished below the outermost subgraph this node
            is or runs in, over all its attempts; handed on to its inner run.
        typed: Hides what a person typed as a credential, for a node that
            writes the record of the run into a file.
        force: Whether a person asked for a new result of this node: the run
            goes without the cache, or this node or one around it is forced.
            A node that runs others itself hands it on to them.
        input_keys: For a node that runs a workflow, the key of what is linked
            into each of its inputs (see :mod:`~bionodulo.execution.engine.made_from`).
        filled_in: What the Sub-Workflow step around this run wrote into its
            workflow; a node that runs a workflow hands it on.
        inside: What the steps this node runs itself were made from, by pass,
            branch or inner run. It is part of the key the node hands on.
        files_read: Where the files are noted that the step of the run's own
            graph this node is or runs in reads, for a later resume. None when
            the run saves no checkpoint.
        made_from: For a step that saves a checkpoint, what the value it saves
            was made from (:func:`~bionodulo.execution.engine.resume_check.record_of`).
        missing_results: For a report, the links into it that brought nothing
            (:func:`~bionodulo.execution.engine.mute_bypass.missing_results`).
        commands_running: How many commands of this node run now, in whatever
            task it started them: a stopped run lets them end before the node.
    """

    run_id: str
    node_id: str
    node_type: str
    node_dir: Path
    workspace_dir: Path
    params: dict[str, Any]
    api_secrets: dict[str, str]
    emit: Callable[[str, dict[str, Any]], None]
    cancel_event: asyncio.Event
    env_prefix: list[str] = field(default_factory=list)
    run_metadata: dict[str, Any] = field(default_factory=dict)
    executor: Any | None = None
    registry: Any | None = field(default=None, repr=False)
    hpc_backend: Any | None = field(default=None, repr=False)
    workflow_env: WorkflowEnv | None = field(default=None, repr=False)
    scope_tags: dict[str, Any] = field(default_factory=dict, repr=False)
    finished_steps: FinishedSteps = field(default_factory=FinishedSteps, repr=False)
    typed: TypedCredentials | None = field(default=None, repr=False)
    force: bool = False
    input_keys: dict[str, str | None] = field(default_factory=dict, repr=False)
    filled_in: FilledIn | None = field(default=None, repr=False)
    inside: dict[str, Any] = field(default_factory=dict, repr=False)
    files_read: FilesRead | None = field(default=None, repr=False)
    made_from: Callable[[], dict[str, Any]] | None = field(default=None, repr=False)
    missing_results: list[MissingResult] = field(default_factory=list, repr=False)
    commands_running: int = field(default=0, repr=False)

    # Mutable state set during execution
    _previews: list[dict[str, Any]] = field(default_factory=list, repr=False)

    @property
    def scoped_id(self) -> str:
        """This node's id behind the loop passes, try/catch branches and subgraphs it runs in."""
        return str(self.scope_tags.get("scoped_id") or self.node_id)

    def key_into(self, port: str) -> str | None:
        """The key of what this node was given on *port*, None when that has none.

        A value typed there has none, unless a Sub-Workflow step around this run wrote it.
        """
        if port in self.input_keys or self.filled_in is None:
            return self.input_keys.get(port)
        return self.filled_in.key_for(self.node_id)

    def log(self, level: str, message: str) -> None:
        """Emit a log message for this node."""
        self.emit(LOG, {"node_id": self.node_id, "level": level, "message": message})

    def resolve_secret(self, key: str) -> str | None:
        """Resolve an API secret by *key*, whose case says nothing where no secret has exactly this name."""
        if key in self.api_secrets:
            return self.api_secrets[key]
        wanted = key.casefold()
        return next((value for name, value in self.api_secrets.items() if name.casefold() == wanted), None)

    def hide_credentials(self, text: str) -> str:
        """*text*, which quotes an error, without the credentials that are recognised in it or known to this run."""
        return redact_error_text(text) if self.typed is None else self.typed.hide(text)

    def register_preview(self, path: str | Path, label: str | None = None) -> None:
        """Register a file as a previewable artifact."""
        preview = {
            "path": str(path),
            "label": label or Path(path).name,
            "node_id": self.node_id,
        }
        self._previews.append(preview)
        self.announce_preview(preview)

    def announce_preview(self, preview: dict[str, Any]) -> None:
        """Tell the clients of *preview*, and which node of which subgraph, pass or branch it belongs to."""
        self.emit(PREVIEW, {**preview, **self.scope_tags})

    def forget_previews(self) -> None:
        """Take back what a failed attempt registered: its files are deleted before the next one starts."""
        self._previews.clear()

    @staticmethod
    def _wrap_with_env_prefix(
        cmd: str | list[str],
        env_prefix: list[str],
        *,
        shell: str = "bash",
    ) -> str | list[str]:
        """Run ``cmd`` under ``env_prefix`` without letting it escape.

        ``env_prefix`` is an argv prefix ending in ``--`` (``pixi run ... --``).
        A SHELL=True node returns its command as a *string* that may contain
        shell operators. Concatenating that string after the prefix lets the
        OUTER shell split on those operators, so only the first segment runs
        inside the environment and everything after ``&&``/``|``/``;`` runs
        outside it — where the tools do not exist. In production that turned

            export FC_PATH=$(command -v featureCounts) && featureCounts ...

        into ``pixi run -- export ...`` (exit 127, no such binary) followed by a
        featureCounts call outside the environment.

        Pass the whole shell command as ONE argument to a shell that itself runs
        inside the prefix, so the operators are interpreted in there.

        The result is an argument list, started without a shell. Joined into
        one line with POSIX quoting it would go to the platform's shell, which
        on Windows is cmd.exe: cmd.exe does not read single quotes, so the
        quoted pixi path was no program name and an "&" inside the command
        ended the line there.

        ``shell`` is the POSIX shell program (``posix_shell_program()``: the
        full path of Git Bash on Windows, where a bare ``bash`` starts WSL),
        and ``posix_shell_arguments`` says how it is handed the command.
        """
        if not env_prefix:
            return cmd
        if isinstance(cmd, str):
            return [*env_prefix, shell, *posix_shell_arguments(cmd)]
        return env_prefix + list(cmd)

    def _env_with_tool_environments(self, env: dict[str, str] | None) -> dict[str, str] | None:
        """*env* with the run's tool environments in front of the PATH the command inherits.

        A step that runs in the workflow's common environment finds the tools
        of the other steps there. Some of those tools now stand in a named
        environment of their own, so their program folders are put in front of
        the PATH, in the plan's order. ``pixi run`` then puts the common
        environment's own folder before all of them, so such a step finds
        nothing that it did not find before.
        """
        folders = tool_bin_dirs_for_node(self.registry, {"type": self.node_type}, self.workflow_env)
        if not folders:
            return env
        # Variable names are case-insensitive on Windows, where the inherited
        # spelling is "Path": a second spelling beside it would leave to
        # chance which one the child reads.
        name = next((key for key in (env or {}) if key.upper() == "PATH"), None)
        inherited = (env or {}).get(name) if name is not None else os.environ.get("PATH", "")
        parts = [*folders, *([inherited] if inherited else [])]
        return {**(env or {}), name or "PATH": os.pathsep.join(parts)}

    async def run_command(
        self,
        cmd: str | list[str],
        cwd: str | Path | None = None,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
        stdout_path: str | Path | None = None,
        stderr_path: str | Path | None = None,
        stdout_binary: bool = False,
        stdout_max_bytes: int | None = None,
        shown_cmd: str | None = None,
    ) -> dict[str, Any]:
        """Run a subprocess command within this execution context.

        If ``env_prefix`` is set, commands are wrapped for isolated execution.
        Under isolation ``always`` a step whose packages belong in the run's
        environment starts no command while that environment is not
        installed (:func:`missing_environment_reason`). Stream paths default
        to the node's existing ``stdout.log`` and ``stderr.log`` files.
        ``shown_cmd`` is the command line to show for a shell command that
        the caller joined from an argument list and masked before quoting it.
        """
        if not self.env_prefix:
            refused = missing_environment_reason(self.registry, {"type": self.node_type}, self.workflow_env)
            if refused is not None:
                raise EnvironmentMissingError(refused)
        else:
            env = self._env_with_tool_environments(env)
        if stdout_path is None:
            stdout_path = self.node_dir / "stdout.log"
        if stderr_path is None:
            stderr_path = self.node_dir / "stderr.log"

        if self.env_prefix and isinstance(cmd, str):
            # Looking for the shell can wait for a network folder on PATH.
            shell = await asyncio.to_thread(posix_shell_program)
            wrapped_cmd: str | list[str] = self._wrap_with_env_prefix(cmd, self.env_prefix, shell=shell)
            # A shell command wrapped for an environment is shown as one quoted
            # argument of "<shell> -c", without the PATH line in front of it. Its
            # secrets are masked before that quoting, which would hide them from
            # the mask (-u 'a:b c' reads -u '"'"'a:b c'"'"').
            shown_cmd = display_command([*self.env_prefix, shell, "-c", shown_cmd or cmd])
        else:
            wrapped_cmd = self._wrap_with_env_prefix(cmd, self.env_prefix)

        self.commands_running += 1
        try:
            return await run_subprocess(
                cmd=wrapped_cmd,
                cwd=cwd or self.node_dir,
                env=env,
                stdout_path=stdout_path,
                stderr_path=stderr_path,
                emit=self.emit,
                node_id=self.node_id,
                timeout=timeout,
                cancel_event=self.cancel_event,
                **({"stdout_binary": True} if stdout_binary else {}),
                **({"stdout_max_bytes": stdout_max_bytes} if stdout_max_bytes is not None else {}),
                shown_cmd=shown_cmd,
            )
        finally:
            self.commands_running -= 1


def api_secrets_for_options(settings: Any, options: dict[str, Any]) -> dict[str, str]:
    configured = getattr(settings, "api_secrets", None) or {}
    option_secrets = options.get("api_secrets", {})
    return merge_api_secrets(
        configured, named_as_in(configured, option_secrets) if isinstance(option_secrets, dict) else {}
    )
