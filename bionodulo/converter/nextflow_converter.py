"""Nextflow: writes a workflow as ``main.nf`` with what belongs to it, and reads a ``main.nf`` back.

Each step of :func:`~bionodulo.converter.portable.portable_pipeline` becomes one
process. What passes between two of them is the folder ``results/<step>``, which
Nextflow puts into the work folder of the next step under the same name.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from bionodulo.converter.bundle import (
    BIONODULO_ENVIRONMENT,
    RESULTS_IN_THE_FOLDER,
    environments,
    guide,
    needs_bionodulo,
)
from bionodulo.converter.node_adapter import canonicalize_foreign_workflow
from bionodulo.converter.portable import (
    PortableFile,
    PortablePipeline,
    PortableStep,
    names_beside,
    portable_pipeline,
    without_plan,
)
from bionodulo.converter.roundtrip import restore_workflow_source, stamp_workflow_source

# The first version whose usual parser knows the blocks "params" and "output".
_OLDEST_NEXTFLOW = "26.04.0"


def export_to_nextflow(workflow: dict[str, Any], registry: Any) -> dict[str, str]:
    """The files of *workflow* as a Nextflow pipeline: relative path -> text, ``main.nf`` first."""
    pipeline = portable_pipeline(workflow, registry)
    made = environments(pipeline)
    brought = _Brought(pipeline)
    script = _main_file(pipeline, brought, made.tools)
    files = {
        "main.nf": stamp_workflow_source(script, without_plan(pipeline.workflow), "//"),
        "nextflow.config": _config(pipeline),
        "workflow.json": json.dumps(pipeline.workflow, ensure_ascii=False, indent=1) + "\n",
        **pipeline.support,
        **made.files,
    }
    if brought.parameters:
        files["params.example.yaml"] = _example_parameters(brought)
    files["README.md"] = _readme(pipeline, brought)
    return files


@dataclass(frozen=True)
class _Staged:
    """A file or folder in the work folder of a step."""

    path: str
    place: str
    """The expression for what is put there."""
    beside: Mapping[str, str]
    """What goes along when it is there, such as an index: path -> ending."""

    def input(self, number: int) -> str:
        found = [f"path({_quoted(self.path)})", f"val(_inside_{number})", *(f"path({_quoted(path)})" for path in self.beside)]
        return f"tuple {', '.join(found)}"

    def given(self) -> str:
        endings = f", [{', '.join(map(_quoted, self.beside.values()))}]" if self.beside else ""
        return f"brought({self.place}{endings})"


class _Brought:
    """Where each file that comes from outside the steps lies, and the parameter that says so.

    A path inside a folder that is staged as well is no input of its own:
    Nextflow would put it into the person's folder.
    """

    def __init__(self, pipeline: PortablePipeline) -> None:
        # What comes with the pipeline goes to its steps by the folders it lies in.
        self.support = tuple(dict.fromkeys(path.split("/")[0] for path in pipeline.support))
        own = [entry for entry in pipeline.files if entry.kind != "url" and not self._is_beside_support(entry.path)]
        self.beside = tuple(
            entry.path for entry in pipeline.files
            if entry.kind != "url" and self._is_beside_support(entry.path)
            and not any(path == entry.path or path.startswith(f"{entry.path}/") for path in pipeline.support)
        )
        """What the person puts into a folder that comes with the pipeline: it has its place there and no parameter."""
        self.parameters: dict[str, PortableFile] = {}
        self._name_of: dict[str, str] = {}
        for entry in own:
            if entry.path in self._name_of or any(_lies_in(entry.path, other.path) for other in own):
                continue
            base = "_".join(filter(None, [entry.step or "file", re.sub(r"\W+", "_", entry.port, flags=re.ASCII).strip("_")]))
            name, number = base, 1
            while name.casefold() in {known.casefold() for known in self.parameters}:
                number += 1
                name = f"{base}_{number}"
            self.parameters[name] = entry
            self._name_of[entry.path] = name

    def _is_beside_support(self, path: str) -> bool:
        return path.split("/")[0] in self.support

    def read_by(self, step: PortableStep) -> list[_Staged]:
        found = {path: _beside(path) for path in self.support} if step.needs_bionodulo else {}
        for path in step.files:
            if self._is_beside_support(path):
                if not step.needs_bionodulo and not any(_lies_in(path, other) for other in step.files):
                    found[path] = _beside(path)
                continue
            outermost = next(place for place in self._name_of if place == path or _lies_in(path, place))
            found[outermost] = f"params.{self._name_of[outermost]}"
        staged, named = [], set(found)
        for path, place in found.items():
            endings = step.beside.get(path, ())
            # Two files of a step may have the same index, and Nextflow takes each name once.
            beside = {name: ending for name, ending in zip(names_beside(path, endings), endings) if name not in named}
            named.update(beside)
            staged.append(_Staged(path, place, beside))
        return staged


def _lies_in(path: str, folder: str) -> bool:
    return path.startswith(f"{folder}/")


def _main_file(pipeline: PortablePipeline, brought: _Brought, tools: Mapping[str, str | None]) -> str:
    names = {step.id: step.id.upper() for step in pipeline.steps}
    finder = "FIND_BIONODULO"
    while finder in names.values():
        finder += "_"
    own = needs_bionodulo(pipeline)
    parts = [
        f"// The BioNodulo workflow {_one_line(pipeline.name)} as a Nextflow pipeline. README.md says how to start it.\n"
    ]
    if brought.parameters:
        parts.append(_parameters(brought))
    if brought.parameters or brought.support:
        parts.append(_BROUGHT)
    if own:
        parts.append(_finder(finder))
    parts += [_process(step, names[step.id], brought.read_by(step), tools[step.id]) for step in pipeline.steps]
    parts.append(_workflow(pipeline, brought, names, finder if own else ""))
    parts.append(_OUTPUT)
    return "\n".join(parts)


_BROUGHT = """\
// A file or folder for a step, with a list of what lies in a folder: without it a change of a file
// in there would go unnoticed with -resume. Behind them comes what lies beside a file and is there, such
// as its index: '.bai' goes behind the name, '^.bai' in the place of its last ending.
def brought(String place, List<String> endings = []) {
    def found = file(place, glob: false)
    def inside = []
    if (found.isDirectory()) {
        found.eachFileRecurse { path -> inside << "${path} ${path.size()} ${path.lastModified()}".toString() }
    }
    def beside = endings.collect { ending ->
        def name = ending.startsWith('^') ? place.replaceFirst(/\\.[^.\\/]*$/, '') + ending.substring(1) : place + ending
        file(name, glob: false).exists() ? file(name, glob: false) : []
    }
    return [found, inside.sort()] + beside
}
"""

# One output for all steps: the folder of each goes to results/<step>.
_OUTPUT = """\
output {
    results {
        path { folder -> folder >> folder.name }
    }
}
"""


def _parameters(brought: _Brought) -> str:
    lines = ["// Your files. Another place: --<name> <place> on the command line, or -params-file."]
    lines.append("params {")
    for name, entry in brought.parameters.items():
        lines.append(f"    {name}: String = {_beside(entry.path)}")
    return "\n".join([*lines, "}", ""])


def _finder(name: str) -> str:
    """The process that says where BioNodulo is installed; the steps that call it have an environment of their tools only."""
    return f"""\
