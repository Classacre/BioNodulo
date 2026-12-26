"""Path utilities for BioNodulo.

Provides filesystem-safe name sanitization and security checks
for path containment within root directories.
"""

from __future__ import annotations

import contextlib
import fnmatch
import os
import re
import stat
import tempfile
import unicodedata
import uuid
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime, timezone
from pathlib import Path, PurePath, PureWindowsPath
from typing import Any, Protocol

from bionodulo.core.workspace import project_root, resolve_workspace_root

# The workflow templates shipped with the app.
TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "templates"

# One path segment chosen by a request: a package, environment or template
# name. No separators, no leading dot (so never "." or ".."), bounded length.
_SAFE_SEGMENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")

# A plain name is wider than a safe segment: a node id holds its type's name,
# and one type is called "Extract genomic DNA 1". It must still be one folder
# name that every system the run may reach (the desktop on Windows, a cloud or
# HPC machine on Linux) reads the same way, with nothing Windows drops at its
# end and no device name. And a step's folder ends up in the paths its tool
# node writes into shell, R or Python text of its own, often unquoted: so a
# plain name holds letters, digits, spaces, "_", "-" and "." only, never a
# separator, a colon, a quote or a character a shell or a script reads as
# syntax. The length bound counts UTF-8 bytes: file systems limit a name in
# bytes (ext4: 255) or UTF-16 units (NTFS: 255), and 128 UTF-8 bytes stay
# within both, whatever the characters.
PLAIN_NAME_MAX_LENGTH = 128
_PLAIN_NAME_PUNCTUATION = frozenset(" _-.")
_CONTROL_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
_WINDOWS_DEVICE_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"} | {f"{port}{number}" for port in ("COM", "LPT") for number in "0123456789¹²³"}
)

# File names that conventionally hold credentials, wherever they sit, plus the
# default settings/config names as a second layer behind the resolved-path check.
# The key files: SSH keys (no extension), PKCS#12 bundles, PuTTY keys and
# KeePass databases; the login files: netrc (also _netrc on Windows),
# kubeconfig and Terraform variable files.
_SECRET_NAME_PATTERNS = (
    ".env*", "*credentials*", "*.pem", "*.key",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "*.p12", "*.pfx", "*.ppk", "*.kdbx",
    "*netrc*", "kubeconfig*", "*.tfvars*",
    "bionodulo.settings.json", "bionodulo.yaml", "bionodulo.yml",
)
_CONFIG_FILE_NAMES = ("bionodulo.yaml", "bionodulo.yml", "bionodulo.json")

# The app's own stores, written into the workspace root: collab.db by
# AppState.collab_store, permissions.json by AppState.permission_checker and
# audit.db by AppState.audit_logger (bionodulo/api/app_state.py, at
# settings.project_root); crdt_ystore.db by _ystore_db_path and the older
# crdt_docs.db read by _legacy_db_path (bionodulo/collab/doc_store.py, at
# resolve_workspace_root()). A new store written into the workspace root must
# be added here; tests/test_app_state_files.py holds this list against the
# paths those stores really use. paths.py imports neither module: it stays a
# leaf that both of them reach.
_APP_STATE_FILE_NAMES = ("audit.db", "collab.db", "crdt_ystore.db", "crdt_docs.db", "permissions.json")
# SQLite keeps its rollback journal or write-ahead log next to a database.
_SQLITE_SIDE_SUFFIXES = ("-journal", "-wal", "-shm")


def ensure_within(path: Path, root: Path) -> Path:
    """Ensure a resolved path is within a root directory.

    Resolves both paths absolutely and raises ValueError if the
    target path attempts to escape the root directory (path traversal).

    *path* is always taken relative to *root*. Leading separators are
    dropped, so the workspace path ``/data/x`` names ``<root>/data/x`` on
    every platform, and an absolute POSIX path such as ``/home/u/ws/x`` is
    NOT taken as is: it becomes ``<root>/home/u/ws/x``. Pass paths relative to
    *root*. A Windows path with a drive letter leaves *root* and is refused.

    Args:
        path: The path to validate and resolve, relative to root.
        root: The root directory that must contain path.

    Returns:
        The resolved absolute path.

    Raises:
        ValueError: If the path is outside the root directory.
    """
    resolved_root = root.resolve()
    path_str = str(path).lstrip("/" + os.sep)
    resolved_path = (resolved_root / path_str).resolve()

    # Check path containment
    try:
        resolved_path.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError(
            f"Path \'{path}\' is outside root directory \'{root}\'"
        ) from exc

    return resolved_path


def on_another_share(place: PurePath, roots: Iterable[PurePath]) -> bool:
    r"""Whether *place* starts on a share or device (``\\host\share``, ``\\?\``, ``\\.\``) none of *roots* starts on.

    Read from the text alone: the disk is not asked. A drive letter is no
    share here: it stands for a disk or a share the person connected, so
    whoever wrote the path cannot choose a server with it.
    """
    drive = place.drive.lower()
    return drive.startswith("\\\\") and drive not in {root.drive.lower() for root in roots}


