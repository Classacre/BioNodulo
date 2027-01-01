# The editor

The editor in `web/` is a React and TypeScript application. The same code runs in the desktop
app, on a self-hosted backend, on the website and inside an MCP host. This page says how the code
is laid out, what a tab is, and what the editor knows of a run.

| Folder in `web/src/` | What it holds |
| --- | --- |
| `boot.ts`, `App.tsx`, `app/` | The start, and the hooks that put the parts together |
| `commands/` | Every action a person can take, by name; menus, keys and buttons call them |
| `features/` | One folder for each subject: workflows, runs, issues, node search, versions and so on |
| `components/` | What is drawn: `canvas/`, `layout/`, `panels/`, `modals/`, `ui/` |
| `state/` | Shared state as jotai atoms |
| `settings/schema.ts` | Every setting, once |
| `api/`, `auth/` | Requests and sign-in |
| `collab/` | [Shared sessions](collaboration.md) |
| `mcp/`, `desktop/` | The two hosts an editor can stand in |
| `i18n/`, `styles/` | Texts and styles ([design tokens](../DESIGN_TOKENS.md)) |

## How the parts meet

- `boot.ts` asks for the node catalogue and the configuration before the application code has arrived.
- `App.tsx` calls the hooks of the slices and renders `EditorShell`. There is no React context
  provider; slices share through atoms, the command context or a hook's return value.
- A panel is one entry in `PANELS` (`features/panels/panelRegistry.tsx`); its button, command and frame
  follow from it. Layout state is written only through `features/layout/layoutActions.ts`. The right
  side has one owner, `openRightDock`: setting its atom directly unmounts the assistant and breaks off
  its answer.
- A dialog is opened with `openModal` (`features/modals/modalRegistry.ts`).
- `WorkflowCanvas.tsx` only puts the canvas together. The logic is in `components/canvas/model` and
  `hooks`; menus come from `buildMenuItems`, whose rows name commands. Step and inspector share
  `ParamControl`.
- Nothing opens a dialog by itself at the start. `?template=` is read once.
- The editor holds two sign-ins (`auth/authStorage.ts`): the cloud account's, and the one of its own
  backend. A 401 from one never ends the other.
- Settings go out at once for the first change of a burst and then in bundles (`settings/store.ts`).

