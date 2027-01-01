"""BaseNode class - the abstract base for all BioNodulo nodes."""
from __future__ import annotations

import abc
import json
import hashlib
import re
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Optional, Union

from bionodulo.core.files_read import TEXT_SHAPES, text_shapes
from bionodulo.core.older_inputs import OlderInput, refuse_unusable_names
from bionodulo.nodes.types import file_extension_for

if TYPE_CHECKING:
    from bionodulo.nodes.in_shell import ShellStep


def path_probe_is_file(value: object) -> bool:
    """Probe whether a value is an existing file without raising.

    Path-or-inline inputs carry arbitrary payloads (sequences, JSON blobs);
    ``Path(x).is_file()`` raises ENAMETOOLONG on Linux for long inline
    strings, so every probe must go through this guard.
    """
    text = str(value) if value is not None else ""
    if not text or len(text) > 4096 or "\n" in text:
        return False
    try:
        return Path(text).expanduser().is_file()
    except OSError:
        return False


class BaseNode(abc.ABC):
    """Abstract base class for all BioNodulo workflow nodes."""

    NODE_ID: ClassVar[str] = ""
    DISPLAY_NAME: ClassVar[str] = ""
    CATEGORY: ClassVar[str] = "general"
    DESCRIPTION: ClassVar[str] = ""
    SEARCH_ALIASES: ClassVar[list[str]] = []
    RETURN_TYPES: ClassVar[tuple[str, ...]] = ()
    RETURN_NAMES: ClassVar[tuple[str, ...]] = ()
    FUNCTION: ClassVar[str] = "run"
    OUTPUT_NODE: ClassVar[bool] = False
    VISUAL_ONLY: ClassVar[bool] = False
    EXPERIMENTAL: ClassVar[bool] = False
    REQUIRES_EXTERNAL_TOOLS: ClassVar[bool] = True
    REQUIRES_GPU: ClassVar[bool] = False
    REQUIRED_EXECUTABLES: ClassVar[list[str]] = []
    REQUIRED_CONDA_PACKAGES: ClassVar[list[str]] = []
    REQUIRED_R_PACKAGES: ClassVar[list[str]] = []
    DOCUMENTATION_URL: ClassVar[str] = ""
    CITATION_DOIS: ClassVar[list[str]] = []
    CITATION_URLS: ClassVar[list[str]] = []
    CITATION_TEXT: ClassVar[str] = ""
    KNOWLEDGE: ClassVar[dict[str, Any] | None] = None
    VERSION: ClassVar[str] = "1.0.0"
    PREVIOUS_VERSIONS: ClassVar[list[str]] = []
    DEPRECATED: ClassVar[bool] = False
    DEPRECATION_MESSAGE: ClassVar[str] = ""
    REPLACED_BY: ClassVar[str] = ""
    MIGRATIONS: ClassVar[list[dict[str, Any]]] = []
    ENVIRONMENT: ClassVar[dict[str, Any]] = {}
    # What the licence of the program this step starts forbids being paid for, as the end of "a program that ...";
    # empty for a step whose tools may be used for money. A run of such a step on BioNodulo's own paid cloud
    # would be BioNodulo selling the use of somebody else's program: the website refuses it, and the editor
    # says so before the run. On the computer of the person who runs it nothing changes: the licence is theirs
    # to keep (bionodulo/workflow/validation.py, preflight_facts).
    NON_COMMERCIAL: ClassVar[str] = ""
    # Why the node runs on Linux only, as the end of "because ..."; empty for one that runs wherever its tools do.
    # On a Mac its packages are left out of the workflow's environment and the engine refuses to start it.
    LINUX_ONLY: ClassVar[str] = ""
    # Whom the step asks over the internet by itself, such as "NCBI"; empty for one that does not, or only when an
    # address is typed into a file input. The guide of an exported pipeline says it: on a cluster the computers that
    # run the steps often have no internet.
    ONLINE_SERVICE: ClassVar[str] = ""
    GIT_URL: ClassVar[str] = ""  # Required for custom nodes: source repository
    GIT_COMMIT: ClassVar[str] = ""  # Optional: pinned commit hash
    # The files a node reads that no input is the path of, so that a change of
    # one is noticed; see bionodulo/core/files_read.py for the shapes and endings.
    # Inputs that hold a path inside a longer text, each with the shape of the text.
    FILES_IN_TEXT: ClassVar[dict[str, str]] = {}
    # Inputs next to whose file the node reads others, each with their endings.
    FILES_BESIDE: ClassVar[dict[str, tuple[str, ...]]] = {}
    # Inputs whose file the node only names, watches or hands on and never opens. It may be one that is still being
    # written, so nobody asks whether it is whole.
    FILES_ONLY_NAMED: ClassVar[tuple[str, ...]] = ()
    # Names an input had before, which saved workflows may hold; see bionodulo/core/older_inputs.py.
    OLDER_INPUTS: ClassVar[dict[str, OlderInput]] = {}

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        """Declare input ports: required, optional, hidden."""
        return {"required": {}, "optional": {}, "hidden": {}}

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        """Validate inputs before execution. Return True or error message."""
        input_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in input_types.get(category, {}).items():
                type_name = spec[0] if isinstance(spec, (list, tuple)) else spec
                options = spec[1] if isinstance(spec, (list, tuple)) and len(spec) > 1 else None
                value = inputs.get(name)
                # An input declared multiple takes a list, whose items keep to the rule of a single value.
                several = isinstance(options, dict) and options.get("multiple") is True
                numbers = value if several and isinstance(value, (list, tuple)) else (value,)
                if category == "required" and value is None:
                    return f"Required input '{name}' is missing"
                if value is not None:
                    if type_name == "BOOLEAN" and not isinstance(value, bool):
                        return f"Input '{name}' must be a boolean"
                    if type_name == "INT" and not all(isinstance(number, int) for number in numbers):
                        return f"Input '{name}' must be an integer"
                    if type_name == "FLOAT" and not all(isinstance(number, (int, float)) for number in numbers):
                        return f"Input '{name}' must be a number"
        return True

    @classmethod
    def IS_CHANGED(cls, inputs: dict[str, Any]) -> str:
        """Return a hash representing current input state for cache invalidation."""
        serialized = cls._serialize_inputs(inputs)
        return hashlib.sha256(serialized.encode()).hexdigest()[:16]

    @classmethod
    def OTHER_FILES_READ(cls, inputs: dict[str, Any]) -> Iterable[str | Path]:
        """Further files the node reads with these *inputs*, such as those a sheet lists; one that is not there is ignored."""
        return ()

    @classmethod
    def reference_cache_id(cls, inputs: dict[str, Any], tool_version: Optional[str]) -> Optional[str]:
        """Opt-in shared reference-data cache (perf §15 #3).

        Override in nodes that BUILD a large reusable reference (STAR/kraken/
        cellranger indexes) to return a content-addressed id. When the cache is
        enabled (REFERENCE_CACHE_BUCKET set), CommandNode.run stages a pre-built
        artifact from the shared store instead of rebuilding, and publishes a
        freshly-built one for later runs. Default None = node builds normally.

        Make the id with ``reference_cache.compute_ref_id`` from every file the
        reference is made from, ``tool_version`` (what the tool that runs says
        of itself, see ``CommandNode.TOOL_VERSION_COMMAND``; None when that is
        not known) and every setting that changes the result. It reads the
        files whole, so it is called in a worker thread.
        """
        return None

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        """Plan output file paths for this node."""
        output_dir = Path(output_dir)
        paths: list[Path] = []
        for i, ret_type in enumerate(cls.RETURN_TYPES):
            name = cls.RETURN_NAMES[i] if i < len(cls.RETURN_NAMES) else f"output_{i}"
            ext = file_extension_for(ret_type)
            paths.append(output_dir / cls.NODE_ID / f"{name}{ext}")
        return paths

    @classmethod
    def OUTPUTS_BEFORE_THE_RUN(cls, inputs: dict[str, Any], step_dir: Path) -> dict[str, Any] | None:
        """What :meth:`run` will hand on, by output, when *inputs* alone say it; None when only the run can tell.

        For a node with a ``run`` of its own whose files always get the same
        names in *step_dir*, the step's folder. An exported pipeline can then
        give the tool behind it these paths; without it that tool is started
        by BioNodulo. Nothing may be looked up on the disk. It holds for the
        ``run`` of the same class: a class that changes ``run`` says it anew.
        """
        return None

    @classmethod
    def IN_A_SHELL(cls, inputs: dict[str, Any], step_dir: Path) -> ShellStep | None:
        """What :meth:`run` does with these *inputs*, as commands of a POSIX shell; None when it takes Python.

        For a step without a tool that only looks at its input, copies it or
        hands it on. An exported pipeline then runs it without BioNodulo. What
        ``VALIDATE_INPUTS`` asks of the files is asked there as well and need
        not be in the commands. Goes with :meth:`OUTPUTS_BEFORE_THE_RUN`, and
        holds like that for the ``run`` of the same class.
        """
        return None

    @classmethod
    def FILES_IN_OUTPUTS(cls, inputs: dict[str, Any]) -> dict[str, tuple[tuple[str, ...], ...]]:
        """By output that is a folder, the names of the files the tool leaves there, where the inputs alone say them.

        A tool that writes its files in one of two forms, such as the index of
        a large genome, names both, the usual one first. ``VERIFY_OUTPUTS`` has
        to refuse a folder without one of the files. An exported pipeline can
        then start the tool that reads the folder without BioNodulo.
        """
        return {}

    @classmethod
    def lifecycle_metadata(cls) -> dict[str, Any]:
        """Return version lifecycle hints for UI and workflow manifests."""
        status = "deprecated" if cls.DEPRECATED else "active"
        return {
            "status": status,
            "deprecated": cls.DEPRECATED,
            "deprecation_message": cls.DEPRECATION_MESSAGE,
            "replaced_by": cls.REPLACED_BY,
        }

    @classmethod
    def versioning_metadata(cls) -> dict[str, Any]:
        """Return node version compatibility and migration metadata."""
        return {
            "current": cls.VERSION,
            "previous": list(cls.PREVIOUS_VERSIONS),
            "migrations": [dict(migration) for migration in cls.MIGRATIONS],
        }

    @classmethod
    def validate_metadata_contract(cls) -> None:
        """Validate node-author metadata that downstream tools consume."""
        if cls.KNOWLEDGE is not None:
            from bionodulo.nodes.knowledge import validate_knowledge

            validate_knowledge(cls.KNOWLEDGE, node_id=cls.NODE_ID)
        for name, shape in text_shapes(cls).items():
            if shape not in TEXT_SHAPES:
                raise ValueError(
                    f"{cls.NODE_ID or cls.__name__}.FILES_IN_TEXT[{name!r}] must be one of: {', '.join(TEXT_SHAPES)}"
                )
        refuse_unusable_names(cls)
        if not isinstance(cls.LINUX_ONLY, str):
            raise ValueError(f"{cls.NODE_ID or cls.__name__}.LINUX_ONLY must be a text that says why")
        if not isinstance(cls.VERSION, str) or not cls.VERSION:
            raise ValueError(f"{cls.NODE_ID or cls.__name__}.VERSION must be a non-empty string")
        if not isinstance(cls.PREVIOUS_VERSIONS, list) or not all(
            isinstance(version, str) and version for version in cls.PREVIOUS_VERSIONS
        ):
            raise ValueError(f"{cls.NODE_ID or cls.__name__}.PREVIOUS_VERSIONS must be a list of strings")
        if not isinstance(cls.MIGRATIONS, list):
            raise ValueError(f"{cls.NODE_ID or cls.__name__}.MIGRATIONS must be a list")
        for migration in cls.MIGRATIONS:
            if not isinstance(migration, dict):
                raise ValueError(f"{cls.NODE_ID or cls.__name__}.MIGRATIONS entries must be dictionaries")
            if not isinstance(migration.get("from_version"), str) or not migration["from_version"]:
                raise ValueError(f"{cls.NODE_ID or cls.__name__}.MIGRATIONS entries require from_version")
            if not isinstance(migration.get("to_version"), str) or not migration["to_version"]:
                raise ValueError(f"{cls.NODE_ID or cls.__name__}.MIGRATIONS entries require to_version")

    @abc.abstractmethod
    async def run(self, **kwargs: Any) -> Union[tuple[Any, ...], dict[str, Any]]:
        """Execute node logic. Called by the workflow engine."""
        ...

    @classmethod
    def _serialize_inputs(cls, inputs: dict[str, Any]) -> str:
        """Serialize inputs into a stable string for hashing."""
        def _serialize(val: Any) -> Any:
            if isinstance(val, Path):
                return str(val)
            if isinstance(val, (list, tuple)):
                return [_serialize(v) for v in val]
            if isinstance(val, dict):
                return {k: _serialize(v) for k, v in sorted(val.items())}
            return val
        return json.dumps(_serialize(inputs), sort_keys=True, default=str)

    @classmethod
    def _default_output_name(
        cls,
        input_value: Any,
        suffix: str = "",
        extension: str = ".out",
        output_dir: str | Path | None = None,
    ) -> Path:
        """Generate a default output file name from an input value."""
        if input_value is None:
            stem = cls.NODE_ID
        else:
            stem = Path(str(input_value)).stem
            stem = re.sub(r'\.(gz|bz2|xz|zip)$', "", stem)
        if suffix:
            name = f"{stem}_{suffix}{extension}"
        else:
            name = f"{stem}{extension}"
        if output_dir is not None:
            return Path(output_dir) / cls.NODE_ID / name
        return Path(name)