// Installs BioNodulo once for all steps that call it, and says where its Python is.
process {name} {{
    conda {_beside(BIONODULO_ENVIRONMENT, 'moduleDir')}
    // Another BIONODULO_PYTHON counts with -resume too.
    cache false

    output:
    env 'BIONODULO_PYTHON'

    script:
    '''
    BIONODULO_PYTHON="$("${{BIONODULO_PYTHON:-python}}" -c 'import sys, bionodulo.converter.run_step; print(sys.executable)')" || {{
        echo "BioNodulo was not found. Start the pipeline with -profile conda, or set BIONODULO_PYTHON to a Python that has it." >&2
        exit 1
    }}
    '''

    stub:
    '''
    BIONODULO_PYTHON=python
    '''
}}
"""


def _process(step: PortableStep, name: str, files: list[_Staged], environment: str | None) -> str:
    lines = [f"// Step {step.id}: {_one_line(step.label)}"]
    if step.shown:
        lines.append(f"// BioNodulo runs: {_one_line(step.shown)}")
    lines.append(f"process {name} {{")
    settings = []
    if environment:
        settings.append(f"conda {_beside(environment, 'moduleDir')}")
    if step.threads > 1:
        settings.append(f"cpus {step.threads}")
    if step.gpu:
        settings.append("accelerator 1")
    inputs = ["path 'workflow.json'", "env 'BIONODULO_PYTHON'"] if step.needs_bionodulo else []
    inputs += [staged.input(number) for number, staged in enumerate(files, 1)]
    inputs += [f"path {_quoted(f'results/{before}')}" for before in step.after]
    sections = [
        settings,
        ["input:", *inputs] if inputs else [],
        ["output:", f"path {_quoted(step.folder)}"],
        # BioNodulo gives a command to bash without options, Nextflow sets -e and -u.
        ["script:", "'''", "set +eu; set +o pipefail", _in_quotes(step.command), "'''"],
        ["stub:", "'''", f"mkdir -p {step.folder}", "'''"],
    ]
    body = ["\n".join(f"    {line}" for line in section) for section in sections if section]
    return "\n".join([*lines, "\n\n".join(body), "}", ""])


def _workflow(pipeline: PortablePipeline, brought: _Brought, names: dict[str, str], finder: str) -> str:
    lines = ["workflow {", "    main:"]
    places = {f"--{name}": f"params.{name}" for name in brought.parameters}
    if places or brought.beside:
        lines += ["    def places = [", *(f"        {_quoted(option)}: {place}," for option, place in places.items())]
        lines += [f"        {_quoted(path)}: {_beside(path)}," for path in brought.beside]
        lines += [
            "    ]",
            "    def missing = places.findAll { _name, place -> !file(place, glob: false).exists() }",
            "    if (missing) {",
            "        error('These files of yours are missing:\\n' + missing.collect { name, place ->",
            "            \"  ${place}\" + (name.startsWith('--') ? \" (put it there, or say where it is: ${name} <place>)\" : '')",
            "        }.join('\\n'))",
            "    }",
        ]
    if pipeline.secrets:
        lines += [
            f"    def unset = [{', '.join(map(_quoted, pipeline.secrets))}].findAll {{ name -> !env(name) }}",
            "    if (unset && !workflow.stubRun && !workflow.preview) {",
            "        error('Set these environment variables first, README.md says to what: ' + unset.join(', '))",
            "    }",
        ]
    if finder:
        lines += [f"    def workflow_json = file({_beside('workflow.json')}, glob: false)", f"    {finder}()"]
    for step in pipeline.steps:
        given = ["workflow_json", f"{finder}.out"] if step.needs_bionodulo else []
        given += [staged.given() for staged in brought.read_by(step)]
        given += [f"{names[before]}.out" for before in step.after]
        lines.append(f"    {names[step.id]}({', '.join(given)})")
    lines += ["", "    publish:", "    results = channel.empty()"]
    made = [f"{names[step.id]}.out" for step in pipeline.steps]
    # Nextflow breaks down when one call takes more than 250 of them.
    for start in range(0, len(made), 100):
        lines += ["        .mix(", *(f"            {output}," for output in made[start: start + 100]), "        )"]
    return "\n".join([*lines, "}", ""])


def _config(pipeline: PortablePipeline) -> str:
    most = max(step.threads for step in pipeline.steps)
    return f"""\
