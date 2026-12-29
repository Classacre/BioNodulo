# The engine

The engine turns a workflow into steps, runs them in order and says what
happened. This page is about the graph and the control flow. What one step may
do is in [steps](steps.md), what is taken from the store in
[stored results](result-cache.md), and what happens around a run in
[queue and history](queue-and-history.md).

| Module | What it does |
| --- | --- |
| `bionodulo/workflow/graph.py` | The one reading of links and order |
| `bionodulo/workflow/control_flow.py` | Which steps belong to a loop or a Try/Catch |
| `bionodulo/workflow/ui_nodes.py` | Mute, Bypass and the nodes that only draw |
| `bionodulo/workflow/validation.py` | The check before a run |
| `bionodulo/execution/executor.py` | `WorkflowExecutor`: one run from start to end |
| `bionodulo/execution/engine/` | The parts of a run: `plan`, `scheduler`, `node_runner`, `control_flow`, `subgraph`, `inputs`, `node_policy` and others, each explained at its head |

## One reading of the graph

Every layer reads links and order through `graph.py`: `edge_ref` accepts each
shape a link can have, `topological_order` is the only sort, and `WorkflowGraph`
is the view that validation and the semantic check share. The bodies of loops
and Try/Catch nodes come from `control_bodies` in `control_flow.py` and from
nowhere else. A link from a body back into its control node is the state of the
next round, not a cycle.

An input of a list type, or one with `multiple`, gathers all its links in the
order of the workflow's link list. The rule is `list_input_ports` in
`engine/inputs.py` and `gathersLinks` in `web/src/utils/inputLinks.ts`;
`tests/fixtures/gathering_inputs.json` holds the two together.

Notes and frames never run (`UI_ONLY_NODE_TYPES`). A reroute runs and passes its
value on.

## The check before a run

`validate_workflow` reports each error as text in `errors` and, with a stable
code, in `node_errors` or `graph_errors`. The codes are listed at the head of
`validation.py` and in the contract (`ValidationErrorCode`).

Every way into the queue passes `validate_for_run` first: `POST /api/runs`, a
dry run, a retry, a due trigger, the recovery after a restart and the assistant.
A workflow that is not valid is answered 422, and the queue never sees it. Three
faults are answered 400: a node id that cannot name a folder, a registry
definition that cannot run, and a broken data contract.

- A link that is no object or does not name both ends is an error at every
  level (`invalid_edge`), because the run would go on without it. A run of
  selected steps is refused too when such a link may have fed one of them.
- A link into an input that the node does not declare is an error
  (`unknown_port`). Exempt are classes that declare no inputs, names in the
  node's own `inputs` object and the body results of control nodes.
- An error `cycle` carries `node_ids`, the nodes of one circle in link order.
- What stands under `inputs` goes before params and widgets, in the check as in
  the run (`WorkflowGraph.run_values`).

## Plan and stages

Run and dry run build one plan (`build_execution_plan` in `engine/plan.py`). The
plan imports no node module.

Each step goes through the stages of `engine/node_runner.py`: `gate_node` (does
it run at all), `prepare_node` (values, key, folder), `check_files_brought_in`,
then `replay_cache_hit` or `run_node`, then `finish_node`; `fail_node` and
`cancel_node` are the other two ends. `take_through_the_stages` is the one way
through them, for a step of the graph (`process_node`) and for one in a loop or
branch, on the state of its pass (`BodyRunner` in `engine/control_flow.py`). A new
check before a step belongs in there. `run()` of a node is handed an
`ExecutionContext`, which only `prepare_node` builds.

- A step starts when all steps it reads from have ended. Independent steps run
  side by side, up to `max_workers`.
- An error that ends the run starts no further step. It is raised after the
  steps at work have ended, so none of them writes into the folder of a run that
  is over. When the task of the run is cancelled, the step tasks are cancelled and
  waited for.
- A step that fails before its own work goes through `_fail_before_run`, so
  "continue on failure" hands on its error outputs in that case too.