def resolve_inside(path: str | Path, root: Path) -> Path:
    r"""The real place of a *path* somebody else wrote, when it lies in *root*; else ValueError.

    For a path out of a workflow, a web page or a model's answer, relative to
    *root* or absolute. It is judged by its text before anything is looked up:
    on Windows a mere look at ``\\host\share\x`` makes the system sign in to that
    host with the person's account, so whoever wrote the path would learn of
    the person and be offered the sign-in. The desktop shell has the same rule
    for the places it shows (``resolve_inside`` in
    ``desktop/src-tauri/src/security.rs``). It also refuses another drive
    letter by its text; here a letter is resolved first, because the settings
    hold the resolved root (``\\nas\lab\ws``) while a step may hand on the same
    place as the person typed it (``Z:\ws\plot.png``).
    """
    place = root / path
    real_root = root.resolve()
    if on_another_share(place, (root, real_root)):
        raise ValueError(f"Path '{path}' is on another share than '{root}'")
    real_place = place.resolve()
    if not real_place.is_relative_to(real_root):
        raise ValueError(f"Path '{path}' is outside '{root}'")
    return real_place


def safe_segment(name: str) -> str:
    """Return *name* if it is one safe path segment, else raise ValueError.

    Accepts letters, digits, ``.``, ``_`` and ``-`` (first character
    alphanumeric, at most 128 characters), so separators, drive letters,
    ``.``/``..`` and hidden names are all rejected before any filesystem call.
    """
    if not isinstance(name, str) or not _SAFE_SEGMENT_RE.fullmatch(name):
        raise ValueError(f"Invalid name: {name!r}")
    return name


def plain_name_problem(name: str) -> str | None:
    """Why *name* cannot be the name of one folder, or None when it can.

    A plain name is 1 to 128 bytes long in UTF-8 and holds letters, digits,
    spaces, ``_``, ``-`` and ``.`` only (so no path separator, colon, quote,
    shell or script syntax, or control character); it is not "." or "..",
    does not start or end with a space or a dot, and is no Windows device
    name (CON, NUL, COM1 and the like, also with an extension).
    """
    if not name:
        return "it is empty"
    if len(name.encode("utf-8", "surrogatepass")) > PLAIN_NAME_MAX_LENGTH:
        return f"it is longer than {PLAIN_NAME_MAX_LENGTH} bytes"
    if name in (".", ".."):
        return "it names the current or the parent folder"
    for character in name:
        if character.isalnum() or character in _PLAIN_NAME_PUNCTUATION:
            continue
        if unicodedata.category(character) in _CONTROL_CATEGORIES:
            return "it holds a control character"
        return f"it holds {character!r}; a plain name holds letters, digits, spaces, '_', '-' and '.' only"
    if name != name.strip() or name.startswith(".") or name.endswith("."):
        return "it starts or ends with a space or a dot"
    if name.split(".", 1)[0].rstrip(" ").upper() in _WINDOWS_DEVICE_NAMES:
        return "it is a device name on Windows"
    return None


def printable_name(name: str) -> str:
    """*name* as a message can show it: a name with a control character in it escaped as a whole."""
    return name if name.isprintable() else name.encode("unicode_escape").decode("ascii")


def safe_child(root: Path, name: str) -> Path:
    """Resolve ``root / name`` for a request-supplied single segment.

    Raises ValueError when *name* is not a safe segment or when the resolved
    path (after following symlinks) leaves *root*.
    """
    return ensure_within(Path(safe_segment(name)), root)


def workspace_secret_files(settings: Any, root: Path | None = None) -> set[Path]:
    """Resolved paths of the files that hold this install's own secrets.

    The UI settings file stores provider API keys and the config file may hold
    ``api_secrets``. Both names are configurable, so callers compare resolved
    paths rather than base names.
    """
    workspace = Path(root if root is not None else getattr(settings, "project_root", Path.cwd()))
    candidates: list[Path] = []
    settings_file = getattr(settings, "settings_file", None)
    candidates.append(Path(settings_file) if settings_file else workspace / "bionodulo.settings.json")
    configured = os.environ.get("BIONODULO_CONFIG", "").strip()
    if configured:
        candidates.append(Path(configured))
    # Settings.from_env looks for the config file in the workspace root before
    # a config may move project_root elsewhere.
    config_roots = {workspace, resolve_workspace_root()}
    for config_root in config_roots:
        candidates.extend(config_root / name for name in _CONFIG_FILE_NAMES)
    resolved: set[Path] = set()
    for candidate in candidates:
        try:
            resolved.add(candidate.resolve())
        except (OSError, RuntimeError):
            continue
    return resolved


def workspace_state_files(settings: Any, root: Path | None = None) -> set[Path]:
    """Resolved paths of the app's own stores and their SQLite side files.

    The stores are written at ``settings.project_root`` and at
    :func:`resolve_workspace_root`, which differ when a config moves the
    project root; both count, and so does *root* when a caller passes one, as
    an addition: previews and the assistant pass their own root for other
    reasons, and the project root's stores stay protected there too. Only these
    places count, so a file of the same name in a sub-folder is the person's.
    """
    return set(_state_file_places(settings, root))


def _state_file_places(settings: Any, root: Path | None) -> dict[Path, os.stat_result | None]:
    """Every place of a store, with the stat() of the file there or None when there is none."""
    given = [Path(base) for base in (root, getattr(settings, "project_root", None), resolve_workspace_root()) if base]
    roots: set[Path] = set()
    for base in dict.fromkeys(given):
        try:
            roots.add(base.resolve())
        except (OSError, RuntimeError):
            continue
    names = [
        variant
        for name in _APP_STATE_FILE_NAMES
        for variant in (name, *(name + suffix for suffix in _SQLITE_SIDE_SUFFIXES if name.endswith(".db")))
    ]
    places: dict[Path, os.stat_result | None] = {}
    for base in roots:
        for name in names:
            # The root is resolved already, so one lstat() tells whether a store
            # is there and whether it is a link; only a link needs a resolve
            # (which costs as much as several stats).
            candidate = base / name
            try:
                info: os.stat_result | None = os.lstat(candidate)
            except OSError:
                info = None
            if info is not None and stat.S_ISLNK(info.st_mode):
                try:
                    candidate = candidate.resolve()
                    info = os.stat(candidate)
                except (OSError, RuntimeError):
                    info = None
            places[candidate] = info
    return places