manifest {{
    nextflowVersion = '!>={_OLDEST_NEXTFLOW}'
}}

// results/ holds copies, so you can delete the folder work/ when you are done.
workflow.output.mode = 'copy'

executor {{
    $local {{
        // Nextflow refuses a step that asks for more cores than this computer has; BioNodulo runs it.
        cpus = Math.max(Runtime.runtime.availableProcessors(), {most})
    }}
}}

// Nextflow makes an environment for the tools of each step, with the program you choose:
// -profile conda, -profile mamba or -profile micromamba.
conda.createTimeout = '2 h'

profiles {{
    conda {{
        conda.enabled = true
    }}
    mamba {{
        conda.enabled = true
        conda.useMamba = true
    }}
    micromamba {{
        conda.enabled = true
        conda.useMicromamba = true
    }}
}}
"""


def _example_parameters(brought: _Brought) -> str:
    lines = [
        "# Copy this file to params.yaml, write where your files are, and start with:",
        "#   nextflow run main.nf -profile conda -params-file params.yaml",
    ]
    return "\n".join([*lines, *(f"{name}: {json.dumps(entry.path, ensure_ascii=False)}" for name, entry in brought.parameters.items()), ""])


def _readme(pipeline: PortablePipeline, brought: _Brought) -> str:
    conda = any(step.packages for step in pipeline.steps) or needs_bionodulo(pipeline)
    install = (
        "You need Linux, a Mac, or Windows with WSL, and there:\n\n"
        f"- [Nextflow](https://docs.seqera.io/nextflow/install) {_OLDEST_NEXTFLOW} or newer, which needs Java 17 or newer"
    )
    if conda:
        install += (
            "\n- [conda](https://conda-forge.org/download/), mamba or micromamba. Nextflow installs all tools with it, "
            "which can take a while at the first start"
        )
    start = f"In this folder:\n\n```\nnextflow run main.nf{' -profile conda' if conda else ''}\n```\n\n"
    if conda:
        start += "With mamba or micromamba write `-profile mamba` or `-profile micromamba`.\n\n"
    start += "Add `-resume` to go on after a stop or a change: steps that are done are not run again."
    if brought.parameters:
        start += (
            "\n\nA file can stay where it is when you say so at the start, or in a copy of `params.example.yaml`:\n\n"
            + "\n".join(f"- `--{name} <place>` for `{entry.path}`" for name, entry in brought.parameters.items())
        )
    about = []
    if needs_bionodulo(pipeline):
        about.append(
            "Without a profile Nextflow installs nothing: the tools then have to be on the PATH, and BioNodulo in the "
            "`python` there or in the one that the environment variable `BIONODULO_PYTHON` names."
        )
    return guide(
        pipeline, format_name="Nextflow", install=install, start=start, results=RESULTS_IN_THE_FOLDER,
        log=(
            "Look for it then in the file `.command.log` of the step's folder below `work/`: "
            "`nextflow log last -f process,workdir` lists these folders."
        ),
        again=(
            "Nextflow repeats them, and every other step that fails, with two more lines in `nextflow.config`: "
            "`process.errorStrategy = 'retry'` and `process.maxRetries = 2`."
        ),
        about=about,
    )


def _one_line(text: str) -> str:
    """*text* for a comment, which ends with its line."""
    return " ".join("".join(letter if letter.isprintable() else " " for letter in text).split())


def _in_quotes(text: str) -> str:
    """*text* for between three single quotes, where only the backslash and the quotes mean something."""
    escaped = text.replace("\\", "\\\\").replace("'''", "\\'\\'\\'")
    # Nextflow cuts the text into lines, and takes other signs than the line feed for the end of one too.
    return "".join(
        letter if letter.isprintable() or ord(letter) > 0xFFFF else f"\\u{ord(letter):04x}" for letter in escaped
    )


def _quoted(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _beside(path: str, folder: str = "projectDir") -> str:
    """The expression for a path beside ``main.nf``."""
    escaped = re.sub(r'([\\"$])', r"\\\1", path)
    return f'"${{{folder}}}/{escaped}"'


def import_from_nextflow(
    script_content: str,
    workflow_id: str = "imported_nextflow",
) -> dict[str, Any]:
    """Parse a NextFlow main.nf script into a BioNodulo workflow."""
    original = restore_workflow_source(script_content, "//")
    if original is not None:
        return original
    _validate_foreign_nextflow(script_content)
    processes = _parse_processes(script_content)
    workflow_block = _parse_workflow_block(script_content)
    if not processes:
        raise ValueError("No supported Nextflow processes found")
    process_names = {process["name"] for process in processes}
    called_names = {call["process"] for call in workflow_block["calls"]}
    if not called_names or called_names != process_names or len(workflow_block["calls"]) != len(processes):
        raise ValueError("Nextflow import requires one workflow call for each process")

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    node_id_map: dict[str, str] = {}

    for proc in processes:
        proc_name = proc["name"]
        node_id = "node_" + proc_name
        node_id_map[proc_name] = node_id
        node_type = "generic_command"

        inputs = {}
        for i, inp in enumerate(proc.get("inputs", [])):
            inputs["input_" + str(i)] = {"type": "FILE", "value": inp}

        outputs = {}
        for i, out in enumerate(proc.get("outputs", [])):
            outputs["output_" + str(i)] = {"path": out}

        widgets = dict(proc.get("params", {}))
        if node_type == "generic_command" and proc.get("script"):
            widgets["command"] = str(proc["script"]).strip()

        node = {
            "id": node_id,
            "type": node_type,
            "pos": [100 + len(nodes) * 250, 100 + (len(nodes) % 3) * 200],
            "inputs": inputs,
            "outputs": outputs,
            "widgets": widgets,
            "meta": {
                "threads": proc.get("cpus"),
                "container": proc.get("container"),
                "conda_env": proc.get("conda"),
                "memory": proc.get("memory"),
                "import_status": "structural_only",
            },
        }
        nodes.append(node)

    channel_to_node: dict[str, str] = {}
    for call in workflow_block.get("calls", []):
        proc_name = call["process"]
        output_ch = call.get("output_channel")
        if output_ch and proc_name in node_id_map:
            channel_to_node[output_ch] = node_id_map[proc_name]

    for call in workflow_block.get("calls", []):
        tgt_proc = call["process"]
        tgt_id = node_id_map.get(tgt_proc, "")
        for inp_ch in call.get("input_channels", []):
            if inp_ch in channel_to_node:
                src_id = channel_to_node[inp_ch]
                edges.append({
                    "id": "edge_" + src_id + "_" + tgt_id,
                    "source": src_id,
                    "target": tgt_id,
                    "source_output": "default",
                    "target_input": "default",
                })

    return canonicalize_foreign_workflow({
        "id": workflow_id,
        "name": "Imported NextFlow Workflow",
        "nodes": nodes,
        "edges": edges,
    })


def _parse_processes(content: str) -> list[dict[str, Any]]:
    """Parse NextFlow DSL2 processes from script content."""
    processes: list[dict[str, Any]] = []
    lines = content.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        proc_match = re.match(r"process\s+(\w+)\s*\{", line.strip())
        if proc_match:
            proc: dict[str, Any] = {"name": proc_match.group(1), "inputs": [], "outputs": [], "params": {}, "script": ""}
            i += 1
            script_lines: list[str] = []
            while i < len(lines) and lines[i].strip() != "}":
                stripped = lines[i].strip()
                if stripped.startswith("tag "):
                    pass
                elif stripped.startswith("container "):
                    m = re.search(r'"([^"]+)"', stripped)
                    if m:
                        proc["container"] = m.group(1)
                elif stripped.startswith("conda "):
                    m = re.search(r'"([^"]+)"', stripped)
                    if m:
                        proc["conda"] = m.group(1)
                elif stripped.startswith("cpus "):
                    proc["cpus"] = stripped.split(None, 1)[1]
                elif stripped.startswith("memory "):
                    m = re.search(r"'([^']+)'", stripped)
                    if m:
                        proc["memory"] = m.group(1)
                elif stripped == "input:":
                    i += 1
                    while i < len(lines) and lines[i].strip() and not lines[i].strip().endswith(":"):
                        inp_line = lines[i].strip()
                        if inp_line:
                            m = re.search(r"path\s+(\w+)", inp_line)
                            if m:
                                proc["inputs"].append(m.group(1))
                        i += 1
                    continue
                elif stripped == "output:":
                    i += 1
                    while i < len(lines) and lines[i].strip() and not lines[i].strip().endswith(":"):
                        out_line = lines[i].strip()
                        if out_line:
                            m = re.search(r'"([^"]+)"', out_line)
                            if m:
                                proc["outputs"].append(m.group(1))
                        i += 1
                    continue
                elif stripped == "script:":
                    i += 1
                    while i < len(lines) and '"""' not in lines[i]:
                        i += 1
                    i += 1
                    while i < len(lines) and '"""' not in lines[i]:
                        script_lines.append(lines[i])
                        i += 1
                    proc["script"] = "\n".join(script_lines).strip()
                    i += 1
                    continue
                i += 1
            processes.append(proc)
        i += 1
    return processes