- Before a step starts, the engine compares its required inputs with what it got
  (`inputs_without_a_value`). One without a value stops the step with a sentence
  that names step, input and link. An input of type `ANY` may be empty: an If
  chooses on it, and a step behind an error output learns from it that nothing
  failed.
- One rule names the files of a step in the run, the dry run, the check and the
  CWL runner: `outputs_by_name` in `bionodulo/nodes/planned_outputs.py`.

## Mute and Bypass

The editor saves both toggles under `node.ui`, templates under `node.meta`;
`node_flag` reads both.

A muted step does not run, and none of its outputs carries anything. A bypassed
step does not run either, but passes on what flows along its main path. The rule
is `bypass_assignment` in `ui_nodes.py`, used by the run, the dry run and the
semantic check:

1. A class with `BYPASS = {output: input}` is bypassed exactly by that map. An
   empty map passes nothing. An entry that names a port the node lacks is
   ignored and reported once in the server log.
2. A control node (If, Switch, Gate, Merge, loops, Try/Catch) passes nothing.
   Where its data goes is decided only when it runs.
3. Otherwise the main input is the first connected required port in the order of
   declaration, or the first connected port when no required one is connected. A
   parameter that was given a link counts only when no port is connected. The
   first output is filled from it when the types fit: equal, or the output type
   is a member of the input's union. `ANY` fits only `ANY`, and a list of T does
   not fit T. When they do not fit, nothing is passed at all.
4. Paired data: inputs that directly follow the main input, are connected and
   have exactly its types continue the run of the main input. Output k is filled
   from the k-th of them while it has exactly the first output's types, so two
   read files come out as R1 and R2. The run ends at an unconnected input or
   another type. `FILE`, `ANY` and parameters are never paired: these types do not
   say what a port holds.
5. No other output is filled. A reference or an index beside the main input is
   never handed on as the result, nor is a value typed into a field.

A subgraph has no class: its ports are the rule's ports, every input port counts
as required, and an output is first paired with the connected input of the same
name.

So bypassing an aligner skips the steps behind it, visibly, and does not hand
them reads under the name of an alignment. The run log has one line for each
bypassed step, for example
`Bypassed trim: trimmed_r1 carries reads.r1, trimmed_r2 carries reads.r2; left empty: report`,
or the reason why nothing was passed. The event `node_bypass` carries the same
as `passed` and `why_nothing_passed`, `run_metadata.json` keeps the lines under
`bypassed`, and the dry run shows `passed`.

## A link that carries nothing

**A connection that carries nothing skips its consumer.** When the source was
muted or skipped, or left that output empty, the step behind it is skipped with
the reason `inactive_branch` and the link that caused it. It never runs on its
own field value, a default or an empty value. The rule is the same in the outer
graph, in a subgraph and in a body.

A class with `ALLOW_INACTIVE_INPUTS` (Merge) is the exception: it runs on what
did arrive, and is skipped only when no link carries anything. Its skip names a
link that a mute or a bypass emptied, if there is one, and else the first link.

A report is the other exception. HTML Report, PDF Report, QC Dashboard and
MultiQC are `MADE_FROM_WHAT_ARRIVED`: they run on the results that did arrive when
a step before them was muted, was skipped because of that, or is on a branch that
was not taken, and are skipped only when no data link carries anything.

- `missing_results` in `engine/mute_bypass.py` lists each link that brought
  nothing, with the title of its step, the reason and the place it would have had
  in the list. The report reads it from its context and names the results in a
  section of its own; MultiQC writes its own page, so there only the run says it.
- The log of the step, `links_without_a_value` in `run_metadata.json` and the
  details of the run name them too, also when the result comes from the store.
- What is missing is part of the key, with its name, reason and place, so a
  complete report and one with a gap are never taken for each other.
- The names a person gave the sections go by position. A missing result keeps its
  place. One that may have been a list of any length takes the names behind it
  away, and those sections are called after their files.
