"""One workflow run twice: by the engine as a whole, and step by step as its export says.

The second run has nothing but what an exported pipeline has. Each step works
in an empty folder of its own, as in Nextflow or CWL: beside it lie the files
it names, the folders of the steps in ``after``, read-only, and nothing else.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

from bionodulo.converter.portable import PortablePipeline, portable_pipeline
from bionodulo.converter.run_step import RECORD, Places
from bionodulo.core.config import Settings
from bionodulo.execution.headless import build_executor
from bionodulo.execution.posix_shell import posix_shell_program
from bionodulo.nodes.registry import NodeRegistry

REPOSITORY = Path(__file__).resolve().parents[2]

CUSTOM_STEPS = '''
"""Steps of a person's own: cheap commands, and Python that hands on every kind of value."""
import json
from pathlib import Path

from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.command_node import CommandNode


class _Mine:
    GIT_URL = "https://example.org/steps"


class Make(_Mine, CommandNode):
    NODE_ID = "xp_make"
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("made",)
    COMMAND = ["python", "-c", "import sys; open(sys.argv[2], 'w').write(sys.argv[1] + chr(10))",
               "{params.text}", "{output}/made file.txt"]

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"text": ("STRING", {"default": "a default"})}, "optional": {"after": ("ANY", {})}}

    @classmethod
    def PLAN_OUTPUTS(cls, inputs, output_dir):
        super().PLAN_OUTPUTS(inputs, output_dir)
        return [Path(output_dir) / cls.NODE_ID / "made file.txt"]


class Join(_Mine, CommandNode):
    NODE_ID = "xp_join"
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("joined",)
    STDOUT_OUTPUT_INDEX = 0
    COMMAND = ["python", "-c", "import sys; [print(open(p).read().strip()) for p in sys.argv[1:]]", "{inputs.files}"]

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"files": ("FILE_LIST", {})}, "optional": {"threads": ("INT", {"default": 3})}}


class Loud(_Mine, CommandNode):
    NODE_ID = "xp_loud"
    SHELL = True
    RETURN_TYPES = ("TXT", "TXT")
    RETURN_NAMES = ("loud", "twice")
    COMMAND = ["cat", "{inputs.file}", "|", "tr", "a-z", "A-Z", ">", "{output}/loud.txt", "&&",
               "paste", "{output}/loud.txt", "{output}/loud.txt", ">", "{output}/twice.txt"]

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"file": ("TXT", {})}}

    @classmethod
    def PLAN_OUTPUTS(cls, inputs, output_dir):
        super().PLAN_OUTPUTS(inputs, output_dir)
        return [Path(output_dir) / cls.NODE_ID / name for name in ("loud.txt", "twice.txt")]


class InBash(_Mine, CommandNode):
    NODE_ID = "xp_bash"
    SHELL = True
    RUN_IN_NODE_OUTPUT_DIR = True
    ENV_VARS = {"XP_WORD": "it's $HOME"}
    RETURN_TYPES = ("TXT",)
    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"file": ("FILE", {}), "word": ("STRING", {"default": "x"})}}

    @classmethod
    def PLAN_OUTPUTS(cls, inputs, output_dir):
        super().PLAN_OUTPUTS(inputs, output_dir)
        return [Path(output_dir) / cls.NODE_ID / "out.txt"]

    @classmethod
    def render_command(cls, inputs):
        import shlex
        return f"paste <(cat {shlex.quote(inputs['file'])}) <(printf '%s' {shlex.quote(inputs['word'])}) > out.txt" \\
               ' && printf "%s" "$XP_WORD" >> out.txt'


class Prepared(_Mine, CommandNode):
    NODE_ID = "xp_prepared"
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("copy",)
    COMMAND = ["python", "-c", "import sys, shutil; shutil.copy(sys.argv[1], sys.argv[2])",
               "{output}/prepared.txt", "{output}/copy.txt"]

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"file": ("FILE", {})}}

    @classmethod
    def PLAN_OUTPUTS(cls, inputs, output_dir):
        super().PLAN_OUTPUTS(inputs, output_dir)
        return [Path(output_dir) / cls.NODE_ID / "copy.txt"]

    @classmethod
    def PREPARE_EXECUTION(cls, inputs, outputs):
        text = Path(inputs["file"]).read_text().strip()
        (outputs[0].parent / "prepared.txt").write_text(f"prepared {text}")


