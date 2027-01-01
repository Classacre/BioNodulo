"""Snakemake: a workflow as a Snakefile with one rule for each step, and simple Snakefiles as a draft."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any

from bionodulo.converter.bundle import (
    BIONODULO_ENVIRONMENT,
    RESULTS_IN_THE_FOLDER,
    environments,
    guide,
    needs_bionodulo,
)
from bionodulo.converter.node_adapter import canonicalize_foreign_workflow
from bionodulo.converter.portable import PortablePipeline, PortableStep, portable_pipeline, without_plan
from bionodulo.converter.roundtrip import restore_workflow_source, stamp_workflow_source

# In envs/, where no file of a person is put.
_PYTHON_FILE = "envs/bionodulo-python.txt"

_INSTALL = """\
Snakemake 9 or newer and conda, on Linux, on macOS, or on Windows inside WSL:

```
conda create -n snakemake -c conda-forge -c bioconda snakemake conda
conda activate snakemake
```

Snakemake installs the tools of the steps itself, from the files in `envs/`."""

_START = """\
```
snakemake --sdm conda --cores 4
```

`--cores` says how many processor cores it may use at a time. With `-n` behind it Snakemake only shows what it would do."""


def export_to_snakemake(workflow: dict[str, Any], registry: Any) -> dict[str, str]:
    """The files of *workflow* as a Snakemake pipeline, the Snakefile first.

    Raises ``ValueError`` with a sentence for the person for a workflow that BioNodulo cannot run either.
    """
    pipeline = portable_pipeline(workflow, registry)
    tools = environments(pipeline)
    return {
        "Snakefile": _mark_in_lines(
            stamp_workflow_source(_snakefile(pipeline, tools.tools), without_plan(pipeline.workflow), "#")
        ),
        "README.md": guide(
            pipeline, format_name="Snakemake", install=_INSTALL, start=_START, results=RESULTS_IN_THE_FOLDER,
            log="Look for it in `logs/<step>.log` then.",
            again="Snakemake repeats them, and every other step that fails, with `--retries 2` behind the command.",
            about=list(_about(pipeline)),
        ),
        "workflow.json": json.dumps(pipeline.workflow, indent=1) + "\n",
        **tools.files,
        **pipeline.support,
    }


def _snakefile(pipeline: PortablePipeline, tools: Mapping[str, str | None]) -> str:
    rules = _rule_names(pipeline.steps)
    parts = [_start_of_file(pipeline)]
    parts.append("rule all:\n    input:\n" + _listed(_text(step.folder) for step in pipeline.steps))
    # A step without a tool of its own works in BioNodulo's environment; the others have to be told where that is.
    if any(step.needs_bionodulo and tools[step.id] for step in pipeline.steps):
        parts.append(_RULE_FOR_THE_PYTHON)
    parts += [
        _rule(number, step, rules[step.id], tools[step.id]) for number, step in enumerate(pipeline.steps, 1)
    ]
    return "\n\n".join(parts)


def _start_of_file(pipeline: PortablePipeline) -> str:
    lines = [f"# Exported from BioNodulo: {_comment(pipeline.name)}", "# README.md says what to install, which files to bring and how to start.", ""]
    if pipeline.secrets:
        lines += ["import os", ""]
    lines += [
        "from snakemake.utils import min_version", "", 'min_version("9.0")', "",
        "# The commands run as in BioNodulo: in bash without options. By default Snakemake sets -euo pipefail.",
        'shell.prefix("")', "",
    ]
    if needs_bionodulo(pipeline):
        read = ["workflow.json", *_without_braces(pipeline.support)]
        lines += ["# What BioNodulo reads for each step that it runs.", "WORKFLOW = [", *(f"    {_text(path)}," for path in read), "]", ""]
    if pipeline.secrets:
        lines += [
            "# Passwords and keys come from the environment (see README.md). This hands them on to other computers, too.",
            "for name in [", *(f"    {_text(name)}," for name in pipeline.secrets), "]:",
            "    if name in os.environ:", "", "        envvars:", "            name,", "",
        ]
    return "\n".join(lines)


_RULE_FOR_THE_PYTHON = f"""\
# BioNodulo is installed once. The steps that also need a tool find its Python through this file.
rule bionodulo_python:
    output:
        "{_PYTHON_FILE}",
    log:
        "logs/bionodulo_python.log",
    params:
        # The environment lies below this folder: after a move it is another one.
        folder=workflow.basedir,
    conda:
        "{BIONODULO_ENVIRONMENT}"
    shell:
        r\"\"\"
        exec 2> {{log:q}}
        python="$(command -v "${{{{BIONODULO_PYTHON:-python}}}}")" && "$python" -c "import bionodulo.converter.run_step" && echo "$python" > {{output:q}}
        \"\"\"
