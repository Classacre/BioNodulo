"""Galaxy workflows (.ga): a BioNodulo workflow with a tool for each of its steps, and the import of a workflow file.

A Galaxy workflow only names tools; what a tool does stands in a file that an
administrator installs. So each step of :func:`portable_pipeline` becomes such
a file below ``tools/``, and the workflow links them. Between two tools travels
the folder ``results/<step>/``, packed with tar: of Galaxy's ways to hand on a
folder it is the one that keeps empty folders, permissions and every file name.

The commands stand in a part of the tool file that Galaxy copies into a script
without reading it, so no text of a workflow meets Galaxy's template language.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import shlex
import uuid
from collections.abc import Iterable, Iterator, Mapping
from typing import Any
from xml.sax.saxutils import quoteattr

from bionodulo.converter.bundle import BIONODULO_ENVIRONMENT, CHANNELS, environments, guide, needs_bionodulo
from bionodulo.converter.node_adapter import canonicalize_foreign_workflow
from bionodulo.converter.portable import (
    PortableFile,
    PortablePipeline,
    PortableStep,
    names_beside,
    portable_pipeline,
    without_plan,
)
from bionodulo.converter.roundtrip import restore_workflow_document, stamp_workflow_document
from bionodulo.core.paths import plain_name_problem

_TOOL_VERSION = "1.0.0"
# Galaxy hands a tool its own folder and no other, so what the engine steps read lies below the tools.
_BESIDE = "tools/pipeline"
# More files than this stay in the packed folder alone: Galaxy keeps each one as an entry of its own, and by
# default fails a job that has more than 10,000.
_SHOWN_FILES = 1000
# The types a browser shows; Galaxy offers every other file for download.
_SHOWN_AS = {
    "html": "html", "png": "png", "svg": "svg", "pdf": "pdf", "jpg": "jpg",
    "tsv": "tabular", "txt": "txt", "log": "txt", "csv": "txt", "json": "txt",
}


def export_to_galaxy(workflow: dict[str, Any], registry: Any) -> dict[str, str]:
    """The files of *workflow* for a Galaxy of one's own: ``workflow.ga`` first, then its tools and the guide."""
    pipeline = portable_pipeline(workflow, registry)
    brought = _brought(pipeline)
    tool_ids = _tool_ids(pipeline)
    input_labels, step_labels = _labels(pipeline, brought)
    plan = json.dumps(pipeline.workflow, indent=1) + "\n"
    document = stamp_workflow_document(
        _workflow(pipeline, brought, tool_ids, input_labels, step_labels), without_plan(pipeline.workflow)
    )
    files = {"workflow.ga": json.dumps(document, indent=1) + "\n"}
    read = {before for step in pipeline.steps for before in step.after}
    for step in pipeline.steps:
        files[f"tools/{step.id}.xml"] = _tool(pipeline, step, tool_ids[step.id], brought, last=step.id not in read)
    if needs_bionodulo(pipeline):
        files[f"{_BESIDE}/workflow.json"] = plan
        files[BIONODULO_ENVIRONMENT] = environments(pipeline).files[BIONODULO_ENVIRONMENT]
    if any(_reads_what_comes_along(pipeline, step) for step in pipeline.steps):
        files |= {f"{_BESIDE}/{path}": text for path, text in pipeline.support.items()}
    files["tool_conf.xml"] = _tool_list(pipeline)
    files["job.yml"] = _job(brought, input_labels)
    files["README.md"] = _readme(pipeline, brought)
    files["workflow.json"] = plan
    return files


# ---------------------------------------------------------------------------
# What Galaxy calls things
# ---------------------------------------------------------------------------


def _tool_ids(pipeline: PortablePipeline) -> dict[str, str]:
    """An id for each tool that no other export has, unless it is the same workflow.

    A server holds one tool for an id and a version. Two workflows of one name,
    or one exported again after a change, would run each other's commands.
    """
    told = json.dumps(dataclasses.asdict(pipeline), sort_keys=True, default=str)
    mark = hashlib.sha256(told.encode("utf-8", "surrogatepass")).hexdigest()[:10]
    return {step.id: f"bionodulo_{pipeline.slug}_{mark}_{step.id}".lower() for step in pipeline.steps}