def _validate_foreign_nextflow(content: str) -> None:
    """Reject DSL features the lightweight structural parser does not model."""
    unsupported = re.search(
        r"(?m)^\s*(?:include\b|workflow\s+\w+\s*\{|when:|exec:|shell:|stub:|"
        r"publishDir\b|errorStrategy\b|retry\b|take:|emit:|main:|if\s*\(|for\s*\()",
        content,
    )
    if unsupported:
        raise ValueError(f"Unsupported Nextflow construct: {unsupported.group().strip()}")
    workflow = re.search(r"workflow\s*\{(.*?)\}", content, re.DOTALL)
    if workflow:
        for line in workflow.group(1).splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("//"):
                continue
            if re.fullmatch(r"\w+\(\s*\w*\s*\)", stripped):
                continue
            if re.fullmatch(r"\w+\s*=\s*\w+\.out(?:\.\w+)?", stripped):
                continue
            if re.fullmatch(r"\w+\s*=\s*Channel\.fromPath\([^()]+\)", stripped):
                continue
            raise ValueError(f"Unsupported Nextflow workflow expression: {stripped[:60]}")


def _parse_workflow_block(content: str) -> dict[str, Any]:
    """Parse the workflow block from a NextFlow DSL2 script."""
    calls: list[dict[str, Any]] = []
    wf_match = re.search(r"workflow\s*\{(.*?)\}", content, re.DOTALL)
    if not wf_match:
        return {"calls": calls}
    wf_content = wf_match.group(1)
    for line in wf_content.splitlines():
        stripped = line.strip()
        call_match = re.match(r"(\w+)\(([^)]*)\)", stripped)
        if call_match:
            calls.append({
                "process": call_match.group(1),
                "input_channels": [c.strip() for c in call_match.group(2).split(",") if c.strip()],
            })
        assign_match = re.match(r"(\w+)\s*=\s*(\w+)\.out", stripped)
        if assign_match and calls:
            calls[-1]["output_channel"] = assign_match.group(1)
    return {"calls": calls}
