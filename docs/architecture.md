# Architecture

BioNodulo is a visual workflow editor and engine for bioinformatics. A person draws a workflow of steps in the editor; the engine runs the tools
behind them. This repository holds the editor, the engine, the node library, the desktop shell and an MCP package. The website, the cloud worker and
the service that starts cloud machines are in the separate repository `bionodulo-website`.

This page takes ten minutes. Each part has a page of its own behind it.

## The parts

```mermaid
flowchart TB
  editor["Editor<br/>web/"]
  shell["Desktop shell<br/>desktop/"]
  mcp["MCP package<br/>mcp/"]
  subgraph server["Backend: one process, server.py"]
    api["API and gates<br/>bionodulo/api"]
    queue["Run queue"]
    engine["Engine<br/>bionodulo/execution"]
  end
  tools["Tools, in the<br/>workflow's pixi environment"]
  subgraph site["Website repository"]
    website["Website and its API"]
    lambda["Shared editor:<br/>this backend in editor mode"]
    worker["Cloud worker:<br/>this engine, no server"]
  end
  editor -->|"HTTP /api, socket /ws"| api
  api --> queue --> engine --> tools
  shell -->|starts and watches| server
  mcp -->|local tools| api
  mcp -->|cloud tools| website
  editor -->|"hosted, or cloud runs"| website
  website -->|"/api/editor/*"| lambda
  website -->|starts a machine| worker
```

## Four ways it runs

Most rules differ by these, so ask first which one you are in.

| | From source | Desktop app | Shared editor (`BIONODULO_EDITOR_MODE`) | Cloud worker |
| --- | --- | --- | --- | --- |
| Server | Yes | Yes, for this computer | Yes | No |
| Run queue | Yes | Yes | No | No: one run (`execution/headless.py`) |
| Custom steps | Yes | Yes | Never | From its workspace |
| Shared sessions | Own backend | Own backend | The website's Worker | None |
| Workflows are kept | In the browser | In the app's browser storage | In the website's database | Given with the run |

`python main.py` starts it from source. The `bionodulo` command does the same, but works only from a checkout or an editable install.

## Where things are

| Path | What it holds | Page |
| --- | --- | --- |
| `main.py`, `bionodulo/cli.py`, `server.py` | The start; `create_app()` builds the application | [API and gates](architecture/api-and-gates.md) |
| `bionodulo/api/` | Routes, gates, sockets | [API and gates](architecture/api-and-gates.md) |
| `bionodulo/workflow/` | The graph, the check, export, triggers, versions, files a cloud run lacks | [Engine](architecture/engine.md) |
| `bionodulo/execution/` | Queue, engine, stored results, processes | [Engine](architecture/engine.md), [steps](architecture/steps.md), [stored results](architecture/result-cache.md), [queue and history](architecture/queue-and-history.md) |
| `bionodulo/environments/` | The tools of a workflow | [Environments](architecture/environments.md) |
| `bionodulo/nodes/` | Registry and node library | [Nodes](architecture/nodes.md) |
| `bionodulo/core/` | Settings, paths, credentials, address guard, events | [Steps](architecture/steps.md), [passwords](architecture/secrets.md) |
| `bionodulo/contract/` | What this repository and the website exchange | [Seam with the cloud](architecture/cloud-seam.md) |
| `bionodulo/ai/` | Assistant and literature search | [Assistant](architecture/assistant.md) |
| `bionodulo/collab/` | Rooms of desktop and self-hosted apps only | [Shared sessions](architecture/collaboration.md) |
| `bionodulo/manager/` | What a workflow needs and this computer lacks, example data | [Environments](architecture/environments.md) |
| `bionodulo/provenance/` | The workflow in pictures, reports, RO-Crate | [Steps](architecture/steps.md) |
| `bionodulo/converter/` | CWL, Galaxy, Nextflow and Snakemake; all export goes through `workflow/export.py` | [Portability](workflow-portability.md) |
| `bionodulo/hpc/` | SLURM, PBS and SGE, for the two HPC steps | [Engine](architecture/engine.md) |
| `web/` | The editor | [Editor](architecture/editor.md) |
| `desktop/` | The Tauri shell and the installers | [Desktop](architecture/desktop.md) |
| `mcp/` | An MCP server, installed on its own; imports nothing from `bionodulo` | [README](../mcp/README.md) |

Which of the four converters stay is an open choice.

## A run, from the press to the result

