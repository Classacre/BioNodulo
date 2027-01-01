"""Imports custom-node files and packages from a custom_nodes directory.

The loader only executes modules and collects the node classes they define.
The registry that owns it decides how those classes replace the previous set.
"""

from __future__ import annotations

import hashlib
import importlib.util
import logging
import os
import sys
import threading
import weakref
from collections.abc import Callable, Iterable
from pathlib import Path
from types import ModuleType
from typing import Any, Type

from bionodulo.environments.custom_steps import unread_versions
from bionodulo.nodes.base import BaseNode

logger = logging.getLogger(__name__)

# One node class with the manifest metadata of the package it came from.
StagedNode = tuple[Type[BaseNode], dict[str, Any] | None]

# Every module the custom-node loader has executed, in any registry, mapped to
# the custom-node root it came from. A directory package keeps its bare name in
# sys.modules, so on reload it may replace an earlier copy of itself from the
# same root, but never a package from another root, nor a module that Python
# or an installed distribution provides.
_CUSTOM_LOADED_MODULES: weakref.WeakKeyDictionary[ModuleType, str] = weakref.WeakKeyDictionary()

_INSTALL_DIR_NAMES = frozenset({"site-packages", "dist-packages"})


def _is_within(path: str | Path, root: str | Path) -> bool:
    try:
        resolved = os.path.normcase(str(Path(path).resolve()))
    except (OSError, RuntimeError):
        return False
    base = os.path.normcase(str(Path(root).resolve()))
    return resolved == base or resolved.startswith(base.rstrip(os.sep) + os.sep)


def _drop_modules(name: str, module: ModuleType | None, owner_dir: str | Path) -> None:
    """Remove ``module`` from sys.modules, with the submodules it imported.

    The entry under ``name`` is removed only while it is still ``module``: a
    later load may already have put a different module under the same name.
    Submodules are matched by location, so nothing outside ``owner_dir`` goes.
    """
    if module is not None and sys.modules.get(name) is module:
        sys.modules.pop(name, None)
    prefix = f"{name}."
    # list() copies the keys in one step, so a concurrent import elsewhere
    # cannot change the dict while it is being scanned.
    for key in list(sys.modules):
        if not key.startswith(prefix):
            continue
        sub_file = getattr(sys.modules.get(key), "__file__", None)
        if sub_file and _is_within(sub_file, owner_dir):
            sys.modules.pop(key, None)


def _custom_module_root(module: object) -> str | None:
    """The custom-node root ``module`` was loaded from, or None."""
    # sys.modules may hold objects other than modules, which cannot be keys.
    if not isinstance(module, ModuleType):
        return None
    return _CUSTOM_LOADED_MODULES.get(module)


def custom_folder_of(node_class: Any) -> str | None:
    """The custom-node root a person's own *node_class* was loaded from, None for any other class."""
    name = str(getattr(node_class, "__module__", "") or "")
    for loaded in (name, name.partition(".")[0]):
        root = _custom_module_root(sys.modules.get(loaded))
        if root is not None:
            return root
    return None


def _is_installed_location(path: str | Path) -> bool:
    """Whether ``path`` lies where Python or pip put installed code."""
    try:
        resolved = Path(path).resolve()
    except (OSError, RuntimeError):
        return False
    if any(part.lower() in _INSTALL_DIR_NAMES for part in resolved.parts):
        return True
    prefixes = {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix}
    return any(prefix and _is_within(resolved, prefix) for prefix in prefixes)


def _installed_namespace_portion(locations: Any, custom_root: str) -> str | None:
    """Return the first installed portion of a namespace package, if any.

    Portions inside the custom-node root or directly in the working directory
    are ignored: they are plain folders, and counting them would make the
    outcome depend on where the app was started.
    """
    try:
        cwd = Path.cwd().resolve()
    except OSError:
        cwd = None
    for location in list(locations or ()):
        if _is_within(location, custom_root):
            continue
        try:
            if cwd is not None and Path(location).resolve().parent == cwd:
                continue
        except (OSError, RuntimeError):
            pass
        if _is_installed_location(location):
            return str(location)
    return None


