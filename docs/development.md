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

The [Makefile](../Makefile) provides equivalent commands for a POSIX shell:
`make dev`, `make lint`, `make test`, `make build` and `make verify` (lint,
type-check ratchet, tests and build). `make ci` runs the checks of CI's
Python quality, Python and Frontend jobs.

## Checks

| Area | Command | Directory |
| --- | --- | --- |
| Python tests | `python -m pytest tests/ -q --tb=short` | repository root |
| Python lint | `python -m ruff check bionodulo scripts tests` | repository root |
| Python type-check baseline | `python scripts/mypy_ratchet.py` | repository root |
| Frontend tests | `npm test` | `web/` |
| Frontend lint | `npm run lint` | `web/` |
| Frontend types and build | `npm run build` | `web/` |
| Frontend strings (both locales, where each English string lives) | `npm run lint:i18n` | `web/` |
| Editor start-up budget (builds first) | `npm run build:check` | `web/` |
| Browser tests | `npm run test:e2e` | `web/` |
| Desktop packaging inputs | `node --test desktop/scripts/backend-files.test.mjs` | repository root |
| Desktop shell | `cargo test --lib` (CI also starts and leaves the built app, see `desktop/README.md`) | `desktop/src-tauri/` |

The type-check ratchet updates `.mypy-baseline` when the error count decreases.
The `dev` extra pins ruff and mypy, and CI type-checks with the package and its
dependencies installed, so `pip install -e ".[dev]"` reproduces CI's lint and
type-check results. Limit pytest workers on machines with little available
memory.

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

For a node change, run the affected node-family tests and follow the
[verification guide](testing/node-verification.md). A unit-test pass alone does
not establish that an external biological tool produces correct results.

## Repository hygiene

Put maintained guides under `docs/` and reusable utilities under `scripts/`.
Use ignored `artifacts/` for local screenshots and QA output, and `workspace/`
or `runs/` for execution results. Keep credentials in local environment/config
files. Do not commit caches, temporary plans, copied source trees or build output.

Generated runtime catalogs, environment locks, small test fixtures and dated
scientific receipts are intentional tracked artifacts. See the
[script index](../scripts/README.md) and [report index](../reports/README.md)
before regenerating or removing them.
