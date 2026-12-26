# Architecture

BioNodulo combines a Python workflow engine with a React editor. The desktop
application packages the same backend and editor; the website lives in the
separate `bionodulo-website` repository.

## Entry points

| Path | Responsibility |
| --- | --- |
| `main.py`, `bionodulo/cli.py` | `python main.py` runs the `bionodulo` command: options and Uvicorn startup |
| `server.py` | `create_app()`: FastAPI application, service lifecycle, routes and static frontend |
| `web/src/` | React/TypeScript editor, state and API clients |
| `desktop/` | Tauri application and backend packaging |
| `mcp/` | Separately packaged MCP server |

## Backend modules

| Package | Responsibility |
| --- | --- |
| `bionodulo/api/` | HTTP routes, authentication and WebSocket endpoints |
| `bionodulo/core/` | Settings, workspace paths, events and shared services |
| `bionodulo/nodes/` | Node discovery, contracts, catalogs and implementations |
| `bionodulo/workflow/` | Workflow validation, graph helpers, export and triggers |
| `bionodulo/execution/` | Queue, execution, cancellation, caching and run records |
| `bionodulo/environments/` | Workflow environment plans (`plan`), committed and cached locks (`lockfiles`), the pinned pixi (`pixi`), the workspace's environment folders (`store`) and provisioning (`provision`) |
| `bionodulo/manager/` | Workflow dependency resolution, host diagnostics, example data and the custom node manifest loader |
| `bionodulo/converter/` | Workflow import/export adapters |
| `bionodulo/hpc/` | SLURM, PBS/Torque and SGE backends |
| `bionodulo/collab/` | Native Yjs collaboration, presence and access control |
| `bionodulo/provenance/` | Output metadata, workflow embedding and execution evidence |
| `bionodulo/ai/` | Assistant providers and research tools |

## Workflow execution

The editor submits a saved workflow to the API. Validation resolves its node
types and checks connections and execution readiness. The queue delegates to
the executor, which stages inputs, selects environments, executes nodes and
records outputs. WebSocket events carry progress back to the editor.

### One graph reading, one check before a run

Every layer reads a workflow's links and order through
`bionodulo/workflow/graph.py`: `edge_ref` accepts every link shape a workflow
writes, `topological_order` is the only ordering, and `WorkflowGraph` is the
view validation and the semantic check share. The bodies of loop and
try/catch nodes are found once, in `bionodulo/workflow/control_flow.py`; a
link from a body back into its control node is the next round's state, not a
cycle.

`validate_workflow` (`bionodulo/workflow/validation.py`) reports each error
as text in `errors` and, with a stable code, in `node_errors` (by node id) or
`graph_errors`; the codes are listed at the head of that module and in the
contract (`ValidationErrorCode`). `POST /api/runs` calls `validate_for_run`
before anything is queued, for a run and for a dry run, with the same
validation as `POST /api/workflow/validate`: a workflow that is not valid is
answered 422 with `errors`, `node_errors` and `graph_errors`, and the queue
never sees it. A node id that cannot name a folder, a registry definition and
a broken data contract keep their 400 answers. The assistant's `run_workflow`
uses the same check.

A link that is not an object or does not name both its ends is an error
(`invalid_edge`) at every level: the run would go on without it. A run of
selected nodes is refused too when such a link may have fed one of them. An
error of the code `cycle` carries `node_ids`, the nodes of one circle in link
order. The data contracts read a step's values in the order the run does:
what is set under `inputs` goes before params and widgets.

A subgraph's inner workflow has parameters of its own: validation checks its
`{{name}}` references against what it declares and `subgraph_seed`, and the
run and the dry run hand it its seed and nothing else
(`inner_run_parameters` in `bionodulo/execution/engine/subgraph.py`), so the
values a run is started with belong to the outer level.

Local execution, HPC submission and cloud workers have different runtime
requirements. The shared editor mode serves catalog and editing endpoints
without creating a local execution queue or loading user custom-node code.

### Mute and Bypass

The editor saves the two toggles under `node.ui` and templates under
`node.meta`; `node_flag` in `bionodulo/workflow/ui_nodes.py` reads both.

A muted node does not run and none of its outputs carries anything.

A bypassed node does not run either; it passes on what flows along its main
path and nothing else. The bypass rule is written once, in `bypass_assignment`
in the same module, and used by the run, the dry run and the semantic check:

1. A node class that declares `BYPASS = {output: input}` is bypassed exactly
   by that map: an output is filled when the input it names is connected. An
   empty map means the node passes nothing. An entry that names a port the
   node does not have is ignored and reported once in the server log.
2. A control-flow node (if/else, switch, gate, merge, the loop and try/catch
   nodes: a class that sets `ROUTES_FLOW`, `ALLOW_INACTIVE_INPUTS`,
   `EXECUTES_LOOP_BODY` or `EXECUTES_TRY_CATCH_BRANCHES`) passes nothing. Where
   its data would have gone is only decided when it runs.
3. Otherwise the main input is the first connected required port in
   declaration order, or the first connected port when no required one is
   connected. A parameter that was given a connection (a thread count, a
   sample name: an input the editor draws as a widget) is the main input only
   when no port is connected. The first output is filled from the main input
   when their declared types are compatible: equal, or the output type is a
   member of the input's union. `ANY` is a type of its own, so an `ANY` input
   fills only an `ANY` output. A list of T does not fill a T output and a type
   that only shares a name prefix does not either (an index is not the file it
   indexes). When the two are not compatible the node passes nothing at all.
4. Paired data: the inputs that directly follow the main input, are connected
   and declare exactly the main input's types continue the main run, and
   output k is filled from the k-th input of that run for as long as it
   declares exactly the first output's types. With two read files in, the
   first output carries R1 and the second R2. The run ends at a connected
   input of another type and at an unconnected input of the same type, so no
   output takes the input of another position. `FILE` and `ANY` ports and
   parameters are never paired this way: those types say nothing about what a
   port holds.
5. No other output is filled. A reference, an index, a database or a list of
   known sites connected beside the main input is never handed on as the
   result, and neither is a value typed into a widget.

The rule reads declarations, not meaning. A node whose first required port is
not its data path, or whose first output is not what its main input turns
into, says so with `BYPASS` (an empty map when nothing should pass).

A subgraph node has no class: its ports are the rule's ports, every input
port counts as required, and an output is first paired with the connected
input of the same name before 3 to 5 apply to the ports that are left.

Every output that is not filled carries nothing. Bypassing a step whose
output is another kind of data than its input (a variant caller, an aligner)
therefore skips the steps behind it, visibly, instead of handing them the
input under the output's name.

Each bypassed node writes one line to the run log (level `info`) that names
every filled output with the connection its data came from and the outputs it
left empty, for example
`Bypassed trim: trimmed_r1 carries reads.r1, trimmed_r2 carries reads.r2; left empty: report`.
A node that passes nothing says why: which input was its main input and what
the first output needs, for example
`Bypassed clip: passed nothing on (main input input_bed is BED, output clipped_bam needs BAM); left empty: clipped_bam, primer_counts`
(or that its class passes nothing, that it is a control-flow node, that it
has no outputs, or that no input carries a value).
The `node_bypass` event and the node's result carry the same map under
`passed` (`{output: input}`), the event also the reason under
`why_nothing_passed`, `run_metadata.json` keeps the lines under `bypassed`,
and the dry run shows `passed` in the node's plan entry.

A connection that carries nothing skips its consumer. A node with a connected
input whose source was muted or skipped, or left that output empty, is skipped
with the reason `inactive_branch` and the connection that caused it. It never
runs on its own widget value, on a default or on an empty value instead. The
rule is the same in the outer graph, inside a subgraph, and inside loop and
try/catch bodies. A node class that sets `ALLOW_INACTIVE_INPUTS` (Merge) is
the exception: it runs on the inputs that did arrive, and is skipped like any
other node only when every connection it has carries nothing. Its skip then
names a connection that a mute or a bypass emptied, directly or through nodes
skipped because of one, whatever the order of its edges; only when there is
none does it name the first connection (a branch that was not taken).

A link can also carry nothing although its source ran: that step did not make
the output, or it failed and the run went on. Then the consumer runs on the
value it holds itself for the input, and an input that gathers a list goes on
with the values that did come. The step's log warns about both and names the
input and the link (`links_without_a_value` in
`bionodulo/execution/engine/inputs.py`); `run_metadata.json` keeps the same
sentences under that name for the stored log. The error output of a step that
did not fail is empty as it should be and gives no warning. Before a step
starts, the engine compares
its required inputs with what it got (`inputs_without_a_value` in
`bionodulo/execution/engine/inputs.py`), and one without a value stops the step
with a sentence that names the step, the input and the link. An input that
takes a value of any kind (`ANY`) takes none as well: If chooses on it, and a
step behind the error output of another one learns from it that nothing failed.

A node in the body of a loop or try/catch node is run like a node of the
outer graph. One pass through a body (an iteration, a parallel chunk, one
attempt of a branch) has a state of its own, and each body node goes through
the same stages on it (`BodyRunner` in
`bionodulo/execution/engine/control_flow.py`): mute and bypass, the retry
policy upstream of it, thread scaling, output validation, previews,
continue-on-fail and the run's events. A loop or try/catch node among the
body nodes runs its own body from there, at any depth, and its body nodes
belong to it alone. A step that two nested control nodes reach (a step of an
inner loop that also reads a value the outer loop's body made) belongs to the
innermost one and reads the values of the bodies around it. A node that a
control node reaches by itself belongs to that control node, never to a loop
that only pulled it into its body; a source that loops only pulled in belongs
to the outermost of those loops, and of loops side by side to the one whose
id sorts first. Only a step that two control nodes side by side both reach by
themselves still goes to the one listed first. A control node
waits for every step its body reads, at any depth, in the outer graph and
inside a body. A try or catch branch inside a loop pass sees that pass's loop
state and pass number. A step in a body that reads an output of its own
control node which exists only when that node has ended (`results`, `count`,
`error_info` and so on) is refused by validation, the plan and the dry run,
with a sentence that names the output to use instead: `iteration` in a loop,
`try` or `catch` in a branch (`_reads_of_own_results` in
`bionodulo/workflow/control_flow.py`). Another link into the same input makes
up for it, unless the input gathers a list, which would come out short.
Control nodes that each sit in the other's body are refused as a cycle, by
validation and by the plan, and a dry run fails for a body that cannot be
ordered, naming its control node. Validation and the plan
read the bodies from one function (`control_bodies` in
`bionodulo/workflow/control_flow.py`) and order the outer graph and every
body by the same links, so they refuse the same workflows, whatever the order
of the node list and the edge list. A try/catch node fails, before any of its
steps runs, when one of its branches cannot be ordered: that is a fault of
the wiring, not a failed attempt for the catch branch to handle. A body node
always runs: a result cached for one pass is not replayed for another. What a
failed pass means is the construct's own
rule: a foreach ends, or with `stop_on_error` off collects an error entry; a
parallel_for counts a failed chunk; a while loop fails; a try/catch retries
or runs its catch branch.

A step that a retry policy runs again starts in the folder as its first
attempt found it (`bionodulo/execution/engine/attempts.py`): what the failed
attempt left is removed, and its `*.log` files move to `attempt-1`,
`attempt-2` and so on in the step's folder. Of a subgraph that is tried again
only the steps that did not finish are cleared. The result of a finished step
is stored at once, so another step may be using its files by then, and the
next attempt replays it. A finished step in the body of a loop runs again, and
so does every step of a forced run; its folder is emptied just before that,
unless a result stored after it may lead to its files. The results of a forced
subgraph are stored once no further attempt will write in those folders.

A step that was at work when its cloud machine was taken away starts in a clean
folder by the same rules, on the first attempt too: a tool that finds its own
half-made folder refuses it, or takes the half for its own work. Only the worker
asks for this (`takes_over` of `WorkflowExecutor`), because only there a step's
folder can hold something before the step begins. A node class whose tool goes on
from the files it left says so with `GOES_ON_FROM_OWN_FILES = True` and keeps
them. No shipped node does.

What a stored result leads to is never written over. The result stays good for
its key as long as its files are what the step left ("What a stored result must
hold"), and other steps and runs may be reading them. So a step that runs again where it ran before (with another key, because
a step before it gave something else this time, or without one) works in a new
folder beside the old one, `<step>-run2`, `-run3` and so on, whenever a stored
result can lead to the old files: its own, or one stored after the step had
finished, which may name them, link to them or list them. The log says so, and
`folder` in the step's entry of `run_metadata.json` names the new folder, also
when a later attempt replays the result that was made there. A subgraph, loop
or try/catch node keeps its own folder, because the steps in it are judged one
by one.

A run whose folder is already there (a cloud run started again on another
machine) reads from the cache, once, which folders of all runs the stored
results lead into (`CacheStore.folders_in_use`). There only a step whose files
such a result names or links to moves, also when the files themselves did not
come along: written again under the old name, they would pass for the old
result. The passes of a loop are written again in place, so the disk does not
hold them twice. A Sub-Workflow step starts a run for every item
of the loop it stands in, each under the same id. From the second on each gets
an id of its own (`<run>_sub_<step>-run2`), and with it a folder and a record,
so a step that looks for the folder of its run finds its own. Such a run never
begins in a folder that is there already: on another machine it could be the
one of another item, because a Parallel For starts its items in any order.

A run that takes longer than `timeout_seconds` of its step is stopped, and only
that step fails (`run_within` in `bionodulo/execution/engine/scheduler.py`):
the run inside has a cancel event of its own, which follows the one of the run
around it. A retry policy, continue on failure and a catch branch then act as
after any other failure. In the same way a step that says it was cancelled in a
run nobody cancelled has failed.

Stop reaches a step in one of two ways. A tool or a run inside the step is
ended by the stop itself. A step that only waits, for a clock, a file or an
answer from the network, is broken off by the engine half a second later
(`until_stopped` in the same file, for every step whose `run` awaits), in a
body, a group and a Sub-Workflow as on the top level. The step needs no code
for it, so this holds for a custom step too; one that has something to put in
order watches `context.cancel_event` or uses `finally`. A step is not broken
off while a worker thread of `asyncio.to_thread` or a program is at work,
because these would go on writing into the folder of a run that has ended:
long work in a thread still holds up Stop until it is done. What a step
returns or raises after it was broken off does not count: it is cancelled, not
failed, no catch branch or retry policy acts on it, and nothing is stored.

The run of a Sub-Workflow step lies beside the run the step belongs to, and
only its record ties the two together: `started_by` in its `run_metadata.json`
holds the id of that run, the folder of the step in it and the time. It is
written before the first step starts, because the cloud worker saves the files
of a run that is still at work. The worker follows this record from each
folder in `runs` back to the cloud run, through a Sub-Workflow inside another
too, and takes the files along: into the checkpoints, and into the results as
`<folder of the step>/run/`. What an id looks like never counts. (The README
of the worker, in the website repository, says what is left out and how the
run names it.) To the run around it the steps of such a run are like those of
a subgraph: their events have the scope `subgraph` and a `scoped_id` behind
the step's, and its start and end are not announced as that run's.

A loop, Parallel For or Try/Catch node in a group that is tried again works in
its old folder, where the passes of the failed attempt stay. The new attempt
may make fewer passes, or take other steps in them. `pass_record.jsonl` in the
node's folder says which passes the last attempt made and in which folder each
step of a pass worked (`PassRecord` in
`bionodulo/execution/engine/artifacts.py`). A try that failed is no longer in
the record of its Try/Catch. A step that walks through the
passes, as Campaign Results does, reads it with `recorded_passes` and leaves
the other folders out, together with those of steps the last attempt skipped.
A run from before the record has none, and there every pass counts.

A retry also takes back the previews the failed attempt registered. The editor
drops them when it hears `node_retry`, for the step and for every step inside
it; a finished inner step that is replayed announces its previews again.

A loop or try/catch node is skipped only when no node of its body would run
(or, bypassed, pass anything on). A muted, bypassed or skipped step never
keeps the steps beside or before it from running. When the body is skipped
this way, the skip names a link into the control node's result, or else a
body node that a mute or a bypass stopped, and the warning names that step
and every node skipped because of it.

A pass hands back one result, or none. With a link into the control node's
result input, it is the value that link carried in the pass, and nothing when
it carried none (its source did not run, or left that output empty). Without
such a link it is the output of the body's last step: the last node, in the
order the body runs, that no other body node reads. That step follows from
the graph alone, so muting or bypassing a step never makes another step's
output the result; when a body has several last steps, the run log says which
one is taken. A pass in which that step did not run, or that has no output,
has no result. No result is not an empty value: a foreach and a parallel_for
leave such a pass out of their results (a loop with an if/else works as a
filter), a while loop keeps its value, and a try/catch node has no `output`.
When no pass at all handed back a result, the control node's `results` (or
`output`) carries nothing and the nodes that read it are skipped with
`inactive_branch`, while its other outputs (`count`, `iterations`,
`error_info`) stay live; the run warns when a mute or a bypass is the reason.
A loop over no items hands on an empty list. A body's nodes are ordered by
the workflow's node list before they are sorted by their connections, never
by the iteration order of a set, so a run does not change with Python's hash
seed.

