# The desktop app

The desktop app is a Tauri shell in `desktop/src-tauri` around the same backend and editor.
[desktop/README.md](../../desktop/README.md) describes it in full; this page is the short version with
the way to each section.

- **What it does.** It carries its own Python, starts `main.py`, waits for `/api/health` and shows the
  editor from `http://127.0.0.1:<port>`. See "Architecture" and "Python bundling strategy".
- **Windows.** Most tools have no Windows version. With local execution on, the engine runs in a private
  Linux under WSL2: [local execution on Windows](../desktop/windows-local-execution.md).
- **Ports.** 8188, or 8300 under WSL2, each with a home port that never moves, because the browser storage
  with open tabs and workflows belongs to the address. See "Port".
- **Being found.** While the backend runs, `backend.json` names its address for the MCP package. See
  "Discovery file". A start id (`BIONODULO_LAUNCH_ID`) lets the shell know its own backend. See "Backend
  integration notes".
- **From the editor to the shell.** `web/src/desktop/host.ts` is the only way, with nine commands. A test
  compares them with `desktop/src-tauri/capabilities/spa.json`. See "IPC boundary".
- **Leaving.** Every way out goes through `leaving.rs`. On macOS and Linux the backend also ends itself when
  the shell is gone, and a backend that an earlier run left is ended at the next start. See "Leaving the
  app".
- **Programs the shell starts** get their environment from `clean_environment`, and Python works in UTF-8.
- **What is installed.** Only what `desktop/scripts/backend-files.mjs` names: `bionodulo`, `web/dist`,
  `templates` and single data files. `docs/` is not among them, so no text in the app may point to a file
  there.

What is left open is listed under [limits: desktop](limits.md#desktop).