"""


def _rule(number: int, step: PortableStep, name: str, environment: str | None) -> str:
    reads = [_text(f"results/{before}") for before in step.after] + [_text(path) for path in _without_braces(step.files)]
    command = ["exec > {log:q} 2>&1"]
    if step.needs_bionodulo:
        reads.append("WORKFLOW")
        command.append("export BIONODULO_MAX_THREADS={threads}")
        if environment:
            # Another place of the same BioNodulo is no reason to run a step again.
            reads.append(f"bionodulo_python=ancient({_text(_PYTHON_FILE)})")
            command.append('export BIONODULO_PYTHON="$(cat {input.bionodulo_python:q})"')
    command.append(_braces_doubled(step.command))
    lines = [f"# {number}. {_comment(step.label)}"]
    if step.shown:
        lines.append(f"# BioNodulo runs: {_comment(step.shown)}")
    lines.append(f"rule {name}:")
    if reads:
        lines += ["    input:", _listed(reads).rstrip("\n")]
    lines += [
        "    output:", f"        directory({_text(step.folder)}),",
        "    log:", f'        "logs/{step.id}.log",',
    ]
    if environment or step.needs_bionodulo:
        lines += ["    conda:", f"        {_text(environment or BIONODULO_ENVIRONMENT)}"]
    lines.append(f"    threads: {step.threads}")
    if step.gpu:
        lines += ["    resources:", "        gpu=1,"]
    lines += ["    shell:", f"        {_shell_text(command)}", ""]
    return "\n".join(lines)


def _rule_names(steps: Iterable[PortableStep]) -> dict[str, str]:
    """The name of each step's rule: its id, unless a rule of this file's own or another step has that name."""
    names: dict[str, str] = {}
    taken = {"all", "bionodulo_python"} | {step.id for step in steps}
    for step in steps:
        name = step.id
        if name in ("all", "bionodulo_python"):
            while name in taken:
                name += "_"
            taken.add(name)
        names[step.id] = name
    return names


def _about(pipeline: PortablePipeline) -> Iterable[str]:
    yield "What a step prints is in `logs/<step>.log`."
    yield (
        "After a failure or a stop, start again with the same command and `--rerun-incomplete` behind it: the steps that "
        "are done are not run again. If Snakemake says that the folder is locked, because it was killed or the computer went "
        "off, run `snakemake --unlock` first."
    )
    yield (
        "Without `--sdm conda` the steps use the tools you installed yourself"
        + (", and the BioNodulo of the `python` on your PATH or of the one that the environment variable "
           "`BIONODULO_PYTHON` names" if needs_bionodulo(pipeline) else "")
        + "."
    )
    if any(step.kind == "tool" and step.threads > 1 for step in pipeline.steps):
        yield "A command that names a number of threads starts as many, also when `--cores` allows fewer."
    gpu = [step.id for step in pipeline.steps if step.gpu]
    if gpu:
        yield f"These steps need a graphics card: {', '.join(gpu)}. With `--resources gpu=1` they run one after another."
    linux = [step.id for step in pipeline.steps if step.linux_only]
    if linux:
        yield f"These steps run on Linux only: {', '.join(linux)}."


def _mark_in_lines(content: str) -> str:
    """*content* with the mark of the round trip, its last line, in short lines: over a long one --lint takes minutes."""
    source, mark = content[:-1].rsplit("\n", 1)
    return "\n# ".join([f"{source}\n{mark[:100]}", *(mark[at: at + 100] for at in range(100, len(mark), 100))]) + "\n"


def _mark_in_one_line(content: str) -> str:
    return re.sub(
        r"^# BIONODULO_ROUNDTRIP_.*(?:\n# [\w+/=]+$)+", lambda mark: mark[0].replace("\n# ", ""),
        content.replace("\r\n", "\n"), flags=re.MULTILINE,
    )


def _without_braces(paths: Iterable[str]) -> list[str]:
    """Those of *paths* Snakemake can watch: it takes braces for a wildcard. The command finds the others all the same."""
    return [path for path in paths if not re.search(r"[{}]", path)]


def _listed(entries: Iterable[str]) -> str:
    return "".join(f"        {entry},\n" for entry in entries)


def _text(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _comment(text: str) -> str:
    """*text* on one line, without signs that no Python file may hold."""
    return "".join(letter if letter.isprintable() else " " for letter in text)


def _braces_doubled(command: str) -> str:
    return command.replace("{", "{{").replace("}", "}}")


def _shell_text(commands: list[str]) -> str:
    """The Python text of a shell block."""
    body = "\n".join(commands)
    if '"""' in body or any(not letter.isprintable() and letter != "\n" for letter in body):
        return repr(body)
    inside = "\n".join(f"        {line}" for line in commands)
    return f'r"""\n{inside}\n        """'