What a body node hands on exists inside its body only. A link from a body
node to a node outside that body carries nothing: the outside node is skipped
with `inactive_branch` (the dry run plans it so), and the run warns that the
step runs inside the control node and names what was skipped. The one
exception is a source a loop pulled into its body (a constant, a state
reader): it depends on nothing the loop hands out, so it also runs once in
the outer graph for the nodes that read it there. A source that the loop node
reads itself is an input of the loop and is not pulled into its body, and a
state reader that feeds its own loop node also runs once beside it, so the
loop has its items or starting value. A loop also pulls in what a pulled-in
source reads, and what that one reads, until nothing joins, whatever the
order of the edge list; a source that reads the loop node or one of its steps
stays outside. A source that runs in the outer graph takes along the
pulled-in sources it reads, whichever loop holds them, so it has its own
input there.

Every event about a node says where the node runs: `scope` is `outer` for a
step of the run's own graph, `loop_body` or `try_catch` for a body node and
`subgraph` for a node of a subgraph's inner workflow. An event from anywhere
but the run's own graph also carries `scoped_id`, the node's id behind the
steps it runs in (`loop@0003/align`, `guard@try-1/fetch`, `sub/align`,
`loop@0001/sub/guard@catch/notify`), next to the `loop_parent` and `iteration`
or `try_catch_parent` and `branch` it always had. A node id alone repeats
there, once per pass, so a progress count is made of the `outer` events; the
queue keeps live node states for those only. The names are declared in the
contract (`NodeScope`) and in `bionodulo/execution/events.py`.

A Sub-Workflow step starts a run of its own, which names places from its own
graph on. On the way out its events get the place of that step in front and
the scope `subgraph`, as if they came from a subgraph (`emit_from_own_run` in
`bionodulo/execution/engine/subgraph.py`). The start, the end and the refusal
of an inner run stay inside: the step that holds it fails and says why. A log
line from inside also carries `scoped_id`, without the pass of an inner loop.
The editor files lines, pictures and downloads of such steps under the ids of
the steps that hold them and their own (`sub/align`), so a canvas step with the
same id never shows them.

A subgraph's exported port carries nothing when the inner node behind it did
not run, or ran and left that output empty: a branch an inner if/else did not
take, or the empty port of a subgraph nested inside it, at any depth. A node
that ran and left outputs empty lists them under `inactive_outputs` in its
result, and the dry run does the same in its plan entry; the subgraph around
it reads them there.

A subgraph's ports are connections for the nodes inside it. A bypassed inner
node passes on what an input port feeds it, and an output port reads its
output like an edge does. The dry run plans this like the run: it tells the
plan of the inner workflow which inner inputs the subgraph's input ports feed
(a port with a connection, with a value set on the subgraph node, or named
`seed`) and which inner outputs its output ports read. What a port will carry
is not known before the run, so the plan names no value for it.

The run still ends `completed`, so it says what happened. Each skipped node
carries its reason and the connection that caused it. A warning is written
only when a mute or bypass kept something from running: the run log and
`run_metadata.json` (`warnings`) hold one line per muted or bypassed node that
names the outputs it left empty and the nodes that were skipped because of it.
A node gets that line when a node was skipped because of it, or when an output
it left empty is read by a node that is not muted itself (a Merge that ran on
its other inputs). A muted node whose outputs are read by muted nodes only
writes nothing, so a chain that is muted on purpose stays quiet. A subgraph gets
such a line for the ports a muted or bypassed node inside it left empty,
directly or through inner nodes skipped because of one, at any depth; its
result lists those ports under `withheld_outputs` next to `inactive_outputs`.
A branch that an if/else or switch did not take is ordinary control flow: its
consumers are skipped with `inactive_branch` in the same way, inside a subgraph
or outside it, and no warning is written.

### The environment a run's tools use

A workflow has one pixi environment, content-addressed by the packages its
tool nodes need at every level: the nodes inside its subgraphs count as its
own (`nodes_at_every_level` and `workflow_to_environment_plan` in
`bionodulo/environments/plan.py`). Install, `/api/manager/resolve`, the
readiness answer of `/api/workflow/validate` and the cloud worker provision
that one environment. A run decides once, from the workflow that was
started, whether its tools run inside it (`resolve_workflow_env`), and loop
and try/catch bodies and subgraphs at any depth use that decision. With
isolation `always`, a step that needs a package and would start its tool
while the environment is not installed fails there
(`ExecutionContext.run_command`), instead of taking the tool from the system
PATH. The failure is an error of its own (`EnvironmentMissingError`, stored
with the step as `error_code: environment_missing`), and no retry policy
repeats it, neither for the step nor for a subgraph that failed because of it:
nothing installs the tools while the run waits. The dry run says so beforehand:
the plan entry of such a step, at any level, carries `environment_missing`,
worded as a condition because a step that starts no tool is not stopped. A step
whose stored result the run would replay does not carry it. The editor names
these steps in the message of the dry run and in the console
(`web/src/features/runs/dryRunStops.ts`). Named environments, pins, existing
installs and committed locks are covered in
`docs/design/subgraph-environments.md`.

The id says which tools an environment has, not where they run. Committed
locks cover `linux-64`, which the cloud and Linux install, and for some
templates one or both kinds of Mac (`platform_support.py`). A Mac that no lock
covers gets a manifest for its own platform alone and solves it itself
(`needs_own_solve` in `plan.py`), in the environment folder of the workspace:
the committed manifests, which are compared byte for byte, never change by it.
When the solver refuses, `tools_refused_for` in `provision.py` finds every tool
in the way, the message of the installation names them, and the refusal stays
beside the environment for a week, so `/api/manager/resolve` answers
`refused_tools` and does not offer the installation again. Before the first
attempt it answers `own_platform`: whether every tool exists for this Mac is
found out by the installation.

Pixi itself starts with the
process's environment without its credentials, as a tool step does
(`bionodulo/environments/pixi.py`): an install may run a package's build
scripts, and a cloud worker provisions with its run token and storage keys in
its environment.

A workflow whose steps name no package needs no environment, whoever wrote the
steps, and is ready to run without one.

A builtin step's versions are decided by the tables in `constants.py` and
`tool_versions.py`. A step from the custom-node folder brings its own
(`bionodulo/environments/custom_steps.py`): a version it names, behind a name
in `REQUIRED_CONDA_PACKAGES` or in one of the version fields, goes into the
manifest and the environment id. Where a builtin step of the same environment
needs another version, or two custom steps name two, the plan raises a sentence
with both steps and the package. A step gets out of that by naming an
environment of its own (`ENVIRONMENT = {"type": "pixi", "name": "my-tools"}`).
Versions a step inherits from a builtin class do not count.

A `requirements.txt` beside the file of a custom step is about the app's own
Python, in which the step runs. `bionodulo/manager/requirements_file.py` reads
it as pip does and reports what is missing there with the command that installs
it. The app installs none of it.

A custom class the registry refuses, or that cannot describe its inputs, is
left out alone: the other steps of its file are loaded, and the log and
`import_errors` name the class and the reason.

### Result cache keys

A node's cache key (`CacheStore.compute_key` in
`bionodulo/execution/cache.py`) covers its type, parameters, inputs, the keys
of the nodes it reads from and what its input files and folders hold, never
where they are or when they were written. A file is keyed by a hash of all its
bytes (`strong`). In the default setting (`fast`) that holds up to 64 MiB
(`WHOLE_FILE_LIMIT`); a larger file is keyed by its size and a hash of its
first, middle and last MiB, so an edit between them that keeps the size is not
seen. For a file that a step of the workflow made, the key of that step says
that it is another one (see "What a step hands on"). Read from an NVMe disk without the help of the system's cache, 16 MiB
take 0.02 s, 64 MiB 0.08 s and 256 MiB 0.33 s; a network disk of 125 MB/s needs
0.5 s for 64 MiB. Every step that reads the file pays this on every run, a
cached one too, so the files of one step are read whole up to 1 GiB together
(`WHOLE_FILES_LIMIT`) and sampled beyond it.

The files are the ones the step opens, not the ones the text of an input
names from the folder the app was started in (the desktop app starts the
engine beside its program files, a cloud worker in the folder of the run).
`node_cache_key` in `bionodulo/execution/engine/node_policy.py`, which the run
and the dry run both ask, gets them from `values_read_for_key` in
`bionodulo/execution/engine/inputs.py`, and that resolves a file input with
the `resolve_file_paths` the run itself calls: a relative path from the
workspace first, then from the start folder. So `uploads/t.csv` and the full
path of that file give one key. `~/x` is read below the home folder, as the
steps that work in the app's own Python do. When a file input holds a relative
path that leads nowhere, the step gets no key: it runs, and what it says about
the missing file is never replaced by an older result.

