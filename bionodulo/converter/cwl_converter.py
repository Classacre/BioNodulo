"""Write a workflow in the Common Workflow Language, and read one.

The export is one file, ``workflow.cwl``, with the workflow first and one tool
for each step behind it (``$graph``). cwltool, Toil and WorkflowHub take such a
file as it is, and it cannot lose a part on its way. It is YAML and not JSON,
because there a command stands as a person would type it.

A tool runs in an empty folder. Its command is written for the pipeline's own
folder, so the tool lays out the part of that which the step reads: the
person's files and ``results/<step>/`` of the steps before it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

import yaml  # type: ignore[import-untyped]

from bionodulo.converter.bundle import RESULTS_IN_THE_FOLDER, environments, guide, needs_bionodulo
from bionodulo.converter.node_adapter import canonicalize_foreign_workflow
from bionodulo.converter.portable import PortablePipeline, PortableStep, portable_pipeline, step_ids, without_plan
from bionodulo.converter.readme_text import plain
from bionodulo.converter.roundtrip import restore_workflow_bundle, restore_workflow_source, stamp_workflow_source

# A name of this folder is never given to a file of the person.
_SCRIPT = "work/command.sh"
# What cwltool takes as the name of a file without --relax-path-checks.
_PLAIN_NAME = re.compile(r"[\w.+,:@^-]+")


def export_to_cwl(workflow: dict[str, Any], registry: Any) -> dict[str, str]:
    """The files of *workflow* as a CWL pipeline: relative path -> text, ``workflow.cwl`` first."""
    return _Export(portable_pipeline(workflow, registry)).files()


class _Export:
    def __init__(self, pipeline: PortablePipeline) -> None:
        self.pipeline = pipeline
        self.own = needs_bionodulo(pipeline)
        # What lies beside the pipeline and every step of the engine reads.
        self.beside_it = ["workflow.json", *pipeline.support] if self.own else []
        read = {path for step in pipeline.steps for path in step.files}
        self.kinds = {entry.path: "File" for entry in pipeline.files if entry.kind == "file" and entry.path in read}
        self.kinds |= {entry.path: "Directory" for entry in pipeline.files if entry.kind == "folder" and entry.path in read}
        # One file has one type, whichever step reads it.
        self.endings: dict[str, dict[str, None]] = {}
        for step in pipeline.steps:
            for path, endings in step.beside.items():
                self.endings.setdefault(path, {}).update(dict.fromkeys(endings))
        # Inputs, steps and outputs of a workflow share one set of names. A step keeps the name it has.
        self.names = step_ids([
            *(step.id for step in pipeline.steps),
            "bionodulo python", "bionodulo files", "step folder",
            # cwltool takes a set of inputs with one of this name for a file, so no input gets it.
            "class",
            *(f"./{path}" for path in self.kinds),
            *(f"{step.id} tool" for step in pipeline.steps),
            *(f"{step.id} results" for step in pipeline.steps),
            *(f"from {step.id}" for step in pipeline.steps),
        ])
        self.folder = self.names["step folder"]

    def files(self) -> dict[str, str]:
        pipeline = self.pipeline
        document: dict[str, Any] = {"cwlVersion": "v1.2"}
        if any(step.gpu for step in pipeline.steps):
            document["$namespaces"] = {"cwltool": "http://commonwl.org/cwltool#"}
        document["$graph"] = [self._workflow(), *(self._tool(step) for step in pipeline.steps)]
        text = "# Made by BioNodulo. README.md says how to start it.\n" + _yaml(document)
        return {
            "workflow.cwl": stamp_workflow_source(text, without_plan(pipeline.workflow), "#"),
            "job.yml": "# What the pipeline is given. A path counts from the folder of this file.\n" + _yaml(self._job()),
            "README.md": self._guide(),
            "workflow.json": json.dumps(pipeline.workflow, indent=2) + "\n",
            **pipeline.support,
            **environments(pipeline).files,
        }

    # -- the workflow --------------------------------------------------------

    def _workflow(self) -> dict[str, Any]:
        steps = self.pipeline.steps
        labels = {step.id: step.label for step in steps}
        inputs: dict[str, Any] = {}
        for path, kind in self.kinds.items():
            reader = next(entry.step for entry in self.pipeline.files if entry.path == path)
            inputs[self.names[f"./{path}"]] = {
                **self._type_of(path),
                "label": f"{path}, for {labels[reader]}" if reader in labels else path,
                **({"default": {"class": kind, "location": quote(path)}} if self._comes_along(path) else {}),
            }
        if self.own:
            inputs[self.names["bionodulo python"]] = {
                "type": "string", "default": "python", "label": "The Python that has BioNodulo",
            }
            inputs[self.names["bionodulo files"]] = {
                "type": "File[]", "label": "What the steps of BioNodulo read; it comes with the pipeline",
                "default": [{"class": "File", "location": quote(path)} for path in self.beside_it],
            }
        return {
            "class": "Workflow",
            "id": "main",
            "label": self.pipeline.name,
            "inputs": inputs,
            "steps": {
                step.id: {
                    "run": f"#{self.names[f'{step.id} tool']}",
                    "in": {
                        **{name: name for name in self._inputs_of(step)},
                        **{self.names[f"from {before}"]: f"{before}/{self.folder}" for before in step.after},
                    },
                    "out": [self.folder],
                }
                for step in steps
            },
            "outputs": {
                self.names[f"{step.id} results"]: {"type": "Directory", "outputSource": f"{step.id}/{self.folder}"}
                for step in steps
            },
        }

    def _comes_along(self, path: str) -> bool:
        return any(name == path or name.startswith(f"{path}/") for name in self.pipeline.support)

    def _type_of(self, path: str) -> dict[str, Any]:
        endings = self.endings.get(path) if self.kinds[path] == "File" else None
        return {
            "type": self.kinds[path],
            # An index is taken along when it lies beside the file. CWL writes an ending as BioNodulo does.
            **({"secondaryFiles": [{"pattern": ending, "required": False} for ending in endings]} if endings else {}),
        }

    def _job(self) -> dict[str, Any]:
        job: dict[str, Any] = {
            self.names[f"./{path}"]: {"class": kind, "path": path}
            for path, kind in self.kinds.items() if not self._comes_along(path)
        }
        if self.own:
            job[self.names["bionodulo python"]] = "python"
        return job

    # -- a tool --------------------------------------------------------------

    def _read_by(self, step: PortableStep) -> list[str]:
        """The person's files of *step*, without those that come with a folder it reads too."""
        return [path for path in step.files if not any(path.startswith(f"{other}/") for other in step.files)]

    def _inputs_of(self, step: PortableStep) -> dict[str, dict[str, Any]]:
        inputs: dict[str, dict[str, Any]] = {self.names[f"from {before}"]: {"type": "Directory"} for before in step.after}
        inputs |= {self.names[f"./{path}"]: self._type_of(path) for path in self._read_by(step)}
        if step.needs_bionodulo:
            inputs[self.names["bionodulo python"]] = {"type": "string"}
            inputs[self.names["bionodulo files"]] = {"type": "File[]"}
        return inputs

    def _tool(self, step: PortableStep) -> dict[str, Any]:
        read = self._read_by(step)
        listing = [
            # In a file of its own, as BioNodulo hands it to bash: a shell given by CWL is sh.
            {"entryname": _SCRIPT, "entry": _as_text(f"{step.command}\n")},
            *(
                {"entryname": f"results/{before}", "entry": f"$(inputs.{self.names[f'from {before}']})"}
                for before in step.after
            ),
            *({"entryname": _as_text(path), "entry": f"$(inputs.{self.names[f'./{path}']})"} for path in read),
        ]
        # A step starts with almost no environment, and then R and Perl take letters such as an umlaut for bytes.
        variables = {"LANG": "C.UTF-8"}
        if step.needs_bionodulo:
            variables["BIONODULO_PYTHON"] = f"$(inputs.{self.names['bionodulo python']})"
            listing += [
                {"entryname": _as_text(path), "entry": f"$(inputs.{self.names['bionodulo files']}[{index}])"}
                for index, path in enumerate(self.beside_it)
                if not any(path == other or path.startswith(f"{other}/") for other in read)
            ]
        requirements: dict[str, Any] = {
            "InitialWorkDirRequirement": {"listing": listing},
            "EnvVarRequirement": {"envDef": variables},
        }
        # Whether a step of the engine asks another computer for something is known only to that step.
        if step.needs_bionodulo or any(entry.kind == "url" and entry.step == step.id for entry in self.pipeline.files):
            requirements["NetworkAccess"] = {"networkAccess": True}
        hints: dict[str, Any] = {"ResourceRequirement": {"coresMin": step.threads}}
        if step.packages:
            hints["SoftwareRequirement"] = {"packages": dict(map(_package, step.packages))}
        if step.gpu:
            # Any CUDA will do: BioNodulo does not know which one the tool was built for.
            hints["cwltool:CUDARequirement"] = {"cudaVersionMin": "1.0", "cudaComputeCapability": "1.0"}
        return {
            "class": "CommandLineTool",
            "id": self.names[f"{step.id} tool"],
            "label": step.label,
            **({"doc": f"BioNodulo runs this tool: {step.shown}"} if step.shown else {}),
            "requirements": requirements,
            "hints": hints,
            "baseCommand": ["bash", _SCRIPT],
            "inputs": self._inputs_of(step),
            "outputs": {self.folder: {"type": "Directory", "outputBinding": {"glob": step.folder}}},
        }

    # -- README.md -----------------------------------------------------------

    def _guide(self) -> str:
        pipeline = self.pipeline
        packages = any(step.packages for step in pipeline.steps)
        install = [
            "You need Linux or macOS (on Windows use WSL), and cwltool:", "",
            *_shown('pip install "cwltool[deps]"' if packages else "pip install cwltool"),
        ]
        if packages:
            install += [
                "", "With the option `--beta-conda-dependencies` cwltool installs the tools of each step with conda, into the folder "
                "`cwltool_deps`. Without it the tools have to be on your PATH; the files in `envs/` list them.",
            ]
        if self.own:
            install += [
                "", "Install BioNodulo with conda and ask where its Python is:", "",
                *_shown(
                    "conda env create -n bionodulo -f envs/bionodulo.yaml",
                    'conda run -n bionodulo python -c "import sys; print(sys.executable)"',
                ), "",
                f"Write the answer into `job.yml`, behind `{self.names['bionodulo python']}:`.",
            ]
        options = [
            *(["--beta-conda-dependencies"] if packages else []),
            "--outdir results",
            *(["--relax-path-checks"] if self._odd_names() else []),
            *(f"--preserve-environment {name}" for name in pipeline.secrets),
        ]
        about = [
            "`job.yml` says where each file lies. Instead of copying a file here you can write its path there. Under another "
            "name its index is not found beside it, a name with blanks needs the option `--relax-path-checks`, and cwltool "
            "opens none with `#` or `%`.",
            "A step gets none of your environment variables. If one needs a variable, such as that of a proxy, name it: "
            "`--preserve-environment HTTPS_PROXY`.",
        ]
        linux = [plain(step.label) for step in pipeline.steps if step.linux_only]
        if linux:
            about.append(f"These steps run on Linux only: {', '.join(linux)}.")
        return guide(
            pipeline, format_name="CWL", install="\n".join(install),
            start="\n".join(_shown(f"cwltool {' '.join(options)} workflow.cwl job.yml")),
            results=f"{RESULTS_IN_THE_FOLDER} Delete it before you start this one again, too: cwltool removes nothing from it.",
            log="cwltool shows it on the screen while the step runs.",
            again="cwltool repeats nothing: start the pipeline again. It then runs every step anew.", about=about,
        )

    def _odd_names(self) -> bool:
        staged = [*self.kinds, *self.beside_it]
        return any(not _PLAIN_NAME.fullmatch(path.rpartition("/")[2]) for path in staged)