1. `submitWorkflowRun` in the editor collects parameters and files (`web/src/features/runs/runSubmission.ts`).
2. `POST /api/runs` carries the workflow itself, saved or not (`api/routes/runs.py`).
3. `validate_for_run` checks it; a workflow that is not valid goes no further (`workflow/validation.py`).
4. `RunQueue.submit` puts it in line. One run executes at a time (`execution/queue.py`).
5. `WorkflowExecutor.execute` decides about the environment and makes the plan (`execution/executor.py`, `engine/plan.py`).
6. `process_node` takes each step through its stages: skip it, take its stored result, or run it in a folder of its own (`engine/node_runner.py`).
7. Events go through `EventHub` to every client of `/ws` (`core/events.py`, `api/websocket.py`).
8. The end is written to `runs.db` and `run_metadata.json` (`run_store.py`, `engine/run_state.py`).

A cloud run takes the same steps from 5 on, inside the worker, and its events reach the editor through the website.

## Where state lives

| Place in the workspace | What it is |
| --- | --- |
| `runs/runs.db`, `runs/<run id>/` | History and events; the folders of the steps, `run_metadata.json` |
| `cache/` | Stored results (`settings.cache_dir`) |
| `envs/<id>/` | Installed tools; in `~/.bionodulo/envs` when the path of the workspace has a space, as on a Mac that had the app before 0.2.0 |
| `checkpoints/`, `workflow_triggers/` | Lists of checkpoints; triggers that wait to be confirmed or due |
| `.bionodulo/url_cache/` | Downloads |
| `bionodulo.yaml`, `bionodulo.settings.json` | Configuration of the operator; settings of the person |
| `collab.db`, `crdt_ystore.db`, `permissions.json`, `audit.db` | Versions and shares, rooms with their comments, roles, audit log |

The browser holds the rest: open tabs, local workflows, Recently closed, the sign-in.

## Rules that hold everywhere

- Links and order are read only through `workflow/graph.py`, bodies of loops only through `workflow/control_flow.py`. [Engine](architecture/engine.md)
- Every way into the queue passes `validate_for_run`. [Engine](architecture/engine.md#the-check-before-a-run)
- A step runs only through the stages of `engine/node_runner.py`, in the folder the engine gives it. [Steps](architecture/steps.md)
- A stored result is looked up only under `result_cache_key`. [Stored results](architecture/result-cache.md)
- Node classes come from the registry, never from an import of a builtin module. [Nodes](architecture/nodes.md)
- A path from outside goes through `resolve_inside` before the disk is asked, an address through `core/netguard.py`. [Steps](architecture/steps.md#what-a-step-may-fetch)
- Text that leaves the engine is masked. [Passwords](architecture/secrets.md)
- The assistant proposes a run and a person starts it, unless a setting allows more. A guest never starts one. [Assistant](architecture/assistant.md)
- What crosses to the website is declared in `bionodulo/contract/`. [Seam](architecture/cloud-seam.md)
- Generated files are generated again, never edited. [Nodes](architecture/nodes.md#generated-files)
- The shared editor keeps nothing of a person. [API and gates](architecture/api-and-gates.md)

## The pages

| Page | Read it when you change |
| --- | --- |
| [Engine](architecture/engine.md) | The check, the plan, Mute and Bypass, loops, subgraphs, Stop |
| [Steps](architecture/steps.md) | Folders, commands, what a step writes and fetches |
| [Stored results](architecture/result-cache.md) | Keys, or what a result must hold |
| [Environments](architecture/environments.md) | How tools are planned, locked and installed |
| [Queue and history](architecture/queue-and-history.md) | Queue, restart, checkpoints, events, socket |
| [API and gates](architecture/api-and-gates.md) | A route, or who may call it |
| [Nodes](architecture/nodes.md) | The registry or a generated file |
| [Editor](architecture/editor.md) | Tabs, saving, versions, runs, Issues |
| [Shared sessions](architecture/collaboration.md) | Rooms, the first sync, roles, undo |
| [Desktop](architecture/desktop.md) | The shell |
| [Seam with the cloud](architecture/cloud-seam.md) | Anything the website or the worker uses |
| [Passwords and masking](architecture/secrets.md) | Logs, errors, anything an AI reads |
| [Assistant](architecture/assistant.md) | What the assistant may do |
| [Known limits](architecture/limits.md) | Read it before you promise something |

Beside them: [development and checks](development.md), [how to write a step](node-authoring.md), [the assistant's turn](assistant-harness.md) and the
[decisions](decisions/README.md) with their reasons.
