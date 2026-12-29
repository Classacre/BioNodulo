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
      main_window.rs   Main window: first page, light or dark, hidden until painted, title, save
      leaving.rs       The way out, from every side: ask, save, close, stop the backend, end
      macos_quit.rs    What macOS asks an app that is to quit (menu, Dock, Cmd+Q, end of session)
      editor_theme.js  Asked of the editor's page: the light or dark theme saved in it
      command_list.rs  The one list of commands; build.rs and lib.rs both read it
      commands.rs      #[tauri::command] handlers for the bundled pages and the editor
      supervisor.rs    Spawn, watch and stop the backend; health wait, startup state, logs
      processes.rs     The tools a backend started, and a backend an earlier run left behind
      failure.rs       Classify a failed start (headline, detail, suggested fix)
      log_mask.rs      Mask credentials in every log line the shell keeps or shows
      backend_log.rs   backend.log in the platform log directory, with rotation
      provision.rs     The venv on this computer: build, install, verify; the dependency stamp;
                       the setup events the pages follow; the environment variables of every
                       program the shell starts; the runtime an AppImage keeps
      wsl.rs           Private WSL2 distribution for local execution on Windows: readiness,
                       setup, the engine install, starting and stopping the backend in it
      download.rs      A file fetched straight to disk and accepted only with its pinned SHA-256
      paths.rs         Dev vs. bundled asset/data path resolution
      port.rs          The backend's port: the home port, or a temporary one while it is taken
      discovery.rs     backend.json, where other programs find the running backend
      settings.rs      Persisted app settings (firstRun, localExecution, editorTheme, the backend
                       ports)
      deeplink.rs      bionodulo:// links, kept until the editor asks for them
      security.rs      Navigation, deep-link, window and path checks; capability tests
    build.rs           Declares command_list.rs as the access-control manifest
    capabilities/      Which page may call which command (see "IPC boundary")
    windows/hooks.nsh  NSIS hooks: offer to enable WSL2 at an interactive install,
                       never during an update; guarded removal at uninstall
    windows/English.nsh  Installer strings: the upgrade page warns about old uninstallers
    tauri.conf.json    Bundle targets, updater endpoint + pubkey, macOS hardening
  frontend/            Plain HTML/JS shell pages (no framework, no bundler)
    first-run.html     Setup wizard (venv creation, dependency install, progress);
                       with #local-execution, local execution after first run
    loading.html       Backend-starting splash + live log
    error.html         Failed start: cause, suggested fix, Retry, logs, diagnostics
    theme.css          The colours of the three pages, light and dark
    *.test.mjs         node:test checks of the page scripts (npm run test:frontend);
                       not embedded in the app: frontendDist lists the pages
  scripts/
    prepare-backend.mjs     Stage BioNodulo source -> assets/bionodulo-backend
    backend-files.mjs       Runtime file list and local-cache exclusions
    prepare-licenses.mjs    Write the licenses of the Rust packages into the staged backend
    appimage-contents.mjs   List the system libraries the Linux AppImage carries (bundle step)
    prepare-python.mjs      Fetch python-build-standalone + uv -> assets/
    prepare-cloudflared.mjs Fetch cloudflared (share/collaboration tunnel)
    verified-download.mjs   The download both use: streamed to disk, kept only with the pinned SHA-256
    copy-icons.mjs          Check the committed icon set
    publish-updater.mjs     Publish latest.json and the draft release (CI)
    release-notes.mjs       Notes of the released version for the draft release (CI)
  build/
    entitlements.mac.plist  Hardened-runtime entitlements for the child Python process
  assets/              Build-time, gitignored (see assets/README.md)