def import_from_snakemake(
    snakefile_content: str,
    workflow_id: str = "imported_snakemake",
) -> dict[str, Any]:
    """Parse a SnakeMake Snakefile into a BioNodulo workflow."""
    original = restore_workflow_source(_mark_in_one_line(snakefile_content), "#")
    if original is not None:
        return original
    _validate_foreign_snakemake(snakefile_content)
    rules = _parse_rules(snakefile_content)
    if not rules:
        raise ValueError("No supported Snakemake rules found")
    unsupported = [rule["name"] for rule in rules if rule["name"] != "all" and not rule.get("shell")]
    if unsupported:
        raise ValueError(
            "Cannot import Snakemake rules without a simple shell directive: "
            + ", ".join(unsupported)
        )
    rules = [rule for rule in rules if rule["name"] != "all"]
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    node_id_map: dict[str, str] = {}

    for rule in rules:
        rule_name = rule["name"]
        node_id = "node_" + rule_name
        node_id_map[rule_name] = node_id
        node_type = "generic_command"

        inputs = {}
        for i, inp in enumerate(rule.get("inputs", [])):
            inputs["input_" + str(i)] = {"type": "FILE", "value": inp}

        outputs = {}
        for out_spec in rule.get("outputs", []):
            if "=" in out_spec:
                port, path = out_spec.split("=", 1)
                outputs[port.strip()] = {"path": path.strip().strip('"').strip("'")}
            else:
                outputs["output_" + str(len(outputs))] = {"path": out_spec.strip().strip('"').strip("'")}

        widgets = dict(rule.get("params", {}))
        if node_type == "generic_command" and rule.get("shell"):
            widgets["command"] = str(rule["shell"]).strip()

        node = {
            "id": node_id,
            "type": node_type,
            "pos": [100 + len(nodes) * 250, 100 + (len(nodes) % 3) * 200],
            "inputs": inputs,
            "outputs": outputs,
            "widgets": widgets,
            "meta": {
                "threads": rule.get("threads"),
                "conda_env": rule.get("conda"),
                "import_status": "structural_only",
            },
        }
        nodes.append(node)

    # Create edges from input references
    output_to_node: dict[str, tuple[str, str]] = {}
    for rule in rules:
        rule_name = rule["name"]
        for index, out_spec in enumerate(rule.get("outputs", [])):
            if "=" in out_spec:
                port, path = out_spec.split("=", 1)
                output_to_node[path.strip().strip('"').strip("'")] = (rule_name, port.strip())
            else:
                output_to_node[out_spec.strip().strip('"').strip("'")] = (rule_name, f"output_{index}")

    for rule in rules:
        tgt_rule = rule["name"]
        tgt_id = node_id_map.get(tgt_rule, "")
        for index, inp in enumerate(rule.get("inputs", [])):
            inp_clean = inp.strip().strip('"').strip("'")
            if inp_clean in output_to_node:
                src_rule, src_port = output_to_node[inp_clean]
                src_id = node_id_map.get(src_rule, "")
                edges.append({
                    "id": "edge_" + src_rule + "_" + tgt_rule,
                    "source": src_id,
                    "target": tgt_id,
                    "source_output": src_port,
                    "target_input": f"input_{index}",
                })

    return canonicalize_foreign_workflow({
        "id": workflow_id,
        "name": "Imported SnakeMake Workflow",
        "nodes": nodes,
        "edges": edges,
    })


def _parse_rules(content: str) -> list[dict[str, Any]]:
    """Parse Snakefile content into a list of rule dicts."""
    rules: list[dict[str, Any]] = []
    current_rule: dict[str, Any] | None = None
    current_section: str | None = None

    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        rule_match = re.match(r"rule\s+(\w+)\s*:", stripped)
        if rule_match:
            if current_rule:
                rules.append(current_rule)
            current_rule = {"name": rule_match.group(1), "inputs": [], "outputs": [], "params": {}}
            current_section = None
            continue
        section_match = re.match(r"(\w+)\s*:", stripped)
        if section_match and current_rule and line.startswith("    ") and not line.startswith("        "):
            current_section = section_match.group(1)
            continue
        if current_rule and stripped:
            if stripped.endswith(","):
                stripped = stripped[:-1].strip()
            if current_section == "input":
                current_rule["inputs"].append(stripped)
            elif current_section == "output":
                current_rule["outputs"].append(stripped)
            elif current_section == "params":
                if "=" in stripped:
                    k, v = stripped.split("=", 1)
                    current_rule["params"][k.strip()] = v.strip().strip('"').strip("'")
            elif current_section == "shell":
                current_rule.setdefault("shell", "")
                current_rule["shell"] += " " + stripped.strip("'\"")
            elif current_section == "threads":
                current_rule["threads"] = stripped
            elif current_section == "conda":
                current_rule["conda"] = stripped.strip('"').strip("'")
    if current_rule:
        rules.append(current_rule)
    return rules


def _validate_foreign_snakemake(content: str) -> None:
    """Accept only literal, shell-based rules that can be shown as a draft."""
    in_rule = False
    section = ""
    allowed = {"input", "output", "params", "threads", "conda", "shell"}
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line.startswith((" ", "\t")):
            if not re.fullmatch(r"rule\s+[A-Za-z_]\w*\s*:", stripped):
                raise ValueError(f"Unsupported Snakemake top-level construct: {stripped[:60]}")
            in_rule, section = True, ""
        elif line.startswith("    ") and not line.startswith("        "):
            directive = stripped.removesuffix(":")
            if not in_rule or directive not in allowed:
                raise ValueError(f"Unsupported Snakemake rule directive: {stripped[:60]}")
            section = directive
        elif not in_rule or not section or "lambda " in stripped or "wildcards" in stripped:
            raise ValueError(f"Unsupported Snakemake rule expression: {stripped[:60]}")