def _brought(pipeline: PortablePipeline) -> dict[str, PortableFile]:
    """The files the person chooses, by the path the steps use; not those that come along or that no step reads."""
    read = {path for step in pipeline.steps for path in step.files}
    found: dict[str, PortableFile] = {}
    for entry in pipeline.files:
        if entry.kind == "url" or entry.path not in read or _comes_along(pipeline, entry.path):
            continue
        # One step may take for a folder what another names like a file.
        if entry.path not in found or entry.kind == "folder":
            found[entry.path] = entry
    return found


def _comes_along(pipeline: PortablePipeline, path: str) -> bool:
    return any(f"{name}/".startswith(f"{path}/") for name in pipeline.support)


def _reads_what_comes_along(pipeline: PortablePipeline, step: PortableStep) -> bool:
    return step.needs_bionodulo or any(_comes_along(pipeline, path) for path in step.files)


def _labels(pipeline: PortablePipeline, brought: Mapping[str, PortableFile]) -> tuple[dict[str, str], dict[str, str]]:
    """The labels of the inputs, by path, and of the steps, by id: Galaxy refuses a workflow with two alike."""
    taken: set[str] = set()

    def free(label: str, other: str) -> str:
        label = label[:200]
        name, number = label, 1
        while name in taken:
            number += 1
            name = f"{label} ({other})" if number == 2 else f"{label} ({other}, {number})"
        taken.add(name)
        return name

    inputs = {
        path: free(f"{path} (folder, packed as .tar)" if entry.kind == "folder" else path, "file")
        for path, entry in brought.items()
    }
    return inputs, {step.id: free(_line(step.label) or step.id, step.id) for step in pipeline.steps}


# ---------------------------------------------------------------------------
# workflow.ga
# ---------------------------------------------------------------------------


def _workflow(
    pipeline: PortablePipeline, brought: Mapping[str, PortableFile], tool_ids: Mapping[str, str],
    input_labels: Mapping[str, str], step_labels: Mapping[str, str],
) -> dict[str, Any]:
    of_file = {path: number for number, path in enumerate(brought)}
    of_step = {step.id: number for number, step in enumerate(pipeline.steps, len(brought))}
    places = _places(pipeline)

    def unique(what: str) -> str:
        # Made from the export, so that the same workflow gives the same file.
        told = hashlib.sha256(f"{tool_ids[pipeline.steps[0].id]} {what}".encode()).digest()
        return str(uuid.UUID(bytes=told[:16], version=4))

    steps: list[dict[str, Any]] = []
    for path, entry in brought.items():
        readers = [step for step in pipeline.steps if path in step.files]
        left = min(places[step.id][0] for step in readers) - 320
        top = min(places[step.id][1] for step in readers)
        while any(step["position"] == {"left": left, "top": top} for step in steps):
            top += 120
        steps.append(_step(
            of_file[path], "data_input", input_labels[path], unique(f"input {path}"), (left, top), name="Input dataset",
            annotation=_what_to_choose(
                entry, [step_labels[step.id] for step in readers],
                dict.fromkeys(name for step in readers for name in names_beside(path, step.beside.get(path, ()))),
            ),
            tool_state={"optional": False, "tag": None},
            inputs=[{"name": input_labels[path], "description": ""}], outputs=[], workflow_outputs=[],
        ))
    read = {before for step in pipeline.steps for before in step.after}
    for step in pipeline.steps:
        links = {
            **{f"from_{before}": {"id": of_step[before], "output_name": "folder"} for before in step.after},
            **{
                name: {"id": of_file[path], "output_name": "output"}
                for name, path in _file_inputs(step, brought).items()
            },
        }
        outputs = {"folder": ("tar", f"results of {step.id}")}
        if step.id not in read:
            outputs["files"] = ("input", f"files of {step.id}")
        steps.append(_step(
            of_step[step.id], "tool", step_labels[step.id], unique(f"step {step.id}"), places[step.id],
            name=_line(step.label) or step.id, annotation=_what_runs(step), tool_id=tool_ids[step.id],
            tool_state={name: {"__class__": "ConnectedValue"} for name in links}, input_connections=links,
            inputs=[], outputs=[{"name": name, "type": kind} for name, (kind, _label) in outputs.items()],
            workflow_outputs=[
                {"output_name": name, "label": label, "uuid": unique(f"{name} of {step.id}")}
                for name, (_kind, label) in outputs.items()
            ],
        ))
    return {
        "a_galaxy_workflow": "true",
        "format-version": "0.1",
        "name": pipeline.name,
        "annotation": str(pipeline.workflow.get("description") or ""),
        "tags": [],
        "uuid": unique("workflow"),
        "comments": [],
        "steps": {str(step["id"]): step for step in steps},
    }


