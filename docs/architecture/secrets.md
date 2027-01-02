# Passwords and masking

**A password belongs in the credential store, not in the parameter of a step.** A step
names it as `credential://name` in a field made for a password or a token, or in a header or
query value of HTTP Request, and the workflow holds only that name. A reference in another
field is used as the text it is. A password that is
typed into a field is part of the workflow: it is kept with every run, so that the run can
be opened and tried again, and with every version of the workflow. It does not leave
the app in an exported picture, a JSON file or a share address
([below](#what-leaves-the-app)).

Everything else on this page limits the damage when a password is in a workflow, a command
or a log anyway. Masking is a net with holes. The holes that are known are listed under
[limits: passwords and masking](limits.md#passwords-and-masking).

| Module | What it does |
| --- | --- |
| `bionodulo/core/credentials.py` | The rules for names, texts, commands and logs; putting a masked value back |
| `bionodulo/contract/secret_keys.py` | The words that make a name a secret's, shared with editor and website |
| `bionodulo/core/known_values.py`, `bionodulo/execution/known_credentials.py` | Finding a password by its value |
| `bionodulo/core/key_addresses.py` | Which address a key of the app may be sent to |
| `bionodulo/api/program_readers.py` | What an AI program reads of a run |
| `bionodulo/workflow/workflow_file.py` | The copies of a workflow among a run's results |

## Where a key may go

A workflow can come from somebody else, and a step names the address it calls. So a key
that the app keeps (`api_secrets`, a variable of the environment) goes only to the
service's own address and to the one the operator set beside it. For any other address the
step brings a key of its own, typed or named as `credential://name`; without one it stops
with "this address needs a key of its own". The rule is in `key_addresses.py`. A configured
address counts with its path, because one server can serve many customers.

| Step | Own address | Configured address |
| --- | --- | --- |
| LLM steps (`api_base`, or a model name that is an address) | `api.openai.com`, `api.anthropic.com`, `openrouter.ai` | `BIONODULO_LLM_BASE_URL`; for the provider `litellm` also `BIONODULO_LITELLM_BASE_URL` |
| NIM steps (`base_url`, `status_url`) | `api.nvidia.com` and the hosts below it | `BIONODULO_NIM_BASE_URL`, `BIONODULO_NIM_STATUS_URL` |
| Beacon2 Import (`db_host`) | This computer | None |
| Notification (`smtp_host`) | None | `BIONODULO_SMTP_HOST` |
| HTTP Request | None | None |

The provider `litellm` without any address calls `localhost:4000`. Another step can listen
there, so only a stored `llm_api_key` or `LITELLM_API_KEY` is sent. A server of a person
that wants no key gets the word `no-key`: without one LiteLLM would look for a key in the
environment by itself.

In HTTP Request `credential://name` works in `bearer_token`, `password`, the headers and
the query, also inside a value (`Token credential://name`). An unknown name stops the step.
Names are compared without regard to case. A header that holds a key does not follow a
redirect to another host (`APIHttpClient`), as httpx does it for `Authorization`.

## What is masked, and where

**Commands and server logs** go through `redact_error_text`: the line `[subprocess]
Starting:` of every tool and the server log of a command.

**Errors** go through `TypedCredentials.hide`, for a step `context.hide_credentials`. It
adds to those rules what the engine knows: the credentials typed into this run, into the
runs around it and inside it, and the keys the app keeps. That holds for the reason and
traceback of a failed step wherever they go (events, the run store, the answers of the
API, `run_metadata.json`, the RO-Crate, error outputs, a catch branch), for a run that
cannot start, and for `queue_error`. The website stores what the cloud worker forwards, so
it is masked there too. The broader `redact_secret_text` is for summaries of outputs only; it also masks each
URL query and long random-looking runs.

**Not changed** are the command that is run, the values steps hand to each other, and what
a tool prints. A tool that prints a password prints it, and the person sees the log as it
was printed.

**What a run writes about itself** lies among its results, and of a cloud run everybody in
the team can read those. `TypedCredentials` takes the passwords a person typed out of
`run_metadata.json`, `sub_workflow_metadata.json`, the file of a Checkpoint step and the
log of a Batch Submitter: values under a secret's name, and those that a step uses under
one (`api_key: {{item}}`). In the errors and summaries of the steps it takes them out by
their value. Two files keep what was typed, because they are read for it:
`sub_workflow_prepared.json`, from which the app learns what to hide, and
`batch_job_<n>.json`, which is there to be run. The cloud worker puts neither among the
results when a password stands in it. A new file of this kind has to use
`TypedCredentials`.

**The copies of the workflow** in pictures, beside results and in the RO-Crate leave out the
same values, a known password of eight characters or more wherever it stands, and what was
typed under a secret's name (`workflow_for_result`). An empty value stays empty. A value
stays when its input is known to hold no credential (`ORDINARY_VALUES_UNDER_SECRET_NAMES`)
or when it is the default of the class. Of an input nothing is known about, the value is
hidden.

**The plan of a dry run** is masked by name and by text, its command with
`redact_shell_text`, which keeps the ordinary part of a URL query. The Notification step
sends the run details as `run_metadata.json` shows them, masked by name once more, and
leaves the address of the webhook out of its errors. Request lines in the server log are masked by
`api/log_masking.py`, and `GET /api/settings` masks its secrets.

In the editor an input that takes a password or key is hidden on the screen
(`web/src/utils/secretInputs.ts`). Only the shown text is hidden; what is stored and run
keeps the value.

## What leaves the app

An exported picture, the JSON file (from the export dialog, Ctrl+S or closing tabs), the
address of "Copy share URL" and what the converters get hold `***` in the place of each
typed password. One function decides it for all of them: `withoutPasswords` in
`web/src/features/workflow/withoutPasswords.ts`.

- It goes by the catalogue, which marks the inputs, and by the name where the catalogue
  says nothing or is not loaded: in the fields of a step at every depth of subgraphs, in
  values an importer wrote under `inputs` or `widgets`, in headers, query parameters and
  JSON values member by member, in the user info and the query of an address, on the port
  of a subgraph that leads to a password, and in the workflow parameters, also one with a
  harmless name that a password field reads as `{{name}}`.
- `credential://name`, `{{name}}`, an empty field, a yes or no, the name of a stored
  secret and the default from the catalogue stay. A field that the step does not show with
  its other settings loses its password without a `***`, because nobody could fill it in.
- Who opens such a workflow is told once which steps need their password again
  (`openedNotices.ts`). The field is empty and marked, Issues lists it, and
  `_report_masks` refuses a run with the same names. For a workflow parameter the question
  before the run starts empty, and the engine takes no `***` as its value.
- The open workflow keeps its passwords, and so do its copies in this browser, its row in
  the cloud, its versions and its runs. A session link hands over the whole workflow; the
  share dialog says so.

## The rules in short

**By name.** A key counts as in the parsed file: `password`, `token`, `api_key`,
`webhook_url`, `database_url` and their kin, but not `sort_key` or `token_count`. The words
and exceptions are in `secret_keys.py`. A true or false under such a name is shown.

**By text.** Found are token shapes, authorization headers and cookies, a value behind a
secret's name in the ways that shells, configuration files, YAML, connection strings and
programs write it, the user info of a URL and the query of a signed one, and the password
on the flag of the programs it knows (`mysql -px`, `docker login -p x`). A list of
examples that every copy of the rule must hide or keep is `INLINE_SECRET_EXAMPLES` in the
contract; the full set of cases is `tests/test_secret_text_masking.py`.

**Commands.** Masking comes before quoting. An argument list is masked argument by argument
(`redact_argument_list`), as the program gets it. The rule of a program holds only where
that program is the command, also behind a launcher such as `env`, `sudo`, `ssh` or `docker
run`; `find /data/mysql -print` keeps its `-p`. The argument behind `bash -c` is read as a
script. `display_command` is the only way to show a command. A command that is one string is
read with the text rules.

**Logs.** The lines of one step and stream are masked as one text (`redact_log_lines`),
because a password on the line below its name says nothing about itself. As many lines come
back as went in. JSON in a line is read member by member with the name rule, and so are the
objects that Python, Node and Java print.

Masking must take time in line with the length of the text. A new shape needs a case in the
tests for linear time.

## Credentials that are known

The rules above go by the words around a password, and a program can print one in any way.
Most passwords of a run are known, though. What an AI program or the assistant's model
reads leaves these out by their value:

- what stands under a secret's name in the steps and parameters of the run, with the
  parameters in the place of `{{ name }}`, and a credential inside another value. A
  parameter is judged by its place, also when a quote in it breaks the JSON around it;
- the same in the workflows of its Sub-Workflow steps, at any depth, read from
  `sub_workflow_prepared.json`; and what is known of the runs around an inner run;
- all of this for the run whose checkpoint this one started from, and so on back;
- the keys this app keeps: `api_secrets`, those in the settings, and the variables of its
  environment that have a secret's name or hold an address with a password.

A value is found as it is and as programs write it: with the escapes of a shell, JSON or
Python, percent-encoded, as an XML entity, in base64, in pieces, over a line end, with
colours in it, or cut off. Such a mask only adds to the rules.

Not hidden by its value is one of fewer than eight characters, a word that says nothing
(`password`, `postgres`), the name or path of a file, a reference (`$NAME`, `{{ name }}`,
`credential://name`), an input known to hold no credential, and a step's default.

The search relies on the inner run id `<run>_sub_<step>`, on `sub_workflow_prepared.json`
and on `resume_checkpoint` in the options of a run. If you change one of these, change
`known_credentials.py` with it.

| Who reads | How | Where the values are known |
| --- | --- | --- |
| The assistant's model | `tool_result_for_model` (`bionodulo/ai/tools.py`), for every answer about a workflow, a run or a file | The open workflow, the runs it read about this turn, the keys of this app |
| An MCP program, a local run | `GET /api/runs/{id}`, `/api/runs/{id}/logs`, `/api/queue` and `/api/history` with `reader=program` | The run, the keys of this app |
| An MCP program, a cloud run | `GET /api/runs/{id}` and `/api/runs/{id}/events` of the website with `reader=program` | The run's parameters, the workflow as it is saved now, the keys the worker was started with |

The process that knows the values leaves them out of its answer, so they are never sent for
this. A person's editor asks without `reader=program`. A new route, tool or field that shows
a program something of a run goes through the same functions.

## What an AI reads

The model never reads a secret of a workflow. Every tool answer with content of a workflow
or run goes through `tool_result_for_model`: first `redact_tree` with the name rule (a secret
that is set reads `***`, an empty one reads empty), then `redact_value_tree` for a credential
inside a larger value. So `https://user:x@host/v1?api_key=y` reads
`https://***@host/v1?***`. A secret of the open workflow is hidden too where it turns up
elsewhere in an answer. Answers that only describe the catalogue, the literature, skills or
this computer are read as they are (`TOOL_RESULTS_READ_AS_IS`). The chat and the draft that
the person applies keep the real values.

`read_workspace_file` masks the value behind a secret's name in every text file. It does not
open a file that holds a private key, one that the file routes refuse (dot files, `*.pem`,
`*.key`, `kubeconfig` and others), or one whose path names a login.

An MCP host reads by the same rules. The MCP package masks with an unchanged copy of
`credentials.py`; the website and the editor have copies in TypeScript. Masked are the tools
that show a workflow (`get_workflow`, `open_bionodulo`) and those that show a run
(`desktop_get_run`, `desktop_get_run_logs`, `get_run_status`, `get_run_events`).

## A mask that comes back

A `***` that a model writes back is no value. `add_node`, `add_steps`, `update_node` and the two MCP
servers put the stored value back where the mask came from (`restore_masked`), also for a
member of a JSON text, and for an entry of a list that has an id or name of its own.

One rule says what happens to a `***` without a stored value (`has_unknown_mask`):

- **Refused**, and nothing changes, when a stored credential would be lost: the text around
  it changed, a member was renamed or moved, or the node it was read from is gone and the
  same masked text stands elsewhere.
- **Saved** otherwise, and the answer begins with a `warning` that names node and parameter,
  so that the person can enter the value.

A value written back exactly as it was read is always accepted. Writing a value without its
`***` deletes the credential, since that is how a person asks for it.

A workflow that holds only `***` where a credential belongs does not run: validation reports
`missing_required_value` (`is_only_a_mask`, `_report_masks`), for a workflow parameter
`invalid_parameter`. It judges the values of steps that run. A host
checks the copy it reads, so its check sends the word `masked` for each `***`. How the
website's server restores and refuses is in its own architecture guide, "MCP, webhooks and
scheduled jobs".

## The copies of the rule

The rule for texts stands in six places, and all must agree:

| Place | How it gets there |
| --- | --- |
| `bionodulo/core/credentials.py`, `bionodulo/contract/secret_keys.py` | The source |
| `mcp/src/bionodulo_mcp/_vendored/` | Written by `mcp/scripts/vendor_masking.py`; a test compares it |
| `web/src/utils/secretText.ts` | By hand |
| Website: `lib/mcp/secret-text.ts` | The same code as the editor's |
| Website: `lib/mcp/run-view.ts` | The reader of logs, by hand |

Two tables of cases are the same files in both repositories, and the tests on both sides hold
their checksums: `tests/fixtures/text_rule_cases.json` and
`tests/fixtures/known_value_cases.json`. A change of the rule gets a case there, which changes
both files and both checksums. The TypeScript copies read a command more simply than the
backend and mask more in it.