```

### IPC boundary

Every command the shell answers is listed once, in `src/command_list.rs`.
`build.rs` declares that list as the application's access-control manifest:
Tauri generates a permission `allow-<command>` for each (underscores written
as dashes, into the git-ignored `permissions/autogenerated/`) and refuses a
command that no capability grants to the calling page. `lib.rs` registers its
handlers from the same list, and the tests in `security.rs` fail when a
capability names a command that is not on it, or when a command on it is
granted to nobody. A new command is one line there, its handler in
`commands.rs` and a grant in one of the two capability files, both of which
apply to the window `main` only:

- `capabilities/default.json`, for the bundled pages (`local: true`): Tauri's
  `core:default`, which gives them events, and `run_setup`, `complete_setup`,
  `get_local_execution_status`, `setup_local_execution`,
  `reset_local_execution` (first run and the local-execution page),
  `get_startup_state`, `get_python_logs` (loading and error pages),
  `retry_start`, `repair_environment`, `get_diagnostics`, `show_logs` (error
  page).
- `capabilities/spa.json`, for the editor. The backend serves it on
  `http://127.0.0.1:<port>`, a remote origin for Tauri, which may call nothing
  unless a capability with `remote.urls` names it; the pattern is
  `http://127.0.0.1:*`. It grants the nine commands below and no `core:` or
  plugin permission, so the editor cannot `listen` to Tauri events.

| Command | Arguments | Result |
|---|---|---|
| `get_desktop_info` | none | `{ version, backendUrl, platform, localExecution, address }`: `platform` is `windows`, `macos` or `linux`; `localExecution` says whether workflows can run on this computer (always true outside Windows, and on Windows once local execution is set up); `address` is `{ port, home_port }` or `null`, and the two differ on a temporary address |
| `check_for_update` | none | `{ available, version?, notes?, currentVersion }`; a failed check answers `available: false` |
| `request_update_install` | none | `false` when the person said "Not now"; rejects with a text when there is no update or it could not be downloaded or installed; otherwise the app restarts |
| `get_local_execution_status` | none | `{ supported, requiresWsl, enabled, state, message, userFixable, registered }`: `state` is `ready`, `wsl-missing`, `wsl-not-answering`, `reboot-required`, `distro-missing`, `wsl-v1` or `engine-missing`; `registered` says whether the `BioNodulo` distribution is known to be on this PC, whatever state it is in. While `enabled` is `false` nothing is run in the distribution, so `ready` then says that it is registered as WSL 2 and not that its engine is there (see "Readiness") |
| `take_pending_deep_link` | none | the waiting `bionodulo://open?...` link as a string, or `null`; each link is handed out once |
| `open_external` | `{ url }` | `true`, or `false` for anything but `http`, `https`, `mailto` and `bionodulo` addresses |
| `open_in_window` | `{ url, title }` | nothing; rejects unless the address (relative ones included) is on the backend's origin |
| `open_local_execution_setup` | none | `false` when the person cancelled, `true` once the page is opening; rejects off Windows |
| `reveal_path` | `{ path }` | nothing; rejects for a path outside the workspace the backend reports |

The shell tells the editor things by raising DOM events on `window`:
`bionodulo:deep-link` (no detail: call `take_pending_deep_link`, as on mount
and on window focus) and `bionodulo:update-progress` (detail
`{ downloaded, total, finished }` in bytes; `total` is `null` when unknown;
one per percent, or per mebibyte when the size is unknown).

What the list is built on:

- A capability names an origin, not a page. Whatever the backend serves in the
  main window has the editor's rights, a tool's HTML report included if it is
  ever navigated to there. So the list holds nothing that removes, replaces or
  interrupts something without asking: `request_update_install` and
  `open_local_execution_setup` (and `reset_local_execution` on the bundled
  page) show a native dialog from Rust, which a page can neither draw nor
  answer, and nothing from the setup wizard is on it.
- `open_in_window` windows are labelled `view-<n>` and match no capability:
  what they show (images, reports) can call nothing.
- `reveal_path` selects the item in the file manager and never opens or starts
  it. The path is resolved (links followed) and must lie inside the workspace
  root the backend answers at `GET /api/workspace/root`; under WSL2 both are
  Linux paths and are reached through `\\wsl.localhost\BioNodulo`. A path on
  another drive or share than the workspace is refused from its text, before
  the disk is asked: looking up `\\host\share\x` would make Windows sign in to
  `host` with the person's account.
- A link that asks for a new window (`window.open`, `target="_blank"`) opens
  in the system browser when it is `http` or `https` and is dropped otherwise;
  the shell opens no window for it.
- While a bundled page shows (loading, error after a crash, setup) only
  `default.json` applies, so none of the editor's commands answers there, and
  the DOM events are not raised.