def _step(
    number: int, kind: str, label: str, unique: str, place: tuple[float, float], *, name: str, annotation: str,
    tool_state: dict[str, Any], inputs: list[dict[str, str]], outputs: list[dict[str, str]],
    workflow_outputs: list[dict[str, str]], tool_id: str | None = None,
    input_connections: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": number, "type": kind, "name": name, "label": label, "annotation": annotation,
        "content_id": tool_id, "tool_id": tool_id, "tool_version": _TOOL_VERSION if tool_id else None, "errors": None,
        "tool_state": json.dumps(tool_state), "input_connections": input_connections or {},
        "inputs": inputs, "outputs": outputs, "post_job_actions": {}, "workflow_outputs": workflow_outputs,
        "position": {"left": place[0], "top": place[1]}, "uuid": unique, "when": None,
    }


def _places(pipeline: PortablePipeline) -> dict[str, tuple[float, float]]:
    """Where each step stands on the canvas; in a row when the workflow does not say it."""
    raw = pipeline.workflow.get("nodes")
    listed = raw.values() if isinstance(raw, dict) else raw or []
    nodes = {str(node.get("id")): node for node in listed if isinstance(node, dict)}
    places: dict[str, tuple[float, float]] = {}
    for index, step in enumerate(pipeline.steps):
        node = nodes.get(step.node_id, {})
        place = node.get("position", node.get("pos"))
        if isinstance(place, dict):
            place = [place.get("x"), place.get("y")]
        if isinstance(place, (list, tuple)) and len(place) >= 2 and all(type(at) in (int, float) for at in place[:2]):
            places[step.id] = (place[0], place[1])
        else:
            places[step.id] = (index * 280, 100)
    return places


def _what_to_choose(entry: PortableFile, readers: list[str], beside: Iterable[str]) -> str:
    what = (
        f"The folder {entry.path}, packed: tar -cf {shlex.quote(_packed_name(entry.path))} -C {shlex.quote(entry.path)} ."
        if entry.kind == "folder" else f"The file {entry.path}."
    )
    before = "" if entry.original == entry.path else f" In BioNodulo it was {_line(entry.original)}."
    names = ", ".join(name.rpartition("/")[2] for name in beside)
    index = f" With its index ({names}) choose a .tar file of both." if names else ""
    return f"{what}{index}{before} Read by: {', '.join(readers)}."


def _what_runs(step: PortableStep) -> str:
    runs = step.shown if step.needs_bionodulo else step.command
    return f"Runs: {_line(runs)[:1000]}" if runs else "Run by the BioNodulo package."


# ---------------------------------------------------------------------------
# tools/<step>.xml
# ---------------------------------------------------------------------------


