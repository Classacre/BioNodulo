# Tool integration

The shared integration path turns supported upstream descriptors into typed
nodes. Adding another tool within a supported profile should require descriptor
data and evidence, rather than another tool-specific Python adapter or a new
queue. Existing working adapters remain regression references and retain their
saved-workflow identities.

## Current profiles

| Profile | Purpose | Details |
| --- | --- | --- |
| bio.tools reference toolbox | Discover registry records and save reference nodes; execution is refused | [Reference toolbox](GENERATED_REGISTRY_TOOLBOX.md) |
| Native CWL | Lower a declared subset of CommandLineTool into the ordinary executor | [Native profile](universal-cwl.md) |
| CWL reference engine | Retain upstream CWL and run it through a shared pinned engine and tool environment | [Generated executable integrations](generated-biotools.md) |
| Experimental OCI reference | Exercise an explicitly configured, digest-pinned container profile | [Audit and limits](../reports/oci-reference/README.md) |

These profiles have different admission rules. Registry annotation coverage,
descriptor import, installation and scientific execution are separate results.
None establishes universal executable coverage.

## Design rules

- Extend the existing `NodeSpec`, environment, artifact and evidence models.
  Preserve exact upstream identities, source revisions and content digests.
- Generate controls, ports and runtime bindings from the same descriptor.
  Use shared backends for standards and execution mechanisms.
- Retain unsupported semantics and report a concrete rejection; do not silently
  discard CWL expressions, Galaxy command behavior or output requirements.
- Keep structural invocation evidence separate from biological claims. EDAM
  annotations and exit zero do not prove units, strandedness, reference identity
  or normalization state.
- Require explicit pinned runtime requirements and secret bindings. Descriptors
  must not contain embedded credentials.
- Keep unknown biological state unknown. Incompatible known states must be
  rejected, and model-generated clauses require independent review/evidence.

## Packages of a node

A node names the conda packages it needs in `REQUIRED_CONDA_PACKAGES`, by their
names in conda-forge or bioconda, and the programs it starts in
`REQUIRED_EXECUTABLES`. A program that `EXECUTABLE_TO_CONDA_PACKAGE`
(`bionodulo/environments/constants.py`) lists adds its package; any other
program is taken to come with a package the node names, and only for a node that
names none does it count as the package of its own name.

`REQUIRED_R_PACKAGES` names R packages as R does. Only the names in
`R_PACKAGE_TO_CONDA_PACKAGE` add their conda package. A custom step that needs
another one names it in `REQUIRED_CONDA_PACKAGES` too, as `r-<name>` or
`bioconductor-<name>`; until it does, the app reports the R package as missing,
also when the workflow's environment is installed.

### The version of its tool

A node names the version of each package it needs in `PACKAGE_CONSTRAINTS`,
`PACKAGE_CONSTRAINT`, `CONDA_PACKAGE_CONSTRAINTS`, `BIOCONDA_CONSTRAINT` or
`ENVIRONMENT["package_constraints"]`, as `samtools==1.23.1`. (`VERSION` is the
version of the step, not of a package: for hundreds of nodes it is the number
of the Galaxy wrapper the step was written from.)

Helpers keep the one version the whole library shares, in
`PACKAGE_MIN_VERSIONS`. The node's own tool — the package it lists first — gets
exactly the version the node names: where that is not the shared one, the node
runs in a named Pixi environment inside the same workflow bundle, listed in
`bionodulo/environments/tool_versions.py`. Two steps of one workflow can
therefore use two releases of the same tool.

A tool that cannot be installed beside samtools and bcftools, which nearly
every workflow has in its common environment, also runs in a named environment,
with the shared version: VEP, Prokka and about twenty others, listed in
`TOOLS_APART_FROM_SAMTOOLS` in the same file. The solver decides who belongs
there; `tests/environments/test_tools_beside_samtools.py` holds the list to its
recorded answers and says when a node needs a line or no longer needs it.
BLAST Search has an environment of its own for the same reason with QUAST, which
needs an older BLAST (`TOOLS_APART_FROM_QUAST`).

