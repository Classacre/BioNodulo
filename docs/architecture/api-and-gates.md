# The API and its gates

`create_app` in `server.py` builds one FastAPI application. This page says who may call it,
what stands in front of the routes, and how a route is written.

| Module in `bionodulo/api/` | What it does |
| --- | --- |
| `gates.py` | The gates a request passes before any route |
| `editor_policy.py` | Which routes a guest or the shared editor may use |
| `deps.py`, `app_state.py` | What a route asks for |
| `routes/` | The routes of the engine, one file for each subject |
| `auth_routes.py`, `collab_routes.py`, `collab_runtime_routes.py` | Sign-in and shared sessions |
| `ai_routes.py`, `settings_routes.py`, `websocket.py` | Assistant, settings and configuration, the event socket |

## Who may call

**The local app has no login.** It listens on this computer, and sending it a workflow means
running code. So the browser is all that stands between it and every page the person visits,
and the gates below close what a browser leaves open.

Tokens are asked for only while `bionodulo.collab.enabled` is on: to start, stop, reorder,
retry or delete runs (`require_execute_permission`), for versions, for the audit log and for `/ws`. The editor turns the setting
on for the length of a shared session and off at every start, so a session never survives a
reload. A guest token never runs anything.

A guest who came through the host's tunnel reaches the editor, the node catalogue and the room,
and nothing else. The host says so in `/api/config` (`tunnelGuest`), also after a reload. Until
that answer has come, or with an older host, the address tells: a quick tunnel opened with an
invitation (`isTunnelGuest` in `web/src/auth/identity.ts`). For such a guest the editor hides
Run, Files and the assistant and does not open the event socket.

## The gates, outermost first

| Gate | On when | What it refuses |
| --- | --- | --- |
| `HostGuard` | `BIONODULO_ALLOWED_HOSTS` is set; the desktop shell sets it | Another Host name, 400. It closes DNS rebinding |
| `OriginGuard` | Always, except in the shared editor behind its secret | Sockets and writes from another site's page, 403 |
| CORS | Always; `BIONODULO_CORS_ORIGINS` | Reading an answer from another origin |
| `ProxyPrefixMiddleware` | Always | Nothing. It removes a path prefix, so that the gates inside judge the real path |
| `TunnelExposureGuard` | Local app | What a guest of the tunnel may not use, 403 |
| `EditorLockdownMiddleware` | Shared editor | Every route that is not on its list, and every socket, 403 |
| `SharedSecretGate` | Shared editor | A request without the right `X-Bionodulo-Session`, 401; `/api/health` and `/api/config` are open |
| SlowAPI | Always | Too many requests: chat 20 a minute, guest tokens 30, `/api/manager/resolve` 120 |

The last one added runs first, so the code reads from the bottom up. A gate that judges a path
stands inside `ProxyPrefixMiddleware`.

The shared editor does not start without `BIONODULO_PROXY_SECRET`, unless
`BIONODULO_ALLOW_INSECURE_EDITOR=1` is set for local development.

## The two lists of routes

- `EDITOR_SURFACE` (`bionodulo/contract/editor_surface.py`) is what the shared editor answers: the
  editor, the catalogue, templates, checking and converting a workflow, and the chat. The website's
  proxy uses the same list. One process serves every customer there, so **only a route that keeps
  nothing belongs on it**. The shared editor loads no custom step, no queue and no collaboration
  code.
- `TUNNEL_ALLOWED` (`editor_policy.py`) is what a guest of a tunnel may use: the page, its assets,
  the catalogue, `/api/collab`, the room socket and a guest token.

A route on neither list is closed to both. That is the right default for a new one.

## How a route is written

- Routes live in `api/routes/`. A handler takes its services from `deps.py` (`State`,
  `RunQueueDep`, `RequireExecute`), not from `request.app.state`.
- `tests/api/test_route_table.py` pins the table of routes. A new route changes it on purpose.
- A path under `/api/` or `/ws/` that no route serves answers 404 for every method.
- A field that carries a workflow is a `WorkflowPayload`, at most 10,000 nodes. `POST /api/runs`
  carries the workflow itself, saved or not.
- Importing `server` builds nothing. Do not add work to an import.
- `PUT /api/workspace/file` is the one route that changes a file of a person. Its refusals stand in `services/workspace_write.py` and each has a test in
  `tests/api/test_workspace_write.py`: outside the workspace, the app's own files, custom steps, results, and a file that changed since it was opened.
- `GET /api/health` names version, commit, digest of the catalogue and version of the contract. With
  `BIONODULO_LAUNCH_ID` set, the answer carries it in `X-BioNodulo-Launch`; by that the desktop shell
  knows its own backend.
- `GET /api/config` says what this backend offers (`capabilities`, `apiVersion`) and which website a
  signed-in person belongs to.

## Answers with secrets or foreign pages

- `GET /api/settings` masks secrets, and `log_masking.py` hides them in the request lines of the
  server log. What an AI program reads of a run is on [passwords and masking](secrets.md#credentials-that-are-known).
- Previews and run reports can hold a page that somebody else wrote. They go out with
  `SANDBOX_POLICY` (`routes/previews.py`), without `allow-same-origin`, so such a page cannot call the
  API, open the socket or keep storage.
- Archives for cloud transfers are removed through `CloudTransferService._remove_file`, which never
  raises and tries a stuck file again later.
