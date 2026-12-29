# Steps: folders, commands, files and addresses

This page says where a step works, how it starts a program and what it may write
and fetch. What the author of a step has to do for it is in the
[guide to writing a step](../node-authoring.md).

| Module | What it does |
| --- | --- |
| `bionodulo/core/paths.py` | Every rule about names, places and the app's own files |
| `bionodulo/core/netguard.py` | Which addresses may be reached |
| `bionodulo/nodes/command_node.py` | `CommandNode`: from inputs to a command |
| `bionodulo/execution/engine/context.py` | `ExecutionContext`, with `run_command` |
| `bionodulo/execution/subprocess_runner.py` | `run_subprocess`: the environment of a program, its output, its end |
| `bionodulo/execution/posix_shell.py` | Shell commands on Windows |
| `bionodulo/execution/engine/attempts.py` | What is cleared before another attempt |

## The folder of a step

The engine alone decides where a step works; a workflow cannot move it:

- `<workspace>/runs/<run id>/<node id>` for a step of the run's own graph;
- the same inside the subgraph's folder for a step of a subgraph;
- `iterations/<n>/<node id>`, `parallel/<n>/<node id>` or
  `try_catch/<branch>/<node id>` in the control node's folder for a step of a
  body.

**The engine's own names are no workflow values.** A value that a workflow gives
or links under `output_dir` or `context` (`RUN_PLUMBING` in
`engine/node_policy.py`) is dropped before the step runs, at every depth. The log
says so once, and `run_metadata.json` keeps it under `ignored_run_plumbing`. Only
a type that declares such an input keeps its value. The CWL importers refuse a
tool input of either name.

**A node id is the name of a folder**, so it must be a plain name
(`plain_name_problem`): letters, digits, spaces, `_`, `-` and `.`; 1 to 128 bytes
in UTF-8; not `.` or `..`; no space or dot at either end; no Windows device name
such as `CON`. This leaves out every character that a shell or a script reads as
syntax, because the path of the folder ends up in text that tools read.
Validation reports such ids at every level, and the engine refuses the workflow
before any step. A folder that resolves outside its parent, through a link an
earlier step left there, is not used: the step fails.

Run ids come from `new_run_id` only.

## A second attempt and a second run

**Another attempt starts in the folder as the first one found it.** What the
failed attempt left is removed, and its `*.log` files move to `attempt-1`,
`attempt-2` and so on. Of a subgraph that is tried again only the steps that did
not finish are cleared, because the result of a finished step is stored at once
and another step may be using it. A finished step in a loop body runs again, and
so does every step of a forced run; its folder is emptied just before that,
unless a stored result may lead to its files. A retry also takes back the
previews of the failed attempt; the editor drops them at `node_retry`.

**A step that was cut off with its cloud machine** starts in a clean folder too,
on its first attempt: a tool that finds its own half-made folder refuses it or
takes the half for its own work. Only the worker asks for this (`takes_over` of
`WorkflowExecutor`). A class whose tool goes on from its own files says
`GOES_ON_FROM_OWN_FILES = True` and keeps them. No shipped step does.

**What a stored result leads to is never written over.** A step that runs again
where it ran before works in a new folder, `<step>-run2`, `-run3` and so on,
whenever a stored result can lead to the old files. So the folder of a step is not
always its id: read `folder` in its entry of `run_metadata.json`. A subgraph or
control node keeps its own folder, because the steps in it are judged one by one.

**A run whose folder is already there** (a cloud run that goes on on another
machine) asks the store once which folders the stored results lead into
(`CacheStore.folders_in_use`). Only a step whose files such a result names moves,
also when the files did not come along. The passes of a loop are written again in
place, so the disk does not hold them twice.

**Which passes count.** A loop, Parallel For or Try/Catch that is tried again
works in its old folder, where passes of the failed attempt may stay.
`pass_record.jsonl` in that folder names the passes of the last attempt and the
folder of each step in them (`PassRecord` in `engine/artifacts.py`). A step that
walks through passes reads it with `recorded_passes` and does not list the disk.

