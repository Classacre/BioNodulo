# Desktop release checklist

What only a packaged build can show. CI builds every desktop release as a
draft (see "What runs in CI" in `README.md`); run these on Windows before the
draft is promoted, and on macOS and Linux where a check says so.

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
    8188.
14. With the editor open, end `BioNodulo.exe` in Task Manager: no `python.exe`
    of the backend is left (natively). With local execution on, quit normally
    and check `wsl -d BioNodulo -- pgrep -af main.py` prints nothing.
15. Maximize the window, quit, start again: the window appears maximized,
    without a flash of an empty or white window first.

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
   on, and the run and its results are still in the Runs panel and the
   workspace.
3. Back up the distribution (`wsl --export BioNodulo bionodulo-backup.tar`),
   reinstall 0.1.1-alpha.10 over it, run the new installer again and choose
   "Uninstall before installing". Record what happens: the expected result is
   that `wsl -l -q` no longer lists `BioNodulo` and the local results are gone.
   Restore with `wsl --import BioNodulo <folder> bionodulo-backup.tar` if so.
4. Confirm the installer page from step 2 showed the warning text.

The GitHub release notes of that release must carry this sentence, near the
top:

> **Upgrading from 0.1.1-alpha.10 or earlier on Windows:** when the installer
> says BioNodulo is already installed, choose **"Do not uninstall"**. The
> uninstaller of those versions deletes the Linux environment that holds your
> local workflow results. To be safe, back it up first with
> `wsl --export BioNodulo bionodulo-backup.tar`.

The in-app updater runs the installer with `/UPDATE`, which skips the old
uninstaller; it must still be checked against this risk before it is switched
on for users of these versions.
