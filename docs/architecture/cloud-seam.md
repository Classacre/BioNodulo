# The seam with the cloud

The website, its API and the cloud worker live in the private repository `bionodulo-website`. This page is the
application's side of the seam. The other side is in that repository's `docs/architecture.md`, sections "The seam
with the application" and "A release".

## What crosses

| What | Source here | Where it goes |
| --- | --- | --- |
| Payloads, event names, routes, words for secrets | `bionodulo/contract/`, exported to [`contract/`](../../contract/README.md) | A copy in `packages/types/src/contract`, with a checksum |
| The release | The commit, the digest in `catalog.lock.json`, the hash of `contract/`, the digests of the images | `packages/types/release/app-release.json` |
| The editor | `web/` | Built by the website from the commit of the release |
| Two images | This repository's code | The shared editor (AWS Lambda) and the cloud worker |
| The masking rule | [Six copies](secrets.md#the-copies-of-the-rule) | `lib/mcp/` |

`bionodulo/contract/` imports nothing else from the package. `CONTRACT_VERSION` rises only when a field changes its meaning or
goes; new fields and models do not raise it. After a change there, export it (`python -m bionodulo.contract export --out
contract`) and tell the website, which has to take the copy before the release.

The editor takes the shapes of the website's answers from `@bionodulo/contract`, never written by hand.

## The shared editor

The Lambda runs `server:create_app` with `BIONODULO_EDITOR_MODE`, behind the website's proxy at `/api/editor/*`. It answers only
the routes in `EDITOR_SURFACE` and keeps nothing of a person; see [the API and its gates](api-and-gates.md). Builtin steps only,
no queue, no rooms.

The hosted editor is a build with `VITE_EDITOR_API_BASE`, `VITE_CLERK_PUBLISHABLE_KEY`, `VITE_OBJECT_INFO_URL`,
`VITE_COLLAB_PROVIDER` and `VITE_COLLAB_HOST`.

- **The node catalogue is a static file there.** It must equal the answer of `GET /api/object_info` in editor mode byte for byte.
  The editor asks the API when the file is silent for 10 seconds or holds no nodes (`web/src/api/objectInfoPrefetch.ts`).
- **How a request to the website is signed** is decided only in `web/src/api/session.ts`: a cookie on the website, a bearer token in
  the desktop app, nothing inside an MCP host.
- **The website of a local app** is bionodulo.com, or what `BIONODULO_ACCOUNT_URL` names (`CloudSettings` in `core/config.py`).
  bionodulo.com is told only to a page that was opened on this computer.

## The cloud worker

A run in the cloud has a machine of its own. The worker (`infrastructure/worker/run_worker.py` in the website repository) does
storage, checkpoints and reports; everything else is this package. It uses:

| It uses | For |
| --- | --- |
| `execution.headless.build_executor`, with `takes_over` | One executor without a server |
| `environments.plan`, `environments.provision.provision`, `environments.store.get_env_dir`, `execution.env_lock_cache`, `environments.lockfiles.materialize_committed_environment`, `environments.lockfiles.set_lock_cache` | The environment; it never solves |
| `core.credentials.redact_error_text`, `execution.known_credentials.run_credentials` | Masking |
| `started_by`, `scope`, `scoped_id` and `folder` | Files and events of inner runs, whole files after a crash |
| `contract.progress`, `contract.run_events`, `environments.pixi` | The check while the image is built |

**A renamed function breaks the worker while every test here stays green.** The check of the image also needs the committed lock for
samtools alone, and the version of pixi stands in both repositories.

## A cloud run as the editor sees it

**Before it starts.** `bionodulo/workflow/cloud_files.py` alone decides which files the machine would not have. Validate answers them as
`preflight.cloud_missing_files`, and the website refuses the run with 422 `files_missing`, before anything is paid for. The editor
collects what to upload with `web/src/utils/workflowFiles.ts`; `tests/fixtures/cloud_file_cases.json` runs on both sides. A file inside
a longer text is named and not uploaded, because the worker replaces whole texts only. A step whose program may be used for research
nobody pays for (`NON_COMMERCIAL` of its class) is answered as `preflight.non_commercial_nodes`, and the website refuses the run with
422 `license_forbids_paid_run`; the editor says the same sentence before the press leaves the machine
(`features/issues/useRunGate.ts`, `passesLicenseGate`). All three leave out a muted or bypassed step, and read those flags only where
the engine does (`node_flag`: under `ui` and `meta`), because a step with the flag anywhere else runs. A local run is
not touched: that license is the person's own. Prices and limits come from `POST
/api/billing/estimate`; the constants in the editor are the copy for being offline.

**While it runs.** The website keeps what the worker posts. The editor asks `GET /api/runs/{id}/events` for what follows the last event
it has (`features/cloudRuns/cloudRunEvents.ts`) and hands it to the same reducer as a local run. With more than five followed runs each is
asked less often (`RUNS_AT_FULL_PACE`). How the run ends is read from the run (`GET /api/runs/{id}?logs=none`), because its outputs are
stored after the engine is done.

**Before the worker reports.** The answer of `GET /api/runs/{id}` names the steps of the start with their times in `startup`, a field
outside the contract. `features/runs/runStartup.tsx` has the words for them: lines in the console, and the present step with a clock on
the run's card and in its message while it waits. The same lines stand in the text of the log behind `[start-up] `, for programs and for
editors without the steps, so they are left out when the steps are there. A website that names none leaves the sentences about waiting.
What is free and what is charged is said only where the website says it: `charged` on a step, and `chargedSeconds` for a run whose search is
free. What a run costs in general stands in `en-surfaces/cloudCharge.ts`, in the words of the website's price list (`CHARGE_RULE_SHORT` in
SITE `apps/web/lib/pricing.ts`): change both. The Compute panel, the questions before a run and the sample sheet show it.

**The machine.** The website has a fixed list of machines and names it in `machines`, cheapest first, in its answer to
`POST /api/billing/estimate`; a run gets the first one that covers the size it asks for. The list stands nowhere else:
`features/cloudRuns/machines.ts` reads it, the Compute panel offers it, and a stored size between two machines is replaced by its
machine. In the answer to `POST /api/runs`, `machine` and `notice` say when the run got a larger one than it asked for. These fields are
outside the contract. A website that names no machines leaves the sliders, and any size can be chosen.

**The log.** The stored text of the log is read until the first event of a step, and to the end for a worker that posts none
(`pollCloudRun.ts`). So a line has to be posted as a `log` event to be shown later. The worker does that with its own lines too, masked:
that a step is still at work, a saved checkpoint, the upload, the cleaning up. A line that repeats becomes an event less often in a long
run, at most 15 minutes apart. The lines of the start and the installation become events only on a machine that takes over a run whose steps
had already reported.

**An answer that was lost.** The editor looks for such a run among the team's runs for two minutes, and cancels it only when a Stop went ahead
after the press.

## A release

`.github/workflows/cloud-sync.yml` calls `scripts/cloud_sync.py`; the head of each says the order and why:

1. The commit is the tip of `main` here and its CI is green. The website holds the copy of the contract already.
2. Both images are built from that commit, checked and rolled out, and the release is recorded in `app-release.json`.
3. The website is pushed last. That push is the switch.

`CLOUD_SYNC_WEBSITE_REF` names a prepared website commit and serves one release. The version of the product is written by
`scripts/set_version.py`. Editor image and worker image come from one commit, or a run finds no lock for its environment.

What a cloud run cannot do is listed under [limits: cloud runs](limits.md#cloud-runs).
