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
- A node also reaches a named environment through the version of its tool. The
  version a node names for the package it lists first decides it
  (`node_environment_name` in `bionodulo/environments/plan.py`): where that
  version is the one the whole app shares, the node usually stays in the common
  environment; where it is the version of an environment in
  `bionodulo/environments/tool_versions.py`, the node runs in that environment,
  on whatever level it sits. Tools that cannot be installed beside samtools and
  bcftools have such an environment although they use the shared version
  (`TOOLS_APART_FROM_SAMTOOLS`).
- A package's version and build still come from one table per environment
  (`PACKAGE_MIN_VERSIONS` and `PACKAGE_BUILD_CONSTRAINTS` for the common one,
  `ENVIRONMENT_PACKAGE_VERSIONS` for a named one, in
  `bionodulo/environments/constants.py`). A node never carries a version into
  an environment: it only selects which environment it belongs to, and inside
  one environment every package has exactly one pin. So two nodes, and two
  levels, can never ask for two versions of one package, and nothing is picked
  silently — a node whose version no environment promises keeps the version the
  whole app shares, and the test in
  `tests/environments/test_node_versions.py` names every such node with its
  reason.
- A helper never moves a node. Only the package a node lists first counts, so a
  step that needs mash 2.3 beside its own tool stays where its tool is.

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

- ROBUST Designer, the only shipped template with subgraphs, has environment
  `db446556e9c86920` (awscli, numpy, ont-modkit, pod5, samtools, viennarna). Its
  lock is committed like every other template's, so CI runs the template audit
  without an exception. The cloud still cannot run the template: a cloud machine
  has neither its files under `data/` nor the disk for its POD5 file, as the
  template's own note says.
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