class Staged(_Mine, CommandNode):
    """Puts its input under another name into its folder, writes its program there, and looks at the result."""
    NODE_ID = "xp_staged"
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("copy",)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"file": ("FILE", {}), "word": ("STRING", {"default": "x"})}}

    @classmethod
    def VALIDATE_INPUTS(cls, inputs):
        return Path(inputs["file"]).is_file() or "no file"

    @classmethod
    def PLAN_OUTPUTS(cls, inputs, output_dir):
        super().PLAN_OUTPUTS(inputs, output_dir)
        return [Path(output_dir) / cls.NODE_ID / "copy.txt"]

    @classmethod
    def PREPARE_EXECUTION(cls, inputs, outputs):
        import os
        if Path(inputs["file"]).stat().st_size == 0:
            raise ValueError("empty")
        folder = outputs[0].parent
        (folder / "in put").mkdir()
        os.link(inputs["file"], folder / "in put" / "text.txt")
        lines = [
            f"text = open({json.dumps((folder / 'in put' / 'text.txt').as_posix())}).read()",
            f"open({json.dumps(outputs[0].as_posix())}, 'w').write(text + {inputs['word']!r})", "",
        ]
        (folder / "program.py").write_text("\\n".join(lines), encoding="utf-8")

    @classmethod
    def render_command(cls, inputs):
        return ["python", inputs["output"] + "/program.py"]

    @classmethod
    def VERIFY_OUTPUTS(cls, inputs, outputs):
        if not outputs[0].is_file() or outputs[0].stat().st_size == 0:
            raise RuntimeError("nothing was copied")


class Full(_Mine, CommandNode):
    """Leaves its folder, and asks for its files from the root of the disk."""
    NODE_ID = "xp_full"
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"file": ("FILE", {})}, "optional": {"folder": ("DIRECTORY", {})}}

    @classmethod
    def PLAN_OUTPUTS(cls, inputs, output_dir):
        super().PLAN_OUTPUTS(inputs, output_dir)
        return [Path(output_dir) / cls.NODE_ID / "out.txt"]

    @classmethod
    def render_command(cls, inputs):
        import os
        code = "import os, sys; os.chdir(sys.argv[2]); open(sys.argv[3], 'w').write(open(sys.argv[1]).read() + str(sorted(os.listdir('.'))))"
        return ["python", "-c", code, os.path.abspath(inputs["file"]), inputs["folder"], inputs["output"] + "/out.txt"]


class Kinds(_Mine, BaseNode):
    """Hands on values of every kind, with paths of its own and of the step before it."""
    NODE_ID = "xp_kinds"
    RETURN_TYPES = ("JSON", "FILE_LIST", "ANY", "ANY", "FLOAT", "STRING", "ANY")
    RETURN_NAMES = ("json", "files", "mixed", "odd", "number", "text", "nothing")
    REQUIRES_EXTERNAL_TOOLS = False

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"file": ("FILE", {})}}

    def run(self, context=None, **kwargs):
        own = context.node_dir / "sub" / "own.txt"
        own.parent.mkdir()
        own.write_text("own")
        given = str(kwargs["file"])
        return (
            json.dumps({"own": str(own), "given": given, "n": 1}),
            [str(own), given],
            {"own": str(own), "nested": [{"given": given}], "text": f"see {own}, and {given}"},
            {"$set": (2, "./literal"), "list": ["a", ("b",)], "flag": True},
            0.5,
            "results/not a path",
            None,
        )