Not there yet, each needs a Tauri plugin the shell does not ship: native file
and folder pickers and a save dialog for the editor (the dialog plugin is used
from Rust only), and a notification when a run finishes.

### Start, failure and logs

The supervisor keeps a startup state (stage, label, error, notices) that any
local page can read, so the loading page shows what happened before it opened.
The stages are `check_env`, `update_components` (only when the packages have to
be brought up to date, see "One environment, kept in step with the app"),
`start_process` and `health_wait`.
A failed start is classified (missing module, port in use, missing Python, WSL
unavailable, WSL not answering, timeout, exited, setup failed) into a headline, a detail and,
where one helps, a fix: "Repair environment" reinstalls the packages of the
runtime the backend runs in (the venv inside the WSL2 distribution when local
execution is on, the native venv otherwise) and is also what a failed update
of the components offers; "Run setup again" returns to the wizard, which also
installs the engine into a distribution that is already there; "Open local
execution setup" is offered when local execution is on but WSL or the
distribution is not ready (see "Local execution setup"). The fix is the main
button and Retry stands beside it, except when WSL did not answer (kind
`wsl_not_answering`, "WSL did not answer"), as just after the PC woke up: that
passes by itself most of the time, so Retry is the main button there. Retry
always goes through the loading page. A notice that did not stop the start (settings
that could not be read) is shown on the error page, or once in a message box
when the start succeeds. Every backend line is appended to `backend.log`
(rotated at 5 MB, three files kept) in the platform log directory
(`%LOCALAPPDATA%\com.bionodulo.desktop\logs` on Windows), next to the shell's
own `shell.log`; "Open logs" opens that folder.

Both logs, the loading page, the setup progress lines and "Copy diagnostics"
mask credentials before they keep or show a line (`log_mask.rs`): the values of
`token`, `access_token`, `refresh_token`, `id_token`, `code`, `password`, `sig`
and `signature` query parameters, `Bearer` values, the value of an
`Authorization` header behind its scheme (with `Digest` and `AWS4-HMAC-SHA256`
the whole list of parameters), the values of `Cookie` and the first one of
`Set-Cookie`, the user info of a URL (`https://user:password@host`), the
password of curl's `-u` / `--user` and on the `-p` of `mysql` and its tools,
`sshpass` and `docker login`, and values written after a password, secret, token
or API key word, also in escaped quotes. The mask reads one line at a time and
knows single forms, not a command's grammar. Not covered: a password on a line
of its own below its name (a YAML block), one on a flag of any other program
(`unzip -P x`, `redis-cli -a x`), one of those programs called by its path
(`/usr/bin/mysql -px`), a URL password that holds a `/`, the parameters of a
`Digest` header written with blanks around their `=`, and a cookie inside a JSON
list (`"Cookie": ["sid=..."]`). The backend also masks the query values of its
own request lines (`bionodulo/api/log_masking.py`), because uvicorn logs the
editor's event socket as `/ws?token=<access token>`. Log files written before
this was added are not rewritten: delete old `backend.log*` files before
attaching them to a bug report. "Copy diagnostics" also replaces the home
directory with `~` in every form it takes (both slash styles, any letter case,
`/mnt/c/...`, escaped inside JSON, percent-encoded).

### Local execution after first run

The editor's "Local execution" entry calls `open_local_execution_setup`. After
a native confirmation the shell shows the bundled page
`first-run.html#local-execution` and stops the backend, so nothing runs in the
distribution while it is set up or removed. The page shows the state from
`get_local_execution_status` and offers "Set up" (or "Set up again", "Turn on",
"Reinstall the engine", by state; `setup_local_execution` with the wizard's
progress),
"Remove…" (`reset_local_execution`: the shell asks in a native dialog, then
unregisters the distribution with the local workspace and results in it) and
"Back to the app" (`retry_start`: the loading page, then the editor). On macOS
and Linux workflows run natively and the command refuses.

The wizard itself ("Run setup again" on the error page) installs the engine
into a distribution that is still registered and switches local execution on,
also when it had been left off; its first page says so in that case.

## Python bundling strategy

Two layers:

1. **Bundled tools** (shipped in the installer as Tauri `resources`):
   - a standalone Python interpreter (python-build-standalone), used only to
     bootstrap the virtual environment;
   - `uv` for fast, deterministic dependency resolution;
   - `bionodulo-backend/` — the BioNodulo Python source + prebuilt `web/dist`;
   - `cloudflared` — used by the share/collaboration tunnel. With local
     execution on (Windows) the shell gives the backend none, on purpose: it is
     a Windows program and the backend runs in Linux, so a shared session
     started then has a local link only.
2. **Per-user virtual environment**, created on first run and *not* shipped.
   `provision.rs` drives this and streams progress to the first-run screen.

This keeps the installer small while the heavy scientific dependencies land in
the user's data directory on first launch.

### One environment, kept in step with the app

Only the runtime the backend will run in is built and required:

- On macOS and Linux, and on Windows with local execution off, that is the
  venv in the app data directory (`venv/`), built by `provision.rs` with the
  bundled `uv` from the bundled interpreter.
- On Windows with local execution on, it is the venv inside the private WSL2
  distribution (`/opt/bionodulo/venv`). The venv on Windows is then neither
  built by the wizard nor required at start. When local execution is switched
  off or removed later, the next start finds no venv on Windows and builds it
  on the loading page.

The backend is installed editable from the install directory, so an app update
replaces its code in place while the environment keeps the packages of the
version before. Each environment therefore carries a **dependency stamp**: the
SHA-256 of the bundled backend's `pyproject.toml` together with the app version
(`<venv>/.bionodulo-stamp` on this computer, `/opt/bionodulo/.bionodulo-stamp`
in the distribution). It is removed before an install starts and written after
the install was verified. Before the backend is spawned, the supervisor
compares the stamp of the runtime in use with the bundled one; when it differs
or is missing, the startup stage becomes `update_components` ("Updating
components"), the packages are installed again (`uv pip install --upgrade -e`
on this computer, `pip install -e` in the distribution) and the stamp is
rewritten. The first start after upgrading to the first version with stamps
does this once for every installation. A failure is the error page with
"Repair environment". Dependencies are installed unlocked, from the floors in
`pyproject.toml`.

Python gets a writable bytecode cache (`PYTHONPYCACHEPREFIX`: `pycache/` in the
app data directory, `/opt/bionodulo/pycache` in the distribution), because the
sources are in the install directory, which a standard user cannot write to.
Only the backend itself uses it: the tools it starts do not inherit the
variable.

An AppImage is mounted under another folder name at each start, so nothing that
lasts may name a file in it. Its interpreter and backend are copied into
`appimage-runtime/` in the app data directory, once per AppImage (told by the
version and by the size and time of the file), and the environment is built from
that copy and the backend runs from it. The second start and every later one
need no internet. `uv` and `cloudflared` are used from the mount.

Every program the shell starts (uv, the check of the environment, the backend,
`wsl.exe`) gets its environment from one place, `clean_environment` in
`provision.rs`. It takes out the variables with which another Python or uv on the
computer would lead ours astray, `PYTHONHOME` first of all, and, in an AppImage,
the folders of the mount, which its start script puts in front of `PATH`,
`LD_LIBRARY_PATH` and others for the window. It sets `PYTHONUTF8=1`: on Windows a
pipe takes the code page of the system otherwise, and the backend, which prints
the path of the workspace, would not start for a person whose user name that code
page does not hold. The tools of a workflow inherit both.

### Setup events

Building or updating an environment tells the bundled pages two kinds of
things, as Tauri events:

- `setup:phase` `{ id, label, fraction }`: a step began or moved on. The
  wizard's headline, progress bar, hint and elapsed timer follow these and
  nothing else; `fraction` (0 to 1, or `null`) is the share of the whole setup
  that is done. Ids are `venv`, `deps`, `verify`, `done` for the environment on
  this computer and `download`, `import`, `system`, `engine`, `verify` for
  local execution.
- `setup:log` `{ line }`: one line a tool printed (uv, apt, pip, wsl.exe), with
  credentials masked. Only the log pane shows it.

### Local execution setup

`setup_local_execution` (the wizard on Windows, and the local-execution page)
does only what is still missing, so it can be run again after any failure:

1. **Download** (0 to 35 % of the bar), only when the `BioNodulo` distribution
   is not registered. The drive of the app data directory must have 8 GB free;
   otherwise setup stops with a message that says so. The root filesystem is a
   pinned Ubuntu WSL image (`ROOTFS_URL` in `wsl.rs`, a dated release
   directory) with its published SHA-256 (`ROOTFS_SHA256`). It is streamed to
   `wsl/BioNodulo/rootfs.tar.gz.partial`, never held in memory, checked against
   the checksum and renamed only then. A transfer that breaks off is retried
   (three attempts, waiting 2 s and 4 s) and continues from the bytes it has
   (`Range`); a file with the wrong checksum is deleted. Changing the image
   means changing both constants, and checking first that Ubuntu signed the
   checksum. In a Linux shell with the `ubuntu-keyring` package:

   ```bash
   base=https://cloud-images.ubuntu.com/wsl/releases/noble/20240423
   gpgv --keyring /usr/share/keyrings/ubuntu-cloudimage-keyring.gpg \
     <(curl -fsSL $base/SHA256SUMS.gpg) <(curl -fsSL $base/SHA256SUMS)
   curl -fsSL $base/SHA256SUMS | grep ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz
   ```

   For the pinned image this was done on 2026-12-24: a good signature by the
   UEC Image Automatic Signing Key, fingerprint
   `D2EB 4462 6FDD C30B 513D 5BB7 1A5D 6C4C 7DB8 7C81`, and the line of the
   image equals `ROOTFS_SHA256`. The image is for amd64 only, so local
   execution does not work on Windows on Arm.
2. **Import** (to 45 %): `wsl --import ... --version 2`. A distribution that is
   registered is never imported again, so its workspace and results stay. The
   archive is deleted afterwards; one that an earlier version left next to the
   disk image is deleted at the next start with local execution on.
3. **System** (to 70 %): the workspace folder and `/etc/wsl.conf`, written only
   when it differs; the distribution is then terminated so that the change
   applies to the steps that follow. `apt-get install python3 python3-venv
   python3-pip` and the venv, skipped when the venv interpreter exists.
4. **Engine** (to 95 %): `pip install -e` of the backend, with pip's lines in
   the log.
5. **Verify** (to 100 %): the engine's imports, then the dependency stamp.