def _shown(*commands: str) -> list[str]:
    return ["```bash", *commands, "```"]


def _package(spec: str) -> tuple[str, dict[str, Any]]:
    """Name and version of a conda package; a range has no form in CWL, and then any version will do."""
    parts = re.fullmatch(r"(?:.*::)?([\w.-]+)(?:=([\w.+!]+?)(?:\.\*)?(?:=.*)?)?", spec)
    if parts is None:
        return re.split(r"[^\w.-]", spec.rpartition("::")[2])[0], {}
    return parts[1], {"version": [parts[2]]} if parts[2] else {}


def _as_text(text: str) -> str:
    """*text* as CWL writes one in which nothing is to be worked out: ``$(`` and ``${`` begin an expression."""
    if "$(" not in text and "${" not in text:
        return text
    return text.replace("\\", "\\\\").replace("$(", "\\$(").replace("${", "\\${")


class _Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data: Any) -> bool:
        return True


def _write_text(dumper: yaml.SafeDumper, text: str) -> yaml.Node:
    if text.endswith("\n") and not re.search(r"[\x85\u2028\u2029]", text):
        style: str | None = "|"
    else:
        # A word that begins with a letter is a text in every version of YAML, 1e5 or 0o7 is not.
        style = None if re.match(r"[A-Za-z$]", text) and text.isprintable() else '"'
    return dumper.represent_scalar("tag:yaml.org,2002:str", text, style=style)


