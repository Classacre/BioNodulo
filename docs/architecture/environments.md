# Tool environments

A workflow's tools are installed with pixi into one environment that holds what the
workflow needs and nothing else. A subgraph is part of the workflow around it, so its
tools are in there too.

| Module in `bionodulo/environments/` | What it does |
| --- | --- |
| `plan.py` | Which packages a workflow needs, the id they give, the manifest |
| `constants.py`, `tool_versions.py` | The versions of packages and named environments |
| `custom_steps.py` | The versions that a person's own steps name |
| `lockfiles.py`, `locks/` | The committed locks and those in the cache |
| `pixi.py` | The pinned pixi in `~/.bionodulo/pixi` and how it is called; one of another version is used only when that cannot be fetched |
| `store.py` | The folders `<workspace>/envs/<id>`, or `~/.bionodulo/envs/<id>` when that path has a space (`envs_root`) |
| `provision.py` | From plan to installed environment; the only way there |
| `platform_support.py` | Which platforms each committed lock covers (generated) |

`manifest.py` only keeps older import names alive for the cloud worker. Import from the
modules above. How a step names its packages and the version of its tool is in the
[guide to writing a step](../node-authoring.md).

## One run, one environment

`workflow_to_environment_plan` reads the nodes of every level (`nodes_at_every_level`).
Install, `/api/manager/resolve`, the readiness answer of `/api/workflow/validate`,
`scripts/solve_env_lock.py`, the audit of the template locks and the cloud worker all
read this one plan. The id of an environment is made from its packages, so two workflows
with the same tools share one. A workflow whose steps name no package needs no
environment and is ready at once.

A run decides once, from the workflow that was started, whether its tools run in the
environment (`resolve_workflow_env` in `execution/engine/env_prefix.py`). Bodies and
subgraphs at any depth are handed that decision and never work one out. A tool starts
as `pixi run --locked --manifest-path <env>/pixi.toml`, with `-e <name>` for a named
environment.

A step in the common environment also has the programs of the workflow's named
environments on its PATH (`tool_bin_dirs`). A step in a named one gets nothing added.

## Isolation

| `env_isolation` | Where a tool comes from |
| --- | --- |
| `off` | The system PATH |
| `auto` (default) | The environment once it is installed, else the system PATH |
| `always` | The environment; while it is not installed, a step that would start its tool fails |

Under `always` the check stands where the PATH would be used, in
`ExecutionContext.run_command`. It raises `EnvironmentMissingError` (`error_code:
environment_missing`), and no retry policy repeats it, also not for a subgraph that
failed because of it: nothing installs tools while a run waits. Code that wraps the
failure of a step keeps this type. Not affected are a step that starts no command, one
that names no package, one taken from the store, and a declarative CWL step.

The dry run says it beforehand, as `environment_missing` on the plan entry. It is a
condition ("if this step starts a tool"), because a plan cannot know that. The editor
names these steps in the message of the dry run
(`web/src/features/runs/dryRunStops.ts`).

## Named environments and versions

- A class can name an environment: `ENVIRONMENT = {"type": "pixi", "name": ...}`. Its
  packages go there, and two steps that name the same one share it. A declaration that
  cannot be read stops the run before its first step.
- A builtin step also gets there by the version of its tool. The version it names for
  the package it lists **first** decides (`node_environment_name`): the version the whole
  app shares leaves the step in the common environment, one that `tool_versions.py` lists
  puts it in that environment. Tools that cannot stand beside samtools and bcftools have
  such an environment although they use the shared version
  (`TOOLS_APART_FROM_SAMTOOLS`). A helper package never moves a step.
- Inside one environment every package has exactly one pin, from one table. A builtin
  step picks an environment and never brings a version into it. A step whose version no
  environment promises keeps the shared one, and
  `tests/environments/test_node_versions.py` names it with a reason.

**A custom step brings its own versions.** One that it names, behind a package or in a
version field, goes into the manifest, the id and the key of its result. When a builtin
step of the same environment needs another version, or two custom steps name two, the
plan is refused with both steps and the package. A step gets out of that by naming an
environment of its own. A version inherited from a builtin class does not count.

**Of a step that is not installed** the workflow file itself says what it needs
(`node_info`), and the file can come from anybody. An entry counts only when it is the name
of a conda package; anything else is left out, with a line in the server log that names the
step. The writer of the manifest refuses such a text a second time (`_dependency_line`).

A `requirements.txt` beside a custom step is something else: it is about the app's own
Python, in which the step runs. `bionodulo/manager/requirements_file.py` reads it as pip
does and reports what is missing, with the command that installs it. The app installs
none of it.

## Locks and platforms

The committed folders `locks/<id>/` (`pixi.toml` and `pixi.lock`) are the source of truth
for the shipped templates. `scripts/audit_template_environment_locks.py` checks in CI
that each template has one, and that the manifest is byte for byte what the app would
write. So never let a manifest depend on the computer it is made on.

- **Linux and the cloud** install `linux-64`.
- **Windows** has no conda packages for most tools. They run in a private Linux
  ([local execution](../desktop/windows-local-execution.md)) or on the cloud.
- **A Mac** installs a committed lock when `platform_support.py` names its platform. If
  none does, it gets a manifest for its own platform alone and solves that itself
  (`needs_own_solve`), whatever the workflow. The id stays the same, because it says which
  tools there are and not where they run.

When the solver on a Mac refuses, `tools_refused_for` finds the tools in the way, the
message names them, and the refusal is kept beside the environment for a week.
`/api/manager/resolve` then answers `refused_tools` and does not offer the installation
again. Before the first attempt it answers `own_platform`: only the installation finds
out whether every tool exists for this Mac.

A step whose class says that it runs on Linux only (`LINUX_ONLY`, today Python Code with
its sandbox) would keep the tools of all other steps from a Mac. So a Mac plans its
environment without such steps (`workflow_to_environment_plan` with the platform), and
the id is that of the packages that are left. Everywhere else the plan and the id do not
depend on the platform.

- `/api/manager/resolve` names the steps in `linux_only_steps`; `rest_ready` says
  whether all others can run. The dry run carries the sentence as `linux_only`.
- The engine does not start such a step (`LinuxOnlyError`, stored as
  `error_code: linux_only`), and Python Code asks once more itself.
- The steps behind it do not run. Unlike after another failure those beside it do,
  because the person was told before the run.

## Installing

`provision` installs exactly the committed or cached lock. Without one it solves first,
but only when the caller allows it: the desktop app does, a cloud worker never.
`DependencyInstaller` runs one installation for each environment at a time. On a computer without
pixi, as every new one is, it fetches that first; the check of the computer
(`manager/diagnostics.py`) therefore never calls it missing.

In the cloud the website asks the editor image for the plan before a run and looks in the
lock cache (`execution/env_lock_cache.py`). Only when no lock is there, it has one solved
(`scripts/solve_env_lock.py`) and published; the first lock of a package set stays. The
worker computes the same plan and installs that lock. When a run goes on on a second
machine, that machine installs the lock of the first one, which the checkpoint holds as
`environment_lock.json`, or the run stops.

Pixi starts with the process's environment without its credentials. An installation may
run a package's build scripts, and a cloud worker has its run token and storage keys in
its environment.

## A run with an environment of its own

- **A Sub-Workflow step** loads its workflow while the run is going. That run decides its
  environment from that file.
- **An HPC job** runs its workflow in the job's own workspace, with its own environment
  and its own store of results.

What does not work, on a Mac above all, is listed under
[limits: environments](limits.md#environments).
