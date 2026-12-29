# BioNodulo MCP connections

For normal account access, connect your AI client to BioNodulo's remote MCP server:

```text
https://bionodulo.com/api/mcp
```

The client starts a browser sign-in. Authorize the requested access to your BioNodulo account and team. You do not need to copy a Clerk session token or receive a Clerk backend secret. Read, write, and run actions use separate OAuth permissions, and each request is checked against the account and selected team. A default login may grant read access only; reconnect with `bionodulo:write` or `bionodulo:run` when needed. Starting a run requires the user's authorization to use that team's credits.

See the [client guide](https://docs.bionodulo.com/mcp/clients) for ChatGPT, Claude, Codex, and Claude Code setup. The remote endpoint exposes cloud tools only; it cannot reach a desktop app running on your computer.

## Local desktop connection

The Python package in this directory provides a local MCP server for desktop tools such as node inspection, local queue status, and local runs. It talks to a BioNodulo desktop backend on the same computer and finds it on each use, in this order:

1. `BIONODULO_DESKTOP_URL`, when set (it must be an `http` loopback address).
2. The running desktop app: it writes `backend.json` into its data folder (`%APPDATA%\com.bionodulo.desktop` on Windows, `~/Library/Application Support/com.bionodulo.desktop` on macOS, `$XDG_DATA_HOME/com.bionodulo.desktop` or `~/.local/share/com.bionodulo.desktop` on Linux) while its backend runs. The address in it is used only when it is a loopback address and `/api/health` answers there within 1.5 seconds, so a file left behind by a crashed app is ignored. `BIONODULO_DESKTOP_DISCOVERY_FILE` names another file.
3. `http://127.0.0.1:8765`, the address of a development backend started with `python main.py --dev --port 8765`.

`desktop_status` reports the address in use and which of the three found it. What a tool returns of a workflow or a run has secrets masked (see [passwords and masking](../docs/architecture/secrets.md#what-an-ai-reads)).

The app's `backend.json` always names `127.0.0.1`, and these tools accept a loopback address only. With local execution on Windows, when WSL's localhost forwarding is broken, the app still works but these tools cannot reach it.

A local Claude Desktop `.mcpb` extension can be built with:

```bash
python mcp/scripts/build_native_plugins.py
```

The [Claude Desktop extension download](https://github.com/Classacre/BioNodulo/releases/download/plugin-v0.1.2/bionodulo-desktop-0.1.1.mcpb) is the release build. Install it in Claude Desktop **Settings → Extensions**. It exposes only the local `desktop_*` tools and finds the running desktop app as above; use the remote connector for cloud data. The portable plugin [release ZIP](https://github.com/Classacre/BioNodulo/releases/download/plugin-v0.1.2/bionodulo-plugin-0.1.2.zip) contains the cloud integration for supported plugin hosts. Sources live in `integrations/bionodulo/`; repository marketplace catalogs are under `.agents/plugins/` and `.claude-plugin/`.

For source development, install this Python package with `uv sync` from the `mcp/` directory and use `uv run bionodulo-mcp` for stdio. It needs Python 3.13 or newer, although the app itself runs on older versions. The desktop app must be running for `desktop_*` tools to work.

## Commands

- `bionodulo-mcp` or `bionodulo-mcp serve` runs the server over stdio. `serve --transport http` serves on loopback only, port 8787, path `/mcp`, and needs `BIONODULO_MCP_TOKEN`.
- `bionodulo-mcp install --client claude-code|claude-desktop|codex|all` registers BioNodulo with that client (`all` by default). `--mode remote`, the default, registers the remote server above (for Claude Desktop it prints what to add by hand); `--mode personal` registers this package, with the desktop tools only unless a Clerk secret and account email are given (see below).

## Changing this package

Run its tests as CI does, from the repository root:

```bash
uv run --locked --directory mcp --with pytest python -m pytest --import-mode=prepend tests/ -q
```

`src/bionodulo_mcp/_vendored/` holds copies of the app's masking rules. After a change to `bionodulo/core/credentials.py` or `bionodulo/contract/secret_keys.py`, write them again with `python mcp/scripts/vendor_masking.py`; never edit them.

## Developer and operator configuration

The legacy Python server can also call BioNodulo cloud APIs. Its `CLERK_SECRET_KEY` plus `BIONODULO_USER_EMAIL` or `BIONODULO_USER_ID` flow uses a **backend administrator secret** to mint session tokens. It is an advanced server-operator path, not user connection setup. Keep that secret in trusted server infrastructure; never put it in AI client configuration, an extension bundle, or documentation examples for end users. A fixed `BIONODULO_AUTH_TOKEN` is short-lived and likewise unsuitable as a general connection method.

For developer reference, the package supports `BIONODULO_API_URL`, `BIONODULO_DESKTOP_URL`, `BIONODULO_DESKTOP_DISCOVERY_FILE`, `BIONODULO_DESKTOP`, `BIONODULO_CLOUD`, and `BIONODULO_TEAM_ID` (`0`, `false`, `no` and `off`, in any case, turn a switch off). Its optional HTTP transport can be protected with `BIONODULO_MCP_TOKEN`, but that legacy transport does not replace the public account-based OAuth endpoint above. The legacy package also includes cloud tools, three `bionodulo://` resources, and guided prompts; see its source modules for exact capabilities.

No live client or desktop operation is implied by building the package or installing a connector. Verify the connection and requested tools in the AI client after setup.