- A linked title or text that brings nothing falls back to its field and is named.
  A path typed below a link that brings nothing is not used in its place.
- The flag is no control-flow flag: a bypassed report passes on what it always did.
- A step that failed, or ran without making the output, is not named in the
  report. What a step gets after a failed one is an open choice.

A link can also be empty although its source ran: the step did not make that
output, or it failed and the run went on. Then the consumer runs on the value it
holds itself, and a gathering input goes on with what came. The step's log warns
and names input and link, and `run_metadata.json` keeps the sentence under
`links_without_a_value`. The error output of a step that did not fail is empty
as it should be and gives no warning.

## Loops and Try/Catch

Who owns a step:

- A step that two nested control nodes reach belongs to the innermost one and
  reads the values of the bodies around it.
- A step that a control node reaches by itself belongs to that node, never to a
  loop that only pulled it in as a source.
- A source that only loops pulled in belongs to the outermost of them; of loops
  side by side to the one whose id sorts first.
- A step that a loop and a Try/Catch side by side both reach by themselves goes
  to the loop, and of two Try/Catch nodes to the one listed first. Of two loops
  side by side only one can be the owner, so a step that
  would run is refused (below); where one of the loops is muted or bypassed, the
  other one owns the step, and the step is skipped because of the empty link.

What waits, and what is refused:

- A control node waits for every step its body reads, at any depth.
- A step in a body may not read an output that its own control node has only at
  its end (`results`, `count`, `error_info`). Validation, plan and dry run refuse it
  and name the output to use: `iteration` in a loop, `try` or `catch` in a
  branch. Another link into the same input makes up for it, unless the input
  gathers a list.
- A step that the passes of two loops feed, of which neither is inside the other,
  is refused (`meeting_steps` in `control_flow.py`): it would run in one loop
  without the value of the other. Validation, plan and dry run name the step
  where the loops meet, not those behind it, and the loops. Two ways out: link a
  value of the outer loop's pass to the inner loop, which puts it inside, or read
  the `results` of one loop. A step or a loop that is muted or bypassed is not
  refused, nor is a source that both loops pull in.
- Control nodes that each sit in the other's body are refused as a cycle.
- A Try/Catch whose branch cannot be ordered fails before any of its steps runs.
  That is a fault of the wiring, not a failed attempt for the catch branch.
- Bodies are ordered by the node list and then by links, never by the order of a
  set, so a run does not change with Python's hash seed.

One pass has a state of its own. A branch inside a loop pass sees that pass's
state and number. A step in a body always runs: a result made for one pass is
not replayed for another. What a failed pass means is the construct's own rule:

| Construct | A failed pass |
| --- | --- |
| For Each | ends the loop; with `stop_on_error` off it leaves an error entry |
| Parallel For | counts as a failed chunk |
| While | fails the loop |
| Try/Catch | is tried again or runs the catch branch |

What a pass hands back:

- With a link into the control node's result input, the value of that link, or
  nothing when it carried none. Without one, the output of the last step of the
  body: the last node in running order that no other body node reads. That
  follows from the graph alone, so a mute never makes another step's output the
  result. With several last steps the log says which one is taken.
- **No result is not an empty value.** For Each and Parallel For leave such a pass
  out, so a loop with an If works as a filter. A While loop keeps its value, and a
  Try/Catch has no `output`. When no pass had a result, `results` or `output`
  carries nothing and its readers are skipped; the other outputs stay. A loop over
  no items hands on an empty list. In a While loop a pass that returned `None` did
  return something; only `NO_RESULT` means nothing.
- A loop or Try/Catch is skipped only when no step of its body would run or pass
  anything on. A muted step never keeps the steps beside or before it from
  running.