A step in a named environment finds only the programs of its own packages, not
those another step of the workflow brought. A program its command calls belongs
to the packages the node names.

The solver cannot see what a Python tool imports. Python 3.12 dropped
`distutils`, and only setuptools has it still; `pkg_resources` comes with
setuptools below 81. A node whose tool imports one of them when it starts names
`setuptools` in `REQUIRED_CONDA_PACKAGES`, as QUAST, Medaka, Kleborate, HybPiper
and EukRep do. The shared version still has both modules; a tool on a Python too
old for that version pins `"setuptools": "<81"` in its environment.
`tests/environments/test_python_tools_find_setuptools.py` holds the nodes to what
each tool imports, and lists the tools whose own package already sees to it.

So, to give a node another release of its tool:

1. Name that version in one of the fields above.
2. Run the tests. `tests/environments/test_node_versions.py` says which node
   and which package did not get the version it names, and what to do.
3. If the answer is a new environment, add one line to
   `TOOL_ENVIRONMENT_VERSIONS` (the tool first, then any helper that needs a
   version of its own, with the reason above it) and run
   `python scripts/check_node_environments.py --write-names`.

A step that runs a person's own R script has an input for the packages the
script loads, because `library()` finds only what stands in the environment the
script runs in, and a tool with a version of its own does not stand there. The
class names that input in `R_PACKAGES_INPUT`, and the plan adds the packages
typed in it to the step's own (`conda_packages_for_r` in
`bionodulo/environments/constants.py`). An empty one changes neither the
environment nor the cache key. The workflow check refuses a name that can be no R
package, so neither a run nor a cloud machine starts with one. The environment
is made for the whole workflow, so a run of a few selected steps is refused for
such a name in any other step as well.

An input that a node gains later moves the cache key of every step that has
it, because a default is part of the key, and all results stored before count
no more. When the default is what the tool did anyway, name the input in
`KEYED_WHEN_CHANGED` on the class: it then counts in the key only when it is
neither empty nor at its default (`without_unchanged_additions` in
`bionodulo/execution/engine/node_policy.py`). The command must leave the
option out in the same cases.

A step that was cut off because its cloud machine was taken away starts in an
empty folder on the next one. When a tool is made to go on from the files it left
(a search that keeps checkpoints of its own), and the command of the node does
that, set `GOES_ON_FROM_OWN_FILES = True` on the class: the folder then stays as
it was. Do not set it for a tool that refuses a folder it finds, or that would
take a half-written file for a finished one.

A node whose result is never stored (`EXECUTOR_CACHE_POLICY = "always_run"`) hands
a key on to the steps behind it that says what it was made from. One that hands
an input on unchanged names the output and the input in `PASSES_ON`, for example
`{"passthrough": "input"}`: the key of the input then goes through it, and its own
settings do not make the steps behind it run again. A node that runs another
workflow as a run of its own, as Sub-Workflow does, says so with
`STARTS_A_RUN = True`.

A repair that changes the result raises `CACHE_VERSION`, and with it every
stored result of the step, and of all steps behind it, is lost. When only some
inputs gave a wrong result, let `IS_CHANGED(inputs)` return a text for those
and `None` for all others instead: `None` adds nothing to the key. The same
hook tells an empty input of `KEYED_WHEN_CHANGED` from its default where the
two mean different things, as for the mitochondrial code of SnpEff.

A node whose tool no channel has is marked `DEPRECATED` with a message that
says so, never removed. The workflow check adds that message as a warning for
each such step that will run, and the editor lists it under "Withdrawn steps"
in Issues; it never stops a run. A node that no installed version can make
work returns the message from `VALIDATE_INPUTS` too, whatever it is given: it
fails before its tool starts, and the warning then says that the run will stop
there. A node whose version a tool's channel no longer offers is named by the
weekly check.