class Told(_Mine, BaseNode):
    """Writes down what it was given: a path by what lies there."""
    NODE_ID = "xp_told"
    RETURN_TYPES = ("FILE", "ANY")
    RETURN_NAMES = ("told", "same")
    REQUIRES_EXTERNAL_TOOLS = False

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"value": ("ANY", {})}, "optional": {"extra": ("ANY", {}), "seed": ("INT", {"default": 7})}}

    @classmethod
    def seen(cls, value):
        if isinstance(value, dict):
            return ["dict", sorted(([repr(key), cls.seen(item)] for key, item in value.items()), key=repr)]
        if isinstance(value, (list, tuple, set)):
            items = [cls.seen(item) for item in value]
            return [type(value).__name__, sorted(items, key=repr) if isinstance(value, set) else items]
        if isinstance(value, str) and value[:1] in "{[":
            return ["json", cls.seen(json.loads(value))]
        if isinstance(value, (str, Path)) and Path(value).is_absolute() and Path(value).exists():
            return ["file", Path(value).name, Path(value).read_text().strip()]
        if isinstance(value, str) and " " in value:
            return ["text", [cls.seen(word.strip(",")) for word in value.split()]]
        return repr(value)

    def run(self, context=None, value=None, extra=None, seed=7, **_ignored):
        place = context.node_dir / "told.json"
        place.write_text(json.dumps([self.seen(value), self.seen(extra), seed]))
        return (str(place), value)


class Breaks(_Mine, BaseNode):
    NODE_ID = "xp_breaks"
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("out",)
    REQUIRES_EXTERNAL_TOOLS = False

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"value": ("ANY", {})}}

    def run(self, context=None, value=None, **_ignored):
        raise RuntimeError("broken on purpose")


class Second(_Mine, BaseNode):
    """Fails at its first attempt."""
    NODE_ID = "xp_second"
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("out",)
    REQUIRES_EXTERNAL_TOOLS = False
    attempts = 0

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"value": ("ANY", {})}}

    def run(self, context=None, value=None, **_ignored):
        type(self).attempts += 1
        if type(self).attempts == 1:
            raise RuntimeError("not yet")
        return (value,)


class SwitchesOff(_Mine, BaseNode):
    """Keeps a step further on from running, by its id."""
    NODE_ID = "xp_switches_off"
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("out",)
    REQUIRES_EXTERNAL_TOOLS = False
    ROUTES_FLOW = True

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"value": ("ANY", {})}, "optional": {"which": ("STRING", {"default": ""})}}

    def run(self, context=None, value=None, which="", **_ignored):
        return {"outputs": {"out": value}, "skip_downstream": [which]}


class Asks(_Mine, BaseNode):
    """Needs a key, and says only how long it is."""
    NODE_ID = "xp_asks"
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("length",)
    REQUIRES_EXTERNAL_TOOLS = False

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"api_key": ("STRING", {})}, "optional": {"headers": ("JSON", {}), "stored": ("STRING", {})}}

    def run(self, context=None, api_key="", headers="", stored="", **_ignored):
        kept = context.resolve_secret(stored.rpartition("/")[2]) if stored else ""
        return ([len(api_key), str(headers).count("made-up"), len(kept or "")],)


class Folder(_Mine, BaseNode):
    """Hands on its whole folder, and its path in places where people put one."""
    NODE_ID = "xp_folder"
    RETURN_TYPES = ("DIRECTORY", "STRING", "ANY", "STRING")
    RETURN_NAMES = ("folder", "option", "by_path", "json")
    REQUIRES_EXTERNAL_TOOLS = False

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {}}

    def run(self, context=None, **_ignored):
        place = context.node_dir / "part.json"
        place.write_text('{"n": 1}')
        return (str(context.node_dir), f"-L{context.node_dir}", {str(place): 1}, json.dumps({"here": str(context.node_dir)}))


class Opens(_Mine, BaseNode):
    """Finds the files again that it was handed on in those places."""
    NODE_ID = "xp_opens"
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("found",)
    REQUIRES_EXTERNAL_TOOLS = False

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {}, "optional": {name: ("ANY", {}) for name in ("folder", "option", "by_path", "json")}}

    def run(self, context=None, folder="", option="", by_path=(), json="", **_ignored):
        from json import loads
        folders = [folder, option[2:], loads(json)["here"] if json else ""]
        return ([
            *(sorted(path.name for path in Path(place).glob("*.json")) for place in folders if place),
            *(Path(path).read_text() for path in by_path),
        ],)