def _package_name_conflict(name: str, custom_root: str) -> str | None:
    """Explain why a bare-named custom package would shadow another module.

    Returns None when ``name`` is free to use. Directory packages keep their
    own top-level name because they absolute-import themselves, so the name
    must not belong to the standard library, to a package loaded from another
    custom-node root, or to anything installed outside the custom-node root.
    """
    top = name.partition(".")[0]
    if top in sys.stdlib_module_names or top in sys.builtin_module_names:
        return f"its name shadows the standard-library module '{top}'"
    root_key = os.path.normcase(custom_root)
    for candidate in dict.fromkeys((top, name)):
        if candidate not in sys.modules:
            continue
        existing = sys.modules.get(candidate)
        owner = _custom_module_root(existing)
        if owner is not None:
            if os.path.normcase(owner) == root_key:
                continue
            return f"its name is already used by the custom node package '{candidate}' loaded from {owner}"
        origin = getattr(existing, "__file__", None) or "the running application"
        return f"its name shadows the already imported module '{candidate}' ({origin})"
    if top in sys.modules:
        return None
    try:
        spec = importlib.util.find_spec(top)
    except Exception as exc:  # noqa: BLE001 - an import hook may raise anything
        return f"its name could not be checked against installed modules ({type(exc).__name__}: {exc})"
    if spec is None:
        return None
    if spec.origin is None:
        # A namespace package has no file of its own. It is still taken when
        # an installed distribution contributes a portion to it: loading the
        # custom package under that name would break the distribution's
        # later imports of its subpackages.
        portion = _installed_namespace_portion(spec.submodule_search_locations, custom_root)
        if portion is None:
            return None
        return f"its name shadows the installed namespace package '{top}' ({portion})"
    if not spec.has_location:
        return f"its name shadows the built-in module '{top}'"
    if _is_within(spec.origin, custom_root):
        return None
    return f"its name shadows the installed module '{top}' ({spec.origin})"