def _tool(
    pipeline: PortablePipeline, step: PortableStep, tool_id: str, brought: Mapping[str, PortableFile], *, last: bool,
) -> str:
    files = _file_inputs(step, brought)
    given = ["$folder", f"$__tool_directory__/{_BESIDE.removeprefix('tools/')}", *(f"$from_{before}" for before in step.after)]
    for name in files:
        given += [f"${name}", f"${name}.ext"]
    inputs = [f'<param name="from_{before}" type="data" format="tar" label="Results of {before}"/>' for before in step.after]
    inputs += [f'<param name="{name}" type="data" format="data" label={_attribute(path)}/>' for name, path in files.items()]
    lines = [
        f'<tool id="{tool_id}" name={_attribute(step.label or step.id)} version="{_TOOL_VERSION}" profile="24.0">',
        f"    <description>{_text(f'of the workflow {pipeline.name}')}</description>",
        "    <requirements>", *(f"        {line}" for line in _requirements(step)), "    </requirements>",
        '    <command detect_errors="exit_code"><![CDATA[',
        " ".join(["bash '$step'", *(f"'{value}'" for value in given), "< /dev/null"]),
        "    ]]></command>",
        "    <configfiles>",
        f'        <configfile name="step"><![CDATA[#raw\n{_script(pipeline, step, brought, last=last)}#end raw',
        "]]></configfile>",
        "    </configfiles>",
        "    <inputs>", *(f"        {line}" for line in inputs), "    </inputs>",
        "    <outputs>",
        '        <data name="folder" format="tar" label="${tool.name}: all results"/>',
        *(f"        {line}" for line in (_shown_files(step) if last else ())),
        "    </outputs>",
        "    <help>A step of a workflow that was exported from BioNodulo. README.md beside the workflow says how to use it.</help>",
        "</tool>",
    ]
    return "\n".join(lines) + "\n"


def _file_inputs(step: PortableStep, brought: Mapping[str, PortableFile]) -> dict[str, str]:
    """The inputs of a step's tool for the person's files: name -> path."""
    return {f"file_{number}": path for number, path in enumerate((path for path in step.files if path in brought), 1)}


def _requirements(step: PortableStep) -> Iterator[str]:
    for package in step.packages:
        name, version, _left_out = _package(package)
        yield f'<requirement type="package"{f" version={_attribute(version)}" if version else ""}>{_text(name)}</requirement>'
    if step.threads > 1:
        yield f'<resource type="cores_min">{step.threads}</resource>'
    if step.gpu:
        yield '<resource type="cuda_device_count_min">1</resource>'


def _package(spec: str) -> tuple[str, str, str]:
    """Name and version of a conda package, and what of *spec* a tool file cannot say: a range, another channel."""
    channel, _, plain = spec.rpartition("::")
    found = re.fullmatch(r"([^=<>!~\s]+)\s*(.*)", plain)
    name, version = (found[1], found[2]) if found else (plain, "")
    left_out = f"the channel {channel}" if channel and channel not in CHANNELS else ""
    exact = re.fullmatch(r"={1,2}([^=<>!~,|*\s]+(?:=[^=<>!~,|*\s]+)?)", version.removesuffix(".*"))
    if version and not exact:
        left_out = ", ".join(filter(None, (left_out, f"the version {version}")))
    return name, exact[1] if exact else "", left_out


def _shown_files(step: PortableStep) -> Iterator[str]:
    """The files of a step nobody reads, one by one and without the record of the engine."""
    def found(rest: str, kind: str) -> str:
        pattern = _attribute(f"(?P<designation>(?!\\.bionodulo-step$){rest})")
        return (
            f'    <discover_datasets pattern={pattern} directory="{step.folder}" recurse="true" '
            f'match_relative_path="true" format="{kind}"/>'
        )

    yield '<collection name="files" type="list" label="${tool.name}: files">'
    yield from (found(rf".*\.{ending}", kind) for ending, kind in _SHOWN_AS.items())
    yield found(rf"(?!.*\.(?:{'|'.join(_SHOWN_AS)})$).+", "data")
    yield "</collection>"


