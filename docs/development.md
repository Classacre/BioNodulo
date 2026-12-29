# Development

Use Python 3.11 or newer and the Node.js version in [`.nvmrc`](../.nvmrc).
Run commands from the repository root unless a step says otherwise.

## Install

Create and activate a virtual environment, then install the development tools:

```sh
python -m venv .venv
# PowerShell: .venv\Scripts\Activate.ps1
# POSIX shell: source .venv/bin/activate
python -m pip install -e ".[dev]"
cd web
npm ci
```

A dev container does the same (`.devcontainer/`) and adds R.

Optional extras: `cloud` adds boto3 for the S3-compatible environment-lock and
reference caches, and `nanopore` adds pod5 for the tests of the POD5
Subset step (for example `pip install -e ".[dev,nanopore]"`); a workflow gets
pod5 from its own environment.

### Dependencies and locks

Each artifact has one rule:

- The app, the editor image and the desktop backend install from
  `pyproject.toml`, which holds lower bounds (floors), not a lock. Only ruff and
  mypy are pinned exactly, so lint and the type-check ratchet count the same
  everywhere.
- `pixi.toml` and `pixi.lock` describe only the cloud worker's environment
  (`pixi install --locked -e worker`). After any change to `pixi.toml`, run
  `pixi lock` with the pixi version the app pins
  (`PIXI_VERSION` in `bionodulo/environments/pixi.py`), commit the new
  `pixi.lock` in the same change, and check it with `make locks-check`.
- `mcp/uv.lock` locks the MCP server package.
- The environment locks under `bionodulo/environments/locks/` were made with the
  pinned pixi. Moving that pin is its own change: re-validate the committed
  locks with the new version (`make catalog-check` audits the template locks)
  in the same change.

A test (`tests/test_declared_dependencies.py`) fails when the application code
imports a third-party module that neither `pyproject.toml` nor the worker's
`pixi.toml` declares.

## Run

Use two terminals, with the Python environment activated in the first:

```sh
python main.py --dev --port 8765 --project-root workspace
```

```sh
cd web
npm run dev
```

Open the Vite URL printed in the second terminal (normally port 5173).
Its API proxy targets the backend on port 8765. To serve a production frontend
from the backend, run `npm run build` in `web/`, then `python main.py` from the
repository root and open port 8000.