class CustomNodeLoader:
    """Executes the custom-node modules of a directory and collects their nodes.

    Single files load under a namespaced module name and can never replace
    another module. Directory packages keep their own name, because they
    import themselves absolutely, and are refused when that name already
    belongs to the standard library, an installed module or a package loaded
    from another custom-node root.
    """

    def __init__(
        self,
        node_classes: Callable[[ModuleType], Iterable[Type[BaseNode]]],
        check: Callable[[Type[BaseNode]], None],
    ) -> None:
        """
        Args:
            node_classes: Yields the node classes a module brings.
            check: Raises for a class the registry refuses.
        """
        self._node_classes = node_classes
        self._check = check
        # Modules executed per custom root, so a reload can release them.
        self._modules: dict[str, dict[str, ModuleType]] = {}
        # Keeps two loads from interleaving their sys.modules updates. The
        # registry holds it across a load and the swap that follows.
        self.lock = threading.Lock()

    def stage(self, custom_path: Path, custom_root: str) -> tuple[list[StagedNode], dict[str, str]]:
        """Import every entry of ``custom_path``; the caller holds ``lock``.

        Returns the node classes found and the reason for each refusal, keyed
        by the path of a refused package or, for a refused class, the path of
        its file and its name. Nothing is registered here.
        """
        staged: list[StagedNode] = []
        refusals: dict[str, str] = {}
        # The previous modules leave sys.modules before anything is executed
        # again, so a reloaded package re-imports its submodules instead of
        # picking up the stale copies.
        self._release_modules(custom_root)
        if not custom_path.exists():
            logger.info("Custom nodes directory does not exist: %s", custom_path)
            return staged, refusals
        for entry in sorted(custom_path.iterdir()):
            if entry.name.startswith("_") or entry.name.endswith(".pyc"):
                continue
            try:
                self._stage_entry(entry, custom_root, staged, refusals)
            except Exception as exc:
                logger.warning("Failed to load custom node %s: %s", entry.name, exc)
        return staged, refusals

    def _stage_entry(
        self,
        entry: Path,
        custom_root: str,
        staged: list[StagedNode],
        refusals: dict[str, str],
    ) -> None:
        """Import one custom-node file or package and append its node classes."""
        if entry.is_file() and entry.suffix == ".py":
            module_name = self.module_name_for_entrypoint(custom_root, entry.stem)
            module = self._load_module(module_name, entry, custom_root)
            if module:
                self._stage_node_classes(module, None, staged, refusals)
        elif entry.is_dir() and (entry / "bionodulo.toml").exists():
            self._stage_manifest_package(entry, custom_root, staged, refusals)
        elif entry.is_dir() and (entry / "__init__.py").exists():
            conflict = _package_name_conflict(entry.name, custom_root)
            if conflict is not None:
                message = (
                    f"Custom node package '{entry.name}' was not loaded: {conflict}. "
                    "Rename the package directory to load it."
                )
                refusals[str(Path(custom_root) / entry.name)] = message
                logger.warning(message)
                return
            module = self._load_module(entry.name, entry / "__init__.py", custom_root)
            if module:
                self._stage_node_classes(module, None, staged, refusals)

    def _stage_node_classes(
        self,
        module: ModuleType,
        package: dict[str, Any] | None,
        staged: list[StagedNode],
        refusals: dict[str, str],
    ) -> None:
        """Append the node classes of ``module``; a refused one is named and leaves the others alone."""
        for node_class in self._node_classes(module):
            try:
                self._check(node_class)
            except Exception as exc:  # noqa: BLE001 - the class is somebody's own code
                reason = str(exc) if isinstance(exc, ValueError) else f"{type(exc).__name__}: {exc}"
                # A class may come from another file of its package.
                source = getattr(sys.modules.get(node_class.__module__), "__file__", None) or module.__file__
                message = (
                    f"Custom step class '{node_class.__name__}' in {Path(str(source)).name} was not loaded: {reason}"
                )
                refusals[f"{module.__file__}::{node_class.__name__}"] = message
                logger.warning("%s. The other steps of the file are not affected.", message)
                continue
            for text in unread_versions(node_class):
                logger.warning(
                    "Custom step class '%s' names no version the app can read in %s. Write it as 'samtools==1.23.1'.",
                    node_class.__name__,
                    text,
                )
            staged.append((node_class, package))

    def _load_module(self, name: str, path: Path, custom_root: str) -> ModuleType | None:
        module = _load_module_from_path(name, path)
        if module is not None:
            self._modules.setdefault(custom_root, {})[name] = module
            _CUSTOM_LOADED_MODULES[module] = custom_root
        return module

    def module_files(self, custom_root: str) -> list[Path]:
        """The source files of the modules last executed from ``custom_root``, submodules included."""
        files: dict[str, Path] = {}
        for name, module in self._modules.get(custom_root, {}).items():
            prefix = f"{name}."
            submodules = [loaded for key, loaded in list(sys.modules.items()) if key.startswith(prefix)]
            for loaded in (module, *submodules):
                source = getattr(loaded, "__file__", None) if isinstance(loaded, ModuleType) else None
                if isinstance(source, str) and source.endswith(".py") and _is_within(source, custom_root):
                    files.setdefault(os.path.normcase(source), Path(source))
        return list(files.values())

    def _release_modules(self, custom_root: str) -> None:
        """Drop every module previously executed from one custom-node root."""
        for name, module in self._modules.pop(custom_root, {}).items():
            _drop_modules(name, module, custom_root)

    def _stage_manifest_package(
        self,
        package_dir: Path,
        custom_root: str,
        staged: list[StagedNode],
        refusals: dict[str, str],
    ) -> None:
        """Load modules declared by a custom node package manifest."""
        try:
            from bionodulo.manager.custom_nodes import load_package_manifest

            manifest = load_package_manifest(package_dir)
        except Exception as exc:
            logger.warning("Failed to load custom node package manifest %s: %s", package_dir, exc)
            return

        entrypoints = manifest.entrypoints or ["__init__"]
        for entrypoint in entrypoints:
            module_path = self._entrypoint_path(package_dir, entrypoint)
            if module_path is None:
                logger.warning(
                    "Custom node package %s entrypoint %r was not found",
                    package_dir.name,
                    entrypoint,
                )
                continue
            module_name = self.module_name_for_entrypoint(custom_root, package_dir.name, entrypoint)
            module = self._load_module(module_name, module_path, custom_root)
            if module:
                package_info = {
                    "name": manifest.name,
                    "version": manifest.version,
                    "repository": manifest.repository,
                    "directory": manifest.directory,
                    "entrypoint": entrypoint,
                    "requirements": list(manifest.requirements),
                    "manifest_present": manifest.manifest_present,
                }
                self._stage_node_classes(module, package_info, staged, refusals)

    @staticmethod
    def _entrypoint_path(package_dir: Path, entrypoint: str) -> Path | None:
        """Resolve a manifest entrypoint module path inside a package directory."""
        entry = entrypoint.strip()
        if not entry:
            return None
        package_root = package_dir.resolve()
        parts = [part for part in entry.replace("/", ".").split(".") if part]
        if parts and parts[0] == package_dir.name:
            parts = parts[1:]
        if not parts:
            candidates = [package_dir / "__init__.py"]
        else:
            candidate = package_dir.joinpath(*parts)
            candidates = [candidate.with_suffix(".py"), candidate / "__init__.py"]

        for candidate in candidates:
            try:
                candidate.resolve().relative_to(package_root)
            except ValueError:
                continue
            if candidate.exists() and candidate.is_file():
                return candidate
        return None

    @staticmethod
    def module_name_for_entrypoint(custom_root: str, package_name: str, entrypoint: str = "") -> str:
        """Return the sys.modules name for a custom-node file or package entrypoint.

        The digest covers the root and both name parts, so two custom roots, or
        a file ``a_b.py`` beside a package ``a`` with entrypoint ``b``, never
        share a module name. The readable suffix keeps tracebacks legible.
        """
        key = "\0".join((custom_root, package_name, entrypoint))
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]
        readable = f"{package_name}_{entrypoint}" if entrypoint else package_name
        raw = f"bionodulo_custom_{digest}_{readable}"
        return "".join(char if char.isalnum() or char == "_" else "_" for char in raw)


def _load_module_from_path(name: str, path: Path) -> ModuleType | None:
    """Execute the Python file at ``path`` as module ``name``; None on failure."""
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        prefix = f"{name}."
        previous = {
            key: value
            for key, value in list(sys.modules.items())
            if key == name or key.startswith(prefix)
        }
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            # A half-initialised module must not stay importable under
            # this name, nor keep the submodules it got as far as importing.
            # Whatever was loaded under these names before (another
            # registry's copy of the same package) is put back as it was.
            _drop_modules(name, module, path.parent)
            sys.modules.update(previous)
            raise
        return module
    except Exception as exc:
        logger.warning("Failed to load module %s from %s: %s", name, path, exc)
        return None
