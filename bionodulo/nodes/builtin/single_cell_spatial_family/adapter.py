"""Shared source identity and script preparation for Scanpy/Squidpy nodes."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, ClassVar, Mapping

from bionodulo.core.paths import new_script_folder
from bionodulo.nodes.command_node import CommandNode, only_runs_its_command


# Cell Ranger 9.0.1 asks for these files of a reference before it counts
# (check_refdata in lib/python/cellranger/preflight.py), and for one of the two annotations.
CELL_RANGER_REFERENCE_FILES = (
    "reference.json",
    "fasta/genome.fa",
    "star/chrLength.txt",
    "star/chrNameLength.txt",
    "star/chrName.txt",
    "star/chrStart.txt",
    "star/Genome",
    "star/genomeParameters.txt",
    "star/SA",
    "star/SAindex",
)
CELL_RANGER_ANNOTATION_FILES = ("genes/genes.gtf", "genes/genes.gtf.gz")

SCANPY_COMMIT = "b8c7d1083c518f9a57e325f0e6574f9cd41afa21"
SQUIDPY_COMMIT = "e36a6f833c7eccdce62a89c668f90dc12164ae6d"


def path_value(value: Any) -> str:
    try:
        result = os.fsdecode(os.fspath(value))
    except TypeError:
        return ""
    return result if result.strip() else ""


def validate_int(
    value: Any,
    key: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> bool | str:
    if isinstance(value, bool) or not isinstance(value, int):
        return f"Input '{key}' must be an integer"
    if minimum is not None and value < minimum:
        return f"Input '{key}' must be at least {minimum}"
    if maximum is not None and value > maximum:
        return f"Input '{key}' must be at most {maximum}"
    return True


def validate_number(
    value: Any,
    key: str,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> bool | str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return f"Input '{key}' must be a number"
    number = float(value)
    if minimum is not None and number < minimum:
        return f"Input '{key}' must be at least {minimum:g}"
    if maximum is not None and number > maximum:
        return f"Input '{key}' must be at most {maximum:g}"
    return True


def validate_run_id(value: Any, key: str = "run_id") -> bool | str:
    run_id = str(value)
    if not run_id or len(run_id) > 64:
        return f"Input '{key}' must contain 1 to 64 characters"
    if any(not (char.isalnum() or char in "_-") for char in run_id):
        return f"Input '{key}' may only contain letters, numbers, underscores, and hyphens"
    return True


class PythonScriptNode(CommandNode):
    """Prepare one bounded Python script and require its declared outputs."""

    REQUIRED_EXECUTABLES = ["python"]
    SHELL = False
    # Python puts the folder of the script it starts first on the module path.
    # The script lies in a folder of its own (_prepare_script), so the step
    # folder, where another step can leave a module, is not that folder;
    # PYTHONSAFEPATH=1 (Python 3.11 and later) keeps it off the path as well.
    ENV_VARS = {"PYTHONSAFEPATH": "1"}
    RUN_IN_NODE_OUTPUT_DIR = True
    CONDA_PACKAGE_CONSTRAINTS: ClassVar[Mapping[str, str]] = {}
    REQUIRED_PATH_INPUTS: ClassVar[tuple[str, ...]] = ()
    OUTPUT_FILENAMES: ClassVar[tuple[str, ...]] = ()
    SCRIPT_FILENAME = "run.py"
    PREVIEW_LABELS: ClassVar[tuple[str | None, ...]] = ()
    EXIT_SEMANTICS = "Python exit code 0 plus all planned outputs is success; otherwise the node fails."

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        raise NotImplementedError

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_dir = Path(output_dir) / cls.NODE_ID
        node_dir.mkdir(parents=True, exist_ok=True)
        return [node_dir / name for name in cls.OUTPUT_FILENAMES]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        for key in cls.REQUIRED_PATH_INPUTS:
            if not path_value(inputs.get(key)):
                return f"Input '{key}' must be a non-empty path-like value"
        return True

    @classmethod
    def build_script(cls, inputs: dict[str, Any], outputs: list[Path]) -> str:
        raise NotImplementedError

    @classmethod
    def _prepare_script(cls, inputs: dict[str, Any], outputs: list[Path]) -> Path:
        validation = cls.VALIDATE_INPUTS(inputs)
        if validation is not True:
            raise ValueError(str(validation))
        node_dir = outputs[0].parent
        node_dir.mkdir(parents=True, exist_ok=True)
        # A folder made for this script, which holds nothing else: before Python
        # 3.11 PYTHONSAFEPATH is ignored and the script's own folder comes first
        # on the module path, so that folder may not be the step folder.
        folder = new_script_folder(node_dir, cls.SCRIPT_FILENAME)
        script_path = folder / cls.SCRIPT_FILENAME
        script_path.write_text(cls.build_script(inputs, outputs), encoding="utf-8")
        inputs["_script_path"] = str(script_path)
        return script_path

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        cls._prepare_script(inputs, outputs)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        validation = cls.VALIDATE_INPUTS(inputs)
        if validation is not True:
            raise ValueError(str(validation))
        script_path = inputs.get("_script_path")
        if not script_path:
            output = Path(str(inputs.get("output", inputs.get("output_dir", "."))))
            outputs = [output / name for name in cls.OUTPUT_FILENAMES]
            script_path = cls._prepare_script(inputs, outputs)
        return ["python", str(script_path)]

    @only_runs_its_command
    async def run(self, **kwargs: Any) -> tuple[str, ...]:
        context = kwargs.get("context")
        result = await super().run(**kwargs)
        paths = tuple(result)
        if context is not None and hasattr(context, "register_preview"):
            for path, label in zip(paths, self.PREVIEW_LABELS, strict=False):
                if label:
                    context.register_preview(Path(path), label=label)
        return paths
