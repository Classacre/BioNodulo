# Assistant harness

The assistant uses an explicit asynchronous turn driver. BioNodulo retains its
Python tool registry, editor isolation rules, provider adapters, and
user-approved workflow proposals.

## Design references

Reviewed on 2026-09-30:

- [Pi agent core](https://github.com/earendil-works/pi/blob/main/packages/agent/README.md):
  distinct model and tool lifecycle events, cancellation, context projection,
  and sequential execution for stateful tools. The former `badlogic/pi-mono`
  repository URL redirects here.
- [DeepSeek Harness architecture](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md):
  separate model adapters, tools, session state, loop, and presentation events;
  settled messages are distinct from live updates. It remains a developer preview.
- [AWS response streaming](https://docs.aws.amazon.com/lambda/latest/dg/configuration-response-streaming.html)
  and [Lambda Web Adapter](https://github.com/aws/aws-lambda-web-adapter): Python
  ASGI events require a streaming runtime and Function URL configuration, not
  just a StreamingResponse in application code.

These are design references, not runtime dependencies or claims that either
framework has been embedded. The Python driver avoids an additional Node
service and retains BioNodulo's tested domain tools and deployment boundaries.

## Components

| Component | Responsibility |
| --- | --- |
| `bionodulo/ai/runtime.py` | Typed events, sequential tool loop, budgets, repeated-failure guard, proposals |
| `bionodulo/ai/assistant.py` | Prompt/context construction, attachment support, LiteLLM adapter, streamed response assembly |
| `bionodulo/ai/tools.py` | Tool schemas, execution, availability and shared-editor restrictions |
| `bionodulo/api/ai_routes.py` | Authentication, SSE delivery, heartbeats, disconnect cleanup, safe errors |
| `web/src/api/aiChat.ts` | Authenticated streaming transport, incremental framing, idle/total deadlines |
| `web/src/components/modals/AIWorkflowModal.tsx` | Visible activity, tool inputs/results, answer text, errors, retry and Stop |
| `web/src/components/modals/AssistantRunProposal.tsx` | The card of a run the assistant proposed: what to look at, Run and Not now |

## Turn lifecycle

1. Resolve the user's provider or authenticated free hosted access.
2. Publish a model-wait status before making the model request.
3. Stream visible answer text as `reply_delta`; retain full tool arguments
   until the model stream completes. Do not expose or manufacture private reasoning.
4. Validate each tool name and argument object; publish `tool_call` before
   execution and `tool_result` afterward using the same ID.
5. Feed settled tool results back to the model. Workflow-edit tools operate
   on a draft, which is presented for explicit Apply confirmation.
6. Finish with `reply` or `error`, followed by the transport's `[DONE]` marker.

`commentary` is model-provided visible text accompanying tool calls. Heartbeat
comments indicate an open connection, not completed model or tool work.
`propose_changes` is a reviewable draft, not evidence the canvas changed.

## Bounded execution and failure handling

- Default 12 tool rounds; a caller may raise the limit to at most 40.
- Model request: 90 seconds; individual tool: 45 seconds; entire turn: 240 seconds.
- Coroutine tools run on the event loop; every other tool runs in a worker
  thread, so a slow tool cannot stall other requests. At the 45-second limit
  the turn stops waiting; a thread already running finishes its work on its
  own copy of the draft, which is then discarded.
- With the code tools off (the default) the assistant starts no run: a person
  starts every run. `run_workflow` and `retry_run` queue and retry nothing, for
  any workflow, and answer `{"status": "awaiting_user", "proposal": ...,
  "message": ...}`. The chat shows the proposal as a card with Run and Not now;
  Run is the person's own Run (the Run command, with its checks and messages,
  or the Runs panel's re-run), starts at most one press, and the run is listed
  as theirs. A card works only in the page it arrived in, and only on the
  workflow it was proposed for (it says so when that workflow changed since).
  A workflow (its tab, not its name) has at most one card that can start a
  run: a newer proposal for it replaces the older one. The runs a press
  started are the ones its own submission returned. The next message to the
  model carries one line per proposal the person started or put off, naming
  the tool and the quoted run ids, never the workflow's name (text someone
  else may have chosen, read there as the assistant's own words); a decision
  made while the chat was closed is kept and sent once it is shown again.
  What the assistant's check finds in the
  workflow is what the card asks the person to look at; it is not a boundary
  (see "AI assistant" in [architecture](architecture.md)).
- With the code tools on, `run_workflow` puts the workflow as the user applied
  it in the run queue and returns the run id at once; the run appears in the
  run list and keeps going after the turn ends. Either way, while the turn
  holds drafted changes the user has not applied, it refuses and nothing is
  queued or proposed; `save_as_template` likewise.
- Tools that write code or run programs the user installed (`write_custom_node`,
  `import_skills`, `run_feynman`) are neither offered to the model nor executed
  unless the setting `bionodulo.ai.allowCodeTools` is true. It is off by default.
  While it is off, `download_dataset` also fetches only from a fixed list of
  data hosts (see "AI assistant" in [architecture](architecture.md)).
- Three identical failing calls stop the turn rather than loop indefinitely.
- Malformed arguments, unavailable tools, nested domain errors, empty replies,
  incomplete streams and truncated model output cannot become silent success.
- UI allows 90 seconds for cold-start response headers, then 35 seconds of stream
  inactivity; its overall deadline is 270 seconds. Backend deadlines are separate.
- Local ASGI disconnects cancel the task. Hosted disconnect propagation also
  depends on the reverse proxy and Lambda adapter. Already-started external
  operations cannot be assumed reversible or stopped by closing a connection.
- Conversation context retains the latest 12 non-system messages; individual
  tool results sent to the model are bounded. This is bounded history, not
  semantic compaction or a durable background-job system.

## Hosted deployment contract

The website holds upstream credentials. The app uses the neutral hosted model
label with an explicit OpenAI protocol; model-name inference previously failed
before any network request. The website editor proxy obtains a Clerk session
token valid for the bounded turn so later model requests do not reuse a
60-second browser token. That credential stays on the server side.

The cloud editor uses Lambda Web Adapter with `AWS_LWA_INVOKE_MODE=response_stream`
and an IAM-authenticated Function URL in `RESPONSE_STREAM` mode. Lambda and
website route budgets are 300 seconds. The website forwards cancellation and
streams the body without buffering it.

The free-provider proxy has an 85-second total budget and bounded individual
attempts. Provider-specific authentication/model failures may fall through to
another configured provider. Rate-limit errors are described as temporary;
they do not invent a daily reset or claim the user's allowance is exhausted.
A stream cannot fail over after bytes have
been delivered; a partial failure must be visible instead.

## Paper drafts

A bare DOI resolves paper metadata and available open-access text before the
model drafts; when no readable abstract or methods are found, the turn asks for
the paper instead. A message that only mentions a DOI is looked up the same way
but always reaches the model, with the evidence marked as verified or not. An uploaded PDF is decoded with bounded page, byte and text
budgets. Retrieved paper text stays in untrusted source context. Node contracts
come from the installed registry, including exact IDs, named typed ports and
package requirements.

For an empty canvas and an identified method, the assistant scopes a minimal
draft to citation-matched nodes (or one explicit method in a PDF heading) and
compatible input helpers. Missing file inputs become blank, connected source
nodes. Proposals are checked before display, and their source and limitations
are saved in the workflow description. Existing canvases and multi-method PDFs
retain the general graph-editing path. These are illustrative drafts: passing
structural checks does not verify file contents, experimental settings, software
versions, or reproduction of published results. Apply commits the proposal to
the canvas; it does not execute the workflow.

## Verification and remaining scope

Regression suites cover model routing, live event ordering, tool failures,
malformed arguments, cancellation, deadlines, stream framing and truncation,
editor isolation, provider failover and UI failure states. Real provider and
production checks remain separate from mocked regression tests.

This change does not implement durable server-side session replay, continuation
after process restart, autonomous background jobs, semantic history compaction,
or a scientific-quality benchmark of every assistant capability. Those need
their own storage, authorization and evaluation design. Browser chat history
is not a durable execution journal.
