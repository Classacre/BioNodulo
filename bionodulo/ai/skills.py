"""Skill packs for the BioNodulo AI assistant (Claude/ZCode SKILL.md format).

A *skill* is a directory containing a ``SKILL.md`` file: a small YAML
frontmatter block (flat ``key: value`` pairs, at minimum ``name`` and
``description``) followed by a markdown body describing a workflow the
assistant can adopt on demand (literature review, deep research, structure
prediction, replication, ...).

Discovery scans three roots, in precedence order — later roots override
earlier ones *by skill name*:

1. bundled:  ``bionodulo/ai/bundled_skills/`` (ships with the package; the
   Feynman research-agent library lives under the ``feynman/`` prefix, so
   discovery recurses into subdirectories)
2. user:     ``~/.bionodulo/skills/``
3. workspace: ``<workspace_dir>/skills/``

The frontmatter parser is hand-rolled on purpose: skill frontmatter is flat
``key: value`` (optionally quoted), so no PyYAML dependency is taken on for
it, and bodies are never parsed.

SECURITY: skill bodies are PROMPT CONTENT for the LLM only. They are returned
to the model as instructions to read and follow. This module never executes,
imports, compiles, or evaluates anything read from a skill file, and callers
must not either. The optional ``run_feynman`` tool bridges to an external
CLI the *user* installed; it never derives commands from a skill body by
itself.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bionodulo.ai.tool_types import ToolDefinition, ToolParameter
from bionodulo.ai.tool_types import workspace_root as _workspace_root
from bionodulo.core.config import editor_mode_from_env

if TYPE_CHECKING:
    from bionodulo.ai.tools import ToolContext

logger = logging.getLogger(__name__)

BUNDLED_SKILLS_DIR = Path(__file__).resolve().parent / "bundled_skills"
USER_SKILLS_DIR = Path.home() / ".bionodulo" / "skills"

MAX_FEYNMAN_OUTPUT_BYTES = 50 * 1024


# ---------------------------------------------------------------------------
# Frontmatter parsing (hand-rolled; flat key: value only)
# ---------------------------------------------------------------------------


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def parse_skill_md(text: str) -> tuple[dict[str, str], str] | None:
    """Split a SKILL.md into (frontmatter, body). Returns None when malformed."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return None
    frontmatter: dict[str, str] = {}
    closing = None
    for idx in range(1, len(lines)):
        line = lines[idx]
        if line.strip() in ("---", "..."):
            closing = idx
            break
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, raw_value = line.partition(":")
        if not sep or not key.strip():
            return None
        frontmatter[key.strip()] = _unquote(raw_value)
    if closing is None:
        return None
    body = "\n".join(lines[closing + 1 :]).strip()
    return frontmatter, body


# ---------------------------------------------------------------------------
# Skill model + discovery
# ---------------------------------------------------------------------------


@dataclass
class Skill:
    """A discovered skill pack. The body is read lazily on first access."""

    name: str
    description: str
    path: Path
    source: str  # "bundled" | "user" | "workspace"
    _body: str | None = field(default=None, repr=False)

    @property
    def body(self) -> str:
        if self._body is None:
            try:
                text = self.path.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                self._body = ""
                logger.warning("Could not read skill %s: %s", self.path, exc)
                return self._body
            parsed = parse_skill_md(text)
            self._body = parsed[1] if parsed else text
        return self._body

    def summary(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "source": self.source}


#: Discovery cache, keyed by the workspace dir ("" means "no workspace").
SKILL_CACHE: dict[str, dict[str, Skill]] = {}
SKILL_ERRORS: dict[str, list[dict[str, str]]] = {}


def _cache_key(workspace_dir: Path | None) -> str:
    if editor_mode_from_env():
        return "shared-editor-bundled-only"
    return str(workspace_dir.resolve()) if workspace_dir is not None else ""