## A run inside a step

The run of a Sub-Workflow step lies beside the run it belongs to. Only its record
ties the two together: `started_by` in its `run_metadata.json` holds the id of the
outer run, the folder of the step and the time. It is written before the first
step, because the cloud worker saves the files of a run that is still at work. The
worker follows this record and puts the files under `<folder of the step>/run/`.
What an id looks like never counts. The worker's side is in its README in the
website repository.

A Sub-Workflow step in a loop starts one run for each item. From the second on
each gets an id of its own (`<run>_sub_<step>-run2`), and never begins in a folder
that is there already: on another machine it could be the one of another item.
Read the id from `sub_workflow_metadata.json`; do not put it together.

## The process a step starts

A step starts a program through `ExecutionContext.run_command`, which puts it in
the workflow's [environment](environments.md) and hands it to `run_subprocess`.
The output is read by `line_reader.py`, which knows no longest line. A program that
is started in a folder of the workspace gets that folder through `working_folder`,
because Windows starts nothing in a folder over 258 characters.

Steps before it can write into the folder where a program starts. So the program
gets the server's environment without credentials, changed so that no interpreter
loads start-up code from there (`_tool_environment`):

- **R:** `R_PROFILE_USER` and `R_ENVIRON_USER` name the person's own files in the
  home folder, or an empty file. R no longer looks in the working folder.
- **Perl:** `PERL_USE_UNSAFE_INC` is not passed on, so `.` stays off `@INC`.
- **Windows:** `NoDefaultCurrentDirectoryInExePath=1`, so cmd.exe does not start a
  `sort.exe` or `python.bat` that lies in the folder.
- **The app's Python in an HPC job** is started with `-P`.

A value the person set for the server, or that the step sets, is kept. A program
named without a path is never taken from the step's folder, so a script a step
wrote is started by its path. `tests/test_windows_program_lookup.py` plants such
programs and tries each way.

**Python** needs more care. `PYTHONSAFEPATH` keeps the working folder off the
module path, but it also drops a script's own folder, which some tools need. So
it is not set for every tool. Steps that start Python in their working folder set
it themselves, and because Python 3.10 and older ignore it, code for `python -c`
and `python -m` begins with `python_code_start` or `python_module_start`
(`core/paths.py`), which take the folder off the path. A script that a step writes
lies in a folder of its own that holds nothing else (`new_script_folder`), and the
app's own scripts are started by their absolute path.

Programs that the engine starts for itself (curl, tar, pixi) get
`sanitized_parent_env()`.

**Helpers.** A script, jar or folder that a step needs beside its tool is taken only
from an absolute place outside the workspace and the run folders (`helper_folder`,
`helper_script`, `helper_command`), because earlier steps can write into the working
folder. Some of these helpers are not shipped; the step then stops and names the
input. For a few steps the operator can name the place once in the environment of the
server:

| Variable | For |
| --- | --- |
| `BIONODULO_AMAS_TOOL_DIR`, `BIONODULO_ASSEMBLY_STATS_TOOL_DIR`, `BIONODULO_CIRCOS_TOOL_DIR` | The Galaxy helpers of these steps |
| `BIONODULO_LINEARDESIGN_DIR` | LinearDesign; without it the step clones it and checks the pinned commit |
| `HYPHY_STRIKE_AMBIGS_BF`, `HYPHY_PATH` | The batch file `strike-ambigs.bf`; HyPhy's library of analyses |

## Commands and values

A `CommandNode` gives its command as a `COMMAND` template or builds a list in
`render_command`. With `SHELL = True` the list becomes one shell line
(`_shell_join`). Shell syntax that the node writes stays bare: an operator as a
token of its own (`|`, `&&`, `;`, `>`), a redirection such as `2>&1`, or a whole
`<(...)`.

