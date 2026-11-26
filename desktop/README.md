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
      supervisor.rs    Spawn, watch and stop the backend; health wait, startup state, logs
      failure.rs       Classify a failed start (headline, detail, suggested fix)
      log_mask.rs      Mask credentials in every log line the shell keeps or shows
      backend_log.rs   backend.log in the platform log directory, with rotation
      provision.rs     First-run venv creation + dependency install via bundled uv
      wsl.rs           Private WSL2 distribution for local execution on Windows
      paths.rs         Dev vs. bundled asset/data path resolution
      port.rs          The backend's port: the home port, or a temporary one while it is taken
      discovery.rs     backend.json, where other programs find the running backend
      settings.rs      Persisted app settings (firstRun, localExecution, the backend ports)
      deeplink.rs      bionodulo:// deep-link handling
      security.rs      Navigation, deep-link and settings-write allowlists
    windows/hooks.nsh  NSIS hooks: enable WSL2 at install, guarded removal at uninstall
    windows/English.nsh  Installer strings: the upgrade page warns about old uninstallers
    tauri.conf.json    Bundle targets, updater endpoint + pubkey, macOS hardening
  frontend/            Plain HTML/JS shell pages (no framework, no bundler)
    first-run.html     Setup wizard (venv creation, dependency install, progress)
    loading.html       Backend-starting splash + live log
    error.html         Failed start: cause, suggested fix, Retry, logs, diagnostics
    *.test.mjs         node:test checks of the page scripts (npm run test:frontend);
                       not embedded in the app: frontendDist lists the pages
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
fix: "Repair environment" reinstalls the packages of the runtime the backend
runs in (the venv inside the WSL2 distribution when local execution is on, the
native venv otherwise), "Run setup again" returns to the wizard, which also
installs the engine into a distribution that is already there. Retry always
goes through the loading page. A notice that did not stop the start (settings
that could not be read) is shown on the error page, or once in a message box
when the start succeeds. Every backend line is appended to `backend.log`
(rotated at 5 MB, three files kept) in the platform log directory
(`%LOCALAPPDATA%\com.bionodulo.desktop\logs` on Windows), next to the shell's
own `shell.log`; "Open logs" opens that folder.

Both logs, the loading page and "Copy diagnostics" mask credentials before
they keep or show a line (`log_mask.rs`): the values of `token`,
`access_token`, `refresh_token`, `id_token`, `code`, `password`, `sig` and
`signature` query parameters, `Bearer` values, and values written after a
password, secret, token or API key word. The backend also masks the query
values of its own request lines (`bionodulo/api/log_masking.py`), because
uvicorn logs the editor's event socket as `/ws?token=<access token>`. Log files
written before this was added are not rewritten: delete old `backend.log*`
files before attaching them to a bug report. "Copy diagnostics" also replaces
the home directory with `~` in every form it takes (both slash styles, any
letter case, `/mnt/c/...`, escaped inside JSON, percent-encoded).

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
both its API and the web UI on one port. The shell loads
`http://127.0.0.1:<port>` and probes `/api/health` until the backend is live,
with a 2 s per-request timeout and an overall budget of 60 s natively and 180 s
under WSL2 (a cold VM boots first). Under WSL2 the backend listens on every
interface of the distribution, and the distribution's own address is resolved
before the start and probed after loopback, for when loopback forwarding is
broken. A backend that does not answer in time is stopped.

The backend is started with `BIONODULO_ALLOWED_HOSTS`, which turns on its Host
allowlist against DNS rebinding: `localhost` (the loopback names) natively, and
under WSL2 the loopback names plus the distribution's address when it is known.

### Port

The editor's origin is `http://127.0.0.1:<port>`, and the webview keeps local
storage (drafts, open tabs, preferences, the cloud sign-in) per origin. A page
can read only its own origin's storage, so nothing can carry that data to
another port. The shell therefore gives each launch mode a **home port** that
never moves:

- The home is stored under the internal settings keys `backendPort` (native)
  and `backendPortWsl`, kept apart so that switching local execution on or off
  moves neither. It is written once and never replaced by a fallback.
- An installation that an earlier version used (setup was completed when the
  shell started, read before the wizard can change it) gets the port that
  version used: 8188, or 8300 under WSL2 when local execution was on. This is
  stored before the first choice, even when that port is taken at the time.
  A fresh installation keeps the port of its first successful start: 8188
  (8300 under WSL2, where lower ports have a history of not being forwarded),
  else the first free port of the 50 after it, else any free port.
- Every launch uses the home port when it is free, after waiting up to 3 s for
  it to be released after a stop.
