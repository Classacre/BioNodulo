# Guide for people and agents working in this repository

Read this first, then [docs/architecture.md](docs/architecture.md) for how the parts work
together. APP means this repository, SITE the website's, `bionodulo-website`.

## 1. What this repository is

BioNodulo is a visual workflow editor and engine for bioinformatics, GPL-3.0 (the contract: MIT). APP holds the
editor, the engine, the node library, the desktop app and the MCP package. SITE holds the
website, its API, the public documentation, the cloud worker, the service that starts cloud
machines and the shared sessions of the hosted editor. SITE has an `AGENTS.md` of its own:
read it before you change SITE.

`main` is what gets released. A push to `main` with green CI can start a release of the cloud
and of the desktop app (section 8).

In the code a step of a workflow is a node.

## 2. Map

| Path | Holds |
| --- | --- |
| `main.py`, `bionodulo/cli.py`, `server.py` | The start: command line, then `create_app()` |
| `bionodulo/api`, `core`, `contract` | Routes and gates; settings, paths, credentials; what APP and SITE exchange |
| `bionodulo/workflow`, `execution`, `environments` | The graph and its check; queue and engine; the tools of a workflow |
| `bionodulo/nodes` | The registry; the shipped steps in `builtin/<family>_family/` |
| `web`, `desktop`, `mcp`, `integrations` | Editor (React, Vite); Tauri shell; MCP server; plugin packages for AI clients |
| `contract` | The export of `bionodulo/contract`, never edited |
| `templates`, `data` | Bundled workflows, and the data they need |
| `tests`, `scripts`, `docs`, `reports` | Python tests; [maintenance scripts](scripts/README.md); guides; dated evidence |

