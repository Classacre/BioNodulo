# BioNodulo cloud app MCP adapter

The MCP resource mounts the existing `App.tsx`: the same top bar, navigation,
workflow tabs, canvas, toolbox, templates, settings, cloud workspace, assistant
panel and run history. There is no separate workbench UI, reducer or stylesheet.

## Bootstrap and transport

The resource sets `<html data-mcp-app="true">` (development also accepts
`?mcp_app=1`). Only this page loads the MCP Apps SDK: `host.ts` is imported by
`index.tsx` alone, and the editor imports the plain helpers from `hostUtils.ts`.
`index.tsx` connects the MCP Apps SDK 1.7.5 host, verifies the
account and team, seeds editor mode, then imports the full App. The editor
takes the person from that verified account (by its Clerk id) and does not read
`/api/me` again. This skips local backend sockets, Clerk browser authentication
and local room bootstrap.

The existing typed editor and website API clients use `cloud_editor_request`:
`{surface, path, method, body?, team_id?}` returns `{status, body, content_type}`.
The server allowlists cloud operations and enforces OAuth scopes and existing
team/role checks. Browser tokens, cookies and arbitrary URL proxies are absent;
`fetch` is not patched. The resource is the `index.html` of the published build
without its files and version: a chat keeps the page over releases, so the website's
`/build/chat-loader.js` brings in the current build (`apps/web/config/chat-page.cjs`
there, which reads the tags of the built page and `.bn-boot-title small`). Links and
fullscreen use the host SDK when supported.

## Height in a chat

A chat opens the app in a low frame and grows it to the height the app names in
`ui/notifications/size-changed`. The editor fills whatever it is given and has no
height of its own, so the SDK's `autoResize`, which measures the page, is off;
`hostSize.ts` asks for 640 pixels, or for less when the host names a smaller
largest height in `containerDimensions`. A fixed height is filled, and said once
at the opening and once after each return from full size. In full size nothing
is asked. A host's answer never starts another message.
While the frame is lower than 400 pixels, `hostSize.css` keeps the page at the
height asked for and lets it scroll. No window opens by itself at the start; the
welcome window is under Help.

## Files, workflows and the host assistant

Workspace shows cloud files. Browser uploads use credential-free HTTPS PUT to a
presigned URL whose exact origin is enabled by the resource. The presign and the
confirmation go through `cloud_editor_request` like every other website call
(`POST /api/files/presign`, `POST /api/files/complete`); the confirmation must
verify the bytes before a key becomes ready. Dragging a verified upload to
the canvas creates the usual input-file node. Cloud runs check the uploaded keys
they name with the website (`POST /api/files/verify`), not against the file
listing, which holds at most 2,000 files; local filesystem staging is
desktop-only.

Tabs live in the workflow hook (`hooks/workflow/useWorkflow.ts`); undo, unsaved
state and save status in `features/workflow/documents.ts`; cloud saves and
creation retries in `features/workflow/cloudSaveQueue.ts`. Writes
carry the saved revision, which the document store holds for both transports.
The open tab follows what the conversation saves and runs as a browser tab
follows what is saved elsewhere (`features/workflow/followSaved.ts`,
[the editor page](../../../docs/architecture/editor.md#a-workflow-in-a-tab)): every eight
seconds one light question, and the workflow or the runs are read only when it says that they moved; after 10 minutes without a hand on
the editor every 30 seconds, for as long as the view is visible. A
clean tab takes the change over; a changed remote revision preserves a dirty draft and offers explicit
recovery: Load latest, or Save mine as a copy. A stale read cannot advance a
dirty draft's baseline. Without a saved workflow on screen the short run list is read instead, so that an
empty canvas still goes to the workflow the conversation runs. Run does not write a workflow that has no unsaved
change; it names the revision the tab is at.

The shared AI panel sends messages to the host assistant, together with redacted
workflow context. Failed sends are visible and retryable. It does not create a
second private AI conversation. The host's regular MCP tools can edit the same
saved workflow, and those edits appear in the editor.

## Cloud execution

Each paid submission reads the current credit balance and matching CPU/GPU cost
estimate, then requires explicit confirmation of workflow, team, compute and
rate. Cancellation or a changed team/revision sends no run. One confirmation
allows one attempt; an uncertain response is never automatically retried.
Automatic execution queues are disabled in cloud editor mode.

The existing canvas, console and History panel render cloud status and durable
logs. Completed output manifests must be server-verified. Downloads request a
fresh verified URL and open it through the host. The drawer also shows reported
credits and duration. Local environments remain desktop-only.

## Verification

From `web/`:

```text
npm run build
node node_modules/vitest/vitest.mjs run
node node_modules/@playwright/test/cli.js test --config=e2e/mcp-workbench.config.ts --reporter=line
```

The browser suite mounts production chunks inside a postMessage MCP host fixture
that starts low and follows the size messages like a chat, exercises the actual App and verifies that no direct editor/account API requests
or local WebSockets occur. It covers editing, guarded saves, catalog search,
imports/exports, host assistant, cloud uploads, paid confirmation, run monitoring,
verified outputs and narrow layouts. Mock host tests do not prove native ChatGPT
or Claude rendering, OAuth deployment, or paid provider execution; report those
separately in the release audit. The catalog remains discoverable metadata,
not proof that every bioinformatics tool has executed.