- When the home port is taken, the shell asks before it starts the backend,
  in a native dialog that names the port and, on Windows, the program holding
  it: **Try again** (after the person has closed that program) or **Continue
  on a temporary address**. Closing the dialog continues. The temporary port is
  stored under `backendPortAway` / `backendPortAwayWsl` so that the temporary
  address is the same each time: the stored one when it is free, else the
  first free port from the base on that is not the home. The usual workflows,
  preferences and sign-in stay with the home address and are there again at
  the next launch with the home port free; work done on the temporary address
  stays with it. Every launch away from home logs a warning in `shell.log`
  naming both ports.
- The startup state (`get_startup_state`, and the diagnostics) carries
  `address: {port, home_port}`; they differ while the editor runs on a
  temporary address.
- A settings file that cannot be read is moved aside as
  `bionodulo-settings.json.corrupt-<time>` and the app says so once; the port
  keys it still holds whole are copied into the new settings, so the home
  survives the reset. A file that held no home port (one written before this
  version) counts as a fresh installation.

The cloud sign-in redirect is `http://127.0.0.1:<port>/api/desktop/callback`
for whatever port is in use.

### Discovery file

While the backend runs, `backend.json` in the app data directory
(`%APPDATA%\com.bionodulo.desktop` on Windows, `~/Library/Application
Support/com.bionodulo.desktop` on macOS, `~/.local/share/com.bionodulo.desktop`
on Linux) says where it is:

```json
{
  "schema": 1,
  "url": "http://127.0.0.1:8188",
  "port": 8188,
  "app_version": "0.1.1-alpha.10",
  "started_at": 1764000000
}
```

`url` is always the loopback URL, also when the shell itself reaches a WSL2
backend through the distribution's address. `started_at` is Unix time in
seconds. The file is written atomically (a temporary file, then a rename) once
the backend answers, and removed when it stops, when it exits on its own and
when the app quits; a start replaces one left behind by a shell that was
killed. Readers (the desktop MCP server) must still confirm it with
`GET <url>/api/health`.

### Supervision

Once the backend is ready the shell checks it every second. A backend that
exits on its own shows the error page ("BioNodulo's backend stopped", kind
`exited`) with Retry, instead of an editor whose requests fail. On Windows the
native backend runs in a job object that ends it and everything it started
(tool processes, a collaboration tunnel) when the shell exits, even when the
shell crashes. Under WSL2 the process the shell starts is `wsl.exe`, and ending
it does not reliably end the Linux process, so stopping sends
`pkill -TERM -f` for this backend's command line inside the distribution, waits
up to 10 s, then sends `pkill -KILL` and ends `wsl.exe`. On macOS and Linux
stopping sends SIGTERM, then SIGKILL after 10 s.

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
environment" when the backend then fails on a missing module (under WSL it
reinstalls the engine inside the distribution).

## Upgrading

Installing a newer version by hand over an older one shows Tauri's "already
installed" page with two choices: "Uninstall before installing" (selected by
default) runs the uninstaller of the installed version, "Do not uninstall"
installs over it. Every version up to and including 0.1.1-alpha.10 has an
uninstaller that always removes the private WSL2 distribution `BioNodulo`, and
with it every local workflow result. On Windows, when upgrading from those
versions, choose **"Do not uninstall"**, or back the distribution up first:

```powershell
wsl --export BioNodulo bionodulo-backup.tar
```

and restore it, if it was removed, with
`wsl --import BioNodulo <folder> bionodulo-backup.tar`.

A newer installer cannot prevent this: in the NSIS template of the Tauri
bundler (`@tauri-apps/cli` 2.11.4) the old uninstaller runs when the user
leaves that page, and the installer hooks run only later, inside the install
section. What it can do is say so: `windows/English.nsh` replaces the
bundler's English strings (`customLanguageFiles` in `tauri.conf.json`) and the
page tells the user to choose "Do not uninstall". Uninstallers from later
versions keep the distribution unless "delete application data" is ticked (see
below). `RELEASE_CHECKLIST.md` lists the check and the release-note sentence
the first release after 0.1.1-alpha.10 needs.

## Uninstalling

The Windows uninstaller removes the private WSL2 distribution `BioNodulo`, which
holds the local workspace and every local run result, only when "delete
application data" is ticked, and never while updating. Unticked, the
distribution stays (several GB) and a reinstall finds it again; remove it later
with `wsl --unregister BioNodulo`.

## Manual checks on a packaged build

`RELEASE_CHECKLIST.md` lists what only an installed build can show; run it on
Windows before promoting a draft release.