[The architecture page](docs/architecture.md#where-things-are) has every package with the page that explains it.

## 3. Commands

From the root, in a POSIX shell (Git Bash on Windows). `make` takes the Python of `.venv`;
from a git worktree pass `PY=<interpreter>`.

| Command | What |
| --- | --- |
| `make install` | Python with the `dev` extra, and `npm ci` |
| `make dev` | Backend on 8765 and Vite on 5173 |
| `make verify` | Lint, type ratchet, tests, build |
| `make ci` | Everything CI's jobs Python quality, Python and Frontend check |
| `make lint`, `make typecheck`, `make test`, `make build` | One of these alone |
| `make catalog` | Writes the node index and the catalogue lock again, after any change to nodes |
| `make catalog-check`, `make locks-check` | Generated files and template locks; `pixi.lock` |
| `make e2e` | Playwright; needs the backend on 8765 |
| `python -m bionodulo.contract export --out contract` | Writes the contract again |
| `python mcp/scripts/vendor_masking.py` | Writes the MCP package's copy of the masking rule again |

[docs/development.md](docs/development.md#checks) lists every check with the CI job that runs it.
"CI gate" is the one required job and waits for all others; a cancelled job is not a pass.

## 4. Ports

| Port | Who | Set in |
| --- | --- | --- |
| 8000 | `python main.py` | `bionodulo/cli.py` |
| 8765 | The backend of `make dev`, Vite's proxy target, last fallback of the MCP package | `Makefile`, `web/vite.config.ts`, `mcp/src/bionodulo_mcp/config.py` |
| 5173 | Vite and Playwright | `web/vite.config.ts`, `web/playwright.config.ts` |
| 5175, 5176 | The browser test of the MCP workbench | `web/e2e/mcp-workbench.config.ts` |
| 8188 | Desktop app. Taken: one of the next 50, else any free one | `desktop/src-tauri/src/supervisor.rs`, `port.rs` |
| 8300 | Desktop app under WSL2, by the same rule | `desktop/src-tauri/src/wsl.rs` |
| 8080 | The hosted editor in its Lambda image | SITE `infrastructure/docker/Dockerfile.editor-lambda` |

Never assume the port of a desktop app: read [its discovery file](desktop/README.md#discovery-file) and ask `/api/health`.

## 5. Nodes

[Writing a step](docs/node-authoring.md) has all the rules. These break something far away:

- A `NODE_ID` never changes and is never removed or given to another step: saved workflows name steps by it.
- The app finds a builtin node only through the generated index. Run `make catalog` after a change, and after
  every merge that touches the index files; never edit them or pick a side ([generated files](docs/architecture/nodes.md#generated-files)).
- Code gets a node class from the registry and never imports a module of `bionodulo/nodes/builtin` itself.
- That no import of a module is found does not prove it dead: nodes register themselves, and saved workflows,
  templates and custom steps name nodes and older paths as text.
- A step that gives another result raises its `CACHE_VERSION` ([results that are stored](docs/node-authoring.md#results-that-are-stored)).
- The steps of csvtk, seqkit, seqfu, taxonkit, unikmer, vcflib and EMBOSS are generated: change the correction, not the step.
- Unit tests do not show that a tool gives right results: [verifying a node](docs/testing/node-verification.md).

## 6. Engine and API

One place for each of these; do not write a second.

| For | Use |
| --- | --- |
| Links and order of a workflow | `bionodulo/workflow/graph.py`; bodies of loops `bionodulo/workflow/control_flow.py` |
| A path from a workflow, a request, a page or a model | `resolve_inside` (`bionodulo/core/paths.py`) before the disk is asked, with a row in `tests/test_no_lookup_before_run.py` |
| An address from outside | `assert_safe_url`, `assert_safe_url_async` (`bionodulo/core/netguard.py`) |
| A key the app keeps, for an address a step names | `bionodulo/core/key_addresses.py`; an error a step logs itself: `context.hide_credentials` |
| Starting a program | An explicit `env` such as `sanitized_parent_env()`, and `working_folder()` for its folder (`bionodulo/execution/subprocess_runner.py`) |
| Reading a program's output | `bionodulo/execution/line_reader.py` |
| A POSIX shell | `bionodulo/execution/posix_shell.py` |
| Showing a command | `display_command` (`bionodulo/execution/subprocess_runner.py`) |

- Disk and name lookups in an async route run in a thread.
- A route on no list is closed to the hosted editor and to guests of a tunnel; that is the right default
  ([the two lists](docs/architecture/api-and-gates.md#the-two-lists-of-routes)). A new route changes `tests/api/test_route_table.py`.
- In `server.py` each step of the clean-up at exit has a guard of its own. Give a new one its own too.
- Read [the known limits](docs/architecture/limits.md) before you promise something. A repair takes its line out, a new limit adds one.

## 7. Passwords

- What counts as a secret is decided in `bionodulo/contract/secret_keys.py` and `bionodulo/core/credentials.py`. The
  rule has copies in the MCP package, the editor and SITE: [change all six places at once](docs/architecture/secrets.md#the-copies-of-the-rule).
- A change of the rule gets a case in the shared tables, and their checksum changes in both repositories.
- What an AI program reads of a run goes through `bionodulo/api/program_readers.py`, or `tool_result_for_model` in `bionodulo/ai/tools.py`.
- A page that a step wrote is sent with `SANDBOX_POLICY` (`bionodulo/api/routes/previews.py`); never add `allow-same-origin`.
- A new secret in a query string is added to `bionodulo/api/log_masking.py`.

## 8. The seam with the website, and releases

[The seam with the cloud](docs/architecture/cloud-seam.md) explains APP's side, SITE `docs/architecture.md` the other.

| What crosses | Here | In SITE |
| --- | --- | --- |
| The contract | `bionodulo/contract`, exported to `contract/` | A copy in `packages/types/src/contract`, written by `node packages/types/scripts/sync-contract.mjs <APP checkout>` |
| The hosted editor | `web/`, `contract/`, `templates/`, the node index and metadata | SITE `apps/web/scripts/build-editor-spa.sh` builds the released commit |
| Its server | `main.py`, `server.py`, `bionodulo/`, `templates/`, `pyproject.toml`, `README.md`, `LICENSE`, `THIRD_PARTY_NOTICES.md` | SITE `infrastructure/docker/Dockerfile.editor-lambda` |
| The cloud worker | `bionodulo/`, `pixi.toml`, `pixi.lock`, `pyproject.toml`, `templates/data/`, `LICENSE`, `THIRD_PARTY_NOTICES.md` | SITE `infrastructure/docker/Dockerfile.worker` |
| The release | The commit, the version, the catalogue digest | SITE `packages/types/release/app-release.json`, never edited by hand |

Moving or renaming one of these breaks a build in SITE.

**A change to both repositories**

- Work on branches of the same name and push APP first. On a work branch the website's worker tests run beside
  APP's branch of that name, else the commit in the variable `BIONODULO_APP_COMMIT`, else the recorded release (SITE
  `infrastructure/ci/app_revision.py`). SITE's `master` never takes a branch: the recorded release, else the variable.
- After a change to the contract, export it here and take the copy in SITE. `CONTRACT_VERSION` rises only when a field changes its meaning or goes.
- The worker uses modules and functions of this package by name. A renamed function breaks it while every test here stays green
  ([what it uses](docs/architecture/cloud-seam.md#the-cloud-worker)). A new module goes into `WORKER_START_MODULES` in
  `tests/test_declared_dependencies.py`.
- A new kind of file that the engine writes into the folder of a run counts as a result for the worker. When it is only a record or a log,
  name it in SITE `infrastructure/worker/README.md`, "What must be stored for a run to count as finished", and in the code beside it.
- The rule which versions of a workflow are kept stands in `bionodulo/workflow/versions.py` and in SITE `apps/web/lib/workflow-versions.ts`. Change both.
- `.dockerignore` is an allow-list for the worker image. A file the worker newly needs is admitted there, with a case in `tests/test_worker_build_context.py`.

**The version.** `python -m scripts.set_version <version>` writes it into every file that declares it. The same commit adds
`docs/releases/<version>.md`, named as npm spells the version (`0.1.1-alpha.8`), or the desktop release goes out without a text.
That text also appears where relative links do not work, so it uses full addresses.

**Cloud release.** `ci.yml` calls `cloud-sync.yml` after the gate; it does nothing unless the variable `CLOUD_SYNC_ENABLED`
is `true`. Without a prepared commit (below) it also does nothing when SITE's `master` already declares this version.
Otherwise `scripts/cloud_sync.py` takes these steps:

1. SITE already holds the copy of this commit's contract, or the release stops before anything is built.
2. SITE's `deploy-backend.sh` builds both images from this commit, rolls them out and records the release in `app-release.json`.
3. That file is pushed to SITE's `master`. The push is the switch: Vercel builds the website and the editor from it.

`CLOUD_SYNC_WEBSITE_REF` names a prepared commit of SITE for one release. Clear it afterwards, or every later push to `main` fails.

**Desktop release.** When the version on `main` has no complete release, `ci.yml` calls `desktop-release.yml`. It builds a draft for
Windows, Linux and both kinds of Mac, checks the signatures and publishes. A published version is never replaced
([what runs in CI](desktop/README.md#what-runs-in-ci)).

**A push without a new version.** A new version on `main` releases both. Once a version is out, a push that keeps it releases no
desktop app, and the cloud only when `CLOUD_SYNC_WEBSITE_REF` names a prepared commit of SITE or `cloud-sync.yml` is started by hand
with both commit ids. Otherwise the cloud job ends green without building or pushing anything: the repair is not live.

**Plugins.** The archives of `integrations/` have versions of their own. A released archive is never replaced: a change there needs a new version.

## 9. Desktop

- The installer ships only what `desktop/scripts/backend-files.mjs` names. A new data file goes on that list.
- What you add from somebody else (a script, data, a program, an icon) gets its row in `THIRD_PARTY_NOTICES.md` and its text in
  `bionodulo/licenses/`; `tests/test_third_party_notices.py` asks for both.
- The editor talks to the shell only through `web/src/desktop/host.ts`, and a shell command needs a line in
  `desktop/src-tauri/src/command_list.rs` and a grant in a capability file ([IPC boundary](desktop/README.md#ipc-boundary)).
- Every program the shell starts gets `clean_environment`, and every way out goes through `desktop/src-tauri/src/leaving.rs`.
- Leave `desktop/src-tauri/tests/start_and_leave.rs` and `wsl_smoke.rs` to CI: they use the data folder and the Linux of an installed app.

## 10. Editor

[The editor page](docs/architecture/editor.md) explains these.

- An action is a command in `web/src/commands`, not a key listener of its own. Command ids never change: shortcuts are stored by id.
- Dialogs and menus come from `web/src/components/ui`; one that loads on first use opens through `web/src/features/modals/modalRegistry.ts`.
- What is not needed at the start loads on first use, with its English texts. Never raise the
  [start-up budget](docs/development.md#editor-start-up-budget) to make a change fit.
- Edits of a tab go through `editWorkflow` (`web/src/hooks/workflow/useWorkflow.ts`), new steps through `web/src/features/canvasInput/createNode.ts`.
- Content from another person, a file or a model calls `noteForeignContent` (`web/src/features/runs/foreignContent.ts`).
- What a step shows comes from a run of the open workflow (`web/src/state/runs.ts`), never from the step id alone.
- What blocks a run is shown in Issues (`web/src/features/issues`), not in a banner.
- A new field on a workflow, node or link goes into the key sets in `bionodulo/ai/tools.py`, or the assistant refuses the workflow.
- Colours and sizes come from the [design tokens](docs/DESIGN_TOKENS.md), settings from `web/src/settings/schema.ts`.

## 11. Tests, documentation, and what not to do

- [Python tests](docs/development.md#python-tests): the shared registry, no network without the marker `optin`, no limit in
  seconds. A test that skips itself off Windows is named in CI's job "Windows", or it never runs there.
- A new job in `ci.yml` goes into the `needs` of "CI gate" and into the table in `docs/development.md`.
- Baselines only go down: `.mypy-baseline`, `web/.test-types-baseline`, the exception lists in `tests/fixtures/node_library_rules.json`.
- A change that makes a page wrong corrects that page. [docs/README.md](docs/README.md) is the one index; `tests/test_docs_links.py`
  fails on a dead link, a missing file, an unknown command and a page the index does not reach. Write no counts of nodes into a text.
- `reports/` is evidence and is not rewritten, and neither are decisions: a new one replaces an old one.
- **Do not commit a secret.** The scan reads every commit that is pushed, merged ones too. A made-up credential in a test must not
  look like a key; otherwise its exact value is excepted in `.gitleaks.toml`, with a reason.
- **Do not** start a release, push a tag or change a cloud account or a repository variable without the owner.
- Do not commit `runs/`, `workspace/`, `web/dist/` or caches. New lines end in LF, and nobody rewrites the line ends of a file in passing.
- Pin a third-party action by its full commit id. Do not import `bionodulo` from `mcp/`: it is installed on its own.

## 12. Before you say it is done

1. Run `make verify`. After a change to nodes `make catalog` first, after one to `pixi.toml` a new `pixi.lock` and `make locks-check`,
   after one to the contract the export.
2. Look at a changed surface in the running editor.
3. Say what you did not check, and which evidence you have: a unit test, an installed environment or a real run. CI covers no real
   cloud run and no packaged app with its real backend.