`python scripts/check_node_environments.py --write-names` asks the solver
whether every node can get its packages, and whether every named environment
can be installed with all of its nodes in one workflow, and whether the tools of
the common environment stand beside samtools and bcftools, and records the
package names, the exact versions and those answers. It also reads the source
of a Python tool's release that `tests/fixtures/python_tool_imports.json` does
not know yet, and names a tool whose environment lacks a module the tool imports
when it starts. The tests in
`tests/environments/` hold every node to them without a network, and the weekly
`audit.yml` runs the same check. All of this asks for `linux-64`. A Mac solves
for itself whatever no committed lock covers there, so a version or a build
that has no macOS package takes the node away on a Mac; the installation then
names the package. `python -m scripts.solve_macos_locks --library` shows which
nodes and templates a Mac gets.

## Files a node reads

A stored result is used again as long as every file the node read is unchanged.
The engine knows the files whose path is the value of a file input. A node that
reads any other file declares it, or a changed file gives the old result:

- `FILES_IN_TEXT = {"values": "path:column"}` for an input that holds a path
  inside a longer text. The second word is the shape of the text; the shapes are
  listed in `bionodulo/core/files_read.py`, and an unknown one is refused when
  the node is registered. The check before a cloud run names a file in such a
  text too, except in the shape `words`.
- `FILES_BESIDE = {"bam": ALIGNMENT_INDEX}` for files the tool looks for next to
  an input. Leave out an index the tool makes itself when it is missing.
- `OTHER_FILES_READ(inputs)`, a class method, for the files a sheet or a settings
  file names; `listed_in` reads them.

A relative path in a file input or in such a text is looked for in the
workspace, whatever the type of the input is called: a type of your own counts
as a file as well, unless it is one of the plain ones or `ANY`. Every built-in
node with a declaration has a case in
`tests/execution/test_files_named_in_text.py`.

## An input that gets another name

A step has one field for one thing. With two, the one people use and an older
one for saved workflows, it cannot tell a default a person chose from one nobody
touched, and the older one wins without a word. So an input that gets another
name leaves `INPUT_TYPES`, and the class says what it was called:

```python
OLDER_INPUTS = {"strandness": OlderInput("strand_specificity", ("STRING", {"default": "0"}))}
```

- The second argument is the declaration the input had. Its type and its default
  are part of the key of stored results: change neither.
- `words={"hap": "hap_sample"}` gives values that are written otherwise today.
- `always=True` is for a field whose value counted also over another one in
  today's input. Do not use it for anything new.

Read only today's name in the node. The engine moves an older value there when it
hands a step its values, after the cache key is made, and the editor does so when
it opens a workflow; both by the rule in `bionodulo/core/older_inputs.py`, with
one set of cases in `tests/fixtures/older_inputs.json`. Where a workflow holds two
different values, today's counts unless it is empty or at its default; the
workflow check, the log of the step and the editor say which one it was.

Add the name to `tests/test_one_field_for_one_thing.py`. That file also looks
through the whole library for two inputs that do the same.

## Steps that hand on a table

A step that takes a table and gives its rows or columns back changes only what
it was asked to change. The csv module alone does not do that: it forgets
quotes, and written anew the attributes `gene_id "A";` of a GTF file become
`"gene_id ""A"";"`. The steps in
`bionodulo/nodes/builtin/data_transform_family` share `table_rows.py` for it:

- A step that chooses, sorts or splits rows reads them with `read_whole_table`
  (`read_checked_table` where every row must fit the header) and writes them
  with `WholeTable.write`, which hands on the text and the line end of each row.
- A step that puts rows together reads cells with `read_table` and writes them
  with `write_table`. A cell it only passes on keeps the text it had; never
  turn it into a number and back. New rows end with a line feed: give a csv
  writer `lineterminator="\n"` and a text file `newline="\n"`.
- A number that is compared or added is read with `read_number` or `as_number`
  and added with `total` or `mean`, which keep every digit of whole numbers.
- Only for another table format is a cell written anew, with quotes around it
  where it holds a quote, a line break or the character between two columns.
- What would lose something, such as a repeated column name or a quote that is
  never closed, is an error with a sentence. So is a repeated name in JSON or
  YAML (`load_json`, `unique_pairs`).