def _scan_root(root: Path, source: str, skills: dict[str, Skill], errors: list[dict[str, str]]) -> None:
    """Register every ``SKILL.md`` under ``root``; later roots override by name."""
    if not root.is_dir():
        return
    for skill_file in sorted(root.rglob("SKILL.md")):
        if not skill_file.is_file():
            continue
        try:
            text = skill_file.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            errors.append({"path": str(skill_file), "error": str(exc)})
            continue
        parsed = parse_skill_md(text)
        if parsed is None:
            errors.append({"path": str(skill_file), "error": "Missing or malformed frontmatter"})
            continue
        frontmatter, _body = parsed
        name = frontmatter.get("name", "").strip()
        description = frontmatter.get("description", "").strip()
        if not name or not description:
            errors.append(
                {"path": str(skill_file), "error": "Frontmatter must define 'name' and 'description'"}
            )
            continue
        skills[name] = Skill(name=name, description=description, path=skill_file, source=source)


def discover_skills(workspace_dir: Path | None = None) -> dict[str, Skill]:
    """Discover skills across bundled, user, and workspace roots (cached)."""
    key = _cache_key(workspace_dir)
    if key in SKILL_CACHE:
        return SKILL_CACHE[key]
    skills: dict[str, Skill] = {}
    errors: list[dict[str, str]] = []
    _scan_root(BUNDLED_SKILLS_DIR, "bundled", skills, errors)
    if not editor_mode_from_env():
        _scan_root(USER_SKILLS_DIR, "user", skills, errors)
        if workspace_dir is not None:
            _scan_root(Path(workspace_dir) / "skills", "workspace", skills, errors)
    SKILL_CACHE[key] = skills
    SKILL_ERRORS[key] = errors
    return skills


def invalidate_cache(workspace_dir: Path | None = None) -> None:
    """Drop cached discovery (e.g. after import_skills writes new packs)."""
    if workspace_dir is None:
        SKILL_CACHE.clear()
        SKILL_ERRORS.clear()
        return
    SKILL_CACHE.pop(_cache_key(workspace_dir), None)
    SKILL_ERRORS.pop(_cache_key(workspace_dir), None)


def list_skills(workspace_dir: Path | None = None) -> dict[str, Any]:
    """Cheap listing: name/description/source only, no bodies read."""
    workspace = Path(workspace_dir) if workspace_dir is not None else None
    skills = discover_skills(workspace)
    errors = SKILL_ERRORS.get(_cache_key(workspace), [])
    summaries = [skill.summary() for skill in sorted(skills.values(), key=lambda s: s.name)]
    return {"skills": summaries, "count": len(summaries), "errors": errors}


def get_skill(name: str, workspace_dir: Path | None = None) -> Skill | None:
    workspace = Path(workspace_dir) if workspace_dir is not None else None
    return discover_skills(workspace).get(name)


def get_skill_body(name: str, workspace_dir: Path | None = None) -> str | None:
    skill = get_skill(name, workspace_dir)
    return skill.body if skill else None


# ---------------------------------------------------------------------------
# Assistant tools
# ---------------------------------------------------------------------------

_WINDOWS_RESERVED_NAMES = frozenset(
    {"con", "prn", "aux", "nul", "conin$", "conout$"}
    | {f"{device}{number}" for device in ("com", "lpt") for number in "0123456789¹²³"}
)
_NOT_IN_NAMES = frozenset('/\\:<>"|?*')


def plain_name_refusal(name: str) -> str | None:
    """Why ``name`` cannot be the name of one file or folder of its own, or None.

    A name is a single plain path segment on every platform: not empty, ``.``
    or ``..``, without separators, drive or stream colons, characters Windows
    refuses or control characters, not a Windows device name (also with an
    extension), not ending in a dot or space, at most 100 characters.
    """
    if not name or name in {".", ".."}:
        return f"'{name}' is not a usable name."
    if len(name) > 100:
        return "A name may be at most 100 characters long."
    if any(ch in _NOT_IN_NAMES or ord(ch) < 32 or ord(ch) == 127 for ch in name):
        return f"'{name}' is not a usable name: it may not contain separators, ':', '<>\"|?*' or control characters."
    if name[-1] in ". ":
        return f"'{name}' is not a usable name: it may not end in a dot or a space."
    if name.split(".", 1)[0].rstrip(" ").lower() in _WINDOWS_RESERVED_NAMES:
        return f"'{name}' is a reserved device name on Windows; choose another name."
    return None