def _case_insensitive_key(path: Path) -> str:
    return os.path.normcase(str(path)).casefold()


def _resolved_or_none(path: Path) -> Path | None:
    text = os.fspath(path)
    # No file system takes a NUL, but Windows' resolve() keeps it in the result.
    if "\x00" in text:
        return None
    try:
        return Path(text).resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def _app_file_places(settings: Any, root: Path | None) -> dict[Path, os.stat_result | None]:
    """The app's own files, each with the stat() of the file there or None when there is none."""
    workspace = Path(root if root is not None else getattr(settings, "project_root", Path.cwd()))
    places: dict[Path, os.stat_result | None] = {}
    for secret in workspace_secret_files(settings, workspace):
        try:
            places[secret] = secret.stat()
        except OSError:
            places[secret] = None
    places.update(_state_file_places(settings, root))
    return places


class AppFileCheck(Protocol):
    def __call__(self, path: Path, info: os.stat_result | None = None) -> bool: ...


def app_file_check(settings: Any, *, root: Path | None = None) -> AppFileCheck:
    """Build a predicate: is a path one of the app's own files?

    Those are this install's settings and config files and its stores (see
    :func:`workspace_secret_files` and :func:`workspace_state_files`). A path
    matches by its resolved place, without regard to case because macOS and
    Windows file systems are case-insensitive but keep the case a request
    spells, or by file identity, so a hard link to one of them or another
    spelling Windows maps to the same file is caught too. The identity is
    asked for the resolved path and for the path as it was given (see
    :func:`_opened_as`). A path that cannot be resolved is not one of them:
    callers that must fail closed decide that themselves.

    A caller that has already stat()ed an existing path passes the result as
    *info*: the file's identity then decides on its own, without a resolve
    (which costs as much as several stats; a folder listing makes one call per
    entry).
    """
    is_resolved_app_file, identities = _resolved_app_file_check(settings, root)

    def is_app_file(path: Path, info: os.stat_result | None = None) -> bool:
        if info is not None and info.st_ino:
            return (info.st_dev, info.st_ino) in identities
        target = _resolved_or_none(path)
        return target is not None and is_resolved_app_file(target, path)

    return is_app_file


def _stat_or_none(path: str | Path) -> os.stat_result | None:
    try:
        return os.stat(path)
    except (OSError, ValueError):
        return None


def _opened_as(given: Path, target: Path) -> list[tuple[str, os.stat_result]]:
    """What the system opens for a path: under its resolved form *target* and as it was *given*.

    The two can be different files. Windows hands ``\\??\\C:\\x`` straight
    to its object manager, wherever the process works, while ``resolve()`` of
    Python 3.13 reads it as a path without a drive and answers another place; a
    step may open either. One ``stat()`` when both are the same text.
    """
    texts = dict.fromkeys((os.fspath(target), os.fspath(given)))
    return [(text, info) for text in texts if (info := _stat_or_none(text)) is not None]


def _resolved_app_file_check(
    settings: Any, root: Path | None,
) -> tuple[Callable[[Path, Path], bool], set[tuple[int, int]]]:
    """The match on a resolved path and the path it was given as, and the identities of the app files that exist."""
    places = _app_file_places(settings, root)
    keys = {_case_insensitive_key(app_file) for app_file in places}
    identities = {(info.st_dev, info.st_ino) for info in places.values() if info is not None and info.st_ino}

    def is_app_file(target: Path, given: Path) -> bool:
        if _case_insensitive_key(target) in keys:
            return True
        if not identities:
            return False
        return any((info.st_dev, info.st_ino) in identities for _text, info in _opened_as(given, target))

    return is_app_file, identities


# Python reads a Windows junction as a folder, not as a symbolic link; only its
# reparse tag tells them apart (the constant exists on Windows alone).
_JUNCTION_TAG = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", None)


def leads_elsewhere(entry: os.DirEntry[str]) -> bool:
    """Whether a folder entry is a symbolic link or a junction: what it holds lies in another place."""
    if entry.is_symlink():
        return True
    # On Windows an entry's own stat() comes with the listing, without a system call.
    return (
        _JUNCTION_TAG is not None
        and entry.is_dir(follow_symlinks=False)
        and getattr(entry.stat(follow_symlinks=False), "st_reparse_tag", 0) == _JUNCTION_TAG
    )


class WalkStopped(Exception):
    """A folder walk of :func:`app_file_holder_check` ended early because its caller asked it to stop."""