- Sequences keep their small letters, which mark the repeats of a genome.
  Compare them in capitals, and write them as they came.

`tests/test_table_steps_keep_cells.py` runs every such step on the same
difficult cells and files. It fails for a new step until the step stands in its
list with what it should give back, or among the others with the reason.

awk, join and datamash take every line for a row and every tab for the end of a
cell, and know no quotes. A step that starts such a program gives it what
`table_for_program` returns: a plain table as it is, another one as a copy with
the same values. It stops, with the line, where no copy can say the same: a tab
or a line break in a cell, rows of different length, comments above the table.
Their tests run in `tests/test_table_steps_keep_cells.py` too, with what
datamash 1.9 wrote (`tests/support/table_programs.py`).

A step that takes a column by its number stops when a table does not have that
column, and names the table, the column and how many there are. Look at what the
program does with such a number before you leave it to the program: datamash,
csvtk and bcftools refuse it, sort and join take the cell for an empty one, and
others read the last column instead or write an empty result with exit code 0.
For those the step looks into the file first, in `CHECK_FILES` of its class,
which runs off the event loop before the program starts. `require_columns` in
`bionodulo/nodes/table_columns.py` compares each row with the numbers asked for. Tell it what the program takes for a row and which packed files it reads:
taxonkit takes a comment for a row, and Krona takes a gzip file for text.
Numbers of samples in a VCF or a count table are looked at in the same way.

A packed file that breaks off, for example after an interrupted download, stops
the run before a program uses it. The engine does this for every step, so a step
does not have to look itself: each file from outside the run that a step is given
is read to its end once when it is packed with gzip, bzip2 or xz. The files are
those in the key of a stored result (`files_brought_in` in
`bionodulo/execution/engine/inputs.py`), so what a step reads besides its inputs
has to be declared in `FILES_IN_TEXT`, `FILES_BESIDE` or `OTHER_FILES_READ`. A
file that a step before it made is not read, and zstd is left to the program.
An input whose file the step only names, watches or hands on stands in
`FILES_ONLY_NAMED`: it is not read, because Wait For may wait until a transfer has
ended. A step that brings files into the workflow itself calls `require_whole` in
`bionodulo/nodes/packed_files.py`, as the input steps do.

A table can also come from a step before. taxonkit, bedtools, vcflib, samtools,
seqkit and seqtk unpack tables by themselves and end with exit code 0 where one
ends too early. A step of a program like that is an `UnpacksTablesNode`
(`table_columns.py`) and names the inputs in `PACKED_TABLES`, or their types in
`PACKED_TABLE_TYPES`, and what the program unpacks in `PACKINGS`. It reads such a
table to its end wherever it comes from, and refuses a packing the program takes
for text, and zstd, which Python cannot unpack. An input of which the program
takes any packed file for text stands in `ONLY_UNPACKED`: gffread finds no gene
in one and ends with exit code 0. Break a file off in several places before you
say that a program notices: some do only when the table is large, or when the
last row lacks a column.

A program can rewrite cells as well. csvtk keeps the value of every cell and
writes its quotes anew, so its steps say that in the text of their table input
and, when a table has such a cell, in the log of the step
(`csvtk_family/_rewritten_cells.py`). What csvtk 0.31.0 makes of single cells
is recorded in `tests/nodes/csvtk_family/fixtures/csvtk_cells.json`.

## Acceptance and further work

A generated executable integration needs discovery through the ordinary API,
a real queued run, retained provenance and independently specified output
checks. Multiple acquired descriptors must compose without tool-name branches.
Changes to a descriptor or runtime invalidate evidence for its previous revision.

Broader acquisition from documentation and command help, empirical container
probes, expert contract review and scientific validation remain separate work.
Evaluate on held-out tools and versions; measure acquisition, installation,
execution, clause correctness, false admissions, abstentions and manual effort.
Report denominators separately for registry records, operations, versions,
platforms and interface classes. Current receipts are indexed in
[reports](../reports/README.md).