Readiness (`get_local_execution_status`, and every start with local execution
on) reads `wsl --status`, our own row of `wsl --list --verbose` (the WSL
version of the `BioNodulo` distribution, not WSL's default version), and
whether `/opt/bionodulo/venv/bin/python` exists. A distribution without its
venv is `engine-missing`, not `ready`. The last of the three runs a command in
the distribution, which starts the WSL virtual machine (seconds of waiting and
about a gigabyte of memory). The status therefore leaves it out while local
execution is off, and `ready` then means only that the distribution is
registered as WSL 2; a start, a repair and setup always look inside, so "Turn
on" still installs an engine that is missing.

A WSL that has worked on this installation (or is set up: local execution is
on) and now fails `wsl --status` or takes longer than 20 s is
`wsl-not-answering`, and so is one whose list does not come or ends in an error
code of the WSL service. Its message says to wait and try again, and setup
neither downloads nor imports anything in that state. Where WSL never answered,
the same silence is `wsl-missing`. The installer's "restart pending" flag
counts only until `wsl --status` has succeeded once on this installation (kept
as `wslHasAnswered` in the settings): the flag stays in the registry until the
app is uninstalled. A start that finds local execution on but not ready shows
the error page with "Open local execution setup" instead of spawning a backend
that cannot run.

## Backend integration notes

`main.py` accepts `--host`, `--port` and `--project-root`. The backend serves
both its API and the web UI on one port. The shell loads
`http://127.0.0.1:<port>` and probes `/api/health` until the backend is live,
with a 2 s per-request timeout and an overall budget of 60 s natively and 180 s
under WSL2 (a cold VM boots first). In both modes the backend listens on
`127.0.0.1` only. Under WSL2 that is the loopback of the distribution, which
Windows hands through; when it does not, the start ends in time and the error
page names what helps. A backend that does not answer in time is stopped, and one
that an earlier version left listening on every interface of the distribution is
ended before the start.

Each start names itself to its backend: the shell draws 16 random bytes,
passes them as `BIONODULO_LAUNCH_ID` (under WSL2 with the other variables on
the `wsl.exe` command line), and adopts an address only when its
`/api/health` answers with the same value in the `X-BioNodulo-Launch` header.
Another program that answers on the port first is not taken for the backend:
the start ends with "did not become ready" and says that something else
answered. The id is not a credential and is never logged; a backend started
without it (the hosted editor, a developer's backend) sends no header and the
same body as always.

The backend is started with `BIONODULO_ALLOWED_HOSTS`, which turns on its Host
allowlist against DNS rebinding: `localhost`, which stands for the loopback names.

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
- A home port inside a port range that Windows has reserved (an "excluded port
  range", which Hyper-V and WSL create at boot) cannot be bound although no
  program listens on it. The dialog then says that Windows has reserved the
  port and that this usually ends after a restart, names
  `netsh int ipv4 show excludedportrange protocol=tcp`, and offers only
  "Continue on a temporary address"; `shell.log` says the same.
- The program holding a port is looked up among IPv4 listeners. A program that
  listens on `[::]:<port>` through a dual-stack IPv6 socket also keeps
  127.0.0.1 from being bound, but is not in that table: the dialog then says
  "another program" without a name.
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

`url` is always the loopback URL. `started_at` is Unix time in seconds. The file is written atomically (a temporary file, then a rename) once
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
up to 10 s, then ends the backend and every process it started (KILL, children
first) and ends `wsl.exe`. For the same reason a start under WSL2 first looks
inside the distribution for a backend of ours that is still listening on the
home or the temporary port (after a crash of the shell, or a restart of the WSL
service) and ends it the same way, instead of finding its own home port taken.
On macOS and Linux stopping sends SIGTERM and, after 10 s, SIGKILL to the
backend and to every process it started: tools run in sessions of their own and
would go on without it. There the backend is also started with
`--stop-when-stdin-closes`: the shell holds the other end of its standard input,
the system closes that when the shell is gone, however it went, and the backend
then ends itself and its tools as after SIGTERM. A start looks for a backend
that an earlier run left all the same (`processes.rs`), because earlier versions
left one at every Quit on macOS: a process whose arguments are those of this
person's backend on the home or the temporary port, and whose shell is gone, is
ended with its tools. Any other program on the port is asked about as described
above, and never touched.

### Leaving the app

Every way out runs the same steps (`leaving.rs`): ask when changes of a file are
not saved or a workflow runs on this computer, let the editor save (at most about
1.3 s), close the windows, stop the backend and its tools, end.

- **Asked** are the close button and, on macOS, Quit in the menu and the Dock and
  Cmd+Q. The shell asks the backend for its queue (`GET /api/queue`, at most 3 s).
  When a run is running or waiting, a native dialog says what is lost and what is
  kept, in the words of the question before an update; "Keep open" changes
  nothing. When nothing runs, or the backend does not answer, there is no
  question. Runs on the cloud are not in that queue and go on. Before that the shell
  asks the page whether a file is edited and not saved, and if so the person: "Keep
  editing" changes nothing.
- **Not asked** is the end of the session (log out, restart, shut down) or a
  SIGTERM or SIGINT: the system does not wait for a person, and a question that
  is open at that moment is passed over. On Windows the app hears of it only when
  the session is ending, and gives the editor 0.3 s to send what it holds.
- An update asks its own question and stops the backend itself. After the download it
  asks about a file that is not saved too, and installs nothing while that is kept.

Windows opened beside the main one (a report, a picture) close with it. A start
of the app, or a link, that arrives while the app is on its way out opens it
again once it has ended.

macOS asks an application whether it may terminate
(`applicationShouldTerminate:`), and the window library of Tauri 2.11 (tao 0.35)
does not answer; the process then ends where it stands. `macos_quit.rs` adds the
answer to its delegate. If a later version brings its own, `shell.log` says so at
start, and that file has to go.

## Development

```bash
cd web
npm ci
npm run build
cd ../desktop
npm ci                    # @tauri-apps/cli + cross-env
npm run prepare:assets    # stage backend + licenses + python + uv + cloudflared (needs network and cargo)
npm run tauri:dev         # BIONODULO_DEV=1 tauri dev
```

`tauri dev` embeds the pages listed in `frontendDist` (`tauri.conf.json`) the
way a build does: there is no development server, so a change to
`desktop/frontend` shows after `tauri dev` is started again, not on reload.

Linux additionally needs the WebKitGTK development packages — see the
`Install Linux webview deps` step in `.github/workflows/desktop-release.yml` for
the exact list.

### Light and dark

The bundled pages, the window behind them and the editor's start screen follow
`prefers-color-scheme` and share their ground colours (`frontend/theme.css`,
`main_window.rs`, `web/index.html`; `pages.test.mjs` compares them). A theme
saved in the editor wins: the shell asks the editor's page for it
(`editor_theme.js`) once the editor has started and again when the window
closes, keeps `light`, `dark` or `system` as `editorTheme` in the settings, and
gives the window that theme from the first page of the next start until the
editor has replaced its start screen. After that the window follows the system
again. On Linux the system's setting comes from the desktop portal; without a
portal the window behind the first page is light.

## Building installers

```bash
npm run prepare:assets
npm run tauri:build
```

On a Mac, for the other kind of Mac: set `BIONODULO_TARGET_ARCH` to `x64` or
`arm64` for `prepare:assets`, and give `tauri build` the matching `--target`.
The staged Python, uv and cloudflared are programs for one processor; staging
refuses one for another than the variable names, or than the machine's own
without it.

Backend staging uses an explicit runtime file list in
`scripts/backend-files.mjs`. It includes the built editor, node catalogs,
environment locks, templates and their datasets. Local workspaces, run results,
developer reports, nested caches and the catalogue build scripts' generated
inputs are excluded. Missing runtime inputs stop packaging before the previous
staging directory is replaced. Run `npm run test:packaging` to check the
staging rules and `npm run test:frontend` for the shell pages.

`prepare-licenses.mjs` then writes the licenses and copyright lines of the Rust
packages into the stage, as `bionodulo/licenses/rust.md`. It reads them from the
packages in cargo's registry and stops at a package that brings no text: put
the text from its repository into `bionodulo/licenses/rust/` and name it in
`ADDED_TEXTS`. `node scripts/prepare-licenses.mjs --check` looks for that
without a stage. What an installer contains from others is in
[Third-party notices](../THIRD_PARTY_NOTICES.md).

`appimage-contents.mjs` writes the system libraries of the Linux AppImage into
the stage, as `APPIMAGE_CONTENTS.md` beside the `LICENSE`. The AppImage runs on
other distributions than the one it was built on, so the bundler copies
WebKitGTK, GTK and the libraries those open into the AppDir; WebKitGTK is partly
under the Lesser GPL, which asks that whoever gets the program is told what it
holds and where that code comes from. `tauri.conf.json` runs it as
`beforeBundleCommand`, where the AppDir does not exist yet, so it reads the
recorded names of `appimage-libraries.txt` and asks the build machine for the
version, the license and the copyright text of the package each library belongs
to. The Linux job of `desktop-release.yml` runs it again on the AppDir that was
really packed (`--appdir`): a library that belongs to no package, or to one that
brings no copyright text, fails that job before the draft is published. So does
a library the recorded file does not name, because the list inside the AppImage
was made from that file: the error prints the names, record them and build again.
A recorded name that the AppDir no longer holds is only a warning. On Windows and
macOS the script writes nothing.

The interpreter, `uv` and `cloudflared` are fetched by `prepare-python.mjs` and
`prepare-cloudflared.mjs` and end up inside the installer. Each script holds a
table of SHA-256 checksums, one per release, operating system and
architecture, copied from the checksums the projects publish; the download is
streamed to disk while it is hashed (`verified-download.mjs`) and a mismatch,
or an asset without an entry, fails the build. Changing a pinned version
(also through `BIONODULO_UV_VERSION`, `BIONODULO_PBS_TAG`,
`BIONODULO_PY_VERSION` or `BIONODULO_CLOUDFLARED_VERSION`) means adding its
checksums to the table first.

With each desktop release, compare the three versions with the publishers'
security notes, and read the oldest macOS each new version runs on from its
binaries (`minos`, and for cloudflared the Go version). macOS 12 is promised;
cloudflared for macOS stays at 2024.12.2 for that reason. That copy is from
December 2024 and lacks two years of fixes: the macOS binaries of 2026.10.0
name macOS 15 as their minimum, so no newer published build is known to run on
the macOS 12 the website promises. Nobody has started 2024.12.2 on macOS 12
itself either, which needs a Mac.

Bundle targets are declared in `tauri.conf.json`: `nsis` (Windows), `app` and
`dmg` (macOS), `appimage` and `deb` (Linux).

## What runs in CI

`.github/workflows/desktop-release.yml` is called by `ci.yml` when the version
on `main` has no complete release yet (the usual path), and also runs on a
pushed `desktop-v*` tag or by hand. It builds the web SPA once on Linux, then
runs `tauri-apps/tauri-action` across macOS (aarch64 + x86_64), Windows and
Linux into a **draft** release. A final job, `scripts/publish-updater.mjs`,
verifies every platform's updater signature, uploads one `latest.json` and only
then publishes the draft, so the updater never sees a half-built release. That
job belongs to the GitHub environment `desktop-release`: a required reviewer set
there makes it wait for an approval; without one it runs at once.
The text of the release is `docs/releases/<version>.md`: commit that file with
the version bump. Without it the release has no notes, and the run says so in a
warning.
The "Desktop shell" job of `ci.yml` runs the packaging script tests, the page
tests (`npm run test:frontend`) and the Rust unit tests (`cargo test --lib`).
It and the "Windows" and "macOS" jobs then run `tests/start_and_leave.rs`: the
built app, with its window, the bundled Python and uv and a stand-in for the
backend, is started and left in every way listed under "Leaving the app", killed,
started over a backend that was left behind, and started twice to see that the
environment is built once, on Linux also under the changing mount of an
AppImage. It opens windows and, on Windows, uses the data folder of the installed
app (it refuses to run when there is one), so leave it to CI.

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

The shell never checks or installs on its own. The editor asks
`check_for_update` once it has loaded, and `request_update_install` when the
person chooses to install: the shell checks again, asks in a native dialog
that names the version and says that workflows running on this computer will
be stopped, downloads while the editor stays usable (a failed download changes
nothing), lets the editor save what it holds (the same bounded page-exit save
as closing the window, at most about 1.3 s, while the backend still runs),
stops the backend, installs and restarts. On Windows the updater starts the
NSIS installer with `/UPDATE` and ends the app at once; the installer is
per-machine and asks for administrator rights, and declining that prompt
leaves the app closed in its old version. The native question says so on
Windows. If installing fails
after the backend was stopped, the shell says so in a message box and starts
the backend again.

The updater replaces the app, not the per-user Python environment. The first
start of the new version finds the environment's dependency stamp different
from the bundled one and brings the packages up to date before the backend
starts ("Updating components" on the loading page; see "One environment, kept
in step with the app"). This needs the internet; when it fails, the error page
offers "Repair environment", which tries again. A venv built by another
installation's interpreter is still rebuilt at start.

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

At the end of an install, where `wsl --status` fails, the installer offers to
enable WSL2 (`wsl --install --no-distribution`, or the two Windows features
through `dism`), which changes a setting of the whole computer and needs a
restart of Windows. It asks first, with "No" as the default, and never acts
during an update (the updater passes `/UPDATE`) or in a passive (`/P`) or
silent install. Where WSL already answers it does nothing. After a "No" the app
explains at first run how to enable WSL later; the cloud needs none of it.

## Uninstalling

The installer and the uninstaller are 32-bit programs, for which Windows
redirects `System32` to `SysWOW64`, where there is no `wsl.exe`. The hooks
therefore call `wsl.exe` and `dism.exe` through `%WINDIR%\Sysnative`.

The Windows uninstaller removes the private WSL2 distribution `BioNodulo`, which
holds the local workspace and every local run result, only when "delete
application data" is ticked, and never while updating. Unticked, the
distribution stays (several GB) and a reinstall finds it again; remove it later
with `wsl --unregister BioNodulo`.

## Manual checks on a packaged build

`RELEASE_CHECKLIST.md` lists what only an installed build can show; run it on
Windows before promoting a draft release.
