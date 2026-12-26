# CWL tools and the bio.tools catalogue

This part is experimental. Apart from the bio.tools reference toolbox, nothing here
is on in the desktop app or the cloud unless somebody sets the environment
variables below, and nothing that ships sets them.

It lets the app take the description of a tool, written in the Common Workflow
Language (CWL), and offer it as a step, without a Python file for each tool. For a
step written by hand see [Writing a step](node-authoring.md).

| Profile | What runs | What it needs | Code |
| --- | --- | --- | --- |
| bio.tools reference toolbox | Nothing. Every run is refused | Nothing, it is part of the app | `bionodulo/nodes/registry_catalog.py` |
| Native CWL | A small part of CWL v1.2, on Linux | A locked environment that you bring | `nodes/contract/cwl.py`, `nodes/declarative_cwl.py` |
| CWL reference engine | `CommandLineTool` of v1.0 to v1.2 through cwltool, on Linux | cwltool, micromamba and a pinned repository of CWL files | `nodes/contract/cwl_reference.py`, `nodes/cwl_reference_runtime.py` |
| OCI reference | The same in a container that is named by its digest | A file that describes the container runtime | `nodes/contract/cwl_oci.py`, `nodes/cwl_oci_runtime.py` |

## The bio.tools reference toolbox

The app holds one definition for every record of a bio.tools snapshot. The editor
finds them, puts them on the canvas with the mark **Reference only** and saves them
in a workflow. They cannot run: a bio.tools record describes software, and has no
command, no exact version and no test. EDAM terms are kept as notes and never
become ports.

- Their ids have the form `biotools_` with 32 hexadecimal digits, which no other
  step may use. `registry_execution_blockers` refuses them, also inside a
  subgraph; Validate, the check of missing tools and the engine ask it. The website
  refuses the same ids.
- The counts and the date of the snapshot stand in
  [its manifest](../reports/registry-toolbox/snapshot-manifest.json).
- The packed database is unpacked once, into `bionodulo-biotools` below
  `BIONODULO_CACHE_DIR` or the temporary folder, and used again. When that folder
  is not private to you, Windows uses `%LOCALAPPDATA%`, and other systems a folder
  for this process alone (`_expansion_dir`).

### Make the toolbox again

```sh
python -m scripts.sync_biotools_registry --output-dir <snapshot> --workers 2
python -m bionodulo.nodes.generate_registry generate --snapshot <snapshot>/registry.jsonl --manifest <snapshot>/manifest.json
python -m scripts.verify_registry_toolbox --snapshot <snapshot>/registry.jsonl --manifest <snapshot>/manifest.json --report reports/registry-toolbox/coverage.json
python -m scripts.verify_registry_toolbox --api <address of your running app> --report reports/registry-toolbox/api-coverage.json
```

`generate` checks the digest, the count and the names before it replaces the
catalogue, and the same input gives the same file. The [script
map](../scripts/README.md) describes the scripts, and
[SYNC.md](../reports/biotools_registry/SYNC.md) the snapshot.

## Import one tool: the native profile

You need an environment that is already locked, as an `EnvironmentSpec` in JSON,
with the exact versions and fingerprints of its programs. The importer does not
install it.

```sh
python -m bionodulo.nodes.import_cwl tool.cwl \
  --environment environment.json \
  --node-id imported_tool --tool-id upstream_package --tool-version 1.2.3 \
  --source-uri https://example.org/pinned-revision/tool.cwl \
  --output catalog.json
```