class Code(_Mine, BaseNode):
    """A few lines of Python as a setting."""
    NODE_ID = "xp_code"
    RETURN_TYPES = ("ANY", "ANY")
    RETURN_NAMES = ("output", "unread")
    REQUIRES_EXTERNAL_TOOLS = False

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"code": ("STRING", {})}, "optional": {"value": ("ANY", {})}}

    def run(self, context=None, code="", value=None, **_ignored):
        space = {"value": value}
        exec(code, space)
        return (space["output"], space.get("unread"))


class WithIndex(Make):
    """A file with an index beside it."""
    NODE_ID = "xp_with_index"
    COMMAND = ["python", "-c", "import sys; [open(sys.argv[1] + end, 'w').write('x') for end in ('', '.idx')]",
               "{output}/made file.txt"]


class _OneFile(_Mine, CommandNode):
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"file": ("FILE", {})}}

    @classmethod
    def PLAN_OUTPUTS(cls, inputs, output_dir):
        super().PLAN_OUTPUTS(inputs, output_dir)
        return [Path(output_dir) / cls.NODE_ID / "out.txt"]


from os import listdir
from os.path import exists


class SeesIndex(_OneFile):
    """Builds its command from what lies beside its input, with functions it imported by name."""
    NODE_ID = "xp_sees_index"

    @classmethod
    def render_command(cls, inputs):
        import os
        beside = listdir(os.path.dirname(inputs["file"]))
        found = exists(inputs["file"] + ".idx") and [name for name in beside if name.endswith(".idx")]
        return ["python", "-c", "import sys; open(sys.argv[2], 'w').write(sys.argv[1])", str(found), inputs["output"] + "/out.txt"]


class Moves(_OneFile):
    """A program that changes its folder itself."""
    NODE_ID = "xp_moves"
    COMMAND = ["python", "-c", "import os, sys; text = open; os.chdir(sys.argv[1]); text('out.txt', 'w').write(text(sys.argv[2]).read())",
               "{output}", "{inputs.file}"]


class BashSigns(_OneFile):
    """Signs of bash that a plain sh takes for something else, without an error for two of them."""
    NODE_ID = "xp_bash_signs"
    SHELL = True

    @classmethod
    def render_command(cls, inputs):
        import shlex
        words = "a=(one two) && b=x && b+=y && printf -v c '%s' it && printf '\\\\x41 %s %s %s' $a $b $c"
        return f"{words} >& {shlex.quote(inputs['output'] + '/out.txt')}"


class Silent(_Mine, BaseNode):
    """A step without an output."""
    NODE_ID = "xp_silent"
    REQUIRES_EXTERNAL_TOOLS = False

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"value": ("ANY", {})}}

    def run(self, **_kwargs):
        return {"outputs": {}}
