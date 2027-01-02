# Workflow portability

The JSON workflow file is the format BioNodulo saves in, and it loses nothing. An
exported picture carries the whole workflow too: drop it on the canvas to open it.

Snakemake, Nextflow, CWL and Galaxy are for running a workflow without the app. Every
workflow that runs in BioNodulo can be exported to all four, whatever steps it holds,
your own steps included. Only a workflow BioNodulo cannot run either is refused, with
the reason: a step that is not installed, or no step that is switched on.

**Export** offers Image, JSON, Snakemake, Nextflow, CWL, Galaxy and References, which
collects the citations of the steps as RIS, BibTeX or CSV. **Import** takes `.json`,
`.smk` or a `Snakefile`, `.nf`, `.cwl`, `.cwl-bundle.json` and `.ga` files, and an
exported picture (`web/src/features/workflow/readWorkflowFile.ts`). WDL is not supported.

## What a pipeline holds

The download is a ZIP with a folder of its own. Unpack it and read the `README.md` in
it first: it says what to install, which files to bring and under which names, which
passwords to set, and how to start.

| Format | The file to start | Beside it | Runs with |
| --- | --- | --- | --- |
| Snakemake | `Snakefile`, a rule for each step | `envs/` | Snakemake 9 or newer |
| Nextflow | `main.nf`, a process for each step | `nextflow.config`, `params.example.yaml`, `envs/` | Nextflow 26.04 or newer |
| CWL | `workflow.cwl`, a tool for each step | `job.yml`, `envs/` | cwltool |
| Galaxy | `workflow.ga` | A tool file for each step in `tools/`, `tool_conf.xml`, `job.yml`, `envs/bionodulo.yaml` | A Galaxy of your own, or planemo, which starts one |

Each also holds `workflow.json`, the code of your own steps in `custom_nodes/`, and the
data of a template in `templates/data/`. All four need Linux or macOS, or WSL on Windows.

A step becomes one of two things (`bionodulo/converter/portable.py`):

- **A tool step** does what a shell can do, on files whose names are known before the run:
  it starts its tool, looks whether its files are there and hold anything, puts one where
  the tool wants it, downloads a file or stops at a gate. The pipeline holds these commands
  and the version of the tool.
- **An engine step** is every other: a table, a plot, a tool whose input is read before it
  starts, a loop with its body, a step that a gate can skip. The pipeline calls the
  BioNodulo package for it, which runs this one step as the app does
  (`python -m bionodulo.converter.run_step`).

A tool step stops the pipeline when a file is missing or empty. BioNodulo looks deeper in
some places, such as at the header of a result; where that takes more than a few words of a
shell it is not part of a tool step. A retry policy of the workflow is for the engine steps:
let the pipeline program repeat the others. The README says how for each format.

Each step writes one folder, `results/<step>/`, and reads the folders of the steps
before it. Give every export a folder of its own, and delete `results/` before you start
another one there: Snakemake takes a folder it finds for finished, and cwltool adds to it.
In Galaxy the folder of a step is a packed file, `results of <step>`.

## Starting one

In the unpacked folder:

| Format | Start | Installs the tools |
| --- | --- | --- |
| Snakemake | `snakemake --sdm conda --cores 4` | conda, from `envs/` |
| Nextflow | `nextflow run main.nf -profile conda` | conda, from `envs/`; `mamba` and `micromamba` are profiles too |
| CWL | `cwltool --beta-conda-dependencies --outdir results workflow.cwl job.yml` | conda; without that option the tools have to be on the `PATH` |
| Galaxy | `planemo run workflow.ga job.yml --extra_tools tools/`, with the options in the README | Galaxy, with conda |

**BioNodulo is installed once**, in an environment of its own beside those of the tools,
and only when the pipeline has an engine step. `envs/bionodulo.yaml` takes it from the
release of the app that made the export.

- Snakemake and Nextflow install it themselves with the commands above. Without conda they
  take the BioNodulo of the Python that the environment variable `BIONODULO_PYTHON` names,
  else of `python`.
