# Writing a step

This guide is for people who add or change a step that ships with BioNodulo. If
you write a step for yourself, start with [Custom steps](custom-nodes.md); most
of what stands here holds for it too.

In the code a step is called a node. Each rule names the place in the code that
decides it, or the test that holds it. The reasons are in the architecture pages on
[steps](architecture/steps.md), [stored results](architecture/result-cache.md) and
[environments](architecture/environments.md).

Two sections are only for some steps: [steps that hand on a
table](#steps-that-hand-on-a-table), and [generated, withdrawn and broken
steps](#generated-withdrawn-and-broken-steps).

## What a step is

A step is one class in one file:
`bionodulo/nodes/builtin/<family>_family/<step>.py`. Code that the steps of a
family share stands in its `adapter.py`. A second step in the same file fails
`tests/test_node_index.py`.

- `CommandNode` (`bionodulo/nodes/command_node.py`) starts a program.
  `BaseNode` (`bionodulo/nodes/base.py`) runs Python inside the app.
- `NODE_ID` never changes and is never given to another step, because saved
  workflows name steps by it. Add a new id, in sorted order, to `later_ids` in
  `tests/fixtures/node_id_baseline.json`.
- Give `DISPLAY_NAME`, a `CATEGORY` that exists, `DESCRIPTION`,
  `SEARCH_ALIASES` and `DOCUMENTATION_URL`.
- Give `CITATION_DOIS`, `CITATION_URLS` and `CITATION_TEXT`, and check that the
  DOI belongs to this tool. The export of references groups steps by their first
  DOI (`collect_references` in `bionodulo/converter/references.py`).
- `KNOWLEDGE` is optional and feeds the [Tool Atlas](tool-atlas.md).
- `INLINE_PREVIEW = True` shows the result on the step itself
  (`bionodulo/nodes/node_info.py`).
- A bypassed step hands on what comes in on its main path
  (`bypass_assignment` in `bionodulo/workflow/ui_nodes.py`). Where that rule
  passes the wrong data on, set `BYPASS = {"output": "input"}`.
- A step is skipped when a link into it brings nothing. A report that takes several
  results sets `MADE_FROM_WHAT_ARRIVED = True`: it runs on what came, and has to name
  what `context.missing_results` lists
  ([a link that carries nothing](architecture/engine.md#a-link-that-carries-nothing)).

Good steps to copy from: `samtools_family/sort.py`, which builds its arguments,
and `seqtk_family/subseq.py`, whose tool prints its result.

## Inputs

`INPUT_TYPES()` returns the sections `required`, `optional` and `hidden`. Each
entry is `name: (type, options)`. A tuple of types, `("SAM", "BAM")`, is a port
that takes any of them. The options the editor reads are listed in `InputSpec`
in `web/src/types.ts`.

**Files.** An input for a file or a folder has a file or folder type. A file that is
named in a text field is neither sent along with a cloud run nor seen by the key of
the stored result, unless the step [declares it](#files-that-no-input-is-the-path-of).
Every type counts as a place except the plain ones, `STRING`,
`INT`, `FLOAT`, `BOOLEAN`, their lists, `TEXT`, `CONTEXT` and `LOOP_STATE`, and
those that take anything, `ANY`, `*` and `LIST` (`_PLAIN_TYPES` and `_ANY_KIND`
in `bionodulo/execution/engine/inputs.py`).

In a step of the category `input` nothing stands before the step, so such an input
is a port and a field at once: a path or an address is typed there, chosen with
Browse or dropped from the Files panel, and a link wins over it. An input with
`LIST` in its type takes one path on each line and gets a list. The category and
the type decide this, also in a custom step (`_brings_in` in
`bionodulo/nodes/node_info.py`).

**Missing values.**

- A required input without a value stops the step before it starts. Only one of
  type `ANY` may be empty (`inputs_without_a_value` in the same file). An input
  the step can do without is optional.
- Give a required number or choice a default only when it is right for everybody.
  Without one the editor leaves the field open and the workflow check names it
  (`defaultsFor` in `web/src/utils.ts`).
- `"may_be_empty": True` says that the step accepts an empty text in a required text
  field, because it means something, another field stands in for it or a setting makes
  it unused. Without it an empty field says "Required" and Issues names it before
  the run, also when the default is `""`. Put the input into `MAY_BE_EMPTY` in
  `tests/test_texts_that_may_be_empty.py`.
- An empty number field reaches the step as its default, or not at all when it
  has none and is optional (`without_empty_numbers` in `inputs.py`). Read it with
  `inputs.get(...)`, and leave the option out of the command when it is empty.
- A slider needs a number as `default`, `min` and `max`. Otherwise the editor
  shows a number field (`web/src/components/canvas/ParamControl.tsx`).

**Several values.** With `"multiple": True` the step gets a list, or the value alone
when there is one. A `STRING`, `INT` or `FLOAT` input with `multiple` and without
`options` is a box with one value on each line (`takesLines` in `web/src/utils/nodeLayout.ts`). `STRING_LIST`
and `FLOAT_LIST` without `options` give a connection point and no field.

**Choices.**

- The `options` of an `INT` or `FLOAT` are numbers, not texts.
- `option_labels = {"5": "Escherichia coli"}` names a choice whose stored value
  says nothing to a person.
- `options_when = {"reference_type": ["keywords"]}` says that the choices hold
  only while the named input has one of these values. In any other case the field
  takes text (`takesFreeText` in `web/src/utils/nodeInputVisibility.ts`).
- Where another choice gives a wrong result without an error, such as a strand, a
  genetic code or a quality encoding, every choice has a name, and the
  description says how to find the right one. Put the input into `DECIDING` in
  `tests/test_choices_that_decide_have_names.py`. Names that several steps use
  stand in `bionodulo/nodes/builtin/_choice_names.py`.

**Names that are taken.** No input a person sets is called `context` or
`output_dir`, because the engine hands `run()` its own values under these names
(`RUN_PLUMBING` in `bionodulo/execution/engine/node_policy.py`). A hidden
`context` is fine. When the tool has an option of that name, give the input
another one and map it back in the command, as
`emboss_family/emboss_sirna.py` does.

**Threads.**

- The engine raises an input named `threads` to the cores of the machine, but not
  above the `max` it declares (`auto_scale_threads` in `node_policy.py`). So set
  `max` to what the tool takes. Hand the value on as a number, never as a shell
  variable.
- A tool whose result depends on the number of threads runs with one and has no
  `threads` input (`long_read_family/chopper_filter.py`).
- `samtools sort` takes its memory for each thread, so it gets its threads from
  `sort_threads` in `bionodulo/nodes/builtin/_samtools_sort.py`.

**Changing a step that exists.** An input is never dropped and never gets another
type, and outputs keep their order and their names. When a tool ignores a value,
the input stays and its description says that it does nothing, and why. When the
tool refuses a value, `VALIDATE_INPUTS` refuses it and says what to use instead.

**Inputs that name other steps.** When steps are copied, grouped, unpacked or
opened from a template, they can get other ids. The editor follows two settings
that name steps: `only_retry_specific_nodes` of Retry, and `value` of Filter Rows
when its column is `subgraph`. A new one has to be added to
`web/src/utils/stepIds.ts`, in `LISTS_STEPS` for ids or `renameFolders` for
folders of a run, with a case in `stepIds.test.ts`. Otherwise the setting names a
step that is no longer there.

**Special files.** A step with a GFA input asks `bionodulo/nodes/graph_files.py`
whether the file is packed. The first bytes decide, not the name. List the step
in `tests/test_packed_graph_input.py`. A sample name that is taken from a file
name needs a field of its own, and repeated names are refused, because the step
before may give every sample the same file name.

## An input that gets another name

A step has one field for one thing. With two, the one people use and an older
one for saved workflows, it cannot tell a default a person chose from one nobody
touched. So an input that gets another name leaves `INPUT_TYPES`, and the class
says what it was called:

```python
OLDER_INPUTS = {"strandness": OlderInput("strand_specificity", ("STRING", {"default": "0"}))}
```

- The second argument is the declaration the input had. Its type and its default
  are part of the key of stored results: change neither.
- `words={"hap": "hap_sample"}` gives values that are written otherwise today.
- `always=True` is for a field whose value counted also over another one in
  today's input. Do not use it for anything new.

Read only today's name in the step. The engine moves an older value there after
the key of the stored result is made, and the editor does so when it opens a
workflow. Both follow the rule in `bionodulo/core/older_inputs.py`, with one set
of cases in `tests/fixtures/older_inputs.json`. Where a workflow holds two
different values, today's counts unless it is empty or at its default. The
workflow check, the log of the step and the editor say which one it was.

A class whose older name is still an input, or leads to one that does not exist,
is refused when it is registered (`refuse_unusable_names`). Add the name to
`tests/test_one_field_for_one_thing.py`. That file also looks through the library
for two inputs that do the same.

## Outputs

**The folder rule.** `PLAN_OUTPUTS(inputs, output_dir)` gets the folder of the
step, but `{output}` in the command is `<that folder>/<NODE_ID>`. So a planned
file is `Path(output_dir) / cls.NODE_ID / "name.ext"`, and the command writes
`{output}/name.ext`. When the two differ, the step ends with "Command completed
but did not create expected output(s)" (`CommandNode.run`).

- Without a `PLAN_OUTPUTS` of its own, each output is one file, named after the
  output with the ending of its type (`bionodulo/nodes/types.py`). A type that is
  not listed there, `FILE` too, gets `.out`.
- A `PLAN_OUTPUTS` of your own makes the step's folder `NODE_ID` and none below
  it. Many tools stop at a folder that is there already
  (`tests/test_node_library_rules.py`, rule 6).
- Plan only the files that the chosen settings make. An output that is not made
  is absent, never an empty file. The description says in which modes it is
  missing.
- As soon as a setting decides which files are written, say which file is which
  output: with the table `OUTPUT_NAME_BY_BASENAME`, or with a class method
  `MAP_PLANNED_OUTPUTS(planned_paths)`. The run, the dry run, Validate and the
  CWL runner all read it through `outputs_by_name`
  (`bionodulo/nodes/planned_outputs.py`), so no `run()` has to repeat it. Examples:
  `samtools_family/fastx.py` and `image_analysis_family/biapy.py`.

## The command

`COMMAND` is a list with one argument in each entry. When the arguments depend on
the inputs, a class method `render_command(cls, inputs)` returns the list.

- `{inputs.x}`, `{params.x}` and `{x}` mean the same. Only declared inputs and
  `{output}` are filled in. An entry that is nothing but a placeholder gives one
  argument for each value, and none when the input is not set. A placeholder
  inside a longer entry needs exactly one value (`CommandNode.render_command`).
- **A tool that prints its result needs no shell.** `STDOUT_OUTPUT_INDEX = 0`
  writes what it prints to the first planned file.
- `|`, `>` and `&&` need `SHELL = True`, each in an entry of its own. Without it
  they reach the program as text.
- Values are marked and always quoted, also one that is exactly `|` or `;`
  (`ValueText`). Never put a value inside double quotes or a here-document
  yourself.
- Shell text is written for a POSIX shell. On Windows it runs in Git Bash. A step
  that hands shell text of its own to `run_command` marks it with
  `PosixShellText` (`bionodulo/execution/posix_shell.py`), and marks it last: every
  operation on the text gives a plain `str` again, and that goes to `cmd.exe`.
- Do not end a command line with `|| true`. It hides every error of the line.
- `RUN_IN_NODE_OUTPUT_DIR = True` is for a tool that writes into the folder it is
  started in. `ENV_VARS` adds environment variables.
- On Python 3.11 `path.with_name(value)`, `path.match(value)` and
  `path.glob(value)` fail with the bare value of an input. Make a text of your own
  first: `path.with_name(f"{value}.gz")`. `Path(value)` works.

## The hooks, in the order they run

These are class methods of a `CommandNode`, and `CommandNode.run` calls them. Do not
override `run` for what one of them does.

| | Hook | What it is for | Runs in |
| --- | --- | --- | --- |
| 1 | `VALIDATE_INPUTS(inputs)` | Values that cannot work. Returns `True`, or one sentence that names the input and what to do. The workflow check asks it too, so it reads no file | event loop |
| 2 | `PLAN_OUTPUTS(inputs, output_dir)` | The files the step will make | event loop |
| 3 | `CHECK_FILES(inputs)` | A look into an input file, for a column or a sample. Raises `ValueError` | worker thread |
| 4 | `PREPARE_EXECUTION(inputs, outputs)` | Writes a script or an option file, and may change `inputs`. Reads no large file | event loop |
| 5 | `render_command(inputs)` | The command. It can be called up to three times and gives the same answer each time | event loop |
| 6 | the program | | |
| 7 | `REQUIRED_OUTPUT_PATHS(inputs, outputs)` | Which planned files must be there. By default all | worker thread, when overridden |
| 8 | `VERIFY_OUTPUTS(inputs, outputs)` | Whether a file that is there is also right. Raises when it is not | worker thread, when overridden |

A hook that runs in a worker thread must not touch the event loop.

### The step in an exported pipeline

An export to another pipeline language writes a step with its own command when a shell
can do all that the step does. The export plays the hooks with files that only stand for
the real ones and watches what the step asks
(`bionodulo/converter/real_command.py`). These things go along:

- a question whether an input or a result is there, is a folder, can be read or holds
  anything. The pipeline asks it again, and stops where the answer is another one;
- a file that `PREPARE_EXECUTION` links or copies into the step's folder, and a text
  that it writes there from the inputs alone;
- `packing_of` and `require_whole` of `bionodulo/nodes/packed_files.py`;
- a command that changes its folder or asks for full paths.

Every other step is run by BioNodulo: one that reads a file before its tool starts,
makes another command out of what it finds there, looks at the time, the computer or the
environment, or has a `run` of its own. What a class can say about itself so that it is
not taken for one of these, each next to the code it speaks of:

| Say | Of |
| --- | --- |
| `@only_runs_its_command` (`bionodulo/nodes/command_node.py`) | A `run` that calls `super().run` once, changes no input, and only names the outputs or writes into the log |
| `@left_out_in_a_shell(answer)` (`bionodulo/nodes/in_shell.py`) | A check that reads a file only to say sooner what the tool stumbles over. Ask first whether the file is there and holds anything: this stays a check of the pipeline |
| `FILES_IN_OUTPUTS(inputs)` | The names of the files in a folder that the tool makes, such as an index. `VERIFY_OUTPUTS` refuses the folder without one of them |
| `OUTPUTS_BEFORE_THE_RUN(inputs, step_dir)` | What a `run` of its own hands on, when the inputs alone tell it. A tool behind the step can then keep its command |
| `IN_A_SHELL(inputs, step_dir)` | What a step without a tool does, as commands of a shell: the input steps, a gate that stops the run, a value |

In doubt say nothing: a pipeline that calls BioNodulo is right, and one with another
result is not. `tests/converter/test_real_command.py` holds what these say against what
the code does.

Between two steps goes the folder that the step before has made, and nothing else.
A file that a tool writes beside its input, such as an index, does not reach the
next step: write it into the step's own folder and hand it on. The same holds for a
path in a `STRING` input, which no export knows for a file: declare a file type.

## A step in Python

A `BaseNode` has `async def run(self, **kwargs)`. `kwargs` holds the inputs and
`context`. It returns a tuple in the order of `RETURN_NAMES`, or
`{"outputs": {...}}`. `None` is an error (`normalize_result` in
`bionodulo/execution/engine/node_runner.py`).

- **The engine does not ask `VALIDATE_INPUTS` of such a step.** Its `run` asks it
  first, as in `long_read_family/pod5_subset.py`.
- Without an `await` the body runs in a worker thread. With one it runs on the
  event loop, and long work goes through `asyncio.to_thread` (`execute_node` in the
  same file). [Custom steps](custom-nodes.md#stop) says what Stop does to it.
- Files go to `context.node_dir / self.NODE_ID`.
- Let errors through. An error that is caught and returned as a value gives a
  green step with a wrong result.
- `await context.run_command(...)` starts a program in the environment of the
  workflow. Let `EnvironmentMissingError` (`bionodulo/execution/errors.py`) pass:
  the engine does not try such a step again, but it would after an error of your
  own.
- A library that `run()` imports has to be in the desktop app and in the cloud
  worker (`tests/test_shipped_installs.py`).
- A library from the environment of the workflow cannot be imported in `run()`.
  Start a small program with `python_code_start(code)` through the context, as
  `pod5_subset.py` does. Run that program once in the installed environment. The
  package from PyPI proves nothing: a release from bioconda can behave
  differently.
- A step that runs another workflow as a run of its own hands it
  `emit=emit_from_own_run(context)` (`bionodulo/execution/engine/subgraph.py`) and
  `_started_by=context`.

## Where a step reads and writes

- A step writes only below its own folder. Take the folder the engine gives you
  and do not build one from the id of the step: a repeated step can work in
  `<id>-run2`. The folder of another step stands under `folder` in
  `run_metadata.json`; without that entry it is the id.
- No tool may write into the output folder of the step before it, for example an
  index beside its input. That changes the stored result of that step, and it
  runs again in the next run (`why_not_whole` in `bionodulo/execution/cache.py`).
- A place that the workflow names is a relative name inside the folder of the
  step. `bionodulo/core/paths.py` has one function for each kind:
  `step_path_refusal` and `step_path` for a file or folder, `file_name_refusal`
  for a part of a file name, `label_refusal` for a name with spaces,
  `extension_refusal`, and `scratch_place_refusal` for a tool's temporary files.
  Those that end in `_refusal` return the sentence for `VALIDATE_INPUTS`. Add the
  step to `tests/test_node_write_confinement.py`.
- A step may return a file it did not make. The run shows it and leaves it alone.
- An address that the workflow names goes through `assert_safe_url`
  (`bionodulo/core/netguard.py`) before the request and before each redirect. On
  the event loop use `assert_safe_url_async`.
- A step that was cut off because its cloud machine was taken away starts in an
  empty folder on the next one. When the command makes the tool go on from the
  files it left, set `GOES_ON_FROM_OWN_FILES = True`, and the folder stays as it
  was (`_was_cut_off` in `bionodulo/execution/engine/node_runner.py`). Do not set
  it for a tool that refuses a folder it finds, or that takes a half-written file
  for a finished one.

### Files that no input is the path of

A stored result is used again as long as every file the step read is unchanged.
The engine knows the files whose path is the value of a file input. A step that
reads any other file declares it, or a changed file gives the old result
(`bionodulo/core/files_read.py`):

- `FILES_IN_TEXT = {"values": "path:column"}` is for an input that holds a path
  inside a longer text. The second word is the shape of the text, one of
  `TEXT_SHAPES`; an unknown one is refused when the step is registered. The check
  before a cloud run names a file in such a text too, except in the shape `words`.
- `FILES_BESIDE = {"bam": ALIGNMENT_INDEX}` is for files the tool looks for next
  to an input. Leave out an index that the tool makes itself when it is missing.
- `OTHER_FILES_READ(inputs)`, a class method, gives the files that a sheet or a
  settings file names. `listed_in` reads them.

A relative path in a file input or in such a text is looked for in the workspace.
Every shipped step with a declaration has a case in
`tests/execution/test_files_named_in_text.py`.

### Packed files that break off

bwa, minimap2, kallisto and others take the place where an interrupted download
breaks off for its end and leave with exit code 0. The engine looks for that before
every step, so a step does not have to: each file from outside the run that a step is
given is read to its end once when it is packed with gzip, bzip2 or xz, and one that
breaks off stops the step
([how it works](architecture/result-cache.md#packed-files-that-break-off)).

- The files are those of the section above, so a declaration there counts here too.
  A file that a step before made is not read, and zstd is left to the program.
- `FILES_ONLY_NAMED = ("watch_path",)` is for inputs whose file the step only names,
  watches or hands on and never opens. It is not read: Wait For may wait until a
  transfer has ended.
- A step that brings files into the workflow itself calls `require_whole`
  (`bionodulo/nodes/packed_files.py`), as the input steps do.
- A step that downloads with `urllib` reads the answer through `pieces`
  (`bionodulo/core/downloads.py`). A connection that ends early is no error to
  `urllib`, and a plain table then looks whole. httpx raises by itself, and so does
  curl when its exit code is looked at (`--fail`, and `pipefail` in a pipe). Show it
  with a server that breaks off, as `tests/test_downloads_are_whole.py` does
  ([how it works](architecture/result-cache.md#downloads-that-break-off)).

## Helper scripts and code

Steps of one workflow can write into the workspace, and a workflow can come from
somebody else. So three rules hold, with functions in `bionodulo/core/paths.py`:

1. A helper script, folder or jar is started from an absolute path outside the
   workspace and the folders of runs: `helper_script`, `helper_folder`. A program
   that the tool's own package installs goes through `helper_command`. Never start
   one by its bare name (`tests/test_node_helper_locations.py`).
2. A value never becomes program text. Hand it over as an argument, a file or an
   environment variable. For R there are `r_string_literal`, `r_number_literal`,
   `r_name_problem` and `model_formula_problem` in `bionodulo/core/r_formula.py`
   (`tests/test_node_value_injection.py`).
3. A step loads no code from the folder it works in. Start `python -c` with
   `python_code_start` and `python -m` with `python_module_start`. A script the
   step writes lies in a folder of its own, from `new_script_folder`
   (`tests/test_node_working_folder_code.py`).

## Passwords

- Name the input so that the app knows it: `api_key`, `db_password`, `token`. The
  name alone decides (`bionodulo/contract/secret_keys.py`). Under any other name
  the value stands in logs and in the pictures of a run, and the assistant reads
  it.
- An input with such a name that holds an ordinary value, like a column called
  `key`, gets an entry in `ORDINARY_VALUES_UNDER_SECRET_NAMES`
  (`bionodulo/workflow/workflow_file.py`).
- The editor hides what is typed when the name says so. `"password": True` hides
  an input with another name, and `"password": False` shows one whose name only
  reads like a secret. This changes only what the editor shows
  (`_node_input_spec` in `bionodulo/nodes/node_info.py`).
- Read the value with `resolve_secret_value(kwargs.get("api_key"), context,
  "my_service_api_key")` (`bionodulo/core/credentials.py`). It takes a typed value,
  a reference `credential://name`, or a key the app keeps. Say in the description
  that `credential://name` works, because a typed password is saved with the
  workflow.
- When the step also names the address (`base_url`, `db_host`), a key the app keeps
  goes only to the service's own address or a configured one. Decide it with
  `bionodulo/core/key_addresses.py`, stop with `needs_own_key` otherwise, and add the
  step to the table in
  [where a key may go](architecture/secrets.md#where-a-key-may-go)
  (`tests/test_keys_and_foreign_workflows.py`). A header that holds a key goes into
  `key_headers` of `APIHttpClient`, so that it does not follow a redirect.
- Give it to a program in an environment variable or a file, not as an argument.
  Other users of the computer can read arguments. The program does not get the
  credentials of the server itself, so put what it needs into `env`.
- The engine masks the error a step stops with. An error the step logs or hands on
  itself goes through `context.hide_credentials`.

## Packages and environments

A step names the conda packages it needs in `REQUIRED_CONDA_PACKAGES`, by their
names in conda-forge or bioconda, with its tool first. `REQUIRED_EXECUTABLES`
names the programs it starts. A program that `EXECUTABLE_TO_CONDA_PACKAGE`
(`bionodulo/environments/constants.py`) lists adds its package. Any other is taken
to come with a package the step names. Only for a step that names no package does
it count as the package of its own name.

`REQUIRED_R_PACKAGES` names R packages as R does. Only the names in
`R_PACKAGE_TO_CONDA_PACKAGE` add their conda package. Any other has to stand in
`REQUIRED_CONDA_PACKAGES` too, as `r-<name>` or `bioconductor-<name>`. Until it
does, the app reports it as missing, before and after the installation. What
comes with R itself is never reported (`brings_r_package`).

### The version of the tool

The step names a version in `PACKAGE_CONSTRAINTS`, `PACKAGE_CONSTRAINT`,
`CONDA_PACKAGE_CONSTRAINTS`, `BIOCONDA_CONSTRAINT` or
`ENVIRONMENT["package_constraints"]`, as `samtools==1.23.1` (`named_versions` in
`bionodulo/environments/plan.py`).

The version a shipped step names installs nothing by itself. It only picks one:

- The library shares one version of each package, in `PACKAGE_MIN_VERSIONS`
  (`constants.py`). Helpers keep it, unless the environment the step runs in pins
  another one.
- Where the first package, the tool, has another version, the step runs in a named
  Pixi environment inside the same workflow bundle. These are listed in
  `TOOL_ENVIRONMENT_VERSIONS` (`bionodulo/environments/tool_versions.py`). So two
  steps of a workflow can use two releases of one tool.
- A step that names its environment itself, with
  `ENVIRONMENT = {"type": "pixi", "name": ...}`, has its versions in
  `CLASS_NAMED_ENVIRONMENT_VERSIONS` (`constants.py`).
- A version in none of these tables changes nothing.
  `tests/environments/test_node_versions.py` names such a step.

`VERSION` is the version of the step. For hundreds of steps it is the number of
the Galaxy wrapper they were written from. It counts for the environment only
when the step names no version for any package (`node_environment_name`).

To give a step another release of its tool:

1. Name that version in one of the fields above.
2. Run `tests/environments/test_node_versions.py`. It says which step and which
   package did not get the version, and what to do.
3. If the answer is a new environment, add one line to
   `TOOL_ENVIRONMENT_VERSIONS`: the tool first, then any helper that needs a
   version of its own, with the reason above it. Then run
   `python scripts/check_node_environments.py --write-names`.

### Tools that stand apart

Some tools cannot be installed beside samtools and bcftools, which nearly every
workflow has in its common environment. VEP and Prokka are two of them. They run
in a named environment with the shared version, listed in
`TOOLS_APART_FROM_SAMTOOLS`. The solver decides who belongs there.
`tests/environments/test_tools_beside_samtools.py` holds the list to the recorded
answers and says when a step needs a line or no longer needs it. BLAST Search
stands apart from QUAST for the same reason (`TOOLS_APART_FROM_QUAST`).

A step in a named environment finds only the programs of its own packages, not
those another step brought. Name the package of every program the command calls.

### Tools written in Python

The solver cannot see what a Python tool imports. That it accepts a set of
packages does not prove that the tool starts.

- Python 3.12 dropped `distutils`, and only setuptools still has it.
  `pkg_resources` comes with setuptools below 81. A step whose tool imports one of
  them when it starts names `setuptools` in `REQUIRED_CONDA_PACKAGES`, as QUAST
  does. The shared version has both modules. A tool on a Python too old for that
  version pins `"setuptools": "<81"` in its environment.
  `tests/environments/test_python_tools_find_setuptools.py` holds the steps to
  what each tool imports, and lists the tools whose own package sees to it.
- A library can drop a part as well. Biopython dropped `Bio.Align.Applications` in
  1.86 and `Bio.Seq.UnknownSeq` in 1.81. The weekly check does not notice that.
  Pin the library in `tool_versions.py`, as `hybpiper`, `panaroo`, `blastxml` and
  `exonerate` do.
- Start a new Python tool once for real, with `--version` or `--help`, in the
  solved environment.

### What the solver is asked

`python scripts/check_node_environments.py` asks three things: whether every step
gets its packages, whether every named environment can be installed with all of
its steps, and whether the tools of the common environment stand beside samtools
and bcftools. It also reads the source of a new release of a Python tool and names
a tool whose environment lacks a module it needs. The weekly job
`.github/workflows/audit.yml` runs it.

With `--write-names` it records the answers, and the tests in
`tests/environments/` hold every step to them without a network. The script
installs nothing. It needs the network, and for the source of Python tools the
package `zstandard`.

All of this asks for `linux-64`. An environment without an entry in
`bionodulo/environments/platform_support.py` is offered for `linux-64` only. A Mac
solves such an environment for itself, so a version that has no macOS package
takes the step away there, and the installation names the package.
`python -m scripts.solve_macos_locks --library` shows which steps and templates a
Mac gets.

A step that can run on Linux only, whatever is installed, says why in `LINUX_ONLY`,
as the end of a sentence with "because". Python Code says "its code runs in a
sandbox that a Mac does not have". Windows runs its tools in Linux (WSL2) and the
cloud is Linux, so this concerns a Mac alone. There the packages of such a step are
left out of the workflow's environment, the person is told before the run, and the
engine does not start the step (`tests/test_steps_that_need_linux.py`). A step
whose tool merely has no macOS package needs no such line: the solver finds that
out.

A change that moves the environment of a shipped template needs a new committed
lock in the same change. `make catalog-check` says so.

### A step that asks a web service

A step that fetches something by itself names the service in `ONLINE_SERVICE`, such as
`"NCBI"`. The README of an exported pipeline lists these steps, because the computers of
a cluster often have no internet. An address that a person types into a file input
needs no such line (`tests/converter/test_portable.py`).

### R scripts and downloaded programs

A step that runs a person's own R script has an input for the packages the script
loads, and names that input in `R_PACKAGES_INPUT`. The plan adds what is typed
there (`packages_for_script` in `plan.py`). An empty one changes neither the
environment nor the key of the result. The workflow check refuses a name that can
be no R package. The environment is made for the whole workflow, so a run of a few
steps is refused for such a name in any other step as well.

A program that no channel has is downloaded from its maker. The step says so with
`ENVIRONMENT = {"provisioning": "external_worker_binary", "source": ...,
"version": ..., "platform": ..., "executable_path": ...}`. The SHA-256 of the
archive stands in `PROGRAM_SHA256` (`bionodulo/execution/external_binary.py`).
Without it the program is not used, and a new version needs a new number.

## Results that are stored

The result of a step is used again while its key is the same. The key holds the
values, the files, the packages with a version, and the revision of the step
(`node_cache_key` in `bionodulo/execution/engine/node_policy.py`). A package
without a version counts as any version.

- **A step that gives another result raises `CACHE_VERSION`.** It is a text that
  names every change. Raise it also when the step finds its tool in another way.
  It has to stand on the class the registry serves: one on a base class does
  nothing when the subclass has its own (`tests/test_node_library_rules.py`).
  Every stored result of the step, and of all steps behind it, is lost.
- **When only some inputs gave a wrong result**, let `IS_CHANGED(inputs)` return a
  text for those and `None` for all others. `None` adds nothing to the key.
  `UnpacksTablesNode` in `bionodulo/nodes/table_columns.py` does it for packed
  tables. `tests/support/step_keys.py` helps to test it.
- `IS_CHANGED` is asked about typed and linked values. For a step whose result is
  not stored, a text that names a place in a run is replaced by one fixed word
  first, because that place is another one every time
  (`bionodulo/execution/engine/made_from.py`). `float("nan")` means "always another
  result". When `IS_CHANGED` fails, the step has no stored result. A new class
  with an `IS_CHANGED` of its own needs a row in
  `tests/execution/test_run_again_means_run_again.py`. Where a server can say
  cheaply which version it holds, put that in, as `S3DownloadNode` does.
- **An input that is added later** would move the key of every step that has it.
  When its default is what the tool did before, make it optional and name it in
  `KEYED_WHEN_CHANGED`. It then counts only when it is neither empty nor at its
  default (`without_unchanged_additions` in `node_policy.py`). The command leaves
  the option out in the same cases. Where an empty input and its default mean
  different things, `IS_CHANGED` tells them apart, as for the mitochondrial code of
  SnpEff.
- `EXECUTOR_CACHE_POLICY = "always_run"` is for a step that has to run each time
  (`cache_policy` in `node_policy.py`), such as one that changes something on a
  server. It hands a key on to the steps behind it that says what it was made from.
- A step that keeps an answer of a server or a download itself asks `may_use` before
  it takes it, and says `note_asked` after a new one
  (`bionodulo/nodes/stored_answers.py`). `APIHttpClient` and the input steps do.
  Otherwise it comes back although a person had the step run again.
- A step of that kind which hands an input on unchanged names the output and the
  input in `PASSES_ON`, for example `{"passthrough": "input"}` (`passes_on` in
  `made_from.py`). The key of the input then goes through it, and the step's own
  settings do not make the steps behind it run again.
- A step that runs another workflow as a run of its own sets
  `STARTS_A_RUN = True` (`starts_a_run` in `made_from.py`). Otherwise a change
  before it does not reach the steps in that workflow.

Seven steps share the genome index they build between cloud runs. Such a step has
`reference_cache_id(inputs, tool_version)`, `TOOL_VERSION_COMMAND` and
`TOOL_VERSION_PATTERN`, checks the index in `VERIFY_OUTPUTS`, and gives neutral
versions of files that hold paths in `SHARED_CHANGES`. An input you add to one of
them goes into the id, or is listed as one that does not change the index, in
`tests/execution/test_reference_cache_identity.py`. The rules are in
[Indexes shared between cloud runs](architecture/result-cache.md#indexes-shared-between-cloud-runs).

## Steps that hand on a table

A step that takes a table and gives its rows or columns back changes only what it
was asked to change. The csv module alone does not do that: it forgets quotes, and
written anew the attributes `gene_id "A";` of a GTF file become
`"gene_id ""A"";"`. The steps in `bionodulo/nodes/builtin/data_transform_family`
share `table_rows.py` and `adapter.py` for it:

- A step that chooses, sorts or splits rows reads them with `read_whole_table`
  (`read_checked_table` where every row must fit the header) and writes them with
  `WholeTable.write`, which hands on the text and the line end of each row.
- A step that puts rows together reads cells with `read_table` and writes them
  with `write_table`. A cell it only passes on keeps the text it had; never turn
  it into a number and back. New rows end with a line feed: give a csv writer
  `lineterminator="\n"` and a text file `newline="\n"`.
- A number that is compared or added is read with `read_number` or `as_number` and
  added with `total` or `mean`, which keep every digit of whole numbers.
- Only for another table format is a cell written anew, with quotes around it
  where it holds a quote, a line break or the character between two columns.
- What would lose something, such as a repeated column name or a quote that is
  never closed, is an error with a sentence. So is a repeated name in JSON or YAML
  (`load_json`, `unique_pairs`).
- Sequences keep their small letters, which mark the repeats of a genome. Compare
  them in capitals, and write them as they came.

`tests/test_table_steps_keep_cells.py` runs every such step on the same difficult
cells and files. It fails for a new step until the step stands in its list with
what it should give back, or among the others with the reason.

**Programs that know no quotes.** awk, join and datamash take every line for a row
and every tab for the end of a cell. A step that starts such a program gives it
what `table_for_program` returns: a plain table as it is, another one as a copy
with the same values. It stops, with the line, where no copy can say the same: a
tab or a line break in a cell, rows of different length, comments above the table.
What datamash 1.9 wrote is recorded in `tests/support/datamash_1_9.json`, so the tests
run without it.

**Programs that write quotes anew.** csvtk keeps the value of every cell and
writes its quotes anew. Its steps say so in the text of their table input and,
when a table has such a cell, in the log (`csvtk_family/_rewritten_cells.py`). A
new csvtk step gets this from its base class. What csvtk makes of single cells is
recorded in `tests/nodes/csvtk_family/fixtures/csvtk_cells.json`.

**Columns by number.** A step that takes a column by its number stops when a table
does not have it, and names the table, the column and how many there are. Look at
what the program does with such a number before you leave it to the program.
datamash, csvtk and bcftools refuse it. sort and join take the cell for an empty
one. Others read the last column instead, or write an empty result with exit code
0. For those the step looks into the file first, in `CHECK_FILES`, with
`require_columns` (`bionodulo/nodes/table_columns.py`). Tell it what the program
takes for a row and which packed files it reads: taxonkit takes a comment for a
row, and Krona takes a gzip file for text. Numbers of samples in a VCF or a count
table are looked at in the same way.

**Packed tables that break off.** A table can also come from a step before, which
the engine does not look at. taxonkit, bedtools, vcflib, samtools, seqkit and seqtk
unpack tables by themselves and end with exit code 0 where one ends too early. A
step of a program like that is an `UnpacksTablesNode` (`table_columns.py`).

- It names the inputs in `PACKED_TABLES`, or their types in `PACKED_TABLE_TYPES`,
  and what the program unpacks in `PACKINGS`. An input declared as `STRING` has to
  be named, because its type does not find it. A `CHECK_FILES` or `IS_CHANGED` of
  the step's own calls `super()`.
- The step reads a packed table to its end before the program starts, wherever it
  comes from, and stops with the name of the file. A table that is not packed is not
  read, and one that ends the way bgzip ends a file is taken for whole.
- It refuses a packing the program takes for text, and zstd, which Python here cannot
  unpack.
- An input of which the program takes any packed file for text stands in
  `ONLY_UNPACKED`: gffread finds no gene in one and ends with exit code 0. One of
  which it reads what bgzip packed, but no other gzip file, stands in `ONLY_BGZIP`,
  like the genome of cuteSV. Where that depends on the settings, `takes_for_text`
  says when, so that a file the program does not use is not refused.
  `tests/test_steps_that_need_unpacked_files.py` holds these steps; add yours.
- Try the program with a plain, a gzip and a bgzip file before you say what it reads.
- One gap is left: a gzip file of several parts that breaks off exactly between two
  parts looks whole.
- Break a file off in several places before you say that a program notices. Some do
  only when the table is large, or when the last row lacks a column.

## Tests

| What | Where |
| --- | --- |
| The step itself | `tests/nodes/<family>/` |
| Rules for every step, asked without a tool | `tests/test_node_library_rules.py`. Settings that only together make an output go under `more_choices` in `tests/fixtures/node_library_rules.json`. An exception needs one of the listed reasons, and the lists only get shorter |
| Structure | `python -m scripts.node_linter <node_id>`; `tests/test_node_conformance.py` runs it over all steps |
| The command, as the manual of the tool wants it | A case in `tests/fixtures/node_docs/`. The format stands in `tests/test_node_docs.py`, advice in `cp-170-notes.md` beside the cases |
| A table that is handed on | `tests/test_table_steps_keep_cells.py` |
| Files that no input names | `tests/execution/test_files_named_in_text.py` |
| Which file is which output | `tests/test_outputs_by_name.py` |

- Write a case before the repair and watch it fail. Plan outputs inside the folder
  of the test, never under `/work`. Name a file and the arguments behind it as
  separate entries, because a Windows path is quoted and a Linux path is not.
- A stand-in for a tool writes its files where the real program writes them, under
  the names the program picks. One that writes whatever was planned stays green
  for a step that can never finish.
- Take classes from `tests/support/builtin_registry.py`. A test that registers
  steps builds its own registry with `NodeRegistry.create_isolated()`.
- No test reaches the network unless it is marked `optin`
  (`tests/support/network_guard.py`).
- A fixture is small and free to use, and says where it comes from. The expected
  result comes from somewhere else than the step itself.
- Check the step once with the real tool, from the installed environment and not
  from your own PATH, with a space in a path. See
  [Verifying a node](testing/node-verification.md).

## Before you commit

1. Run `make catalog`. It runs `scripts/gen_node_index.py` and then
   `scripts/compile_catalog.py`, which reads what the first wrote. Never edit
   `node_index.json`, `node_metadata.json`, `node_deferred_imports.json` or
   `nodes/generated/catalog.lock.json` by hand. After a merge make them again and
   do not pick a side.
2. Add the id of a new step to `later_ids`.
3. For a new package or version, run the script under
   [What the solver is asked](#what-the-solver-is-asked).
4. Run the tests above, then `make catalog-check`.

## Generated, withdrawn and broken steps

- The generated steps of csvtk, seqkit, seqfu, taxonkit, unikmer, vcflib and
  EMBOSS are never edited by hand. A correction goes into
  `scripts/node_corrections/` or `scripts/emboss_corrections/`, and the family is
  generated again. The commands are in the [script map](../scripts/README.md).
  `tests/test_node_generator_checks.py` generates them again and compares.
- A step whose tool no channel has gets `DEPRECATED = True` and a
  `DEPRECATION_MESSAGE` a person can act on. It is never removed. The workflow
  check adds the message as a warning, and Issues lists the step under "Withdrawn
  steps". It stops no run. The weekly check names a step whose version its channel no
  longer offers.
- When no version of the tool can work, `VALIDATE_INPUTS` returns the same message
  whatever it is given. The step then fails before its tool starts, and the
  warning says that the run will stop there (`_is_refused_as_withdrawn` in
  `bionodulo/workflow/validation.py`). For a generated step that is the entry
  `refused` in the corrections.
- Some steps need a helper script that the app does not ship. They stop at once
  and say which one is missing and where to put it. Among them are the AMAS steps
  and "Extract genomic DNA 1".