def _list_skills_tool(ctx: ToolContext, **kwargs: Any) -> dict[str, Any]:
    return list_skills(_workspace_root(ctx))


def _load_skill_tool(ctx: ToolContext, name: str, **kwargs: Any) -> dict[str, Any]:
    skill = get_skill(name, _workspace_root(ctx))
    if skill is None:
        available = sorted(discover_skills(_workspace_root(ctx)))
        return {"error": f"Skill '{name}' not found.", "available": available}
    return {**skill.summary(), "body": skill.body, "path": str(skill.path)}


def _install_skill_folder(source: Path, dest: Path) -> None:
    """Copy a skill folder to ``dest``, replacing a folder there only once the copy is whole.

    The copy is made beside the skills folder and moved into place, so a copy
    that fails part-way leaves the installed skill as it was.
    """
    staging = Path(tempfile.mkdtemp(dir=dest.parent.parent, prefix=".skill-import-"))
    keep_staging = False
    try:
        copied = staging / "new"
        shutil.copytree(source, copied)
        if not os.path.lexists(dest):
            copied.rename(dest)
            return
        replaced = staging / "replaced"
        dest.rename(replaced)
        try:
            copied.rename(dest)
        except OSError:
            try:
                replaced.rename(dest)
            except OSError:
                keep_staging = True
                logger.error("Could not put skill '%s' back; the previous copy is kept in %s", dest.name, replaced)
            raise
    finally:
        if not keep_staging:
            shutil.rmtree(staging, ignore_errors=True)


def _not_just_the_skill(dest: Path, name: str) -> str | None:
    """Why overwrite may not replace ``dest``, or None when it holds exactly the skill ``name``.

    A skills folder may hold a library of skills in subfolders (the bundled
    feynman/ library does), or another skill under this folder name; replacing
    the folder would delete them.
    """
    shown = f"skills/{dest.name}"
    keep = "it was left as it is. Remove it first or choose another name."
    if dest.is_symlink() or not dest.is_dir():
        return f"'{shown}' is not a skill folder; {keep}"
    # Any letter case: discovery on a case-insensitive file system finds skill.md too.
    found: list[Path] = []
    for folder, subfolders, files in os.walk(dest):
        subfolders.sort()
        found += [Path(folder) / file for file in sorted(files) if file.lower() == "skill.md"]
        if len(found) > 10:
            break
    if not found:
        return f"'{shown}' holds no skill; {keep}"
    if len(found) == 1 and found[0].parent == dest:
        try:
            parsed = parse_skill_md(found[0].read_text(encoding="utf-8", errors="replace"))
        except OSError:
            parsed = None
        held = parsed[0].get("name", "").strip() if parsed else ""
        return None if held == name else f"'{shown}' holds the skill '{held}', not '{name}'; {keep}"
    places = [path.parent.relative_to(dest).as_posix() for path in found[:10]]
    listed = ", ".join(dest.name if place == "." else f"{dest.name}/{place}" for place in places)
    return f"'{shown}' holds other skills ({listed}); {keep}"


