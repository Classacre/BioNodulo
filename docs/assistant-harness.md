# Assistant harness

The assistant runs on its own Python turn driver, with no agent framework and no
extra Node service. It keeps BioNodulo's tool registry, editor isolation rules,
provider adapters and workflow proposals that the user approves. [What the
assistant may do](architecture/assistant.md) and [how secrets are masked from
the model](architecture/secrets.md#what-an-ai-reads) have pages of their own.
This page says how a turn works.

## Components

| Component | Responsibility |
| --- | --- |
| `bionodulo/ai/runtime.py` | Typed events, sequential tool loop, budgets, repeated-failure guard, proposals |
| `bionodulo/ai/assistant.py` | Prompt and context, attachments, paper drafts, LiteLLM adapter, assembly of the streamed reply |
| `bionodulo/ai/tools.py` | Workflow tools, the full tool list, execution, availability and shared-editor restrictions |
| `bionodulo/ai/node_search.py` | The search of the node catalogue by words, behind `list_available_nodes` |
| `bionodulo/ai/placing.py` | Where the steps go that `add_steps` adds |
| `bionodulo/ai/tool_types.py` | `ToolDefinition` and `ToolParameter`, the schema of every tool |
| `bionodulo/ai/research_tools.py` | Literature tools |
| `bionodulo/ai/skills.py` | Skill packs and their four tools |
| `bionodulo/ai/hosted.py` | Hosted provider, cloud address, error text that is safe to show |
| `bionodulo/ai/llm_backend.py` | `load_litellm`; the model call of the AI workflow nodes |
| `bionodulo/api/ai_routes.py` | Model settings and sign-in, server-sent events, heartbeats, disconnect cleanup, safe errors |
| `web/src/api/aiChat.ts` | Authenticated streaming transport, incremental framing, idle and total deadlines |
| `web/src/components/modals/AIWorkflowModal.tsx` | Visible activity, tool inputs and results, answer text, errors, retry and Stop |
| `web/src/components/modals/AssistantRunProposal.tsx` | The card of a run the assistant proposed: what to look at, Run and Not now |

## Which model answers

The settings are `bionodulo.llm.provider` (`openai`, `anthropic`, `openrouter`,
`litellm` or `custom`), `.model`, `.apiKey`, `.baseUrl`, `.temperature` and
`.maxTokens` (held between 256 and 32768). A request may name another provider
and model.

An own API key or an own base URL always wins. Without either, a signed-in
request uses the hosted assistant: the model label `bionodulo-ai` at
`/api/ai/proxy/v1` of the cloud, with the person's token. Two more fields of a
request count only then: `assistant_model`, one of the website's private models
(`bionodulo-private-...`), which takes the place of the label and is asked at
`/api/ai/proxy/private/v1`, and `team_id`, which goes along as the header
`X-Team-Id`. The own key is the
setting: for `openai`, `anthropic` and `openrouter`, a key in an environment
variable such as `OPENAI_API_KEY` does not count. The `litellm` provider has a
base URL of its own (`BIONODULO_LITELLM_BASE_URL`, else
`http://localhost:4000/v1`), so it is never hosted.

The cloud address is `BIONODULO_CLOUD_API_URL`, else `BIONODULO_ACCOUNT_URL`,
else `https://cloud.bionodulo.com`. `BIONODULO_HOSTED_AI=0` switches the hosted
assistant off.

A request that has neither a key of its own nor the hosted assistant is
answered with 401 before the stream starts. `custom` and `litellm` are let
through to their endpoint without a key.

In editor mode the assistant is always the hosted one. The token comes from the
`X-BioNodulo-Authorization` header. Shared settings and keys are never used, and
the request can name no other model than a private one. An error of the hosted
assistant never passes the provider's text on (`friendly_hosted_error`). Only
what the website itself says of private AI, which begins with `Private AI: `,
reaches the person as it is, and what the engine says in words of its own
(`TurnError`): an answer that was empty, too long or broken off.

## Turn lifecycle

1. Resolve the user's provider or authenticated hosted access.
2. Publish a model-wait status before making the model request.
3. Stream visible answer text as `reply_delta`; retain full tool arguments
   until the model stream completes. Do not expose or manufacture private reasoning.
4. Validate each tool name and argument object; publish `tool_call` before
   execution and `tool_result` afterward using the same ID.
5. Feed settled tool results back to the model. Workflow-edit tools operate
   on a draft, which is presented for explicit Apply confirmation.
6. Finish with `reply` or `error`, followed by the transport's `[DONE]` marker.

`commentary` is model-provided visible text accompanying tool calls. Heartbeat
comments indicate an open connection, not completed model or tool work. The
stream sends one after 10 seconds without a step. `propose_changes` is a
reviewable draft, not evidence the canvas changed.

## Tools

There are 41 tools: 34 for the workflow, its runs and the computer
(`_WORKFLOW_TOOLS` in `tools.py`), 3 for literature and 4 for skills.

**Building a workflow in few rounds.** Each round sends the whole conversation
again, so a workflow is not built step by step. The system prompt tells the
model to plan first, to look all steps up in one or two turns, to add them in
one call and then to validate.

- `list_available_nodes` searches by words. Each word may stand anywhere (id,
  name, aliases, description, category, DOI), and a plural, another form
  (trimming, trim), a hyphen or an underscore makes no difference. First comes
  the step that is called like the whole search, then steps with all words in
  id and name, then the others by where their words stand. When no step has all
  words, those with the most of them come, each with what it `lacks`. A step
  named in the search is found either way. Of equal steps a hidden, visual or
  withdrawn one comes last.
- With `queries` one call answers up to 8 searches (`searches`, one page each,
  with shorter entries). The pages are shortened until the answer fits what the
  model reads, and every search keeps its best step.
- `add_steps` adds up to 40 steps and 120 links in one call. The model names the
  steps, and links use these names or the ids of steps that are there. It is all
  or nothing: every mistake (type, setting, output, input, data that does not
  fit, a circle) is listed in `mistakes` with what would be right, and nothing
  changes. Else `added_steps` gives the id of each name. It adds through the code
  and the checks of `add_node` and `add_edge`. Three things only it refuses: a
  setting the step does not have, which `add_node` stores and no run reads; a
  circle; and data that is for certain of another kind than its input takes
  (`types_disagree`). The last two `add_edge` leaves to `validate_workflow`.
- The new steps are placed from left to right along their links, right of the
  steps they read from, and on nothing that is there. Nothing else moves. Their
  heights are the canvas's estimate (`bionodulo/workflow/node_size.py`).

**Editor mode.** The shared editor offers, and runs, only the 25 tools in
`_EDITOR_TOOLS`: reading and drafting the graph, reading templates, literature,
`list_skills` and `load_skill`. They touch no files, runs, logs or settings. One
test (`tool_available`) decides both what is offered to the model and what is
executed.

**Code tools.** Tools that write code, import files or run programs the user
installed (`write_custom_node`, `import_skills`, `run_feynman`) are neither
offered to the model nor executed unless the setting
`bionodulo.ai.allowCodeTools` is true. It is off by default. While it is off,
`download_dataset` also fetches only from a fixed list of data hosts, and the
assistant starts no run (below).

**Skills.** A skill is a folder with a `SKILL.md`. They are found in
`bionodulo/ai/bundled_skills/`, `~/.bionodulo/skills/` and
`<workspace>/skills/`; a later folder wins over an earlier one with the same
skill name. The shared editor reads the bundled ones only. `GET /api/ai/skills`
feeds the `/name` completion of the chat input. The body of a skill is read by
the model as instructions. The app never executes it.

## Research tools

The assistant can search and resolve scholarly literature from chat. All sources
are free and need no API key.

| Tool | Source | Returns |
| --- | --- | --- |
| `search_literature(query, source, max_results, year_from)` | chosen by `source` | Search results from one index (below) |
| `get_paper(identifier)` | routed automatically | Metadata card and abstract for a DOI, arXiv id or PMID |
| `citation_lookup(doi)` | OpenAlex | Cited-by count, references count, top 5 citing works |

`search_literature` returns at most 20 results (5 by default). Its `source`:

| `source` | Index | Each result |
| --- | --- | --- |
| `pubmed` (default) | NCBI E-utilities | PMID, title, authors, journal, year, DOI, abstract, free full-text link; an `access_note` when the paper is likely paywalled |
| `openalex` | OpenAlex | Title, first 3 authors, year, venue, DOI, citation count, open-access PDF, abstract |
| `europepmc` | Europe PMC | PubMed plus bioRxiv/medRxiv preprints (`source` `PPR`), abstract, open-access flag |
| `arxiv` | arXiv API | arXiv id, title, authors, published, summary, PDF URL |
| `clinicaltrials` | ClinicalTrials.gov v2 | NCT id, title, status, phase, lead sponsor |

`year_from` restricts PubMed, OpenAlex and Europe PMC searches at the source
and filters arXiv results by publication year; ClinicalTrials.gov results say
that it was not applied.

`get_paper` routes identifiers automatically: `10.xxxx/...` (or a
`https://doi.org/...` URL) goes to OpenAlex, `2401.12345`-style ids go to
arXiv, and bare numbers go to PubMed. `citation_lookup` complements the workflow
`CITATION_DOIS` export: DOIs collected from a run's tool citations can be given
live citation counts and the most cited citing works.

The handlers are async and share one `httpx.AsyncClient` per call, with a 30
second timeout. Requests to one host keep a minimum gap
(`_HOST_MIN_INTERVAL_S`; three seconds for arXiv). A failed request returns
`{"error": ...}`, so the assistant can report it and go on. Parsing uses the
standard library only.

## Bounded execution and failure handling

- 30 tool rounds. The HTTP request cannot change this; a Python caller of
  `chat_with_tools` may set `max_tool_rounds`, up to 40.
- A turn that runs out of rounds or time does not fail. It proposes what it has
  built so far, and its reply says that it is not finished and that "go on"
  continues it. Only when nothing had come of it yet it ends with an error.
- A turn that an error ends proposes what it had built before the error is told.
- Model request: 90 seconds; individual tool: 45 seconds; entire turn: 240 seconds.
  Private AI thinks before it answers and is paid for also when it is cut off, so
  a request to the hosted assistant may take 200 seconds and its turn 260. The
  website decides who answers a request that names no model, so it holds there too.
- No provider may be silent for more than 90 seconds. The website sends a sign of
  life every 15 seconds while private AI thinks, but only in a stream, so a
  request to the hosted assistant is always streamed.
- Coroutine tools run on the event loop; every other tool runs in a worker
  thread, so a slow tool cannot stall other requests. At the 45-second limit
  the turn stops waiting; a thread already running finishes its work on its
  own copy of the draft, which is then discarded.
- With the code tools off (the default) the assistant starts no run: a person
  starts every run. `run_workflow` and `retry_run` queue and retry nothing, for
  any workflow, and answer `{"status": "awaiting_user", "proposal": ...,
  "message": ...}`. The chat shows the proposal as a card with Run and Not now;
  Run is the person's own Run (the Run command, with its checks and messages,
  or the History panel's re-run), starts at most one press, and the run is listed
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
  (see [what the check finds](architecture/assistant.md#what-the-check-on-the-card-finds)).
- With the code tools on, `run_workflow` puts the workflow as the user applied
  it in the run queue and returns the run id at once; the run appears in the
  run list and keeps going after the turn ends. Either way, while the turn
  holds drafted changes the user has not applied, it refuses and nothing is
  queued or proposed; `save_as_template` likewise.
- Three identical failing calls stop the turn rather than loop indefinitely.
  A success resets the count.
- Malformed arguments, unavailable tools, nested domain errors, empty replies,
  incomplete streams and truncated model output cannot become silent success.
- UI allows 90 seconds for cold-start response headers, then 35 seconds of stream
  inactivity; its overall deadline is 270 seconds. Backend deadlines are separate
  and end a turn before that.
- Local ASGI disconnects cancel the task. Hosted disconnect propagation also
  depends on the reverse proxy and Lambda adapter. Already-started external
  operations cannot be assumed reversible or stopped by closing a connection.

Bounds of a request:

- 20 requests a minute on `POST /api/ai/chat/stream`.
- A message of at most 200,000 characters, and at most 5 files of 7,000,000
  characters of data URL each.
- A history longer than 200 entries is cut to the last 200. The model gets the
  last 12 non-system messages. This is bounded history, not semantic compaction.
- A tool result is cut to 8,000 characters for the model.

## Attachments and paper drafts

The editor attaches up to 5 files of 5 MB each.

- Images (PNG, JPEG, WEBP, GIF) go to the model as images.
- A PDF is read as text, up to 24,000 characters, with the Methods section kept.
  It must be searchable, not encrypted, and at most 10 MB and 100 pages, or the
  turn ends with an error.
- Text, JSON, YAML, XML, SQL and script files are put in the message, up to
  200,000 characters each.
- Any other file is named to the model, with its type, and not read.

A DOI in a message is looked up before the model answers: the paper's metadata,
and the open-access text where Europe PMC has it. A message that is only a DOI,
or has a PDF attached, asks for a draft. When a message is only a DOI, has no
file, and no abstract or methods can be read for it, the turn asks for the paper
instead. A message that says more always reaches the model, with the evidence
marked as verified or not. Retrieved and attached paper text is untrusted source
context. Node contracts come from the
installed registry, including exact IDs, named typed ports and package
requirements.

On an empty canvas the app narrows a draft when the method is known: a bare DOI
that installed nodes cite, or a PDF, with no DOI in the message, whose heading
names exactly one registered method (`paper_scope` in `assistant.py`). The model
then has a few graph tools, may add only the cited method and its input nodes,
and its answer is not streamed. The app wires blank input nodes to the required
files, checks the graph and writes the final reply itself (`paper_reply`).

A PDF with no DOI on an empty canvas, without one single method (`pdf_draft`),
also reduces the tools, but the model plans the graph, places its steps and
writes the reply. The app adds the input nodes that are missing, leaves a file
the model has no path for empty, and checks the whole. A draft that cannot run
yet is proposed all the same and says what is wrong. Existing canvases keep the
general graph editing.

A proposal is checked before it is shown, and its source and limits are saved in
the workflow description. These are illustrative drafts: passing structural
checks does not verify file contents, experimental settings, software versions
or reproduction of published results. Apply puts the proposal on the canvas; it
does not run the workflow.

## Adding or changing a tool

- Declare a `ToolDefinition` in the list of its module: `_WORKFLOW_TOOLS`,
  `RESEARCH_TOOLS` or `SKILL_TOOLS`. Set `mutates=True` if it changes the graph,
  and `requires_opt_in=True` if it writes code, imports files or runs a program.
- Add it to `_EDITOR_TOOLS` only if it reads no tenant files, runs nothing and
  touches no global settings.
- A coroutine runs on the event loop. A plain function runs in a thread, on a
  copy of the draft. A tool that reads the queue's runs or queues one is a
  coroutine.
- The model reads a masked copy of a tool's answer (`tool_result_for_model`);
  the draft and the chat keep the real values. Only a tool that answers about
  the node catalogue, literature, skills or this computer belongs in
  `TOOL_RESULTS_READ_AS_IS`, whose answers are not masked.
- A tool that writes parameters goes through `restore_masked` and refuses on
  `UnknownMaskError` (see `_written_params`). A `***` that stands for no stored
  value is refused only when a stored credential would be lost; else the value
  is saved with a warning. The MCP package follows the same rule: change both
  together.
- A new field on a workflow, node or edge goes into `_WORKFLOW_KEYS`,
  `_NODE_KEYS` or `_EDGE_KEYS`. Else the run check cannot read any workflow that
  has it: the card says so, and `retry_run` refuses. A test in
  `tests/ai/test_assistant_second_pass.py` compares these with the editor's
  types.
- A tool that queues a run checks it with `validate_for_run` first
  (`_run_readiness`), queues nothing with the code tools off, and is named in
  `ASSISTANT_RUN_TOOLS` (`web/src/features/runs/runSubmission.ts`), so that the
  editor lists the run as the person's.
- A tool that writes a file never replaces one without an explicit overwrite
  argument, and writes through a temporary name.
- Import litellm only through `llm_backend.load_litellm`.

## Hosted deployment contract

The website holds the upstream credentials. The app asks for the neutral hosted
model label, or a private model by its id, and names the OpenAI protocol, because LiteLLM cannot infer a
provider from either (`_call_llm`). The website's editor proxy obtains a
Clerk session token that lasts for the bounded turn (300 seconds), so later
model requests do not reuse a 60-second browser token. That credential stays on
the server side.

The cloud editor uses Lambda Web Adapter with `AWS_LWA_INVOKE_MODE=response_stream`
and an IAM-authenticated Function URL in `RESPONSE_STREAM` mode. Lambda and
website route budgets are 300 seconds. The website forwards cancellation and
streams the body without buffering it.

Private AI has no other provider to move to: what it cannot answer is an error.
For everybody else the website's model proxy may move to another provider only before it has
committed a reply to one, and has 85 seconds for that. A committed stream cannot
fail over, so a partial failure must be visible; it may be silent for 45 seconds
at a time, and the whole request lasts 280 seconds at most. The chain and its limits are in the website's
`docs/architecture.md`, "Hosted AI". Rate-limit errors are described as
temporary; they do not invent a daily reset or claim that the user's allowance
is used up.

## Tests, and what is not built

The Python tests of the assistant are in `tests/ai/`. They cover model routing,
event ordering, tool failures, malformed arguments, deadlines, editor isolation,
run proposals, paper drafts and the research tools (`test_research_tools.py`,
`test_ai_literature.py`). The editor's tests cover stream framing, truncation
and failure states. Checks against a real provider and in production are
separate from these mocked tests.

Not built: durable server-side session replay, continuation after a process
restart, autonomous background jobs, semantic history compaction, and a
benchmark of the scientific quality of every assistant capability. Those need
their own storage, authorization and evaluation design. Browser chat history
is not a durable execution journal.