'''


def registry_with(custom_nodes: Path) -> NodeRegistry:
    """A registry with the steps above, and one more in a package of two files."""
    # Two folders cannot bring a package of one name into one process.
    package = custom_nodes / f"xp_package_{hashlib.sha256(str(custom_nodes).encode()).hexdigest()[:8]}"
    package.mkdir(parents=True, exist_ok=True)
    (custom_nodes / "xp_steps.py").write_text(CUSTOM_STEPS, encoding="utf-8")
    (package / "words.py").write_text('WORD = "from the package"\n', encoding="utf-8")
    (package / "__init__.py").write_text(
        "from bionodulo.nodes.base import BaseNode\n\nfrom .words import WORD\n\n\nclass Packed(BaseNode):\n"
        '    NODE_ID = "xp_packed"\n    GIT_URL = "https://example.org/steps"\n    RETURN_TYPES = ("STRING",)\n'
        '    RETURN_NAMES = ("word",)\n\n    def run(self, **_kwargs):\n        return (WORD,)\n',
        encoding="utf-8",
    )
    registry = NodeRegistry.create_isolated()
    if not registry.has_index():
        registry.load_builtin_nodes()
    registry.load_custom_nodes(custom_nodes)
    return registry


def seen(value: Any, roots: list[Path]) -> Any:
    """*value* with each path in place of what lies there, so that two runs in two folders can be compared."""
    if isinstance(value, dict):
        return {str(seen(key, roots)): seen(item, roots) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [type(value).__name__, *(seen(item, roots) for item in value)]
    if isinstance(value, set):
        return ["set", *sorted(map(repr, value))]
    if not isinstance(value, (str, Path)):
        return value
    text = str(value)
    if os.path.isabs(text) and os.path.isfile(text):
        return ["file", os.path.basename(text), Path(text).read_bytes().decode("utf-8", "replace").replace("\r\n", "\n")]
    if os.path.isabs(text) and os.path.isdir(text):
        # Without the workflow that a run writes beside its results at its end.
        names = (path.name for path in Path(text).rglob("*"))
        return ["folder", sorted(name for name in names if not name.startswith("bionodulo-w"))]
    for root in roots:
        for spelled in (str(root), str(root).replace("\\", "\\\\"), root.as_posix()):
            text = text.replace(spelled, "<root>")
    # A step that hands on its whole folder hands on a copy, beside which its record lies.
    return re.sub(r"(<root>/([\w-]+))/brought/\2", r"\1", text.replace("\\\\", "/").replace("\\", "/"))


def run_whole(
    workflow: dict[str, Any], files: dict[str, str], folder: Path, registry: NodeRegistry,
    stored_keys: dict[str, str] | None = None,
) -> dict[str, Any]:
    """The result of the engine's own run."""
    _lay_out(files, folder)
    settings = Settings(project_root=folder, api_secrets=dict(stored_keys or {}))
    settings.execution.env_isolation = "none"
    executor = build_executor(folder, settings=settings, registry=registry, cache_dir=folder / "cache")
    try:
        result = asyncio.run(executor.execute("whole", workflow))
    finally:
        executor.cache.close()
    return result


def _lay_out(files: dict[str, str], folder: Path) -> None:
    for name, text in files.items():
        place = folder / name
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_text(text, encoding="utf-8", newline="\n")


def _read_only(folder: Path, on: bool) -> None:
    for path in [*folder.rglob("*"), folder]:
        if not path.is_symlink():
            path.chmod(stat.S_IMODE(path.stat().st_mode) & ~0o222 if on else 0o755 if path.is_dir() else 0o644)


def in_shell(command: str, folder: Path, **environment: str) -> subprocess.CompletedProcess[str]:
    """Run a step's command in a POSIX shell, as a pipeline does."""
    shell = "sh" if os.name != "nt" else str(Path(posix_shell_program()).with_name("sh.exe"))
    if os.name == "nt":
        # Git Bash names its places in a way no program of Windows knows inside a file. Pipelines run on Linux.
        command = command.replace("here=$PWD", "here=$(pwd -W)")
    path = os.pathsep.join([os.path.dirname(sys.executable), os.environ["PATH"]])
    env = {**os.environ, "PATH": path, "PYTHONPATH": str(REPOSITORY), "PYTHONDONTWRITEBYTECODE": "1", **environment}
    return subprocess.run(
        [shell, "-c", command], cwd=folder, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )


class Stepwise:
    """The steps of a pipeline, each run in a new folder with nothing but what it says it reads."""

    def __init__(self, pipeline: PortablePipeline, files: dict[str, str], folder: Path) -> None:
        self.pipeline, self.files, self.folder = pipeline, files, folder
        self.kept = folder / "kept"
        self.kept.mkdir(parents=True)

    def run(self, **environment: str) -> None:
        for number, step in enumerate(self.pipeline.steps):
            done = self.run_one(step, number, **environment)
            assert done.returncode == 0, f"{step.id}: {step.command}\n{done.stdout}\n{done.stderr}"

    def run_one(self, step: Any, number: int, **environment: str) -> subprocess.CompletedProcess[str]:
        work = self.folder / f"work {number}" if number % 2 else self.folder / f"work{number}"
        (work / "results").mkdir(parents=True)
        if step.needs_bionodulo:
            (work / "workflow.json").write_text(json.dumps(self.pipeline.workflow), encoding="utf-8")
            _lay_out(dict(self.pipeline.support), work)
        for wanted in step.files:
            # A folder comes with what lies in it.
            found = {name: text for name, text in self.files.items() if name == wanted or name.startswith(f"{wanted}/")}
            assert found, f"{step.id} reads {wanted}"
            _lay_out(found, work)
        for before in step.after:
            if os.name == "nt":
                shutil.copytree(self.kept / before, work / "results" / before)
            else:
                (work / "results" / before).symlink_to(self.kept / before, target_is_directory=True)
            _read_only(self.kept / before, True)
        done = in_shell(step.command, work, **environment)
        made = work / step.folder
        if done.returncode == 0:
            assert {path.name for path in (work / "results").iterdir()} == {step.id, *step.after}
            shutil.move(made, self.kept / step.id)
        for before in step.after:
            _read_only(self.kept / before, False)
        # Nothing may lead back to the folder a step worked in.
        for before in step.after:
            place = work / "results" / before
            place.unlink() if place.is_symlink() else shutil.rmtree(place)
        shutil.rmtree(work)
        return done

    def outputs(self) -> dict[str, dict[str, Any]]:
        """What each step left, by node id: its status, outputs and empty ports."""
        gathered = self.folder / "gathered"
        shutil.copytree(self.kept, gathered / "results")
        _lay_out(self.files, gathered)
        exported = self.pipeline.workflow["portable"]
        places = Places(gathered, gathered / "results", exported["steps"], exported["files"])
        found: dict[str, dict[str, Any]] = {}
        for step in self.pipeline.steps:
            if step.kind == "tool":
                held = places.read(exported["steps"][step.id]["outputs"])
                found[step.node_id] = {"status": "completed", "outputs": held, "empty": []}
                continue
            record = json.loads((gathered / step.folder / RECORD).read_text(encoding="utf-8"))
            held = None if record["outputs"] is None else places.read(record["outputs"])
            found[step.node_id] = {"status": record["status"], "outputs": held, "empty": record["empty"]}
        return found


def compare(
    workflow: dict[str, Any], files: dict[str, str], folder: Path, *, stored_keys: dict[str, str] | None = None,
    beside: dict[str, str] | None = None, **environment: str,
) -> PortablePipeline:
    """Run *workflow* both ways and assert that every step left the same; returns the pipeline.

    *stored_keys* are those BioNodulo keeps, *beside* the files a person puts
    beside the pipeline under another name than in the workflow.
    """
    registry = registry_with(folder / "own steps")
    pipeline = portable_pipeline(workflow, registry)
    whole = run_whole(workflow, files, folder / "whole", registry, stored_keys)
    assert whole["status"] == "completed", whole.get("error") or {
        node_id: result["error"] for node_id, result in whole["node_results"].items() if "error" in result
    }
    stepwise = Stepwise(pipeline, {**files, **(beside or {})}, folder / "steps")
    stepwise.run(**environment)
    roots = [folder / "whole" / "runs" / "whole", folder / "whole"]
    gathered = [folder / "steps" / "gathered" / "results", folder / "steps" / "gathered"]
    for node_id, left in stepwise.outputs().items():
        expected = whole["node_results"][node_id]
        assert left["status"] == expected["status"], node_id
        # These tell of the program that ran the step, its own folders and the time. What nobody reads may be left out.
        told = {"traceback", "retry_log", "cache_info", "unread"}
        held, wanted = (
            {name: value for name, value in (outputs or {}).items() if name not in told}
            for outputs in (left["outputs"], expected.get("outputs"))
        )
        assert {node_id: seen(held, gathered)} == {node_id: seen(wanted, roots)}
        assert left["empty"] == expected.get("inactive_outputs", []), node_id
    return pipeline