def _import_skills(ctx: ToolContext, path: str, overwrite: bool | None = False, **kwargs: Any) -> dict[str, Any]:
    """Copy skill pack(s) from ``path`` into the workspace skills directory.

    The source must lie inside the workspace. Each skill's name is one folder
    inside the skills directory, and an existing skill of the same name (that
    folder alone) is replaced only when ``overwrite`` is passed and the folder
    holds exactly that skill.
    """
    workspace = _workspace_root(ctx).resolve()
    source = Path(path).expanduser()
    if not source.is_absolute():
        source = workspace / source
    try:
        source = source.resolve()
        source.relative_to(workspace)
    except (OSError, ValueError):
        return {"error": f"Skills can only be imported from inside the workspace ({workspace})."}
    if not source.exists():
        return {"error": f"Source path does not exist: {path}"}
    if source.is_file():
        if source.name != "SKILL.md":
            return {"error": "Source file must be a SKILL.md (or pass its parent directory)."}
        source = source.parent

    # A directory that is itself a skill, or a tree containing skill dirs.
    candidates = [source] if (source / "SKILL.md").is_file() else sorted(
        {p.parent for p in source.rglob("SKILL.md") if p.is_file()}
    )
    if not candidates:
        return {"error": f"No SKILL.md found under: {path}"}

    skills_root = (workspace / "skills").resolve()
    imported: list[str] = []
    errors: list[dict[str, str]] = []
    for candidate in candidates:
        parsed = None
        try:
            parsed = parse_skill_md((candidate / "SKILL.md").read_text(encoding="utf-8", errors="replace"))
        except OSError as exc:
            errors.append({"path": str(candidate), "error": str(exc)})
            continue
        if parsed is None:
            errors.append({"path": str(candidate), "error": "Missing or malformed frontmatter"})
            continue
        frontmatter, _body = parsed
        name = frontmatter.get("name", "").strip()
        if not name or not frontmatter.get("description", "").strip():
            errors.append({"path": str(candidate), "error": "Frontmatter must define 'name' and 'description'"})
            continue
        # The name becomes one folder directly inside the skills folder, so
        # overwrite can only ever replace that one skill: '.', 'a/..' or a
        # path would name the skills folder itself or somewhere else.
        refusal = plain_name_refusal(name)
        if refusal:
            errors.append({"path": str(candidate), "error": f"Skill name refused: {refusal}"})
            continue
        dest = skills_root / name
        if dest.resolve().parent != skills_root:
            errors.append({"path": str(candidate), "error": f"Skill name '{name}' escapes the workspace skills folder"})
            continue
        origin = candidate.resolve()
        if origin.is_relative_to(dest) or dest.is_relative_to(origin):
            # Replacing the destination would delete the source, or copy a
            # folder into itself.
            errors.append({"path": str(candidate), "error": f"Skill '{name}' would be copied onto itself"})
            continue
        if os.path.lexists(dest) and not overwrite:
            errors.append({"path": str(candidate),
                           "error": f"Skill '{name}' already exists; pass overwrite to replace it"})
            continue
        in_the_way = _not_just_the_skill(dest, name) if os.path.lexists(dest) else None
        if in_the_way:
            errors.append({"path": str(candidate), "error": in_the_way})
            continue
        try:
            skills_root.mkdir(parents=True, exist_ok=True)
            _install_skill_folder(candidate, dest)
        except OSError as exc:
            errors.append({"path": str(candidate), "error": str(exc)})
            continue
        imported.append(name)

    if imported:
        invalidate_cache(workspace)
    result: dict[str, Any] = {"imported": imported, "count": len(imported), "skills_dir": str(skills_root)}
    if errors:
        result["errors"] = errors
    if not imported and errors:
        result["error"] = "No skills could be imported."
    return result


#: The options the bundled skills give the feynman CLI (``feynman alpha ...``)
#: and, for an option that takes one, the values it accepts. Any other
#: argument that starts with '-' would be read as an option, so it is refused.
_FEYNMAN_OPTIONS: dict[str, frozenset[str] | None] = {
    "--mode": frozenset({"semantic", "keyword", "agentic"}),
    "--full-text": None,
    "--clear": None,
    "--list": None,
}
_FEYNMAN_COMMAND_RE = re.compile(r"[a-z][a-z0-9-]{0,39}")
MAX_FEYNMAN_ARGS = 32
MAX_FEYNMAN_ARG_CHARS = 2000
# The node script an npm or pnpm command shim starts: "%dp0%\node_modules\...\cli.js".
_NODE_SHIM_SCRIPT_RE = re.compile(r'"%~?dp0%?\\([^"%]+?\.[cm]?js)"', re.IGNORECASE)


