# BioNodulo Desktop

Tauri 2 desktop app that wraps the [BioNodulo](https://github.com/Classacre/BioNodulo)
Python backend: a native Rust shell bundles a standalone Python runtime + `uv`,
creates a per-user virtual environment on first run, spawns and supervises the
FastAPI backend, and loads the BioNodulo web UI from the system webview.

Licensed under the GNU General Public License v3 (see `LICENSE` at
the repository root).

## Architecture

```
desktop/
  src-tauri/
    src/
      main.rs          Binary entry; suppresses the extra console window on Windows
      lib.rs           App builder, plugins, setup, the start / restart / failure paths
      main_window.rs   Main window: first page, hidden until painted, title, close
      commands.rs      #[tauri::command] handlers for the local pages
      supervisor.rs    Spawn the backend, health wait, startup state, log capture
      failure.rs       Classify a failed start (headline, detail, suggested fix)
      backend_log.rs   backend.log in the platform log directory, with rotation
      provision.rs     First-run venv creation + dependency install via bundled uv
      wsl.rs           Private WSL2 distribution for local execution on Windows
      paths.rs         Dev vs. bundled asset/data path resolution
      port.rs          Free-port discovery on loopback (prefers 8188)
      settings.rs      Persisted app settings (firstRun, localExecution)
      deeplink.rs      bionodulo:// deep-link handling
      security.rs      Navigation, deep-link and settings-write allowlists
    windows/hooks.nsh  NSIS hooks: enable WSL2 at install, guarded removal at uninstall
    tauri.conf.json    Bundle targets, updater endpoint + pubkey, macOS hardening
  frontend/            Plain HTML/JS shell pages (no framework, no bundler)
    first-run.html     Setup wizard (venv creation, dependency install, progress)
    loading.html       Backend-starting splash + live log
    error.html         Failed start: cause, suggested fix, Retry, logs, diagnostics
    *.test.mjs         node:test checks of the page scripts (npm run test:frontend)
  scripts/
    prepare-backend.mjs     Stage BioNodulo source -> assets/bionodulo-backend
    backend-files.mjs       Runtime file list and local-cache exclusions
    prepare-python.mjs      Fetch python-build-standalone + uv -> assets/
    prepare-cloudflared.mjs Fetch cloudflared (share/collaboration tunnel)
    copy-icons.mjs          Check the committed icon set
    publish-updater.mjs     Publish latest.json and the draft release (CI)
  build/
    entitlements.mac.plist  Hardened-runtime entitlements for the child Python process
  assets/              Build-time, gitignored (see assets/README.md)
```

### Commands

The local pages call these: `run_setup`, `complete_setup`,
`get_local_execution_status`, `setup_local_execution` (first run);
`get_startup_state`, `get_python_logs` (loading and error pages); `retry_start`,
`repair_environment`, `get_diagnostics`, `show_logs` (error page). Kept for the
editor bridge and the local-execution settings that build on them:
`get_paths`, `set_setting`, `update_dependencies`, `reset_local_execution`,
`open_external`, `open_in_window`, `check_for_update`, `install_update`. The
editor is served by the backend on `http://127.0.0.1:<port>`, a remote origin
for Tauri, so it cannot call any of them until a capability grants it.

### Start, failure and logs

The supervisor keeps a startup state (stage, label, error, notices) that any
local page can read, so the loading page shows what happened before it opened.
A failed start is classified (missing module, port in use, missing Python, WSL
unavailable, timeout, exited) into a headline, a detail and, where one helps, a
fix: "Repair environment" reinstalls the packages, "Run setup again" returns to
the wizard. Retry always goes through the loading page. Every backend line is
appended to `backend.log` (rotated at 5 MB, three files kept) in the platform
log directory (`%LOCALAPPDATA%\com.bionodulo.desktop\logs` on Windows), next to
the shell's own `shell.log`; "Open logs" opens that folder.

## Python bundling strategy

Two layers:

1. **Bundled tools** (shipped in the installer as Tauri `resources`):
   - a standalone Python interpreter (python-build-standalone), used only to
     bootstrap the virtual environment;
   - `uv` for fast, deterministic dependency resolution;
   - `bionodulo-backend/` — the BioNodulo Python source + prebuilt `web/dist`;
   - `cloudflared` — used by the share/collaboration tunnel.
2. **Per-user virtual environment**, created on first run and *not* shipped.
   `provision.rs` drives this and streams progress to the first-run screen.

This keeps the installer small while the heavy scientific dependencies land in
the user's data directory on first launch.

## Backend integration notes

`main.py` accepts `--host`, `--port` and `--project-root`. The backend serves
both its API and the web UI on one port. The shell picks a free loopback port
(preferring 8188), loads `http://127.0.0.1:<port>`, and probes `/api/health`
until the backend is live, with a 2 s per-request timeout and an overall budget
of 60 s natively and 180 s under WSL2 (a cold VM boots first). Under WSL2 the
distribution's own address is resolved alongside and probed too, for when
loopback forwarding is broken. A backend that does not answer in time is
stopped.

## Development

```bash
cd web
npm ci
npm run build
cd ../desktop
npm ci                    # @tauri-apps/cli + cross-env
npm run prepare:assets    # stage backend + python + uv + cloudflared (needs network)
npm run tauri:dev         # BIONODULO_DEV=1 tauri dev
```

Linux additionally needs the WebKitGTK development packages — see the
`Install Linux webview deps` step in `.github/workflows/desktop-release.yml` for
the exact list.

## Building installers

```bash
npm run prepare:assets
npm run tauri:build
```

Backend staging uses an explicit runtime file list in
`scripts/backend-files.mjs`. It includes the built editor, node catalogs,
environment locks, templates and their datasets. Local workspaces, run results,
developer reports, nested caches and the catalogue build scripts' generated
inputs are excluded. Missing runtime inputs stop packaging before the previous
staging directory is replaced. Run `npm run test:packaging` to check the
staging rules and `npm run test:frontend` for the shell pages.

Bundle targets are declared in `tauri.conf.json`: `nsis` (Windows), `app` and
`dmg` (macOS), `appimage` and `deb` (Linux).

## What runs in CI

`.github/workflows/desktop-release.yml` is called by `ci.yml` when the version
on `main` has no complete release yet (the usual path), and also runs on a
pushed `desktop-v*` tag or by hand. It builds the web SPA once on Linux, then
runs `tauri-apps/tauri-action` across macOS (aarch64 + x86_64), Windows and
Linux into a **draft** release. A final job, `scripts/publish-updater.mjs`,
verifies every platform's updater signature, uploads one `latest.json` and only
then publishes the draft, so the updater never sees a half-built release.
`ci.yml` runs the two packaging script tests; the Rust unit tests and the page
tests run locally (`cargo test --lib`, `npm run test:frontend`).

**Signing status:**

- **macOS** is signed and notarized, using the `APPLE_CERTIFICATE`,
  `APPLE_CERTIFICATE_PASSWORD`, `APPLE_SIGNING_IDENTITY`, `APPLE_ID`,
  `APPLE_PASSWORD` and `APPLE_TEAM_ID` repository secrets. All six must be
  present — `tauri-action` treats an empty `APPLE_CERTIFICATE` as "import this
  certificate" and fails, so there is no partial mode.
- **Windows is unsigned.** No code-signing certificate has been purchased, so
  installers trip SmartScreen. This is a known, deliberate gap.

## Updates

`tauri-plugin-updater` checks the endpoint configured in `tauri.conf.json`
(`releases/latest/download/latest.json`) against a static, minisign-signed
manifest. Update artifacts are produced because `createUpdaterArtifacts` is
enabled.

Releases are built as drafts and published by `publish-updater.mjs` with
`prerelease: false`. GitHub's `/releases/latest` resolves to the most recent
release that is neither a draft nor a prerelease, so a release becomes visible
to the updater only once it is published complete. Alpha status is carried by
the tag name (`desktop-v0.1.0-alpha.N`), not by the prerelease flag. Do not mark
releases as prereleases without first moving the updater endpoint off
`/releases/latest`.

The updater replaces the app, not the per-user Python environment: an upgrade
whose backend needs new packages relies on the environment check at start (a
venv built by another installation's interpreter is rebuilt) or on "Repair
environment" when the backend then fails on a missing module.

## Uninstalling

The Windows uninstaller removes the private WSL2 distribution `BioNodulo`, which
holds the local workspace and every local run result, only when "delete
application data" is ticked, and never while updating. Unticked, the
distribution stays (several GB) and a reinstall finds it again; remove it later
with `wsl --unregister BioNodulo`.

## Manual checks on a packaged build

None of these can be proven without an installed build; run them on Windows
before promoting a draft release:

1. Start with the backend made to fail (for example rename
   `bionodulo-backend\main.py` in the install directory): the error page names
   the cause, Retry shows the loading page and, once the file is back, opens
   the editor.
2. "Open logs" opens a folder that contains `backend.log` (with the failed
   start's output) and `shell.log`.
3. "Copy diagnostics" puts a report on the clipboard with the home directory
   shown as `~`.
4. On the loading page, "Backend logs" opens and shows lines printed before the
   page appeared.
5. The first window appears without a white flash, and its title follows the
   open workflow ("[42%] • name — BioNodulo" during a run).
6. Change a setting in the editor and close the window at once: the setting is
   there after the next start.
7. Uninstall with "delete application data" unticked: `wsl -l -q` still lists
   `BioNodulo`. Reinstall, uninstall with it ticked: the distribution is gone.
