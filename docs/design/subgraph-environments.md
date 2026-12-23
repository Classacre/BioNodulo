# One run, one environment: tools inside subgraphs

A workflow gets one content-addressed pixi environment that holds exactly the
tools it needs. A subgraph is part of the workflow around it, so the tools
inside it are tools of that workflow, and a run executes every level of it in
that one environment.

## The rule

- **The plan covers every level.** `workflow_to_environment_plan`
  (`bionodulo/environments/plan.py`) reads the nodes through
  `nodes_at_every_level`: the nodes of the top level and, in place of each
  subgraph node, the nodes of its inner workflow, at any depth validation
  allows (`MAX_SUBGRAPH_DEPTH`). Notes and frames add nothing. Everything that
  installs or reports an environment reads this plan: Install
  (`/api/manager/ensure-workflow-env`), `/api/manager/resolve`, the readiness
  part of `/api/workflow/validate` (what the website's preflight solves),
  `scripts/solve_env_lock.py`, the template lock audit and the cloud worker.
- **The environment is decided once per run**, from the workflow the person
  started (`resolve_workflow_env` in `bionodulo/execution/engine/env_prefix.py`),
  and travels in the run's plan. Loop and try/catch bodies use that plan; the
  inner run of a subgraph is handed the decision (`execute(..., _workflow_env=)`,
  and the same for the dry run) and never works out one of its own. A tool on
  any level starts with the same `pixi run --locked --manifest-path <env>/pixi.toml`
  prefix, plus `-e <name>` for a named environment.
- **Isolation.** `off`: tools from the system PATH, as before. `auto`: inside
  the environment once it is installed, otherwise from the system PATH, as
  before. `always`: inside the environment; while it is not installed, a step
  that needs a package fails when it would start its tool, with a message that
  names the environment, instead of taking whatever version of the tool the
  computer has (before this change `always` behaved like `auto`). The check
  sits where the system PATH would be used, in `ExecutionContext.run_command`.
  A step that starts no command (one that works in the app's own Python, as
  ROBUST Designer's numpy steps do), a step that needs no package, a step
  replayed from the cache and a declarative CWL step (it brings its own
  verified runtime) are not affected. A step replayed from the cache under
  `always` was made in an environment with the same pins: a result made with a
  tool from the system PATH is stored under another key ("Result cache keys"
  in `docs/architecture.md`). No retry policy repeats the refusal. The dry run
  gives the same reason beforehand, as `environment_missing` on the plan entry
  of every step that needs a package and has no stored result to replay, on
  any level; it is worded as a condition, because the preview cannot know
  whether a step starts a command.

## Named environments and pins on an inner level

- A node class that declares a named pixi environment
  (`ENVIRONMENT = {"type": "pixi", "name": ...}`) puts its packages into that
  named environment of the run's plan, whatever level it sits on. Two levels
  that name the same environment share it. A declaration that cannot be read,
  on any level, fails the plan: the run stops before its first step with
  "Invalid environment declaration: ...", and Install refuses.
- A package's version and build come from one table keyed by the package name
  (`PACKAGE_MIN_VERSIONS`, `PACKAGE_BUILD_CONSTRAINTS` in
  `bionodulo/environments/constants.py`). Neither a node nor a level can pin a
  version of its own (the plan does not read a node class's
  `CONDA_PACKAGE_CONSTRAINTS`), so two levels cannot ask for two versions of
  one package: a package used on several levels is in the environment once,
  with its one pin. There is no conflict check because no input can produce a
  conflict. If a way to pin per node or per level is ever added, the plan must
  refuse a disagreement with one error that names the package and both places;
  it must never pick one of them silently.

## What changes for existing installs

- **A workflow without a subgraph** keeps its plan, its environment id and its
  manifest byte for byte. Every shipped template without a subgraph still names
  its committed lock bundle (tested).
- **A workflow with a subgraph** gets a new environment id once, because the id
  now covers the inner tools. Before, Install provisioned the top-level tools
  only and each subgraph looked for an environment of its own that nothing
  installed. After the update the workflow's environment shows as not
  installed and Install provisions the new one. The old folder
  (`<workspace>/envs/<old id>`) is left alone: the Environment panel lists it
  and its Delete removes it, like any unused environment. Nothing is deleted
  automatically. A retry or a resume works the environment out again from the
  workflow and so uses the new id.

## Committed locks and the cloud

- No committed bundle changes. ROBUST Designer, the only shipped template with
  subgraphs, moves from "no packages" to environment `abe4be5848158d47`
  (awscli, numpy, ont-modkit, pod5, samtools, viennarna), for which no bundle is
  committed yet. The template audit reports it as missing (before: invalid,
  because it did not know the node types `group` and `subgraph`); CI keeps
  `--known-failure robust_designer.json` until a bundle is solved
  (`scripts/solve_env_lock.py`), reviewed and committed, and then drops the
  option.
- In the cloud the website's preflight asks the editor image for the run's
  environment and, when no lock exists, has its manifest solved and published
  to the lock cache; the worker computes the same plan and installs that lock.
  Both sides compute the plan with the app's code, so the editor image and the
  worker image must come from the same app commit (the release pins both). A
  newer worker behind an older editor image would find no lock for the new id
  and refuse the run before any step. No website code changes.

## What is a run of its own

- The Sub-workflow node loads a workflow file while the run is going and
  starts it as a separate run with an id of its own. That run decides its
  environment from that file; the plan of the outer workflow cannot know a
  file named by a value.
- An HPC job (`bionodulo.execution.hpc_job_runner`) runs the workflow it was
  given as a value, in the job's own workspace: its own run and its own
  environment. Its result cache stays in the job's workspace whatever project
  root the job's settings name.