def _feynman_command() -> tuple[list[str] | None, str | None]:
    """The program and leading arguments that start the feynman CLI without a shell.

    Returns ``(None, None)`` when the CLI is not installed and ``(None, reason)``
    when it is installed in a form that cannot be started without a shell.
    """
    found = shutil.which("feynman")
    if found is None:
        return None, None
    if os.name != "nt":
        return [found], None
    path = Path(found)
    if path.suffix.lower() in {".exe", ".com"}:
        return [found], None
    # Windows starts a .cmd or .bat file through cmd.exe, which reads quotes,
    # '&', '|' and '%' inside the arguments as its own syntax. npm and pnpm
    # install the CLI as such a shim around a node script: that script is
    # started with node directly instead, and a shim of any other kind is not
    # run at all.
    shim = path if path.suffix.lower() in {".cmd", ".bat"} else path.with_suffix(".cmd")
    try:
        with shim.open("rb") as handle:
            text = handle.read(64 * 1024).decode("utf-8", errors="replace")
    except OSError:
        text = ""
    scripts = _NODE_SHIM_SCRIPT_RE.findall(text)
    if scripts:
        script = (shim.parent / scripts[-1]).resolve()
        bundled_node = shim.parent / "node.exe"
        node = str(bundled_node) if bundled_node.is_file() else shutil.which("node")
        if script.is_file() and node and Path(node).suffix.lower() == ".exe":
            return [node, str(script)], None
    return None, (
        f"feynman is installed as a Windows command script ({shim.name}), which runs through cmd.exe, so the "
        "assistant does not start it. Install the feynman npm package with node on PATH, or a feynman program "
        "(.exe), or run the command yourself."
    )


def _feynman_argument_refusal(args: list[str]) -> str | None:
    """Why these arguments may not be passed to the feynman CLI, or None."""
    if not args or not _FEYNMAN_COMMAND_RE.fullmatch(args[0]):
        return "The first argument must be a feynman command word such as 'alpha'."
    if len(args) > MAX_FEYNMAN_ARGS:
        return f"At most {MAX_FEYNMAN_ARGS} arguments are passed to feynman."
    option_wanting_value: str | None = None
    for arg in args:
        if len(arg) > MAX_FEYNMAN_ARG_CHARS:
            return f"An argument may be at most {MAX_FEYNMAN_ARG_CHARS} characters long."
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in arg):
            return "Arguments may not contain control characters such as line breaks."
        if option_wanting_value is not None:
            accepted = _FEYNMAN_OPTIONS[option_wanting_value] or frozenset()
            if arg not in accepted:
                return f"{option_wanting_value} takes one of: {', '.join(sorted(accepted))}."
            option_wanting_value = None
        elif arg.startswith("-"):
            if arg not in _FEYNMAN_OPTIONS:
                return (f"'{arg[:40]}' would be read as an option, and it is not one the feynman skills use "
                        f"({', '.join(sorted(_FEYNMAN_OPTIONS))}). Text that starts with '-' cannot be passed.")
            if _FEYNMAN_OPTIONS[arg] is not None:
                option_wanting_value = arg
    if option_wanting_value is not None:
        return f"{option_wanting_value} needs a value."
    return None