The [Makefile](../Makefile) has the same as `make dev`, for a POSIX shell. The ports are in
[AGENTS.md](../AGENTS.md#4-ports).

## Checks

CI runs `.github/workflows/ci.yml` for a pull request to `main` and for a push to `main` or to a
branch `test/**`. Every row names its job there.

| What | Command | Directory | CI job |
| --- | --- | --- | --- |
| Python tests, on 3.11 and 3.12 | `python -m pytest tests/ -q --tb=short -n auto` | root | Python |
| Every Python file compiles | `python -m compileall -q bionodulo server.py main.py` | root | Python |
| Python lint | `python -m ruff check bionodulo scripts tests mcp server.py main.py` | root | Python quality |
| Python types | `python scripts/mypy_ratchet.py` | root | Python quality |
| Node index, catalogue lock, template locks | `make catalog-check` | root | Python quality |
| `pixi.lock` matches `pixi.toml` | `make locks-check` | root | Python quality |
| Editor lint | `npm run lint` | `web/` | Frontend |
| Types of the editor's tests | `npm run typecheck:tests` | `web/` | Frontend |
| Texts in both languages, and where each English one stands | `npm run lint:i18n` | `web/` | Frontend |
| Styles that nothing uses or defines | `npm run lint:css` | `web/` | Frontend |
| Versions held by the overrides in `package.json` | `npm run test:dependencies` | `web/` | Frontend |
| Editor tests | `npm test` | `web/` | Frontend |
| Editor types, build and start-up budget | `npm run build:check` | `web/` | Frontend |
| Browser tests, in two halves | `npm run test:e2e` | `web/` | Browser E2E |
| MCP workbench, after `npm run build` | `npx playwright test --config=e2e/mcp-workbench.config.ts` | `web/` | Browser E2E |
| MCP package, on Python 3.13 | `uv run --locked --directory mcp --with pytest python -m pytest --import-mode=prepend tests/ -q` | root | MCP integrations |
| Plugin archives | `uv run --locked --directory mcp python scripts/build_native_plugins.py` | root | MCP integrations |
| Packaging and release scripts | `node --test desktop/scripts/*.test.mjs` | root | Desktop shell |
| Licenses of the Rust packages | `node desktop/scripts/prepare-licenses.mjs --check` | root | Desktop shell |
| Pages of the shell | `npm run test:frontend` | `desktop/` | Desktop shell |
| Rust format | `cargo +1.93.1 fmt --check` | `desktop/src-tauri/` | Desktop shell |
| Rust unit tests | `cargo test --lib` | `desktop/src-tauri/` | Desktop shell, Windows, macOS |
| Start and leave the built app | [Leave it to CI](../desktop/README.md#what-runs-in-ci) | | Desktop shell, Windows, macOS |
| The Python tests that need Windows | The list in the job | root | Windows |
| Install the tools of a workflow on a Mac | `tests/environments/test_own_platform.py` | root | macOS |

"CI gate" is the one required job. It waits for all of these, and a cancelled one counts as
failed. After a push to `main` it also decides whether a release may begin.

- `make verify` runs lint, the type ratchet, the tests and the build. `make ci` runs all rows of
  the jobs Python quality, Python and Frontend, with one version of Python.
- CI also installs the version of pydantic that `PYDANTIC_PIN` in `ci.yml` names, because the
  export of the contract and the count of type errors depend on it. Install that one when
  either differs from CI. The `dev` extra pins ruff and mypy.
- The two type checks compare a count with `.mypy-baseline` and `web/.test-types-baseline`,
  which only go down. `mypy_ratchet.py` writes a lower count by itself: commit it, or restore
  the file. In `web/`, `npm run typecheck:tests -- --update` does it.
- The browser tests need `npx playwright install chromium` once, and for some of them the
  backend on port 8765. Playwright starts Vite itself.
- `cargo test` needs the folders of the bundled files. `npm run prepare:assets` in `desktop/`
  fills them; empty ones will do, as the job makes them.
- Limit the pytest workers (`-n 4`) on a computer with little free memory.

Other workflows: `secret-scan.yml` reads every commit of every push, merged ones included.
`audit.yml` asks once a week for advisories on the editor's packages and whether the tools of
every step can still be installed. `windows-wsl-smoke.yml` tries local execution on Windows, for
pushes to `main` and pull requests that touch the app, once a week and by hand; it is no part of
the gate.

### Python tests

- BioNodulo ships with Python 3.11 (the hosted editor's image) and 3.12 (the
  cloud worker and the desktop app). Run the tests on one of the two before a
  release, on Linux where you can: a run on 3.13 alone hides faults, because the
  standard library differs. For example, `pathlib` splits a path in C on 3.13
  and in Python code on 3.11 and 3.12.
- A test whose Python code looks up a host name or connects to another machine
  fails (`tests/support/network_guard.py`); give the code a stand-in for the
  program or the request. Only a test marked `optin` may use the network. The
  guard does not see what a program does that a test starts.
- The registry with every builtin node is built once per test process: take the
  `builtin_registry` fixture, or `builtin_node_class("<node id>")` from
  `tests/support/builtin_registry.py`. A test that registers, unregisters or
  counts nodes builds its own with `NodeRegistry.create_isolated()`; a test
  that changes the shared one fails.
- Markers: `-m "not slow"` leaves out the slowest tests, `-m posix_only` lists
  the tests skipped on Windows, and `-m optin --co` lists the suites that run
  only with the environment variables their module docstring names.
- Windows skips live in one file, `tests/windows_skip_inventory.py`. Add a test
  only when it needs something an ordinary Windows account lacks; fix path
  separators and line endings instead (`tests/support/paths.py`). A whole-suite
  run on Windows fails on an entry that no longer names a test.
- Do not limit a test to a number of seconds: a busy machine breaks it. To show
  that a text operation stays linear, use `assert_scales_linearly` from
  `tests/support/timing.py`; to show that a blocking step leaves the event loop
  free, use `assert_loop_not_blocked` from `tests/support/asyncio_helpers.py`.
- CI runs the whole suite on Linux, and on Windows only the tests that its "Windows" job names.
  Add a test there when it skips itself on every other system.
- Tests stand beside their kind: `tests/execution`, `tests/api`, `tests/ai`, `tests/contract`,
  `tests/environments`, `tests/templates`, `tests/nodes` and `tests/ci`. Some read files of `web/`,
  `desktop/` or `mcp/` as text, so a change there can fail one.
- Some terminals and coding assistants set `NoDefaultCurrentDirectoryInExePath`, which changes how
  Windows finds a program. A test of that lookup removes it first.
- A made-up credential must not look like a key, or the secret scan fails. If it has to,
  except its exact value in `.gitleaks.toml` with a reason. The scan reads old commits too: when a file
  named there moves, let the entry match both paths.

### Editor tests

- A part that loads on first use is imported at the top of the test file, so that a test is not
  timed while it compiles. Wait for something the test causes, not for a number of
  milliseconds.
- A test that opens the command palette or Quick Add awaits `loadNodeSearches()` in `beforeAll`.
- Browser tests take the page from `web/e2e/fixtures.ts` and change its size with `resizeTo`
  (`web/e2e/ux/look.ts`), which waits for the canvas.
- They count the rows of menus and settings. When you add, remove or rename one, search `web/e2e` for it.
- A browser test that fails in a full run and passes alone has a cause. Find it instead of
  running it again.

### Editor start-up budget

The JavaScript the editor fetches before its first paint (the entry, the App
chunk and everything they import statically) has a budget, `BUDGET_BYTES` in
[web/scripts/check-bundle-size.mjs](../web/scripts/check-bundle-size.mjs).
Do not raise it to make a change fit. A panel, dialog or other surface that is
not needed for the first paint loads on first use: a dynamic `import()`, mounted
through `LazySurface`, the modal registry or the panel registry. Its English
strings go with it: put them in `web/src/i18n/locales/en-surfaces/<group>.ts`
(one file per top-level group of keys), not in `locales/en.ts`, which holds
only what the start-up path shows, and import that file in each module that
shows its strings.
Spanish stays one file, `locales/es.ts`, with every key. `npm run lint:i18n`
fails when start-up code uses a key of a surface file, when a module does not
import the file whose keys it uses, or when a key in `en.ts` is shown only by
surfaces that load on first use.

- Libraries and parts that must stay out of the start are named in `FORBIDDEN_CHUNKS` and
  `LAZY_CHUNKS` in the same script. `web/src/test/startupModules.test.ts` holds more of them.
- The stylesheet of a part that loads on first use also adds code to the start. Import it from a start-up component.
- ESLint refuses `Trans` of react-i18next, which adds to the start. Split the text instead.
- Typo matching comes from `useFuzzyMatcher`, and the node searches come through `searchesOnFirstUse.ts`, both in
  `web/src/features/nodeSearch/`.
- `npm run build:check` names the start-up modules that grew. Only a change that takes code out of the start
  lowers the budget, and then writes the list again with `node scripts/startup-modules.mjs --write`.

## Changing nodes

Run `make catalog`, the tests of the node's family and `tests/test_node_library_rules.py`. The
rules are in [Writing a step](node-authoring.md). A unit test does not show that a
biological tool gives right results: see [Verifying a node](testing/node-verification.md).

## Adding a setting of the editor

Add an entry to `web/src/settings/schema.ts`, a row to `settingRows.ts` when the panel shows it, the English
texts to `web/src/i18n/locales/en-surfaces/settings.ts` and the Spanish ones to
`web/src/i18n/locales/es.ts`.

## Repository hygiene

Put maintained guides under `docs/` and reusable utilities under `scripts/`.
Use ignored `artifacts/` for local screenshots and QA output, and `workspace/`
or `runs/` for execution results. Keep credentials in local environment/config
files. Do not commit caches, temporary plans, copied source trees or build output.

Generated runtime catalogs, environment locks, small test fixtures and dated
scientific receipts are intentional tracked artifacts. See the
[script index](../scripts/README.md) and [report index](../reports/README.md)
before regenerating or removing them.