**Code that is not needed at the start loads on first use.** The size of the start is limited
([start-up budget](../development.md#editor-start-up-budget)). Such a part is wrapped in `LazySurface`;
a dialog shows `DelayedLoadingDialog` while it loads. A failed import offers Reload, never Try again.

## A workflow in a tab

`features/workflow/documents.ts` keeps for each tab its undo steps, saved state, cloud revision and
camera. "Unsaved" is worked out from these and stored nowhere, so do not add a second flag. Every open
tab has a workflow id of its own; an imported workflow with a missing or open id gets a new one.

- **Edits** on the canvas merge by key into the newest tab (`editWorkflow`). Never change a node in
  place. Content that replaces a tab as a whole (a template, an import, Apply, a restored version) calls
  `contentReplaced` first, so it is one undo step. What a [room](collaboration.md) changes is none.
- **A typed text** becomes a parameter value only through `typedValue` (`features/modals/bulkParams.ts`).
- **Deleting** goes through `deletionPlan`, copying through `serializeSelection`, frames through
  `settleFrames`, and a new step through `addNodesToActiveWorkflow`, so that pins, frames and the open
  subgraph count. A frame is a node of type `group` and nothing else.

**Saving.** Workflows of a local editor stay in the browser's storage (`localWorkflowStore.ts`), with a
revision for each workflow, so two windows do not overwrite each other. A closed one that holds work stays
in Recently closed. A cloud workflow is written only through `CloudSaveQueue`, which names the revision each
save was made from. A refused save is a conflict, unless one of these holds:

- the row holds what this tab sent;
- the stamp of the tab's room names exactly the revision of the row;
- the tab already holds everything that the row changed.

The person then chooses between the newest state and a copy of their own. A revision is never moved
without its content.

## Files and links from outside

- Every file a person hands in is read by `features/workflow/readWorkflowFile.ts` and goes in through
  `importWorkflow`. A file that is dropped beside the canvas is refused, unless the surface there takes files itself
  (`fileDropGuard.ts`).
- Steps without a place get one from `placeNodes.ts`, on opening, on import and for a room, so that a tab
  and its room compare as equal.
- A person cannot see a link that the editor cannot draw. So a workflow from outside loses such links on
  opening, inside subgraphs too, and a message says how many (`withReadableLinks` in
  `utils/workflowEdges.ts`). Do not add this to `normalizeWorkflow`: it also runs on edits, stored tabs and
  rooms, where a link would go without a word. `CloudSaveQueue` remembers a row that still holds such links
  (`rowDiffers`); the next save or run writes it.
- An older name of an input is moved to today's name when a workflow opens (`olderInputs.ts`); the engine
  does the same, and `tests/fixtures/older_inputs.json` holds the two together.
- A file for a person passes `workflowForFile`, or `workflow_for_file` in the engine. Both add the empty
  list `groups` that older desktop versions need.

## Moving steps between levels

One rule covers group, unpack, cut, paste, duplicate, Alt+drag, snippets and templates
(`utils/stepIds.ts`):

- **No two steps of a workflow have one id, at whatever level.** The engine asks this only of the steps of
  one level, so older files may hold an id several times.
- **A step that is moved keeps its id,** also when it is cut and pasted into the same workflow. Where its new
  level has that id already, it gets another one, made from the place it had, so two people who unpack one
  subgraph at once get the same steps.
- **A copy gets new ids on its level.** The steps inside a copied subgraph keep theirs where the workflow has
  no such step, so a loop inside a template keeps the name its results are listed under.
- **What names a step follows it:** links, frames, the ports of the subgraph around it, the list of a Retry
  step, and a Filter Rows step that picks a loop from the table of Campaign Results by its folder. A new
  setting that names steps has to be added there. A Retry beside a new subgraph lists the subgraph as well as
  the step that went into it.
- **A comment keeps the place its step had** when it was written; `findStep` finds the step from it.

A name that leads nowhere is a warning of the check (`_warn_of_names_without_a_step` in
`bionodulo/workflow/validation.py`), which Issues shows on the step.

`groupSteps` and `unpackSteps` (`utils/subgraph.ts`) edit a whole workflow, because the ports of the subgraph
around the edited level lead to the steps that move. `web/src/test/stepMoves.test.ts` compares what the
engine would call before and after, on random workflows.

## Versions of a workflow

A workflow has versions, the states it had before, on every plan and with or without a shared session. The rule
is the same wherever they are kept:

- A save keeps the state it replaces when no version is younger than ten minutes, and in the cloud, when somebody else
  saves than the time before, when none is younger than three. The newest 50 stay; in the cloud also, of the older ones, the last
  of each of the last 24 hours and of each of the last 30 days that have one. The empty state of a new workflow is not
  kept, nor one of which only the name or description changed.
- A state from which somebody else in a session took steps or links away is worth a version sooner, because the person's own Undo
  does not bring those back. The editor says so with the save (`takenByOthers.ts`; `taken_by_others` on this computer, `takenByOthers`
  in the cloud). This computer and the website then keep the state when no version is younger than a minute.
- A version saved with a name stays until it is deleted, at most 100 for a workflow.
- A restore keeps the present state first, whatever its age. It brings back steps, links, frames and workflow
  parameters. Name, description and comments stay as they are.

| | Kept by | Handed over |
| --- | --- | --- |
| Workflow in the cloud | The website, `workflow_versions` in its database | By the save itself: one statement writes the row and keeps what it held |
| Workflow on this computer | The app's backend, `bionodulo/workflow/versions.py`, in `collab.db`; `/api/workflow_versions` | By the editor, which keeps these workflows in the browser: `LocalWorkflowWriter` tells what a write replaced (`keepReplaced.ts`) |
| Workflow joined at a host | That host, in the same table as its own | By the people in the session, through `/api/collab` |

**The people of a session do not see the versions of the host.** They see what was made in the session they are in, and nothing
from an earlier one or that the host's own editor kept, before the session or during it: an earlier state can hold what the host
took out before sharing. Versions made in sessions, those the host's editor kept by the rule, and those it kept because others took
something away are counted apart, 50 of each. While a session is open, `/api/workflow_versions`
asks for the host's own sign-in, and the tunnel does not let a guest through to it.

A save never waits for a version and never fails because of one. In the editor everything is in
`features/versions`, loaded with the dialog: `versionStores.ts` is the one interface over the three places, and
`versionContent.ts` says what a version brings and what differs. A restore is one undo step. In the cloud it first
saves what is on screen, then names the revision like any save, so it is refused when somebody outside the session
changed the row. The people in a live session get it through the room, whose stamp tells their save queues that the
new revision is theirs. To a session that knows nothing of it, it is a change from outside.

**A version holds what the saved workflow held, passwords in its fields included,** also one that was taken out
since. Deleting the version removes it. No tool of the assistant or of an MCP server reads versions, and the website
refuses them to a connected program. The comparison names the settings that differ and not their values. A workflow
that is removed from Recently closed takes its versions along.

## The audit log

Every workflow has an audit log, with or without a session: who changed what and when, and what an AI did. It is in the
File menu, the collaboration menu and the command list (`workflow.audit`), also inside a chat.

| | Written by | Read from |
| --- | --- | --- |
| Workflow in the cloud | The website, with every save | The website, `/workflows/{id}/audit` |
| Workflow on this computer | The editor, with every write of the browser's record (`logReplaced.ts`), and with the first one of a new workflow; the backend for the runs | The app's backend, `audit.db`; `/api/workflow_audit` |
| Workflow joined at a host | That host's editor and backend | `/api/collab/workflows/{id}/audit` |

- **It names steps and settings and never a value,** which can be a password. `workflowChanges` compares two states of a workflow. It
  exists here and at the website; `workflowChanges.cases.json` is the same table of cases in both. The app's backend refuses a field
  it does not know. The title of an Input File step that is the name of a file is left out: it can name a patient.
- **An AI is told apart** by `assistant` and by the name of the app. A person's own edit in the window of a chat is theirs, "in ChatGPT". The website decides both
  by the sign-in of the app. What a request says can only add to the caller's own entry: `audit` in the body of a save or a run (`AuditFlags` in
  `saveMarks.ts`; `app` comes from the MCP package, which signs in as the person). It never leaves an entry out.
- **What the editor's own assistant makes is a save of its own.** `setApart` (`documents.ts`) sends what the person did before it and then the proposal
  at once. `saveMarks.ts` holds the mark until a save with it is accepted. A workflow built from a paper has it too.
- **An entry has notes:** it may hold changes of others in a live session, BioNodulo brought an older workflow up to date with it, or a sample
  sheet did it. A sheet in the cloud saves row by row into the open workflow; the dialog shows its saves and runs as one entry, and as one that was only prepared when no
  run started. What an AI calls a sheet is listed all the same. An edit is never saved over a row of a sheet: what was there before the sheet goes back first
  (`put` in `cloudSaveQueue.ts`), so the entry of the edit holds nothing of the sheet.
- **A run on this computer is in the log whoever starts it:** Run, Re-run, the assistant (as its own), the MCP package (as an AI app), a trigger (which
  names no person). `log_run` in `bionodulo/api/routes/audit.py` writes them all. A press of Run and the entry of a restored version
  wait up to half a second (`untilLogged.ts`), so that the change made before them comes first.
- **A workflow on this computer begins once in its log.** One that is opened again from an earlier run or a file is new to the browser's record; the backend
  leaves that `create` out when the log has entries of it.
- **In a session the host's editor writes for everybody.** `othersTurns.ts` keeps apart what the room brought, so it is not put down to the host.
  A guest sees what belongs to the session that is on, and nothing from before it.
- The dialog shows the saves of one person with less than five minutes between them as one entry. A step that came and went in between is
  not named; one that was taken out and came back is named as both, since it may have lost its settings.
- On this computer the newest 2,000 entries of each person stay for a workflow. A workflow that is removed from Recently closed takes them along. An entry that
  cannot be written disturbs no save and no run.

Everything is in `features/auditLog`, loaded with the dialog or with the first write; `auditStores.ts` is the one way to the three places.

## Runs

`state/runs.ts` is the only writer of what the editor knows of runs. Every start goes through
`submitWorkflowRun` (`features/runs/runSubmission.ts`), and a run is a person's own only if `runOwnership.ts` says
so. Run is Stop while the open tab has an own run. What is shown on a step comes only from a run of the open
workflow (`isRunOf`), never from the id of the step alone, because a copied tab has the same ids.

**The snapshot replaces what was known** (`runSnapshot.ts`), so a page loaded during a run, a lost connection and a
lost backlog end in the same state. An event stamped before the snapshot adds times and outputs, not a state. The
snapshot says nothing about runs that ended before it: each run that the editor still follows and the snapshot does
not list is read once with `GET /api/runs/{id}` (`storedRun.ts`), and so is each run when it ends. The editor never
works out by itself how a step ended while that record can be read. A log is read when it is looked at
(`runLogs.ts`).

**A result is outdated** once the parameters of its step, the links into it, its mute or bypass, or any of these on a step
before it are not those the run was submitted with (`staleNodes` in `features/runFeedback/runResults.ts`). The step then says so in its
header and beside its preview. The run carries the fingerprints; for one from before a reload they are made from the workflow in its record.
A run of selected steps leaves the previews of the others to an earlier run, so the record of every run that a preview comes from is read once
(`features/runs/previewRecords.ts`). Only the fingerprints and the pictures of each step are taken from it. Until then, and when the record is gone or cannot be compared, the preview says "not checked".
The order of the links into one input counts, because a gathering input takes its values in that order. Of the workflow inside a subgraph only what a
run uses counts, at every level, not where its steps stand, their size, name or colour (`usedParams`).

**Results open** through `useOpenResult` (`features/runFeedback/openResult.ts`), on a step, in the inspector and in a run's list of files: a picture
in the lightbox, anything else in one window (`HtmlPreviewModal`). It shows a report as the page it is and any other text in the file viewer,
from the first 32 MB, and says in a sentence what it cannot show. A file of the workspace opens there too, from the Files panel. On a step the editor draws the first rows or lines itself. For Table Preview,
Text Preview and the page the engine makes of any other file it takes them out of that page (`readHeadPage` in `utils/fileHead.ts`);
`tests/fixtures/head_pages.json` holds both sides together.
What a step shows of a run (`components/canvas/NodeResults.tsx`) loads with the first run of a workflow on screen, not at the start.
The eye in the header of a step (`components/canvas/NodeResultMenu.tsx`) lists what its last run left, a picture first, on this computer and in the cloud alike.

**The file viewer** (`features/fileViewer`) gets a name and a text and knows nothing of where they come from. It stands in the two windows for files,
`HtmlPreviewModal` and, for the cloud, `CloudOutputPreviewModal`, which read the file and keep the rules for rights and size; do not add a third window.
The ending of the name decides the form (`viewerKind.ts`): a table, JSON, a Markdown page or text, each also as raw text. A table and JSON are kept as places in the text
(`table.ts`, `json.ts`), never as parsed values, so a number keeps its digits and a row its quotes, and `useRowWindow.ts` draws only what is in sight.
`utils/markdown.ts` renders Markdown for the viewer and for the assistant: it escapes the whole text first and loads no picture.

**Editing a file** (`features/fileEditor`) stands in the same two windows, through `EditableFile`, and loads with the first Edit. It works on places too: an edit is
one replacement in the text as the file has it (`edits.ts`), never the table or the JSON written anew, so encoding, byte order mark, line ends, quotes and all
other rows stay (`encoding.ts`, `tableEdits.ts`). After each edit of a table the text is read again, and an edit after which another row would read differently is
refused. A window hands over a target (`targets.ts`): a file of the workspace is saved in its place with `PUT /api/workspace/file`, which gets the content the
person began with and answers 409 when the file holds another by now; for a file of a run or of the cloud there is only a copy, in `uploads/` or in the uploads of the
team. What may be written the engine decides (`bionodulo/api/services/workspace_write.py`), and the listing of a folder says it (`saving`). Which files can be edited
stands in `bionodulo/core/editable_files.py` and `editable.ts`; `tests/fixtures/editable_files.json` holds both together. Whoever closes such a window asks first
(`useLeave.ts`). The page and the desktop shell know of changes that are not saved by `unsaved.ts`.

A result of a cloud run is read through the website's checked preview. An upload has no such way: the hosted editor reads it from the address in the list
of files, and in the desktop app the backend does (`POST /api/workspace/cloud-read`), because the storage lets only the website's own pages read.

**Pictures on a step** come before a table or a report it made, in one frame of a fixed height (`components/canvas/NodePreview.tsx`), so that nothing
moves when one arrives. A run names one file for each step in `previews` and every picture in `pictures`; a step in a loop has those of its latest
pass, which the engine names as `scoped_id` in the previews of a run. The pictures of a cloud run are read through the website's checked preview by
`features/cloudRuns/cloudPictures.ts`: only on steps in sight and not zoomed far out, two at a time, kept while the step shows this run, and only for
people whose team it is (`cloudPreviewScopeAtom`). They never have a signed address. After a reload their age is worked out from the workflow
among the results of the run, which holds the file paths of the cloud machine: a difference then reads "not checked", not "outdated".

**Room for results.** A step grows by its results, so the canvas draws the steps that stood below it lower (`components/canvas/model/resultRoom.ts`).
Only the drawing moves: a run is no edit, and `view.nodes` holds the places on screen while the workflow keeps its own. An edit that moves, adds or removes
a step writes the places on screen, all of them; one of a value, a link or a name writes none (`placesToWrite`). While the
steps run again, the room of their former results is kept. The measured heights belong to the workflow they were measured in (`resultSizes.ts`). A pinned step stays where it is, and a frame grows with its steps.

**Older runs** are read from the store page by page and live in `olderRunsAtom`, which the canvas does not read.

**A cloud run** goes through the same reducer (`bindRunEvents.ts`) with polled events; see
[the seam with the cloud](cloud-seam.md#a-cloud-run-as-the-editor-sees-it). Its files are prepared in
`hostedInputs.ts` (website) or `desktopInputs.ts` (desktop app). From the desktop a file leaves the computer only
after one question that names it (`cloudRunQuestion.ts`). Every row of a sample sheet is saved into the tab's own
cloud workflow and submitted against that revision; `CloudSaveQueue.hold` keeps the tab's own save back until the
website has answered. The files of all rows are checked together, and one missing file refuses the whole sheet.

**Retry repeats a run as it was**, with its stored workflow. So `retryQuestion.ts` compares that with the open workflow first
and, when they are not the same, asks: repeat the old run, or run the open workflow as it is now. It names the steps and
settings that differ, never a value. After a run of selected steps both answers run only those steps (`target_nodes` of the
stored run). A row of a sample sheet is stored with its sample's values, so it always differs from the open workflow; there
repeating the old run is the highlighted answer.

**A step that is tried again** (`node_retry`) shows on its header which attempt it is, and the console has a line for each
attempt that failed, with the reason and the wait. The same lines are in the stored log of a run on this computer.

**A chosen checkpoint** belongs to the workflow that was open (`resumeCheckpointsAtom`) and counts for one press of
Run. The press that queues a run takes it away, all copies of a batch count as one press, and a dry run or a refused
press keeps it. Run anyway, after a check without an answer, takes the checkpoint chosen by then. A queue mode never
uses one: a run that nobody pressed would show the result of older settings as the new one.

## Issues

The engine's check (`POST /api/workflow/validate`) and its refusal of a run (422) name errors by step. Issues lists
them and marks the steps until the step or its links change. An error about a step inside a subgraph names that step by its
title, and Locate leads to it. Steps in a circle are named by their titles, and that
row goes with an edit of any step. A check that got no answer does not make a workflow valid: nothing runs until the
person chooses Run anyway.

Warnings come as sentences. `features/issues/engineIssues.ts` turns those it knows into rows by pattern and drops the
rest. So a sentence, its pattern and the shared fixture change together, and a new kind needs a half in the editor:

| Warning | Fixture in `tests/fixtures/` |
| --- | --- |
| An address that the step cannot fetch (`unfetchable_addresses` in `cloud_files.py`) | `address_messages.json` |
| A step whose type was withdrawn, or that always fails | `withdrawn_steps.json` |
| A text in a number field that the step would refuse | `number_texts.json` |
| A setting that names a step or a folder which is not there | `names_without_a_step.json` |
| A link that brings another kind of data than its input takes (`link_types.py`) | `link_types.json` |

An address in an input step that nothing can fetch (`s3://`, `gs://`) is an error. In the file input of another step it
is a warning, since a few tools open an address themselves. An input step from outside the app is not judged. The
sentence names the scheme and not the address, which can hold a key.

## Runs nobody pressed

The queue modes of a local editor ("On change", "Instant") start runs by themselves. Without a limit a guest could make
the host's computer run a command by typing it. So they run only what this person made or has run
(`features/runs/foreignContent.ts`, whose head explains the details).

- **Marked** is a tab with content from elsewhere: an edit that a room applied, the content of a room, a draft of the
  assistant, a restored version of the shared workflow, a workflow from a file or a share address, the workflow of a run
  on this computer. The editor cannot tell who wrote a file, so an own one is marked too. A shipped template is not.
- A marked tab, and any tab while it is bound to a room, waits until the person presses Run for the whole tab. Run
  selected does not count. The run path refuses a run with the trigger `auto` as well, and the run menu says why.
- Marks are kept in the browser by workflow id, and the windows of a local editor share them. Code that brings stored
  content into a tab calls `foreignContent.opened` before it is shown.

What the editor cannot do is listed under [limits: editor and files](limits.md#editor-and-files).