async def _run_feynman(
    ctx: ToolContext, args: list[str] | None = None, timeout_s: int = 120, **kwargs: Any,
) -> dict[str, Any]:
    """Run the external ``feynman`` CLI when the user has it installed.

    Some bundled Feynman skills reference ``feynman`` CLI commands. The CLI is
    optional: when it is not on PATH this returns a structured error so the
    assistant can fall back to doing the work itself. It is never started
    through a shell: on Windows an npm command shim is bypassed for the node
    script it wraps (see ``_feynman_command``), and the arguments are checked
    first (``_feynman_argument_refusal``). Output is capped at 50 KB per
    stream. The process is awaited, not waited on, so a long research command
    never holds the server's event loop.
    """
    from bionodulo.execution.subprocess_runner import _terminate_process

    command, unusable = _feynman_command()
    if command is None:
        if unusable:
            return {"error": unusable, "available": True}
        return {
            "error": "feynman CLI not installed",
            "install": "https://feynman.is",
            "available": False,
        }
    if args is not None and not isinstance(args, list):
        return {"error": "args must be a list of strings.", "available": True}
    arguments = [str(a) for a in (args or [])]
    refusal = _feynman_argument_refusal(arguments)
    if refusal:
        return {"error": refusal, "available": True}
    argv = [*command, *arguments]
    try:
        timeout = max(1, min(int(timeout_s), 3600))
    except (TypeError, ValueError):
        timeout = 120
    # Its own process group, so a timeout ends the CLI's children too.
    group: dict[str, Any] = (
        {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)} if os.name == "nt"
        else {"start_new_session": True}
    )
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            **group,
        )
    except OSError as exc:
        return {"error": f"Could not run feynman: {exc}", "available": True}
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except (TimeoutError, asyncio.CancelledError) as exc:
        await asyncio.shield(_terminate_process(process))
        if isinstance(exc, asyncio.CancelledError):
            raise
        return {"error": f"feynman timed out after {timeout}s", "available": True, "args": args or []}
    return {
        "available": True,
        "returncode": process.returncode,
        "stdout": stdout.decode("utf-8", errors="replace")[:MAX_FEYNMAN_OUTPUT_BYTES],
        "stderr": stderr.decode("utf-8", errors="replace")[:MAX_FEYNMAN_OUTPUT_BYTES],
    }


SKILL_TOOLS: list[ToolDefinition] = [
    ToolDefinition(
        "list_skills",
        "List available skill packs (SKILL.md format): name, description, and source (bundled/user/workspace). Bodies are not read. Use this when a task looks like literature review, deep research, structure prediction, replication, or another packaged workflow.",
        [],
        _list_skills_tool,
    ),
    ToolDefinition(
        "load_skill",
        "Load a skill pack's full markdown body so you can follow its workflow. Skill bodies are instructions to read, never code to execute. Call list_skills first if unsure which skills exist.",
        [ToolParameter("name", "string", "Skill name as reported by list_skills")],
        _load_skill_tool,
    ),
    ToolDefinition(
        "import_skills",
        "Import skill pack(s) from inside the workspace into the workspace skills directory. Accepts a directory containing SKILL.md, a tree of skill directories, or a path to a single SKILL.md. Every skill must define name+description; imported names are returned and discovery is refreshed. An existing skill is replaced only with overwrite=true, and only when its folder holds exactly that skill; a folder holding other skills is never replaced.",
        [
            ToolParameter("path", "string", "Source directory or SKILL.md path inside the workspace"),
            ToolParameter("overwrite", "boolean", "Replace a workspace skill of the same name", required=False, default=False),
        ],
        _import_skills,
        requires_opt_in=True,
    ),
    ToolDefinition(
        "run_feynman",
        "Run the external feynman CLI with the given arguments, only when a loaded skill body explicitly calls for feynman CLI commands and the user has it installed. Returns a structured error with an install link when the CLI is absent.",
        [
            ToolParameter("args", "array", "CLI arguments, a command word first, e.g. [\"alpha\", \"search\", \"--mode\", \"semantic\", \"transformer scaling laws\"]. Only the options the skills use are accepted, and no other argument may start with '-'.", required=False, default=None),
            ToolParameter("timeout_s", "integer", "Hard timeout in seconds; a tool call also ends after 45 s", required=False, default=120),
        ],
        _run_feynman,
        requires_opt_in=True,
    ),
]


__all__ = [
    "BUNDLED_SKILLS_DIR",
    "SKILL_CACHE",
    "SKILL_TOOLS",
    "USER_SKILLS_DIR",
    "Skill",
    "discover_skills",
    "get_skill",
    "get_skill_body",
    "invalidate_cache",
    "list_skills",
    "parse_skill_md",
    "plain_name_refusal",
]
