# Queue, history and events

This page says what happens around a run: how it waits, what is kept of it, what a
restart does, and how others hear of its progress.

| Module | What it does |
| --- | --- |
| `bionodulo/execution/queue.py` | `RunQueue`: waiting, running and finished runs |
| `bionodulo/execution/run_store.py` | `RunStore`: `runs/runs.db` |
| `bionodulo/execution/checkpoints.py`, `engine/resume_check.py` | Checkpoints, and whether one still fits |
| `bionodulo/contract/run_events.py`, `bionodulo/execution/events.py` | The names of the events and how each kind is treated |
| `bionodulo/core/events.py`, `bionodulo/api/websocket.py` | From the engine to each client |
| `bionodulo/workflow/trigger_runner.py` | Due triggers |

## The queue

One queue lives inside the server process. There is no broker and no second worker
process, and one app instance serves a workspace. Redis can only back the limits on
requests (`api/rate_limits.py`).

Runs execute one at a time (`max_concurrent_runs: 1`). Inside a run up to four steps work
at once (`max_workers: 4`; `BIONODULO_MAX_WORKERS` overrides). "Parallel nodes" in the
settings means steps of one run. Every run comes in through `RunQueue.submit`, after
[the check](engine.md#the-check-before-a-run).

## What is kept

`runs/runs.db` keeps every run and its events. Only a person who deletes a run or clears
the history removes one, or the retention setting, which is off by default. Of one run at
most 1,000 events stay; those from inside a loop, branch or subgraph go first, so the
numbers may have gaps. The reasons and details are in
[decision 0001](../decisions/0001-error-taxonomy-and-run-event-log.md).

`runs/<run id>/run_metadata.json` holds what the run says about itself. Fields that other
parts read: `workflow_id` in queue, history and run; `node_statuses` with `type` and
`error`; `folder` of a step; `started_by`; `run_dir` in `GET /api/runs/{id}`.

`bionodulo.queueHistorySize` only limits how many finished runs are held in memory. The
store is sorted by when a run was created and memory by when it finished, so an offset is
never the number of runs listed.

## After a restart

`RunQueue.recover` marks every run that was cut off as `interrupted`. That is all, unless
`on_interrupt` is `auto_resume`. Then:

- runs that were still waiting are queued again;
- runs that **this** restart cut off go on from a checkpoint that covers their unfinished
  steps. Older interrupted runs stay, so restarts cannot loop;
- a run without such a checkpoint stays interrupted;
- a run that the check refuses stays interrupted too, with the reasons under
  `recovery_refused`.

## Retry, and going on from a checkpoint

A run that goes on from a checkpoint leaves out the steps before it. That is right only
when these steps would still give the same.

**Which checkpoints are candidates.** Retry and recovery look for one that leaves out only
finished steps (`covering_checkpoint`): each step that is not run again has finished, or
was skipped with all it waits for finished. They name the candidates
(`resume_checkpoint`, `resume_earlier`); without one, Retry starts from the beginning, and
the log says so when the run has checkpoints. Retry looks for one after a run that failed,
was stopped or was cut off by a restart; one that completed is run from the beginning. A
retry of a resumed run repeats that resume while it can be planned. A checkpoint inside a
subgraph or a body is not used.

**Whether one still fits** is decided by the engine when the run starts, because a file
can change while the run waits. The Checkpoint step writes into its file what the keys of
the steps before it are made of (`made_from`): the definition of every step at every level,
where its tool came from, and each file from outside with its fingerprint. A run that
failed or was stopped keeps what its steps had read in `run_metadata.json`.
`resume_check.py` works all of it out again and compares:

- **Chosen by the app** (Retry, `auto_resume`): when something changed, the next earlier
  checkpoint is tried, and when none fits, the run starts from the beginning, where
  unchanged steps come from the store. One without such a record is not used.
- **Chosen by a person:** the run is refused with a sentence that names what changed.
  Running the changed steps again unasked could take days, and handing on the saved value
  would be wrong. A change behind the checkpoint does not matter. One without a record is
  used, with a warning in the log.

**A person can ask for new results without a change that shows:** force a step, switch the
cache off for a run, or clear the store. So the record also keeps what the result of each
step was called for its readers (`called`) and which name the store had when the run
began (`cleared`). A run that goes on from a checkpoint keeps the name in that one. When
one of them is another now (`asked_anew`), the app does not take the checkpoint. A person
who chooses it gets it, with a warning.

The log says where the run starts and why (`start_notes`). A step that draws a random
number is the same for this check, whatever it would draw now.

## Events

The names are declared once in the contract, because the editor, the MCP tools, the
website and the cloud worker match the same strings. Engine code imports the constants and
sets of `execution/events.py`: `DURABLE_EVENTS` (written to the store),
`DROPPABLE_EVENTS`, `RUN_TERMINAL_EVENTS`, `NODE_TERMINAL_EVENTS`.

Every event about a step says where the step runs: `scope` is `outer`, `loop_body`,
`try_catch` or `subgraph` (the steps of a Sub-Workflow count as the last). An event from
anywhere but the run's own graph also carries `scoped_id`, the id behind the steps it runs
in: `loop@0003/align`, `guard@try-1/fetch`, `sub/align`. Beside it stand `loop_parent` and
`iteration`, or `try_catch_parent` and `branch`.

- **Count progress from `outer` events only,** in the editor and in the worker. A bare id
  repeats once for each pass.
- Log notes from inside a subgraph carry `host`, the id of the outer subgraph step. Never
  cut `subgraph_path` at a dot: ids may hold dots.
- The editor files lines, pictures and downloads of an inner step under its place on the canvas:
  `scoped_id` without the parts that hold `@` (`sub/plot`; `stepKey` in
  `web/src/features/runs/bindRunEvents.ts`). So a step of the canvas with the same id never
  shows them.
- In a cloud run a log line carries that place as its `node_id`. A node event keeps the bare
  `node_id` with `scoped_id` beside it, because the editor joins the two itself and a place
  in `node_id` would stand there twice (`infrastructure/worker/README.md` in the website
  repository).
- `node_retry` says that an attempt of a step failed and another follows: `attempt` is the number of the next one,
  `max_attempts` how many there are, `error` why the last one failed (without the credentials that are known) and
  `delay_seconds` how long the step waits.
- `node_complete` and `node_cache_hit` carry `folder`, the folder the step worked in. When
  the engine itself stops, the cloud worker tells whole files from half-written ones by it
  (worker README in the website repository, "When the engine itself stops").

## The socket

A client of `/ws` gets `connected`, then a `snapshot` of the queue with the states of the
running steps and the time it was taken, then every event, and a `ping` after 30 seconds of
silence. The server ignores what a client sends.

Each client has a queue of 1,000 events (`SUBSCRIBER_QUEUE_SIZE`). One that is too slow
first loses droppable events (log lines, previews, progress). When nothing can be
dropped, its backlog is replaced by a new snapshot, so it never misses the end of a run.
While collaboration is on, a socket without a token is closed with 4401.

What the editor makes of all this is on [its page](editor.md#runs).