_Dumper.add_representer(str, _write_text)


def _yaml(document: dict[str, Any]) -> str:
    return yaml.dump(
        document, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=float("inf"), default_flow_style=None,
    )


def import_from_cwl(
    workflow_path: str | Path,
    tools_dir: str | Path | None = None,
    workflow_id: str = "imported_cwl",
) -> dict[str, Any]:
    """Parse CWL workflow + tools into a BioNodulo workflow."""
    wf_path = Path(workflow_path)
    content = wf_path.read_text(encoding="utf-8")
    exported = restore_workflow_source(content, "#")
    if exported is not None:
        return exported
    try:
        workflow_cwl = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError("BioNodulo reads CWL of other programs only when it is written as JSON") from exc
    if not isinstance(workflow_cwl, dict):
        raise ValueError("CWL import requires a Workflow object")
    tools_dir = Path(tools_dir) if tools_dir else wf_path.parent / "tools"

    # An older BioNodulo wrote one file for each tool, and the workflow into a file of its own.
    manifest = wf_path.parent / "bionodulo-roundtrip.json"
    if manifest.exists():
        if not manifest.resolve().is_relative_to(wf_path.parent.resolve()):
            raise ValueError("CWL manifest path escapes the workflow directory")
        bundle = {"workflow.cwl": content,
                  "bionodulo-roundtrip.json": manifest.read_text(encoding="utf-8")}
        if tools_dir.exists():
            for tool_path in tools_dir.glob("*.cwl"):
                if not tool_path.resolve().is_relative_to(wf_path.parent.resolve()):
                    raise ValueError("CWL tool path escapes the workflow directory")
                bundle["tools/" + tool_path.name] = tool_path.read_text(encoding="utf-8")
        original = restore_workflow_bundle(bundle)
        if original is not None:
            return original

    if workflow_cwl.get("class") != "Workflow":
        raise ValueError("CWL import requires a Workflow document")
    for section in ("inputs", "outputs"):
        if section in workflow_cwl and not isinstance(workflow_cwl[section], dict):
            raise ValueError(f"CWL workflow {section} must be a named object")
        if any(not name for name in workflow_cwl.get(section, {})):
            raise ValueError(f"CWL workflow {section} contains an unnamed port")
    steps = workflow_cwl.get("steps", {})
    if not isinstance(steps, dict) or not steps:
        raise ValueError("CWL import requires named workflow steps")
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    node_id_map: dict[str, str] = {}
    step_output_names: dict[str, set[str]] = {}

    for step_id, step in steps.items():
        if not isinstance(step_id, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", step_id):
            raise ValueError(f"CWL step name {step_id!r} is unsupported")
        if not isinstance(step, dict) or not isinstance(step.get("run"), str) or not step["run"]:
            raise ValueError(f"CWL step {step_id!r} requires a referenced tool file")
        if set(step) - {"run", "in", "out", "id", "label", "doc", "hints", "requirements"}:
            raise ValueError(f"CWL step {step_id!r} uses unsupported workflow features")
        step_inputs = step.get("in", {})
        if not isinstance(step_inputs, dict):
            raise ValueError(f"CWL step {step_id!r} inputs must be a named object")
        for inp_name in step_inputs:
            if not isinstance(inp_name, str) or not inp_name:
                raise ValueError(f"CWL step {step_id!r} has an unnamed input")
        node_id = "node_" + step_id
        node_id_map[step_id] = node_id

        tool_def: dict[str, Any] = {}
        run_ref = step.get("run", "")
        if run_ref:
            if (Path(run_ref).is_absolute() or ".." in Path(run_ref).parts or
                    "\\" in run_ref or ":" in run_ref or len(Path(run_ref).parts) != 2 or
                    not run_ref.startswith("tools/")):
                raise ValueError(f"CWL step {step_id!r} requires a safe tools/<name>.cwl reference")
            tool_path = tools_dir / Path(run_ref).name if tools_dir else Path(run_ref)
            if not tool_path.is_file():
                raise FileNotFoundError(f"Referenced CWL tool file not found: {tool_path}")
            if not tool_path.resolve().is_relative_to(wf_path.parent.resolve()):
                raise ValueError("CWL tool path escapes the workflow directory")
            tool_def = json.loads(tool_path.read_text(encoding="utf-8"))
            if not isinstance(tool_def, dict):
                raise ValueError(f"CWL step {step_id!r} tool must be an object")
            if tool_def.get("class") != "CommandLineTool":
                raise ValueError(f"CWL step {step_id!r} requires a CommandLineTool")
            for section in ("inputs", "outputs"):
                if section in tool_def and not isinstance(tool_def[section], dict):
                    raise ValueError(f"CWL step {step_id!r} tool {section} must be a named object")
                if any(not name for name in tool_def.get(section, {})):
                    raise ValueError(f"CWL step {step_id!r} tool {section} contains an unnamed port")

        tool_outputs = tool_def.get("outputs", {})
        if any(not isinstance(name, str) or not name for name in tool_outputs):
            raise ValueError(f"CWL step {step_id!r} tool has an unnamed output")
        step_out = step.get("out", list(tool_outputs))
        if not isinstance(step_out, list) or any(not isinstance(name, str) or not name for name in step_out):
            raise ValueError(f"CWL step {step_id!r} outputs must be a list of names")
        if set(step_out) - set(tool_outputs):
            raise ValueError(f"CWL step {step_id!r} references an unknown tool output")
        step_output_names[step_id] = set(step_out)

        node_type = "generic_command"

        inputs = {}
        for inp_name, inp_val in step_inputs.items():
            if isinstance(inp_val, dict):
                if set(inp_val) != {"source"}:
                    raise ValueError(f"CWL step {step_id!r} input {inp_name!r} has unsupported binding fields")
                inp_val = inp_val.get("source")
            if isinstance(inp_val, list):
                if len(inp_val) != 1:
                    raise ValueError(f"CWL step {step_id!r} input {inp_name!r} has unsupported multiple sources")
                if not isinstance(inp_val[0], str):
                    raise ValueError(f"CWL step {step_id!r} input {inp_name!r} requires one string source")
                inp_val = inp_val[0]
            if not isinstance(inp_val, str) or not inp_val:
                raise ValueError(f"CWL step {step_id!r} input {inp_name!r} has unsupported source")
            inputs[inp_name] = {"type": "FILE", "value": inp_val}

        outputs = {}
        for out_name in step_out:
            outputs[out_name] = {"type": "FILE"}

        widgets = {}
        for req in tool_def.get("requirements", []):
            if isinstance(req, dict) and req.get("class") == "ResourceRequirement":
                if "coresMin" in req:
                    widgets["threads"] = req["coresMin"]
                if "ramMin" in req:
                    widgets["memory"] = req["ramMin"]

        base_cmd = tool_def.get("baseCommand", [])
        if not isinstance(base_cmd, str) and not (
            isinstance(base_cmd, list) and all(isinstance(part, str) for part in base_cmd)
        ):
            raise ValueError(f"CWL step {step_id!r} tool baseCommand must be a string or string list")
        if base_cmd:
            widgets["command"] = " ".join(base_cmd) if isinstance(base_cmd, list) else base_cmd

        node = {
            "id": node_id,
            "type": node_type,
            "pos": [100 + len(nodes) * 250, 100 + (len(nodes) % 3) * 200],
            "inputs": inputs,
            "outputs": outputs,
            "widgets": widgets,
            "meta": {"import_status": "structural_only"},
        }
        nodes.append(node)

    # Create edges
    for step_id, step in steps.items():
        tgt_id = node_id_map.get(step_id, "")
        for inp_name, inp_val in step.get("in", {}).items():
            if isinstance(inp_val, dict):
                inp_val = inp_val.get("source")
            if isinstance(inp_val, list):
                inp_val = inp_val[0]
            parts = inp_val.split("/")
            if len(parts) == 2 and parts[0] in node_id_map and parts[1] in step_output_names[parts[0]]:
                src_id = node_id_map[parts[0]]
                edges.append({
                    "id": "edge_" + parts[0] + "_" + step_id + "_" + inp_name,
                    "source": src_id,
                    "target": tgt_id,
                    "source_output": parts[1],
                    "target_input": inp_name,
                })
            elif "/" in inp_val or inp_val not in workflow_cwl.get("inputs", {}):
                raise ValueError(f"CWL step {step_id!r} input {inp_name!r} references an unknown source")

    for output_name, output_spec in workflow_cwl.get("outputs", {}).items():
        if not isinstance(output_spec, dict) or not isinstance(output_spec.get("outputSource"), str):
            raise ValueError(f"CWL workflow output {output_name!r} requires one string outputSource")
        parts = output_spec["outputSource"].split("/")
        if len(parts) != 2 or parts[1] not in step_output_names.get(parts[0], set()):
            raise ValueError(f"CWL workflow output {output_name!r} references an unknown source")

    return canonicalize_foreign_workflow({
        "id": workflow_id, "name": "Imported CWL Workflow", "nodes": nodes, "edges": edges,
    })