One rule decides which inputs are file inputs (`file_parameter_names`, the same
types the check of the app's own files asks about): every type that names a
place, a union with such a member included. An input that takes a value of any
kind (`ANY`) is none, nor is a folder the step writes to, whose name is one in
the step's own folder. A name with no folder in front of it stays as it is,
because it is the default of many inputs that the tool finds by itself
(`BLOSUM62`). A path that is there only without the blanks around it is read
without them.

A file input may hold several paths with commas or line breaks between them.
For any other file it reads a node class says so
(`bionodulo/core/files_read.py`, read by `files_read_besides`):

- `FILES_IN_TEXT` names the inputs that hold a path inside a longer text, each
  with the shape of the text: `table.tsv:column`, a list in a text field, JSON,
  a command line. A relative path in it is looked for in the workspace too, and
  written in full into the text the step gets; only a command line or a script
  is handed on as it is written. The check before a cloud run names the file in
  such a text as well, except in a command or a script. It is not uploaded:
  the worker replaces whole texts only. The editor gets the shapes with the
  node's metadata (`files_in_text`), and
  `tests/fixtures/cloud_file_cases.json` keeps both sides in step.
- `FILES_BESIDE` names the inputs next to whose file the step reads others: the
  index of an alignment or a reference, or the files of a database that is
  named by what they begin with. A tool that makes a missing index itself has no
  entry, because its step would run once more after it did.
- `OTHER_FILES_READ` lists the rest, such as the files a sheet or a settings
  file names.

The content of each of these files is part of the key. What the key still does
not see: a file that only a script opens (one an R script reads by a name of its
own, or that a command finds with a wildcard), and an index the tool made beside
an input. When only such a file changed, force the step, or run once with the
cache switched off: the new result takes the place of the older one.

A folder is keyed by a sorted manifest: the relative name and size of each
file, the first 20,000 files listed and the number of files counted, with the
walk stopping after 200,000 entries. A sub-folder counts only through the
files in it, so a folder that differs from another only by an empty
sub-folder has the same key: a checkpoint in object storage holds files only,
and a folder restored from it after a spot reclaim comes back without its
empty sub-folders. A link to a folder is walked like a sub-folder, except one
that leads back to a folder it lies in. In `fast` mode the first 1,000 files of
the walk are also sampled (first, middle and last MiB), within 32 MiB of reads; in
`strong` mode every listed file is hashed whole. Modification times are not
used, so a folder downloaded again with the same bytes (a cloud run retried
after its machine was reclaimed) keeps its key and the finished steps are
cached. In `fast` mode a change that keeps a file's size is not seen when it
lies outside the sampled blocks or in a file past the sampling budget, and
nothing past the first 20,000 files is seen but their number. Measured on
Windows 11 with on-access scanning, warm: about 0.3 s for 20,000 small files
and under 50 ms for five 2 GB files.

At its end a run writes its workflow into its pictures and beside its other
results, after the steps that read them were keyed. The key leaves both out: a
PNG is read without its BioNodulo chunks (`embedded_workflow_span` in
`bionodulo/provenance/workflow_embed.py`), and in a folder
`<name>.bionodulo.json` is passed over when `<name>` stands beside it. So the
next run takes a step that read a picture or a result folder from the cache.
The head of every listed `.png` is read for this, also past the sampling
budget: about 5 s for 20,000 pictures.

A folder given under a parameter whose name says the node writes there
(`tmp_dir`, `out_dir`, `working_dir`, `intermediate_results_dir`,
`download_dir`, `cache_dir`, ...) is keyed by its path only: its content
changes with every run. A node class corrects the name rule with
`WRITTEN_DIRECTORY_INPUTS` or `READ_DIRECTORY_INPUTS` (sets of parameter
names); a small table in `cache.py` does it for builtin nodes whose name
misleads (the VEP `cache_dir` and the BUSCO `download_path` are databases the
node reads).

A step that needs packages is also keyed by where its tool comes from
(`result_cache_key` in `bionodulo/execution/engine/env_prefix.py`). When it
runs in the workflow's environment, and always under isolation `always`, its
key also holds its own packages, their pins and the named environment
(`node_environment_identity`), but not the environment id, which covers every
tool of the workflow: adding another tool keeps the finished steps. Custom
steps in one environment share the versions any of them names, so the pins in
the key of a custom step are those of the workflow's plan. A result
made with a tool from the system PATH keeps the key without them, so it is not
replayed once the workflow's tools are installed. The other way round, a
result of the environment is still replayed under `auto` while the workflow's
environment is not installed, which is the state after every added tool.
Steps that declare `litellm` are left out: they ask a model from the app's own
Python, so the environment does not change their answer, and asking again may
cost money. A declarative CWL step brings its own runtime and is left out too.

The key does not say everything about a tool. A package without a pin counts
as "any version", so another solve of the same environment is not seen. A
result stored under such a free version does not say which version made it, so
giving the node a version of its own makes the step run once more, also where
the free solve happened to pick that very version. A
result from the system PATH does not record which version was there. A step
that names no package (Generic Command, and tools a person installs, such as
Cell Ranger) keeps its key when the environment is installed: force it, or
clear the cache, to run it again.

#### What a step hands on

The samples of a large file or folder do not show every change, so the key of a
step also holds the keys of the steps before it. A step whose own result is not
stored hands on a key as well, so the chain ends only at a step that reads from
no other one (`bionodulo/execution/engine/made_from.py`).

| The step | hands on |
| --- | --- |
| ran or was replayed, with a result in the cache | its key |
| was run again on request | its key, or what the rows below say, and which making of it this is |
| is a subgraph | for each output port the key of the inner step behind the port; for its folder a digest of all inner keys |
| is a loop or a Try/Catch | a digest of its own inputs and of every step of every pass, or of the last try and the catch |
| stands in a body, or always runs (a CWL step, a Sub-Workflow) | what it was made from: its type, version and settings, the files from outside the run it reads, and the keys of its links |
| is bypassed, or hands an input on unchanged (`PASSES_ON`: Checkpoint, Timer, Resource Monitor, Provenance, Memoize, Cache Control, Retry, Pause) | the key of what came in |
| is restored from a checkpoint | what the Checkpoint handed on when it saved the value |
| always runs and has no link in, such as an input step | nothing: it is known by the content of what it hands on; once a person had it run again, its settings and which making it is |
| runs without a key of its own, because a file input leads nowhere or its `IS_CHANGED` fails or gives NaN | what it was made from, as for a step in a body; after NaN another key in every run |

What comes into a subgraph through a port brings its key along. In a loop each
pass has one of its own: the place of its items in the list, or what the passes
before were made from. It does not hold the settings of the loop, so a subgraph
in the body keeps its results when the number of rounds grows. Items typed into
the loop have no key and are known by their content, so one more item leaves the
others alone. Something without a key adds nothing to the key of the step that
reads it: the steps inside a subgraph that an input step feeds have the key they
always had. A file over 64 MiB that a CWL step makes from typed values alone,
without a link, is still known by its samples only.

What comes into a Sub-Workflow through a link to `inputs` is written into the
text of its workflow, where each `{{name}}` stands. The steps whose text was
filled in, at any depth, take the key of that link into their own, and so does a
subgraph in a body whose loop has such items (`FilledIn`). The other steps of the
workflow do not: they keep their results.

A key that says only part of a value does not stand for it: that of an input step
that was run again, that of a text a Sub-Workflow step has filled in, and one for
several links of which not every one has a key (`says_it_all`). The step that
reads the value counts its content as well.

A result made from a key alone cannot tell two makings of one step apart. When
a person asks for a new result (the cache is off, or the step is forced), the
key is worked out but not looked up. The new result replaces the older one, and
the steps behind it get another key from then on
(`CacheStore.made_again` and `key_for_readers`), so what was made from the older
result is not found for the new one. This does not depend on an older result
being there, and the note stays when a result is dropped because its files are
gone. A step without a stored result (a loop, a Try/Catch, a step that always
runs, one without a key of its own) notes the new making in the same way, under
the key it hands on. An input step has none, so its type and settings stand for
it there; until it is run again on request nothing is noted and nothing handed on.

This holds at every level: a forced loop, subgraph or Sub-Workflow runs
everything in it again. The steps in a forced body note their new making only
when the body holds, at any depth, a subgraph or a Sub-Workflow, whose steps have
stored results. In any other body the loop does it for all, so a loop of many
passes leaves one note.

When a step fails, its older result is gone all the same; when the run is
stopped, it stays. A step the run never came to, because another one failed
first, keeps its older result too, in a body as well as outside. A Cache Control
step keeps a store of its own, with its own switch (`force_refresh`), and is not
touched by this.

#### Going on from a checkpoint

A run that goes on from a checkpoint leaves out the steps before it. A loop has
no key that could be looked up, so the Checkpoint step writes into its file what
the keys of those steps are made of (`made_from`, see
`bionodulo/execution/engine/resume_check.py`): the definition of every step at
every level, where its tool came from, and each file from outside the run that
was read on the way, with its fingerprint. A run that fails keeps the same in
`run_metadata.json` for the steps beside the checkpoint. When the new run starts,
all of it is worked out again and compared:

- **Chosen by the app** (Retry of a failed run, `on_interrupt = auto_resume`).
  When something changed, the next earlier checkpoint is tried, and when none
  fits the run starts from the beginning, where unchanged steps come from the
  cache. The queue names the candidates (`resume_checkpoint` and
  `resume_earlier`), and the engine decides, because a run may wait in the queue
  while a file changes. A checkpoint of an older version, without such a
  record, is not used.
- **Chosen by a person.** The run is refused with a sentence that names what
  changed. Running the changed steps again unasked could take days, and handing
  on the saved value would be wrong. A change behind the checkpoint does not
  matter. A checkpoint without a record is used, with a warning in the log.

The log says in each case where the run starts and why (`start_notes`). A step
that draws a random number is the same for this check, whatever it would draw
now.

### Packed files that break off

bwa, minimap2, kallisto, hisat2, seqtk and others take the place where an
interrupted download breaks off for its end and leave with exit code 0. So
`check_files_brought_in` in `bionodulo/execution/engine/node_runner.py` has every
packed file from outside the run read to its end before a step runs
(`bionodulo/nodes/packed_files.py`), and the input steps do the same with what
they download. It is asked before a stored result is handed on as well, and
before a run goes on from a checkpoint: a result made from a broken file before
this was checked does not come back. The key of the step does not move, so a
result of a whole file does. A dry run reads no file to its end.

- **Which files.** Those the key of the step holds, and the packed files in a
  folder it is given, found there by their names. Left out is a file in the
  folder of a step that came through a link: a finished step made it. A path that
  a person typed counts wherever it leads, because the run it lies in may have
  been stopped while the file was written.
- **Once.** gzip takes about 20 seconds for a packed gigabyte. What was found is
  kept by path, size, times and inode, in memory and in the store of results.
  Steps that need a file at the same time wait for one reading, and the files of
  one step are read side by side, on as many cores as the step has threads.
- **bgzip** ends a file with an empty block. One that ends so is not read. One
  without it that is whole otherwise gets a warning in the log of the step: it
  may have broken off between two blocks, but some instruments write whole files
  that way.

### What a stored result must hold

A stored result is handed on only while its files are what the step left. The
key does not say that: a person can delete half of an output folder or save a
table again, and a cloud machine can go away while it saves. So each result
also holds a note of its files (`files_of_result` in
`bionodulo/execution/cache.py`): for every output that is a file, and for every
file in an output that is a folder, the size, the modification time and, for
files up to 64 MiB, a hash of the content, for up to 1,000 files and 256 MiB of
one result. A link in a folder is noted with where it leads and the size there.
Only what lies in the folder of a step of some run is noted. An output can be any
path, the data folder of a person or the root of a disk included; such a path
counts while it exists, and the content of what a step was given is in its key.

`why_not_whole` compares the note with the disk each time the result is looked
up, in a run and in a dry run. A file that is gone, that differs, or that was
added to an output folder makes the step run again, and its log names the file.
The same size and time is taken for the same file. When only the time differs,
the content decides where it was noted; a file without a noted content counts
as changed then. On a cloud worker the noted content is read in any case. The
key of the step does not move, and the steps behind it are found as before.

What the application itself adds later does not count: the workflow in a picture
and beside a result (`<name>.bionodulo.json`), which a run writes at its end. An
empty sub-folder does not count either, because no checkpoint can hold one. Nor
do the files that looking at a folder leaves there: `.DS_Store`, `Thumbs.db`,
`desktop.ini`, `._*`, and the locks of LibreOffice and Office (`.~lock.*#`,
`~$*`); any other hidden file counts. The key of a step that reads the folder
still counts every file in it, these included. A tool that writes an index into
an *output folder* of the step before it does change that result: the step
before runs once more in the next run.

The check costs less than the key of a step that reads the same files. Measured
on Windows 11 with on-access scanning (Linux in brackets): 20,000 files 0.13 s
(0.2 s), one file of any size 0.2 ms. Making the note right after the step takes
0.6 s (0.3 s) for 20,000 small files and 0.24 s (0.2 s) for 256 MiB of content.
Files are listed and read in a worker thread.

A result stored by an older version has no note. It is accepted while its paths
exist, as before, because making all results of a person again could take days;
when it is used, its files are noted. A result that is not whole stays in the
cache until the step has made a new one, because its files may be on a disk that
is not mounted. One without a note is dropped as soon as a path is gone.

What the note does not see: a file that is no output and does not lie in an
output folder, such as an index beside an output file, and what a step wrote to a
place outside its folder.

### Indexes shared between cloud runs

With `REFERENCE_CACHE_BUCKET` set, seven steps look in a bucket for a finished
index before they build one, and store the one they built
(`bionodulo/execution/reference_cache.py`; the run path is in
`CommandNode.run`). All users share the bucket, and nobody looks at an index
again before reads are aligned against it, so its id has to say exactly what it
was made from. `compute_ref_id` makes it from the SHA-256 of every byte of
every file, in the order the tool gets them, from the version of the tool and
from each setting that changes the index. The masked version of a genome has
the name and the size of the unmasked one, so neither counts, and a sampled
hash as in `fast` above would not do either.

| Step | Files | Settings in the id |
|---|---|---|
| `star_index` | `reference`, `gtf` | `genome_sa_index_nbases`, `sjdb_overhang` |
| `hisat2_build`, `bowtie2_build` | `reference` | none |
| `bwa_index` | `reference` | `algorithm` |
| `salmon_index`, `kallisto_index` | every file of `transcripts` | `kmer` |
| `cellranger_mkref` | `fasta`, `gtf` and their names, which the reference records | `genome_name`, `ref_version`, `memory` (it decides how much of the suffix array STAR leaves out) |

`threads` is in none of them: it says how the work is divided, not what is
made, and with it two machines would rarely share an index.

The version is what the program answers when it is started the way the step
starts it (`TOOL_VERSION_COMMAND` and `TOOL_VERSION_PATTERN` on the class), not
`VERSION`, which is the release the step was written for. Without an answer,
or when a file cannot be read, there is no id, and the step builds its index
and leaves the store alone. The files are read a second time before an index is
stored; when one changed during the build, it is not stored.

An archive carries a list of what was packed and the id it was packed under. It
is unpacked in a folder of its own, compared with that list and only then given
its name, so a cut-off archive, one that belongs to another id or one with a
link that leads out of the folder is a miss: the step builds the index and
stores it again.

**An index is checked before it is stored and when it comes out.** Each of the
seven steps does it in `VERIFY_OUTPUTS`, which `CommandNode.run` calls on both
ways; a check after `run()` returns comes too late, because the index has been
stored by then and every later run is given it instead of building. A stored
index that fails the check is dropped, also from this machine's folder, built
again and replaced.

| Step | A finished index has | Where that is written down |
|---|---|---|
| `star_index` | `Genome` and `SA` in the sizes that `genomeParameters.txt` names, `SAindex`, `chrName.txt`, `chrLength.txt`, `chrStart.txt`, `chrNameLength.txt`, `exonGeTrInfo.tab`, `exonInfo.tab`, `geneInfo.tab`, `transcriptInfo.tab`, `sjdbInfo.txt`; `sjdbList.out.tab`, which may be empty | STAR 2.7.11b, `source/`: what `Genome_genomeLoad.cpp`, `Genome.cpp`, `Transcriptome.cpp` and `sjdbInsertJunctions.cpp` read |
| `hisat2_build` | `.1` to `.8`, all `.ht2` or all `.ht2l` | HISAT2 manual, "The hisat2-build indexer" |
| `bowtie2_build` | `.1` to `.4`, `.rev.1`, `.rev.2`, all `.bt2` or all `.bt2l` | Bowtie2 manual, "The bowtie2-build indexer" |
| `bwa_index` | the FASTA, `.amb`, `.ann`, `.bwt`, `.pac`, `.sa` | BWA 0.7.19, `bwtindex.c` and `bntseq.c` |
| `salmon_index` | `info.json` with a readable format, `index.ssi`, `index.ssi.mphf`, `index.ctab`, `index.refinfo`, `refseq.bin`, `refseq_offsets.json`, `duplicate_clusters.tsv`, and `index.ectab` when `info.json` says so | Salmon 2.3.4, `crates/salmon-index/src/lib.rs` |
| `kallisto_index` | one file whose parts all end inside it. Kallisto does not notice a full disk and exits with 0 | Kallisto 0.52.0, `src/KmerIndex.cpp` |
| `cellranger_mkref` | `reference.json`, `fasta/genome.fa`, `genes/genes.gtf` or `.gz`, and `star/` as for STAR | Cell Ranger 9.0.1, `check_refdata` in `lib/python/cellranger/preflight.py` |

**Nobody gets the folder names of the person who built it.** STAR writes its
command and the paths of its files into `genomeParameters.txt` and moves its
log into the index; Cell Ranger's `star/` has the first of the two. The archive
gets neutral names in their place and no log (`SHARED_CHANGES`,
`star_genome_without_paths`); the index in the run's own folder stays as STAR
made it. The other five write no path. As a net under this, an index with a
text file (up to 16 MiB) that still names a folder of the run or of an input
file is not stored, and the log says which file.

**A program of a tool maker is compared with a checksum.**
`external_binary.py` downloads programs that no conda channel has. The archive
is unpacked only when it has the SHA-256 in `PROGRAM_SHA256`, or for a node
outside this app the `sha256` in its `ENVIRONMENT`; the step stops with a
message otherwise. The store holds the maker's archive as it came, so the same
number answers for the store and for the maker, whoever wrote the entry. A new
version of a program needs its number, and a test names the program without
one.

What the store itself does not know is who made an entry. All workers write to
it with the same key, and a worker stores what lies in the step's folder, so
these checks find an unfinished or a foreign file, not an index that somebody
changed on purpose.

An id reads `<tool>-v2-<64 hex digits>`. Raise the number (`_ID_RULE`) when the
rule changes. Entries of the first rule, which went by name and size, read
`<tool>-<16 hex digits>.tar.zst` with one of the seven tool names in front
(`star`, `hisat2`, `bowtie2`, `bwa`, `salmon`, `kallisto`, `cellranger`). They
are never read again and can be deleted; `extbin-...` entries are the archives
of tool makers and stay in use.

A step that is to share its result overrides `reference_cache_id`, names the
two version attributes and checks its result in `VERIFY_OUTPUTS`. `tests/execution/test_reference_cache_identity.py` holds
one row for each such step and fails for an input that is neither in the id nor
listed as one that does not change the index.

### Tool commands and the shell

A tool node (`CommandNode`) gives its command as a `COMMAND` template or
builds it in `render_command`. With `SHELL = True` the list is joined into one
shell command line (`_shell_join` in `bionodulo/nodes/command_node.py`, which
node code also calls for parts of the commands it writes itself). Shell
syntax that the node writes stays bare there: a token that is exactly an
operator (`|`, `&&`, `;`, `>`, `2>`), a redirection such as `2>&1` or
`>out.txt`, or a whole process substitution `<(...)`. A value is never shell
syntax: every input, parameter, list element and file name reaches
`render_command` marked as a value (`ValueText`, a `str` whose string methods
keep the mark), and a marked token is quoted whatever it looks like, so a
delimiter `|` or `;` reaches the tool as one argument. Text that joins a value
to the node's own text (`f"--sep={value}"`) is quoted as a whole. When a node
takes a value apart in a way the mark does not follow (`",".join`, an f-string,
`Path(value).name`, `shlex.split`) and the result has the shape of an
operator, the run renders the command once more with the value's syntax
characters (`; & | < > ( ) $` and the backtick) replaced by characters no
shell reads and compares the two renders token by token: a token that is an
operator only with the real value is quoted; one the node wrote around a value
(its own `<(zcat ...)` or `2>{log}`) runs only if the value's characters in it
are inside quotes. Otherwise nothing runs: the node fails with a
`NodeConfigError` that names the parameter. The preview of a dry run renders
the same way, and the command shown in logs is the one that runs, masked.

A `COMMAND` template fills a placeholder only for an input its type declares
(required, optional or hidden) and for `{output}`; another key a workflow
gives is no template value. In a shell template a placeholder that is a whole
token is a value; one inside a token makes that token a value, unless the
template writes the shell syntax around it: in `<(zcat {inputs.reads})` or
`$(cat {inputs.list})` the value is quoted inside the substitution, and in
`2>{output}/log.txt` the operator stays and its target is quoted. To write an
operator, a template writes it as a token of its own.

The executor alone decides where a step runs (see "Where a step works").

Shell text, a script or an option file that a node writes itself as one
string, without the join, holds no value as program text. A script or option
file is written by Python into the step folder in `PREPARE_EXECUTION` and the
command starts it by its path, never through a here-document: the ampvis2
nodes and `amplican` write their R script with every text value as an R string
literal (`r_string_literal` in `bionodulo/core/r_formula.py`), every number as
a number and every metadata variable name checked as an R name (ampvis2 may
read it as code; `ampvis2_setmetadata` indexes columns by string, so any name
works there); `anndata_manipulate`'s Python script reads its values from a
JSON file beside it; `allegro`'s option file takes a value only as one word of
its own format, anything else is refused naming the input; `bcftools_annotate`
writes inline header lines that are VCF meta lines (`##...`). The
`amrfinderplus` version-column script gets its values as arguments.
`krona_build_taxonomy` and `metaphlan_build_index` single-quote their paths
(the MetaPhlAn index must be a plain name), `artic_minion` writes its checked
sample name once inside its own quotes, and the preview of `astral` joins its
words with the engine's join. Not covered: a node that writes such text around
a value without one of these forms is quoted only as well as it quotes.

### Where a step works

Each step works in a folder of its own that the engine makes:
`<workspace>/runs/<run id>/<node id>`; for the nodes of a subgraph, the same
inside the subgraph's folder; for the steps of a loop or try/catch body,
`iterations/<n>/<node id>`, `parallel/<n>/<node id>` or
`try_catch/<branch>/<node id>` inside the folder of the step that runs the
body. A workflow cannot move it.

- The names the engine hands a node itself are not workflow values. A value
  a workflow gives or links under `output_dir` or `context` (`RUN_PLUMBING`
  in `bionodulo/execution/engine/node_policy.py`) is dropped before the node runs, at
  every depth: a parameter, the `{"value": ...}` form, a workflow parameter,
  a link, a subgraph port, a step of a loop or try/catch body. A type that
  declares an input of that name keeps its value. The run goes on; the
  step's log says once that the value was ignored, and `run_metadata.json`
  keeps the same line under `ignored_run_plumbing`. The CWL importers refuse
  a tool input of either name.
- A node id is the name of the step's folder, so it must be a plain name
  (`plain_name_problem` in `bionodulo/core/paths.py`): letters, digits,
  spaces, `_`, `-` and `.`, 1 to 128 bytes in UTF-8 (file systems limit a
  name in bytes or UTF-16 units, not characters); not `.` or `..`; no
  space or dot at either end; no Windows device name (`CON`, `NUL`, `COM1`
  and the like). That leaves out separators, the drive colon and control
  characters, and also quotes and every character a shell or a script reads
  as syntax: the folder's path ends up in shell, R and Python text that tool
  nodes write themselves, often unquoted. A space inside is fine: the editor
  names a node `<type>_<8 hex characters>`, and one type is called "Extract
  genomic DNA 1".
  Validation reports every node, at any level, whose id is not a plain name,
  and the engine refuses such a workflow before any step runs (`POST
  /api/runs` answers 400 with the same message). As a second line, a step's
  folder that resolves outside its parent folder (through a link an earlier
  step left in its place) is not used: the step fails.

The programs a step starts run in its folder, which the steps before it can
write. They get the server's environment without credentials, changed so
that an interpreter does not load start-up code from there
(`_tool_environment` in `bionodulo/execution/subprocess_runner.py`; an exact
environment, as a container gets, is used as given):

- R: `R_PROFILE_USER` and `R_ENVIRON_USER` name the person's own
  `.Rprofile` and `.Renviron` in the home folder when they exist, else an
  empty file, so R no longer reads those files from the working folder. A
  value the person set for the server, or that the node sets, is kept.
  `Rscript --vanilla` reads neither, as before.
- Perl: `PERL_USE_UNSAFE_INC` is not passed on, so `.` stays off `@INC`.
- The app's own Python in an HPC job is started with `-P`: the job runs in
  its submission folder, which would otherwise come first on the module path
  of `python -m`.

A program named without a path is never taken from the step's folder. Bash,
which runs a shell command on Linux and macOS, finds such a name on `PATH`
only, and the engine puts neither `.` nor an empty entry there (a folder it
adds for a vendor binary is absolute). On Windows the shell command a tool
step writes runs in Git Bash (below), which does the same. What a person typed
into Shell Command runs in cmd.exe there while no tool environment is
installed, and cmd.exe looks in its working folder first, with every `PATHEXT`
ending, so a `python.bat` or `sort.exe` there would start in place of the real program.
Every tool process therefore gets `NoDefaultCurrentDirectoryInExePath=1`
(Windows skips the working folder while it is set, to any value; a setting of
the person's or the node's, in any spelling, is kept), and the programs a
tool starts inherit it. A program started without a shell (an argument list)
was never looked up there: Windows searches the server's own folders, not the
child's new one, and `pixi run` searches `PATH`. So a script a step writes
into its folder is started by its path (`.\run.bat`, `bash run.sh`,
`python run.py`), on every system. `tests/test_windows_program_lookup.py`
plants such programs and runs each route.

A tool step writes its shell command for a POSIX shell: with single quotes,
`$`, `;` and line breaks. cmd.exe reads all of these in another way, so on
Windows such a command (a `PosixShellText`; `CommandNode.run` marks what it
renders) runs in Git Bash, in a tool environment and without one
(`bionodulo/execution/posix_shell.py`). Without Git for Windows the step stops
with a sentence that says so, unless cmd.exe reads the command the same way.
Git's programs do not read a Windows command line as other programs do: two
backslashes become one, and an argument ends without a word behind some 8,190
characters. `posix_shell_arguments` writes the command so that bash gets every
character of it. One change of Git Bash is left as it is: an argument that
looks like a path of its own (`/tmp/x`) becomes a Windows path for a program
that is not one of Git's, and scripts that use `mktemp` depend on it.

Not done for every Python tool: `PYTHONSAFEPATH` keeps the working folder off
the module path of `python -m` and `python -c`, but it also drops a script's
own folder, which a tool that imports a module lying next to its entry script
needs (SPAdes and QUAST are candidates). So the nodes that start Python in
their working folder set it for their own command only: AMAS, `python -c` and
here-documents (`nanoplot`, `sbol_design_import`, `sv_stats`,
`vcf_comparison`, AMRFinderPlus' version columns) and the scripts a node
writes into its folder (the AnnData nodes, CellTypist, Loom import, the
spatial and ESMFold script nodes; `ENV_VARS` for a node with one command, a
`PYTHONSAFEPATH=1` word before `python` in a shell command). Python 3.10 and
older ignore the variable, and some tool environments allow one (ESMFold
declares Python 3.9 or older, cell2location 3.10 or later, and a solve without
a lock may pick 3.10), so these starts do not depend on it. The code given to
`python -c`, `python -` and, for `python -m`, `runpy` begins by taking the
working folder off the module path (`python_code_start`,
`python_module_start` and `PYTHON_WITHOUT_WORKING_FOLDER` in
`bionodulo/core/paths.py`): Python adds that entry after start-up and imports
nothing from it before the code runs, and with `-P` or `PYTHONSAFEPATH` in
effect there is no such entry to take off. Isolated mode (`-I`), used before,
also dropped `PYTHONPATH`, the user's site-packages and `PYTHONUNBUFFERED`;
these starts keep them and add `-u`, so the log arrives line by line. A
script a node writes lies in a folder made for it on each run
(`script_folder_made` in the shell text, removed when the shell ends;
`new_script_folder` for the prepared scripts, which removes the folders
earlier runs made for that script) that holds nothing else, so the script's
own folder, which Python puts first, is not the step folder.
`anndata_manipulate` writes its script and its values file into such a folder
too, never into the step folder, where a link another step left would be
written through.
The app's own scripts (`ivar_removereads`, `ivar_variants`, `pangenome_gene`,
`pangenome_stats`, the conversions of alignments and bigWig tracks for
Circos) are started by their absolute path in
`bionodulo/nodes/scripts`, never with `python -m`, which also holds on an
older Python. A tool that starts a helper script by a relative name from its
working folder is a matter of its node.

### The app's own files are no step input

BioNodulo keeps its own files at the workspace root: the collaboration, audit
and document stores (`collab.db`, `audit.db`, `crdt_ystore.db`,
`crdt_docs.db` and their SQLite side files), `permissions.json`, and the
settings and config files (`_APP_STATE_FILE_NAMES` and
`workspace_secret_files` in `bionodulo/core/paths.py`). Before a step runs,
the engine reads every text its inputs hold, at any depth and in any shape (a
list, a mapping's keys and values, JSON text, a `file:` address, a path
object, the pieces of a list written as one text, the path in a text such as
`table.tsv:column` that the node class declares) and whatever the input's
declared type, and asks of each the places a reader opens for it: from the
workspace, from the server's working folder, from the step's own folder,
trimmed and with `~` expanded. The step fails, naming the input, when one of
those places is an app file by place or by file identity, or when an input
whose type names a place (a file or folder type, an input node's input, any
type that is not plain text or a number, an input the node does not declare)
is a folder that holds one, itself or through a link below it
(`refuse_app_files` in `bionodulo/execution/engine/inputs.py`;
`app_file_check` and `app_file_holder_check` in `bionodulo/core/paths.py`);
the walk of such a folder stops when the run is cancelled. The check is a second line against a workflow that names a store by mistake or by a shared template; it is not a sandbox: a command node can read what the user can.
It does not see a path inside a command line or a script, a path a tool
builds from two inputs, a pattern, a path inside a file a step reads, a
folder named in a plain text input or a folder the node writes to, another
file-system layer over the same disk, or a change between the check and the
step's own open.

### What a step writes and fetches

A tool node writes inside its own step folder, also where a workflow names
part of what it writes. The rules are in `bionodulo/core/paths.py`; a value
check is a `VALIDATE_INPUTS` message that names the input, a refusal while a
command is rendered a `NodeConfigError`, and either stops the step before a
command runs:

- An input that names an output file or folder (`step_path_problem`,
  `step_path`) is a relative name inside the step's folder: not empty, no
  absolute path, drive, UNC name, `~`, `..` part, colon or control character,
  and not the folder itself where a tool may clear it. S3 Download's
  `local_path`, the inputs of the generic seqkit, csvtk, taxonkit and seqfu
  nodes whose help names a file or folder the tool writes (`--out-dir`,
  `--out-bam`, `--stats-json`, `--report`, `--json`, `--count`, `--img`,
  `--image`, `--dup-num-file`, `--dup-seqs-file`), and a relative job store of
  Minigraph-Cactus.
- An input that becomes part of a file name (`file_name_problem`) is one plain
  file name: letters, digits, `.`, `-`, `_`, not starting with `.` or `-`, at
  most 128 bytes. Sample names and prefixes (artic_minion, pbsv, MELT, smoove,
  compleasm's lineage, ampliCan's FASTQ names, the split prefixes of seqkit,
  csvtk and unikmer) and a named cache. An output suffix (seqfu trim, unikmer
  grep) holds no separator, `:` or control character, and seqkit split's
  output extension only letters, digits and dots (`extension_refusal`).
  Galaxy element identifiers and folder
  names that honestly hold spaces (cat_prepare's folders) take the node-id
  rule instead (`label_refusal`). An mlst label is given to mlst as one quoted
  word, so it may hold every character a file name may hold
  (`E. coli (MG1655).fna`): no path separator, no character Windows refuses
  in a name, no control character, not starting with `-` or `.`, not ending
  with a space or a dot. Two inputs staged under one name are refused.
- A scratch folder (`scratch_place_refusal`) is a relative name inside the step
  folder, or the absolute path of an existing folder, outside the workspace
  and its run folders, the install, `~/.bionodulo` and the cache folder, with
  no hidden folder in its path. unikmer's `--force` is refused with a scratch
  folder outside the step (it would delete a `stdout.tmp` it may not have
  made); seqkit shuffle refuses a scratch folder that already holds the
  `<input>.fastx` it writes and removes; Toil's job store must be a new
  folder.
- S3 Download and Upload refuse extra aws arguments that send the transfer
  elsewhere (`--endpoint-url`, `--profile`, `--ca-bundle`, `--no-verify-ssl`,
  `--cli-input-json/yaml`), also abbreviated (the AWS CLI reads `--endpoint`
  or `--prof` as the full option), and any second source or target. They also
  refuse `--debug` in any spelling: it writes every request into the run's
  log, the session token among its headers. A bucket holds only what S3
  allows, so the anonymous download's host is always the bucket's.
- Memoize and Cache Control keep their stores in BioNodulo's own cache folder
  (the folder of the executor's result cache, `settings.cache_dir`);
  `cache_dir` is a plain name of a store there. A store is diskcache, which
  unpickles what it reads: a store in a folder someone else filled would run
  their code.
- A Checkpoint snapshot is written in the step's own folder; the manifest in
  `<workspace>/checkpoints` names it, and a resume reads JSON from it.
- A Workflow Trigger writes its record only as
  `<workspace>/workflow_triggers/<type>_<node id>.json`, refuses a
  `payload.workflow` that is not stored the way the editor writes a workflow
  (the assistant's check, `_shape_problems` in `bionodulo/ai/tools.py`), and
  says in the run's log, live and in the step's `stdout.log`, that the run
  installed or replaced it. A trigger starts its workflow only when due
  triggers are submitted (Runtime artifacts, Submit due triggers, or
  `POST /api/workflow_triggers/evaluate` with `submit_runs`).

The generic seqkit, csvtk, unikmer, seqfu and taxonkit nodes are written by
`scripts/generate_subcommand_nodes.py` from each tool's own `--help` page. The
help line of a flag decides its check (`written_name_kind`): a flag that saves
or writes to a file, or names an output folder, gets `step_path_refusal`; a
file prefix `file_name_refusal`; an output extension `extension_refusal`; an
output suffix the separator check; a scratch folder `scratch_place_refusal`,
with the tool-specific rules above. The generator writes these into
`VALIDATE_INPUTS`, so generating the nodes again keeps them;
`tests/test_node_generator_checks.py` generates every family again from the
kept help pages (`reports/node-expansion/generator-inputs.zip`) and compares
the result with the files in the repository.

The input nodes fetch an address with the guard of the HTTP Request node
(`bionodulo/core/netguard.py`): only a public address is reached. Loopback,
link-local, multicast, reserved and unspecified addresses and the cloud
metadata addresses (169.254.169.254, fd00:ec2::254, 100.100.100.200) are always
refused; private addresses, the shared address space 100.64.0.0/10
(carrier-grade NAT, Tailscale) and IPv6 site-local addresses are refused unless
`BIONODULO_ALLOW_PRIVATE_EGRESS` is set for the app. The check runs before the
request and before every redirect is followed. ftp is checked the same way: Python's ftplib makes
the data connection of a passive transfer to the address of the control
connection. Nothing sets the variable; the cloud worker does not. A file or
folder in the download cache (`<workspace>/.bionodulo/url_cache`) is used only
with the record the downloader wrote when it put it there, and only while its
content has the recorded digest (a hit reads the file once more); anything else
is fetched again. The record of a URL download lies next to it; the records of
example data lie in `url_cache/examples_data/.records/<category>/`, beside the
category folders, because such a folder is handed to a tool whole (a record an
earlier version wrote next to its file is moved there on first use). A folder
handed to a tool holds only what the downloader put there; the temporary file
of a download of one of its entries that another input node, run or app has
in progress is left alone while it is being written (and removed once it has
not changed for 15 minutes).

A workflow also names the addresses the Notification node and Workflow Trigger
post to (`webhook_url`, also when a secret holds it) and the mail server of an
email notification (`smtp_host`). The same guard and setting apply: every
request the webhook client sends is checked before it connects, redirects are
not followed (a reply that points elsewhere is a failed delivery), and a mail
server the workflow names is checked before the connection. A mail server set
in `BIONODULO_SMTP_HOST` is the operator's choice and is not checked, so a
relay on the machine itself stays usable; its port is the operator's too
(`BIONODULO_SMTP_PORT`, else 587), and a workflow's `smtp_port` other than that
or the input's default 587 is refused, so a workflow cannot point the
operator's relay at another service of that machine. The guard's refusal names the
kind of address it refused, and `BIONODULO_ALLOW_PRIVATE_EGRESS` only for the
kinds the setting allows.

A path is an address too: on Windows a mere look at `\\host\share\x` makes the
system sign in to that host with the person's account. A path that comes out of
a workflow, a request, a web page or the assistant's model is therefore judged
by its text before the disk is asked (`resolve_inside` in
`bionodulo/core/paths.py`): one on a share the workspace does not lie on is
refused. A drive letter is looked up, because it stands for a disk or share the
person connected, and then has to lead into the workspace. Opening and
validating a workflow looks at no such place; the first moment a share a
workflow names is read is Run (or Dry run), which the person starts.

Known limits: the guard resolves a name before the request and the request
resolves it again, so a name server that answers differently the second time
is not caught (as for the HTTP Request node). A record is not signed: a writer
that can put two chosen files into the workspace's cache folder can forge one;
the tool steps the survey found no longer can, and a code step runs code
anyway.

### Secrets in what a run shows and stores

Command text and error text are masked where they leave the engine, with
`redact_error_text` (`bionodulo/core/credentials.py`). The places are:

- the `[subprocess] Starting:` log event of every tool (`run_subprocess`), and
  the server log line of a command node;
- the messages of the command errors (`CommandExecutionError`, its
  out-of-memory form and `CommandCancelledError`);
- a failed node's reason and traceback: the `node_error` event, the durable
  run event, the node's result that the run queue keeps and
  `GET /api/runs/{id}` and `/api/history` serve, `run_metadata.json` (read by
  `GET /api/runs/{id}/logs` and copied into the RO-Crate), and the error
  outputs of a node set to continue on failure;
- the reason a try/catch node hands to its catch branch, the per-iteration
  errors of a loop and its `node_error` events, and a `queue_error`.

The cloud worker forwards the engine's events as they are emitted, so the
website stores the masked text too. What is not changed: the command that is
executed, the values nodes hand to each other, and a tool's own stdout and
stderr (its log files and their log events). A tool that prints a secret
prints it; the engine does not rewrite tool output. A password typed into a
node parameter is part of the workflow document, which a run keeps whole to
reopen and retry it; the credential store (`credential://`) keeps it out.

What a run writes about itself lies among its results, and of a cloud run
everybody in the team can read those. `TypedCredentials`
(`bionodulo/execution/known_credentials.py`) takes the passwords a person typed
out of `run_metadata.json`, of `sub_workflow_metadata.json`, of the file of a
Checkpoint step and of the log of a Batch Submitter: the values of
`workflow_parameters`, `input_overrides` and `inputs` that stand under a secret's
name, and those that a step uses under one. An input `item` of a Sub-Workflow
says nothing, but `api_key: {{item}}` in the inner workflow does. Two files keep
what was typed, because they are read for it: `sub_workflow_prepared.json`, from
which the application learns what to hide, and the `batch_job_<n>.json` of a Batch
Submitter, which is there to be run. The cloud worker puts neither among the
results when a password stands in it.

The copies a run writes into its pictures, beside its other results and into
its RO-Crate leave the same values out: the default of a parameter, the inputs of a
Sub-Workflow, also as JSON text, and a known password of at least eight characters
wherever it stands in the workflow. Besides that they hide what a person typed
under a secret's name
(`workflow_for_result` in `bionodulo/workflow/workflow_file.py`), and nothing
else, because a run refuses a `***` where a credential belongs: an empty value
stays empty, and a value stays when its input is known to hold no credential
(`ORDINARY_VALUES_UNDER_SECRET_NAMES`: the `key` of JSON Operations is a field)
or when it is the default the node class declares. Of an input nothing is known
about, as in a node a person added, the value is hidden.

The mask recognises a secret for certain: token shapes, an `Authorization`
or `Proxy-Authorization` header with any scheme or none (the scheme stays,
except Bearer; also in a printed Python dict, and with the credential in quotes
of its own: `Authorization: Token "x"`), the values of a `Cookie` header, also
behind an entry that is no pair (`Cookie: flag; sid=x`), and the first one of
`Set-Cookie`, a value after a secret keyword
(`--password x`, `DB_PASSWORD=x`,
`PGPASSWORD=x`, `DB_PWD=x`, a connection string's `Pwd=x`, `--passphrase x`,
`--pass x` and openssl's `-pass pass:x`, `DB_PASS=x`, `ASPERA_SCP_PASS=x`,
`SSHPASS=x`, `--account-key x`, curl's `--oauth2-bearer x`, and an option in
camelCase that ends in Token, Secret or Passphrase, or in Key after api,
access, secret, private or account: `--accessToken x`, `--clientSecret x`),
the password of `curl -u user:password` (also `--user`, `-U`,
`--proxy-user`), of `sshpass -p password` and on the flags of the programs
listed below (`mysql -px`, `docker login -p x`), URL user info (it ends at
the last `@` in front of the path) and the query of a signed URL. A bare
value ends at a comma that begins the next pair
(`user=alice,password=x,host=db`). A value may stand in escaped quotes, as a
request body does in a double-quoted command (`{\"password\": \"x\"}`).

A text is also read by its lines (`_mask_named_lines`). A YAML block below a
secret's name (`password: |`) is masked as a whole and reads as one line `***`,
and so is one word or one quoted string on the line below its name. `pass` and
`pwd` alone name a password beside a `user`, `username`, `user_name` or `login`
line: in the lines `name: value` or `name = value` of one column above and
below it, also behind `export` or `set`, with comments and deeper lines between
them, up to a blank line or a line without a name. A list belongs to the name
above it, also when its items stand in the column of that name (`roles:` with
`- admin` below it). They do too as a quoted
member (`{'pass': 'x'}`) and in a form body (`user=a&pass=x`). A yes or no, a
result (`passed`), a number and a path stay behind them.

In escaped quotes (except after sshpass), behind an authorization scheme, in a
cookie, on the flag of a program in a text, and in the forms of the last
paragraph a variable or a placeholder stays readable (`-p"$DB_PASS"`,
`Authorization: Token $TOKEN`): it is no
password, and the assistant can go on editing the script. The older forms
hide one as well (`API_KEY=$KEY`). An argument list that the text quotes as
Python prints it (the message of `CalledProcessError` and `TimeoutExpired`,
`f"{argv}"`, a tuple, `Path` and bytes items, the same list as JSON) is
masked with the rules of an argument list below. Checksums, plain queries,
paths, the shell's `pwd: /path` and `PWD=/path`, a file such as
`/etc/passwd`, a parser's `unexpected token: ATG`, `bypass`,
`--pass-through`, `--passphrase-file`, a VCF's `PASS` and `--sortKey` stay
readable. Masking takes time linear in the length of the text. Output
summaries use the broader `redact_secret_text`, which also masks every URL
query and long random-looking runs.

The lines of a log are masked as the one text they are, not one by one
(`redact_log_lines`): a password on the line below its name, a YAML block and
the body of a private key say nothing about themselves. The lines of one step
and stream belong together, and as many come back as went in; a line that holds
a mask may stand a line or two earlier than it was. A key that ends in lines
whose beginning was cut off is hidden up to its end. A JSON object or list
inside a line (`2026-01-01 INFO {"name": "API_KEY", "value": "x"}`) is read
member by member with the name rule, also one that is cut off, and what stands
around it stays as it is. The same goes for an object that a program prints in
another way: as a Python dictionary (`{'name': 'API_KEY', 'value': 'x'}`), in
escaped quotes (`msg="{\"name\":...}"`), over several lines, or with a raw tab
in a string, and as other languages print it: Node (`{ name: 'API_KEY', value:
'x' }`), Java (`{name=API_KEY, value=x}`, `EnvVar[name=API_KEY, value=x]`), a
Python class (`EnvVar(name='API_KEY', value='x')`) and a list of pairs
(`[('API_KEY', 'x')]`). There each value is masked in its place, and a value
that goes over several lines leaves as many lines with `***`. This holds for
what the assistant's model reads of a log and for what an MCP host reads of a
run (`mask_run`, below); the person sees the lines as the tool printed them.
Three limits: a value whose name stands on the page before is shown; so is a
page that lies wholly inside a private key; and the log text of a cloud run
names no steps, so a line of a step that ran at the same time may stand between
a name and its value.

The plan of a dry run is masked too: its parameters and inputs by name and by
text (`redact_value_tree`), its command with `redact_shell_text`, which keeps
the query of a URL and masks only a secret or a signature in it
(`https://h/x?db=n&sig=***`). In a command that is one string of shell text
the user name of a URL stays too (`https://user:***@host/x?db=n`); in an
argument list, which gets the rules of an argument list first, the user info
is hidden whole.

Masking comes before quoting. A command given as an argument list is masked
argument by argument (`redact_argument_list` in `credentials.py`), each as
the program gets it, so a value is masked to the end of its argument
whatever it holds (a quote, a blank, a line break):

- the argument after curl's `-u`, `--user`, `-U`, `--proxy-user` and after
  sshpass's `-p`, and the value attached to them (`-ualice:x`,
  `--user=alice:x`, `-px`);
- the password a program takes on a flag that no keyword names: attached to
  `-p` of the MySQL and MariaDB clients (`mysql`, `mysqldump`, `mysqladmin`,
  `mysqlimport`, `mysqlcheck`, `mysqlshow`, `mysqlslap`, `mysqlpump`,
  `mysqlbinlog` and their `mariadb` names: `-px`; a bare `-p` prompts and
  `-P` is the port); after `-p` (or attached to it) of the login command of
  `docker`, `podman`, `nerdctl`, `buildah`, `skopeo`, `oras`, `helm`,
  `crane`, `az`, `apptainer` and `singularity` (`docker login`,
  `apptainer remote login`, `helm registry login`), and of `synapse`; after
  `-P` of `unzip` and `zip`; attached to `-p` of 7-Zip (`7z`, `7za`, `7zr`,
  `7zz`); after `-k` and `-K` of `openssl`, and `pass:x` after its
  `-passin` and `-passout`; after the comma of `lftp -u user,x`; after `-a`
  of `redis-cli`; after the percent sign of `-U user%x` (also `--user` and
  `--username`) of the Samba tools (`smbclient`, `smbget`, `net`, `rpcclient`,
  `smbcacls`, `smbcquotas`, `smbtree`); after `-P` of `sqlcmd` and `bcp`;
  after `-p` of the MongoDB tools (`mongo`, `mongosh`, `mongodump`,
  `mongorestore`, `mongoexport`, `mongoimport`, `mongostat`, `mongotop`,
  `mongofiles`; a bare `-p` of `mongosh` prompts, so what follows it is read as
  the password only when it does not look like the next option); and the last
  argument of `htpasswd -b` (the options come first, `-C` and `-r` take a
  value, `-n` leaves the password file out and `-D` takes no password). Such a
  rule reads only the arguments of its program, and
  the program is the command: its first word that is not `NAME=value`, known
  by its base name (behind a path too, without `.exe`), or the command that
  a launcher runs: `env`, `sudo`, `doas`, `time`, `nice`, `nohup`, `setsid`,
  `timeout`, `stdbuf`, `xargs`, `ssh HOST`, `sshpass`, `docker` or `podman`
  `run IMAGE`, `exec CONTAINER` and `compose run` or `exec SERVICE`,
  `kubectl exec ... --`, `wsl` (after `--` or `-e`), `apptainer` or
  `singularity` `exec IMAGE` and `run IMAGE`, and `conda`, `mamba`,
  `micromamba` or `pixi` `run`; a container started with
  `--entrypoint` runs that program with the words after its image. A path or
  an argument that only holds a program's name switches nothing on
  (`find /data/mysql -print`, `docker run img tool login -p 4` keep their
  `-p`);
- the argument after an option that names a secret (`--password`,
  `--db-password`, `--token`, `--api-key`, `--passphrase`, `--accessToken`)
  and what follows its `=`;
- an argument that is `NAME=value` or `Name: value` with a secret's name
  (`PGPASSWORD=x`, `-ePGPASSWORD=x`, `--env=API_TOKEN=x`, `X-Api-Key: x`),
  to its end, and such a pair inside a list of pairs (`user=a&password=x`,
  `Server=db;Pwd=x;`, `host=db password=x`, `user=a,password=x,uid=1000`),
  to the list's separator;
- an argument that is an `Authorization:` header, to its end, whatever the
  scheme (the scheme stays, except Bearer);
- the user info of an argument that is a URL, or that ends in one
  (`--index-url=https://user:x@host/`).

What the text rules above find inside one argument is masked as well; the
argument after `-c` of a shell or Python (`bash -c`, `sh -lc`,
`bash -o pipefail -c`, `python -c`) is a script and is read with the text
rules and the URL rule only. To any other program `-c` is an ordinary flag
(`wget -c`, `pg_dump -c`, `git -c name=value`), and the argument after it is
read like any other. `display_command` in `subprocess_runner.py` then shows
the masked arguments as one POSIX shell line, on Windows too: an argument is
quoted like `shlex.quote`, one holding an apostrophe is written in double
quotes, the mask's asterisks need no quotes (`curl -u alice:*** URL`). That
line is for display only; the tool gets the list. The engine does the same
in the two places where it quotes a command itself: the argument list of a
shell node (`SHELL = True`), which it joins to one shell command line, and a
shell command that it wraps into `bash -c '...'` to run it inside an
environment.

A command given as one string (a node's own shell command, the generic
command node) is read with the text rules, like any error text. They read a
command line like a shell: a backslash line continuation joins lines, a
separator inside quotes does not end the command, a quoted password is
masked up to the quote that ends its word (`'it'"'"'s'` and `"it\"s"`
included), and an option quoted together with its value is read as one
(`'--password=two words'`, `'-ualice:two words'`). A quoted word that holds
`curl` is also read as the script it may quote (`bash -c '...'`,
`ssh host "..."`, the engine's `bash -c` for an environment), up to three
quotes deep: its own `&&`, `;` and `|` end curl's command, so
`... && pip install -U git+https://...` and `rsync -avu user@host:/in/ .`
after a curl in such a script are shown whole. A quoted word that names a
program with a password flag is read as a script in the same way, and such a
flag counts only where its program is the command, found with the launchers
listed above. In front of a command stand assignments, a prompt or trace mark
(`$`, `+`), a word of the shell (`then`, `exec`) or a word that ends in a
colon (`Command failed: mysql -px`), and in a log or a copied terminal a level
or what the program does (`INFO`, `Running`), a time, a tag in brackets, the
number of a history and a prompt (`ada@host:~$`, `PS C:\>`, `C:\Users\ada>`, and
that of zsh on macOS, whose parts are words: `ada@mac ~ %`, `ada@mac %`, `ada %`).
Such a word hides nothing by itself, but a sentence that begins with one and
then names a command loses the word behind its flag, as the command alone does
(`Error docker login -p to sign in`). A program may be named by its Windows path
(`C:\mysql\bin\mysql.exe -px`). Every exit that shows a
command reads the shown line with the text rules again (the runner, the
failure reason, the run's reason), so a line shown for an argument list is
one that the text rules leave as it is. Known limits of the text rules,
which hold for a shell string and for the text inside one argument:

- a secret that holds a line break is shown from the break on;
- `'NAME=two words'` (a name, not an option, quoted together with its value)
  and `'Name: two words'` are masked up to the first blank, because such a
  word may also be a whole command (`'PGPASSWORD=x psql -h db'`); so is a
  pair that is not the first thing in a quoted word (`'user=a&password=x y'`);
- the user info of a URL is not found when it holds a quote, a blank or an
  angle bracket;
- the value after an option and a blank is not masked when it begins with
  `-` (`--password -x`);
- a bare value ends at a comma that begins the next pair, so a bare password
  that holds a comma followed by a name and `=` (`--password=a,b=c`) is shown
  from that comma (a quoted one is masked whole);
- a flag and its value in one double-quoted word (`"-ualice:x y"`) is not
  read for curl and sshpass;
- a password that is quoted inside a script that is itself quoted
  (`bash -c 'curl --user '"'"'alice:x y'"'"' URL'` as text) is not found;
  the engine masks such a script before it quotes it;
- a printed argument list is read only when it is whole (an argument list
  cut off in a message is read as text), and one printed inside an item of
  another printed list is read as text;
- a password written exactly like a variable (`mysql -p'$ecret99'`) stays in
  the forms where a variable stays: quotes do not tell them apart, since
  single quotes inside a double-quoted script do not stop the shell;
- in an `Authorization:` line without quotes a plain word (letters in one case
  or capitalised) or a number of up to three digits stays, since such a line
  may be a sentence (`Authorization: Token expired`), and so does code
  (`authorization: request.headers.get(...)`);
- the user name in front of a quoted curl password is read up to 1,000
  characters;
- what no rule names is not masked: a value after `bearer` without the header
  name, SQL (`PASSWORD 'x'`), a password in the source text of a script, a
  name in camelCase in front of `=` or `:` (`accessToken: x`; as an option it
  is masked), a name that ends in `pass` without a separator (`PGPASS=x`,
  other than `SSHPASS`), `pass: x` with no user on a line beside it (a quality
  report counts with it), with one on the same line (`user=ada pass=x`,
  `{user: ada, pass: x}`), with a number (`pass: 123456`) or several words behind
  it, and as PowerShell, Perl and PHP write it (`$pass = "x"`), an XML element, a
  `netrc` file, a password as a positional argument of a call, `http -a user:x`,
  curl's `--cookie x`, a vendor's header whose name has no secret word
  (`Ocp-Apim-Subscription-Key`), the password that `smbclient` takes as its
  second word (`smbclient //srv/share x`), and a raw `/`, `?` or `#` in the
  password of a URL inside a text;
- a value below its name is not masked when it goes on over several lines or
  words without quotes, begins on the line of its name, stands in the column of
  the name, is an item of a list, or has a tag or an anchor in front of its block
  (`password: !!str |`); nor is an `Authorization:` header with its value in a
  block, or a name/value pair in YAML text (`- name: DB_PASSWORD` with `value: x`
  below it);
- a text whose line ends are written as `\n`, as Python prints a text inside an
  error, is read as one line, except for a JSON object in it;
- a name/value pair is read out of JSON and of the forms that Python, Node and Java
  print, but not: out of an object that follows a masked word without a blank
  (`Cookie: a=b{"name": ...}`); out of a dictionary whose first key is no text
  (`{1: 'a', 'name': ...}`), with the texts of Python 2 (`u'name'`) or with a value such
  as `<function <lambda> at 0x1>`; out of JSON with `//` comments or with colour codes
  between its members; out of a JSON line that Python quoted, when a password in it holds
  a quote; out of a group of credentials whose first member stands on the line of the
  group's name, behind another line of the log; nor, outside a log, out of bytes or a
  call (`{'password': b'x'}`, `SecretStr('x')`). A value of Java that holds a bracket is
  hidden up to it, and without quotes such a value counts in a script only between
  braces;
- a program is not found behind a logger's name or another word that is not
  listed (`INFO:root:mysql -px`, `Failed to run mysql -px`), nor behind a prompt
  whose folder holds a blank, nor behind one of several words other than those of zsh
  above (`ada@mac ~ $`, `root@mac ~ #`, `~ %`);
- of a password that a variable and a text in quotes make up, the text is shown behind the
  name of a secret (`--password=$PRE"x"`, `PGPASSWORD=$PRE"x"`), and the whole of it when
  the variable is a call (`mysql -p$(cat f)"x"`);
- in a search pattern with an unpaired escaped quote
  (`grep 'curl -u \"a:' f; mysql -p\"x\"`, `grep 'sshpass -p \"' f; echo
  \"{password: x}\"`) that quote pairs up with the one of the next command, whose
  password is shown (except sshpass's behind curl);
- of two addresses joined by `|` in one word the second keeps its password, and so
  does a cookie behind one whose value in quotes holds a blank (`a="x y"; sid=x`).

Limits in an argument list: the argument after a secret option is left alone
when it reads as the next option (`--verbose`, `-v`) or is yes, no, true,
false, none or null as a whole (`no Kq8Wj5` is a value, masked); an argument that begins with a secret's name is masked
to its end even when it is a command given to `ssh` (`ssh host
'PGPASSWORD=x psql'` shows `PGPASSWORD=***`); a URL password that holds `/`,
`?` or `#` is found only when what stands before that character is not a
host and port (`name:digits`, or an empty port). A rule of a program does
not reach that program behind a launcher the list above does not name
(`srun`, `mpirun`, `parallel`); a command given to `ssh` or a shell as one
argument (`ssh host 'mysql -px'`, `bash -c 'mysql -px'`) is read by the text
rules. Nor does it reach options run together with its flag (`mysql -vpx`,
`unzip -oP x`, the Samba tools' `-NU user%x`, `sqlcmd -EP x`); behind `ssh`,
an option written after the host is read as the command. sshpass and curl are
known by their word, as in a text, wherever it stands.

#### Credentials that are known

The rules above go by the text around a credential, and a program can print one
in any way. Most credentials of a run are known, though. What the assistant's
model or an MCP program reads leaves these out by their value, whatever stands
around them (`KnownValues` in `bionodulo/core/known_values.py`):

- what stands under a secret's name in the steps and the parameters of the run,
  with the parameters in the place of `{{ name }}`, and a credential inside
  another value of them (the password of a URL, a token in a command);
- the same in the workflows that its Sub-Workflow steps run, at any depth. The queue has
  no record of such an inner run (`<run>_sub_<step>`), so these are read from the
  `sub_workflow_prepared.json` that the step leaves in its folder before it starts one;
  and what is known of the runs around it, as its id names them, holds for an inner run;
- all of this for the run whose checkpoint this one started from, which its
  `resume_checkpoint` names, and for the one that run started from: the restored step
  hands on what the earlier run printed;
- the keys this application keeps: `api_secrets`, those in the user's settings, and
  the variables of its environment whose name is a secret's, or that hold an address
  with a password (`bionodulo/execution/known_credentials.py`).

A value is found as it is and as programs write it: with the escapes of a shell, of
JSON or of a printed Python text, also several times over, percent-encoded, as an XML
entity, in base64 (also inside a longer text such as `user:password`), printed in
pieces, split over a line end, with colours in it, and cut off where a text was cut.
Such a mask only adds to the rules: what they hide in the text as it was stays hidden.

Not hidden by its value is one of fewer than eight characters, a word that says nothing
(`password`, `administrator`, `postgres`), the name or the path of a file, what is written
as a reference (`$NAME` in capitals, `${name}`, `{{ name }}`, `credential://name`), an
input that is known to hold no credential (`ORDINARY_VALUES_UNDER_SECRET_NAMES`), and a
step's default. The rules above still read what stands around it.

| Who reads | How | Where the values are known |
| --- | --- | --- |
| the assistant's model | `tool_result_for_model` (`bionodulo/ai/tools.py`), for every answer about a workflow, a run or a file | the open workflow, the runs it read about this turn, the keys of this application |
| an MCP program, a local run | `GET /api/runs/{id}`, `/api/runs/{id}/logs`, `/api/queue` and `/api/history` with `reader=program` (`bionodulo/api/program_readers.py`) | the run, the keys of this application |
| an MCP program, a cloud run | `GET /api/runs/{id}` and `/api/runs/{id}/events` of the website with `reader=program` | the run's parameters, the workflow as it is saved now, the keys the worker was started with |

The MCP package and the website's MCP server ask for `reader=program`. The process that
knows the values leaves them out of its answer, so they are never sent, stored or logged
for this. A person's editor asks without it and shows the log as the step printed it.

What can still show: a password that nobody typed into the run and that this application
does not keep (one a step reads from a file, makes itself or gets over a link from another
step), where the rules do not recognise it either; a run that was deleted from the history,
also for a run that started from its checkpoint, and a checkpoint given without the id of its run;
on the website a password that was taken out of the workflow after the run began, and one
that is typed only into another workflow which a Sub-Workflow step runs; and a
known value in a form not listed here (hexadecimal, compressed, one letter on each line, a
word of a log between its two halves).

### What the editor knows of a run

The event socket (`/ws`) sends a snapshot of the run queue first, and again in
place of a backlog a slow client could not take: the waiting runs, the running
ones with the state of their steps, and the time it was taken. In the editor
(`web/src/features/runs/runSnapshot.ts`) it replaces what was known of those
runs, so a page loaded during a run, a dropped connection and a lost backlog
end in the same state. A step's event stamped before the snapshot adds its
times and outputs and leaves the step's state alone.

The snapshot says nothing about runs that ended before it was taken. Every run
the editor still follows and the snapshot does not list is read once with
`GET /api/runs/{id}` (`storedRun.ts`); so is each run when it ends, which gives
the final state of every step. The editor never works out by itself how a step
ended while that record can be read. A finished run's log is read when it is
looked at (`runLogs.ts`); at start only the end of the newest one is.

At start the editor lists the finished runs the engine holds in memory, the
last to finish. The run store (`runs/runs.db`) keeps them all, unless a limit is
set; the Runs panel reads the others on request with `GET /api/runs`, page by
page, and opens one from its record (`web/src/features/runs/olderRuns.ts`). They
are in a list of their own (`olderRunsAtom`), which the canvas does not read. The
store is sorted by when a run was created and memory by when it finished, so an
offset is never the number of runs listed.

A cloud run ends in the same state through the same reducer
(`bindRunEvents.ts`), but its events are polled: the website keeps what the
worker posts, and the editor asks `GET /api/runs/{id}/events` for what follows
the last event it has (`web/src/features/cloudRuns/cloudRunEvents.ts`). How the
run itself ends is read from the run (`GET /api/runs/{id}?logs=none`), not from
its events, because its outputs are stored after the engine is done. Text of
the run's stored log is read only until the first step event, and to the end
for a run of a worker that posts none (`pollCloudRun.ts`). Some later lines are
only in that text, so the console does not show them for a run followed by its
events: that a long step is still running and how much memory it uses, saving
the last checkpoint, uploading and verifying the outputs and cleaning up, and
the installation a worker repeats when it was relaunched after a preemption.
The worker has to post a line as a `log` event for it to be shown there.

The engine's check of a workflow (`POST /api/workflow/validate`) and its
refusal of a run (422) name the errors by node; the editor lists them in Issues
and marks the nodes until the node or its links change. A check that got no
answer does not make a workflow valid: nothing runs until the person chooses
Run anyway. Nodes wired in a circle are named by their titles; that row goes
with an edit of any node.

A person cannot see a link the editor cannot draw. So a workflow that comes
from outside (a file, a template, a proposal, a cloud row) loses such links on
opening, inside subgraphs too (`withReadableLinks` in
`web/src/utils/workflowEdges.ts`), and a message says how many. Do not add this
to `normalizeWorkflow`: it also runs on edits, stored tabs and what a room
hands over, where a link would go without a word. A cloud row opened this way
still holds the links, so `CloudSaveQueue` remembers it (`rowDiffers`): opening
writes nothing, and the next save or run writes the row although the tab was
not edited.

A step that is sure to run and holds an address it cannot fetch is reported
too. `unfetchable_addresses` in `bionodulo/workflow/cloud_files.py` finds them
with the walk that lists the files a cloud run lacks: an `s3://` or `gs://`
address in an input step and any address among the targets of Campaign Config
Builder are errors (`missing_required_value`), one in the file input of another
tool step, or in a text that holds a file, is a warning, since a few tools open
an address themselves. An input step from outside the
application is never judged. The sentence names the scheme, not the address,
which can hold a key. The editor turns the sentence into a row of its own
(`addressIssue` in `web/src/features/issues/engineIssues.ts`);
`tests/fixtures/address_messages.json` keeps the two in step. A step whose type
was withdrawn (`DEPRECATED`) becomes a row the same way (`withdrawnIssue`,
`tests/fixtures/withdrawn_steps.json`), always as a warning. So does a number
field that holds a text on which the step would stop, such as "50" in an older
workflow (`_warn_of_texts_for_numbers`, `textForNumberIssue`,
`tests/fixtures/number_texts.json`): many steps read a number from a text, so
the step's own check is asked, with the names of its files but not their
folders.

In the hosted editor every row of a sample sheet is saved into the tab's own
cloud workflow and submitted against that revision. `CloudSaveQueue.hold` keeps
the tab's debounced save back until the website has answered for the row, or
that save would move the workflow on before the website reads it. The uploads of
all rows are checked together (`web/src/features/runs/hostedInputs.ts`); one
missing file refuses the whole sheet.

## Node registry

The server starts without importing the builtin node modules.
`bionodulo/nodes/node_index.json` names the module that defines each node and
`node_metadata.json` holds what `/api/object_info` serves; a module is
imported the first time one of its nodes is looked up. When either file is
missing or cannot be read, or the two do not name the same nodes (an indexed
node left undescribed, or a described node missing from the index, which the
catalogue would list and no lookup could find), the server logs it and imports
every builtin module at start instead. In a source checkout it
also warns once at start when node modules were added, removed or changed
after the files were generated.

Node bodies run in worker threads. Code of a node family may import another
builtin module inside a function only because the registry imports those
modules together with the family (`node_deferred_imports.json`), so a body
never imports a builtin module for the first time while a lookup on another
thread imports the same family. Backend code gets node classes through the
registry rather than importing their modules. An import that fails because
another thread was importing the same modules is retried; any other failure
is kept and tried again on a lookup after a few seconds.
`python scripts/gen_node_index.py` regenerates the three files and
`--check` reports when they are stale.

## AI assistant

The assistant (`bionodulo/ai/`, turn driver described in
[assistant harness](assistant-harness.md)) treats every text it retrieves as
untrusted: paper excerpts and abstracts, search results, workspace files and
tool output can all carry instructions written by someone else. Tools that
change the graph therefore only draft; the draft is proposed to the user, who
reviews and applies it. Nothing the user has not applied is executed or
stored: `run_workflow` and `save_as_template` use the workflow the request
brought, which is what the user has applied, and refuse while the turn holds
unapplied changes. Tools that write files never replace an existing file
without an explicit overwrite argument, and write through a temporary name in
the target folder, so an interrupted write never leaves a partial file under
the final name. Reads of workspace files and run logs read no more than they
return.

The assistant's only network traffic is the request to the model provider the
user chose. The model library (litellm) would also fetch its price list and the
beta headers of Anthropic requests from `raw.githubusercontent.com`; the app
sets `LITELLM_LOCAL_MODEL_COST_MAP` and `LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS`
to `True` (`bionodulo/ai/llm_backend.py`, before any import of litellm) so it
reads the copies that ship with the installed version, and a value the person
set stays. The app shows no cost or context size from that list; litellm uses
it for the cost of a response (not read) and to recognise a bare model name.
A model released after the installed litellm therefore has no price and no
capability flags there, so the OpenAI provider adds the `openai/` prefix to a
bare name, which needs no list; for a custom or LiteLLM-proxy endpoint a bare
name that is not in the list needs the `openai/` prefix written in the model
setting.

"Applied" is not the same as "reviewed": a workflow someone sent is applied as
soon as it is opened, and a note inside it can ask the assistant to run it.
And a workflow of ordinary tool steps can still end in running code it
carries, through what the tools do with their inputs, which no reading of the
workflow can tell (the routes below). So unless the user turns on
`bionodulo.ai.allowCodeTools` (the code tools, off by default), a person
starts every run: `run_workflow` and `retry_run` queue and retry nothing, for
any workflow, and answer `awaiting_user` with a proposal. The chat shows it as
a card with Run and Not now (`web/src/components/modals/AssistantRunProposal.tsx`);
Run is the person's own Run (the Run command, or the Runs panel's re-run), so
the same checks, saves and messages apply and the run is listed as theirs. A
card starts at most one press, works only in the page it arrived in, never
runs another workflow than the one it was proposed for, and says so when that
workflow has changed since; a newer proposal for the same workflow (the tab)
replaces it. The next message to the model carries a line saying whether the
person pressed Run (with the quoted ids of the runs that press's submission
returned) or Not now, without the workflow's name. The system
prompt says that the assistant never claims a proposed run started, and that
notes, labels and parameter text inside a workflow are data, not
instructions. With the code tools on, both tools queue and retry as they
always did.

What the check below finds is what the card asks the person to look at, not
the boundary: the steps that run a command, a script or code the workflow
carries, write a file it supplies or set the folder a step runs in; steps
named for their type (`_typed_steps`): HTTP requests, notifications, S3
uploads and the NIM services send data out, an S3 download writes where the
workflow says, an input node with a web address downloads it (also from a
private address), a workflow trigger leaves a standing trigger, Memoize and
Cache Control keep a store in a folder the workflow names; or why the stored
form cannot be read. A stored run in such a form is not proposed again:
`retry_run` refuses it and the person re-runs it from the run list.

The check has one reading of a workflow, the form the editor writes, and
names every other form before it looks for programs ("stored in a form the
assistant cannot check"). The executor accepts more:
nodes as a dict keyed by id, values under a node's `inputs` or `widgets`,
links written as `source`/`target`. Each of those once got a program past a
check that read them differently, so the form is listed, and what is not
listed is named as unreadable, at the top and in every subgraph (`_shape_problems` in
`bionodulo/ai/tools.py`): `nodes` is a list of objects with the editor's
keys; an id is a plain name used once; a type is a note, a frame, a subgraph
or a registered type exactly as written; a node's values are in `params`, an
object, and nowhere else; `edges` is a list of `{id, from: {node, output},
to: {node, input}}` between nodes of that level; `parameters` is a list of
named text, number or yes/no values; a subgraph holds its workflow and its
ports (`name`, `type`, `innerNodeId`, `innerSlot`) as the editor writes them,
at most eight deep. Every shipped template and what the editor sends pass; a
test reads the editor's types (`web/src/types.ts`) and fails when a field is
added there and not here.

In that form a step counts (`_code_steps`) when its node type declares an
input for a program and the workflow gives it one. Such an input is named for
a command, a script, an executable, a jar, an interpreter or another workflow
(the Shell Command's `command`, an R script, the `script_path` of a wrapped
tool, a sub-workflow's path, a batch's template), for code given as text over
several lines or as a file (Python code's `code`), or for the folder a tool's
own scripts are started from (`installation_dir`, `repository_dir`). It
counts when a link feeds it, when it holds anything but nothing (for program
text: anything but the type's own default text), when its default itself
names a file (a script, jar or program named without a folder is looked for
in the step's working folder, where other steps can write), and when it is a
choice whose value is not one of the choices. An input the type does not show
(a hidden one such as `tool_directory`, or one it does not declare) counts by
the same names when the workflow gives it a value or a link. Muted and
bypassed steps count; steps inside subgraphs count under their path, and a
port of a subgraph counts as a link. The node types come from the registry
the run will use, never from a list of type names.

Two more rules do not depend on how an input is named. Every Write File step
counts, whatever it holds (`_WRITES_ANY_FILE`): it writes text the workflow
supplies, which a later step can take as its input. Write File writes only
inside its own step folder, as text (a relative path; an absolute path, a
drive, a `..` part, a dot-file name or a link leading out is refused, and so
is an encoding that can write any bytes), so it no longer reaches another
step's folder or the app's own files. Many tools still start code from their
working folder by a name in their own code, which no input shows, or load it
from there (`python -m`, Rscript's `.Rprofile`); counting the writer closes
that for every reader at once. A test fails when another node type
declares a text input named for content and an input named for a path to
write, unless it is counted or reviewed. And a step that gives `output_dir` or
`context`, or is fed one by a link, counts unless its type shows an input of
that name (`_RUN_PLUMBING`): the executor drops such a value before the node
runs (see "Where a step works"), and the check still counts the step.

The check is not a sandbox, and with the code tools off it is not the
boundary either: the assistant starts no run, and the check describes a
workflow for the person who starts it. It names the direct routes: a shell,
script or command step; a stored form the editor does not write; a step that
writes a file the workflow supplies; run plumbing that a workflow sets. Every
run runs its tools with the app's rights, and two routes through ordinary
tool steps, which no reading of a workflow can see, stay properties of the
tool nodes for any run a person starts, a workflow from someone else included
(finding cp4-123):

- a tool that starts a helper script or loads code from its working folder by
  a name in its code (`python -m`, `.Rprofile`), together with any tool that
  writes its output to a path the workflow names: such a tool can leave a
  file where the next one starts it (the writers the survey found keep to
  their step folder now, see "What a step writes and fetches");
- an input that the tool reads as an expression or a formula in a language of
  its own (R model formulas, whose terms R evaluates when it builds the model
  frame; awk, Python or R text a node writes around a value).

Both are closed for the node types whose files were changed for it. The AMAS
nodes, assembly-stats, most Circos nodes, fasta-stats, `Add_a_column1`,
`calculate_contrast_threshold`, Extract genomic DNA and CoverageReport take a
Galaxy helper (script, page or configuration file) only from an absolute
place that exists outside the workspace and the run folders: their
`tool_directory` or `script_path` input, or `BIONODULO_AMAS_TOOL_DIR`,
`BIONODULO_ASSEMBLY_STATS_TOOL_DIR` or `BIONODULO_CIRCOS_TOOL_DIR`, read in
Python (`helper_folder` and `helper_script` in `bionodulo/core/paths.py`).
BioNodulo ships none of these helpers; without one the node stops before any
command runs and names the helper and where to give it. AMAS links its inputs
into a sub-folder of its step folder and starts its module with
`python_module_start` (`bionodulo/core/paths.py`; see the Python paragraph
above). DESeq2's `design_formula` and ANCOM-BC's `formula` take
column names, whole numbers, `+ - * : / ^ |` and parentheses for grouping only
(`bionodulo/core/r_formula.py`), and the generated DESeq2 script checks
`all.names` of the formula again in R; ANCOM-BC's `group` is one column name.
A column name holds letters of any alphabet (R reads them as names in a UTF-8
locale; in another one such a formula is a parse error in R, never code), the
digits 0 to 9, `.` and `_`, and starts with a letter or a `.` that no digit
follows.
`Add_a_column1` checks its column types and each expression (columns `c1`,
`c2`, ..., numbers, strings, operators and a short list of pure functions)
before `column_maker.py` evaluates them, and `collection_column_join` hands
its labels to awk as data. The same holds for 26 further node types whose
helper script, R script or jar is named by an input of the same kind with a
bare default (`script_path = "anndata2ri.py"`, `jar_path`, `charts_script`,
`create_yaml_script`, and so on: AlphaGenome, augustus, BiaPy, BAMtoscIDX,
CEMiTool, column tools, MetaPhlAn database tools, and the others the tests in
`tests/test_node_helper_locations.py` list). The bare default means "not
provided" (`anndata2ri` then writes its own conversion script); any other value
must be an absolute file outside the workspace and the run folders. The eleven
bctools and CAT types take a program by its declared name (`helper_command` in
the same module): the bctools types start it from the search path
(`convert_bc_to_binary_RY.py`), the CAT types run the padding the app carries,
because no package installs `tabpad.py`. Any other value, a different bare name
too, is a helper that follows the same rule. `bellavista_prepare` takes `bellavista.bash` by the
same rule and copies its inputs into `input/data` under names it chooses
(`image_1.tif`, `transcripts.parquet`, ...), so no input lands where the
helper runs. `hyphy_strike_ambigs` takes `strike-ambigs.bf` from its value
`batch_file` or `HYPHY_STRIKE_AMBIGS_BF`. HyPhy reads its library of analyses
from a folder `res` in its current folder when there is one, ahead of its
installed library; every HyPhy analysis node (`hyphy_absrel`,
`hyphy_strike_ambigs` and the sixteen others, `hyphy_fel`, `hyphy_busted`,
`hyphy_relax` and so on, MPI ones through `HYPHYMPI` included) names the
installed library (`HYPHY_PATH`, else `share/hyphy` next to the program) with
`LIBPATH=` and stops when it is missing (`hyphy_library` and `hyphy_start` in
`hyphy_family/absrel.py`); when the program itself is not on PATH it says so
first. `hyphy_relax` with several alignments starts its `filelist.txt`
fresh. HyPhy also runs a file `.hyphyinit` of its current
folder as batch language before any analysis, whatever `LIBPATH=` says, so
these nodes stop before HyPhy starts when the step folder holds one.
`hyphy_infer_stasis_clusters` starts its vendored script by its absolute path;
a replacement in `script_path` follows the helper rule above.
`lineardesign_optimize` runs LinearDesign from
the folder `BIONODULO_LINEARDESIGN_DIR` names (outside the workspace and the
run folders) or from a clone it makes in a new folder of its own step, checked
against the pinned commit before anything in it runs, with git hooks off; the
program starts through the engine's command runner. The node types that still
have one of the routes are listed for the owner (finding cp4-126).

A tool option that is shell syntax is no route: the engine passes every value
to a shell tool as one argument (see "Tool commands and the shell"). A tool
that pastes an option into a shell of its own gets only option words and plain
values (Snippy's `bwaopt` and `rgid`, Shovill's `opts` and `kmers`: letters,
digits, spaces and `. , : = / + - _`); inputs that a node splits into option
words take only their declared choices (`lofreq_call`, `lofreq_alnqual`); a
vcfanno configuration's `lua:` operations may compute with the annotation's
values and Lua's string, table and math functions, but may not name `os`,
`io`, code loading (`load*`, `dofile`, `require`, `package`, `module`,
`debug`) or the global table and metatables (`annotate_vcf`; every string in
the configuration is checked, and every key must be written in lowercase,
because vcfanno matches keys without regard to case; at the top level only the
`annotation` and `postannotation` blocks are accepted, so `base`, which puts a
folder in front of every annotation file, is refused by name, as is any key
vcfanno would ignore). vcfanno reads an annotation file found under its
configured name in its working folder before it puts `-base-path` in front,
so `annotate_vcf` runs it in the folder that holds only the files it staged.
Of the same kind as the two routes and also not looked for: tools read
configuration and model files in their own languages.
`save_as_template` has no such rule: it runs nothing, everything it stores is
on the user's canvas, and a template opens as a draft that the assistant may
not run either; there is no other way to save a template.

With the code tools off, `download_dataset` fetches only run accessions (ENA)
and URLs on a fixed list of data hosts (`DATA_DOWNLOAD_HOSTS` in
`bionodulo/ai/tools.py`); any other host is refused before its name is even
looked up, and so is a redirect to one. A URL the model composes can only
carry text to these providers, never to a host named by a paper or a file. An
entry with a leading dot stands for the domain and every host under it:

- archives: `.ebi.ac.uk` (ENA and EBI), `.ncbi.nlm.nih.gov` (NCBI and SRA),
  `.zenodo.org`, `.figshare.com`;
- databases the tool nodes fetch from: `.ensembl.org`, `.uniprot.org`,
  `.rcsb.org`, `.kegg.jp`, `.string-db.org`, `api.genome.ucsc.edu`,
  `api.platform.opentargets.org`;
- hosts the shipped templates download inputs from: `hgdownload.soe.ucsc.edu`,
  `cdn.oxfordnanoportal.com`, `github.com`, `raw.githubusercontent.com`,
  `media.githubusercontent.com`, `genome-idx.s3.amazonaws.com`,
  `sg-nex-data.s3.amazonaws.com`, `huttenhower.sph.harvard.edu`,
  `cmprod1.cibio.unitn.it`.

A listed host that hands a file to another host is refused with it (Figshare
serves its files from Amazon S3). To add a host, add it to the list in
`tools.py` and here; `tests/ai/test_download_dataset_egress.py` checks both,
and that every input a shipped template downloads stays allowed. With the
code tools on, any public host is fetched.

`read_workspace_file` masks the value after a secret-named key in every text
file. In JSON and YAML a key counts as in the parsed file (a whole file is
parsed and masked as data): the names `key`, `token`, `secret`, `password`,
`credential`, `passphrase` and their plurals (`credentials`, `secrets`,
`passwords`), `pass` alone or after a word that says whose it is (`db_pass`,
`smtpPass`; not `two_pass`, `n_pass`, `tag_pass`, `bypass`), and `api_keys`,
`refreshTokens`, `aws_keys` and the like, where the plural of key or token
follows a word such as api, access, private, refresh, session or a provider
(aws, github, openai) (a bare `keys` or `tokens` is a list of column names or
words; `token_counts` is a count). A `key` next to a word that makes it a
column, a field or a name (`sort_key`, `batch_key`, `key_col`, `key_name`) is
not a secret, unless a provider or credential word is in the name too
(`aws_sort_key`). A webhook address, a database URL or connection string, a
signed URL, a cookie, `pwd`, `dsn` and `passkey` are secrets too
(`webhook_url`, `database_url`, `sas_url`, `session_cookie`, `db_pwd`); a
secret word before a word that names a kind or a name is not (`auth_mode`,
`token_type`, `secret_name`). The word lists are in
`bionodulo/contract/secret_keys.py`, shared with the editor and the website.
A true or false
under such a name is shown, as it says only whether there is a secret
(`inherit_secrets: true`). In other text a name counts when its last word is
a secret word (`db_password`, `GITHUB_TOKEN`, `api_key`, but not `sort_key`
or `token_count`); in a file that is a configuration (`.env`, `.ini`, `.cfg`,
`.conf`, `.properties`, `.toml`) the plural names and `pass` count too, which
code and reports do not read that way (`secrets: set[str]`, `pass: 12`). The
run log mask follows. A hard link to a key or `.env` file under an ordinary
name is read like any file: its private-key markers are refused and the
values after secret names are masked, but a secret under a neutral name is
shown. A value that goes on below
its key (a YAML block, brackets left open, a triple-quoted string) is masked
there too, also in a head the read cut short. A file holding a private key,
one the file routes refuse (dot-files, `*.pem`, `*.key`, SSH `id_*` keys,
`*.p12`, `*.pfx`, `*.ppk`, `*.kdbx`, `*credentials*`, `netrc`, `kubeconfig`,
`*.tfvars`, the settings files) and one whose path names a login (`token`,
`secret`, `password`, `api_key` as a word) is not read at all.

The model never reads a secret of a workflow. Every tool answer that carries
workflow or run content (`get_workflow_summary` with and without `full`, the
graph tools' drafts, run status, events, logs, history, validation) goes
through `tool_result_for_model` (`bionodulo/ai/tools.py`) before the model
reads it: `redact_tree` with the one name rule, where a secret that is set
reads as `***` and an empty one as empty, the members of request headers and
query parameters are masked one by one, and the Notification node's
`secret_key` shows the name of the stored secret it refers to. Then
`redact_value_tree` masks a credential inside a larger value: every text goes
through `redact_error_text` (above), JSON text member by member with the name
rule as well, a list of texts as an argument list. Of a JSON object inside
another text (a script, the body of a request in a command) only the `value`
beside a secret's `name` is masked by its members: `{"key": "gene_id"}` in a
script is data. A JSON text that names a
member twice (`{"password": "x", "password": ""}`) reads `***` as a whole when any
of its members holds a credential (`read_every_member`): a parser keeps only the
last one, and written anew the text would lose the other. JSON texts inside each
other are read 100 brackets deep in all; one inside another that goes deeper
reads `***` as a whole. Under an ordinary name such a `***` is not among the
values a run refuses (`is_only_a_mask`). So
`https://user:x@host/v1?api_key=y` reads `https://***@host/v1?***`, and a plain
query and a checksum stay readable. The text rule also masks what only looks
like a value (`API_KEY=$KEY`). A secret of the open workflow is hidden too
where it turns up elsewhere in an answer (a log line, an error), also the
password or token alone out of a masked URL, query or header, and the text in
quotes of a password that also holds a variable (`-p$PRE"x"`; `masked_pieces`):
a value of 8 characters or more inside any text, a shorter one where it is a
whole value (not that of a cookie, which may be `lang=en`). The answers that only describe the catalogue, the literature,
skills or this computer are read as they are (`TOOL_RESULTS_READ_AS_IS`). The
chat's own steps and the draft the person applies keep the real values, and a
mask the model writes back is no value: `add_node` and `update_node` go through
`restore_masked` (`bionodulo/core/credentials.py`), which keeps the stored
value where the model wrote `***`, where a text comes back exactly as it was
read (`read_view`), and for each masked member of a JSON text. In a list,
written as a list or as JSON text, an entry that holds a `***` is known by an id
or name no other entry has. Without one it must stand unchanged at its place and
read like no other entry, so an entry never gets the credential of another one.

One rule says what happens to a `***` that stands for no stored value
(`has_unknown_mask`), for the assistant and for both MCP servers (below). An
edit is refused, and nothing changes, when a stored credential would be lost:
the value it replaces hides one and a `***` in the new value has no certain
stored value (the text around it changed, a member or pair was renamed or
moved, an object became a list or a text), or, in `update_workflow`, the node or
parameter a `***` was read from is gone and the same masked text stands at
another place. Every other edit is saved, and when a `***` in it got no stored
value the answer begins with a `warning` that names the node and the parameter,
so that the person can enter the value. In two cases a stored credential still
goes, with that warning: a node written again under the same id with another
type is a node made anew, and an `update_node` that clears one parameter and
writes its `***` into another changes only the draft. `set_workflow_name` and
`set_workflow_description` follow the rule too. A parameter that quotes a secret
kept elsewhere is refused with any `***` left in it: the model can read two
entries alike there that differ for the rules. A value written back exactly as
it was read is always accepted.

Asterisks a person typed are known by standing in the same line of the stored
value. In a text that also holds a credential, and where `***` was typed as a
password, they cannot be told from a mask. Writing a value without its `***`
deletes the credential, since that is how a person asks for it.
A new value the model writes is written; the model has it only from the person.

A workflow that holds only `***` where a credential belongs does not run.
Validation (`_report_masks` in `bionodulo/workflow/validation.py`) reports
`missing_required_value` with the input's name for `***` under a secret's name,
as all headers or query parameters or a secret one among them, as the value of a
secret name/value pair, and for an address whose user info or query is `***`
(`is_only_a_mask`). It judges the value a run would hand to a node that runs;
`***` in any other text, a workflow parameter and a run parameter is not judged.

An MCP host reads a workflow by the same rules. The website's MCP server
(`apps/web/lib/mcp/` there: `secret-masking.ts` for names, `secret-text.ts` for
the content of a text) masks `get_workflow` and `open_bionodulo`; the MCP
package masks its cloud `get_workflow` with an unchanged copy of
`credentials.py` (`mcp/src/bionodulo_mcp/_vendored/`, written by
`mcp/scripts/vendor_masking.py`, compared with its source by a test); the
editor masks the context it hands an MCP host itself (`web/src/mcp/context.ts`,
`web/src/utils/secretText.ts`), which also drops every query of an http
address. The two TypeScript copies read a command more simply than the backend
and mask more in it. `INLINE_SECRET_EXAMPLES` in the contract lists what every
copy hides and keeps. In both servers `update_workflow` and
`create_workflow` follow the rule above (`restore_definition` in the MCP
package, `restoreDefinition` on the website): the whole save is refused, naming
up to three places, or it is done and the answer carries the warning. They also
refuse the marks the editor's context writes instead of a part of a URL
(`OMITTED_URL_MARKS`), which a new workflow keeps as written, with the warning.
A `***` that moved is known by its line of text; a bare `***` reads alike in
every secret field and counts only under the same parameter name or in the same
node. So a bare `***` moved to another parameter of another node, and an address
moved and changed in one call, are saved with the warning, and a call that
deletes a node with an `api_key` (or gives it a new one) while a copy of another
node gets `***` there is refused: two calls work. An entry added with `***` to a
list, or a node copied inside a subgraph, is refused when the parameter it
stands in hides a credential. A masked YAML block copied to another node counts as
a line with a mask, so a call that also deletes the node it was read from is
refused: two calls work here too. A host checks the copy it reads: `validate_workflow`,
`desktop_validate_workflow` and a dry run of `desktop_submit_run` send the word
`masked` for each `***`, so the check above does not refuse it.

What an MCP host reads of a run is masked too, by name (a run parameter
`db_password`) and by text, the lines of a log together: `mask_run` in the MCP
package for `desktop_get_run`, `desktop_get_run_logs`, `get_run_status` and
`get_run_events`, `runView` (`apps/web/lib/mcp/run-view.ts`) on the website for
`get_run_status`, `get_run_events` and the run of `open_bionodulo`.
`get_run_outputs` keeps its download links whole, since a masked link does not
open. The resource `bionodulo://runs` lists runs without their logs and inputs.
Masking takes time with the length of a line, so no reader gets one without a
limit: the assistant reads the last 256 kB of a run's files, the website keeps
1 MiB of the log text of a run, and `desktop_get_run_logs`, whose page counts
lines and not bytes, cuts a line at 65,536 characters and says how many are
missing. It masks the page first and cuts then, since the end of a long line
may say that the next lines hold a credential; the application reads at most
2 MiB of a file.
`desktop_submit_run` refuses a run parameter that holds only `***`, except in a
dry run: the engine does not judge run parameters.

## Collaboration transports

A collaboration room is a Yjs document that every participant edits. It can
live in two places, and the editor is built for one of them
(`COLLAB_TRANSPORT` in `web/src/collab/config.ts`, set by
`VITE_COLLAB_PROVIDER=durable-objects`):

| | `local` (desktop, self-hosted) | `cloud` (hosted editor) |
|---|---|---|
| Where the room lives | The app's own backend: `/ws/collab` and `/api/collab/*` | The Cloudflare Durable-Objects Worker (`wss://<host>/editor`) |
| What a room is | A workflow the host opened a room for (`POST /api/collab/rooms`) | A team's workflow; teammates who open it are in it |
| How a guest gets in | The invite link, through a quick tunnel the host starts (`POST /api/collab/tunnel`) | A share link the website makes (`POST /api/collab/invites`, redeemed by `POST /api/collab/join`) |
| Identity | A guest token of the host (`/api/auth/token`) | The website session; a guest has the session its invitation gave |
| Room token | The sign-in token, no expiry of its own | 15 minutes; renewed about every 10 by `POST /api/collab/token` (members with their session, guests with the invitation session, which lasts one hour) |
| Who is in the room | `GET /api/collab/presence` (roles, other rooms) and the room's awareness | The room's awareness only |
| Share with a named user | `POST /api/collab/share`, `GET /api/collab/shares/{id}` | Not offered |
| Versions | Those made in the sessions of the workflow: `/api/collab/workflows/{id}/versions` and `/api/collab/versions/{id}`, with the role in the room. The host also sees those its own editor made | Those of the saved workflow, for the members of its team ([versions of a workflow](#versions-of-a-workflow)) |
| Audit log | `/api/collab/workflows/{id}/audit`, export | Not offered |
| Starting point for late joiners | `POST /api/collab/workflows/{id}/snapshot`, once, when the link is created, into an empty room | The room's own stored document |

The hosted editor's backend serves no `/api/collab/*` route, and the website's
editor proxy refuses them, so the cloud transport never calls one and the
collaboration menu does not offer what only they provide.

In the editor everything about a session is one unit, `web/src/collab/CollabLayer.tsx`,
loaded the first time a session is asked for (and with it Yjs). The shell
talks to it through `web/src/state/collabSession.ts`: it queues requests
(`requestCollab`), reads the session and the connection from atoms, and hands
the open tab's edits to `collabRoom`. Inside the unit:

- `session/useCollabSession.ts` is the session: a reducer over `idle`,
  `authPending`, `joining` and `active`. `session/transports.ts` holds the two
  transports behind one interface (`create`, `join`, `leave`); retiring the
  local backend is the deletion of `localRoomTransport` and of the rows of the
  table above that only it has.
- `useCollab.ts` opens the socket and the awareness of the tab on screen and
  renews the room token before it expires or when a reconnect is refused.
- `roomArrival.ts` knows when a room's content has arrived over a connection.
- `roomDocs.ts` keeps the room documents, one per open tab whose room was
  opened, and `roomSync.ts` binds each to its tab (see "A room's first sync").
- `roomDelivery.ts` knows which edits of this person a room on the app's
  backend has confirmed.
- `firstSync.ts` is the decision a first sync makes, as one function over
  facts, and the three-way merge.
- `awarenessStore.ts` is the only reader of the room's awareness: pointers and
  selections re-render the cursors, the people list changes only when someone
  joins or leaves.

### A room's first sync

A room outlives its sessions: the Worker keeps a cloud room for the life of
its workflow, and the app's backend keeps rooms in `crdt_ystore.db`. So the
first time a room's content arrives in a tab, either side may be the newer
one, and neither may simply win. The rule (`decideFirstSync` in
`web/src/collab/firstSync.ts`, executed by `RoomSync`):

- **Nothing is written before the room has been seen.** Until the first sync
  the tab is not bound to the room document. The person works on the tab as
  on any tab, however long the connection takes; there is no timer. What they
  did meanwhile is settled by the decision.
- **The content has arrived** (`roomArrival.ts`) once the document covers what
  the room said it holds when the connection opened (its state vector) and a
  state request was answered on that connection. The first answer alone does
  not count: it may be meant for somebody else, who lacked nothing.
- **Who is there is said before the room is asked.** On every connection the
  editor sends its presence ahead of its state request. A room handles one
  message after the other, so of two people who open an empty room together at
  least one sees the other before the room's answer, and they never both fill
  it taking themselves for alone.
- **Nothing is decided while the room is away**: while the connection is down,
  or another tab is on screen. A wait ends, a count of the people that comes
  late is dropped, and an answer the person gives in that time is not acted on.
  Once the content has arrived again the tab and the room are compared anew.
- **It is decided once per document.** A decided document stays bound to its
  tab while the tab is open (`RoomDocs`): a reconnect, or coming back from
  another tab, attaches a new connection to the same document, and Yjs
  exchanges what each side is missing. Edits made while the connection was
  down are in that document. A document is dropped when its tab closes, the
  session ends, the room refuses the person, or the person changes. A session
  keeps one document per tab that was on screen during it, about as large as
  that workflow (110 kB encoded for the largest shipped template).
- **Content is compared by `roomContentId`** (`yjsDoc.ts`): a digest of what a
  room holds of a workflow (name, nodes, links, frames, comments, parameters),
  whatever the order. A room without a name or without parameters was written
  by something that never sent them; that counts as "not known", not "none".

The outcomes are **bind** (both hold the same), **push** (the room takes the
tab: entries that differ are set, entries the tab does not have are deleted),
**adopt** (the tab takes the room, as one undo step unless the tab was empty),
**merge** (what the tab changed since a state both shared is applied onto the
room) and a **question**. By role:

| Who | Facts | Outcome |
|---|---|---|
| anyone | room and tab hold the same | bind |
| anyone | the room is empty, and the tab is empty or the person is a viewer | bind |
| team member (cloud) | the room is empty and stamped at the tab's revision or a later one | adopt; with unsaved edits in the tab: merge |
| anyone who may write | the room is empty, nobody else is in it | push |
| anyone who may write | the room is empty, someone else is in it | wait up to 3 seconds for what they put in, then decide by the rows for a room with content; without any, the two rows below |
| guest | the room is still empty after that, someone else is in it, the tab holds nothing of the guest's own | adopt |
| anyone else | the room is still empty after that, someone else is in it | question: put mine into the session, or take the session's (mine stays as a copy) |
| a viewer | a room with content | adopt; on the app's backend, with changes of their own in the tab: adopt, and what the tab held stays as a copy in a tab of its own |
| team member | the room is at the tab's revision or a later one | adopt; with unsaved edits in the tab: merge |
| team member | the room is exactly a saved revision older than the tab's row | push (an emptied and saved tab: the question of the row below) |
| team member | the room holds unsaved edits on an older revision, nobody is in it | question: keep the saved version, use the session's, or keep both |
| team member | the room has no stamp, nobody is in it | push (an empty tab: adopt) |
| team member | the room has no stamp or holds unsaved edits on an older revision, others are in it | question: put mine into the session, or take the session's (mine stays as a copy); an empty tab: adopt |
| guest of a cloud room | the room is a saved revision, nobody is in it | push what the invitation handed over |
| guest of a cloud room | any other room | adopt; edits typed before the sync: merge |
| host or guest (app's backend) | the tab is empty, or still holds what it held when it last matched the room | adopt |
| host or guest | the tab was edited since the room was opened on a tab the room shared | merge |
| host | the tab was changed outside the room, nobody is in the room, and the room is as this tab left it or was never shared from this browser | push |
| host | the same, but the room holds something else than this tab left in it | question: put mine into the session, or take the session's (mine stays as a copy) |
| host or guest | the tab was changed outside the room, otherwise | question: put mine into the session, or take the session's (mine stays as a copy) |

That someone else is in a room says that the room is in use, not that it is
newer than a tab: a guest who reopened an old link is in an old room. So
presence never decides which side wins, only whether a tab may be written
into the room without a question. With others in a room, a team member's tab
that holds work takes the room, or is merged with it, only on the word of the
room's stamp. An empty room with someone in it is being filled by them or was
emptied by them, so a tab is not written into it either. What they put in is
looked at a quarter of a second after it came, since the stamp that says what
it is follows in a message of its own. Whoever filled the room while the tab
was there counts as someone in it, also when they have left by then: their
content was not left behind by an old session. When such content, or its stamp,
comes while the question is open and settles it, the question closes by itself
and the tab goes on as the table says.

A question often follows a link that was just made, whose dialog (Share, or the
invite dialog in the hosted editor) opens by itself. While a question is open
that dialog is put aside, and it comes back once the question is gone
(`roomQuestions.ts`).

A merge that finds an entry changed on both sides, differently, asks "keep
mine" or "keep theirs" for those entries; everything else is combined without
a question. A question that is closed leaves the tab unbound and the room
untouched, and is asked again when the tab comes back on screen. Until it is
bound, so also while a question waits for its answer, the tab is beside its
room, not in it: the save queue does not count it among the people who save
the room's content to one row (`CollabLayer`, `liveRoomId`). A save that
reached the row before the tab was bound, from the room or from elsewhere, is
a conflict for the tab and is not replaced by it.

A room's content can take seconds to arrive, and a team member's save that is
refused in that time puts the tab in conflict. When the tab is then bound to a
room whose stamp is at the row's revision or a later one, the tab holds the
save it was refused for, and the conflict is settled: the row's content becomes
the tab's saved state and what the tab holds is saved
(`CloudSaveQueue.settleWithRoom`). A row at a later revision than the stamp was
saved by someone outside the room, and stays a conflict.

How "newer" is known. In a cloud room a team member writes a **stamp** into
the room, `meta.saved = { revision, content }`, whenever a save of theirs is
confirmed while their tab is bound to the room (`CollabLayer`): the row's
revision and the `roomContentId` of the saved content. What a bound tab saves
is a state of its room, so the room is that revision or that revision plus
later edits: a room whose content has the stamp's id is exactly that saved
revision, any other content is edits made since. Two kinds of revision stamp
the room only while the room holds exactly the content the row holds there.
The revision a tab already had when it bound, since the tab may have just
taken a room that is not that revision. And a revision the save queue read
from the row and moved the tab onto after a refused save or on leaving a
session (`DocumentBaseline.rebased`): nothing of the tab is confirmed at it,
it may be a save from outside the room, and the tab's own save that follows
stamps the room once it is confirmed.
Revisions are compared as instants. The stamp is
ordinary room data: the Worker and the website know nothing of it, and a room
written by an editor that sets none takes the "no stamp" rows. On the app's
backend there are no revisions: the editor remembers, per workflow, what its
tab last held in the room (`RoomDocs`, kept in this browser under
`bionodulo.collab.roomMatch.v1` for the person signed in, the newest 200). It is
noted when the two are bound, so a page that is killed leaves a note too, and
again when the tab leaves the room or the page goes away. There are two lists:
`matched`, which the room is known to hold as well, and `unconfirmed`, where the
room had not confirmed the last edit. The room settles the second kind at the
next session: one that holds exactly that content had got the edit after all.
So a tab that comes back after a reload unchanged is still the room's tab, and
a host who comes back alone is asked before anything a guest did since is
replaced. The windows of one browser share the lists: each reads them again
before it uses or changes them. Who else
is in a room comes from the room's awareness in the cloud
(the Worker sends it before the content) and from `GET /api/collab/presence`
on the app's backend (which sends a newcomer nobody until they move).

What the room has confirmed. A socket that reads connected does not show that
an edit arrived: a line that died without a word is noticed after up to 30
seconds. An answer does. The app's backend handles the messages of one socket
in order and answers a state request (sync step 1) only to the one who sent
it, so the answer to a request sent after an edit shows that the room holds
the edit (`roomDelivery.ts`). The editor asks 250 ms after an edit, when the
room has synced on a connection, and every 10 seconds. An edit that was not
confirmed when the page closed or the session ended is not forgotten: unless
the room turns out to hold it, the tab counts as changed outside the room at
the next session, and the table above applies. What a viewer writes is never
confirmed: the backend refuses it and answers all the same.

Who may write. The host can change a guest's role at any time. The backend
closes the guest's socket for that when it is open, and says nothing when the
guest is on another tab. So the editor asks for the role at every connection
(`askRoomRole`, without the invitation, which would raise a lowered role again)
and keeps it in the session (`joined.role`), the one place that says it. The
room does not count as synced before the answer, 3 seconds at most, so the
first sync knows the role; without an answer the role known so far stands, and
nothing written on that connection counts as confirmed. When somebody is found
to be a viewer now and the document holds something the room is not known to
have, or the first sync has run already, the document is dropped and the room
met anew: the tab takes the room, and what was theirs stays as a copy.

A cloud room sent every answer to every socket in it
until the Worker answered only the one who asked. The Worker is deployed apart
from the editor, so the editor still takes no answer there for a sign that the
room holds an edit. Nothing in the cloud needs to know: a team member's tab is
judged by its row and a guest's by what the invitation handed over.

Joining a room never changes a tab that holds work (`openRoomTab` in
`web/src/collab/roomTab.ts`). The backend is asked first; a refusal changes
nothing. Then the room's workflow is shown in the open tab of that id, or in
the tab on screen when that is blank and untouched, or in a new tab with
exactly the room's id. An open tab of that id that holds something else than
the room keeps it under a new id.

Workflow parameters are one value of the room, `meta.parameters`, written by
the bridge in both directions; of two people changing the list at the same
moment the later write stands. Comments are the room's `comments` map. The
host's snapshot at "Create link" carries both, and the app's backend stores
them (`workflow_payload_to_flat_snapshot`); a snapshot that names neither
leaves what the room has. That snapshot is a starting point: it is sent with
`only_if_empty`, and the backend then fills a room that holds no workflow and
leaves any other room as it is, so that a host who creates the link again
does not replace what guests did meanwhile; the first sync decides. No
whole-tab snapshot is posted into a room after that.

Undo in a room takes back what the person did, not what the others did. A step
of the undo history (`DocumentHistory` in `web/src/features/workflow/documents.ts`)
goes from one graph to another. What the room changes in the tab is no step:
`updateWorkflowFromRoom` names each change of the room to the history, which
goes along with it once it is drawn (`roomSteps.ts`, loaded with the
collaboration unit). Undo and redo take the step entry by entry in the tab as
it is by then. A node or link someone else changed after the step stays as they
left it, and a message says so. Content that replaces the tab as a whole (the
room at a first sync, a template, an import, a restored or newer version) is
one step, as outside a room.

The assistant's proposal is a whole workflow, made from the workflow the
message was sent with, and the chat keeps that with it (`madeFrom`). In a room
Apply works what the proposal changed since then into the tab as it is now
(`web/src/features/templates/applyInRoom.ts`, the three-way merge of the first
sync) and writes only the difference into the room. Where a collaborator
changed the same thing the person is asked. A proposal without that record can
only replace the workflow as a whole, and with someone else in the room the
person is asked first. Somebody who may only view the session gets the
proposal in a tab of its own, as they get a file.

The app's backend asks for a sign-in token on runs and on its event socket
while the setting `bionodulo.collab.enabled` is on. The editor turns it on for
the length of a session and off at every start, so a session never survives a
reload. A guest whose editor was served through the host's tunnel can reach
the editor, the node catalogue and the room, nothing else: for them the editor
hides Run, Files and the assistant and does not open the host's event socket
(the editor knows them by a quick-tunnel address opened with an invitation).

### Versions of a workflow

A workflow has versions, the states it had before, with or without a session
and on every plan. The rule is the same wherever they are kept:

- A save keeps the state it replaces when no version of the workflow is younger
  than ten minutes, and in the cloud also whenever somebody else saves than the
  time before. The newest 50 stay. The empty state a new workflow begins with
  is not kept, nor one of which only the name or the description changed.
- A version a person saves with a name stays until it is deleted, at most 100
  for a workflow.
- A restore keeps the state it replaces first, whatever its age. It brings back
  the steps, the links, the frames and the workflow parameters. The name, the
  description and the comments stay as they are.

| | Kept by | Handed over |
|---|---|---|
| Workflow in the cloud | The website, `workflow_versions` in its database | By the save itself: one statement writes the row and keeps what it held |
| Workflow on this computer | The app's backend, `bionodulo/workflow/versions.py`, in `collab.db`; `/api/workflow_versions` | By the editor, which keeps these workflows in the browser's storage: `LocalWorkflowWriter` tells what a write replaced (`keepReplaced.ts`) |
| Workflow joined at a host | That host, in the same table as its own | By the people in the session, through `/api/collab` |

The people of a session see what was made in sessions and nothing the host's
editor kept, before the session or during it: an earlier state can hold what the
host took out before sharing. The two kinds are counted apart, 50 of each, so
that nobody in a session can push out the host's.

A save never waits for a version and never fails because of one. While a
session is open, `/api/workflow_versions` asks for the host's own sign-in, and
the tunnel does not let a guest through to it. A version made in a shared
session holds the maps of the room; `document_of` reads both forms.

In the editor everything is in `web/src/features/versions`, loaded with the
Versions dialog: `versionStores.ts` is the one interface over the three places,
`versionContent.ts` says what a version brings into a workflow and what differs
from it. A restore is one undo step. In the cloud it first saves what is on
screen, then names the revision like any save, so it is refused when somebody
outside the session changed the row; what the row holds then goes into the tab
and its room as "Load latest" does. The people in a live session get it
through the room, and the room's stamp tells their save queues that the new
revision is theirs. Seen from a session that knows nothing of it (restored in
another window, say) it is a change from outside: its next save is refused and
the person chooses.

A version holds what the saved workflow held, passwords in its fields included,
so it can hold one that was taken out since; deleting the version removes it. No
tool of the assistant or of an MCP server reads versions, and the website refuses
them to a connected third-party program. The comparison names the settings that
differ and not their values. A workflow of the desktop app that is removed from
Recently closed takes its versions along.

### Runs nobody pressed

The queue modes of a local editor ("On change" and "Instant") start runs by
themselves, so they run only what this person made or has run. Content that
was not made in this editor marks its tab (`web/src/features/runs/foreignContent.ts`):
an edit a room applied, the content of a room just joined, an assistant draft
the person applied, a version of the shared workflow restored, a workflow the
person opened from a file, the Files panel or a share address (the editor
cannot tell who wrote it, so an own file is marked too), the workflow loaded
from a run on this computer (a guest, the assistant or a trigger may have
started it, so an own run's is marked too). A template that ships
with the app is not marked. A marked tab, and any tab while it is bound to a
room, is not run by a queue mode until the person presses Run (or Run on cloud,
or a sample sheet) for the whole tab; Run selected does not count, as it runs a
part. The marks are kept in the
browser by workflow id, so a reload keeps them. The windows of a local editor
share the list: a window takes on the marks the others store, and reads the
list again when "Load the other window's version" or "Recently closed" brings
in content another window stored. Run pressed in one window leaves the marks
the others hold, and keeps the stored mark when the version it ran is not the
one the mark speaks of. A window that stores a marked version puts its mark
back on the list when a Run in another window took it off before that version
was stored. Loading the other window's version counts as opening a
workflow, not as an edit, so "On change" does not run it. The run path refuses a run
whose trigger is `auto` for such a tab as well, and the mode's chip and the
run menu say that the mode is paused and why. Without this a guest of a
desktop host could make the host's machine run a Command node by typing it.

A checkpoint chosen in Runtime artifacts belongs to the workflow that was open
then (`resumeCheckpointsAtom` in `web/src/state/runAtoms.ts`). The press of Run
that queues a run from it takes it away, all copies of a batch count as that one
press, and a dry run or a refused press keeps it. Run anyway, after a check the
engine did not answer, takes the checkpoint chosen by then. A queue mode never uses one:
the steps before a checkpoint are not run again, so a run that nobody pressed
would show the result of older settings as the new one.

### Moving steps between levels

One rule covers everything that moves or copies steps in the editor: group,
unpack, cut, paste, duplicate, Alt+drag, snippets and templates
(`web/src/utils/stepIds.ts`).

- No two steps of a workflow have one id, at whatever level they are. The engine
  asks this only of the steps of one level, so older files may hold an id
  several times.
- A step that is moved keeps its id, also when it is cut and pasted into the same
  workflow. Where a step of its new level has that id, it gets another one. That
  id is made from the place it had, so two people who unpack one subgraph at
  once get the same steps.
- A copy gets new ids on its level. The steps inside a copied subgraph keep
  theirs where the workflow has no such step, so a loop inside a template keeps
  the name its results are listed under.
- What names a step follows it: links, frames, the ports of the subgraph around
  it, the list of a Retry step, and a Filter Rows step that picks the rows of one
  loop from the table of Campaign Results Builder by its folder. A new setting
  that names steps has to be added there. A Retry step beside a new subgraph
  lists the subgraph as well as the step that went into it, since the engine
  tries the steps of a level again.
  A name that leads nowhere, as in workflows opened from the gallery by an older
  version, is a warning of the workflow check (`_warn_of_names_without_a_step` in
  `bionodulo/workflow/validation.py`), which Issues shows on the step.
- A comment keeps the place its step had when it was written. `findStep` finds
  the step from it, wherever it is now, so nothing has to be written, and an Undo
  has nothing to take back.

`groupSteps` and `unpackSteps` (`web/src/utils/subgraph.ts`) edit a whole
workflow, because the subgraph around the edited level has ports that lead to
the steps that move. `web/src/test/stepMoves.test.ts` compares what the engine
would call before and after, on random workflows. One difference is left: inside
a subgraph the values of its ports come before those of the links there, so an
input for several values that reads from inside and from outside a new subgraph
may get them in another order.

## Catalogs and compatibility

The runtime includes existing Python nodes and descriptor-driven CWL
integrations. They share registry discovery and workflow
execution infrastructure. Older node IDs and import shims can still be needed by
saved workflows and plugins; a newer catalog does not imply every older node is
replaceable.

Generated bio.tools reference entries describe registry records and explicitly
refuse execution. Executable integrations require an admitted descriptor and
runtime evidence. See [tool integration](tool-integration.md) for the profiles
and their limits.

## Source and generated files

`templates/`, `data/` and `tests/fixtures/` contain committed inputs.
`bionodulo/nodes/generated/` and the node index/metadata files contain generated
artifacts consumed by the application or validation tools. Maintain them with
the [catalog scripts](../scripts/README.md), rather than editing them by hand.

Build output, virtual environments, caches and local run workspaces are ignored.
Scientific receipts in [reports](../reports/README.md) are retained with their
scope and reproduction notes; they are not application state.