_BRING_FILE = """\
# Galaxy gives every file a name of its own: lay the file $1 where the step expects it, at $3.
bring() {
    mkdir -p "$(dirname "$3")" || return 1
    case $2 in tar|tar.gz|tar.bz2|tgz) case $3 in *.tar|*.tar.*|*.tgz) ;; *)
        # The file with others that belong beside it, such as an index.
        # An index is often named without its ending, so a file that only begins like $3 will do.
        tar --no-same-owner -xf "$1" -C "$(dirname "$3")" && ls -d "$3"* > /dev/null 2>&1 && return
        echo "The archive for $3 does not hold $(basename "$3") at its top" >&2; return 1 ;;
    esac ;; esac
    # Galaxy may have unpacked it when it was uploaded.
    case $3 in *.gz|*.bgz|*.tgz)
        if [ "$(od -An -tx1 -N2 "$1" | tr -d ' ')" != 1f8b ]; then gzip -c "$1" > "$3"; return; fi ;;
    esac
    # No symbolic link: a tool that follows it would take Galaxy's name for the sample's.
    ln -Lf "$1" "$3" 2>/dev/null || cp -L "$1" "$3"
}
"""
_BRING_FOLDER = """\
# Unpack the folder $1 at $3, also when it was packed with its own name around it.
unpack() {
    mkdir -p "$3" || return 1
    tar --no-same-owner -xf "$1" -C "$3" || { echo "Choose the folder $3 packed as a .tar file" >&2; return 1; }
    name=$(basename "$3")
    if [ -d "$3/$name" ] && [ "$(ls -A "$3")" = "$name" ]; then
        mv "$3" unpacked && mv "unpacked/$name" "$3" && rmdir unpacked
    fi
}
"""


def _script(
    pipeline: PortablePipeline, step: PortableStep, brought: Mapping[str, PortableFile], *, last: bool,
) -> str:
    """What the tool runs in the empty folder of its job. $1 is the result, $2 what comes with the pipeline."""
    files = _file_inputs(step, brought)
    kinds = {brought[path].kind for path in files.values()}
    lines = [f"# {_comment(step.label)}: the step {step.id} of the BioNodulo workflow {_comment(pipeline.name)}"]
    if step.shown:
        lines.append(f"# Runs: {_comment(step.shown)}")
    if "folder" in kinds:
        lines.append(_BRING_FOLDER.rstrip())
    if kinds - {"folder"}:
        lines.append(_BRING_FILE.rstrip())
    place = 3
    for _before in step.after:
        lines.append(f'tar --no-same-owner -xf "${{{place}}}" || exit 1')
        place += 1
    if _reads_what_comes_along(pipeline, step):
        lines.append('cp -R "$2/." . || exit 1')
    for path in files.values():
        how = "unpack" if brought[path].kind == "folder" else "bring"
        lines.append(_bash(f'{how} "${{{place}}}" "${{{place + 1}}}" {shlex.quote(path)} || exit 1'))
        place += 2
    if step.needs_bionodulo:
        lines += [
            'export BIONODULO_PYTHON="${BIONODULO_PYTHON:-python3}"',
            '"$BIONODULO_PYTHON" -c "import bionodulo" || {',
            '    echo "$BIONODULO_PYTHON has no BioNodulo: README.md beside the workflow says how to install it" >&2; exit 1; }',
        ]
    folder = shlex.quote(step.folder)
    lines += [
        _bash(step.command),
        "code=$?; [ $code -eq 0 ] || exit $code",
        "# With the files behind links, which lead nowhere in the next job.",
        f'tar -chf "$1" {folder} || exit 1',
    ]
    if last:
        lines += [
            "# What Galaxy shows one by one: real files again, and not a great many.",
            f'rm -rf {folder} && if [ "$(tar -tf "$1" | wc -l)" -le {_SHOWN_FILES} ]; then tar --no-same-owner -xf "$1"; '
            f"else mkdir -p {folder}; fi",
        ]
    return "\n".join(lines) + "\n"


