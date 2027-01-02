# What the assistant may do

[The assistant harness](../assistant-harness.md) describes how a turn works, the tools and
the time limits. This page is about trust: what the assistant reads, what it may change, and
who starts a run. What it reads of passwords is in [passwords and masking](secrets.md#what-an-ai-reads).

| Module | What it does |
| --- | --- |
| `bionodulo/ai/tools.py` | The tools, the check of a workflow, the list of download hosts |
| `bionodulo/ai/research_tools.py` | Search in literature |
| `bionodulo/ai/llm_backend.py`, `hosted.py` | The two ways to a model |
| `web/src/components/modals/AssistantRunProposal.tsx` | The card of a proposed run |
| `web/src/components/modals/AssistantWork.tsx` | The line under an answer, and what is folded behind it |
| `web/src/components/modals/AssistantDataNote.tsx` | The "i" in the message field: where a message goes |
| `web/src/components/modals/hostedAssistant.ts` | Who answers the next message, as far as the page knows |
| `web/src/components/modals/AssistantModelButton.tsx` | The choice between the models of private AI |
| `web/src/doi/paperCost.ts` | The question before a paper link is analysed with credits |

## What the chat shows

An answer shows what the assistant said. Reasoning, the texts it wrote on the way, each tool (its call and answer as one row),
status lines and the model's name stand behind one line under the answer, closed until the person opens it, also in chats saved
earlier. While the assistant works that line says what it is doing (the tool that runs, thinking, writing the answer), and only
that is read out by a screen reader. What the person has to act on or must know is never folded: proposed changes, proposed runs,
errors, that an answer was stopped or interrupted, and that attachments were not sent again. As long as there is no reply, the
last text it wrote on the way is in sight: while it works, until newer text comes, and in an answer that was stopped or failed.
`answerParts` (`AssistantWork.tsx`) decides it: a new kind of step is folded unless it is named there.

## What it reads is not trusted

Papers, search results, workspace files and the output of tools can all hold instructions
that somebody else wrote. So can the notes and labels of a workflow. The system prompt says
that these are data. The rules below hold also when a model does not listen.

## It drafts, the person applies

Tools that change the graph only draft. The draft is shown as a proposal, and the person
applies it. `run_workflow` and `save_as_template` use what the person has applied and refuse
while the turn holds a draft that was not. A tool that writes a file never replaces one
without an explicit argument, and writes through a temporary name, so that no half file
stays under the final name.

## It proposes a run, the person starts it

"Applied" is not "reviewed": a workflow that somebody sent is applied as soon as it is
opened, and a workflow of ordinary tool steps can still end in running code that it carries.
So a person starts every run, unless they turn on `bionodulo.ai.allowCodeTools` (off by
default):

- `run_workflow` and `retry_run` queue nothing and answer `awaiting_user` with a proposal. The
  chat shows a card with Run and Not now. Run is the person's own Run, with the same checks.
- A card starts at most one press, works only in the page it arrived in, runs no other
  workflow than the one it was made for, and says so when that one has changed. A newer
  proposal for the same tab replaces it.
- The next message to the model says whether the person pressed, with the ids of the runs.

With the setting on, both tools queue at once, `download_dataset` fetches from any public
host, and the assistant may write custom steps, import skills and run the Feynman command.

`save_as_template` has no such rule: it runs nothing and stores only what is on the canvas.

## What the check on the card finds

The card names what the person should look at. **The check is not the boundary and not a
sandbox;** the boundary is that a person starts the run.

**Steps that run code** (`_code_steps`). A step counts when its type declares an input for a
program (a command, a script, a jar, an interpreter, another workflow, code as text, or the
folder a tool's scripts start from) and the workflow gives it one, by value or by link. Muted
steps, steps in subgraphs and inputs that the type does not declare count as well. Every
Write File step counts, because it writes text that the workflow supplies, and many tools load
code from their working folder by a name of their own (`python -m`). So does a step that is
given `output_dir` or `context`, although the engine [drops both](steps.md#the-folder-of-a-step).

**Steps named for their type** (`_typed_steps`): HTTP requests, notifications, S3 uploads and
the NIM services send data out. S3 Download writes a file into the step's folder under the
name the workflow gives. An input step with a web address downloads it. A Workflow Trigger
leaves a standing trigger. Memoize and Cache Control keep a store in BioNodulo's cache folder.

**A form it cannot read** (`_shape_problems`). The engine accepts more ways to write a workflow
than the editor uses, and a program hidden in one of them would not be seen. So everything that
is not the editor's own form is named as unreadable, at every level, and `retry_run` refuses
such a run. **A new field of a workflow, a node or a link must be added to the sets of keys in
`tools.py`** (`_EDGE_KEYS` is `id`, `from`, `to` and `order`), or the assistant refuses every
workflow that has it. A test reads the types in `web/src/types.ts` and fails when one is
missing.

Two routes to running code stay open for any run that a person starts, because no reading of a
workflow can see them. They are listed under [limits](limits.md#the-assistant).

## Where it sends and fetches

**To a model.** The hosted assistant goes through the website's proxy (`BIONODULO_CLOUD_API_URL`)
with the person's sign-in. The website decides by the plan of the team who answers: on the free plan third-party AI providers on free tiers,
on a paid plan private AI, models of several makers that run where nothing is stored, paid with its credits. An "i" at the end of the input field
says which of the two it is, under the pointer or the
keyboard's focus and as its description for screen readers, and opens the privacy page's part about the AI services. It is there
while the hosted model answers, or while the page cannot tell (`web/src/components/modals/AssistantDataNote.tsx`). A key of the person's own goes straight to the provider they chose,
and always wins. The model library (litellm) makes no request of its own: it would fetch its
price list and header list from `raw.githubusercontent.com`, so the app sets
`LITELLM_LOCAL_MODEL_COST_MAP` and `LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS` before the first import
and reads the copies that came with the installed version.

**Private AI.** The editor knows it from the field `assistant` of the website's answer about the credits, and names no model itself: the button beside
the message field lists what stands there, in that order, and the first one is taken until the person chooses. A request then names the chosen model (`assistant_model`), and the team where the page knows it (`team_id`);
the engine passes them on only when the hosted assistant answers. A named private model is never replaced by a free service: when the plan has
ended, the website refuses the request. The engine asks for one at an address of its own (`PRIVATE_PROXY_PATH` in `hosted.py`), which a website from
before private AI does not know, so that one sends nothing on either. A chat that private AI answered stays for private AI only (`privateModel` of a saved
session), because its questions and answers go along with every next message: without private AI the person starts a new chat.

The website words its errors for the person and begins each with `Private AI: `. The engine and the editor show such a
text as it is, and the editor then asks for the account again, so that the button and the "i" say what holds now.

**A paper link.** `/build?doi=` in the hosted editor has the website analyse the paper, which costs a team with private AI credits. So
the editor asks before it starts, unless the website holds the team's result for that paper. It also asks when it cannot learn who would read the paper.
Without an account it is free, and the link works without one. A PDF is sent later than that question: where no cost stood beside its button, the
editor asks once more who reads it, because somebody may have signed in or bought a plan meanwhile.
What the person gave to private AI is sent with `X-Private-AI: required`: the website then refuses it when private AI would not be the one to read it.

**To the literature.** `search_literature`, `get_paper` and `citation_lookup` send the search text
to OpenAlex, NCBI, arXiv, Europe PMC and ClinicalTrials.gov.

**For data.** With the code tools off, `download_dataset` fetches only run accessions (from ENA)
and URLs on a fixed list of hosts. Another host is refused before its name is looked up, and so
is a redirect to one. So a URL that the model composes can carry text to these providers only,
never to a host that a paper names.

## Where the assistant may download from

`DATA_DOWNLOAD_HOSTS` in `bionodulo/ai/tools.py`. An entry with a dot in front stands for the
domain and every host under it:

- archives: `.ebi.ac.uk` (ENA and EBI), `.ncbi.nlm.nih.gov` (NCBI and SRA), `.zenodo.org`,
  `.figshare.com`;
- databases that steps fetch from: `.ensembl.org`, `.uniprot.org`, `.rcsb.org`, `.kegg.jp`,
  `.string-db.org`, `api.genome.ucsc.edu`, `api.platform.opentargets.org`;
- hosts of the shipped templates' inputs: `hgdownload.soe.ucsc.edu`, `cdn.oxfordnanoportal.com`,
  `github.com`, `raw.githubusercontent.com`, `media.githubusercontent.com`,
  `genome-idx.s3.amazonaws.com`, `sg-nex-data.s3.amazonaws.com`, `huttenhower.sph.harvard.edu`,
  `cmprod1.cibio.unitn.it`.

To add a host, add it to the list in `tools.py` and here.
`tests/ai/test_download_dataset_egress.py` compares the two, and checks that every input of a
shipped template stays allowed.