- For CWL and Galaxy you install it, with `conda env create -n bionodulo -f envs/bionodulo.yaml`.
  In CWL the path of its Python goes into `job.yml`, behind `bionodulo_python`; for Galaxy
  it goes into `BIONODULO_PYTHON`.

**Your files** are listed in the README with the name each one has in the pipeline. A file
with a plain relative path keeps it. Any other goes into `data/`: one from elsewhere on the
computer, one whose name holds blanks or other signs, and one named like a file of the
pipeline itself. With Nextflow (`--<name> <place>`) and CWL (`job.yml`) a file can also stay
where it is.

A path that is typed into a setting with a link is not listed when the link replaces it in
every run. It is when the step before may hand on nothing, because then it counts.

**Passwords and keys** are in no file of an export. The README names an environment
variable for each. A step that hands a password on is run by the engine.

**Names from the workflow** stand in the README as plain text. A workflow may come from
somebody else, and no name, path or address in it becomes a heading, a command, a link or a
picture there (`bionodulo/converter/readme_text.py`).

## Going back to BioNodulo

Import `workflow.json`, or the main file (`Snakefile`, `main.nf`, `workflow.cwl`,
`workflow.ga`) as it was exported. Both give back the ids, ports, settings, positions,
notes and links. What was changed for the pipeline stays changed: a file has its name in
the pipeline, and a password reads `***` until you type it again.

The main file carries the workflow in a mark with a checksum
(`bionodulo/converter/roundtrip.py`). After an edit the mark no longer fits, and the import
fails instead of bringing back an old graph. `workflow.json` has no such check. The mark is
no signature, and it says nothing about files from other programs.

The `.cwl-bundle.json` of an older BioNodulo still opens.

## Files from other programs

A simple Snakefile, `main.nf` or `.ga` file gives a draft of `generic_command` steps, with a
warning. Look at every tool and input and map them before you run it. CWL from elsewhere is
read when it is written as JSON, with its tools beside it: a JSON file that maps
`workflow.cwl` and each `tools/<name>.cwl` to its text. CWL from elsewhere in YAML is
refused, and so is what has no counterpart, such as scatter or conditions.

## Known limits

- An export is made without looking at a file it names. The files listed for you are those
  that the workflow names; the README says which settings may name more.
- What a step writes outside its own folder does not reach the next one: an index that a
  step of your own puts beside its input, for example.
- An index beside one of your files (`reads.bam.bai`) is found when the step says that it
  looks for one. In Galaxy choose a `.tar` file that holds both.
- A tool step downloads with curl. BioNodulo refuses an address inside your own network,
  also behind a name or a redirect. An export leaves a download to the engine when the address
  itself shows that, such as `localhost` or `10.0.0.5`; what a name or a redirect leads to
  is not checked in a tool step.
- A Sub-Workflow step needs the other workflow as a file, and that file's own data is not
  brought.
- Cache Control and Memoize keep nothing from one run of the pipeline to the next.
- A command that is named with a number of threads starts as many, also when the program
  that runs the pipeline allows fewer.
- Tools that no conda package brings, and steps that run on Linux only, stay what they are.
  The README names them.
- **Galaxy:** a public server such as usegalaxy.org cannot run the export, because only
  administrators add tools. A version range or another conda channel cannot be told to
  Galaxy; the README lists what is lost.
- **CWL:** cwltool installs tools with conda only behind an option that it calls a beta. A
  version range is left out there too.

## How it is checked

`tests/converter` exports every template to all four formats and runs the steps of small
workflows one by one, in empty folders, against a run of the engine. The programs
themselves are not part of the test suite. `scripts/roundtrip_fidelity.py` scores the way
there and back for every template.

See the [Snakemake documentation](https://snakemake.readthedocs.io/), the [Nextflow
process reference](https://www.nextflow.io/docs/latest/process.html), the [CWL v1.2
specification](https://www.commonwl.org/v1.2/) and [planemo](https://planemo.readthedocs.io/)
for the formats.