# What does not pass through a tool file as it is: signs that XML forbids or changes, the end of a CDATA section, and
# the end of the part that Galaxy's template language leaves alone.
_NOT_IN_XML = re.compile("[^\t\n\x20-\x7e\xa0-\u2027\u202a-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_ENDS_THE_PART = re.compile(r"\]\]>|#\s*end", re.IGNORECASE)


def _bash(line: str) -> str:
    """*line* of a script, written so that it gets through the tool file; most lines stay as they are."""
    if not _NOT_IN_XML.search(line) and not _ENDS_THE_PART.search(line):
        return line

    def written(letter: str) -> str:
        if letter in "\\'":
            return f"\\{letter}"
        if letter in "#>" or _NOT_IN_XML.match(letter):
            return "".join(f"\\x{byte:02x}" for byte in letter.encode("utf-8", "surrogatepass"))
        return letter

    return f"eval $'{''.join(map(written, line))}'"


def _line(text: str) -> str:
    """*text* as one line that may stand in an XML file."""
    return " ".join(_NOT_IN_XML.sub(" ", text).split())


def _comment(text: str) -> str:
    return _ENDS_THE_PART.sub(" ", _line(text))


def _attribute(text: str) -> str:
    return quoteattr(_line(text))


def _text(text: str) -> str:
    return _line(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------------------------------------------------------------------------
# What a person needs to use them
# ---------------------------------------------------------------------------


def _tool_list(pipeline: PortablePipeline) -> str:
    """tool_conf.xml: a Galaxy that is told of this file shows the tools."""
    return "\n".join([
        # Galaxy puts the folder of this file in.
        '<toolbox tool_path="${tool_conf_dir}/tools">',
        f'  <section id="bionodulo_{pipeline.slug}" name={_attribute(f"BioNodulo: {pipeline.name}")}>',
        *(f'    <tool file="{step.id}.xml"/>' for step in pipeline.steps),
        "  </section>",
        "</toolbox>", "",
    ])


def _packed_name(path: str) -> str:
    return f"{path.rstrip('/')}.tar"


def _job(brought: Mapping[str, PortableFile], labels: Mapping[str, str]) -> str:
    """job.yml for planemo: the file for each input of the workflow. A JSON text is one of YAML too."""
    if not brought:
        return "{}\n"
    lines = []
    for path, entry in brought.items():
        place = _packed_name(path) if entry.kind == "folder" else path
        lines += [f"{_json(labels[path])}:", "  class: File", f"  path: {_json(place)}"]
    return "\n".join(lines) + "\n"


def _json(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


_OWN_GALAXY = """\
You need a Galaxy of your own, on Linux, on macOS or in WSL on Windows. **A public server such as usegalaxy.org or \
usegalaxy.eu cannot run this pipeline**: each step is a tool of its own (`tools/`), and only the administrators of a \
server can add tools.

- To run it once, install [planemo](https://planemo.readthedocs.io/), which starts a Galaxy for the run and stops it \
again. It takes about 5 GB of memory: `python3 -m venv ~/planemo && ~/planemo/bin/pip install planemo`
- Or use a Galaxy server that you administer, version 24.0 or newer.

Galaxy installs the programs of the steps itself with conda, from conda-forge and bioconda."""

_OWN_BIONODULO = """

BioNodulo you install yourself, and tell Galaxy where its Python is:

```bash
conda env create -n bionodulo -f envs/bionodulo.yaml
export BIONODULO_PYTHON="$(conda run -n bionodulo python -c 'import sys; print(sys.executable)')"
```

Without the variable the steps use `python3`."""

_WITH_PLANEMO = """\
### With planemo

{job}In this folder:

```bash
~/planemo/bin/planemo run workflow.ga job.yml --extra_tools tools/ --galaxy_branch release_26.1 \\
  --conda_auto_install --download_outputs --outdir downloads
```

### On a Galaxy server of your own

1. Copy this folder to the server, for example to `/srv/galaxy/bionodulo`.
2. Name its list of tools in `config/galaxy.yml`, behind the one that is there:
   `tool_config_file: tool_conf.xml,/srv/galaxy/bionodulo/tool_conf.xml`, and set `conda_auto_install: true`.
3. {environment}Restart Galaxy.
4. {run}"""

_RESULTS = f"""\
With planemo the results are in the folder `downloads/`, on a server in the history of the run. For each step there is \
`results of <step>`, a .tar file that holds `results/<step>/` with everything the step made. Of the steps that no other \
step reads there is also `files of <step>`, the files one by one, unless there are more than {_SHOWN_FILES}."""


def _readme(pipeline: PortablePipeline, brought: Mapping[str, PortableFile]) -> str:
    folders = [path for path, entry in brought.items() if entry.kind == "folder"]
    variables = [*(["BIONODULO_PYTHON"] if needs_bionodulo(pipeline) else []), *pipeline.secrets]
    environment = (
        f"Give the jobs the environment variable{'s' if len(variables) > 1 else ''} "
        f"{', '.join(f'`{name}`' for name in variables)}: under `env` of the job environment in `job_conf.yml`, or "
        "where Galaxy is started. "
    ) if variables else ""
    job, run = "", "Import `workflow.ga` under Workflows and run it."
    if brought:
        job = "`job.yml` says which file goes into which input of the workflow. "
        run = (
            "Import `workflow.ga` under Workflows, upload your files and choose one for each input. The inputs have the "
            "names of the table above."
        )
    start = _WITH_PLANEMO.replace("{environment}", environment).replace("{job}", job).replace("{run}", run)
    if folders:
        packed = "\n".join(
            f"tar -cf {shlex.quote(_packed_name(path))} -C {shlex.quote(path)} ." for path in folders
        )
        start = f"Galaxy takes a folder as one packed file. Make it first:\n\n```bash\n{packed}\n```\n\n{start}"
    return guide(
        pipeline, format_name="Galaxy", install=_OWN_GALAXY + (_OWN_BIONODULO if needs_bionodulo(pipeline) else ""),
        start=start, results=_RESULTS,
        log="Galaxy then shows it in the details of the job, under Tool Standard Error.",
        again=(
            "Galaxy repeats nothing by itself: on a server run the failed job again from the history, with planemo start "
            "the pipeline again."
        ),
        about=list(_about(pipeline, brought)),
    )


def _about(pipeline: PortablePipeline, brought: Mapping[str, PortableFile]) -> Iterator[str]:
    if any(entry.kind == "file" for entry in brought.values()):
        yield (
            "When a file needs others beside it, such as an index, choose a .tar file with all of them in place of the "
            "file: `tar -cf reads.tar reads.bam reads.bam.bai`. Galaxy also gives a text file with the line ends of "
            "Windows those of Linux when it is uploaded; inside a .tar file it stays as it is."
        )
    busy = [f"{step.id} ({step.threads})" for step in pipeline.steps if step.threads > 1]
    if busy:
        yield (
            "These steps use more than one processor core. On a server of your own, let the job configuration keep as "
            f"many for them: {', '.join(busy)}."
        )
    gpu = [step.id for step in pipeline.steps if step.gpu]
    if gpu:
        yield f"These steps need a graphics card, so send them to a computer that has one: {', '.join(gpu)}."
    for step in pipeline.steps:
        for package in step.packages:
            name, _version, left_out = _package(package)
            if left_out:
                yield f"Galaxy cannot be told everything about {name} of step {step.id}: BioNodulo asks for {left_out}."


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------


def import_from_galaxy(
    galaxy_json: str,
    workflow_id: str = "imported_galaxy",
) -> dict[str, Any]:
    """Parse Galaxy workflow JSON text (.ga format) into a BioNodulo workflow.

    Only the given text is parsed; a string that happens to name a file is
    never read, because the API passes request content straight through.
    """
    galaxy_wf = json.loads(galaxy_json)
    original = restore_workflow_document(galaxy_wf)
    if original is not None:
        return original

    steps = galaxy_wf.get("steps", {})
    if not isinstance(steps, dict) or not steps:
        raise ValueError("Galaxy import requires named workflow steps")
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    node_id_map: dict[str, str] = {}

    for step_id_str, step in steps.items():
        step_type = step.get("type", "tool")
        # Galaxy itself writes the settings as a JSON text.
        tool_state = step.get("tool_state") or {}
        if isinstance(tool_state, str):
            try:
                tool_state = json.loads(tool_state)
            except json.JSONDecodeError:
                tool_state = {}
        if not isinstance(tool_state, dict):
            tool_state = {}

        if step_type in ("data_input", "data_collection_input", "parameter_input"):
            node_id = "input_" + step_id_str
            node_id_map[step_id_str] = node_id
            node = {
                "id": node_id,
                "type": "file_input",
                "pos": [
                    step.get("position", {}).get("left", 100),
                    step.get("position", {}).get("top", 100),
                ],
                "inputs": {},
                "outputs": {"output": {"type": "FILE"}},
                "widgets": {"format": tool_state.get("format", "auto")},
                "meta": {"galaxy_step_type": step_type},
            }
            nodes.append(node)

        elif step_type == "tool":
            # A step's label is free text, and a node id names the folder the
            # step works in: a label that cannot be one gives way to the step number.
            label = str(step.get("label") or "")
            labelled = f"node_{label}"
            node_id = labelled if label and plain_name_problem(labelled) is None else f"node_{step_id_str}"
            node_id_map[step_id_str] = node_id
            tool_id = step.get("tool_id", "")
            node_type = "generic_command"

            inputs = {}
            for inp in step.get("inputs", []):
                if isinstance(inp, dict):
                    inputs[inp.get("name", "input")] = {"type": "FILE"}
                else:
                    inputs[inp] = {"type": "FILE"}

            outputs: dict[str, Any] = {}
            for out in step.get("outputs", []):
                if isinstance(out, dict):
                    outputs[out.get("name", "output_" + str(len(outputs)))] = {"type": "FILE"}
                else:
                    outputs["output_" + str(len(outputs))] = {"type": "FILE"}

            position = step.get("position", {})
            node = {
                "id": node_id,
                "type": node_type,
                "pos": [
                    position.get("left", 100 + len(nodes) * 250),
                    position.get("top", 100 + (len(nodes) % 3) * 200),
                ],
                "inputs": inputs,
                "outputs": outputs,
                "widgets": dict(tool_state),
                "meta": {
                    "galaxy_tool_id": tool_id,
                    "galaxy_tool_version": step.get("tool_version", ""),
                    "import_status": "structural_only",
                },
            }
            nodes.append(node)
        else:
            raise ValueError(f"Cannot import unsupported Galaxy step type {step_type!r}")

    for step_id_str, step in steps.items():
        tgt_id = node_id_map.get(step_id_str)
        if not tgt_id:
            continue
        input_connections = step.get("input_connections", {})
        for tgt_port, conn in input_connections.items():
            src_step = ""
            src_port = "default"
            if isinstance(conn, dict):
                src_step = str(conn.get("id", ""))
                src_port = conn.get("output_name", "default")
            elif isinstance(conn, list) and conn:
                if len(conn) != 1:
                    raise ValueError(f"Galaxy input {tgt_port!r} has unsupported multiple connections")
                src_step = str(conn[0].get("id", ""))
                src_port = conn[0].get("output_name", "default")
            src_id = node_id_map.get(src_step)
            if src_id and tgt_id:
                edges.append({
                    "id": "edge_" + src_step + "_" + step_id_str + "_" + tgt_port,
                    "source": src_id,
                    "target": tgt_id,
                    "source_output": src_port,
                    "target_input": tgt_port,
                })

    return canonicalize_foreign_workflow({
        "id": workflow_id,
        "name": galaxy_wf.get("name", "Imported Galaxy Workflow"),
        "nodes": nodes,
        "edges": edges,
    })