def app_file_holder_check(
    settings: Any, *, root: Path | None = None, stop: Callable[[], bool] | None = None,
) -> Callable[[Path], Path | None]:
    """Build a lookup: which existing app file does a folder hold?

    Answers the first of the app's own files (as :func:`app_file_check` knows
    them) that a copy of the folder would carry along; None when there is
    none or the path cannot be resolved. A folder holds one when it is a
    folder on the way to it, matched as :func:`app_file_check` matches a file:
    by its resolved place or by file identity (of the resolved path and of
    the path as given), so every spelling the system maps to that folder
    counts (on Windows an extended-length or device prefix, a share of the
    same disk, a volume name). It also holds one when a symbolic link, a
    junction or a second name of the file (a hard link) anywhere below it
    leads to one: the folder is listed for that, once per lookup however
    often it is asked about, links are followed as a copy follows them, and
    each file is looked at only while one of the app's files has a second
    name.

    The listing has no ceiling, because a ceiling would let a padded folder
    through. *stop* is asked before each folder it lists, the first one
    included; when it answers True the lookup raises :class:`WalkStopped`,
    so a cancelled run does not go on walking a large folder.
    """
    places = _app_file_places(settings, root)
    held = sorted(app_file for app_file, info in places.items() if info is not None)
    # Each app file that exists and every folder on the way to it, by place and by identity.
    by_key: dict[str, Path] = {}
    by_identity: dict[tuple[int, int], Path] = {}
    for app_file in held:
        for place in (app_file, *app_file.parents):
            key = _case_insensitive_key(place)
            if key in by_key:
                continue
            by_key[key] = app_file
            info = places.get(place) or _stat_or_none(place)
            if info is not None and info.st_ino:
                by_identity.setdefault((info.st_dev, info.st_ino), app_file)
    second_names = any(info is not None and info.st_nlink > 1 for info in places.values())
    answers: dict[tuple[int, int], Path | None] = {}

    def known(path: str, info: os.stat_result) -> Path | None:
        """The app file that an existing *path* is or is on the way to."""
        if info.st_ino:
            return by_identity.get((info.st_dev, info.st_ino))
        target = _resolved_or_none(Path(path))
        return None if target is None else by_key.get(_case_insensitive_key(target))

    def reached_below(folder: str, info: os.stat_result) -> Path | None:
        seen = {(info.st_dev, info.st_ino)}
        pending = [folder]
        while pending:
            if stop is not None and stop():
                raise WalkStopped(folder)
            try:
                entries = os.scandir(pending.pop())
            except OSError:
                continue
            with entries:
                for entry in entries:
                    try:
                        link = leads_elsewhere(entry)
                        if not link and entry.is_dir(follow_symlinks=False):
                            pending.append(entry.path)
                            continue
                        if not link and not second_names:
                            continue
                        reached = os.stat(entry.path)
                    except OSError:
                        continue
                    found = known(entry.path, reached)
                    if found is not None:
                        return found
                    identity = (reached.st_dev, reached.st_ino)
                    # A linked folder is walked once; one without an identity
                    # cannot be told from a loop and is not walked.
                    if link and stat.S_ISDIR(reached.st_mode) and reached.st_ino and identity not in seen:
                        seen.add(identity)
                        pending.append(entry.path)
        return None

    def held_in(folder: Path) -> Path | None:
        target = _resolved_or_none(folder)
        if target is None:
            return None
        found = by_key.get(_case_insensitive_key(target))
        if found is not None:
            return found
        for place, info in _opened_as(folder, target):
            if not stat.S_ISDIR(info.st_mode):
                continue
            # A folder is listed once, under whatever spellings it is asked about.
            identity = (info.st_dev, info.st_ino)
            if info.st_ino and identity in answers:
                found = answers[identity]
            else:
                found = known(place, info) or reached_below(place, info)
                if info.st_ino:
                    answers[identity] = found
            if found is not None:
                return found
        return None

    return held_in


def sensitive_path_check(settings: Any, *, root: Path | None = None) -> Callable[[Path], bool]:
    """Build the :func:`is_sensitive_workspace_path` predicate once for many paths.

    The app's own files are resolved a single time, so walking a directory
    costs one check per entry rather than one settings lookup per entry. They
    are matched as :func:`app_file_check` matches them.
    """
    workspace = Path(root if root is not None else getattr(settings, "project_root", Path.cwd()))
    try:
        workspace_root: Path | None = workspace.resolve()
    except (OSError, RuntimeError):
        workspace_root = None
    is_app_file, _identities = _resolved_app_file_check(settings, root)

    def is_sensitive(path: Path) -> bool:
        if workspace_root is None:
            return True
        target = _resolved_or_none(path)
        if target is None:
            return True
        try:
            relative_parts = target.relative_to(workspace_root).parts
        except ValueError:
            relative_parts = ()
        if any(part.startswith(".") for part in relative_parts):
            return True
        name = target.name.lower()
        if any(fnmatch.fnmatchcase(name, pattern) for pattern in _SECRET_NAME_PATTERNS):
            return True
        return is_app_file(target, path)

    return is_sensitive


def is_sensitive_workspace_path(path: Path, settings: Any, *, root: Path | None = None) -> bool:
    """Return True when a workspace path must never be served or read back.

    Sensitive means: any component below the workspace root starts with a dot
    (``.git``, ``.env``, legacy secret files), the path is one of the app's own
    files (this install's settings or config file, or one of its stores at the
    workspace root: ``audit.db``, ``collab.db``, ``crdt_ystore.db``,
    ``crdt_docs.db`` with their ``-journal``, ``-wal`` and ``-shm`` files, and
    ``permissions.json``; whatever the letter case, or a hard link to one), or
    its name matches a credential convention (``.env*``, ``*credentials*``,
    ``*.pem``, ``*.key``, SSH ``id_*`` keys, ``*.p12``, ``*.pfx``, ``*.ppk``,
    ``*.kdbx``, ``netrc``, ``kubeconfig``, ``*.tfvars``) or a default
    settings/config name (``bionodulo.settings.json``, ``bionodulo.yaml``/``.yml``).
    A path that cannot be resolved is sensitive.
    """
    return sensitive_path_check(settings, root=root)(path)