What a body holds exists inside it only. A link from a body to a step outside
carries nothing: that step is skipped, and the run warns. The exception is a
source a loop pulled in (a constant, a state reader). It depends on nothing the
loop hands out, so it also runs once outside for whoever reads it there, and
takes along the pulled-in sources it reads itself. A source that the loop node
reads is an input of the loop and is not pulled in; a state reader that feeds
its own loop runs once beside it as well. A loop pulls in what a pulled-in source
reads, and so on, except a source that reads the loop or one of its steps.

## Subgraphs and Sub-Workflow runs

A subgraph is part of the workflow around it. Its inner workflow has parameters
of its own: validation checks `{{name}}` against what it declares and
`subgraph_seed`, and run and dry run hand it the seed and nothing else
(`inner_run_parameters` in `engine/subgraph.py`).

Its ports are links for the steps inside. A bypassed inner step passes on what an
input port feeds it. An output port carries nothing when the inner step behind it
did not run or left that output empty. A step that ran and left outputs empty
lists them under `inactive_outputs` in its result and in the plan of a dry run.
The dry run tells the inner plan which inputs are fed and which outputs are read,
but names no value for a port.

A Sub-Workflow step is something else: it loads a workflow while the run is going
and starts it as a run with an id, a folder and an environment of its own.

- It hands the inner run `emit=emit_from_own_run(context)` and
  `_started_by=context`, and nothing else sets the place of an event. To the run
  around it the inner steps look like those of a subgraph; start, end and refusal
  of the inner run stay inside.
- A run that takes longer than `timeout_seconds` of its step is stopped, and only
  that step fails (`run_within` in `engine/scheduler.py`): the inner run has a
  cancel event of its own that follows the outer one. A retry policy, continue on
  failure or a catch branch then acts as after any failure.
- Where its files lie, and how a reader finds them, is in
  [steps](steps.md#a-run-inside-a-step).

An HPC job runs its workflow in the same sense as a run of its own
(`bionodulo/execution/hpc_job_runner.py`). Only the two HPC steps use the
scheduler back ends in `bionodulo/hpc/`, and whether these stay is an open
choice.

## Stop

Stop reaches a step in one of two ways.

- A tool, or a run inside the step, is ended by the stop itself.
- A step that only waits, for a clock, a file or an answer that comes through an
  HTTP client such as httpx, is broken off by the engine half a second later
  (`until_stopped` in `engine/scheduler.py`, for every step whose `run` awaits), at
  every level. The step needs no code for it, so this holds for a custom step
  too. One that has to put something in order watches `context.cancel_event` or
  uses `finally`.

A step is not broken off while a worker thread of `asyncio.to_thread` or a program
is at work, because these would go on writing into the folder of a run that has
ended. Reading from an asyncio stream looks like reading from a program and is
not broken off either. What a step returns or raises after it was broken off does
not count: it is cancelled, not failed, no retry policy or catch branch acts on
it, and nothing is stored. A step that says it was cancelled in a run nobody
cancelled has failed.

## Threads

The engine raises `threads` of a step to the cores of the machine, or to
`BIONODULO_MAX_THREADS`, but not beyond the `max` that the input declares
(`auto_scale_threads` in `engine/node_policy.py`). A higher value in the workflow
is kept, and the step's own check answers it. The passes of a Parallel For share
the cap. The key of the result holds the value for the whole machine, so do not
"correct" it to the share or the maximum: stored results would be lost.

## What a run says about steps it left out

A run that skipped steps still ends `completed`, so it says what happened. Each
skipped step carries its reason and the link.

A warning in the log and in `run_metadata.json` (`warnings`) is written only when
a mute or a bypass kept something from running: one line for each such step, with
the outputs it left empty and the steps that were skipped because of it. A muted
step that only muted steps read writes nothing, so a chain muted on purpose stays
quiet. A subgraph gets such a line for its ports and lists them under
`withheld_outputs`. A branch that an If did not take is ordinary control flow and
gives no warning. A report says of such a branch too what it was made without.

What the engine does not do is listed under
[limits: runs, loops and retries](limits.md#runs-loops-and-retries).
