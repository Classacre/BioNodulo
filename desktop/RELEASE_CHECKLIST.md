# Desktop release checklist

What only a packaged build can show. CI builds every desktop release as a
draft (see "What runs in CI" in `README.md`); run these on Windows before the
draft is promoted, and on macOS and Linux where a check says so.

The same run promotes the draft as soon as it is complete, unless the GitHub
environment `desktop-release` has a required reviewer (repository settings,
Environments): then the last job waits for that person's approval, and these
checks go before it.

## Every release

1. Start with the backend made to fail (for example rename
   `bionodulo-backend\main.py` in the install directory): the error page names
   the cause, Retry shows the loading page and, once the file is back, opens
   the editor.
2. "Open logs" opens a folder that contains `backend.log` (with the failed
   start's output) and `shell.log`.
3. "Copy diagnostics" puts a report on the clipboard with the home directory
   shown as `~`, also inside the "Startup state" block.
4. Sign in to the cloud account in the editor, let the editor connect, then
   search `backend.log` and a "Copy diagnostics" report for `token=`: every
   value reads `***`.
5. On the loading page, "Backend logs" opens and shows lines printed before the
   page appeared.
6. The first window appears without a white flash, and its title follows the
   open workflow ("[42%] • name — BioNodulo" during a run).
7. Change a setting in the editor and close the window at once: the setting is
   there after the next start.
8. With local execution on (WSL), uninstall the engine inside the distribution
   (`wsl -d BioNodulo -- /opt/bionodulo/venv/bin/pip uninstall -y uvicorn`) and
   start the app: the error page offers "Repair environment", which reinstalls
   the engine inside the distribution, and the app then starts.
9. Corrupt `bionodulo-settings.json` in the app data folder (cut it in half)
   with local execution on, start the app: the wizard runs, local execution is
   on again afterwards, and once the editor is open one message says the
   settings were reset and that local execution had been on.
10. Uninstall with "delete application data" unticked: `wsl -l -v` still lists
    `BioNodulo`. Reinstall, uninstall with it ticked: the distribution is gone.
    (The installer is a 32-bit program and reaches `wsl.exe` through
    `%WINDIR%\Sysnative`; this check and check 25 are what show that it does.)
11. The installer's "already installed" page, run over an older version, says
    to choose "Do not uninstall" to keep local workflow results.
12. With the editor open, end the backend's `python.exe` in Task Manager: within
    a few seconds the window shows "BioNodulo's backend stopped" and Retry
    opens the editor again on the same address, with its drafts.
13. Home port. Over an installation of the previous release with a draft open
    in the editor, start a program on port 8188 (for example
    `python -m http.server 8188`) and install and start the new version: a
    dialog says port 8188 is in use (naming `python.exe`) and offers "Try
    again" and "Continue on a temporary address". Continue: the editor opens
    empty on another port, `shell.log` has a warning naming home port 8188 and
    the temporary port, and `backend.json` in the app data folder names the
    temporary port while the app runs and is gone after it quits. Quit, start
    again with 8188 still taken: the same dialog, the same temporary port.
    Stop the program on 8188 and start again: no dialog, the editor is on
    8188 with the old draft. Once more with the program on 8188, choose "Try
    again", stop the program, choose "Try again" once more: the editor opens on
    8188. (A fresh installation that finds 8188 taken shows no dialog and logs
    no warning: the first free port simply becomes its home.)
14. With the editor open, end `BioNodulo.exe` in Task Manager: no `python.exe`
    of the backend is left (natively). With local execution on, quit normally
    and check `wsl -d BioNodulo -- pgrep -af main.py` prints nothing.
15. Maximize the window, quit, start again: the window appears maximized,
    without a flash of an empty or white window first.

The checks from here on are about which page may call the shell ("IPC
boundary" in `README.md`). Access control cannot be shown by unit tests, and a
release build has no web inspector, so run 16 to 23 on a debug bundle of the
same commit (`npm run tauri -- build --debug`, installed like a release;
right-click, Inspect). In the editor's console start with
`const { invoke } = window.__TAURI__.core`.

16. The editor's nine commands answer: `await invoke("get_desktop_info")`
    gives the version, `backendUrl`, `platform`, `localExecution` and
    `address` (`port` equals `home_port` on the home address);
    `await invoke("check_for_update")` gives `available` and `currentVersion`;
    `await invoke("get_local_execution_status")` gives a `state`;
    `await invoke("take_pending_deep_link")` gives `null`;
    `await invoke("open_external", { url: "https://bionodulo.com" })` gives
    `true` and opens the system browser, and with `url: "file:///C:/Windows"`
    gives `false` and opens nothing. The remaining four are checks 18, 20, 21
    and 22. A fetch error for `ipc.localhost` in the console before the first
    answer is Tauri falling back to its other transport and is expected.
17. Everything else is refused. Each of these rejects with a message that the
    command is not allowed: `invoke("run_setup")`,
    `invoke("reset_local_execution")`, `invoke("setup_local_execution")`,
    `invoke("retry_start")`, `invoke("get_diagnostics")`,
    `window.__TAURI__.event.listen("startup:progress", () => {})`,
    `invoke("plugin:opener|open_path", { path: "C:\\Windows" })`. On the
    error page (check 1) the inspector's `invoke("check_for_update")` and
    `invoke("open_in_window", { url: "/", title: "x" })` reject, while the
    page's own buttons work: checks 1 to 5, 8 and 9 passing on this build show
    that the bundled pages kept their commands.
18. Update. Needs a published release newer than the build under test.
    `invoke("check_for_update")` gives `available: true` with its version, and
    the editor shows an update notification. Run
    `addEventListener("bionodulo:update-progress", (e) => console.log(e.detail))`
    and `invoke("request_update_install")`: a native dialog names the new
    version and says that workflows running on this computer are stopped;
    on Windows it also says that Windows asks for administrator rights and
    that without them nothing is installed and BioNodulo stays closed in its
    version. "Not now": the call answers `false` and nothing changes. Again,
    "Install and restart", and while it downloads change a setting in the
    editor and a node parameter of an open draft: progress details are logged
    up to `finished: true`, the backend stops (no backend `python.exe`; under WSL
    `wsl -d BioNodulo -- pgrep -af main.py` prints nothing), Windows asks for
    administrator rights, and the app comes back in the new version on the
    same address with its drafts, the changed setting and the changed
    parameter. With local execution on, `wsl -l -q` still
    lists `BioNodulo` afterwards and an earlier local run is still in the Runs
    panel: this is the in-app half of "First release after 0.1.1-alpha.10"
    below. Once more, declining the administrator prompt: the app stays
    closed and starts in the old version by hand, as the question named the
    administrator prompt and said.
19. Deep links. The editor takes a link itself, so watch what it shows. Open
    `bionodulo://open?w=check-1` from the Run dialog (Windows), `xdg-open`
    (Linux) or `open` (macOS): the window comes forward and one message says
    "Invalid collaboration link", because the link names no session. The same
    with the app closed: it starts and gives the message once. The same with
    the error page showing (check 1), then Retry: the editor opens and gives
    the message once. Open `bionodulo://other?x=1`: nothing happens in the
    editor and `shell.log` says the link was dropped. With a shared session
    running on another computer, "Open in desktop" on the website's join page
    opens the dialog that asks for a name once and joins after "Join", with the
    app closed and with it running.
20. Local execution page (Windows). `invoke("open_local_execution_setup")`
    shows a native dialog; "Cancel" answers `false` and the editor stays.
    "Open setup": the page "Local execution" shows the state, and the backend
    is stopped (as in 18). "Back to the app" shows the loading page and then
    the editor on the same address. Open it again: "Reinstall the engine" (or
    "Set up") shows progress lines and comes back to the page; "Remove…"
    shows a native dialog, "Keep" changes nothing, "Remove" takes
    `BioNodulo` out of `wsl -l -q`, and "Back to the app" opens the editor
    with local execution off. On macOS and Linux the command rejects with
    "needs no setup".
21. Windows of their own. In the console panel's Outputs tab open an image in
    a window: an app window titled with the file name shows it. In that
    window's inspector `window.__TAURI__.core.invoke("get_desktop_info")`
    rejects. `invoke("open_in_window", { url: "https://example.org", title: "x" })`
    in the editor rejects and opens nothing.
22. `invoke("reveal_path", { path: "<run folder shown in the console header>" })`
    opens the file manager with that folder selected, also with local
    execution on (a `\\wsl.localhost\BioNodulo\...` folder). A path outside the
    workspace (`C:\\Windows`, `/etc`) rejects with "outside the workspace"; a
    script or program inside the workspace is selected, never started. On
    Windows with local execution off, `\\\\no-such-host.invalid\\share\\x`
    rejects the same way and at once, without the pause of a network lookup.
23. Links to other sites (Help, Documentation; Release notes; the cloud
    sign-in) open in the system browser and leave no extra app window behind,
    on Windows, macOS and Linux.
24. With local execution off but the `BioNodulo` distribution still registered
    (switch `localExecution` to `false` in `bionodulo-settings.json`), make the
    start fail (check 1) and choose "Run setup again": the wizard's first page
    says that setup switches local execution back on.
25. Installer and WSL. On a PC where `wsl --status` works, run the installer
    and open its details: it says "WSL is already enabled." and shows no
    message box about enabling WSL2. On a PC (or virtual machine) without WSL,
    it asks first, with "No" as the default: "No" leaves WSL off, the details
    say WSL2 was not enabled, and `HKLM\Software\BioNodulo` has no
    `WslRebootPending`; "Yes" enables WSL2 and asks for a restart.
26. In an HTML report preview (a workflow whose output is an HTML report, opened
    in the console panel's Outputs tab), inspect the preview's iframe and run
    `window.__TAURI_INTERNALS__` and `window.__TAURI__` in its context: both
    are `undefined`, so a report cannot call the shell.

The checks from here on are about the environments the backend runs in
("One environment, kept in step with the app" and "Local execution setup" in
`README.md`). They need a network connection, and 27 to 31 need Windows with
WSL2.

27. Dependency sync after an upgrade. Install the previous release, start it
    once, then install this build over it (with a dependency added or raised in
    `pyproject.toml` since that release when there is one). The first start
    shows "Updating components" under the first step of the loading page, with
    installer lines in "Backend logs", and then opens the editor. The second
    start does not show it. Do it once with local execution on and once with it
    off; with it on, the 64 characters that
    `wsl -d BioNodulo -- cat /opt/bionodulo/.bionodulo-stamp` prints start with
    the 12 characters shown after "bundled" in the "deps:" line of "Copy
    diagnostics" (check 3). Then disconnect the
    network, delete the stamp file and start: the error page says the
    components could not be updated and offers "Repair environment", which
    works once the network is back.
28. One environment. On a clean Windows PC with WSL2 working, run the wizard:
    it shows "Setting up local execution" with a bar that moves through
    download, import, Python and the engine, a headline that names the step, a
    timer that keeps counting while log lines arrive, and apt and pip lines in
    the log. Afterwards the app data folder (`%APPDATA%\com.bionodulo.desktop`)
    has no `venv` folder and no `wsl\BioNodulo\rootfs.tar.gz`, and the app
    starts with local execution on.
29. Interrupted download. Start the wizard as in 28 and, while it downloads,
    disconnect the network for a few seconds, then reconnect: the download
    goes on from where it stopped (the megabytes in the headline do not start
    at 0 again). Once more, quitting the app during the download: after the
    next start setup continues from `rootfs.tar.gz.partial`. Replace that file
    with a text file of a few bytes and start setup again: it downloads the
    whole image and finishes.
30. Low disk space. With less than 8 GB free on the drive of the app data
    folder, setup stops before downloading with "Not enough free disk space for
    local execution", naming the free and the needed space, and "Continue"
    installs the app without local execution.
31. Local execution that is not ready. With local execution on, remove the
    engine (`wsl -d BioNodulo -- rm -rf /opt/bionodulo/venv`) and start the
    app: the error page says local execution is not ready and offers "Open
    local execution setup". That page says the engine is missing and offers
    "Set up again" and "Remove…"; "Set up again" skips download and import,
    keeps the workspace (`wsl -d BioNodulo -- ls /opt/bionodulo/workspace`) and
    "Back to the app" opens the editor. Then choose "Remove…" there and "Back
    to the app": the loading page shows "Setting up the Python environment…",
    builds the `venv` folder that was not there, and the editor opens with
    local execution off.
32. A backend left behind under WSL. With local execution on and the editor
    open, end `BioNodulo.exe` in Task Manager and start the app again at once:
    no dialog about the port appears, `shell.log` says a backend left from an
    earlier run was ended, and the editor opens on the same address with its
    drafts.
33. A reserved home port. As administrator run
    `netsh int ipv4 add excludedportrange protocol=tcp startport=8188 numberofports=1`
    (use the home port from `backend.json` if it is not 8188) and start the app
    with local execution off: the dialog says Windows has reserved port 8188
    and offers only "Continue on a temporary address"; `shell.log` says the
    port is reserved by Windows. Remove the range again
    (`netsh int ipv4 delete excludedportrange protocol=tcp startport=8188 numberofports=1`).
34. Bytecode cache. After a start, `pycache` in the app data folder (with local
    execution on: `wsl -d BioNodulo -- ls /opt/bionodulo/pycache`) holds
    folders, and the install directory has gained no `__pycache__` folder.
35. On macOS and Linux, make the start fail and succeed (checks 1 and 12): the
    window moves between the editor (`http://127.0.0.1:<port>`) and the bundled
    pages (`tauri://localhost/...`) in both directions.
36. WSL left off where nobody chose it. On a PC without WSL (or with
    "Windows Subsystem for Linux" and "Virtual Machine Platform" turned off in
    "Turn Windows features on or off"), with this build installed: (a) an
    in-app update (check 18); (b) the next installer run by hand over the
    installed version, choosing "Do not uninstall"; (c) the installer run
    with `/P`. None of the three enables WSL without a "Yes": (a) and (c) ask
    nothing and their details say why (update, passive install), (b) asks as
    in 25, and none shows a restart box after "No".
    `Get-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform`
    (PowerShell as administrator) still says `Disabled` afterwards, except
    after (b) answered "Yes".
37. Dragging, on Windows, and on macOS and Linux where a build exists. Export a
    workflow as Image and as JSON and drag each file from the file manager:
    (a) onto the canvas: a frame says it will be taken, and it opens in a tab
    of its own; (b) the picture onto the top bar, and onto the loading page
    while the app starts: nothing happens and the window stays. Inside the
    window, drag a node from the Nodes panel to the canvas, a file from the
    Files panel to the canvas and to a file field of a node, and a tab along
    the strip: all work.
38. The status leaves WSL alone, on Windows. With local execution off, the
    `BioNodulo` distribution still registered and stopped (`wsl -l -v` says
    `Stopped`; nothing else of yours may be running in it), open Settings,
    Execution in the editor, then "Open setup…", go back to the app and start a
    run. After each step `wsl --list --verbose` still says `Stopped` for
    `BioNodulo`.
39. A WSL that does not answer, on Windows with local execution on. Make WSL
    fail for a moment and start the app: the error page says "WSL did not
    answer" with Retry as the main button and "Open local execution setup"
    beside it, and once WSL answers again Retry opens the editor. One way to
    try: as administrator disable and stop the Windows service of WSL
    (`WSLService`), and set it back afterwards. Write down whether that way
    worked, and word for word what `wsl --status` and `wsl --list --verbose`
    print while WSL is broken: of the errors of WSL's service the app knows only
    codes that start with `Wsl/Service/`, and nobody has compared that with the
    output of a broken WSL.
40. A report in a window of its own. Run a workflow that ends in an HTML
    report, a MultiQC report where possible, and press "Open in window" in the
    console: the charts draw and a link in the report opens. Print the report
    and save a table or a picture from it: both work, or write down that they
    do not.
41. A shared session through the tunnel. Start a shared session in the
    installed app, open its link on another computer in another network and
    change a node on each side: both see both changes. On Windows do it with
    local execution off (switch `localExecution` to `false` as in check 24):
    with it on, which is the default, the app starts no tunnel, on purpose, and
    copies a local link. Once on Windows or Linux (cloudflared 2026.12.2) and
    once on macOS (2024.12.2), where such a computer is at hand.

The checks from here on are about starting and leaving the packaged app
("Leaving the app" and "One environment, kept in step with the app" in
`README.md`). CI does most of them with the built app and a stand-in for the
backend (`tests/start_and_leave.rs`); here they are done with the real one.
"No process is left" means: no `python` of the app and none of its tools, in Task
Manager (Details), or `pgrep -fl com.bionodulo.desktop` on macOS and Linux.

42. A user name in another script, on Windows. Create a local account whose name
    the code page of the system does not hold (`Łukasz` or `山田` on a western
    Windows; the name of the folder below `C:\Users` counts, not the name shown),
    install, skip local execution in the wizard: the editor opens. Run a workflow
    with a Shell Command step (`echo hello`): it finishes and its output shows.
    `backend.log` shows the name as it is written.
43. Leaving during a run, on Windows, macOS and Linux. Start a workflow on this
    computer that takes minutes (a Shell Command step with `sleep 600`) and click
    the close button: a dialog says that one workflow is running on this computer,
    what is lost and what is kept, and that workflows on the cloud keep running.
    "Keep open": the run goes on. Again, "Stop and close": the app closes and no
    process is left. After the next start the run reads "Stopped by restart", and
    Retry takes the finished steps from the cache. With no run, and with a run on
    the cloud only, closing asks nothing.
44. Log out during a run, on Windows, macOS and Linux: start the run of 43 and log
    out, once as it is and once with the question of 43 open. The session ends
    without waiting for BioNodulo and without a message that it holds the session
    up. After the next log in no process is left and the app starts on its usual
    address.
45. Quit on macOS. Move a node and quit at once, once with Cmd+Q, once with Quit
    in the menu and once with Quit in the Dock: each time no process is left, the
    next start opens without a question about the port, and the node is where it
    was moved to. Do 43 with Cmd+Q too. End the app with Force Quit during a run:
    within half a minute no process is left.
46. A report window. Open a report with "Open in window" and close the main
    window: both windows go and no process is left. Close the main window and start
    the app again at once: it opens.
47. AppImage, on Linux. Start it, go through the setup, quit, disconnect the
    network and start it again: the editor opens after a few seconds, without
    "Setting up" or "Rebuilding the Python environment". Move the file to another
    folder and start it once more: the same. Do it with the .deb and, on macOS,
    with the .dmg as well: neither shows "Rebuilding the Python environment" at
    the second start.
48. Over the previous release on macOS. Start that release, quit it with Cmd+Q
    (it leaves its backend running), install this one over it and start it: no
    question about the port, `shell.log` says that a backend left by an earlier
    run was ended, and the editor opens with its drafts.
49. The Linux engine listens on this computer only. First read the log of the job
    `smoke` in the newest run of the workflow "Windows desktop smoke" on this
    commit: it must say that the engine was reached from Windows over
    `127.0.0.1` and that the test passed. The job may fail without turning the
    run red. Then, on Windows with local execution on: the editor opens, and in
    `wsl -d BioNodulo -- ss -ltn` the line with the port from `backend.json`
    names `127.0.0.1` and not `0.0.0.0` or `*`. Do it once over the previous
    release: open that one, end `BioNodulo.exe` in Task Manager, install this
    build and start it; the list still has one line for the port, on `127.0.0.1`.

## First release after 0.1.1-alpha.10

Every installed copy up to and including 0.1.1-alpha.10 has an uninstaller that
removes the `BioNodulo` WSL distribution, with every local workflow result in
it, whatever the user ticks. A newer installer started by hand finds the old
version and offers "Uninstall before installing" (selected by default) or
"Do not uninstall"; the first runs that old uninstaller. Nothing in a newer
installer runs before it (see "Upgrading" in `README.md`), so the release must
warn, and this check must pass before the draft is promoted:

1. On a Windows machine with WSL2, install 0.1.1-alpha.10 from its GitHub
   release, turn on local execution and finish one local workflow run.
2. Run the new installer by hand and choose "Do not uninstall". After it:
   `wsl -l -q` still lists `BioNodulo`, the app starts with local execution
   on, and the run and its results are still in the History panel and the
   workspace.
3. Back up the distribution (`wsl --export BioNodulo bionodulo-backup.tar`),
   reinstall 0.1.1-alpha.10 over it, run the new installer again and choose
   "Uninstall before installing". Record what happens: the expected result is
   that `wsl -l -q` no longer lists `BioNodulo` and the local results are gone.
   Restore with `wsl --import BioNodulo <folder> bionodulo-backup.tar` if so.
4. Confirm the installer page from step 2 showed the warning text.

The GitHub release notes of that release (`docs/releases/<version>.md`) must
carry this sentence, near the top:

> **Upgrading from 0.1.1-alpha.10 or earlier on Windows:** when the installer
> says BioNodulo is already installed, choose **"Do not uninstall"**. The
> uninstaller of those versions deletes the Linux environment that holds your
> local workflow results. To be safe, back it up first with
> `wsl --export BioNodulo bionodulo-backup.tar`.

The in-app updater runs the installer with `/UPDATE`, which skips the old
uninstaller. No version up to 0.1.1-alpha.10 can start an in-app update: its
editor is refused every shell command, so those users upgrade by hand, as
above. The first in-app update is from the first release with the IPC
boundary to the one after it, and check 18 of "Every release" covers it: it
must show that the distribution and the local results survive the update.