# Run identifiers come from requests and from the assistant's tool calls and
# must always be one safe segment, never a traversal walking out of runs/.
_RUN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")


def run_id_stem(name: str, limit: int = 30) -> str:
    """The readable head of a run id, made from a workflow name.

    Accents are folded and anything else outside ASCII becomes ``_``, so a
    name such as "Sin título" still yields an id ``safe_run_dir`` accepts.
    """
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    stem = "".join(c if c.isalnum() or c in "_-" else "_" for c in folded)[:limit]
    return stem.lstrip("_-") or "run"


def new_run_id(workflow_name: str) -> str:
    """A new run id: ``{name stem}_{YYYYMMDD}_{HHMMSS}_{6 hex}``, in UTC."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return f"{run_id_stem(workflow_name)}_{stamp}_{uuid.uuid4().hex[:6]}"


def safe_run_dir(runs_root: Path, run_id: str) -> Path:
    """Resolve ``runs_root / run_id`` for a request-supplied run id.

    Raises ValueError for a malformed id or one that resolves outside
    *runs_root* (a drive-relative ``C:x`` on Windows, or a symlink).
    """
    if not isinstance(run_id, str) or not _RUN_ID_RE.fullmatch(run_id):
        raise ValueError(f"Invalid run id: {run_id!r}")
    return ensure_within(Path(run_id), runs_root)


def name_on_disk(path: Path) -> str:
    """The name the folder or file at *path* has in its parent, or that of *path* when there is none.

    Windows and macOS open a folder under other spellings too (``R1`` or
    ``r1.`` for ``r1``). What is known about a run is stored under its id,
    which is the name its folder was made with.
    """
    try:
        names = os.listdir(path.parent)
    except OSError:
        return path.name
    if path.name in names:
        return path.name
    for name in names:
        with contextlib.suppress(OSError):
            if path.samefile(path.parent / name):
                return name
    return path.name


# Helper scripts and files of a Galaxy wrapper that BioNodulo does not ship.
#
# A converted Galaxy tool starts helper scripts and copies configuration files
# from the wrapper's own folder. Looked up by a bare name, they would be taken
# from the step's working folder, where an earlier step of the same workflow
# can put a file of that name: the workflow would then run code it carries.
# So a helper is used only from a place a person set up on this machine: an
# absolute path that exists and lies outside the workspace and the run
# folders, which no step of a workflow writes to.


def _not_shipped(count: int) -> str:
    belongs = "it belongs" if count == 1 else "they belong"
    return f"which BioNodulo does not ship ({belongs} to the Galaxy wrapper this node was converted from)"


def _resolved(path: Path) -> Path:
    try:
        return path.resolve()
    except (OSError, RuntimeError):
        return path.absolute()


def lies_in_run(path: str | Path, run_dir: str | Path) -> bool:
    """Whether the real place of *path*, links followed, is *run_dir* or lies below it."""
    place, folder = _resolved_or_none(Path(path)), _resolved_or_none(Path(run_dir))
    return place is not None and folder is not None and place.is_relative_to(folder)


def own_run_file(path: str | Path, run_dir: str | Path) -> Path | None:
    """The real place of *path* when it is a file of the run in *run_dir*, else ``None``.

    A step may hand on a file it did not make: a person's input, a result of
    an earlier run, or a link to one. A run changes only a file this function
    returns, and only by putting a new file in its place, never by writing
    into it: a hard link shares its bytes with a file elsewhere, and no path
    shows that.
    """
    place = _resolved_or_none(Path(path))
    if place is None or not lies_in_run(place, run_dir):
        return None
    try:
        return place if place.is_file() else None
    except OSError:
        return None


def _folders_a_run_writes(output: object) -> list[Path]:
    """The workspace, and for a step whose output folder is ``output``, the run it belongs to.

    Runs live in ``<workspace>/runs``; the workspace of the executor that
    runs this step may differ from the default one (a configured project
    root), so every folder that holds a ``runs`` folder above the step counts
    as well, and the step folder itself for a step run outside a workspace.
    Every folder is compared after following links, as the paths checked
    against it are, so a workspace reached through a link or a junction is
    still the workspace.
    """
    folders = [_resolved(resolve_workspace_root())]
    text = str(output or "").strip()
    if text:
        step_output = _resolved(Path(text))
        folders.append(step_output.parent)
        folders.extend(parent.parent for parent in step_output.parents if parent.name == "runs")
    return folders


def _written_by_runs(path: Path, folders: Sequence[Path]) -> bool:
    return any(path == folder or path.is_relative_to(folder) for folder in folders)


def _helper_place_problem(path: Path, *, folder: bool, folders: Sequence[Path]) -> str | None:
    if not path.is_absolute():
        return "it is not an absolute path"
    if folder and not path.is_dir():
        return "it is not an existing folder"
    if not folder and not path.is_file():
        return "it is not an existing file"
    if _written_by_runs(_resolved(path), folders):
        return "it lies inside the BioNodulo workspace or a run folder, where a workflow can write"
    return None


def installed_place_problem(path: Path, *, folder: bool, output: object = None) -> str | None:
    """Why ``path`` is not a place a person set up for a tool, or None when it is.

    The same rule as a helper's: an absolute, existing folder (``folder``) or
    file outside the workspace and the run folders of the step whose output
    folder is ``output``, links followed. The text completes a sentence about
    the path ("... cannot be used: it is not an absolute path").
    """
    return _helper_place_problem(path, folder=folder, folders=_folders_a_run_writes(output))


def _helper_names(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _helper_places(input_name: str | None, environment: str | None) -> str:
    return " or ".join(
        part for part in (
            f"in the input {input_name}" if input_name else "",
            f"in the environment variable {environment}" if environment else "",
        ) if part
    )


def helper_folder(
    node: str,
    needs: Sequence[str],
    *,
    given: object = None,
    input_name: str | None = None,
    environment: str | None = None,
    output: object = None,
    error: Callable[[str], Exception] = ValueError,
) -> Path:
    """The folder that holds the helper files ``needs`` (names relative to it) of tool ``node``.

    The folder comes from the input ``input_name`` (value ``given``) when one
    is set, else from the environment variable ``environment``. It must be an
    absolute folder outside the workspace and the run folders (see
    :func:`_folders_a_run_writes`; ``output`` is the step's output folder),
    and so must every needed file in it, links followed. Returns the resolved
    folder; raises ``error(message)`` naming the helper and how to provide it.
    """
    places = _helper_places(input_name, environment)
    what = _helper_names(needs)
    value = str(given or "").strip()
    source = f"the input {input_name}"
    if not value and environment:
        value = os.environ.get(environment, "").strip()
        source = f"the environment variable {environment}"
    if not value:
        raise error(
            f"{node} needs {what}, {_not_shipped(len(needs))}. Put {'it' if len(needs) == 1 else 'them'} "
            f"in a folder outside the BioNodulo workspace and give that folder's absolute path {places}."
        )
    folders = _folders_a_run_writes(output)
    location = Path(value)
    problem = _helper_place_problem(location, folder=True, folders=folders)
    for name in needs if problem is None else ():
        problem = _helper_place_problem(location / name, folder=False, folders=folders)
        if problem is not None:
            problem = f"{name} there: {problem}"
            break
    if problem is not None:
        raise error(
            f"{node} cannot use {value!r} from {source} as the folder of {what}: {problem}. "
            "A helper is taken only from an absolute folder outside the BioNodulo workspace and its run folders."
        )
    return _resolved(location)


def helper_script(
    node: str,
    script: str,
    *,
    given: object = None,
    input_name: str,
    environment: str | None = None,
    output: object = None,
    error: Callable[[str], Exception] = ValueError,
) -> Path:
    """The helper script ``script`` of tool ``node``, named by the input ``input_name`` (value ``given``).

    An empty value, or the bare name ``script`` that the input declares as
    its default, means that nobody provided the helper; the environment
    variable ``environment``, read here and never left to the shell, is the
    second place a person can name it. Any value must be an absolute file
    outside the workspace and the run folders. Returns the resolved file;
    raises ``error(message)`` naming the helper and how to provide it.
    """
    value = str(given or "").strip()
    source = f"the input {input_name}"
    if (not value or value == script) and environment:
        value = os.environ.get(environment, "").strip()
        source = f"the environment variable {environment}"
    if not value or value == script:
        raise error(
            f"{node} needs the helper script {script}, {_not_shipped(1)}. Put it in a folder "
            f"outside the BioNodulo workspace and give its absolute path {_helper_places(input_name, environment)}."
        )
    location = Path(value)
    problem = _helper_place_problem(location, folder=False, folders=_folders_a_run_writes(output))
    if problem is not None:
        raise error(
            f"{node} cannot use {value!r} from {source} as the helper script {script}: {problem}. "
            "A helper is taken only from an absolute path outside the BioNodulo workspace and its run folders."
        )
    return _resolved(location)


def helper_command(
    node: str,
    command: str,
    *,
    given: object = None,
    input_name: str,
    output: object = None,
    error: Callable[[str], Exception] = ValueError,
) -> str:
    """The program ``command`` of tool ``node`` as an input ``input_name`` (value ``given``) names it.

    For a program that the tool's own environment installs on the search
    path (a conda package puts ``convert_bc_to_binary_RY.py`` there): an empty
    value or the bare name ``command`` that the input declares as its default
    is that program, returned as it is. Any other value, a different bare name
    too, is a helper somebody supplies and goes through :func:`helper_script`:
    an absolute file outside the workspace and the run folders, returned as
    its resolved path.
    """
    value = str(given or "").strip()
    if not value or value == command:
        return command
    return str(helper_script(node, command, given=value, input_name=input_name, output=output, error=error))


# Where a tool step writes.
#
# A step writes inside its own step folder. A workflow names some of what it
# writes there (an output folder, a report file, a prefix, a sample name the
# tool builds file names from), and a name that leaves the folder would let
# one workflow overwrite a person's files, or put a file where another step
# starts it. So an input that names a place to write is a relative name inside
# the step's folder, an input that becomes part of a file name is one plain
# file name, and a folder for a tool's scratch files is either inside the step
# folder or a folder a person set up outside everything BioNodulo owns.

_FILE_NAME_PUNCTUATION = frozenset("._-")
_PATH_SEPARATORS = ("/", "\\")


def _holds_control_character(text: str) -> bool:
    return any(unicodedata.category(character) in _CONTROL_CATEGORIES for character in text)


def file_name_problem(name: object) -> str | None:
    """Why *name* cannot be one file name a tool makes from it, or None when it can.

    A file name here holds letters, digits, ``.``, ``-`` and ``_`` only (so no
    path separator, space, quote or shell syntax), does not start with ``.``
    (a hidden file, ``.`` or ``..``) or ``-`` (an option to the tool), is at
    most 128 bytes in UTF-8 and is no Windows device name. The text completes
    a sentence that shows the value: "'a/b' holds '/'".
    """
    if not isinstance(name, str) or not name:
        return "is empty"
    if len(name.encode("utf-8", "surrogatepass")) > PLAIN_NAME_MAX_LENGTH:
        return f"is longer than {PLAIN_NAME_MAX_LENGTH} bytes"
    for character in name:
        if character.isalnum() or character in _FILE_NAME_PUNCTUATION:
            continue
        if unicodedata.category(character) in _CONTROL_CATEGORIES:
            return "holds a control character"
        return f"holds {character!r}"
    if name[0] in ".-":
        return "starts with '.' or '-'"
    if name.split(".", 1)[0].upper() in _WINDOWS_DEVICE_NAMES:
        return "is a device name on Windows"
    return None


def file_name_refusal(input_name: str, name: object) -> str | None:
    """The refusal naming input *input_name* when *name* is not one plain file name, else None."""
    problem = file_name_problem(name)
    if problem is None:
        return None
    return (
        f"Input '{input_name}' must be a plain file name (letters, digits, '.', '-' and '_', "
        f"not starting with '.' or '-'): {printable_name(str(name))!r} {problem}"
    )


def extension_refusal(input_name: str, extension: object) -> str | None:
    """The refusal naming *input_name* when *extension* is not a plain file extension, else None.

    A node that pastes an extension after a fixed stem ("reads." + extension)
    names a file in its own folder with it, so the extension holds letters,
    digits and dots only: no separator, no space, no shell syntax and no
    leading "-". An empty value is no extension (the node derives one).
    """
    text = extension if isinstance(extension, str) else str(extension or "")
    if not text or all(character.isascii() and (character.isalnum() or character == ".") for character in text):
        return None
    return (
        f"Input '{input_name}' must be a file extension of letters, digits and dots, "
        f"such as 'fastq.gz': {printable_name(text)!r} is not"
    )


def label_refusal(input_name: str, name: object) -> str | None:
    """The refusal naming *input_name* when *name* cannot name a file or folder as written, else None.

    For names Galaxy wrappers take from element identifiers and folder names,
    which honestly hold spaces ('MRSA 0252.fna', 'CAT db'): a plain name as
    :func:`plain_name_problem` defines it, which also does not start with
    ``-`` (a tool would read an option). The node passes it as one quoted word.
    """
    text = name if isinstance(name, str) else ""
    problem = plain_name_problem(text) or ("it starts with '-'" if text.startswith("-") else None)
    if problem is None:
        return None
    return f"Input '{input_name}' must be one plain name, not a path: {printable_name(text)!r} cannot, {problem}"


def step_path_problem(value: object, *, itself: bool = False) -> str | None:
    """Why *value* cannot name a place inside a step's own folder, or None when it can.

    The value is taken relative to the step's folder; sub-folders are allowed.
    Refused: an empty value, an absolute path (also a Windows drive, ``C:x``,
    a UNC name or a leading ``~``), a ``..`` part, a colon (a drive or, on
    Windows, a hidden stream of a file), a control character, and, unless
    *itself*, a value that names the step's folder itself (``.``). The text
    completes a sentence that shows the value.
    """
    if not isinstance(value, str) or not value.strip():
        return "is empty"
    if _holds_control_character(value):
        return "holds a control character"
    if value.startswith((*_PATH_SEPARATORS, "~")) or PureWindowsPath(value).drive:
        return "is an absolute path"
    if ":" in value:
        return "holds ':'"
    parts = re.split(r"[\\/]", value)
    if ".." in parts:
        return "leaves the folder through '..'"
    if not itself and all(part in ("", ".") for part in parts):
        return "names the step's folder itself"
    return None


def step_path_refusal(input_name: str, value: object, *, itself: bool = False) -> str | None:
    """The refusal naming input *input_name* when *value* is not a place inside the step's folder, else None."""
    problem = step_path_problem(value, itself=itself)
    if problem is None:
        return None
    return (
        f"Input '{input_name}' must be a relative name inside the step's own folder: "
        f"{printable_name(str(value))!r} {problem}"
    )


def step_path(folder: str | Path, value: str, *, itself: bool = False) -> Path:
    """``folder / value``, resolved, for a *value* that :func:`step_path_problem` accepts.

    Links are followed: a value that leads out of *folder* through a link (or
    onto the folder itself, unless *itself*) raises ``ValueError``, as does a
    value the rule refuses. The message completes a sentence that shows the value.
    """
    problem = step_path_problem(value, itself=itself)
    if problem is not None:
        raise ValueError(problem)
    base = _resolved(Path(folder))
    target = _resolved(base / value)
    if not target.is_relative_to(base) or (target == base and not itself):
        raise ValueError("leads out of the step's folder through a link")
    return target


def _folders_the_app_owns(output: object) -> list[Path]:
    """The workspaces a step with output folder ``output`` can belong to, BioNodulo's own folders and caches."""
    from bionodulo.core.config import Settings

    folders = _folders_a_run_writes(output)
    folders.append(_resolved(project_root()))
    folders.append(_resolved(Path.home() / ".bionodulo"))
    text = str(output or "").strip()
    workspaces = {folders[0]}
    if text:
        workspaces.update(parent.parent for parent in _resolved(Path(text)).parents if parent.name == "runs")
    for workspace in workspaces:
        try:
            folders.append(_resolved(Settings.from_env(workspace).cache_dir))
        except Exception:  # noqa: BLE001 - an unreadable config names no cache; the workspace is refused anyway
            continue
    return folders


def scratch_folder_problem(value: object, *, output: object = None) -> str | None:
    """Why the absolute folder *value* cannot hold a tool's scratch files, or None when it can.

    A person may point a tool at a large scratch disk. Such a folder must be
    an absolute path to a folder that exists, without a hidden folder in its
    path (``.ssh``, ``.config``), and outside the workspace and its run
    folders, BioNodulo's own install, ``~/.bionodulo`` and the cache folder,
    links followed; ``output`` is the step's output folder. The text completes
    a sentence that shows the value.
    """
    if not isinstance(value, str) or not value.strip():
        return "is empty"
    if _holds_control_character(value):
        return "holds a control character"
    location = Path(value)
    if not location.is_absolute():
        return "is not a complete absolute path (on Windows, one with its drive)"
    if not location.is_dir():
        return "is not an existing folder"
    resolved = _resolved(location)
    if any(part.startswith(".") for part in (*location.parts[1:], *resolved.parts[1:])):
        return "lies in a hidden folder"
    if _written_by_runs(resolved, _folders_the_app_owns(output)):
        return "lies inside the BioNodulo workspace, a run folder, or a folder BioNodulo itself owns"
    return None


def is_absolute_name(value: object) -> bool:
    """Whether *value* is written as an absolute path on any system (``/x``, ``C:\\x``, ``\\\\server``)."""
    return isinstance(value, str) and (
        value.startswith(_PATH_SEPARATORS) or bool(PureWindowsPath(value).drive) or Path(value).is_absolute()
    )


def scratch_place_refusal(input_name: str, value: object, *, output: object = None) -> str | None:
    """The refusal naming *input_name* when *value* is no place for a tool's scratch files, else None.

    A scratch place is a relative name inside the step's own folder (the folder
    itself included) or an absolute scratch folder (:func:`scratch_folder_problem`).
    """
    if not is_absolute_name(value):
        return step_path_refusal(input_name, value, itself=True)
    problem = scratch_folder_problem(value, output=output)
    if problem is None:
        return None
    return (
        f"Input '{input_name}' must be a relative name inside the step's own folder, or the absolute path of an "
        f"existing scratch folder outside the BioNodulo workspace and the folders BioNodulo owns: "
        f"{printable_name(str(value))!r} {problem}"
    )


# Python started by a tool step.
#
# For code given with "python -c", on standard input ("python -") and for
# "python -m", Python puts the working folder first on the module path, and
# that is the step folder, where another step can leave a module. Isolated mode
# (-I) leaves the folder out on every version but also drops PYTHONPATH, the
# user's site-packages and PYTHONUNBUFFERED, so a tool installed with
# "pip install --user" was no longer found and its log came in bursts. -P and
# PYTHONSAFEPATH leave out only that folder, but from Python 3.11 on, and the
# Python of a tool's environment may be older. So the code given to Python
# takes that first entry off the module path before it imports anything: the
# entry is added after start-up, and nothing is imported from it before the
# code runs. With -P or PYTHONSAFEPATH in effect there is no such entry.
PYTHON_WITHOUT_WORKING_FOLDER = (
    'import sys\nif not getattr(sys.flags, "safe_path", False):\n    del sys.path[0]\n'
)


def script_folder_made(name: str) -> str:
    """Shell text that makes ``$script_folder``, a new hidden folder for one script, ending in ``&& ``.

    A script a node writes lies alone in a folder made for it, never in the
    step folder: Python puts a script's own folder first on the module path.
    The folder is removed when the shell ends, so a run again in the same step
    folder does not leave one more behind each time.
    """
    return f'script_folder="$(mktemp -d .{name}-XXXXXXXX)" && trap \'rm -rf -- "$script_folder"\' EXIT && '


def _real_entry(path: Path, kind: int) -> bool:
    """Whether *path* is itself a folder (``stat.S_IFDIR``) or a file (``stat.S_IFREG``): no link, no junction."""
    try:
        status = os.lstat(path)
    except OSError:
        return False
    if getattr(status, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
        return False
    return stat.S_IFMT(status.st_mode) == kind


def new_script_folder(step: Path, script_name: str) -> Path:
    """A new folder in *step* for the script *script_name* alone (see :func:`script_folder_made`).

    The folders earlier runs made there for it are removed first, so they do
    not pile up: only a real folder holding nothing but a regular file of that
    name, never a link or what a link points to.
    """
    stem = Path(script_name).stem
    for earlier in step.glob(f"{stem}-*"):
        if not _real_entry(earlier, stat.S_IFDIR):
            continue
        try:
            entries = list(earlier.iterdir())
            if [entry.name for entry in entries] == [script_name] and _real_entry(entries[0], stat.S_IFREG):
                entries[0].unlink()
                earlier.rmdir()
        except OSError:
            continue
    return Path(tempfile.mkdtemp(prefix=f"{stem}-", dir=step))


def python_code_start(code: str) -> list[str]:
    """``python -u -c <code>``, unbuffered, with the working folder taken off the module path first."""
    return ["python", "-u", "-c", PYTHON_WITHOUT_WORKING_FOLDER + code]


def python_module_start(module: str) -> list[str]:
    """What ``python -u -m <module>`` does, without the working folder on the module path."""
    # Double quotes only, so the code stays readable when the command is quoted for a shell.
    return python_code_start(f'import runpy\nrunpy.run_module("{module}", run_name="__main__", alter_sys=True)\n')
