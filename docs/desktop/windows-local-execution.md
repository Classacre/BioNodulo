# Local execution on Windows

This page says why the desktop app runs workflows in Linux on Windows, and what
a person sees. How the shell does it is in the
[desktop guide](../../desktop/README.md): "Local execution setup", "Local
execution after first run", "Start, failure and logs", "Upgrading" and
"Uninstalling".

## Why WSL

Windows cannot install a workflow's tools natively. Every tool comes from
bioconda, which publishes **no win-64 packages at all**: `blast` and `samtools`
exist only for `linux-64`, `linux-aarch64`, `osx-64` and `osx-arm64`. This is an
upstream packaging fact, not something the installer can work around.

pixi's own error suggests `pixi workspace platform add win-64`. Following it
does not help: it converts a clear install failure into a confusing solve
failure a few minutes later. `explain_unsupported_platform` in
`bionodulo/environments/pixi.py` pre-empts that message.

With local execution off, the engine runs on Windows itself. Steps that need no
such package still run there.

**Local execution is the default on Windows.** The cloud is offered as a
**suggestion**, not a gate: one dismissible notification, shown at most once,
when a workflow is about to run on this computer, with an action to switch. It
never blocks or delays the run.

## What the installer and first run do

The installer runs elevated (`installMode: perMachine`). Where `wsl --status`
fails, it **asks** whether to turn on WSL2, with No as the default. It never
does so during an update, in a passive (`/P`) or in a silent install. Where WSL
already works it does nothing.

Only after a Yes does it turn WSL2 on: `wsl --install --no-distribution` first,
and the two Windows features through `dism.exe` on builds whose `wsl.exe`
predates that flag. Windows then has to restart. The installer records
`HKLM\Software\BioNodulo\WslRebootPending`, and until then the app says that a
restart is needed, not that WSL is missing. If turning it on fails
(virtualization disabled in the firmware, or restricted by policy), neither the
installer nor the app can fix it.

At the first run, where WSL works, the wizard sets local execution up without
asking. Where it cannot (WSL is off, a restart is due, or setup fails), the
page "Local execution isn't available yet" gives the reason, with "Try again"
and "Continue". "Continue" builds the Python environment on Windows, and
workflows then run on the cloud.

Everything after turning WSL on (importing the distribution, installing the
engine) needs no elevation, so **the application itself never runs elevated**.
That is deliberate. Running the window as administrator would be a poor trade:
it hosts a webview that loads remote content and spawns arbitrary processes, so
any code-execution bug becomes a full machine compromise; UIPI blocks
drag-and-drop from a normal Explorer window, which breaks the main way files get
into a file-oriented app; and it puts a UAC prompt on every launch.

## How it runs

`desktop/src-tauri/src/wsl.rs` sets up a **private** distribution named
`BioNodulo` and runs the backend inside it. The committed `linux-64` locks apply
unchanged, so a workflow behaves as it does on a Linux desktop or a cloud
worker. A person's own distributions are never touched: we install a pinned
userland and must not change something they depend on.

The userland is a pinned Ubuntu WSL image (Ubuntu noble, the dated release
directory `20240423`), checked against its SHA-256 and deleted after the import.
A download that breaks off is continued. An import needs 8 GB of free disk
space. `wsl --import` needs no elevation and does not use the Microsoft Store,
which matters on managed machines where Store installs are blocked.

**`/mnt/c` is about 10 times slower than ext4.** It is served over 9P with no
caching, so every `stat` is a round trip to the host. The workspace and the
Python virtualenv therefore live in `/opt/bionodulo` inside the distribution,
and Windows reaches results through `\\wsl.localhost\BioNodulo\...`.

The backend itself is installed editable from the install directory on Windows.
Python imports cross the 9P boundary at startup, which is a deliberate trade: a
slower start, and an app update replaces the code in place. A run never crosses
the boundary.

**The backend listens on `127.0.0.1` inside the distribution, and nowhere else.**
It asks nobody for a password. With WSL's "mirrored" networking the distribution
has the addresses of the PC, so a backend on every interface, as versions up to
0.1.1-alpha.10 started it, could be reached by other computers on the network.
Windows hands its own `127.0.0.1` through to the distribution (localhost
forwarding), and that is the only way in. It can break after sleep/wake, under
VPN filter drivers, and historically on ports at or below 3088. So:

- the port is 8300 or above (`MIN_FORWARDED_PORT`): the app keeps the port of
  the first successful start, 8300 when it is free, as its home port, because
  the editor's storage belongs to the address (see "Port" in the desktop guide);
- a start that gets no answer within 180 seconds ends with "The backend did not
  answer in time", and the page names what helps: Retry, `wsl --shutdown`, a
  restart of Windows. There is no other address to fall back to;
- `localhostForwarding=false` in the `.wslconfig` of the person switches the way
  in off, unless the networking is mirrored. Local execution needs it on.

Whether Windows reaches a backend on loopback is something only a run on Windows
can show: the first test of `wsl_smoke.rs` (below) does, and it also checks that
the distribution's own address does not answer.

## When it is not ready

Local setup is optional, so a setup that fails is not a failed installation: the
app stays usable with the cloud. What can be wrong is one of these: WSL is
missing, WSL does not answer, a restart is required, the distribution is
missing, the distribution is WSL 1, or the engine inside it is missing
(`WslReadiness` in `wsl.rs`). "WSL did not answer" is not "not installed": it
usually passes by itself, so Retry is the main button.

A start with local execution on and not ready shows the error page with "Open
local execution setup". In a running editor the way there is Settings,
Execution, "Local execution", "Open setup…". A native dialog asks first and the
backend stops. The page then shows the state and offers "Set up", "Set up
again", "Turn on" or "Reinstall the engine", "Remove…" and "Back to the app".
Setting up again keeps a registered distribution with its workspace and results.
"Remove…" deletes them, after a second native confirmation.

`localExecution` is only recorded as on once **both** the distribution and the
engine install succeed. A half-made distribution that the app believes is ready
would fail every run instead of offering setup.

The logs are `backend.log` and `shell.log` in
`%LOCALAPPDATA%\com.bionodulo.desktop\logs` (5 MB each, three files kept). The
error page offers Retry, the repair that fits where there is one, "Open logs"
and "Copy diagnostics".

## Updating and uninstalling

An app update replaces the code, and the packages in the distribution are then
installed again at the next start ("Updating components"). That start needs the
internet.

The uninstaller removes the distribution only when "delete application data" is
ticked, and never during an update. Otherwise several GB stay on disk for a
reinstall; `wsl --unregister BioNodulo` removes them. When upgrading from
0.1.1-alpha.10 or earlier, choose **"Do not uninstall"**: see "Upgrading" in the
[desktop guide](../../desktop/README.md#upgrading).

## Limits

- The image is for amd64 only, so there is no local execution on Windows on Arm.
- In this mode the app cannot start a share tunnel, on purpose: the shell gives
  the backend no `cloudflared`, which is a Windows program. A shared session
  started then has a local link only, and the editor says so.
- The shell passes only its own list of variables into WSL. A variable such as
  `BIONODULO_ACCOUNT_URL`, set on Windows, does not reach the backend.

## What is tested

The pure logic (path translation, argument construction, UTF-16 decoding, the
list of distributions, readiness) is covered by unit tests in
`wsl.rs` that run on any platform. In CI the "Desktop shell" job of `ci.yml`
runs them and the desktop node tests on Linux, and the "Windows" and "macOS"
jobs run the Rust tests too.

`.github/workflows/windows-wsl-smoke.yml` runs on pushes to `main`, on pull
requests that touch the app, and weekly. Its job `smoke` runs
`desktop/src-tauri/tests/wsl_smoke.rs` on a Windows runner: the backend inside
the distribution answers on `127.0.0.1` from Windows and on no other address,
and a second setup, a removed virtualenv and the workspace on ext4 work. That job is `continue-on-error`,
because GitHub does not support WSL2 on its runners, so a green workflow does
not show that it passed. No automated job runs the installer or its hook;
[`desktop/RELEASE_CHECKLIST.md`](../../desktop/RELEASE_CHECKLIST.md) does that
by hand (checks 25, 28 to 34, 36 and 49).
