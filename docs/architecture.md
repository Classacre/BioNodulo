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
| `bionodulo/environments/` | Runtime requirements, environment creation and committed locks |
| `bionodulo/manager/` | Custom node installation and dependency diagnostics |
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

Local execution, HPC submission and cloud workers have different runtime
requirements. The shared editor mode serves catalog and editing endpoints
without creating a local execution queue or loading user custom-node code.

### Mute and Bypass

The editor saves the two toggles under `node.ui` and templates under
`node.meta`; `node_flag` in `bionodulo/workflow/ui_nodes.py` reads both.

A muted node does not run and none of its outputs carries anything.

A bypassed node does not run either; it passes its incoming connections on.
The bypass rule (`bypass_assignment` in the same module, used by the run, the
dry run and the semantic check): outputs are filled in declaration order, each
from the first incoming connection, in input declaration order, that is not
used yet and whose declared type is compatible. A connection is used at most
once, so with two read files in, the second output of that type gets the
second file. Compatible means the declared types are equal, the output type is
a member of the input's union, or either side is `ANY`. A list of T does not
fill a T output and a type that only shares a name prefix does not either (an
index is not the file it indexes). A value typed into a widget is never passed
on. An output that finds no connection carries nothing.

A connection that carries nothing skips its consumer. A node with a connected
input whose source was muted or skipped, or left that output empty, is skipped
with the reason `inactive_branch` and the connection that caused it. It never
runs on its own widget value, on a default or on an empty value instead. The
rule is the same in the outer graph, inside a subgraph, and inside loop and
try/catch bodies; a loop or try/catch node whose body could never return a
result is skipped as well. A node class that sets `ALLOW_INACTIVE_INPUTS`
(Merge) is the exception: it runs on the inputs that did arrive.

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
only when a mute or bypass is the cause: the run log and `run_metadata.json`
(`warnings`) hold one line per muted or bypassed node that names the outputs
it left empty and the nodes that were skipped because of it. A subgraph gets
such a line for the ports a muted or bypassed node inside it left empty,
directly or through inner nodes skipped because of one, at any depth; its
result lists those ports under `withheld_outputs` next to `inactive_outputs`.
A branch that an if/else or switch did not take is ordinary control flow: its
consumers are skipped with `inactive_branch` in the same way, inside a subgraph
or outside it, and no warning is written.

## Node registry

The server starts without importing the builtin node modules.
`bionodulo/nodes/node_index.json` names the module that defines each node and
`node_metadata.json` holds what `/api/object_info` serves; a module is
imported the first time one of its nodes is looked up. When either file is
missing, cannot be read or leaves indexed nodes undescribed, the server logs
it and imports every builtin module at start instead. In a source checkout it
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

## Catalogs and compatibility

The runtime includes existing Python nodes, typed catalog definitions and
descriptor-driven CWL integrations. They share registry discovery and workflow
execution infrastructure. Older node IDs and import shims can still be needed by
saved workflows and plugins; a newer catalog does not imply every older node is
replaceable.

Generated bio.tools reference entries describe registry records and explicitly
refuse execution. Executable integrations require an admitted descriptor and
runtime evidence. See [tool integration](tool-integration.md) for the profiles
and their limits.

## Source and generated files

`templates/`, `examples/` and `tests/fixtures/` contain committed inputs.
`bionodulo/nodes/generated/` and the node index/metadata files contain generated
artifacts consumed by the application or validation tools. Maintain them with
the [catalog scripts](../scripts/README.md), rather than editing them by hand.

Build output, virtual environments, caches and local run workspaces are ignored.
Scientific receipts in [reports](../reports/README.md) are retained with their
scope and reproduction notes; they are not application state.