**A value is never shell syntax.** Every input, list element and file name reaches
`render_command` marked as a value (`ValueText`, a `str` that keeps its mark), and
a marked token is quoted whatever it looks like: a delimiter `|` reaches the tool
as one argument. When a node takes a value apart in a way the mark does not follow
(an f-string, `Path(value).name`), and the result looks like an operator, the
command is rendered a second time with the syntax characters of the value
replaced, and the two are compared token by token. A token that is an operator
only with the real value is quoted. One that the node wrote around a value runs
only when the value stands in quotes there. Otherwise nothing runs, and a
`NodeConfigError` names the parameter. A dry run renders the same way.

A template fills only inputs that the type declares, and `{output}`. In a shell
template a placeholder makes its token a value, unless the template writes syntax
around it: in `<(zcat {inputs.reads})` the value is quoted inside, and in
`2>{output}/log.txt` the operator stays and the target is quoted.

**A script or an option file holds no value as program text.** It is written by
Python in `PREPARE_EXECUTION` and started by its path, never as a here-document.
Values go in as literals of the language (`r_string_literal` in
`core/r_formula.py`), as arguments or in a JSON file beside it.

**On Windows** a shell command that a tool step writes is text for a POSIX shell.
It is marked as `PosixShellText` and runs in Git Bash, with and without a tool
environment. Without Git for Windows the step stops with a sentence that says so,
unless cmd.exe reads the command the same way. Git's programs halve backslashes
and cut an argument behind some 8,190 characters; `posix_shell_arguments` writes
the command so that all of it arrives. Any operation on a `PosixShellText` gives a
plain `str` again, which goes to cmd.exe, so mark it last.

## What a step may write

A step writes inside its own folder, also where the workflow names part of what
it writes. The rules are functions in `core/paths.py`. A refusal is a sentence that
names the input, before any command runs:

| What the workflow names | Rule |
| --- | --- |
| An output file or folder | `step_path_problem`, `step_path`: a relative name in the step's folder; no absolute path, drive, share, `~`, `..`, colon or control character |
| Part of a file name (sample, prefix, a named cache) | `file_name_problem`: letters, digits, `.`, `-`, `_`; not starting with `.` or `-`; at most 128 bytes |
| A name that honestly holds spaces | `label_refusal`: the rule of a node id |
| An ending | `extension_refusal` |
| A scratch folder | `scratch_place_refusal`: inside the step's folder, or an existing folder outside the workspace, the install, `~/.bionodulo` and the cache |