`--append` adds another tool to the same catalogue. Then set the first three
variables [below](#environment-variables) and start the app again.

**What it takes:** a `CommandLineTool` of v1.2; inputs of type File, string, int,
float and boolean, optional or with a default; a literal command and literal
arguments, each at a position of its own; and exactly one required output, a file
at a fixed relative path, or what the tool prints, up to 1 MiB of it.

**What it refuses, by name:** expressions and JavaScript, requirements and hints,
arrays and records, folders, secondary files, a default for a File, patterns and
optional outputs, two bindings at one position, and `separate: false`.

A run checks the version and the fingerprint of the program, copies the inputs, and
starts in a new folder each time. The workspace has to lie on a Linux file system: a
Windows drive under `/mnt` in WSL cannot take what a tool prints, because the
collector needs `O_TMPFILE`.

## Make steps from a repository of CWL tools

```sh
python -m bionodulo.nodes.generate_registry \
  --repository <checkout> --revision <40 digits> \
  --source-url https://github.com/OWNER/REPOSITORY \
  --snapshot <snapshot>/registry.jsonl --manifest <snapshot>/manifest.json \
  --output <generated>
```

This only reads the CWL files and writes `coverage.json`, with a reason for each one
that cannot be used. The revision is the commit that is checked out, all 40 digits,
and no tracked file may differ from it. On Windows, check out with
`core.autocrlf=false`. Then make the steps:

| Options | What they do |
| --- | --- |
| `--realize --prefix-root <folder> --micromamba <file> --cwltool <file>` | Installs the exact packages the CWL files ask for, and writes `catalog.json` and `prefixes.json` |
| `--limit N` | Takes N tools, one after the other from each bio.tools entry. 0, the default, takes all |
| `--receipts-from <generated>` | Uses the environments of an earlier run again, after it has checked them |
| `--no-install` | With `--realize`, `--prefix-root`, `--cwltool` and `--receipts-from`: makes the catalogue again and installs nothing |
| `--recover-incomplete` | With `--realize` and `--micromamba`: checks environments that an interrupted run left, and keeps those that pass |

A CWL file gets its bio.tools identity only from a `SoftwareRequirement` that names
the entry and one exact version. A similar name is never enough. `coreutils==9.5` is
added to each environment, and a file that asks for another version of it is refused.

**What it takes:** scalars, choices, lists, files and folders, with records and
mixed types as JSON. Outputs are files, folders, lists of them, and text, numbers and
yes or no, which are written as JSON files. A record as an output is refused. Of the
requirements it takes `InlineJavascriptRequirement`, `InitialWorkDirRequirement`,
`EnvVarRequirement`, `ShellCommandRequirement` and `SoftwareRequirement`. Any other
is refused, and as a mere hint it is recorded as not fulfilled.

A run copies its inputs, works in a folder of its own and publishes the declared
outputs from there. cwltool runs with `--no-container`.

## CWL File Input

The step **CWL File Input** is for a CWL tool that asks for the `format` of a file. It
copies the file into the run and hands on a CWL `File` object. `format_uri` is an
absolute address without a password, such as
`http://edamontology.org/format_1929`. It is what you declare: the app neither
guesses it from the name nor checks the content. `secondary_files` is a JSON list of
at most 256 objects, each with `"class": "File"` and one `location` or `path`, and
`basename` and `format` if you like. The step **Input File** hands on a path only.

## Containers

The OCI profile runs only with a catalogue and a runtime file of its own. The
resolver takes public registries over HTTPS, connects to them directly and not
through a proxy, and refuses an address inside your network
(`bionodulo/nodes/generation/oci.py`). What was measured stands in the
[report](../reports/oci-reference/README.md).

## Other commands

| Command | What it does |
| --- | --- |
| `python -m bionodulo.nodes.generate_registry acquire-links` | Fetches the CWL files that the records of a snapshot link to |
| `python -m bionodulo.nodes.generate_registry audit <catalog.json> <folder>` | Checks each document of a catalogue with cwltool and asks for its runtime |
| `python -m bionodulo.nodes.discover_registry` | Lists what each record links to; with `--iuc-repository` and `--iuc-revision` the Galaxy wrappers too |
| `python -m bionodulo.nodes.generation.oci_audit` | The container audit |

`--help` lists the options of each. A wrapper that was found is not a step: nothing
in the app runs Galaxy wrappers.

## Environment variables

| Variable | Meaning |
| --- | --- |
| `BIONODULO_DECLARATIVE_CATALOG` | The catalogue, read once at the start. At most 32 MiB and 10,000 entries. An entry that is not valid, or that has the id of another step, stops the start |
| `BIONODULO_ALLOW_UNVERIFIED_CWL=1` | Has to be set for any imported step. Without it the app does not start with a catalogue |
| `BIONODULO_CWL_ENVIRONMENTS` | JSON that maps the id of each environment to its absolute folder, at most 64 KiB. The generator writes it to `prefixes.json` |
| `BIONODULO_CWLTOOL` | Absolute path of cwltool, not a link |
| `BIONODULO_CWL_NODEJS` | Absolute path of Node.js, only for tools with JavaScript |
| `BIONODULO_CWLTOOL_SHA256`, `BIONODULO_CWL_NODEJS_SHA256`, `BIONODULO_CWL_SHELL_SHA256` | Optional: the digest that program must have, as `sha256:...` |
| `BIONODULO_OCI_RUNTIME_CONFIG` | Absolute path of the runtime file for containers, at most 16 KiB |
| `BIONODULO_REGISTRY_CATALOG` | Another bio.tools catalogue |

The tests with real tools are off unless their own variables are set. The docstring
of each names them, for example `tests/test_universal_cwl_end_to_end.py`.

## Limits

- An imported step is marked experimental and not verified. That it ran says nothing
  about the science.
- Imported steps run every time. Their results are never taken from the store.
- None of this is a sandbox. A tool runs with your rights.
- The check of missing tools looks at the CWL runtime by itself. A workflow of
  imported steps can be ready to run (`execution_ready`) while the Pixi environment
  is not installed (`env_ready`).