Two inputs that would be staged under one name are refused. The generated steps
get these checks from the help line of each flag; see
[nodes](nodes.md#generated-files).

Some steps write elsewhere on purpose:

- **Memoize and Cache Control** keep their stores in BioNodulo's own cache folder.
  `cache_dir` is the plain name of a store there. A store unpickles what it reads,
  so one in a folder that somebody else filled would run their code.
- **Checkpoint** writes its file in the step's folder; the list in
  `<workspace>/checkpoints` names it. The list is replaced as a whole under a lock,
  and an entry from inside a subgraph carries `subgraph_path`.
- **Workflow Trigger** writes `<workspace>/workflow_triggers/<type>_<node id>.json`
  only, refuses a workflow that is not in the editor's form, and says in the log
  that it left or replaced a trigger. A trigger starts nothing until a person has
  confirmed it (Runtime artifacts, Confirm, or
  `POST /api/workflow_triggers/confirm`), because a workflow from somebody else can
  leave one. After that it starts its workflow each time it is due and due triggers
  are submitted (Submit due triggers, or `POST /api/workflow_triggers/evaluate`
  with `submit_runs`). `WorkflowTriggerRunner` decides it, so its polling loop
  follows the same rule. The confirmation is the fingerprint of what the person
  saw: workflow, payload, label, schedule or watched folder. A run that writes the
  same trigger again keeps it, one that changes any of these takes it away, and
  nothing in the inputs of the step can set it. A record can be removed (Remove, or
  `POST /api/workflow_triggers/remove`), also one that cannot be read.

At its end a run writes its workflow into its pictures and beside its other
results. It does so only in files whose real place is in its own folder
(`own_run_file`), and replaces each file as a whole, because a hard link shares
its bytes. A step may return a path it did not make: the run shows it and leaves
it alone. A reused result keeps the workflow of the run that made it, and a
cancelled run does not write into a picture that a finished step has read.

Then it writes its record, `ro-crate/` in its folder (`provenance/rocrate_export.py`).
Every file that a step handed on stands there with its SHA-256, also each one of a list
and each one in an output folder. The rest is counted or named, never left out in
silence:

- One record lists at most 10,000 files of output folders (`folderFilesLimit`). How many
  more there are stands on the folder and on the root (`filesLeftOut`). A link to another
  folder is not followed, and is counted there too.
- A folder that does not lie in a step of a run is one the run was given. It is
  named only. An output that is a link to a folder counts as the folder it leads to.
- The folder of a group or of a Sub-Workflow has a record of its own, which stands in the
  outer one with its hash.
- The workflow that a run writes beside a result (`<name>.bionodulo.json`) is not listed.

A hash is worked out once for the same path, size and time while the app runs. A
cancelled run has no such record.

## What a step may fetch

An address that a workflow names is checked by `netguard.py` before the request
and before every redirect. Only public addresses are reached:

- **Always refused:** loopback, link-local, multicast, reserved and unspecified
  addresses, and the metadata addresses of the clouds.
- **Refused unless `BIONODULO_ALLOW_PRIVATE_EGRESS` is set:** private addresses,
  100.64.0.0/10 and IPv6 site-local addresses. Nothing sets this variable by
  itself, the cloud worker neither.

This holds for HTTP Request, the input steps, the addresses of Notification and
Workflow Trigger, and the mail server a workflow names. For ftp too: Python opens
the data connection to the address of the control connection. A webhook follows no
redirect. The mail server in `BIONODULO_SMTP_HOST` is the operator's choice and is not
checked; a workflow cannot point it at another port.

A downloaded file in `<workspace>/.bionodulo/url_cache` is used again only with the
record the downloader wrote, only while its content has the digest in it, and until a
person asks for a new result ([run again](result-cache.md#what-a-step-hands-on)). The log
of the step says from when it is.
Records of example data lie apart, in `.records/`, because such a folder is
handed to a tool whole.

**S3 Download and S3 Upload** refuse extra arguments that would send the transfer
elsewhere (`--endpoint-url`, `--profile`, also abbreviated), a second source or
target, `--debug`, which writes the session token into the log, and option values
that begin with `file://` or `fileb://`, which the AWS program replaces by the
content of that file (two options for encryption keys are
[excepted](limits.md#the-apps-files-and-the-network)).

**A path is an address too.** On Windows a mere look at `\\host\share\x` signs in
to that host with the person's account. So a path from a workflow, a request, a web
page or a model is judged by its text before the disk is asked (`resolve_inside`).
One on a share where the workspace does not lie is refused. A drive letter is
looked up, because it stands for a disk the person connected, and then has to lead
into the workspace. Opening and validating a workflow looks at no such place; Run
and Dry run are the first moment.

## The app's own files

At the root of the workspace BioNodulo keeps the stores of collaboration, versions
and audit (`collab.db`, `audit.db`, `crdt_ystore.db`, `crdt_docs.db`),
`permissions.json` and the settings and config files. Before a step runs, the engine
reads every text its inputs hold, in any shape, and asks of each the places where
a reader would open it. The step fails and names the input when one of them is
such a file, or when an input that names a place is a folder that holds one
(`refuse_app_files` in `engine/inputs.py`, `app_file_check` and
`app_file_holder_check` in `core/paths.py`).

The check stands right before the inputs are resolved; keep that order. A new
store at the root of the workspace goes into `_APP_STATE_FILE_NAMES`, and a new
plain text type into `_PLAIN_TYPES`. It is a second line against a mistake or a
shared template, not a sandbox: see
[limits](limits.md#the-apps-files-and-the-network).
